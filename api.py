"""校园集市 · 小程序 API

- 统一前缀 /api，返回 JSON；登录用 token（X-Token 头或 ?token=）。
- 业务逻辑复用 app.py 里的函数，避免两套规则。
"""
import json
import os
import uuid
from datetime import datetime, timedelta

from flask import Blueprint, g, jsonify, request

import payments as pays
import wxmini

api_bp = Blueprint("api", __name__, url_prefix="/api")

TOKEN_DAYS = 30


def core():
    import app
    return app


def now():
    return core().now()


def ok(**kw):
    d = {"ok": True}
    d.update(kw)
    return jsonify(d)


def err(msg, code=400):
    return jsonify({"ok": False, "msg": msg}), code


def body():
    return request.get_json(silent=True) or request.form.to_dict() or {}


@api_bp.before_request
def api_user():
    c = core()
    tok = request.headers.get("X-Token") or request.args.get("token")
    if not tok and request.method == "POST":
        tok = body().get("token")
    g.api_token = tok or ""
    if tok:
        db = c.get_db()
        row = db.execute("SELECT user_id FROM api_tokens WHERE token=?", (tok,)).fetchone()
        if row:
            u = db.execute("SELECT * FROM users WHERE id=?", (row["user_id"],)).fetchone()
            if u and u["status"] == "active":
                g.user = u
    if not g.get("user"):
        g.user = None


def need_user():
    return g.get("user") is not None


def money(x):
    return round(float(x or 0), 2)


# ---------------- 登录 ----------------
@api_bp.post("/login")
def login():
    c = core()
    d = body()
    username = (d.get("username") or "").strip()
    password = d.get("password") or ""
    db = c.get_db()
    from werkzeug.security import check_password_hash
    u = db.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    if not u or not check_password_hash(u["password_hash"], password):
        return err("账号或密码不对", 401)
    if u["status"] != "active":
        return err("账号已被封禁", 403)
    tok = uuid.uuid4().hex + uuid.uuid4().hex[:8]
    db.execute("INSERT INTO api_tokens (token,user_id,created_at) VALUES (?,?,?)", (tok, u["id"], now()))
    db.commit()
    u = db.execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone()
    return ok(token=tok, user=user_view(u))


@api_bp.post("/logout")
def logout():
    if g.get("user") and g.get("api_token"):
        db = core().get_db()
        db.execute("DELETE FROM api_tokens WHERE token=?", (g.api_token,))
        db.commit()
    return ok()


@api_bp.post("/wxlogin")
def wxlogin():
    """小程序 wx.login 拿到的 code 换登录态"""
    c = core()
    db = c.get_db()
    conf = wxmini.mini_conf(db)
    if not (conf["appid"] and conf["secret"]):
        return err("服务端还没配小程序 AppID/Secret，请先用账号密码登录", 501)
    code = (body().get("code") or "").strip()
    if not code:
        return err("缺少 code")
    try:
        d = wxmini.code2session(conf["appid"], conf["secret"], code)
    except Exception as e:
        return err(f"微信登录失败：{e}")
    nickname = (body().get("nickname") or "微信用户").strip()[:20]
    u = c.wx_login_user(d["openid"], d.get("unionid", ""), nickname)
    tok = uuid.uuid4().hex + uuid.uuid4().hex[:8]
    db.execute("INSERT INTO api_tokens (token,user_id,created_at) VALUES (?,?,?)", (tok, u["id"], now()))
    db.commit()
    return ok(token=tok, user=user_view(u))


@api_bp.post("/register")
def register():
    c = core()
    d = body()
    from werkzeug.security import generate_password_hash
    username = (d.get("username") or "").strip()
    password = d.get("password") or ""
    nickname = (d.get("nickname") or username).strip()
    if not (3 <= len(username) <= 20) or len(password) < 6:
        return err("账号 3-20 位，密码至少 6 位")
    db = c.get_db()
    if db.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
        return err("账号已存在")
    # 注册必须选一所「已有合伙人」的校园
    try:
        sid = int(d.get("school_id") or 0)
    except (TypeError, ValueError):
        sid = 0
    sch = next((s for s in c.schools_joinable() if s["id"] == sid), None)
    if not sch:
        return err("请选择你所在学校（只能选已有合伙人入驻的校园）")
    cur = db.execute("INSERT INTO users (username,nickname,password_hash,school,college,role,status,pwd_set,school_id,created_at)"
                     " VALUES (?,?,?,?,?,'student','active',1,?,?)",
                     (username, nickname[:20], generate_password_hash(password), sch["name"],
                      (d.get("college") or "")[:20], sid, now()))
    db.execute("INSERT OR IGNORE INTO user_schools (user_id,school_id,created_at) VALUES (?,?,?)",
               (cur.lastrowid, sid, now()))
    db.commit()
    return ok(uid=cur.lastrowid, school={"id": sch["id"], "name": sch["name"]})


def user_view(u):
    c = core()
    w = c.ensure_wallet(u["id"])
    return {"id": u["id"], "username": u["username"], "nickname": u["nickname"],
            "role": u["role"], "college": u["college"] or "", "realname": u["realname"] or "",
            "phone": u["phone"] or "", "balance": money(w["available"]),
            "frozen": money(w["frozen"]),
            "avatar": u["avatar"] if "avatar" in u.keys() else "",
            "avatar_url": c.avatar_of(u),
            "signature": (u["signature"] if "signature" in u.keys() else "") or "",
            "school": u["school"] or "",
            "muted": c.is_muted(u),
            "muted_until": (u["muted_until"] if "muted_until" in u.keys() else "") or ""}


@api_bp.get("/me")
def me():
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    uid = g.user["id"]
    stat = {
        "pub": db.execute("SELECT COUNT(*) c FROM contents WHERE user_id=?", (uid,)).fetchone()["c"],
        "buy": db.execute("SELECT COUNT(*) c FROM orders WHERE buyer_id=?", (uid,)).fetchone()["c"],
        "sell": db.execute("SELECT COUNT(*) c FROM orders WHERE seller_id=?", (uid,)).fetchone()["c"],
        "help": db.execute("SELECT COUNT(*) c FROM help_orders WHERE helper_id=?", (uid,)).fetchone()["c"],
        "unread": db.execute("SELECT COUNT(*) c FROM messages m JOIN conversations cv ON cv.id=m.conv_id "
                             "WHERE m.is_read=0 AND m.sender_id<>? AND (cv.user_a=? OR cv.user_b=?)",
                             (uid, uid, uid)).fetchone()["c"],
    }
    return ok(user=user_view(g.user), stat=stat,
              need_school=not bool(g.user["school_id"] or 0),
              schools=[{"id": s["id"], "name": s["name"], "is_current": s["id"] == s["cur"]}
                       for s in c.user_schools_of(uid)])


# ---------------- 首页 / 详情 ----------------
@api_bp.get("/cats")
def cats():
    db = core().get_db()
    rows = db.execute("SELECT * FROM categories WHERE status='on' AND form<>'link' "
                      "AND visible=1 ORDER BY weight ASC, id ASC").fetchall()
    return ok(items=[{"id": r["id"], "name": r["name"], "form": r["form"]} for r in rows])


@api_bp.get("/partners")
def partners():
    db = core().get_db()
    rows = db.execute("SELECT id,name,subcat,intro,url,clicks FROM partners "
                      "WHERE status='online' AND IFNULL(visible,1)=1 "
                      "ORDER BY weight ASC, id ASC").fetchall()
    items = [{"id": r["id"], "name": r["name"], "subcat": r["subcat"] or "其他服务",
              "intro": r["intro"] or "", "url": r["url"] or "", "clicks": r["clicks"]} for r in rows]
    groups = {}
    for it in items:
        groups.setdefault(it["subcat"], []).append(it)
    # items 已按后台排序（取消分类），groups 仅保留兼容旧客户端
    return ok(items=items, groups=groups, total=len(items))


@api_bp.get("/user/<int:uid>")
def user_profile(uid):
    """作者主页：全部在售内容 + 综合信用 + 签（小程序点头像进这里）"""
    c = core()
    db = c.get_db()
    u = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not u:
        return err("用户不存在", 404)
    rep = c.reputation(uid)
    rows = db.execute("SELECT c.*, cat.name AS cat_name FROM contents c "
                      "JOIN categories cat ON cat.id=c.cat_id "
                      "WHERE c.user_id=? AND c.audit='online' AND c.status='open' AND IFNULL(c.visible,1)=1 "
                      "ORDER BY c.id DESC LIMIT 60", (uid,)).fetchall()
    items = []
    for it in rows:
        d = {"id": it["id"], "form": it["form"], "form_cn": c.FORMS.get(it["form"], ""),
             "excerpt": c.excerpt(it["body"] or it["title"], 96), "cat": it["cat_name"],
             "views": it["views"], "time": it["created_at"][5:16], "cover": it["cover"] or ""}
        if it["form"] == "trade":
            sk = db.execute("SELECT MIN(price) p FROM skus WHERE content_id=?", (it["id"],)).fetchone()
            d["price"] = money(sk["p"])
        elif it["form"] == "help":
            h = db.execute("SELECT reward,quota,taken FROM help_req WHERE content_id=?", (it["id"],)).fetchone()
            d["reward"] = money(h["reward"]) if h else 0
            d["quota"] = h["quota"] if h else 1
            d["taken"] = h["taken"] if h else 0
        items.append(d)
    return ok(user={"id": u["id"], "nickname": u["nickname"], "college": u["college"] or "",
                    "school": u["school"] or "", "signature": u["signature"] or "",
                    "avatar_url": c.avatar_of(u), "joined": (u["created_at"] or "")[:10]},
              reputation=rep, items=items,
              schools=[{"id": s["id"], "name": s["name"], "is_current": s["id"] == (u["school_id"] or 0)}
                       for s in c.user_schools_of(uid)],
              reviews=[{"nickname": r["nickname"], "stars": r["stars"], "comment": r["comment"] or "",
                        "time": (r["created_at"] or "")[:16],
                        "avatar_url": c.avatar_of(r)} for r in c.reviews_about(uid, 20)])


# ---------------- 校园周边（小程序同步接口） ----------------
def _shop_stat(db, sid):
    row = db.execute("SELECT COUNT(*) n, AVG(stars) a FROM shop_reviews WHERE shop_id=?",
                     (sid,)).fetchone()
    n = row["n"] or 0
    return {"n": n, "avg": round(row["a"] or 0, 2) if n else 0,
            "score": round((row["a"] or 0) * 20) if n else 0}


