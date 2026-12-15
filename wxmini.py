"""微信小程序侧能力：code2session 登录、access_token 缓存、内容安全检测。

配置全部走 settings 表（后台「支付配置」可填），键名：
  wx_mini_appid     小程序 AppID
  wx_mini_secret    小程序 AppSecret
  wx_mini_sec_on    内容安全开关（1/0，默认 1；没配 AppID/Secret 时自动跳过）
未配置时功能降级：登录接口返回明确错误，内容安全直接放行（本地调试不受影响）。
"""
import json
import time

import requests

API = "https://api.weixin.qq.com"


def get_setting(db, k, default=""):
    row = db.execute("SELECT v FROM settings WHERE k=?", (k,)).fetchone()
    return (row["v"] if row else default) or default


def set_setting(db, k, v):
    db.execute("INSERT INTO settings (k,v) VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))
    db.commit()


def mini_conf(db):
    return {
        "appid": get_setting(db, "wx_mini_appid"),
        "secret": get_setting(db, "wx_mini_secret"),
        "sec_on": get_setting(db, "wx_mini_sec_on", "1") == "1",
        "pay_appid": get_setting(db, "pay_wx_mini_appid") or get_setting(db, "pay_wx_appid"),
    }


def code2session(appid, secret, code):
    r = requests.get(f"{API}/sns/jscode2session", params={
        "appid": appid, "secret": secret, "js_code": code, "grant_type": "authorization_code",
    }, timeout=10)
    d = r.json()
    if d.get("openid"):
        return d
    raise RuntimeError(d.get("errmsg") or "code2session 失败")


def access_token(db, appid, secret):
    """带缓存的 access_token（微信有效期 7200 秒，提前 5 分钟刷新）"""
    raw = get_setting(db, "wx_access_token", "")
    if raw:
        try:
            o = json.loads(raw)
            if o.get("appid") == appid and o.get("exp", 0) > time.time() + 300:
                return o["token"]
        except Exception:
            pass
    r = requests.get(f"{API}/cgi-bin/token", params={
        "grant_type": "client_credential", "appid": appid, "secret": secret,
    }, timeout=10)
    d = r.json()
    tok = d.get("access_token")
    if not tok:
        raise RuntimeError(d.get("errmsg") or "获取 access_token 失败")
    set_setting(db, "wx_access_token", json.dumps(
        {"appid": appid, "token": tok, "exp": time.time() + int(d.get("expires_in", 7200)) - 300}))
    return tok


def sec_check(db, text, openid="", scene=2, title=""):
    """文本内容安全检测。

    返回 (ok, msg)：
      ok=True  通过 / 未启用检测
      ok=False 判定为违规，调用方应拦截并提示 msg
    接口异常时放行并返回 True，避免微信抖动导致全站发不出内容。
    """
    text = (text or "").strip()
    if not text:
        return True, ""
    c = mini_conf(db)
    if not (c["sec_on"] and c["appid"] and c["secret"]):
        return True, ""
    try:
        tok = access_token(db, c["appid"], c["secret"])
        payload = {"content": text[:2500], "version": 2, "scene": scene}
        if openid:
            payload["openid"] = openid
        if title:
            payload["title"] = title[:100]
        r = requests.post(f"{API}/wxa/msg_sec_check", params={"access_token": tok},
                          json=payload, timeout=10)
        d = r.json()
        if d.get("errcode") in (40001, 40014, 42001):
            # token 失效，清缓存重试一次
            set_setting(db, "wx_access_token", "")
            tok = access_token(db, c["appid"], c["secret"])
            d = requests.post(f"{API}/wxa/msg_sec_check", params={"access_token": tok},
                              json=payload, timeout=10).json()
        if d.get("errcode") == 87014:
            return False, "内容含违规信息，请修改后再发"
        res = d.get("result") or {}
        if res.get("suggest") in ("risky", "review"):
            return False, "内容可能不符合社区规范，请调整措辞后再试"
        return True, ""
    except Exception:
        return True, ""


def mini_pay_ready(db):
    c = mini_conf(db)
    return bool(c["pay_appid"])