"""支付通道适配层

三个实现，按后台开关启用：
  sandbox  沙箱收银台（默认，无需商户号，点击即成功）
  epay     易支付通用接口（彩虹易支付协议：submit.php 跳转 + api.php 查单 + MD5 签名异步通知）
  wechat   微信支付 APIv3（微信开放平台 AppID + 商户号，Native 扫码 / JSAPI，RSA 签名 + 回调 AES-GCM 解密）

接真实商户时只需在「后台 → 支付配置」填参数并打开开关，业务代码不用改。
"""
import hashlib
import json
import os
import time
import uuid

import requests

# ---------- 微信 v3 常量 ----------
WX_BASE = "https://api.mch.weixin.qq.com"


class PayError(Exception):
    pass


def conf(db):
    rows = db.execute("SELECT k, v FROM settings").fetchall()
    return {r["k"]: r["v"] for r in rows}


def channels(db):
    """返回当前可用支付渠道，供收银台渲染"""
    c = conf(db)
    out = []
    if c.get("pay_sandbox_on", "1") == "1":
        out.append({"key": "sandbox", "label": "沙箱支付", "desc": "演示用，点击即视为支付成功", "kind": "instant"})
    if c.get("pay_epay_on") == "1" and c.get("pay_epay_pid") and c.get("pay_epay_key"):
        out.append({"key": "epay_alipay", "label": "支付宝", "desc": "易支付通用接口", "kind": "redirect"})
    if c.get("pay_wx_on") == "1" and c.get("pay_wx_mchid") and c.get("pay_wx_keypath"):
        out.append({"key": "wechat", "label": "微信支付", "desc": "微信开放平台 · Native 扫码", "kind": "qrcode"})
    return out


# ============ 易支付 ============
class Epay:
    def __init__(self, c):
        self.gateway = (c.get("pay_epay_gateway") or "").rstrip("/") + "/"
        self.pid = c.get("pay_epay_pid", "")
        self.key = c.get("pay_epay_key", "")
        self.type = c.get("pay_epay_type", "alipay")

    def sign(self, params):
        items = sorted((k, v) for k, v in params.items()
                       if k not in ("sign", "sign_type") and v not in (None, ""))
        raw = "&".join(f"{k}={v}" for k, v in items) + self.key
        return hashlib.md5(raw.encode("utf-8")).hexdigest()

    def create(self, out_trade_no, money, name, notify_url, return_url, ptype=None):
        params = {
            "pid": self.pid, "type": ptype or self.type, "out_trade_no": out_trade_no,
            "notify_url": notify_url, "return_url": return_url,
            "name": name[:60], "money": f"{money:.2f}", "sitename": "校园集市",
        }
        params["sign"] = self.sign(params)
        params["sign_type"] = "MD5"
        return {"action": self.gateway + "submit.php", "params": params}

    def verify(self, params):
        got = (params.get("sign") or "").lower()
        if not got or got != self.sign(params):
            return None
        return {"out_trade_no": params.get("out_trade_no", ""),
                "trade_no": params.get("trade_no", ""),
                "money": float(params.get("money") or 0),
                "ok": params.get("trade_status") in ("TRADE_SUCCESS", "TRADE_FINISHED")}

    def create_jsapi(self, out_trade_no, money, desc, openid, appid=None):
        """小程序 / 公众号内支付：返回 prepay_id"""
        data = self._post("/v3/pay/transactions/jsapi", {
            "appid": appid or self.appid, "mchid": self.mchid,
            "description": desc[:120], "out_trade_no": out_trade_no,
            "notify_url": self.notify_url,
            "amount": {"total": int(round(money * 100)), "currency": "CNY"},
            "payer": {"openid": openid},
        })
        return data.get("prepay_id", "")

    def jsapi_params(self, prepay_id, appid=None):
        """wx.requestPayment 所需的签名参数"""
        ts = str(int(time.time()))
        nonce = uuid.uuid4().hex
        pkg = f"prepay_id={prepay_id}"
        appid = appid or self.appid
        sign = self._sign(f"{appid}\n{ts}\n{nonce}\n{pkg}\n")
        return {"appId": appid, "timeStamp": ts, "nonceStr": nonce, "package": pkg,
                "signType": "RSA", "paySign": sign}

    def query(self, out_trade_no):
        url = f"{self.gateway}api.php?act=order&pid={self.pid}&key={self.key}&out_trade_no={out_trade_no}"
        r = requests.get(url, timeout=8)
        return r.json()