@api_bp.get("/shops")
def shops_list():
    c = core()
    db = c.get_db()
    cur = c.current_school(g.user) if g.user else None
    sid = cur["id"] if cur else 0
    rows = db.execute(
        "SELECT s.*, (SELECT COUNT(*) FROM shop_reviews r WHERE r.shop_id=s.id) n,"
        " (SELECT AVG(stars) FROM shop_reviews r WHERE r.shop_id=s.id) a "
        "FROM shops s WHERE s.status='on' AND (?=0 OR s.school_id=?) "
        "ORDER BY (a IS NULL), a DESC, n DESC, s.id DESC", (sid, sid)).fetchall()
    return ok(school=(cur["name"] if cur else ""), kinds=c.SHOP_KINDS,
              items=[{"id": x["id"], "name": x["name"], "kind": x["kind"] or "",
                      "address": x["address"] or "", "intro": x["intro"] or "",
                      "n": x["n"], "avg": round(x["a"] or 0, 2) if x["n"] else 0}
                     for x in rows])


@api_bp.post("/shop")
def shop_create():
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    cur = c.current_school(g.user)
    if not cur:
        return err("请先选择所在学校")
    d = body()
    name = (d.get("name") or "").strip()
    if not (2 <= len(name) <= 30):
        return err("店铺名称需 2-30 个字")
    kind = (d.get("kind") or "美食").strip()
    if kind not in c.SHOP_KINDS:
        kind = "其他"
    dup = db.execute("SELECT id FROM shops WHERE school_id=? AND name=?",
                     (cur["id"], name)).fetchone()
    if dup:
        return ok(id=dup["id"], existed=True)
    db.execute("INSERT INTO shops (school_id,name,kind,address,intro,created_by,status,created_at)"
               " VALUES (?,?,?,?,?,?,'on',?)",
               (cur["id"], name, kind, (d.get("address") or "")[:60],
                (d.get("intro") or "")[:200], g.user["id"], c.now()))
    db.commit()
    return ok(id=db.execute("SELECT id FROM shops WHERE school_id=? AND name=?",
                            (cur["id"], name)).fetchone()["id"], existed=False)


@api_bp.get("/shop/<int:sid>")
def shop_get(sid):
    c = core()
    db = c.get_db()
    s = db.execute("SELECT * FROM shops WHERE id=? AND status='on'", (sid,)).fetchone()
    if not s:
        return err("店铺不存在", 404)
    rows = db.execute("SELECT r.*, u.nickname FROM shop_reviews r JOIN users u ON u.id=r.user_id "
                      "WHERE r.shop_id=? ORDER BY r.id DESC LIMIT 100", (sid,)).fetchall()
    mine = None
    if g.user:
        mine = db.execute("SELECT * FROM shop_reviews WHERE shop_id=? AND user_id=?",
                          (sid, g.user["id"])).fetchone()
    return ok(shop={"id": s["id"], "name": s["name"], "kind": s["kind"] or "",
                    "address": s["address"] or "", "intro": s["intro"] or ""},
              stat=_shop_stat(db, sid),
              mine=({"stars": mine["stars"], "comment": mine["comment"]} if mine else None),
              reviews=[{"nickname": x["nickname"], "stars": x["stars"],
                        "comment": x["comment"] or "", "time": (x["created_at"] or "")[:16]}
                       for x in rows])


@api_bp.post("/shop/<int:sid>/review")
def shop_review_add(sid):
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    s = db.execute("SELECT * FROM shops WHERE id=? AND status='on'", (sid,)).fetchone()
    if not s:
        return err("店铺不存在", 404)
    d = body()
    try:
        stars = max(1, min(5, int(d.get("stars") or 5)))
    except (TypeError, ValueError):
        stars = 5
    comment = (d.get("comment") or "").strip()[:500]
    if len(comment) < 2:
        return err("说两句再提交吧（至少 2 个字）")
    db.execute("INSERT INTO shop_reviews (shop_id,user_id,school_id,stars,comment,created_at)"
               " VALUES (?,?,?,?,?,?) ON CONFLICT(shop_id,user_id) DO UPDATE SET"
               " stars=excluded.stars, comment=excluded.comment, created_at=excluded.created_at",
               (sid, g.user["id"], s["school_id"], stars, comment, c.now()))
    db.commit()
    return ok(stat=_shop_stat(db, sid))


# ---------------- 多校园 & 五星评价（小程序同步接口） ----------------
@api_bp.get("/subscribe/config")
def subscribe_config():
    """小程序端取订阅消息模板 id，用于 wx.requestSubscribeMessage。"""
    c = core()
    db = c.get_db()
    from wxmini import sub_conf
    cf = sub_conf(db)
    return ok(on=cf["wx_sub_on"] == "1",
              tpl_order=cf["wx_sub_tpl_order"] or "",
              tpl_notice=cf["wx_sub_tpl_notice"] or "",
              page=cf["wx_sub_page"] or "pages/msg/msg")


@api_bp.get("/schools")
def schools():
    c = core()
    db = c.get_db()
    mine = c.user_schools_of(g.user["id"]) if g.user else []
    mine_ids = {s["id"] for s in mine}
    joinable = [{"id": s["id"], "name": s["name"], "partners": s["partners"], "members": s["members"]}
                for s in c.schools_joinable() if s["id"] not in mine_ids]
    return ok(mine=[{"id": s["id"], "name": s["name"], "is_current": s["id"] == s["cur"]} for s in mine],
              joinable=joinable,
              current=({"id": c.current_school(g.user)["id"], "name": c.current_school(g.user)["name"]}
                       if g.user and c.current_school(g.user) else None))


@api_bp.post("/me/schools")
def me_schools():
    """action=join 加入校园（sid），action=switch 切换当前校园"""
    if not need_user():
        return err("未登录", 401)
    c = core()
    d = body()
    try:
        sid = int(d.get("sid") or 0)
    except (TypeError, ValueError):
        sid = 0
    if d.get("action") == "switch":
        okk, msg = c.switch_school(g.user["id"], sid)
    else:
        okk, msg = c.join_school(g.user["id"], sid)
    if not okk:
        return err(msg)
    u = c.get_db().execute("SELECT * FROM users WHERE id=?", (g.user["id"],)).fetchone()
    return ok(user=user_view(u))


@api_bp.get("/school/<int:sid>")
def school_view(sid):
    """校园主页（预览模式：只读）"""
    c = core()
    db = c.get_db()
    s = c.school_by_id(sid)
    if not s:
        return err("校园不存在", 404)
    rows = db.execute("SELECT c.*, u.nickname, u.avatar, cat.name AS cat_name FROM contents c "
                      "JOIN users u ON u.id=c.user_id JOIN categories cat ON cat.id=c.cat_id "
                      "WHERE c.school_id=? AND c.audit='online' AND c.status='open' AND IFNULL(c.visible,1)=1 "
                      "ORDER BY IFNULL(c.weight,100) ASC, c.id DESC LIMIT 40", (sid,)).fetchall()
    items = []
    for it in rows:
        d = {"id": it["id"], "form": it["form"], "form_cn": c.FORMS.get(it["form"], ""),
             "cat": it["cat_name"], "excerpt": c.excerpt(it["body"] or it["title"], 80),
             "nickname": it["nickname"], "avatar_url": c.avatar_of(it),
             "uid": it["user_id"], "time": it["created_at"][5:16], "views": it["views"]}
        if it["form"] == "trade":
            sk = db.execute("SELECT MIN(price) p FROM skus WHERE content_id=?", (it["id"],)).fetchone()
            d["price"] = money(sk["p"])
        elif it["form"] == "help":
            h = db.execute("SELECT reward,quota,taken FROM help_req WHERE content_id=?", (it["id"],)).fetchone()
            d["reward"] = money(h["reward"]) if h else 0
            d["quota"] = h["quota"] if h else 1
            d["taken"] = h["taken"] if h else 0
        items.append(d)
    joined = bool(g.user) and bool(db.execute(
        "SELECT 1 FROM user_schools WHERE user_id=? AND school_id=?", (g.user["id"], sid)).fetchone())
    return ok(school={"id": s["id"], "name": s["name"], "is_current": bool(g.user) and (g.user["school_id"] or 0) == sid},
              preview=True, joined=joined, items=items,
              stat={"members": db.execute("SELECT COUNT(*) c FROM user_schools WHERE school_id=?", (sid,)).fetchone()["c"],
                    "partners": db.execute("SELECT COUNT(*) c FROM users WHERE role='partner' AND status='active' "
                                           "AND school_id=?", (sid,)).fetchone()["c"],
                    "posts": len(items)})


@api_bp.post("/review")
def review_submit():
    """提交五星评价：kind=order|help, id=<订单/互助单 id>, stars=1..5, comment"""
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    d = body()
    kind = d.get("kind") or "order"
    try:
        rid = int(d.get("id") or 0)
    except (TypeError, ValueError):
        rid = 0
    try:
        stars = int(d.get("stars") or 5)
    except (TypeError, ValueError):
        stars = 5
    uid = g.user["id"]
    if kind == "order":
        o = db.execute("SELECT * FROM orders WHERE id=?", (rid,)).fetchone()
        if not o:
            return err("订单不存在", 404)
        if uid not in (o["buyer_id"], o["seller_id"]):
            return err("不是这笔订单的当事人", 403)
        if o["status"] != "done":
            return err("订单未完成，暂不能评价")
        to_id, cid = (o["seller_id"] if uid == o["buyer_id"] else o["buyer_id"]), o["content_id"]
    else:
        h = db.execute("SELECT ho.*, c.user_id AS owner FROM help_orders ho JOIN contents c ON c.id=ho.content_id "
                       "WHERE ho.id=?", (rid,)).fetchone()
        if not h:
            return err("互助单不存在", 404)
        if uid not in (h["helper_id"], h["owner"]):
            return err("不是这笔互助的当事人", 403)
        if h["status"] != "done":
            return err("互助未结算，暂不能评价")
        to_id, cid = (h["owner"] if uid == h["helper_id"] else h["helper_id"]), h["content_id"]
    okr, msg = c.add_review(kind, rid, uid, to_id, cid, stars,
                            str(d.get("comment") or "")[:200])
    if not okr:
        return err(msg)
    return ok(reputation=c.reputation(to_id))


@api_bp.post("/me/profile")
def me_profile():
    """改头像 / 昵称 / 签名"""
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    d = body()
    fields, args = [], []
    if d.get("nickname"):
        nick = str(d["nickname"]).strip()[:20]
        if len(nick) < 2:
            return err("昵称至少 2 个字")
        fields.append("nickname=?")
        args.append(nick)
    if "signature" in d:
        fields.append("signature=?")
        args.append(str(d["signature"]).strip()[:60])
    if "avatar" in d:
        fields.append("avatar=?")
        args.append(str(d["avatar"]).strip()[:300])
    if fields:
        args.append(g.user["id"])
        db.execute("UPDATE users SET " + ",".join(fields) + " WHERE id=?", args)
        db.commit()
    u = db.execute("SELECT * FROM users WHERE id=?", (g.user["id"],)).fetchone()
    return ok(user=user_view(u))


@api_bp.get("/feed")
def feed():
    c = core()
    db = c.get_db()
    cat = request.args.get("cat", "")
    q = request.args.get("q", "").strip()
    sql = ("SELECT c.*, u.id AS uid, u.nickname, u.college, u.avatar, cat.name AS cat_name FROM contents c "
           "JOIN users u ON u.id=c.user_id JOIN categories cat ON cat.id=c.cat_id "
           "WHERE c.audit='online' AND c.status='open' AND IFNULL(c.visible,1)=1")
    params = []
    if cat:
        sql += " AND c.cat_id=?"
        params.append(int(cat))
    if q:
        sql += " AND (c.title LIKE ? OR c.body LIKE ?)"
        params += [f"%{q}%", f"%{q}%"]
    sql += (" ORDER BY IFNULL(c.weight,100) ASC,"
            " COALESCE(NULLIF(c.bumped_at,''), c.created_at) DESC, c.id DESC LIMIT 40")
    items = []
    for it in db.execute(sql, params).fetchall():
        d = {"id": it["id"], "form": it["form"], "form_cn": c.FORMS.get(it["form"], ""),
             "body": it["body"] or it["title"], "excerpt": c.excerpt(it["body"] or it["title"], 96),
             "nickname": it["nickname"], "college": it["college"] or "",
             "uid": it["uid"], "avatar_url": c.avatar_of(it),
             "cat": it["cat_name"], "views": it["views"], "time": it["created_at"][5:16],
             "cover": it["cover"] or ""}
        if it["form"] == "trade":
            sk = db.execute("SELECT MIN(price) p FROM skus WHERE content_id=?", (it["id"],)).fetchone()
            d["price"] = money(sk["p"])
        elif it["form"] == "help":
            h = db.execute("SELECT reward,quota,taken FROM help_req WHERE content_id=?", (it["id"],)).fetchone()
            d["reward"] = money(h["reward"]) if h else 0
            d["quota"] = h["quota"] if h else 1
            d["taken"] = h["taken"] if h else 0
        items.append(d)
    notices = [{"title": n["title"], "body": n["body"]} for n in
               db.execute("SELECT * FROM announcements ORDER BY id DESC LIMIT 3").fetchall()]
    return ok(items=items, notices=notices)


@api_bp.get("/content/<int:cid>")
def content(cid):
    c = core()
    db = c.get_db()
    row = db.execute("SELECT c.*, u.nickname, u.college FROM contents c JOIN users u ON u.id=c.user_id "
                     "WHERE c.id=?", (cid,)).fetchone()
    if not row:
        return err("内容不存在", 404)
    is_owner = bool(g.get("user")) and g.user["id"] == row["user_id"]
    if row["audit"] != "online" and not is_owner and not (g.get("user") and g.user["role"] == "admin"):
        return err("内容不存在", 404)
    db.execute("UPDATE contents SET views=views+1 WHERE id=?", (cid,))
    db.commit()
    d = {"id": row["id"], "form": row["form"], "form_cn": c.FORMS.get(row["form"], ""),
         "body": row["body"] or row["title"], "title": row["title"],
         "contact": row["contact"] or "", "cover": row["cover"] or "",
         "status": row["status"], "views": row["views"], "cat": row["cat_id"],
         "nickname": row["nickname"], "college": row["college"] or "",
         "time": row["created_at"][:16], "is_owner": is_owner,
         "seller_id": row["user_id"], "seller_nick": row["nickname"]}
    skus, h, hos = [], None, []
    if row["form"] == "trade":
        skus = [{"id": s["id"], "name": s["name"], "price": money(s["price"]), "stock": s["stock"]}
                for s in db.execute("SELECT * FROM skus WHERE content_id=? ORDER BY id", (cid,)).fetchall()]
    elif row["form"] == "help":
        hh = db.execute("SELECT * FROM help_req WHERE content_id=?", (cid,)).fetchone()
        if hh:
            h = {"reward": money(hh["reward"]), "quota": hh["quota"], "taken": hh["taken"],
                 "escrowed": hh["escrowed"], "deadline": hh["deadline"] or ""}
        hos = [{"id": x["id"], "helper_id": x["helper_id"], "nickname": x["nickname"], "status": x["status"]}
               for x in db.execute("SELECT ho.*, u.nickname FROM help_orders ho JOIN users u ON u.id=ho.helper_id "
                                   "WHERE ho.content_id=? ORDER BY ho.id", (cid,)).fetchall()]
    out = dict(d, skus=skus, help=h, helps=hos)
    if g.get("user"):
        uid = g.user["id"]
        if not is_owner and row["form"] in ("trade", "help"):
            scope = c.offer_scope(row)
            st = c.offer_state(row, uid)
            if scope:
                out["offer"] = {"min": money(scope["min"]), "max": money(scope["max"]),
                                "base": money(scope["base"]), "tip": scope["tip"]}
            out["quota"] = st["quota"]
            out["can_offer"] = st["can"]
            if st["my"]:
                m = st["my"]
                out["my_offer"] = {"id": m["id"], "price": money(m["price"]),
                                   "status": m["status"], "note": m["note"] or "",
                                   "expire_at": m["expire_at"]}
        if is_owner:
            out["open_offers"] = [{"id": f["id"], "nickname": f["nickname"], "price": money(f["price"]),
                                   "base": money(f["base_price"]), "note": f["note"] or "",
                                   "time": f["created_at"][5:16]}
                                  for f in db.execute(
                                      "SELECT f.*, u.nickname FROM offers f JOIN users u ON u.id=f.from_id "
                                      "WHERE f.content_id=? AND f.status='open' ORDER BY f.id DESC", (cid,)).fetchall()]
        if row["form"] == "help":
            my = db.execute("SELECT * FROM help_orders WHERE content_id=? AND helper_id=? "
                            "AND status IN ('working','submitted')", (cid, uid)).fetchone()
            out["my_help"] = {"id": my["id"], "status": my["status"]} if my else None
    return ok(data=out)


# ---------------- 发布 ----------------
@api_bp.post("/publish")
def publish():
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    d = body()
    cat = db.execute("SELECT * FROM categories WHERE id=? AND status='on'", (int(d.get("cat_id") or 0),)).fetchone()
    if not cat:
        return err("分类不存在")
    text = (d.get("text") or "").strip()
    if len(text) < 4:
        return err("正文至少写 4 个字")
    safe, msg = wxmini.sec_check(db, text, g.user["wx_openid"] or "")
    if not safe:
        return err(msg)
    title = (d.get("title") or "").strip() or text.replace("\n", " ")[:40]
    if c.is_muted(g.user):
        return err("你已被禁言，暂时不能发布")

    # 求助 / 代取：人数 × 单人报酬 = 应付总额，发布即从余额托管
    h_quota, h_unit, h_total, h_deadline = 1, 0.0, 0.0, ""
    if cat["form"] == "help":
        h_quota = max(1, int(d.get("quota") or 1))
        h_unit = max(0.0, money(d.get("reward")))
        h_total = round(h_unit * h_quota, 2)
        dl = (d.get("deadline") or "").strip()
        h_deadline = (dl + " 23:59:59") if len(dl) == 10 else ""
        # 报酬必须发布时托管：不托管不允许发布
        if h_unit < 0.01:
            return err("请填写单人报酬（≥ ¥0.01），报酬在发布时立即托管到平台")
        w = c.ensure_wallet(g.user["id"])
        if round(w["available"], 2) + 1e-9 < h_total:
            return err(f"需先托管 ¥{h_total:.2f}（{h_quota} 人 × ¥{h_unit:.2f}），余额不足")

    audit = "online" if c.auto_audit_for(cat["form"]) else "pending"
    sid = g.user["school_id"] or c.school_id_by_name(db, g.user["school"])
    cur = db.execute("INSERT INTO contents (user_id,cat_id,form,title,body,cover,contact,audit,status,views,school_id,created_at)"
                     " VALUES (?,?,?,?,?,?,'',?,'open',0,?,?)",
                     (g.user["id"], cat["id"], cat["form"], title, text, d.get("cover") or "",
                      audit, sid, now()))
    cid = cur.lastrowid
    if cat["form"] == "trade":
        price = money(d.get("price"))
        stock = max(1, int(d.get("stock") or 1))
        db.execute("INSERT INTO trade_items (content_id,multi,cond,place) VALUES (?,0,?,?)",
                   (cid, d.get("cond") or "九成新", d.get("place") or ""))
        db.execute("INSERT INTO skus (content_id,name,price,stock) VALUES (?,?,?,?)",
                   (cid, "默认", price, stock))
    elif cat["form"] == "help":
        escrowed = 1
        if h_total > 0:
            if not c.debit(g.user["id"], h_total, "悬赏托管", f"help:{cid}"):
                db.rollback()
                return err("余额不足，发布未生效")
            c.platform_in(h_total, "悬赏托管入账", f"help:{cid}")
        db.execute("INSERT INTO help_req (content_id,reward,quota,taken,deadline,escrowed,amount_total,settled)"
                   " VALUES (?,?,?,0,?,?,?,0)",
                   (cid, h_unit, h_quota, h_deadline, escrowed, h_total))
    db.commit()
    if cat["form"] == "help" and h_total > 0:
        c.notify(g.user["id"], "notice", "悬赏已托管",
                 f"已托管 ¥{h_total:.2f}（{h_quota} 人 × ¥{h_unit:.2f}），到期未被接满将退回余额。", f"c:{cid}")
    return ok(cid=cid, need_escrow=False, audited=(audit == "online"),
              amount_total=h_total, msg="已发布" if audit == "online" else "已提交，等待审核")


@api_bp.post("/upload")
def upload():
    if not need_user():
        return err("未登录", 401)
    c = core()
    f = request.files.get("file")
    if not f or not f.filename:
        return err("没有文件")
    ext = f.filename.rsplit(".", 1)[-1].lower()
    if ext not in c.ALLOWED_EXT:
        return err("仅支持 png/jpg/jpeg/gif/webp")
    name = f"{uuid.uuid4().hex}.{ext}"
    f.save(os.path.join(c.UPLOAD_DIR, name))
    return ok(name=name, url=f"/static/uploads/{name}")