# ============ 微信支付 APIv3 ============
class Wechat:
    def __init__(self, c):
        self.appid = c.get("pay_wx_appid", "")
        self.mchid = c.get("pay_wx_mchid", "")
        self.serial = c.get("pay_wx_serial", "")
        self.keypath = c.get("pay_wx_keypath", "")
        self.apiv3 = c.get("pay_wx_apiv3", "")
        self.pubkeypath = c.get("pay_wx_pubkeypath", "")
        self.notify_url = c.get("pay_wx_notify", "")

    # -- RSA 签名 --
    def _private_key(self):
        from cryptography.hazmat.primitives import serialization
        if not self.keypath or not os.path.exists(self.keypath):
            raise PayError("未找到商户私钥 apiclient_key.pem，请在后台填写绝对路径")
        with open(self.keypath, "rb") as f:
            return serialization.load_pem_private_key(f.read(), password=None)

    def _sign(self, message: str) -> str:
        import base64
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding
        sig = self._private_key().sign(message.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256())
        return base64.b64encode(sig).decode()

    def _auth(self, method, path, body):
        ts = str(int(time.time()))
        nonce = uuid.uuid4().hex
        msg = f"{method}\n{path}\n{ts}\n{nonce}\n{body}\n"
        sig = self._sign(msg)
        return (f'WECHATPAY2-SHA256-RSA2048 mchid="{self.mchid}",nonce_str="{nonce}",'
                f'signature="{sig}",timestamp="{ts}",serial_no="{self.serial}"')

    def _post(self, path, payload):
        body = json.dumps(payload, ensure_ascii=False)
        r = requests.post(WX_BASE + path, data=body.encode("utf-8"), timeout=10,
                          headers={"Authorization": self._auth("POST", path, body),
                                   "Accept": "application/json",
                                   "Content-Type": "application/json"})
        if r.status_code not in (200, 201, 204):
            raise PayError(f"微信下单失败 {r.status_code}: {r.text[:200]}")
        return r.json() if r.text else {}

    def create_native(self, out_trade_no, money, desc):
        data = self._post("/v3/pay/transactions/native", {
            "appid": self.appid, "mchid": self.mchid,
            "description": desc[:120], "out_trade_no": out_trade_no,
            "notify_url": self.notify_url,
            "amount": {"total": int(round(money * 100)), "currency": "CNY"},
        })
        return data.get("code_url", "")

    def query(self, out_trade_no):
        path = f"/v3/pay/transactions/out-trade-no/{out_trade_no}?mchid={self.mchid}"
        body = ""
        r = requests.get(WX_BASE + path, timeout=10,
                         headers={"Authorization": self._auth("GET", path, body),
                                  "Accept": "application/json"})
        return r.json()

    # -- 回调验签 + 解密 --
    def verify_notify(self, headers, body: bytes):
        import base64
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography import x509

        ts = headers.get("Wechatpay-Timestamp", "")
        nonce = headers.get("Wechatpay-Nonce", "")
        sign = headers.get("Wechatpay-Signature", "")
        if not (ts and nonce and sign):
            raise PayError("回调缺少签名头")
        if abs(int(time.time()) - int(ts)) > 300:
            raise PayError("回调时间戳过期")
        msg = f"{ts}\n{nonce}\n{body.decode('utf-8')}\n".encode()
        if not self.pubkeypath or not os.path.exists(self.pubkeypath):
            raise PayError("未配置微信支付公钥/平台证书路径")
        with open(self.pubkeypath, "rb") as f:
            data = f.read()
        pub = x509.load_pem_x509_certificate(data).public_key() if b"BEGIN CERTIFICATE" in data \
            else __import__("cryptography.hazmat.primitives.serialization", fromlist=["x"]).load_pem_public_key(data)
        pub.verify(base64.b64decode(sign), msg, padding.PKCS1v15(), hashes.SHA256())

        res = json.loads(body)["resource"]
        plain = AESGCM(self.apiv3.encode()).decrypt(
            res["nonce"].encode(), base64.b64decode(res["ciphertext"]),
            (res.get("associated_data") or "").encode())
        return json.loads(plain)


# ============ 统一入口 ============
def create_channel_payment(db, channel, out_trade_no, amount, subject, base_url, openid=""):
    """返回 dict：{mode: 'instant'|'redirect'|'qrcode'|'jsapi', ...}"""
    c = conf(db)
    if channel == "sandbox":
        return {"mode": "instant"}
    if channel.startswith("epay"):
        ptype = "alipay" if channel.endswith("alipay") else "wxpay"
        form = Epay(c).create(out_trade_no, amount, subject,
                              f"{base_url}/pay/notify/epay", f"{base_url}/pay/return/{out_trade_no}", ptype)
        return {"mode": "redirect", "action": form["action"], "params": form["params"]}
    if channel == "wechat":
        if not c.get("pay_wx_notify"):
            c["pay_wx_notify"] = f"{base_url}/pay/notify/wechat"
        code_url = Wechat(c).create_native(out_trade_no, amount, subject)
        return {"mode": "qrcode", "code_url": code_url}
    if channel == "jsapi":
        if not openid:
            raise PayError("缺少用户 openid，无法发起小程序支付")
        appid = c.get("pay_wx_mini_appid") or c.get("pay_wx_appid", "")
        if not c.get("pay_wx_notify"):
            c["pay_wx_notify"] = f"{base_url}/pay/notify/wechat"
        wx = Wechat(c)
        prepay = wx.create_jsapi(out_trade_no, amount, subject, openid, appid)
        if not prepay:
            raise PayError("微信未返回 prepay_id")
        return {"mode": "jsapi", "params": wx.jsapi_params(prepay, appid)}
    raise PayError("未知支付渠道")