# ---------------- 还价 ----------------
@api_bp.post("/content/<int:cid>/offer")
def offer_create(cid):
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    d = body()
    row = db.execute("SELECT * FROM contents WHERE id=? AND audit='online'", (cid,)).fetchone()
    if not row:
        return err("内容不存在", 404)
    if row["user_id"] == g.user["id"]:
        return err("不能对自己的内容还价")
    if row["status"] != "open":
        return err("内容已结束")
    scope = c.offer_scope(row, int(d.get("sku_id") or 0))
    if not scope:
        return err("该内容暂不支持还价")
    try:
        price = round(float(d.get("price")), 2)
    except (TypeError, ValueError):
        return err("请输入有效金额")
    if price < scope["min"] or price > scope["max"]:
        return err("还价需在 ¥%.2f ~ ¥%.2f 之间" % (scope["min"], scope["max"]))
    if c.offer_quota(g.user["id"], cid) <= 0:
        return err("24 小时内最多还价 3 次")
    if row["form"] == "help":
        h = scope["h"]
        if h["taken"] >= h["quota"]:
            return err("名额已满")
        if db.execute("SELECT 1 FROM help_orders WHERE content_id=? AND helper_id=? "
                      "AND status IN ('working','submitted')", (cid, g.user["id"])).fetchone():
            return err("你已在履约中，无需还价")
    note = (d.get("note") or "").strip()[:60]
    if note:
        safe, msg = wxmini.sec_check(db, note, g.user["wx_openid"] or "")
        if not safe:
            return err(msg)
    conv = c.deal_conv(row, g.user["id"])
    db.execute("UPDATE offers SET status='superseded', responded_at=? WHERE content_id=? AND from_id=? AND status='open'",
               (now(), cid, g.user["id"]))
    cur = db.execute("INSERT INTO offers (content_id,sku_id,from_id,to_id,form,price,base_price,status,note,conv_id,"
                     "created_at,expire_at) VALUES (?,?,?,?,?,?,?,'open',?,?,?,?)",
                     (cid, scope["sku"]["id"] if scope["sku"] else 0, g.user["id"], row["user_id"], row["form"],
                      price, scope["base"], note, conv["id"], now(),
                      (datetime.now() + timedelta(hours=c.OFFER_TTL_HOURS)).strftime("%Y-%m-%d %H:%M:%S")))
    oid = cur.lastrowid
    db.commit()
    bodytext = f"{g.user['nickname']} 还价 ¥{price:.2f}" + (f"（{note}）" if note else "") \
               + f"，24 小时内有效。还剩 {c.offer_quota(g.user['id'], cid)} 次还价机会"
    c.post_msg(conv["id"], 0, bodytext, {"t": "offer", "id": oid})
    return ok(offer_id=oid, quota=c.offer_quota(g.user["id"], cid))


@api_bp.post("/offer/<int:oid>/accept")
def offer_accept(oid):
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    f = db.execute("SELECT * FROM offers WHERE id=?", (oid,)).fetchone()
    if not f:
        return err("还价不存在", 404)
    if f["to_id"] != g.user["id"] and g.user["role"] != "admin":
        return err("没有权限", 403)
    row = db.execute("SELECT * FROM contents WHERE id=?", (f["content_id"],)).fetchone()
    if f["status"] != "open":
        return err("该还价已处理或已过期")
    if row["status"] != "open":
        db.execute("UPDATE offers SET status='rejected', responded_at=? WHERE id=?", (now(), oid))
        db.commit()
        return err("内容已结束")

    if f["form"] == "trade":
        sku = db.execute("SELECT * FROM skus WHERE id=?", (f["sku_id"],)).fetchone()
        if not sku or sku["stock"] < 1:
            db.execute("UPDATE offers SET status='rejected', responded_at=? WHERE id=?", (now(), oid))
            db.commit()
            return err("库存不足，已自动拒绝")
        new_oid = c.create_trade_order(row, sku, f["from_id"], 1, price=f["price"])
        if not new_oid:
            return err("下单失败，库存不足")
        db.execute("UPDATE offers SET status='accepted', order_id=?, responded_at=? WHERE id=?", (new_oid, now(), oid))
        db.execute("UPDATE offers SET status='superseded', responded_at=? WHERE content_id=? AND status='open' AND id<>?",
                   (now(), f["content_id"], oid))
        db.commit()
        o = db.execute("SELECT * FROM orders WHERE id=?", (new_oid,)).fetchone()
        c.post_msg(f["conv_id"], 0,
                   f"卖家同意了还价，已按 ¥{o['amount']:.2f} 生成订单，请买家在 {c.ORDER_EXPIRE_MIN} 分钟内付款",
                   {"t": "order", "id": new_oid})
        return ok(order_id=new_oid, amount=money(o["amount"]))

    h = db.execute("SELECT * FROM help_req WHERE content_id=?", (f["content_id"],)).fetchone()
    if not h:
        return err("求助不存在", 404)
    if h["taken"] >= h["quota"]:
        return err("名额已满")
    already = money(h["reward"]) if h["escrowed"] else 0.0
    delta = round(f["price"] - already, 2)
    if delta > 0:
        w = c.ensure_wallet(g.user["id"])
        if w["available"] + 1e-9 < delta:
            return err("余额不足，需再托管 ¥%.2f，请先充值" % delta)
        c.to_frozen(g.user["id"], delta, "悬赏加价补足", f"offer:{oid}")
    db.execute("UPDATE help_req SET reward=?, escrowed=1 WHERE content_id=?", (f["price"], f["content_id"]))
    cur = db.execute("INSERT INTO help_orders (content_id,helper_id,status,created_at) VALUES (?,?,'working',?)",
                     (f["content_id"], f["from_id"], now()))
    hid = cur.lastrowid
    db.execute("UPDATE help_req SET taken = taken + 1 WHERE content_id=?", (f["content_id"],))
    db.execute("UPDATE offers SET status='accepted', help_id=?, responded_at=? WHERE id=?", (hid, now(), oid))
    db.execute("UPDATE offers SET status='superseded', responded_at=? WHERE content_id=? AND status='open' AND id<>?",
               (now(), f["content_id"], oid))
    db.commit()
    c.post_msg(f["conv_id"], 0,
               f"发布者同意了还价，报酬按 ¥{f['price']:.2f} 托管，接单成功，请开始履约",
               {"t": "help", "id": hid})
    return ok(help_id=hid)


@api_bp.post("/offer/<int:oid>/reject")
def offer_reject(oid):
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    f = db.execute("SELECT * FROM offers WHERE id=?", (oid,)).fetchone()
    if not f:
        return err("还价不存在", 404)
    if f["to_id"] != g.user["id"] and g.user["role"] != "admin":
        return err("没有权限", 403)
    if f["status"] == "open":
        note = (body().get("note") or "").strip()[:60] or f["note"]
        db.execute("UPDATE offers SET status='rejected', note=?, responded_at=? WHERE id=?", (note, now(), oid))
        db.commit()
        c.post_msg(f["conv_id"], 0, "对方不同意你的还价，可重新还价（24 小时内最多 3 次）",
                   {"t": "offer", "id": oid})
    return ok()


@api_bp.post("/offer/<int:oid>/cancel")
def offer_cancel(oid):
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    f = db.execute("SELECT * FROM offers WHERE id=?", (oid,)).fetchone()
    if not f:
        return err("还价不存在", 404)
    if f["from_id"] == g.user["id"] and f["status"] == "open":
        db.execute("UPDATE offers SET status='cancelled', responded_at=? WHERE id=?", (now(), oid))
        db.commit()
        c.post_msg(f["conv_id"], 0, "还价已撤回", {"t": "offer", "id": oid})
    return ok()


# ---------------- 下单 / 支付 / 履约 ----------------
@api_bp.post("/order")
def order_create():
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    d = body()
    cid = int(d.get("content_id") or 0)
    row = db.execute("SELECT * FROM contents WHERE id=? AND audit='online' AND status='open'", (cid,)).fetchone()
    if not row or row["user_id"] == g.user["id"]:
        return err("商品不可购买")
    sku = db.execute("SELECT * FROM skus WHERE id=?", (int(d.get("sku_id") or 0),)).fetchone()
    if not sku or sku["content_id"] != cid:
        return err("规格不存在")
    qty = max(1, int(d.get("qty") or 1))
    if sku["stock"] < qty:
        return err("库存不足")
    oid = c.create_trade_order(row, sku, g.user["id"], qty)
    if not oid:
        return err("库存不足")
    o = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    c.order_say(o, f"{g.user['nickname']} 已拍下「{row['title'][:20]}」×{qty}，订单金额 ¥{o['amount']:.2f}，等待买家付款",
                with_card=True)
    return ok(order_id=oid, amount=money(o["amount"]))


def order_view(o):
    return {"id": o["id"], "amount": money(o["amount"]), "fee": money(o["fee"]),
            "status": o["status"], "qty": o["qty"], "created_at": o["created_at"][:16],
            "content_id": o["content_id"], "title": o["title"] if "title" in o.keys() else "",
            "buyer_id": o["buyer_id"], "seller_id": o["seller_id"]}


@api_bp.get("/order/<int:oid>")
def order_get(oid):
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    o = db.execute("SELECT o.*, c.title, s.nickname AS seller_name, b.nickname AS buyer_name "
                   "FROM orders o JOIN contents c ON c.id=o.content_id "
                   "JOIN users s ON s.id=o.seller_id JOIN users b ON b.id=o.buyer_id WHERE o.id=?", (oid,)).fetchone()
    if not o:
        return err("订单不存在", 404)
    if g.user["id"] not in (o["buyer_id"], o["seller_id"]) and g.user["role"] != "admin":
        return err("没有权限", 403)
    d = order_view(o)
    d.update({"seller_name": o["seller_name"], "buyer_name": o["buyer_name"],
              "is_buyer": o["buyer_id"] == g.user["id"],
              "balance": money(c.ensure_wallet(g.user["id"])["available"]),
              "wx_pay": bool(g.user["wx_openid"]) and wxmini.mini_pay_ready(db),
              "expire_at": o["expire_at"]})
    return ok(data=d)


@api_bp.post("/order/<int:oid>/pay")
def order_pay(oid):
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    o = db.execute("SELECT o.*, c.title FROM orders o JOIN contents c ON c.id=o.content_id WHERE o.id=?", (oid,)).fetchone()
    if not o:
        return err("订单不存在", 404)
    if o["buyer_id"] != g.user["id"]:
        return err("只有买家能付款", 403)
    if o["status"] != "unpaid":
        return err("订单不是待付款状态")
    channel = body().get("channel") or "sandbox"
    if channel == "balance":
        if not c.debit(g.user["id"], o["amount"], "购买商品", f"order:{oid}"):
            return err("余额不足")
        c.platform_in(o["amount"], "货款入账(余额)", f"order:{oid}")
        db.execute("UPDATE orders SET status='paid', paid_at=? WHERE id=?", (now(), oid))
        db.execute("UPDATE skus SET sold = sold + ? WHERE id=?", (o["qty"], o["sku_id"]))
        db.commit()
        c.order_say(o, f"买家已用余额付款 ¥{o['amount']:.2f}，货款由平台托管。请卖家尽快交付")
        return ok(paid=True, amount=money(o["amount"]))

    openid = g.user["wx_openid"] or ""
    if channel in ("jsapi", "wechat"):
        if not openid:
            return err("当前账号未绑定微信，请先用微信登录后再支付")
        channel = "jsapi"
    no = c.create_payment("order", oid, o["amount"], channel)
    try:
        res = pays.create_channel_payment(db, channel, no, o["amount"], f"校园集市-{o['title']}",
                                          c.base_url(), openid=openid)
    except Exception as e:
        db.execute("UPDATE payments SET status='failed', raw=? WHERE out_trade_no=?", (str(e)[:500], no))
        db.commit()
        return err(f"拉起支付失败：{e}")
    if res["mode"] == "instant":
        c.complete_payment(no, "SANDBOX", "sandbox")
        return ok(paid=True, amount=money(o["amount"]), channel="sandbox")
    if res["mode"] == "jsapi":
        return ok(paid=False, mode="jsapi", params=res["params"], out_trade_no=no,
                  tip="调起微信支付，支付成功后回调自动落账")
    return ok(paid=False, mode=res["mode"], action=res.get("action"), params=res.get("params"),
              code_url=res.get("code_url"), out_trade_no=no)


@api_bp.post("/order/<int:oid>/action")
def order_action(oid):
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    d = body()
    act = d.get("action")
    o = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    if not o:
        return err("订单不存在", 404)
    is_buyer, is_seller = o["buyer_id"] == g.user["id"], o["seller_id"] == g.user["id"]
    if not (is_buyer or is_seller):
        return err("没有权限", 403)
    if act == "ship" and is_seller and o["status"] == "paid":
        db.execute("UPDATE orders SET status='shipped' WHERE id=?", (oid,))
        db.commit()
        o = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        c.order_say(o, "卖家已标记待交付，请约定时间地点；收到后点「确认履约完毕」")
        return ok(msg="已标记待交付")
    if act == "confirm" and is_buyer and o["status"] in ("paid", "shipped"):
        c.finish_order(oid)
        return ok(msg="已确认履约完毕")
    return err("当前状态不允许该操作")


@api_bp.post("/help/<int:cid>/take")
def help_take(cid):
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    h = db.execute("SELECT * FROM help_req WHERE content_id=?", (cid,)).fetchone()
    row = db.execute("SELECT * FROM contents WHERE id=?", (cid,)).fetchone()
    if not h or not row:
        return err("求助不存在", 404)
    if row["user_id"] == g.user["id"]:
        return err("不能接自己的求助")
    if not h["escrowed"] and h["reward"] > 0:
        return err("该悬赏尚未托管")
    if h["taken"] >= h["quota"]:
        return err("名额已满")
    if db.execute("SELECT 1 FROM help_orders WHERE content_id=? AND helper_id=?", (cid, g.user["id"])).fetchone():
        return err("你已经接过这条求助")
    cur = db.execute("INSERT INTO help_orders (content_id,helper_id,status,created_at) VALUES (?,?,'working',?)",
                     (cid, g.user["id"], now()))
    hid = cur.lastrowid
    db.execute("UPDATE help_req SET taken = taken + 1 WHERE content_id=?", (cid,))
    db.commit()
    ho = db.execute("SELECT * FROM help_orders WHERE id=?", (hid,)).fetchone()
    c.help_say(ho, f"{g.user['nickname']} 接单成功，已开始履约「{row['title'][:20]}」"
                   + (f"，报酬 ¥{h['reward']:.2f}（平台托管）" if h["reward"] > 0 else "，纯互助无报酬"),
                with_card=True)
    return ok(help_id=hid)


@api_bp.post("/help/order/<int:hid>/action")
def help_action(hid):
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    act = body().get("action")
    ho = db.execute("SELECT * FROM help_orders WHERE id=?", (hid,)).fetchone()
    if not ho:
        return err("求助单不存在", 404)
    row = db.execute("SELECT * FROM contents WHERE id=?", (ho["content_id"],)).fetchone()
    if act == "submit" and ho["helper_id"] == g.user["id"] and ho["status"] == "working":
        db.execute("UPDATE help_orders SET status='submitted', submitted_at=? WHERE id=?", (now(), hid))
        db.commit()
        ho = db.execute("SELECT * FROM help_orders WHERE id=?", (hid,)).fetchone()
        c.help_say(ho, "帮助者已提交完成，请发布者核对后点「确认履约完毕」；72 小时未处理自动结算")
        return ok(msg="已提交")
    if act == "confirm" and row["user_id"] == g.user["id"] and ho["status"] == "submitted":
        c.finish_help(hid)
        return ok(msg="已确认，报酬已结算")
    if act == "dispute" and row["user_id"] == g.user["id"] and ho["status"] == "submitted":
        db.execute("UPDATE help_orders SET status='working' WHERE id=?", (hid,))
        db.commit()
        c.notify(ho["helper_id"], "aftersale", "发布者提出异议",
                 f"「{row['title']}」进入协商，报酬保持冻结", f"help:{row['id']}")
        return ok(msg="已提出异议")
    return err("当前状态不允许该操作")


# ---------------- 消息 ----------------
@api_bp.get("/msgs")
def msgs():
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    uid = g.user["id"]
    pin = c.msg_pin(uid)
    convs = db.execute("SELECT cv.*, (SELECT COUNT(*) FROM messages m WHERE m.conv_id=cv.id AND m.is_read=0 "
                       "AND m.sender_id<>?) AS unread FROM conversations cv WHERE cv.user_a=? OR cv.user_b=? "
                       "ORDER BY cv.last_at DESC", (uid, uid, uid)).fetchall()
    others = [{"id": x["id"], "kind": x["kind"], "title": x["title"] or "会话",
               "last": x["last_msg"] or "", "time": x["last_at"][5:16] if x["last_at"] else "",
               "unread": x["unread"] or 0} for x in convs if x["kind"] != "deal"]
    deals = [{"id": x["id"], "kind": x["kind"], "title": x["title"] or "会话",
              "last": x["last_msg"] or "", "time": x["last_at"][5:16] if x["last_at"] else "",
              "unread": x["unread"] or 0} for x in convs if x["kind"] == "deal"]
    return ok(
        orders=[{"id": o["id"], "title": o["title"], "amount": money(o["amount"]), "qty": o["qty"],
                 "status": o["status"], "is_buyer": o["buyer_id"] == uid,
                 "peer": o["seller_name"] if o["buyer_id"] == uid else o["buyer_name"],
                 "conv_id": c.deal_conv_id(o["content_id"], o["owner_id"], o["buyer_id"])}
                for o in pin["orders"]],
        helps=[{"id": h["id"], "title": h["title"], "status": h["status"], "helper_name": h["helper_name"],
                "is_helper": h["helper_id"] == uid, "is_owner": h["owner_id"] == uid,
                "conv_id": c.deal_conv_id(h["content_id"], h["owner_id"], h["helper_id"])}
               for h in pin["helps"]],
        offers=[{"id": f["id"], "title": f["title"], "price": money(f["price"]), "base": money(f["base_price"]),
                 "from_name": f["from_name"], "conv_id": f["conv_id"]} for f in pin["offers"]],
        deals=deals, others=others)


@api_bp.get("/msg/<int:cid>")
def chat(cid):
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    conv = db.execute("SELECT * FROM conversations WHERE id=?", (cid,)).fetchone()
    if not conv or g.user["id"] not in (conv["user_a"], conv["user_b"]):
        return err("会话不存在", 404)
    db.execute("UPDATE messages SET is_read=1 WHERE conv_id=? AND sender_id<>?", (cid, g.user["id"]))
    db.commit()
    msgs = []
    for m in db.execute("SELECT m.*, u.nickname FROM messages m LEFT JOIN users u ON u.id=m.sender_id "
                        "WHERE m.conv_id=? ORDER BY m.id LIMIT 200", (cid,)).fetchall():
        cv = c.card_view(m["card"], g.user["id"])
        card = None
        if cv:
            if cv["t"] == "order":
                o = cv["o"]
                card = {"t": "order", "id": o["id"], "title": o["title"], "amount": money(o["amount"]),
                        "status": o["status"], "is_buyer": cv["is_buyer"], "is_seller": cv["is_seller"],
                        "qty": o["qty"]}
            elif cv["t"] == "help":
                ho = cv["ho"]
                card = {"t": "help", "id": ho["id"], "title": ho["title"], "status": ho["status"],
                        "reward": money(cv["h"]["reward"]) if cv["h"] else 0,
                        "helper": ho["helper_name"], "is_helper": cv["is_helper"], "is_owner": cv["is_owner"]}
            elif cv["t"] == "offer":
                f = cv["f"]
                card = {"t": "offer", "id": f["id"], "title": f["title"], "price": money(f["price"]),
                        "base": money(f["base_price"]), "status": f["status"],
                        "is_from": cv["is_from"], "is_to": cv["is_to"], "content_id": f["content_id"]}
        msgs.append({"id": m["id"], "me": m["sender_id"] == g.user["id"],
                     "system": m["sender_id"] == 0, "body": m["body"], "card": card,
                     "time": m["created_at"][5:16]})
    return ok(conv={"id": conv["id"], "kind": conv["kind"], "title": conv["title"] or "会话",
                    "can_reply": conv["kind"] in ("private", "aftersale", "deal")},
              msgs=msgs)


@api_bp.post("/msg/<int:cid>")
def chat_send(cid):
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    conv = db.execute("SELECT * FROM conversations WHERE id=?", (cid,)).fetchone()
    if not conv or g.user["id"] not in (conv["user_a"], conv["user_b"]):
        return err("会话不存在", 404)
    if conv["kind"] not in ("private", "aftersale", "deal"):
        return err("该通知不可回复")
    text = (body().get("body") or "").strip()
    if not text:
        return err("消息为空")
    safe, msg = wxmini.sec_check(db, text, g.user["wx_openid"] or "")
    if not safe:
        return err(msg)
    db.execute("INSERT INTO messages (conv_id,sender_id,body,is_read,created_at) VALUES (?,?,?,0,?)",
               (cid, g.user["id"], text[:500], now()))
    db.execute("UPDATE conversations SET last_msg=?, last_at=? WHERE id=?", (text[:40], now(), cid))
    db.commit()
    return ok()


@api_bp.post("/msg/start/<int:uid>")
def msg_start(uid):
    if not need_user():
        return err("未登录", 401)
    c = core()
    if uid == g.user["id"]:
        return err("不能私信自己")
    conv = c.get_or_make_conv("private", g.user["id"], uid, f"与 {g.user['nickname']} 的会话", "")
    return ok(conv_id=conv["id"])


# ---------------- 我的 ----------------
@api_bp.get("/my/contents")
def my_contents():
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    rows = db.execute("SELECT c.*, (SELECT MIN(price) FROM skus s WHERE s.content_id=c.id) AS min_price,"
                      " (SELECT reward FROM help_req h WHERE h.content_id=c.id) AS reward "
                      "FROM contents c WHERE c.user_id=? ORDER BY c.id DESC", (g.user["id"],)).fetchall()
    t = datetime.now()
    out = []
    for r in rows:
        cd = 0
        if r["bumped_at"]:
            try:
                cd = int(c.BUMP_COOLDOWN_MIN - (t - datetime.strptime(r["bumped_at"], "%Y-%m-%d %H:%M:%S")).total_seconds() / 60)
            except ValueError:
                cd = 0
        has_value = (r["form"] == "trade" and (r["min_price"] or 0) > 0) or \
                    (r["form"] == "help" and (r["reward"] or 0) > 0)
        out.append({"id": r["id"], "form": r["form"], "form_cn": c.FORMS.get(r["form"], ""),
                    "body": r["body"] or r["title"], "audit": r["audit"], "status": r["status"],
                    "price": money(r["min_price"]), "reward": money(r["reward"]),
                    "time": r["created_at"][5:16],
                    "can_bump": bool(has_value and r["audit"] == "online" and r["status"] == "open" and max(0, cd) == 0),
                    "cooldown": max(0, cd)})
    return ok(items=out)


@api_bp.post("/content/<int:cid>/bump")
def bump(cid):
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    r = db.execute("SELECT * FROM contents WHERE id=? AND user_id=?", (cid, g.user["id"])).fetchone()
    if not r:
        return err("内容不存在", 403)
    if r["audit"] != "online" or r["status"] != "open":
        return err("内容未上线或已结束")
    if r["bumped_at"]:
        try:
            gap = (datetime.now() - datetime.strptime(r["bumped_at"], "%Y-%m-%d %H:%M:%S")).total_seconds() / 60
            if gap < c.BUMP_COOLDOWN_MIN:
                return err(f"刚刷新过，{int(c.BUMP_COOLDOWN_MIN - gap) + 1} 分钟后再试")
        except ValueError:
            pass
    db.execute("UPDATE contents SET bumped_at=? WHERE id=?", (now(), cid))
    db.commit()
    return ok()

# ================= 钱包 / 订单 / 求助 / 设置 / 合伙人 =================
@api_bp.get("/wallet")
def wallet():
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    uid = g.user["id"]
    w = c.ensure_wallet(uid)
    logs = [{"id": x["id"], "type": x["direction"], "amount": money(x["amount"]),
             "kind": x["kind"], "time": x["created_at"][5:16]}
            for x in db.execute("SELECT * FROM wallet_logs WHERE user_id=? ORDER BY id DESC LIMIT 50", (uid,)).fetchall()]
    wd = [{"id": x["id"], "amount": money(x["amount"]), "channel": x["channel"], "status": x["status"],
           "time": x["created_at"][:16]}
          for x in db.execute("SELECT * FROM withdrawals WHERE user_id=? ORDER BY id DESC LIMIT 20", (uid,)).fetchall()]
    chans = [{"k": y["key"], "name": y["label"], "desc": y["desc"]} for y in pays.channels(db)]
    return ok(available=money(w["available"]), frozen=money(w["frozen"]),
              realname=g.user["realname"] or "", logs=logs, withdrawals=wd, channels=chans)


@api_bp.post("/wallet/recharge")
def recharge():
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    d = body()
    try:
        amount = round(float(d.get("amount")), 2)
    except (TypeError, ValueError):
        return err("金额不合法")
    if amount <= 0 or amount > 500:
        return err("充值金额需在 0.01 到 500 元之间")
    channel = d.get("channel") or "sandbox"
    openid = g.user["wx_openid"] or ""
    if channel in ("jsapi", "wechat"):
        if not openid:
            return err("当前账号未绑定微信，请先用微信登录")
        channel = "jsapi"
    no = c.create_payment("recharge", g.user["id"], amount, channel)
    try:
        res = pays.create_channel_payment(db, channel, no, amount, "校园集市-余额充值",
                                          c.base_url(), openid=openid)
    except Exception as e:
        db.execute("UPDATE payments SET status='failed', raw=? WHERE out_trade_no=?", (str(e)[:500], no))
        db.commit()
        return err(f"拉起支付失败：{e}")
    if res["mode"] == "instant":
        c.complete_payment(no, "SANDBOX", "sandbox")
        return ok(paid=True, amount=amount)
    if res["mode"] == "jsapi":
        return ok(paid=False, mode="jsapi", params=res["params"], out_trade_no=no)
    return ok(paid=False, mode=res["mode"], action=res.get("action"), params=res.get("params"),
              code_url=res.get("code_url"), out_trade_no=no)


@api_bp.post("/wallet/withdraw")
def withdraw():
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    d = body()
    try:
        amount = round(float(d.get("amount")), 2)
    except (TypeError, ValueError):
        return err("金额不合法")
    w = c.ensure_wallet(g.user["id"])
    if not g.user["realname"]:
        return err("提现需先在设置里填写真实姓名")
    if amount < 1 or amount > w["available"]:
        return err("提现金额不合法或超过可用余额")
    db.execute("INSERT INTO withdrawals (user_id,amount,channel,status,created_at) VALUES (?,?,?,'pending',?)",
               (g.user["id"], amount, d.get("channel") or "wechat", now()))
    db.execute("UPDATE wallets SET available = available - ?, frozen = frozen + ? WHERE user_id=?",
               (amount, amount, g.user["id"]))
    db.commit()
    c.wlog(g.user["id"], "freeze", amount, "提现冻结", "withdraw")
    return ok(msg="提现申请已提交，等待审核（T+1）")


@api_bp.get("/orders")
def orders():
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    role = request.args.get("role", "buy")
    field = "buyer_id" if role == "buy" else "seller_id"
    other = "seller_id" if role == "buy" else "buyer_id"
    rows = db.execute(f"SELECT o.*, c.title, u.nickname AS other FROM orders o "
                      f"JOIN contents c ON c.id=o.content_id JOIN users u ON u.id=o.{other} "
                      f"WHERE o.{field}=? ORDER BY o.id DESC", (g.user["id"],)).fetchall()
    revd = {x["ref_id"] for x in db.execute(
        "SELECT ref_id FROM reviews WHERE kind='order' AND from_id=?", (g.user["id"],)).fetchall()}
    return ok(items=[{"id": x["id"], "title": x["title"], "amount": money(x["amount"]),
                      "qty": x["qty"], "status": x["status"], "other": x["other"],
                      "reviewed": x["id"] in revd,
                      "time": x["created_at"][5:16]} for x in rows])


@api_bp.get("/my/helps")
def my_helps():
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    uid = g.user["id"]
    mine = db.execute("SELECT c.*, h.reward, h.quota, h.taken FROM contents c "
                      "JOIN help_req h ON h.content_id=c.id WHERE c.user_id=? ORDER BY c.id DESC", (uid,)).fetchall()
    took = db.execute("SELECT ho.*, c.title, c.id AS cid, h.reward FROM help_orders ho "
                      "JOIN contents c ON c.id=ho.content_id JOIN help_req h ON h.content_id=c.id "
                      "WHERE ho.helper_id=? ORDER BY ho.id DESC", (uid,)).fetchall()
    revd = {x["ref_id"] for x in db.execute(
        "SELECT ref_id FROM reviews WHERE kind='help' AND from_id=?", (uid,)).fetchall()}
    return ok(
        mine=[{"id": x["id"], "title": x["title"], "reward": money(x["reward"]),
               "taken": x["taken"], "quota": x["quota"], "status": x["status"]} for x in mine],
        took=[{"id": x["id"], "cid": x["cid"], "title": x["title"], "reward": money(x["reward"]),
               "status": x["status"], "reviewed": x["id"] in revd} for x in took])


@api_bp.post("/settings/profile")
def settings_profile():
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    d = body()
    nickname = (d.get("nickname") or "").strip()
    realname = (d.get("realname") or "").strip()
    phone = (d.get("phone") or "").strip()
    if nickname and not (2 <= len(nickname) <= 20):
        return err("昵称需 2-20 个字")
    if nickname and nickname != g.user["nickname"]:
        db.execute("UPDATE users SET nickname=? WHERE id=?", (nickname, g.user["id"]))
        if g.user["wx_openid"]:
            db.execute("UPDATE users SET username=? WHERE id=?",
                       (c._uniq_username(db, nickname), g.user["id"]))
    db.execute("UPDATE users SET realname=?, phone=? WHERE id=?", (realname, phone, g.user["id"]))
    db.commit()
    u = db.execute("SELECT * FROM users WHERE id=?", (g.user["id"],)).fetchone()
    return ok(user=user_view(u))


@api_bp.post("/settings/password")
def settings_password():
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    from werkzeug.security import check_password_hash, generate_password_hash
    d = body()
    old, new, new2 = d.get("old") or "", d.get("new") or "", d.get("new2") or ""
    if g.user["pwd_set"] and not check_password_hash(g.user["password_hash"], old):
        return err("原密码不对")
    if len(new) < 6:
        return err("新密码至少 6 位")
    if new != new2:
        return err("两次输入不一致")
    db.execute("UPDATE users SET password_hash=?, pwd_set=1 WHERE id=?",
               (generate_password_hash(new), g.user["id"]))
    db.commit()
    return ok(msg="密码已设置")


@api_bp.get("/partner")
def partner_list():
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    rows = db.execute("SELECT * FROM partners WHERE user_id=? ORDER BY id DESC", (g.user["id"],)).fetchall()
    return ok(items=[{"id": x["id"], "name": x["name"], "subcat": x["subcat"] or "",
                      "intro": x["intro"] or "", "url": x["url"], "status": x["status"]} for x in rows],
              is_partner=g.user["role"] in ("partner", "admin"))


@api_bp.post("/partner")
def partner_apply():
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    d = body()
    name = (d.get("name") or "").strip()
    url = (d.get("url") or "").strip()
    if not name or not url.startswith("https://"):
        return err("名称必填，地址必须是 https 开头")
    db.execute("INSERT INTO partners (user_id,name,subcat,intro,url,status,school_id,created_at)"
               " VALUES (?,?,?,?,?,'pending',?,?)",
               (g.user["id"], name, d.get("subcat") or "", d.get("intro") or "", url,
                g.user["school_id"] or 0, now()))
    db.commit()
    contact = c.get_setting("admin_contact", "") or "管理员"
    return ok(msg=f"已提交，请联系管理员审核，管理员联系方式：{contact}", admin_contact=contact)


# ================= 评论 =================
@api_bp.get("/content/<int:cid>/comments")
def comments(cid):
    c = core()
    db = c.get_db()
    rows = db.execute("SELECT cm.*, u.nickname FROM comments cm JOIN users u ON u.id=cm.user_id "
                      "WHERE cm.content_id=? ORDER BY cm.id", (cid,)).fetchall()
    return ok(items=[{"id": x["id"], "nickname": x["nickname"], "body": x["body"],
                      "time": x["created_at"][5:16]} for x in rows])


@api_bp.post("/content/<int:cid>/comment")
def comment(cid):
    if not need_user():
        return err("未登录", 401)
    c = core()
    db = c.get_db()
    text = (body().get("body") or "").strip()
    if not text:
        return err("评论为空")
    safe, msg = wxmini.sec_check(db, text, g.user["wx_openid"] or "")
    if not safe:
        return err(msg)
    db.execute("INSERT INTO comments (content_id,user_id,body,created_at) VALUES (?,?,?,?)",
               (cid, g.user["id"], text[:300], now()))
    db.commit()
    return ok()


# ================= 管理后台 =================
def need_admin():
    return g.get("user") and g.user["role"] == "admin"


def need_staff():
    return g.get("user") and g.user["role"] in ("admin", "partner")


@api_bp.get("/admin/overview")
def admin_overview():
    if not need_staff():
        return err("需要管理权限", 403)
    c = core()
    db = c.get_db()
    tab = request.args.get("tab", "audit")
    is_admin = g.user["role"] == "admin"
    if not is_admin and tab not in ("content", "partner_all"):
        return err("合伙人只能看本校的内容与第三方接入", 403)
    # 合伙人只看自己归属学校
    cscope = "" if is_admin else " AND c.school_id=?"
    cargs = () if is_admin else (g.user["school_id"] or 0,)
    pscope = "" if is_admin else " AND IFNULL(p.school_id,0)=?"
    pargs = () if is_admin else (g.user["school_id"] or 0,)
    if not is_admin and not g.user["school_id"]:
        return err("你的账号还没有归属学校，请联系管理员设置后再进入治理台", 403)
    out = {"tab": tab}
    if tab == "audit":
        out["contents"] = [{"id": x["id"], "title": x["title"], "body": x["body"],
                            "nickname": x["nickname"], "cat": x["cat_name"], "form": x["form"],
                            "time": x["created_at"][5:16]}
                           for x in db.execute(
                               "SELECT c.*, u.nickname, cat.name AS cat_name FROM contents c "
                               "JOIN users u ON u.id=c.user_id JOIN categories cat ON cat.id=c.cat_id "
                               "WHERE c.audit='pending' ORDER BY c.id DESC").fetchall()]
    elif tab in ("pay", "audit", "users"):
        pass
    out["stats"] = {
        "pending": db.execute("SELECT COUNT(*) c FROM contents c WHERE c.audit='pending'" + cscope,
                              cargs).fetchone()["c"],
        "users": db.execute("SELECT COUNT(*) c FROM users").fetchone()["c"],
        "online": db.execute("SELECT COUNT(*) c FROM contents c WHERE c.audit='online'"
                             " AND c.status='open' AND IFNULL(c.visible,1)=1" + cscope,
                             cargs).fetchone()["c"],
        "gmv": money(db.execute("SELECT IFNULL(SUM(amount),0) s FROM orders "
                                "WHERE status IN ('paid','shipped','done')").fetchone()["s"]),
        "fee": money(db.execute("SELECT IFNULL(SUM(fee),0) s FROM orders WHERE status='done'").fetchone()["s"]),
    }
    if tab == "content":
        out["items"] = [{"id": x["id"], "title": x["title"], "cat": x["cat_name"],
                         "nickname": x["nickname"], "school": x["school_name"] or "",
                         "weight": x["weight"] if x["weight"] is not None else 100,
                         "visible": x["visible"], "status": x["status"]}
                        for x in db.execute(
                            "SELECT c.*, u.nickname, cat.name AS cat_name, s.name AS school_name "
                            "FROM contents c JOIN users u ON u.id=c.user_id "
                            "JOIN categories cat ON cat.id=c.cat_id "
                            "LEFT JOIN schools s ON s.id=c.school_id "
                            "WHERE c.audit='online' AND IFNULL(c.status,'open')<>'deleted'" + cscope +
                            " ORDER BY IFNULL(c.weight,100) ASC, c.id DESC LIMIT 100", cargs).fetchall()]
    if tab == "cats":
        out["cats"] = [{"id": x["id"], "name": x["name"], "ctype": x["ctype"], "form": x["form"],
                        "weight": x["weight"], "visible": x["visible"], "status": x["status"],
                        "cnt": x["cnt"]}
                       for x in db.execute("SELECT c.*, (SELECT COUNT(*) FROM contents x WHERE x.cat_id=c.id) AS cnt "
                                           "FROM categories c ORDER BY c.weight ASC, c.id").fetchall()]
    if tab == "users":
        out["users"] = [{"id": x["id"], "username": x["username"], "nickname": x["nickname"],
                         "role": x["role"], "status": x["status"], "college": x["college"] or ""}
                        for x in db.execute("SELECT * FROM users ORDER BY id").fetchall()]
    if tab == "withdraw":
        out["withdraws"] = [{"id": x["id"], "amount": money(x["amount"]), "nickname": x["nickname"],
                             "channel": x["channel"], "time": x["created_at"][:16]}
                            for x in db.execute("SELECT w.*, u.nickname FROM withdrawals w JOIN users u ON u.id=w.user_id "
                                                "WHERE w.status='pending' ORDER BY w.id DESC").fetchall()]
    if tab == "partner_all":
        out["partners"] = [{"id": x["id"], "name": x["name"], "url": x["url"], "subcat": x["subcat"] or "",
                            "intro": x["intro"] or "", "nickname": x["nickname"],
                            "school": x["school_name"] or "全站", "school_id": x["school_id"] or 0,
                            "weight": x["weight"], "visible": x["visible"], "status": x["status"],
                            "clicks": x["clicks"]}
                           for x in db.execute("SELECT p.*, u.nickname, s.name AS school_name "
                                               "FROM partners p JOIN users u ON u.id=p.user_id "
                                               "LEFT JOIN schools s ON s.id=p.school_id "
                                               "WHERE p.status<>'pending' AND p.status<>'rejected'" + pscope +
                                               " ORDER BY p.weight ASC, p.id ASC", pargs).fetchall()]
    if tab == "partner":
        out["partners"] = [{"id": x["id"], "name": x["name"], "url": x["url"],
                            "nickname": x["nickname"], "intro": x["intro"] or ""}
                           for x in db.execute("SELECT p.*, u.nickname FROM partners p JOIN users u ON u.id=p.user_id "
                                               "WHERE p.status='pending' ORDER BY p.id DESC").fetchall()]
    if tab == "dispute":
        out["disputes"] = [{"id": x["id"], "title": x["title"], "amount": money(x["amount"]),
                            "buyer": x["buyer"], "status": x["status"]}
                           for x in db.execute("SELECT o.*, c.title, u.nickname AS buyer FROM orders o "
                                               "JOIN contents c ON c.id=o.content_id JOIN users u ON u.id=o.buyer_id "
                                               "WHERE o.status='refunding' ORDER BY o.id DESC").fetchall()]
    if tab == "pay":
        conf = {}
        secrets = core().SECRET_KEYS
        for k in ["pay_sandbox_on", "pay_epay_on", "pay_epay_gateway", "pay_epay_pid", "pay_epay_key",
                  "pay_epay_type", "pay_wx_on", "pay_wx_appid", "pay_wx_mchid", "pay_wx_serial",
                  "pay_wx_apiv3", "pay_wx_keypath", "pay_wx_pubkeypath", "pay_wx_notify",
                  "pay_base_url", "wx_mini_appid", "wx_mini_secret", "pay_wx_mini_appid", "wx_mini_sec_on"]:
            v = wxmini.get_setting(db, k, "")
            # 密钥只在服务器：客户端只拿到"是否已配置"，永远不下发明文
            conf[k] = "" if k in secrets else v
        out["pay_set"] = {k: bool(wxmini.get_setting(db, k, "")) for k in secrets}
        out["pay"] = conf
    return ok(data=out)


@api_bp.post("/admin/audit/<kind>/<int:oid>")
def admin_audit(kind, oid):
    if not need_admin():
        return err("需要管理员权限", 403)
    c = core()
    db = c.get_db()
    d = body()
    okk = d.get("result") in ("ok", True, 1, "1")
    if kind == "content":
        db.execute("UPDATE contents SET audit=? WHERE id=?", ("online" if okk else "rejected", oid))
    elif kind == "partner":
        p = db.execute("SELECT * FROM partners WHERE id=?", (oid,)).fetchone()
        db.execute("UPDATE partners SET status=? WHERE id=?", ("online" if okk else "rejected", oid))
        if okk and p:
            db.execute("UPDATE users SET role='partner' WHERE id=? AND role='student'", (p["user_id"],))
    elif kind == "withdraw":
        w = db.execute("SELECT * FROM withdrawals WHERE id=?", (oid,)).fetchone()
        if w:
            if okk:
                db.execute("UPDATE withdrawals SET status='paid', handled_at=? WHERE id=?", (now(), oid))
                db.execute("UPDATE wallets SET frozen = frozen - ? WHERE user_id=?", (w["amount"], w["user_id"]))
                c.wlog(w["user_id"], "out", w["amount"], "提现到账", "withdraw")
            else:
                db.execute("UPDATE withdrawals SET status='rejected', handled_at=? WHERE id=?", (now(), oid))
                db.execute("UPDATE wallets SET frozen = frozen - ?, available = available + ? WHERE user_id=?",
                           (w["amount"], w["amount"], w["user_id"]))
                c.wlog(w["user_id"], "unfreeze", w["amount"], "提现驳回退回", "withdraw")
    else:
        return err("未知审核类型")
    db.execute("INSERT INTO audits (kind,target_id,result,reason,admin_id,created_at) VALUES (?,?,?,?,?,?)",
               (kind, oid, "ok" if okk else "no", d.get("reason") or "", g.user["id"], now()))
    db.commit()
    return ok()


@api_bp.post("/admin/content/<int:cid>/<action>")
def admin_content_action(cid, action):
    """内容管理：隐藏/显示、下架/上架、置顶/取消置顶（管理员全站，合伙人本校）"""
    if not (g.get("user") and g.user["role"] in ("admin", "partner")):
        return err("需要管理权限", 403)
    c = core()
    db = c.get_db()
    row = db.execute("SELECT * FROM contents WHERE id=?", (cid,)).fetchone()
    if not row:
        return err("内容不存在", 404)
    if g.user["role"] == "partner" and int(row["school_id"] or 0) != int(g.user["school_id"] or 0):
        return err("只能管理本校内容", 403)
    if action == "hide":
        db.execute("UPDATE contents SET visible=0 WHERE id=?", (cid,))
    elif action == "show":
        db.execute("UPDATE contents SET visible=1 WHERE id=?", (cid,))
    elif action == "off":
        db.execute("UPDATE contents SET status='closed' WHERE id=?", (cid,))
    elif action == "on":
        db.execute("UPDATE contents SET status='open' WHERE id=?", (cid,))
    elif action == "top":
        mn = db.execute("SELECT IFNULL(MIN(weight),100) m FROM contents").fetchone()["m"]
        db.execute("UPDATE contents SET weight=? WHERE id=?", (int(mn) - 10, cid))
    elif action == "untop":
        db.execute("UPDATE contents SET weight=100 WHERE id=?", (cid,))
    else:
        return err("未知操作")
    db.commit()
    return ok()


@api_bp.post("/admin/partner/<int:pid>/<action>")
def admin_partner_action(pid, action):
    """第三方接入：隐藏/显示、上架/下架、上移/下移 + 编辑（save）"""
    if not (g.get("user") and g.user["role"] in ("admin", "partner")):
        return err("需要管理权限", 403)
    c = core()
    db = c.get_db()
    p = db.execute("SELECT * FROM partners WHERE id=?", (pid,)).fetchone()
    if not p:
        return err("接入不存在", 404)
    if g.user["role"] == "partner" and int(p["school_id"] or 0) != int(g.user["school_id"] or 0):
        return err("只能管理本校的第三方接入", 403)
    if action == "save":
        d = body()
        name = str(d.get("name") or p["name"]).strip()[:40]
        subcat = str(d.get("subcat") or "").strip()[:20]
        intro = str(d.get("intro") or "").strip()[:200]
        url = str(d.get("url") or "").strip()[:300]
        try:
            weight = int(d.get("weight") if d.get("weight") is not None else p["weight"])
        except (TypeError, ValueError):
            weight = 100
        visible = 1 if d.get("visible", p["visible"]) in (1, True, "1", "true") else 0
        status = p["status"]
        if p["status"] in ("online", "off"):
            status = "online" if d.get("status", p["status"]) in ("online", "on", 1, "1", True) else "off"
        school_id = p["school_id"]
        if g.user["role"] == "admin" and d.get("school_id") not in (None, ""):
            try:
                school_id = int(d.get("school_id"))
            except (TypeError, ValueError):
                school_id = p["school_id"]
        db.execute("UPDATE partners SET name=?, subcat=?, intro=?, url=?, weight=?, visible=?,"
                   " status=?, school_id=? WHERE id=?",
                   (name, subcat, intro, url, weight, visible, status, school_id, pid))
        db.commit()
        return ok()
    if action in ("up", "down"):
        scope = "" if g.user["role"] == "admin" else " AND IFNULL(school_id,0)=?"
        args = () if g.user["role"] == "admin" else (g.user["school_id"] or 0,)
        ids = [r["id"] for r in db.execute(
            "SELECT id FROM partners WHERE status<>'pending' AND status<>'rejected'" + scope +
            " ORDER BY weight ASC, id ASC", args).fetchall()]
        if pid not in ids:
            return err("该接入还没上架")
        i = ids.index(pid)
        j = i - 1 if action == "up" else i + 1
        if j < 0 or j >= len(ids):
            return err("已经到头了")
        ids[i], ids[j] = ids[j], ids[i]
        for n, pid_ in enumerate(ids, start=1):
            db.execute("UPDATE partners SET weight=? WHERE id=?", (n * 10, pid_))
    elif action == "hide":
        db.execute("UPDATE partners SET visible=0 WHERE id=?", (pid,))
    elif action == "show":
        db.execute("UPDATE partners SET visible=1 WHERE id=?", (pid,))
    elif action == "on":
        db.execute("UPDATE partners SET status='online' WHERE id=?", (pid,))
    elif action == "off":
        db.execute("UPDATE partners SET status='off' WHERE id=?", (pid,))
    else:
        return err("未知操作")
    db.commit()
    return ok()


@api_bp.post("/admin/partners/batch")
def admin_partners_batch():
    """一键：管理员作用于全部学校，合伙人只作用于自己归属学校"""
    if not (g.get("user") and g.user["role"] in ("admin", "partner")):
        return err("需要管理权限", 403)
    c = core()
    db = c.get_db()
    action = (body().get("action") or "")
    scope = "" if g.user["role"] == "admin" else " AND IFNULL(school_id,0)=?"
    args = [] if g.user["role"] == "admin" else [g.user["school_id"] or 0]
    sql = {"on_all": "UPDATE partners SET status='online' WHERE status<>'pending' AND status<>'rejected'",
           "off_all": "UPDATE partners SET status='off' WHERE status<>'pending' AND status<>'rejected'",
           "show_all": "UPDATE partners SET visible=1 WHERE 1=1",
           "hide_all": "UPDATE partners SET visible=0 WHERE 1=1"}.get(action)
    if not sql:
        return err("未知操作")
    db.execute(sql + scope, tuple(args))
    db.commit()
    return ok(count=len(args))


@api_bp.post("/admin/pay")
def admin_pay_save():
    if not need_admin():
        return err("需要管理员权限", 403)
    c = core()
    db = c.get_db()
    d = body()
    flags = ["pay_sandbox_on", "pay_epay_on", "pay_wx_on", "wx_login_on", "wx_mini_sec_on"]
    texts = ["pay_epay_gateway", "pay_epay_pid", "pay_epay_key", "pay_epay_type",
             "pay_wx_appid", "pay_wx_mchid", "pay_wx_serial", "pay_wx_keypath",
             "pay_wx_pubkeypath", "pay_wx_apiv3", "pay_wx_notify", "pay_base_url",
             "wx_login_appid", "wx_login_secret", "wx_login_redirect",
             "wx_mini_appid", "wx_mini_secret", "pay_wx_mini_appid"]
    for k in flags:
        v = "1" if d.get(k) in ("1", 1, True) else "0"
        db.execute("INSERT INTO settings (k,v) VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))
    for k in texts:
        if k in d:
            v = (d.get(k) or "").strip()
            if k in c.SECRET_KEYS and not v:
                continue      # 密钥留空＝保持服务器上原值不变
            db.execute("INSERT INTO settings (k,v) VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                       (k, v))
    db.commit()
    # 换 Secret 后旧 token 缓存作废
    db.execute("DELETE FROM settings WHERE k='wx_access_token'")
    db.commit()
    return ok(msg="配置已保存")


@api_bp.post("/admin/cat/save")
def admin_cat_save():
    if not need_admin():
        return err("需要管理员权限", 403)
    c = core()
    db = c.get_db()
    d = body()
    cid = d.get("id") or ""
    name = (d.get("name") or "").strip()
    form = d.get("form") or "post"
    try:
        weight = int(d.get("weight") or 100)
    except (TypeError, ValueError):
        weight = 100
    visible = 1 if d.get("visible") in (1, "1", True) else 0
    if cid:
        db.execute("UPDATE categories SET name=?, form=?, weight=?, visible=? WHERE id=?",
                   (name, form, weight, visible, int(cid)))
    elif name:
        db.execute("INSERT INTO categories (name,ctype,form,weight,visible,status,created_at)"
                   " VALUES (?,'ops',?,?,?,'on',?)", (name, form, weight, visible, now()))
    db.commit()
    return ok()


@api_bp.post("/admin/cat/<int:cid>/<action>")
def admin_cat_action(cid, action):
    """分类：不再有固定项，全部可隐藏/显示、上架/下架、上移/下移"""
    if not need_admin():
        return err("需要管理员权限", 403)
    db = core().get_db()
    if not db.execute("SELECT 1 FROM categories WHERE id=?", (cid,)).fetchone():
        return err("分类不存在", 404)
    if action in ("up", "down"):
        ids = [r["id"] for r in db.execute(
            "SELECT id FROM categories ORDER BY weight ASC, id ASC").fetchall()]
        i = ids.index(cid)
        j = i - 1 if action == "up" else i + 1
        if j < 0 or j >= len(ids):
            return err("已经到头了")
        ids[i], ids[j] = ids[j], ids[i]
        for n, cid_ in enumerate(ids, start=1):
            db.execute("UPDATE categories SET weight=? WHERE id=?", (n * 10, cid_))
    elif action == "archive":
        db.execute("UPDATE categories SET status='archived' WHERE id=?", (cid,))
    elif action == "restore":
        db.execute("UPDATE categories SET status='on' WHERE id=?", (cid,))
    elif action == "toggle":
        db.execute("UPDATE categories SET visible = 1 - visible WHERE id=?", (cid,))
    else:
        return err("未知操作")
    db.commit()
    return ok()


@api_bp.post("/admin/user/<int:uid>/toggle")
def admin_user_toggle(uid):
    if not need_admin():
        return err("需要管理员权限", 403)
    db = core().get_db()
    u = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if u and u["role"] != "admin":
        db.execute("UPDATE users SET status=? WHERE id=?",
                   ("banned" if u["status"] == "active" else "active", uid))
        db.commit()
        return ok()
    return err("不能操作该账号")


@api_bp.post("/admin/announce")
def admin_announce():
    if not need_admin():
        return err("需要管理员权限", 403)
    c = core()
    db = c.get_db()
    d = body()
    title = (d.get("title") or "").strip()
    text = (d.get("body") or "").strip()
    if not title:
        return err("标题必填")
    db.execute("INSERT INTO announcements (title,body,push,author_id,created_at) VALUES (?,?,1,?,?)",
               (title, text, g.user["id"], now()))
    db.commit()
    for u in db.execute("SELECT id FROM users WHERE status='active'").fetchall():
        c.notify(u["id"], "notice", f"公告：{title}", text[:60], "notice")
    return ok(msg="公告已推送")
