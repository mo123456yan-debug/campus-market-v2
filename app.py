"""校园集市 V2 · 四 Tab 校园平台

首页 / 发布 / 消息 / 我的
内容形态：交易（单件 + 多规格）、求助（悬赏托管）、帖子
资金：可用 / 冻结 / 待结算，平台代收账户（user_id=0）
支付：沙箱收银台（真实收款需替换 pay_gateway 中的下单与回调）

运行：python seed.py && python app.py
"""
import json
import os
import sqlite3
import uuid
from datetime import datetime, timedelta
from urllib.parse import quote

import requests

from flask import (Flask, abort, flash, g, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

import payments as pays
import wxmini

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATA_DIR = os.environ.get("CAMPUS_DATA_DIR", BASE_DIR)
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "campus.db")
UPLOAD_DIR = os.path.join(BASE_DIR, "static", "uploads")
ALLOWED_EXT = {"png", "jpg", "jpeg", "gif", "webp"}

# 只允许存在服务器端的密钥：任何客户端（网页 JS / 小程序）都不回传明文，
# 后台保存时留空表示“不修改”。
SECRET_KEYS = {"pay_epay_key", "pay_wx_apiv3", "wx_login_secret", "wx_mini_secret"}

FEE_RATE = 0.05              # 平台抽成 5%
ORDER_EXPIRE_MIN = 15        # 未支付订单自动关闭
AUTO_CONFIRM_HOURS = 72      # 求助待确认自动结算
AUTO_RECEIVE_DAYS = 7        # 交易待收货自动确认
PLATFORM = 0                 # 平台代收账户 id
BUMP_COOLDOWN_MIN = 30       # 同一内容刷新间隔（分钟）

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "campus-v2-demo")
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024

CONDITIONS = ["全新", "几乎全新", "九成新", "八成新", "有使用痕迹"]
FORMS = {"trade": "交易", "help": "求助", "post": "帖子"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    nickname TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    school TEXT DEFAULT '', college TEXT DEFAULT '',
    role TEXT NOT NULL DEFAULT 'student',     -- student / partner / admin
    status TEXT NOT NULL DEFAULT 'active',    -- active / banned
    realname TEXT DEFAULT '', phone TEXT DEFAULT '',
    wx_openid TEXT DEFAULT '', wx_unionid TEXT DEFAULT '', pwd_set INTEGER NOT NULL DEFAULT 1,
    avatar TEXT DEFAULT '', signature TEXT DEFAULT '',
    school_id INTEGER NOT NULL DEFAULT 0,
    muted_until TEXT DEFAULT '', ban_reason TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS schools (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'on',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS user_schools (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    school_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(user_id, school_id)
);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,                      -- order / help
    ref_id INTEGER NOT NULL,                 -- orders.id / help_orders.id
    content_id INTEGER NOT NULL DEFAULT 0,
    school_id INTEGER NOT NULL DEFAULT 0,
    from_id INTEGER NOT NULL,
    to_id INTEGER NOT NULL,
    stars INTEGER NOT NULL DEFAULT 5,        -- 五星制
    comment TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(kind, ref_id, from_id)
);
CREATE TABLE IF NOT EXISTS shops (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    school_id INTEGER NOT NULL DEFAULT 0,
    name TEXT NOT NULL,
    kind TEXT DEFAULT '美食',                 -- 美食 / 饮品 / 娱乐 / 其他
    address TEXT DEFAULT '',
    intro TEXT DEFAULT '',
    created_by INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'on',        -- on / off
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS shop_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    shop_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    school_id INTEGER NOT NULL DEFAULT 0,
    stars INTEGER NOT NULL DEFAULT 5,
    comment TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(shop_id, user_id)
);
CREATE TABLE IF NOT EXISTS ban_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    school_id INTEGER NOT NULL DEFAULT 0,
    partner_id INTEGER NOT NULL,
    target_id INTEGER NOT NULL,
    reason TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',   -- pending / approved / rejected
    admin_id INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    handled_at TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS api_tokens (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    ctype TEXT NOT NULL DEFAULT 'ops',        -- fixed / ops
    form TEXT NOT NULL,                       -- trade / help / post / link
    weight INTEGER NOT NULL DEFAULT 100,
    visible INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'on',        -- on / archived
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS contents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    cat_id INTEGER NOT NULL,
    form TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT DEFAULT '',
    cover TEXT DEFAULT '',
    contact TEXT DEFAULT '',
    audit TEXT NOT NULL DEFAULT 'pending',    -- pending / online / rejected
    status TEXT NOT NULL DEFAULT 'open',      -- open / closed / archived
    views INTEGER NOT NULL DEFAULT 0,
    bumped_at TEXT DEFAULT '',
    school_id INTEGER NOT NULL DEFAULT 0,
    del_reason TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trade_items (
    content_id INTEGER PRIMARY KEY,
    multi INTEGER NOT NULL DEFAULT 0,
    cond TEXT DEFAULT '九成新',
    place TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS skus (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content_id INTEGER NOT NULL,
    name TEXT DEFAULT '',
    price REAL NOT NULL,
    stock INTEGER NOT NULL,
    sold INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS help_req (
    content_id INTEGER PRIMARY KEY,
    reward REAL NOT NULL DEFAULT 0,
    quota INTEGER NOT NULL DEFAULT 1,
    taken INTEGER NOT NULL DEFAULT 0,
    deadline TEXT DEFAULT '',
    escrowed INTEGER NOT NULL DEFAULT 0,
    amount_total REAL NOT NULL DEFAULT 0,
    settled REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content_id INTEGER NOT NULL,
    sku_id INTEGER NOT NULL,
    buyer_id INTEGER NOT NULL,
    seller_id INTEGER NOT NULL,
    qty INTEGER NOT NULL,
    amount REAL NOT NULL,
    fee REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'unpaid',    -- unpaid/paid/shipped/done/closed/refunding/refunded
    created_at TEXT NOT NULL,
    paid_at TEXT DEFAULT '',
    done_at TEXT DEFAULT '',
    expire_at TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS help_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content_id INTEGER NOT NULL,
    helper_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'working',   -- working/submitted/done/closed
    created_at TEXT NOT NULL,
    submitted_at TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS wallets (
    user_id INTEGER PRIMARY KEY,
    available REAL NOT NULL DEFAULT 0,
    frozen REAL NOT NULL DEFAULT 0,
    pending REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS wallet_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    direction TEXT NOT NULL,
    amount REAL NOT NULL,
    kind TEXT NOT NULL,
    ref TEXT DEFAULT '',
    balance_after REAL NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS withdrawals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    amount REAL NOT NULL,
    channel TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',   -- pending/paid/rejected
    created_at TEXT NOT NULL,
    handled_at TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,                       -- private / order / aftersale / notice
    user_a INTEGER NOT NULL,
    user_b INTEGER NOT NULL,
    title TEXT DEFAULT '',
    ref TEXT DEFAULT '',
    last_msg TEXT DEFAULT '',
    last_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conv_id INTEGER NOT NULL,
    sender_id INTEGER NOT NULL,
    body TEXT NOT NULL,
    card TEXT DEFAULT '',                     -- 订单/还价卡片 JSON：{"t":"order|help|offer","id":1}
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS offers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content_id INTEGER NOT NULL,
    sku_id INTEGER NOT NULL DEFAULT 0,
    from_id INTEGER NOT NULL,
    to_id INTEGER NOT NULL,
    form TEXT NOT NULL,                       -- trade / help
    price REAL NOT NULL,                      -- 还价金额
    base_price REAL NOT NULL DEFAULT 0,       -- 还价时的标价/悬赏
    status TEXT NOT NULL DEFAULT 'open',      -- open/accepted/rejected/cancelled/superseded/expired
    note TEXT DEFAULT '',
    order_id INTEGER NOT NULL DEFAULT 0,
    help_id INTEGER NOT NULL DEFAULT 0,
    conv_id INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    responded_at TEXT DEFAULT '',
    expire_at TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS announcements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    body TEXT DEFAULT '',
    push INTEGER NOT NULL DEFAULT 1,
    author_id INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS partners (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    subcat TEXT DEFAULT '',
    intro TEXT DEFAULT '',
    url TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',   -- pending/online/off/rejected
    clicks INTEGER NOT NULL DEFAULT 0,
    weight INTEGER NOT NULL DEFAULT 100,
    school_id INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    k TEXT PRIMARY KEY,
    v TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS payments (
    out_trade_no TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    kind TEXT NOT NULL,                       -- order / recharge
    ref_id INTEGER NOT NULL,
    amount REAL NOT NULL,
    channel TEXT NOT NULL,                    -- sandbox / epay_alipay / epay_wxpay / wechat
    status TEXT NOT NULL DEFAULT 'pending',   -- pending / paid / failed / closed
    trade_no TEXT DEFAULT '',
    raw TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    paid_at TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS audits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    target_id INTEGER NOT NULL,
    result TEXT NOT NULL,
    reason TEXT DEFAULT '',
    admin_id INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
"""


# ============ 基础 ============
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def migrate(conn):
    """老库补列，重复执行安全"""
    def cols(table):
        return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    add = {
        "users": [("wx_openid", "TEXT DEFAULT ''"), ("wx_unionid", "TEXT DEFAULT ''"),
                  ("pwd_set", "INTEGER NOT NULL DEFAULT 1"),
                  ("avatar", "TEXT DEFAULT ''"),
                  ("signature", "TEXT DEFAULT ''"),
                  ("school_id", "INTEGER NOT NULL DEFAULT 0"),
                  ("muted_until", "TEXT DEFAULT ''"),
                  ("ban_reason", "TEXT DEFAULT ''")],
        "contents": [("bumped_at", "TEXT DEFAULT ''"),
                     ("school_id", "INTEGER NOT NULL DEFAULT 0"),
                     ("del_reason", "TEXT DEFAULT ''"),
                     ("weight", "INTEGER NOT NULL DEFAULT 100"),
                     ("visible", "INTEGER NOT NULL DEFAULT 1")],
        "help_req": [("amount_total", "REAL NOT NULL DEFAULT 0"),
                     ("settled", "REAL NOT NULL DEFAULT 0")],
        "partners": [("school_id", "INTEGER NOT NULL DEFAULT 0"),
                     ("visible", "INTEGER NOT NULL DEFAULT 1"),
                     ("intro", "TEXT DEFAULT ''"),
                     ("subcat", "TEXT DEFAULT ''"),
                     ("url", "TEXT DEFAULT ''")],
        "messages": [("card", "TEXT DEFAULT ''")],
    }
    for table, items in add.items():
        have = cols(table)
        for name, ddl in items:
            if name not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
    conn.commit()

    # 寻物 / 二手求购 并入求助：历史内容改挂求助，分类归档（幂等）
    try:
        merge_to = conn.execute("SELECT id FROM categories WHERE name='求助'").fetchone()
        if merge_to:
            for nm in ("寻物", "二手求购"):
                row = conn.execute("SELECT id FROM categories WHERE name=? AND status='on'", (nm,)).fetchone()
                if row:
                    conn.execute("UPDATE contents SET cat_id=?, form='help' WHERE cat_id=?",
                                 (merge_to[0], row[0]))
                    conn.execute("UPDATE categories SET status='archived', visible=0 WHERE id=?", (row[0],))
        # 老用户只有学校文本，补 school_id 并登记 schools
        for u in conn.execute("SELECT id, school FROM users WHERE IFNULL(school,'')<>'' "
                              "AND IFNULL(school_id,0)=0").fetchall():
            sid = conn.execute("SELECT id FROM schools WHERE name=?", (u[1],)).fetchone()
            if not sid:
                conn.execute("INSERT OR IGNORE INTO schools (name,status,created_at) VALUES (?,'on',?)",
                             (u[1], datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
                sid = conn.execute("SELECT id FROM schools WHERE name=?", (u[1],)).fetchone()
            conn.execute("UPDATE users SET school_id=? WHERE id=?", (sid[0], u[0]))
        # 老内容补齐学校归属（跟随发布人）
        conn.execute("UPDATE contents SET school_id=(SELECT school_id FROM users WHERE users.id=contents.user_id)"
                     " WHERE IFNULL(school_id,0)=0")
        conn.commit()
    except sqlite3.Error:
        conn.rollback()

    # 用户 ↔ 学校多对多：老用户把当前学校补成「已加入」
    try:
        for u in conn.execute("SELECT id, school_id FROM users WHERE IFNULL(school_id,0)<>0").fetchall():
            conn.execute("INSERT OR IGNORE INTO user_schools (user_id,school_id,created_at) VALUES (?,?,?)",
                         (u[0], u[1], datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        conn.commit()
    except sqlite3.Error:
        conn.rollback()


def init_db():
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.executescript(SCHEMA)
        migrate(conn)


def login_required(view):
    from functools import wraps
    @wraps(view)
    def wrapped(*a, **k):
        if g.user is None:
            flash("请先登录", "warn")
            return redirect(url_for("login", next=request.path))
        return view(*a, **k)
    return wrapped


def admin_required(view):
    from functools import wraps
    @wraps(view)
    def wrapped(*a, **k):
        if g.user is None or g.user["role"] != "admin":
            abort(403)
        return view(*a, **k)
    return wrapped


def mod_required(view):
    """管理员 + 合伙人共用（合伙人内部再按学校收敛）"""
    from functools import wraps
    @wraps(view)
    def wrapped(*a, **k):
        if g.user is None or g.user["role"] not in ("admin", "partner"):
            abort(403)
        return view(*a, **k)
    return wrapped


@app.before_request
def load_user():
    uid = session.get("uid")
    g.user = get_db().execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone() if uid else None
    if g.user and g.user["status"] == "banned":
        session.clear()
        g.user = None
    if request.endpoint not in (None, "static"):
        sweep()


@app.template_filter("excerpt")
def excerpt(text, limit=60):
    """列表页摘要：超出字数用省略号截断"""
    text = (text or "").replace("\n", " ").strip()
    return text if len(text) <= limit else text[:limit] + "…"


@app.template_filter("line")
def to_line(text):
    return (text or "").replace("\n", " ").strip()


WX_LOGIN_DEFAULTS = {
    "wx_login_on": "0",
    "wx_login_appid": "",
    "wx_login_secret": "",
    "wx_login_redirect": "",   # 授权回调地址，如 https://域名/auth/wechat/callback
}


def wx_login_conf():
    c = dict(WX_LOGIN_DEFAULTS)
    try:
        c.update({r["k"]: r["v"] for r in get_db().execute(
            "SELECT k,v FROM settings WHERE k LIKE 'wx_login%'").fetchall()})
    except Exception:
        pass
    return c


@app.context_processor
def inject():
    unread = 0
    if g.get("user"):
        unread = get_db().execute(
            "SELECT COUNT(*) c FROM messages m JOIN conversations c ON c.id=m.conv_id "
            "WHERE m.is_read=0 AND m.sender_id<>? AND (c.user_a=? OR c.user_b=?)",
            (g.user["id"], g.user["id"], g.user["id"])).fetchone()["c"]
    return {"FORMS": FORMS, "CONDITIONS": CONDITIONS, "FEE_PCT": int(FEE_RATE * 100),
            "unread_total": unread, "now_str": now(), "roles": ROLES,
            "muted": is_muted(g.get("user")),
            "nav_school": current_school(g.get("user")) if g.get("user") else None,
            "can_mod": bool(g.get("user")) and g.user["role"] in ("admin", "partner")}


# ============ 资金 ============
def ensure_wallet(uid):
    db = get_db()
    row = db.execute("SELECT * FROM wallets WHERE user_id=?", (uid,)).fetchone()
    if row is None:
        db.execute("INSERT INTO wallets (user_id,available,frozen,pending) VALUES (?,0,0,0)", (uid,))
        db.commit()
        row = db.execute("SELECT * FROM wallets WHERE user_id=?", (uid,)).fetchone()
    return row


def wlog(uid, direction, amount, kind, ref=""):
    db = get_db()
    w = ensure_wallet(uid)
    db.execute("INSERT INTO wallet_logs (user_id,direction,amount,kind,ref,balance_after,created_at)"
               " VALUES (?,?,?,?,?,?,?)",
               (uid, direction, round(amount, 2), kind, ref, round(w["available"], 2), now()))


def credit(uid, amount, kind, ref=""):
    db = get_db()
    ensure_wallet(uid)
    db.execute("UPDATE wallets SET available = available + ? WHERE user_id=?", (round(amount, 2), uid))
    db.commit()
    wlog(uid, "in", amount, kind, ref)


def debit(uid, amount, kind, ref=""):
    """可用余额扣款，余额不足返回 False"""
    db = get_db()
    w = ensure_wallet(uid)
    if w["available"] + 1e-9 < amount:
        return False
    db.execute("UPDATE wallets SET available = available - ? WHERE user_id=?", (round(amount, 2), uid))
    db.commit()
    wlog(uid, "out", amount, kind, ref)
    return True


def to_frozen(uid, amount, kind, ref=""):
    db = get_db()
    ensure_wallet(uid)
    db.execute("UPDATE wallets SET available = available - ?, frozen = frozen + ? WHERE user_id=?",
               (round(amount, 2), round(amount, 2), uid))
    db.commit()
    wlog(uid, "freeze", amount, kind, ref)


def from_frozen(uid, amount, kind, ref=""):
    db = get_db()
    db.execute("UPDATE wallets SET frozen = frozen - ?, available = available + ? WHERE user_id=?",
               (round(amount, 2), round(amount, 2), uid))
    db.commit()
    wlog(uid, "unfreeze", amount, kind, ref)


def settle_from_frozen(uid_from, uid_to, amount, kind, ref=""):
    db = get_db()
    db.execute("UPDATE wallets SET frozen = frozen - ? WHERE user_id=?", (round(amount, 2), uid_from))
    ensure_wallet(uid_to)
    db.execute("UPDATE wallets SET available = available + ? WHERE user_id=?", (round(amount, 2), uid_to))
    db.commit()
    wlog(uid_from, "settle", amount, kind, ref)
    wlog(uid_to, "in", amount, kind, ref)


def platform_in(amount, kind, ref=""):
    credit(PLATFORM, amount, kind, ref)


def platform_out(amount, kind, ref=""):
    db = get_db()
    db.execute("UPDATE wallets SET available = available - ? WHERE user_id=?", (round(amount, 2), PLATFORM))
    db.commit()
    wlog(PLATFORM, "out", amount, kind, ref)


# ============ 配置 / 权限 / 风控 ============
ROLES = {"student": "学生", "partner": "合伙人", "admin": "管理员"}


def get_setting(k, default=""):
    row = get_db().execute("SELECT v FROM settings WHERE k=?", (k,)).fetchone()
    return (row["v"] if row and row["v"] is not None else default)


def set_setting(k, v):
    db = get_db()
    db.execute("INSERT INTO settings (k,v) VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))
    db.commit()


def auto_audit_for(form):
    """自动审批：总开关 + 按表单类型排除"""
    if get_setting("auto_audit_on", "1") != "1":
        return False
    off = {x.strip() for x in get_setting("auto_audit_off_forms", "").split(",") if x.strip()}
    return form not in off


def is_muted(u):
    return bool(u and u["muted_until"] and u["muted_until"] > now())


def school_id_by_name(db, name):
    """按学校名取 id，没有就建一个"""
    name = (name or "").strip()
    if not name:
        return 0
    row = db.execute("SELECT id FROM schools WHERE name=?", (name,)).fetchone()
    if row:
        return row["id"]
    db.execute("INSERT INTO schools (name,status,created_at) VALUES (?,'on',?)", (name, now()))
    db.commit()
    return db.execute("SELECT id FROM schools WHERE name=?", (name,)).fetchone()["id"]


def avatar_of(u):
    """头像：外链 URL 或本地上传文件名二选一"""
    if not u:
        return ""
    a = (u["avatar"] if "avatar" in u.keys() else "") or ""
    if a.startswith("http://") or a.startswith("https://"):
        return a
    if a:
        return url_for("static", filename="uploads/" + a)
    return ""


@app.template_filter("avatar_url")
def avatar_url(u):
    return avatar_of(u)


@app.template_filter("initial")
def initial(name):
    return (name or "?")[0]


def reputation(uid):
    """综合信用分 = 其他用户对该用户交易/互助的五星评价均值 × 20（跨全部已加入学校汇总）

    - 没有任何评价时 score=0、level='暂无评价'，前端显示「暂无评价」
    - 评价 1~5 星，均值即信用档位来源；纠纷数量单独展示，不参与扣分，避免双方互评博弈
    """
    db = get_db()
    trade = db.execute("SELECT COUNT(*) c, IFNULL(SUM(amount),0) s FROM orders "
                       "WHERE status='done' AND (seller_id=? OR buyer_id=?)", (uid, uid)).fetchone()
    help_done = db.execute("SELECT COUNT(*) c FROM help_orders ho JOIN contents c ON c.id=ho.content_id "
                           "WHERE ho.status='done' AND ho.helper_id=?", (uid,)).fetchone()
    disputes = db.execute("SELECT COUNT(*) c FROM orders o JOIN contents c ON c.id=o.content_id "
                          "WHERE c.user_id=? AND o.status IN ('refunding','refunded')", (uid,)).fetchone()
    rv = db.execute("SELECT COUNT(*) c, IFNULL(AVG(stars),0) a FROM reviews WHERE to_id=?",
                    (uid,)).fetchone()
    n = rv["c"] or 0
    stars = round(rv["a"] or 0, 2)
    score = int(round(stars * 20)) if n else 0
    if not n:
        level = "暂无评价"
    elif score >= 90:
        level = "优秀"
    elif score >= 75:
        level = "良好"
    elif score >= 60:
        level = "一般"
    else:
        level = "待观察"
    return {"trade": trade["c"], "gmv": round(trade["s"] or 0, 2), "help": help_done["c"],
            "disputes": disputes["c"], "score": score, "stars": stars, "reviews": n, "level": level}


# ---------- 学校（多校园） ----------
def schools_all():
    """全部学校 + 合伙人数量 + 成员数量（只有带合伙人的学校可被注册/加入）"""
    return get_db().execute(
        "SELECT s.id, s.name, s.status,"
        " (SELECT COUNT(*) FROM users x WHERE x.role='partner' AND x.status='active' AND x.school_id=s.id) AS partners,"
        " (SELECT COUNT(*) FROM user_schools us WHERE us.school_id=s.id) AS members"
        " FROM schools s ORDER BY s.id").fetchall()


def schools_joinable():
    """可注册 / 可加入：学校启用中，且至少有一个在岗合伙人。

    冷启动兜底：平台上还没有任何在岗合伙人时（刚清库上线的状态），
    只按「学校启用中」开放，避免一个人都注册不进来、也进不了管理员视野。
    一旦有合伙人入驻，就恢复“必须有合伙人”的严格规则。
    """
    pool = [s for s in schools_all() if s["status"] == "on"]
    with_partner = [s for s in pool if (s["partners"] or 0) > 0]
    return with_partner if with_partner else pool


def school_by_id(sid):
    return get_db().execute("SELECT * FROM schools WHERE id=?", (sid,)).fetchone()


def user_schools_of(uid):
    """该用户已加入的学校（含是否当前）"""
    return get_db().execute(
        "SELECT s.id, s.name, us.created_at AS joined,"
        " (SELECT COUNT(*) FROM users x WHERE x.role='partner' AND x.status='active' AND x.school_id=s.id) AS partners,"
        " (SELECT school_id FROM users u WHERE u.id=?) AS cur"
        " FROM user_schools us JOIN schools s ON s.id=us.school_id"
        " WHERE us.user_id=? ORDER BY us.id", (uid, uid)).fetchall()


def current_school(u):
    if not u:
        return None
    return get_db().execute("SELECT * FROM schools WHERE id=?", (u["school_id"] or 0,)).fetchone()


def join_school(uid, sid):
    """加入校园（幂等）；没有当前学校时顺手设为当前"""
    db = get_db()
    s = db.execute("SELECT * FROM schools WHERE id=? AND status='on'", (sid,)).fetchone()
    if not s:
        return False, "该校园不存在或已停用"
    if not db.execute("SELECT 1 FROM users WHERE role='partner' AND status='active' AND school_id=?",
                      (sid,)).fetchone():
        return False, "该校园暂无合伙人，暂不能加入"
    db.execute("INSERT OR IGNORE INTO user_schools (user_id,school_id,created_at) VALUES (?,?,?)",
               (uid, sid, now()))
    u = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not (u["school_id"] or 0):
        db.execute("UPDATE users SET school_id=?, school=? WHERE id=?", (sid, s["name"], uid))
    db.commit()
    return True, ""


def switch_school(uid, sid):
    db = get_db()
    if not db.execute("SELECT 1 FROM user_schools WHERE user_id=? AND school_id=?", (uid, sid)).fetchone():
        return False, "你还没有加入该校园"
    s = school_by_id(sid)
    if not s:
        return False, "校园不存在"
    db.execute("UPDATE users SET school_id=?, school=? WHERE id=?", (sid, s["name"], uid))
    db.commit()
    return True, ""


# ---------- 五星评价 ----------
def review_of(kind, ref_id, from_id):
    return get_db().execute("SELECT * FROM reviews WHERE kind=? AND ref_id=? AND from_id=?",
                            (kind, ref_id, from_id)).fetchone()


def reviews_about(uid, limit=20):
    return get_db().execute(
        "SELECT r.*, u.nickname, u.avatar FROM reviews r JOIN users u ON u.id=r.from_id "
        "WHERE r.to_id=? ORDER BY r.id DESC LIMIT ?", (uid, limit)).fetchall()


def add_review(kind, ref_id, from_id, to_id, content_id, stars, comment=""):
    db = get_db()
    stars = max(1, min(5, int(stars or 5)))
    if from_id == to_id:
        return False, "不能给自己评价"
    if review_of(kind, ref_id, from_id):
        return False, "你已评价过这笔交易"
    sid = 0
    if content_id:
        row = db.execute("SELECT school_id FROM contents WHERE id=?", (content_id,)).fetchone()
        sid = (row["school_id"] if row else 0) or 0
    db.execute("INSERT INTO reviews (kind,ref_id,content_id,school_id,from_id,to_id,stars,comment,created_at)"
               " VALUES (?,?,?,?,?,?,?,?,?)",
               (kind, ref_id, content_id, sid, from_id, to_id, stars, (comment or "")[:200], now()))
    db.commit()
    notify(to_id, "notice", "收到一条评价",
           f"{g.user['nickname'] if g.get('user') else '对方'} 给了你 {stars} 星" +
           (f"：{comment[:40]}" if comment else ""), f"u:{to_id}")
    return True, ""


# ============ 支付 ============
PAY_DEFAULTS = {
    "pay_sandbox_on": "1",
    "pay_epay_on": "0",
    "pay_epay_gateway": "https://api.example-pay.com/",
    "pay_epay_pid": "",
    "pay_epay_key": "",
    "pay_epay_type": "alipay",
    "pay_wx_on": "0",
    "pay_wx_appid": "",
    "pay_wx_mchid": "",
    "pay_wx_serial": "",
    "pay_wx_keypath": "",
    "pay_wx_pubkeypath": "",
    "pay_wx_apiv3": "",
    "pay_wx_notify": "",
    "pay_base_url": "",
}


def pay_conf():
    rows = get_db().execute("SELECT k,v FROM settings").fetchall()
    c = dict(PAY_DEFAULTS)
    c.update({r["k"]: r["v"] for r in rows})
    return c


def base_url():
    c = pay_conf()
    if c.get("pay_base_url"):
        return c["pay_base_url"].rstrip("/")
    return request.url_root.rstrip("/")


def new_trade_no(kind, ref_id):
    return f"{kind[0].upper()}{ref_id}{datetime.now().strftime('%m%d%H%M%S')}{uuid.uuid4().hex[:4]}"


def create_payment(kind, ref_id, amount, channel):
    db = get_db()
    no = new_trade_no(kind, ref_id)
    db.execute("INSERT INTO payments (out_trade_no,user_id,kind,ref_id,amount,channel,status,created_at)"
               " VALUES (?,?,?,?,?,?,'pending',?)",
               (no, g.user["id"], kind, ref_id, round(amount, 2), channel, now()))
    db.commit()
    return no


def mark_order_paid(oid, channel_label, trade_no=""):
    """幂等：订单置为已付款并进入平台托管"""
    db = get_db()
    o = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    if not o or o["status"] != "unpaid":
        return False
    db.execute("UPDATE orders SET status='paid', paid_at=? WHERE id=?", (now(), oid))
    db.execute("UPDATE skus SET sold = sold + ? WHERE id=?", (o["qty"], o["sku_id"]))
    db.commit()
    platform_in(o["amount"], f"货款入账({channel_label})", f"order:{oid}")
    order_say(o, f"买家已付款 ¥{o['amount']:.2f}，货款由平台托管。请卖家尽快交付，买家收到后点「确认履约完毕」")
    return True


def complete_payment(out_trade_no, trade_no, raw=""):
    """回调/查单最终落账，重复回调直接返回 True"""
    db = get_db()
    p = db.execute("SELECT * FROM payments WHERE out_trade_no=?", (out_trade_no,)).fetchone()
    if not p:
        return False
    if p["status"] == "paid":
        return True
    db.execute("UPDATE payments SET status='paid', trade_no=?, raw=?, paid_at=? WHERE out_trade_no=?",
               (trade_no, raw[:2000], now(), out_trade_no))
    db.commit()
    if p["kind"] == "order":
        mark_order_paid(p["ref_id"], p["channel"])
    elif p["kind"] == "recharge":
        platform_in(p["amount"], "充值入账(渠道)", out_trade_no)
        credit(p["user_id"], p["amount"], "余额充值", out_trade_no)
    return True


# ============ 惰性清扫：超时、自动确认 ============
def sweep():
    db = get_db()
    t = datetime.now()
    # 未支付订单超时
    rows = db.execute("SELECT * FROM orders WHERE status='unpaid'").fetchall()
    for o in rows:
        if o["expire_at"] and o["expire_at"] < t.strftime("%Y-%m-%d %H:%M:%S"):
            db.execute("UPDATE orders SET status='closed' WHERE id=?", (o["id"],))
            db.execute("UPDATE skus SET stock = stock + ? WHERE id=?", (o["qty"], o["sku_id"]))
    # 待收货自动确认（7 天）
    for o in db.execute("SELECT * FROM orders WHERE status='shipped'").fetchall():
        if o["paid_at"] and o["paid_at"] < (t - timedelta(days=AUTO_RECEIVE_DAYS)).strftime("%Y-%m-%d %H:%M:%S"):
            finish_order(o["id"])
    # 求助待确认 72h 自动结算
    for h in db.execute("SELECT * FROM help_orders WHERE status='submitted'").fetchall():
        if h["submitted_at"] and h["submitted_at"] < (t - timedelta(hours=AUTO_CONFIRM_HOURS)).strftime("%Y-%m-%d %H:%M:%S"):
            finish_help(h["id"], auto=True)
    # 悬赏到期未接满 → 剩余托管原路退回发布者
    for h in db.execute("SELECT h.*, c.user_id AS owner_id, c.title, c.id AS cid "
                        "FROM help_req h JOIN contents c ON c.id=h.content_id "
                        "WHERE h.escrowed=1 AND IFNULL(h.deadline,'')<>''").fetchall():
        if h["deadline"] >= t.strftime("%Y-%m-%d %H:%M:%S"):
            continue
        active = db.execute("SELECT COUNT(*) c FROM help_orders WHERE content_id=? "
                            "AND status IN ('working','submitted')", (h["cid"],)).fetchone()["c"]
        if active:
            continue
        refund = round((h["amount_total"] or 0) - (h["settled"] or 0), 2)
        db.execute("UPDATE help_req SET escrowed=0 WHERE content_id=?", (h["cid"],))
        db.execute("UPDATE contents SET status='closed' WHERE id=?", (h["cid"],))
        db.commit()
        if refund > 0:
            platform_out(refund, "悬赏到期退回", f"help:{h['cid']}")
            credit(h["owner_id"], refund, "悬赏未接满退回", f"help:{h['cid']}")
            notify(h["owner_id"], "notice", "悬赏已退回",
                   f"「{h['title'][:16]}」截止 {h['deadline'][:10]} 未被接满，¥{refund:.2f} 已退回余额。",
                   f"c:{h['cid']}")
    # 还价 24h 过期
    for f in db.execute("SELECT * FROM offers WHERE status='open'").fetchall():
        if f["expire_at"] and f["expire_at"] < t.strftime("%Y-%m-%d %H:%M:%S"):
            db.execute("UPDATE offers SET status='expired', responded_at=? WHERE id=?", (now(), f["id"]))
            db.commit()
            if f["conv_id"]:
                post_msg(f["conv_id"], 0, f"还价 ¥{f['price']:.2f} 已超过 24 小时无人回应，自动关闭",
                         {"t": "offer", "id": f["id"]})
    db.commit()


# ============ 首页 ============
@app.route("/")
def home():
    db = get_db()
    cat = request.args.get("cat", "")
    q = request.args.get("q", "").strip()

    # 分类不再有「固定/运营」之分：全部可排序、可隐藏、可上下架，完全按后台权重展示
    cats = db.execute("SELECT * FROM categories WHERE status='on' AND visible=1 AND form<>'link' "
                      "ORDER BY weight ASC, id ASC").fetchall()
    cur = None
    sql = ("SELECT c.*, u.nickname, u.college, u.avatar, cat.name AS cat_name "
           "FROM contents c JOIN users u ON u.id=c.user_id "
           "JOIN categories cat ON cat.id=c.cat_id "
           "WHERE c.audit='online' AND c.status='open' AND IFNULL(c.visible,1)=1 ")
    params = []
    if cat:
        cur = db.execute("SELECT * FROM categories WHERE id=?", (cat,)).fetchone()
        if cur:
            sql += " AND c.cat_id=?"
            params.append(int(cat))
    if q:
        sql += " AND (c.title LIKE ? OR c.body LIKE ?)"
        params += [f"%{q}%", f"%{q}%"]
    sql += (" ORDER BY IFNULL(c.weight,100) ASC,"
            " COALESCE(NULLIF(c.bumped_at,''), c.created_at) DESC, c.id DESC LIMIT 60")
    items = db.execute(sql, params).fetchall()

    data = []
    for it in items:
        d = dict(it)
        if it["form"] == "trade":
            sk = db.execute("SELECT MIN(price) p FROM skus WHERE content_id=?", (it["id"],)).fetchone()
            d["price"] = sk["p"] or 0
        elif it["form"] == "help":
            h = db.execute("SELECT reward, quota, taken FROM help_req WHERE content_id=?", (it["id"],)).fetchone()
            d["reward"] = h["reward"] if h else 0
            d["quota"] = h["quota"] if h else 1
            d["taken"] = h["taken"] if h else 0
        data.append(d)

    notice = db.execute("SELECT * FROM announcements ORDER BY id DESC LIMIT 3").fetchall()
    # 第三方服务：首页只放权重最高的几条，全部入口走 /third
    partners = db.execute(
        "SELECT id,name,subcat,intro,clicks FROM partners "
        "WHERE status='online' AND IFNULL(visible,1)=1 ORDER BY weight ASC, clicks DESC, id DESC LIMIT 6").fetchall()
    p_total = db.execute("SELECT COUNT(*) c FROM partners WHERE status='online' AND IFNULL(visible,1)=1").fetchone()["c"]
    myschool = current_school(g.user) if g.user else None
    n_joined = db.execute("SELECT COUNT(*) c FROM user_schools WHERE user_id=?",
                          (g.user["id"],)).fetchone()["c"] if g.user else 0
    return render_template("home.html", items=data, cats=cats, cur=cur, q=q, notices=notice,
                           partners=partners, p_total=p_total, myschool=myschool, n_joined=n_joined)


@app.route("/third")
def third():
    db = get_db()
    # 取消分类：完全按后端管理员设定的顺序（weight 越小越靠前，同权重按上线时间）展示
    items = db.execute("SELECT * FROM partners WHERE status='online' AND IFNULL(visible,1)=1 "
                       "ORDER BY weight ASC, id ASC").fetchall()
    # 登录用户自己的入驻状态，避免“申请了却看不到任何反馈”
    mine = None
    if g.user:
        mine = db.execute("SELECT * FROM partners WHERE user_id=? ORDER BY id DESC LIMIT 1",
                          (g.user["id"],)).fetchone()
    return render_template("third.html", items=items, total=len(items), mine=mine)


# ============ 校园周边：店铺 + 五星评价 ============
SHOP_KINDS = ["美食", "饮品", "娱乐", "其他"]


def shop_list(sid):
    """某校的店铺，按综合星级、评价数排序（无评价排在最后，按新→旧）。"""
    return get_db().execute(
        "SELECT s.*, u.nickname AS creator, "
        "  (SELECT COUNT(*) FROM shop_reviews r WHERE r.shop_id=s.id) AS n, "
        "  (SELECT AVG(stars) FROM shop_reviews r WHERE r.shop_id=s.id) AS avg_stars "
        "FROM shops s LEFT JOIN users u ON u.id=s.created_by "
        "WHERE s.status='on' AND (?=0 OR s.school_id=?) "
        "ORDER BY (avg_stars IS NULL), avg_stars DESC, n DESC, s.id DESC",
        (sid, sid)).fetchall()


def shop_stat(sid):
    row = get_db().execute(
        "SELECT COUNT(*) n, AVG(stars) a FROM shop_reviews WHERE shop_id=?", (sid,)).fetchone()
    n = row["n"] or 0
    a = round((row["a"] or 0) * 20) / 20 if n else 0  # 保留两位（0.05 精度）
    score = round((row["a"] or 0) * 20) if n else 0   # 综合评级（百分制，与信用分同口径）
    return {"n": n, "avg": round(row["a"] or 0, 2) if n else 0, "score": score}


@app.route("/shops")
def shops():
    db = get_db()
    cur = current_school(g.user) if g.user else None
    sid = cur["id"] if cur else 0
    items = shop_list(sid)
    return render_template("shops.html", items=items, cur=cur, kinds=SHOP_KINDS, stat=shop_stat)


@app.route("/shops/new", methods=["GET", "POST"])
@login_required
def shop_new():
    db = get_db()
    cur = current_school(g.user)
    if not cur:
        flash("请先选择所在学校", "error")
        return redirect(url_for("my_schools"))
    if request.method == "POST":
        name = (request.form.get("name") or "").strip()
        kind = (request.form.get("kind") or "美食").strip()
        address = (request.form.get("address") or "").strip()
        intro = (request.form.get("intro") or "").strip()
        if not (2 <= len(name) <= 30):
            flash("店铺名称需 2-30 个字", "error")
            return redirect(url_for("shop_new"))
        if kind not in SHOP_KINDS:
            kind = "其他"
        dup = db.execute("SELECT id FROM shops WHERE school_id=? AND name=?",
                         (cur["id"], name)).fetchone()
        if dup:
            flash("该店铺已存在，去它的页面发表评价即可", "error")
            return redirect(url_for("shop_detail", sid=dup["id"]))
        db.execute("INSERT INTO shops (school_id,name,kind,address,intro,created_by,status,created_at)"
                   " VALUES (?,?,?,?,?,?,'on',?)",
                   (cur["id"], name, kind, address[:60], intro[:200], g.user["id"], now()))
        db.commit()
        flash("已添加「" + name + "」，欢迎发表第一条评价", "ok")
        return redirect(url_for("shop_detail", sid=db.execute(
            "SELECT id FROM shops WHERE school_id=? AND name=?", (cur["id"], name)).fetchone()["id"]))
    return render_template("shop_new.html", cur=cur, kinds=SHOP_KINDS)


@app.route("/shops/<int:sid>", methods=["GET", "POST"])
def shop_detail(sid):
    db = get_db()
    shop = db.execute("SELECT s.*, u.nickname AS creator FROM shops s "
                      "LEFT JOIN users u ON u.id=s.created_by WHERE s.id=?", (sid,)).fetchone()
    if not shop or shop["status"] != "on":
        abort(404)
    if request.method == "POST":
        if not g.user:
            return redirect(url_for("login", next=request.path))
        stars = request.form.get("stars", "5")
        try:
            stars = max(1, min(5, int(stars)))
        except (TypeError, ValueError):
            stars = 5
        comment = (request.form.get("comment") or "").strip()[:500]
        if len(comment) < 2:
            flash("说两句再提交吧（至少 2 个字）", "error")
            return redirect(url_for("shop_detail", sid=sid))
        # 一人一店一评：再次提交即更新，避免刷分
        db.execute("INSERT INTO shop_reviews (shop_id,user_id,school_id,stars,comment,created_at)"
                   " VALUES (?,?,?,?,?,?) ON CONFLICT(shop_id,user_id) DO UPDATE SET"
                   " stars=excluded.stars, comment=excluded.comment, created_at=excluded.created_at",
                   (sid, g.user["id"], shop["school_id"], stars, comment, now()))
        db.commit()
        flash("评价已发布", "ok")
        return redirect(url_for("shop_detail", sid=sid))

    rows = db.execute("SELECT r.*, u.nickname, u.avatar FROM shop_reviews r "
                      "JOIN users u ON u.id=r.user_id WHERE r.shop_id=? "
                      "ORDER BY r.id DESC LIMIT 200", (sid,)).fetchall()
    mine = None
    if g.user:
        mine = db.execute("SELECT * FROM shop_reviews WHERE shop_id=? AND user_id=?",
                          (sid, g.user["id"])).fetchone()
    return render_template("shop.html", shop=shop, rows=rows, stat=shop_stat(sid), mine=mine)


@app.route("/third/<int:pid>/go")
def third_go(pid):
    db = get_db()
    p = db.execute("SELECT * FROM partners WHERE id=? AND status='online'", (pid,)).fetchone()
    if not p:
        abort(404)
    url = (p["url"] or "").strip()
    # 只放行 http/https，挡掉 javascript: data: 之类的地址
    if not url.lower().startswith(("http://", "https://")):
        flash("该服务暂未配置有效链接", "error")
        return redirect(url_for("third"))
    db.execute("UPDATE partners SET clicks=clicks+1 WHERE id=?", (pid,))
    db.commit()
    return redirect(url)


# ============ 认证 ============
@app.route("/register", methods=["GET", "POST"])
def register():
    db = get_db()
    joinable = schools_joinable()
    if request.method == "POST":
        u = request.form.get("username", "").strip()
        n = request.form.get("nickname", "").strip()
        p1, p2 = request.form.get("password", ""), request.form.get("password2", "")
        try:
            sid = int(request.form.get("school_id", "0") or 0)
        except ValueError:
            sid = 0
        sch = next((s for s in joinable if s["id"] == sid), None)
        err = None
        if len(u) < 3:
            err = "账号至少 3 位"
        elif len(p1) < 6:
            err = "密码至少 6 位"
        elif p1 != p2:
            err = "两次密码不一致"
        elif not sid:
            err = "请选择你所在学校"
        elif not sch:
            err = "该学校暂未开放注册（需已有合伙人入驻），请选择列表中的学校"
        elif db.execute("SELECT 1 FROM users WHERE username=?", (u,)).fetchone():
            err = "账号已存在"
        if err:
            flash(err, "error")
        else:
            cur = db.execute(
                "INSERT INTO users (username,nickname,password_hash,school,college,role,status,school_id,created_at)"
                " VALUES (?,?,?,?,?,'student','active',?,?)",
                (u, n, generate_password_hash(p1), sch["name"],
                 request.form.get("college", "").strip(), sid, now()))
            db.execute("INSERT OR IGNORE INTO user_schools (user_id,school_id,created_at) VALUES (?,?,?)",
                       (cur.lastrowid, sid, now()))
            db.commit()
            ensure_wallet(cur.lastrowid)
            flash(f"注册成功，已加入「{sch['name']}」，请登录", "ok")
            return redirect(url_for("login"))
    return render_template("auth.html", mode="register", schools=joinable)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = request.form.get("username", "").strip()
        p = request.form.get("password", "")
        row = get_db().execute("SELECT * FROM users WHERE username=?", (u,)).fetchone()
        if not row or not check_password_hash(row["password_hash"], p):
            flash("账号或密码错误", "error")
        elif row["status"] == "banned":
            flash("账号已被封禁", "error")
        else:
            session.clear()
            session["uid"] = row["id"]
            return redirect(request.args.get("next") or url_for("home"))
    return render_template("auth.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))


# ============ 发布 ============
# ============ 微信一键登录（开放平台扫码 / 公众号网页授权） ============
def _uniq_username(db, base):
    base = (base or "微信用户").strip()[:20] or "微信用户"
    if not db.execute("SELECT 1 FROM users WHERE username=?", (base,)).fetchone():
        return base
    for i in range(2, 999):
        cand = f"{base}{i}"
        if not db.execute("SELECT 1 FROM users WHERE username=?", (cand,)).fetchone():
            return cand
    return base + uuid.uuid4().hex[:4]


def wx_login_user(openid, unionid, nickname, avatar=""):
    """openid 已存在则直接登录，否则用微信昵称/头像建号（无密码，可稍后设置）"""
    db = get_db()
    u = db.execute("SELECT * FROM users WHERE wx_openid=?", (openid,)).fetchone()
    if not u:
        nick = (nickname or "微信用户").strip()[:20] or "微信用户"
        cur = db.execute(
            "INSERT INTO users (username,nickname,password_hash,school,college,role,status,"
            "realname,phone,wx_openid,wx_unionid,pwd_set,avatar,school_id,created_at)"
            " VALUES (?,?,?,?,?,'student','active','','',?,?,0,?,0,?)",
            (_uniq_username(db, nick), nick, generate_password_hash(uuid.uuid4().hex),
             "", "", openid, unionid or "", (avatar or "")[:300], now()))
        db.commit()
        ensure_wallet(cur.lastrowid)
        u = db.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
    else:
        if unionid and not u["wx_unionid"]:
            db.execute("UPDATE users SET wx_unionid=? WHERE id=?", (unionid, u["id"]))
            db.commit()
        # 用户没自改头像时跟随微信头像
        if avatar and not u["avatar"]:
            db.execute("UPDATE users SET avatar=? WHERE id=?", (avatar[:300], u["id"]))
            db.commit()
    session.clear()
    session["uid"] = u["id"]
    return u


@app.route("/auth/wechat")
def wechat_login():
    c = wx_login_conf()
    nxt = request.args.get("next") or url_for("home")
    if c["wx_login_on"] != "1" or not c["wx_login_appid"] or not c["wx_login_secret"]:
        return redirect(url_for("wechat_demo", next=nxt))
    redirect_uri = c["wx_login_redirect"] or (base_url() + "/auth/wechat/callback")
    state = uuid.uuid4().hex
    session["wx_state"] = state
    session["wx_next"] = nxt
    url = ("https://open.weixin.qq.com/connect/qrconnect?appid=" + c["wx_login_appid"].strip()
           + "&redirect_uri=" + quote(redirect_uri, safe="")
           + "&response_type=code&scope=snsapi_login&state=" + state + "#wechat_redirect")
    return redirect(url)


@app.route("/auth/wechat/callback")
def wechat_callback():
    code = request.args.get("code", "")
    state = request.args.get("state", "")
    if not code:
        flash("微信授权已取消", "warn")
        return redirect(url_for("login"))
    if session.get("wx_state") and state and state != session.get("wx_state"):
        flash("授权校验失败，请重试", "error")
        return redirect(url_for("login"))
    c = wx_login_conf()
    try:
        tok = requests.get("https://api.weixin.qq.com/sns/oauth2/access_token", timeout=8, params={
            "appid": c["wx_login_appid"], "secret": c["wx_login_secret"],
            "code": code, "grant_type": "authorization_code"}).json()
        if "access_token" not in tok:
            flash("微信登录失败：" + str(tok.get("errmsg", "未知错误")), "error")
            return redirect(url_for("login"))
        info = requests.get("https://api.weixin.qq.com/sns/userinfo", timeout=8, params={
            "access_token": tok["access_token"], "openid": tok["openid"], "lang": "zh_CN"}).json()
    except Exception as e:
        flash(f"微信接口异常：{e}", "error")
        return redirect(url_for("login"))
    u = wx_login_user(tok["openid"], info.get("unionid") or tok.get("unionid", ""),
                      info.get("nickname") or "", info.get("headimgurl") or "")
    flash(f"微信登录成功，欢迎 {u['nickname']}", "ok")
    nxt = session.pop("wx_next", url_for("home"))
    # 微信建号没选学校：先去选校，否则收不了本校内容
    if not (u["school_id"] or 0):
        return redirect(url_for("my_schools", next=nxt))
    return redirect(nxt)


@app.route("/auth/wechat/demo")
def wechat_demo():
    """未配置 AppID 时的演示身份，反复点击登录同一个号"""
    u = wx_login_user("demo_openid_1001", "", "微信用户_演示")
    flash("已用微信演示身份登录（后台未配置 AppID 时使用）", "ok")
    nxt = request.args.get("next") or url_for("home")
    if not (u["school_id"] or 0):
        return redirect(url_for("my_schools", next=nxt))
    return redirect(nxt)


@app.route("/publish")
@login_required
def publish():
    cats = get_db().execute(
        "SELECT * FROM categories WHERE status='on' AND visible=1 AND form<>'link' "
        "ORDER BY weight ASC, id ASC").fetchall()
    return render_template("publish.html", cats=cats)


@app.route("/publish/<int:cid>", methods=["GET", "POST"])
@login_required
def publish_form(cid):
    db = get_db()
    cat = db.execute("SELECT * FROM categories WHERE id=? AND status='on'", (cid,)).fetchone()
    if not cat:
        abort(404)

    if request.method == "POST":
        # 新版表单只填一段正文，标题由正文自动截取（列表页再按字数截断加省略号）
        body = (request.form.get("text") or request.form.get("body") or "").strip()
        title = (request.form.get("title") or "").strip() or body.replace("\n", " ")[:40]
        contact = ""  # 站点不再收集联系方式：沟通统一走站内私信，避免个人信息外泄
        cover = ""
        f = request.files.get("cover")
        if f and f.filename:
            ext = f.filename.rsplit(".", 1)[-1].lower()
            if ext not in ALLOWED_EXT:
                flash("仅支持 png/jpg/jpeg/gif/webp", "error")
                return redirect(request.url)
            name = f"{uuid.uuid4().hex}.{ext}"
            f.save(os.path.join(UPLOAD_DIR, name))
            cover = name

        if is_muted(g.user):
            flash(f"你已被禁言至 {g.user['muted_until']}，暂时不能发布", "error")
            return redirect(url_for("home"))

        if len(body) < 4:
            flash("正文至少写 4 个字", "error")
            return redirect(request.url)

        # ---- 求助 / 代取：人数 × 单人报酬 = 应付总额，发布即托管 ----
        help_quota, help_unit, help_total, help_deadline = 1, 0.0, 0.0, ""
        if cat["form"] == "help":
            try:
                help_quota = max(1, int(request.form.get("quota", "1") or 1))
            except ValueError:
                help_quota = 1
            try:
                help_unit = round(float(request.form.get("reward", "0") or 0), 2)
            except ValueError:
                help_unit = 0.0
            if help_unit < 0:
                help_unit = 0.0
            help_total = round(help_unit * help_quota, 2)
            d = (request.form.get("deadline") or "").strip()
            help_deadline = (d + " 23:59:59") if len(d) == 10 else ""
            # 报酬必须发布时托管到平台：不托管就不能发，避免线下赖账
            if help_unit < 0.01:
                flash("请填写单人报酬（≥ ¥0.01），报酬在发布时立即托管到平台，"
                      "接单完成才打给接单人，到期没接满原路退回", "error")
                return redirect(request.url)
            w = ensure_wallet(g.user["id"])
            if round(w["available"], 2) + 1e-9 < help_total:
                flash(f"需要先托管 ¥{help_total:.2f}（{help_quota} 人 × ¥{help_unit:.2f}），"
                      f"当前余额 ¥{w['available']:.2f}，请先充值后再发布", "error")
                return redirect(url_for("wallet"))

        audit = "online" if auto_audit_for(cat["form"]) else "pending"
        sid = g.user["school_id"] or school_id_by_name(db, g.user["school"])

        cur = db.execute(
            "INSERT INTO contents (user_id,cat_id,form,title,body,cover,contact,audit,status,views,school_id,created_at)"
            " VALUES (?,?,?,?,?,?,?,?,'open',0,?,?)",
            (g.user["id"], cid, cat["form"], title, body, cover, contact, audit, sid, now()))
        cont_id = cur.lastrowid

        if cat["form"] == "trade":
            multi = 1 if request.form.get("multi") else 0
            db.execute("INSERT INTO trade_items (content_id,multi,cond,place) VALUES (?,?,?,?)",
                       (cont_id, multi, request.form.get("cond", "九成新"),
                        request.form.get("place", "")))
            if multi:
                names = request.form.getlist("sku_name")
                prices = request.form.getlist("sku_price")
                stocks = request.form.getlist("sku_stock")
                for i in range(len(prices)):
                    try:
                        price = float(prices[i]); stock = int(stocks[i] or 0)
                    except ValueError:
                        continue
                    if price >= 0 and stock >= 0:
                        db.execute("INSERT INTO skus (content_id,name,price,stock) VALUES (?,?,?,?)",
                                   (cont_id, (names[i] if i < len(names) else "").strip() or "默认", price, stock))
            else:
                try:
                    price = float(request.form.get("price", "0"))
                except ValueError:
                    price = 0
                try:
                    stock = int(request.form.get("stock", "1") or 1)
                except ValueError:
                    stock = 1
                db.execute("INSERT INTO skus (content_id,name,price,stock) VALUES (?,?,?,?)",
                           (cont_id, "默认", price, max(1, stock)))

        elif cat["form"] == "help":
            # 报酬已在上面校验过余额，这里只做真实扣款托管（escrowed 恒为 1）
            if help_total > 0:
                if not debit(g.user["id"], help_total, "悬赏托管", f"help:{cont_id}"):
                    db.rollback()
                    flash("余额不足，发布未生效", "error")
                    return redirect(url_for("wallet"))
                platform_in(help_total, "悬赏托管入账", f"help:{cont_id}")
            db.execute("INSERT INTO help_req (content_id,reward,quota,taken,deadline,escrowed,amount_total,settled)"
                       " VALUES (?,?,?,0,?,1,?,0)",
                       (cont_id, help_unit, help_quota, help_deadline, help_total))
            notify(g.user["id"], "notice", "悬赏已托管",
                   f"「{title[:16]}」已托管 ¥{help_total:.2f}（{help_quota} 人 × ¥{help_unit:.2f}）。"
                   f"截止 {help_deadline[:10] or '未设置'}，到期未被接满将全额退回余额。", f"c:{cont_id}")

        db.commit()
        flash("已发布，正在展示" if audit == "online" else "已提交，等待审核", "ok")
        return redirect(url_for("content_detail", cid=cont_id))

    return render_template("publish_form.html", cat=cat, wal=ensure_wallet(g.user["id"]),
                           dl=(datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d"))


@app.route("/help/<int:cid>/escrow", methods=["GET", "POST"])
@login_required
def help_escrow(cid):
    db = get_db()
    h = db.execute("SELECT * FROM help_req WHERE content_id=?", (cid,)).fetchone()
    c = db.execute("SELECT * FROM contents WHERE id=?", (cid,)).fetchone()
    if not h or not c or c["user_id"] != g.user["id"]:
        abort(404)
    if h["escrowed"]:
        return redirect(url_for("content_detail", cid=cid))
    if request.method == "POST":
        channel = request.form.get("channel", "wechat")
        reward = round((h["reward"] or 0) * max(1, h["quota"] or 1), 2)
        if channel == "balance":
            if not debit(g.user["id"], reward, "悬赏托管", f"help:{cid}"):
                flash("余额不足，请先充值或换用微信/支付宝", "error")
                return redirect(request.url)
            platform_in(reward, "悬赏托管入账", f"help:{cid}")
        else:
            platform_in(reward, "悬赏托管入账(渠道)", f"help:{cid}")
        db.execute("UPDATE help_req SET escrowed=1, amount_total=? WHERE content_id=?", (reward, cid))
        db.commit()
        flash("报酬已托管，审核通过后将公开招募", "ok")
        return redirect(url_for("content_detail", cid=cid))
    total = round((h["reward"] or 0) * max(1, h["quota"] or 1), 2)
    return render_template("pay.html", title="托管悬赏报酬", amount=total,
                           action=url_for("help_escrow", cid=cid), back=url_for("content_detail", cid=cid))


# ============ 详情 ============
@app.route("/content/<int:cid>/bump", methods=["POST"])
@login_required
def content_bump(cid):
    """有价格/佣金的帖子可手动刷新，刷新后按刷新时间排到前面"""
    db = get_db()
    c = db.execute("SELECT * FROM contents WHERE id=? AND user_id=?", (cid, g.user["id"])).fetchone()
    if not c:
        abort(403)
    sku = db.execute("SELECT MIN(price) p FROM skus WHERE content_id=?", (cid,)).fetchone()
    h = db.execute("SELECT reward FROM help_req WHERE content_id=?", (cid,)).fetchone()
    has_value = (c["form"] == "trade" and (sku["p"] or 0) > 0) or (c["form"] == "help" and (h["reward"] or 0) > 0)
    if not has_value:
        flash("只有带了价格或佣金的内容才能刷新", "warn")
        return redirect(url_for("my_contents"))
    if c["audit"] != "online" or c["status"] != "open":
        flash("内容未上线或已结束，不能刷新", "warn")
        return redirect(url_for("my_contents"))
    if c["bumped_at"]:
        try:
            gap = (datetime.now() - datetime.strptime(c["bumped_at"], "%Y-%m-%d %H:%M:%S")).total_seconds() / 60
            if gap < BUMP_COOLDOWN_MIN:
                flash(f"刚刷新过，{int(BUMP_COOLDOWN_MIN - gap) + 1} 分钟后再试", "warn")
                return redirect(url_for("my_contents"))
        except ValueError:
            pass
    db.execute("UPDATE contents SET bumped_at=? WHERE id=?", (now(), cid))
    db.commit()
    flash("已刷新，首页会按刷新时间展示", "ok")
    return redirect(url_for("my_contents"))


@app.route("/content/<int:cid>")
def content_detail(cid):
    db = get_db()
    c = db.execute("SELECT c.*, u.nickname, u.college, u.school FROM contents c "
                   "JOIN users u ON u.id=c.user_id WHERE c.id=?", (cid,)).fetchone()
    if not c:
        abort(404)
    owner = g.user and g.user["id"] == c["user_id"]
    admin = g.user and g.user["role"] == "admin"
    if c["audit"] != "online" and not (owner or admin):
        abort(404)
    db.execute("UPDATE contents SET views=views+1 WHERE id=?", (cid,))
    db.commit()

    skus, h, hos = [], None, []
    if c["form"] == "trade":
        skus = db.execute("SELECT * FROM skus WHERE content_id=? ORDER BY id", (cid,)).fetchall()
    elif c["form"] == "help":
        h = db.execute("SELECT * FROM help_req WHERE content_id=?", (cid,)).fetchone()
        hos = db.execute("SELECT ho.*, u.nickname FROM help_orders ho JOIN users u ON u.id=ho.helper_id "
                         "WHERE ho.content_id=? ORDER BY ho.id", (cid,)).fetchall()
    comments = db.execute("SELECT cm.*, u.nickname FROM comments cm JOIN users u ON u.id=cm.user_id "
                          "WHERE cm.content_id=? ORDER BY cm.id", (cid,)).fetchall()
    scope, ostate, open_offers = None, None, []
    if g.user:
        if not owner and c["form"] in ("trade", "help"):
            scope = offer_scope(c)
            ostate = offer_state(c, g.user["id"])
        if owner:
            open_offers = db.execute(
                "SELECT f.*, u.nickname FROM offers f JOIN users u ON u.id=f.from_id "
                "WHERE f.content_id=? AND f.status='open' ORDER BY f.price " + ("DESC" if c["form"] == "help" else "ASC"),
                (cid,)).fetchall()
    author = db.execute("SELECT * FROM users WHERE id=?", (c["user_id"],)).fetchone()
    return render_template("detail.html", c=c, skus=skus, h=h, hos=hos, owner=owner,
                           comments=comments, scope=scope, ostate=ostate, open_offers=open_offers,
                           author=author, arep=reputation(c["user_id"]))


@app.route("/content/<int:cid>/comment", methods=["POST"])
@login_required
def comment(cid):
    body = request.form.get("body", "").strip()
    if is_muted(g.user):
        flash(f"你已被禁言至 {g.user['muted_until']}，暂时不能评论", "error")
        return redirect(url_for("content_detail", cid=cid))
    if body:
        db = get_db()
        db.execute("INSERT INTO comments (content_id,user_id,body,created_at) VALUES (?,?,?,?)",
                   (cid, g.user["id"], body[:300], now()))
        db.commit()
    return redirect(url_for("content_detail", cid=cid))


# ============ 交易：下单 / 支付 / 履约 ============
@app.route("/order/create", methods=["POST"])
@login_required
def order_create():
    db = get_db()
    cid = int(request.form.get("content_id", 0))
    c = db.execute("SELECT * FROM contents WHERE id=? AND audit='online' AND status='open'", (cid,)).fetchone()
    if not c or c["user_id"] == g.user["id"]:
        flash("商品不可购买", "error")
        return redirect(url_for("home"))
    sku = db.execute("SELECT * FROM skus WHERE id=?", (int(request.form.get("sku_id", 0)),)).fetchone()
    if not sku or sku["content_id"] != cid:
        abort(400)
    try:
        qty = max(1, int(request.form.get("qty", 1)))
    except ValueError:
        qty = 1
    if sku["stock"] < qty:
        flash("库存不足", "error")
        return redirect(url_for("content_detail", cid=cid))

    oid = create_trade_order(c, sku, g.user["id"], qty)
    if not oid:
        flash("库存不足", "error")
        return redirect(url_for("content_detail", cid=cid))
    o = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    order_say(o, f"{g.user['nickname']} 已拍下「{c['title'][:20]}」×{qty}，订单金额 ¥{o['amount']:.2f}，等待买家付款", with_card=True)
    return redirect(url_for("order_pay", oid=oid))


@app.route("/order/<int:oid>", methods=["GET", "POST"])
@login_required
def order_pay(oid):
    db = get_db()
    o = db.execute("SELECT o.*, c.title, u.nickname AS seller_name FROM orders o "
                   "JOIN contents c ON c.id=o.content_id JOIN users u ON u.id=o.seller_id "
                   "WHERE o.id=?", (oid,)).fetchone()
    if not o:
        abort(404)
    if o["buyer_id"] != g.user["id"] and o["seller_id"] != g.user["id"] and g.user["role"] != "admin":
        abort(403)

    if request.method == "POST" and o["status"] == "unpaid" and o["buyer_id"] == g.user["id"]:
        channel = request.form.get("channel", "sandbox")
        if channel == "balance":
            if not debit(g.user["id"], o["amount"], "购买商品", f"order:{oid}"):
                flash("余额不足", "error")
                return redirect(request.url)
            platform_in(o["amount"], "货款入账(余额)", f"order:{oid}")
            db.execute("UPDATE orders SET status='paid', paid_at=? WHERE id=?", (now(), oid))
            db.execute("UPDATE skus SET sold = sold + ? WHERE id=?", (o["qty"], o["sku_id"]))
            db.commit()
            order_say(o, f"买家已用余额付款 ¥{o['amount']:.2f}，货款由平台托管。请卖家尽快交付")
            flash("支付成功，货款已由平台托管", "ok")
            return redirect(url_for("order_pay", oid=oid))

        no = create_payment("order", oid, o["amount"], channel)
        try:
            res = pays.create_channel_payment(db, channel, no, o["amount"],
                                              f"校园集市-{o['title']}", base_url())
        except Exception as e:  # 通道参数错误 / 网络失败
            db.execute("UPDATE payments SET status='failed', raw=? WHERE out_trade_no=?", (str(e)[:500], no))
            db.commit()
            flash(f"拉起支付失败：{e}", "error")
            return redirect(url_for("order_pay", oid=oid))

        if res["mode"] == "instant":
            complete_payment(no, "SANDBOX", "sandbox")
            flash("沙箱支付成功，货款已由平台托管（真实收款请在后台配置易支付/微信支付）", "ok")
            return redirect(url_for("order_pay", oid=oid))
        if res["mode"] == "redirect":
            return render_template("pay_redirect.html", action=res["action"], params=res["params"], no=no)
        return render_template("pay_qr.html", code_url=res["code_url"], no=no, o=o)

    return render_template("order.html", o=o, channels=pays.channels(db),
                           w_balance=ensure_wallet(g.user["id"])["available"])


@app.route("/order/<int:oid>/<action>", methods=["POST"])
@login_required
def order_action(oid, action):
    db = get_db()
    o = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    if not o:
        abort(404)
    is_buyer, is_seller = o["buyer_id"] == g.user["id"], o["seller_id"] == g.user["id"]
    if not (is_buyer or is_seller or g.user["role"] == "admin"):
        abort(403)

    if action == "ship" and is_seller and o["status"] == "paid":
        db.execute("UPDATE orders SET status='shipped' WHERE id=?", (oid,))
        db.commit()
        o = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        order_say(o, "卖家已标记待交付，请约定时间地点；收到后点「确认履约完毕」")
        flash("已标记待交付", "ok")
    elif action == "confirm" and is_buyer and o["status"] in ("paid", "shipped"):
        finish_order(oid)
        flash("已确认收货，货款将结算给卖家", "ok")
    elif action == "refund" and o["status"] in ("paid", "shipped"):
        if is_buyer or is_seller or g.user["role"] == "admin":
            db.execute("UPDATE orders SET status='refunding' WHERE id=?", (oid,))
            db.commit()
            notify(o["seller_id"] if is_buyer else o["buyer_id"], "aftersale", "退款申请",
                   f"「{o['id']}」号订单发起退款，等待协商", f"order:{oid}")
            flash("已发起退款，等待协商", "ok")
    elif action == "agree_refund" and (is_seller or g.user["role"] == "admin") and o["status"] == "refunding":
        db.execute("UPDATE orders SET status='refunded' WHERE id=?", (oid,))
        platform_out(o["amount"], "退款出账", f"order:{oid}")
        credit(o["buyer_id"], o["amount"], "退款到账", f"order:{oid}")
        db.execute("UPDATE skus SET stock = stock + ? WHERE id=?", (o["qty"], o["sku_id"]))
        db.commit()
        notify(o["buyer_id"], "aftersale", "退款成功", f"¥{o['amount']:.2f} 已退回余额", f"order:{oid}")
        flash("已同意退款", "ok")
    return redirect(url_for("order_pay", oid=oid))


def finish_order(oid):
    db = get_db()
    o = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    if not o or o["status"] in ("done", "refunded", "closed"):
        return
    net = round(o["amount"] - o["fee"], 2)
    db.execute("UPDATE orders SET status='done', done_at=? WHERE id=?", (now(), oid))
    db.commit()
    platform_out(net, "订单结算出账", f"order:{oid}")
    credit(o["seller_id"], net, "订单结算", f"order:{oid}")
    o = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    order_say(o, f"买家已确认履约完毕，¥{net:.2f} 已结算给卖家（平台服务费 ¥{o['fee']:.2f}）")


# ============ 还价（Offer） ============
OFFER_TTL_HOURS = 24
OFFER_MAX_DAILY = 3


def offer_scope(c, sku_id=0):
    """还价区间：交易须低于标价，求助须高于悬赏。返回 None 表示不可还价"""
    db = get_db()
    if c["form"] == "trade":
        skus = db.execute("SELECT * FROM skus WHERE content_id=? ORDER BY id", (c["id"],)).fetchall()
        if not skus:
            return None
        sku = next((s for s in skus if s["id"] == sku_id), skus[0])
        base = round(sku["price"], 2)
        if base <= 0.02:
            return None
        return {"sku": sku, "base": base, "min": 0.01, "max": round(base - 0.01, 2),
                "tip": "报价需低于所选规格的标价（当前 ¥%.2f）" % base}
    if c["form"] == "help":
        h = db.execute("SELECT * FROM help_req WHERE content_id=?", (c["id"],)).fetchone()
        if not h:
            return None
        base = round(h["reward"], 2)
        return {"sku": None, "base": base, "min": round(base + 0.01, 2),
                "max": round(base + max(base * 4, 200), 2), "h": h,
                "tip": "加价需高于当前悬赏 ¥%.2f" % base}
    return None


def offer_quota(uid, cid):
    since = (datetime.now() - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
    used = get_db().execute(
        "SELECT COUNT(*) c FROM offers WHERE from_id=? AND content_id=? AND created_at>=?",
        (uid, cid, since)).fetchone()["c"]
    return max(0, OFFER_MAX_DAILY - used)


def offer_state(c, uid):
    """详情页展示用：我的还价状态、能否再还价"""
    db = get_db()
    my = db.execute("SELECT * FROM offers WHERE content_id=? AND from_id=? ORDER BY id DESC LIMIT 1",
                    (c["id"], uid)).fetchone()
    quota = offer_quota(uid, c["id"])
    can = (c["status"] == "open" and c["audit"] == "online" and quota > 0
           and not (my and my["status"] == "open"))
    if c["form"] == "help":
        ho = db.execute("SELECT * FROM help_orders WHERE content_id=? AND helper_id=? "
                        "AND status IN ('working','submitted')", (c["id"], uid)).fetchone()
        if ho:
            can = False
    return {"my": my, "quota": quota, "can": can}


@app.route("/content/<int:cid>/offer", methods=["POST"])
@login_required
def offer_create(cid):
    db = get_db()
    c = db.execute("SELECT * FROM contents WHERE id=? AND audit='online'", (cid,)).fetchone()
    if not c:
        abort(404)
    back = redirect(url_for("content_detail", cid=cid))
    if c["user_id"] == g.user["id"]:
        flash("不能对自己的内容还价", "error")
        return back
    if c["status"] != "open":
        flash("内容已结束，不能再还价", "error")
        return back

    scope = offer_scope(c, int(request.form.get("sku_id") or 0))
    if not scope:
        flash("该内容暂不支持还价", "error")
        return back
    try:
        price = round(float(request.form.get("price", "")), 2)
    except ValueError:
        flash("请输入有效金额", "error")
        return back
    if price < scope["min"] or price > scope["max"]:
        flash("还价需在 ¥%.2f ~ ¥%.2f 之间" % (scope["min"], scope["max"]), "error")
        return back
    if offer_quota(g.user["id"], cid) <= 0:
        flash("24 小时内最多还价 3 次，请稍后再试", "error")
        return back
    if c["form"] == "help":
        h = scope["h"]
        if h["taken"] >= h["quota"]:
            flash("名额已满，无法还价", "error")
            return back
        if db.execute("SELECT 1 FROM help_orders WHERE content_id=? AND helper_id=? "
                      "AND status IN ('working','submitted')", (cid, g.user["id"])).fetchone():
            flash("你已在履约中，无需还价", "error")
            return back

    note = request.form.get("note", "").strip()[:60]
    conv = deal_conv(c, g.user["id"])
    db.execute("UPDATE offers SET status='superseded', responded_at=? "
               "WHERE content_id=? AND from_id=? AND status='open'", (now(), cid, g.user["id"]))
    cur = db.execute(
        "INSERT INTO offers (content_id,sku_id,from_id,to_id,form,price,base_price,status,note,conv_id,"
        "created_at,expire_at) VALUES (?,?,?,?,?,?,?,'open',?,?,?,?)",
        (cid, scope["sku"]["id"] if scope["sku"] else 0, g.user["id"], c["user_id"], c["form"],
         price, scope["base"], note, conv["id"], now(),
         (datetime.now() + timedelta(hours=OFFER_TTL_HOURS)).strftime("%Y-%m-%d %H:%M:%S")))
    oid = cur.lastrowid
    db.commit()
    body = f"{g.user['nickname']} 还价 ¥{price:.2f}" + (f"（{note}）" if note else "") \
           + f"，24 小时内有效。还剩 {offer_quota(g.user['id'], cid)} 次还价机会"
    post_msg(conv["id"], 0, body, {"t": "offer", "id": oid})
    flash("还价已发出，对方会在私信里回复你", "ok")
    return back


@app.route("/offer/<int:oid>/accept", methods=["POST"])
@login_required
def offer_accept(oid):
    db = get_db()
    f = db.execute("SELECT * FROM offers WHERE id=?", (oid,)).fetchone()
    if not f:
        abort(404)
    if f["to_id"] != g.user["id"] and g.user["role"] != "admin":
        abort(403)
    c = db.execute("SELECT * FROM contents WHERE id=?", (f["content_id"],)).fetchone()
    back = redirect(url_for("content_detail", cid=f["content_id"]))
    if f["status"] != "open":
        flash("该还价已处理或已过期", "warn")
        return back
    if c["status"] != "open":
        db.execute("UPDATE offers SET status='rejected', responded_at=? WHERE id=?", (now(), oid))
        db.commit()
        flash("内容已结束，无法按此还价成交", "error")
        return back

    if f["form"] == "trade":
        sku = db.execute("SELECT * FROM skus WHERE id=?", (f["sku_id"],)).fetchone()
        if not sku or sku["stock"] < 1:
            db.execute("UPDATE offers SET status='rejected', responded_at=? WHERE id=?", (now(), oid))
            db.commit()
            flash("库存不足，已自动拒绝该还价", "error")
            return back
        new_oid = create_trade_order(c, sku, f["from_id"], 1, price=f["price"])
        if not new_oid:
            flash("下单失败，库存不足", "error")
            return back
        db.execute("UPDATE offers SET status='accepted', order_id=?, responded_at=? WHERE id=?",
                   (new_oid, now(), oid))
        db.execute("UPDATE offers SET status='superseded', responded_at=? "
                   "WHERE content_id=? AND status='open' AND id<>?", (now(), f["content_id"], oid))
        db.commit()
        o = db.execute("SELECT * FROM orders WHERE id=?", (new_oid,)).fetchone()
        post_msg(f["conv_id"], 0,
                 f"卖家同意了还价，已按 ¥{o['amount']:.2f} 生成订单，请买家在 {ORDER_EXPIRE_MIN} 分钟内付款",
                 {"t": "order", "id": new_oid})
        flash("已同意，订单已生成，等待对方付款", "ok")
        return back

    # 求助：发布者同意接单人的加价，需补足托管差额
    h = db.execute("SELECT * FROM help_req WHERE content_id=?", (f["content_id"],)).fetchone()
    if not h:
        abort(404)
    if h["taken"] >= h["quota"]:
        flash("名额已满，无法成交", "error")
        return back
    already = round(h["reward"], 2) if h["escrowed"] else 0.0
    unit = round(f["price"], 2)
    quota = max(1, h["quota"] or 1)
    delta = round((unit - already) * quota, 2)
    if delta > 0:
        w = ensure_wallet(g.user["id"])
        if w["available"] + 1e-9 < delta:
            flash("余额不足，需再托管 ¥%.2f（%d 人 × 差额 ¥%.2f），请先充值后重试"
                  % (delta, quota, unit - already), "error")
            return back
        to_frozen(g.user["id"], delta, "悬赏加价补足", f"offer:{oid}")
    db.execute("UPDATE help_req SET reward=?, escrowed=1, amount_total=amount_total+? WHERE content_id=?",
               (unit, max(0.0, delta), f["content_id"]))
    cur = db.execute("INSERT INTO help_orders (content_id,helper_id,status,created_at) VALUES (?,?,'working',?)",
                     (f["content_id"], f["from_id"], now()))
    hid = cur.lastrowid
    db.execute("UPDATE help_req SET taken = taken + 1 WHERE content_id=?", (f["content_id"],))
    db.execute("UPDATE offers SET status='accepted', help_id=?, responded_at=? WHERE id=?", (hid, now(), oid))
    db.execute("UPDATE offers SET status='superseded', responded_at=? WHERE content_id=? AND status='open' AND id<>?",
               (now(), f["content_id"], oid))
    db.commit()
    ho = db.execute("SELECT * FROM help_orders WHERE id=?", (hid,)).fetchone()
    post_msg(conv_id := f["conv_id"], 0,
             f"发布者同意了还价，报酬按 ¥{f['price']:.2f} 托管，接单成功，请开始履约",
             {"t": "help", "id": hid})
    flash("已同意，按新报酬接单成功，差额已补足托管", "ok")
    return back


@app.route("/offer/<int:oid>/reject", methods=["POST"])
@login_required
def offer_reject(oid):
    db = get_db()
    f = db.execute("SELECT * FROM offers WHERE id=?", (oid,)).fetchone()
    if not f:
        abort(404)
    if f["to_id"] != g.user["id"] and g.user["role"] != "admin":
        abort(403)
    if f["status"] == "open":
        db.execute("UPDATE offers SET status='rejected', note=?, responded_at=? WHERE id=?",
                   ((request.form.get("note", "").strip()[:60] or f["note"]), now(), oid))
        db.commit()
        post_msg(f["conv_id"], 0, "对方不同意你的还价，可重新还价（24 小时内最多 3 次）",
                 {"t": "offer", "id": oid})
        flash("已拒绝该还价", "ok")
    return redirect(url_for("content_detail", cid=f["content_id"]))


@app.route("/offer/<int:oid>/cancel", methods=["POST"])
@login_required
def offer_cancel(oid):
    db = get_db()
    f = db.execute("SELECT * FROM offers WHERE id=?", (oid,)).fetchone()
    if not f:
        abort(404)
    if f["from_id"] == g.user["id"] and f["status"] == "open":
        db.execute("UPDATE offers SET status='cancelled', responded_at=? WHERE id=?", (now(), oid))
        db.commit()
        post_msg(f["conv_id"], 0, "还价已撤回", {"t": "offer", "id": oid})
    return redirect(url_for("content_detail", cid=f["content_id"]))


# ============ 支付回调 / 查单 ============
@app.route("/pay/notify/epay", methods=["GET", "POST"])
def pay_notify_epay():
    """易支付异步通知：GET 或 POST 表单，验签后落账"""
    params = request.values.to_dict()
    c = pay_conf()
    try:
        r = pays.Epay(c).verify(params)
    except Exception as e:
        app.logger.warning("epay verify error: %s", e)
        return "fail"
    if not r or not r["ok"]:
        return "fail"
    p = get_db().execute("SELECT * FROM payments WHERE out_trade_no=?", (r["out_trade_no"],)).fetchone()
    if not p:
        return "fail"
    if abs(p["amount"] - r["money"]) > 0.01:
        return "fail"
    complete_payment(r["out_trade_no"], r["trade_no"], json.dumps(params, ensure_ascii=False))
    return "success"


@app.route("/pay/notify/wechat", methods=["POST"])
def pay_notify_wechat():
    """微信支付 APIv3 回调：验签 + AES-GCM 解密"""
    c = pay_conf()
    body = request.get_data()
    try:
        data = pays.Wechat(c).verify_notify(request.headers, body)
    except Exception as e:
        app.logger.warning("wx notify error: %s", e)
        return {"code": "FAIL", "message": str(e)[:80]}, 401
    if data.get("trade_state") != "SUCCESS":
        return {"code": "SUCCESS", "message": "ignored"}
    no = data.get("out_trade_no", "")
    p = get_db().execute("SELECT * FROM payments WHERE out_trade_no=?", (no,)).fetchone()
    if not p:
        return {"code": "FAIL", "message": "unknown trade"}, 404
    paid_fen = (data.get("amount") or {}).get("total", 0)
    if abs(p["amount"] * 100 - paid_fen) > 1:
        return {"code": "FAIL", "message": "amount mismatch"}, 400
    complete_payment(no, data.get("transaction_id", ""), json.dumps(data, ensure_ascii=False))
    return {"code": "SUCCESS", "message": "OK"}


@app.route("/pay/return/<no>")
def pay_return(no):
    p = get_db().execute("SELECT * FROM payments WHERE out_trade_no=?", (no,)).fetchone()
    if not p:
        abort(404)
    if p["status"] != "paid" and p["channel"].startswith("epay"):
        # 同步返回先主动查一次单，避免异步通知延迟
        try:
            q = pays.Epay(pay_conf()).query(no)
            if str(q.get("status")) == "1":
                complete_payment(no, q.get("trade_no", ""), json.dumps(q, ensure_ascii=False))
        except Exception:
            pass
    if p["kind"] == "order":
        return redirect(url_for("order_pay", oid=p["ref_id"]))
    return redirect(url_for("wallet"))


@app.route("/pay/status/<no>")
def pay_status(no):
    """收银台轮询：返回 {paid: bool}；微信通道顺带主动查单"""
    p = get_db().execute("SELECT * FROM payments WHERE out_trade_no=?", (no,)).fetchone()
    if not p:
        return {"ok": False, "paid": False}
    if p["status"] != "paid" and p["channel"] == "wechat":
        try:
            q = pays.Wechat(pay_conf()).query(no)
            if q.get("trade_state") == "SUCCESS":
                complete_payment(no, q.get("transaction_id", ""), json.dumps(q, ensure_ascii=False))
        except Exception:
            pass
    p = get_db().execute("SELECT status,kind,ref_id FROM payments WHERE out_trade_no=?", (no,)).fetchone()
    paid = p["status"] == "paid"
    return {"ok": True, "paid": paid,
            "next": url_for("order_pay", oid=p["ref_id"]) if paid and p["kind"] == "order" else url_for("wallet")}


# ============ 求助：接单 / 提交 / 确认 ============
@app.route("/help/<int:cid>/take", methods=["POST"])
@login_required
def help_take(cid):
    db = get_db()
    h = db.execute("SELECT * FROM help_req WHERE content_id=?", (cid,)).fetchone()
    c = db.execute("SELECT * FROM contents WHERE id=?", (cid,)).fetchone()
    if not h or not c:
        abort(404)
    if c["user_id"] == g.user["id"]:
        flash("不能接自己的求助", "error")
    elif not h["escrowed"] and h["reward"] > 0:
        flash("该悬赏尚未托管，暂不可接单", "error")
    elif h["taken"] >= h["quota"]:
        flash("名额已满", "error")
    elif db.execute("SELECT 1 FROM help_orders WHERE content_id=? AND helper_id=?", (cid, g.user["id"])).fetchone():
        flash("你已经接过这条求助", "error")
    else:
        cur = db.execute("INSERT INTO help_orders (content_id,helper_id,status,created_at) VALUES (?,?,'working',?)",
                         (cid, g.user["id"], now()))
        hid = cur.lastrowid
        db.execute("UPDATE help_req SET taken = taken + 1 WHERE content_id=?", (cid,))
        db.commit()
        ho = db.execute("SELECT * FROM help_orders WHERE id=?", (hid,)).fetchone()
        help_say(ho, f"{g.user['nickname']} 接单成功，已开始履约「{c['title'][:20]}」"
                     + (f"，报酬 ¥{h['reward']:.2f}/人（平台已托管）" if h["reward"] > 0 else "，纯互助无报酬"), with_card=True)
        left = max(0, h["quota"] - (h["taken"] + 1))
        notify(c["user_id"], "order", "你的求助已被接单",
               f"{g.user['nickname']} 接了「{c['title'][:16]}」"
               + (f"，报酬 ¥{h['reward']:.2f} 已托管，确认完成后打款给 TA" if h["reward"] > 0 else "")
               + (f"；还差 {left} 人" if left else "；名额已接满"), f"c:{cid}")
        if left == 0:
            notify(c["user_id"], "order", "名额已接满",
                   f"「{c['title'][:16]}」{h['quota']} 个名额已全部接单，确认完成后平台自动结算", f"c:{cid}")
        flash("接单成功，完成后请提交", "ok")
    return redirect(url_for("content_detail", cid=cid))


@app.route("/help/order/<int:hid>/<action>", methods=["POST"])
@login_required
def help_action(hid, action):
    db = get_db()
    ho = db.execute("SELECT * FROM help_orders WHERE id=?", (hid,)).fetchone()
    if not ho:
        abort(404)
    h = db.execute("SELECT * FROM help_req WHERE content_id=?", (ho["content_id"],)).fetchone()
    c = db.execute("SELECT * FROM contents WHERE id=?", (ho["content_id"],)).fetchone()

    if action == "submit" and ho["helper_id"] == g.user["id"] and ho["status"] == "working":
        db.execute("UPDATE help_orders SET status='submitted', submitted_at=? WHERE id=?", (now(), hid))
        db.commit()
        ho = db.execute("SELECT * FROM help_orders WHERE id=?", (hid,)).fetchone()
        help_say(ho, "帮助者已提交完成，请发布者核对后点「确认履约完毕」；72 小时未处理自动结算")
        flash("已提交，等待发布者确认", "ok")
    elif action == "confirm" and c["user_id"] == g.user["id"] and ho["status"] == "submitted":
        finish_help(hid)
        flash("已确认，报酬已结算给帮助者", "ok")
    elif action == "dispute" and c["user_id"] == g.user["id"] and ho["status"] == "submitted":
        db.execute("UPDATE help_orders SET status='working' WHERE id=?", (hid,))
        db.commit()
        notify(ho["helper_id"], "aftersale", "发布者提出异议",
               f"「{c['title']}」进入协商，报酬保持冻结", f"help:{c['id']}")
        flash("已提出异议，报酬继续冻结，请与对方沟通或等待管理员仲裁", "warn")
    return redirect(url_for("content_detail", cid=ho["content_id"]))


def finish_help(hid, auto=False):
    db = get_db()
    ho = db.execute("SELECT * FROM help_orders WHERE id=?", (hid,)).fetchone()
    h = db.execute("SELECT * FROM help_req WHERE content_id=?", (ho["content_id"],)).fetchone()
    c = db.execute("SELECT * FROM contents WHERE id=?", (ho["content_id"],)).fetchone()
    if not ho or ho["status"] != "submitted":
        return
    reward = h["reward"]
    fee = round(reward * FEE_RATE, 2)
    net = round(reward - fee, 2)
    db.execute("UPDATE help_orders SET status='done' WHERE id=?", (hid,))
    db.execute("UPDATE help_req SET taken = taken - 1, settled = settled + ? WHERE content_id=?",
               (round(reward, 2), ho["content_id"]))
    db.commit()
    if reward > 0:
        platform_out(net, "悬赏结算出账", f"help:{hid}")
        credit(ho["helper_id"], net, "悬赏结算", f"help:{hid}")
    ho = db.execute("SELECT * FROM help_orders WHERE id=?", (hid,)).fetchone()
    help_say(ho, f"悬赏已结算给帮助者 ¥{net:.2f}" + ("（超时自动确认）" if auto else "（发布者已确认）"))
    remain = db.execute("SELECT taken FROM help_req WHERE content_id=?", (ho["content_id"],)).fetchone()["taken"]
    if remain <= 0:
        db.execute("UPDATE contents SET status='closed' WHERE id=?", (ho["content_id"],))
        db.commit()


# ============ 消息 ============
def get_or_make_conv(kind, a, b, title="", ref=""):
    db = get_db()
    row = db.execute("SELECT * FROM conversations WHERE kind=? AND user_a=? AND user_b=? AND ref=?",
                     (kind, a, b, ref)).fetchone()
    if row:
        return row
    db.execute("INSERT INTO conversations (kind,user_a,user_b,title,ref,last_msg,last_at)"
               " VALUES (?,?,?,?,?,'',?)", (kind, a, b, title, ref, now()))
    db.commit()
    return db.execute("SELECT * FROM conversations WHERE kind=? AND user_a=? AND user_b=? AND ref=?",
                      (kind, a, b, ref)).fetchone()


def post_msg(conv_id, sender_id, body, card=None):
    """往会话里写一条消息，card 为卡片定位信息（订单/求助/还价）"""
    db = get_db()
    c = json.dumps(card, ensure_ascii=False) if card else ""
    db.execute("INSERT INTO messages (conv_id,sender_id,body,card,is_read,created_at) VALUES (?,?,?,?,0,?)",
               (conv_id, sender_id, body, c, now()))
    db.execute("UPDATE conversations SET last_msg=?, last_at=? WHERE id=?", (body[:40], now(), conv_id))
    db.commit()


def notify(uid, kind, title, body, ref="", card=None):
    """系统侧发起的会话消息：平台(id=0) 发给用户（站内必达，微信侧能发就发）"""
    conv = get_or_make_conv(kind, 0, uid, title, ref)
    db = get_db()
    db.execute("UPDATE conversations SET title=? WHERE id=?", (title, conv["id"]))
    db.commit()
    post_msg(conv["id"], 0, body, card)
    wx_push(uid, title, body, ref)


def wx_push(uid, title, body, ref=""):
    """微信侧提醒：小程序订阅消息（有 openid + 模板才发，否则静默跳过）

    网页端在微信内置浏览器里无法主动推送，所以微信内的提醒统一走这里；
    小程序端调用 wx.requestSubscribeMessage 之后，服务端才能下发一次性订阅消息。
    """
    try:
        db = get_db()
        u = db.execute("SELECT wx_openid FROM users WHERE id=?", (uid,)).fetchone()
        if not u or not u["wx_openid"]:
            return
        wxmini.send_subscribe(db, u["wx_openid"], title, body, ref)
    except Exception:
        pass


def deal_conv(c, other_uid):
    """围绕一条内容的业务会话（还价、成单、履约进度都在这条会话里）"""
    title = "「%s」" % excerpt(c["body"] or c["title"], 16)
    return get_or_make_conv("deal", c["user_id"], other_uid, title, f"c:{c['id']}")


def deal_say(c, other_uid, body, card=None, sender_id=0):
    conv = deal_conv(c, other_uid)
    post_msg(conv["id"], sender_id, body, card)
    return conv


# ---------- 卡片渲染 ----------
def card_view(raw, uid):
    """把消息里的卡片 JSON 还原成模板可用的最新状态"""
    if not raw:
        return None
    try:
        d = json.loads(raw)
    except Exception:
        return None
    db = get_db()
    t, rid = d.get("t"), int(d.get("id") or 0)
    if t == "order":
        o = db.execute("SELECT o.*, c.title, u.nickname AS seller_name, b.nickname AS buyer_name "
                       "FROM orders o JOIN contents c ON c.id=o.content_id "
                       "JOIN users u ON u.id=o.seller_id JOIN users b ON b.id=o.buyer_id "
                       "WHERE o.id=?", (rid,)).fetchone()
        if not o:
            return None
        return {"t": "order", "o": o, "is_buyer": o["buyer_id"] == uid, "is_seller": o["seller_id"] == uid}
    if t == "help":
        ho = db.execute("SELECT ho.*, c.title, c.id AS cid, c.user_id AS owner_id, u.nickname AS helper_name "
                        "FROM help_orders ho JOIN contents c ON c.id=ho.content_id "
                        "JOIN users u ON u.id=ho.helper_id WHERE ho.id=?", (rid,)).fetchone()
        if not ho:
            return None
        h = db.execute("SELECT * FROM help_req WHERE content_id=?", (ho["content_id"],)).fetchone()
        return {"t": "help", "ho": ho, "h": h, "is_helper": ho["helper_id"] == uid,
                "is_owner": ho["owner_id"] == uid}
    if t == "offer":
        of = db.execute("SELECT f.*, c.title, u.nickname AS from_name FROM offers f "
                        "JOIN contents c ON c.id=f.content_id JOIN users u ON u.id=f.from_id "
                        "WHERE f.id=?", (rid,)).fetchone()
        if not of:
            return None
        return {"t": "offer", "f": of, "is_from": of["from_id"] == uid, "is_to": of["to_id"] == uid}
    return None


# ---------- 成交统一入口 ----------
def create_trade_order(c, sku, buyer_id, qty=1, price=None):
    """下单/还价成交共用：预占库存并生成待支付订单，返回订单 id（库存不足返回 None）"""
    db = get_db()
    unit = sku["price"] if price is None else price
    amount = round(unit * qty, 2)
    fee = round(amount * FEE_RATE, 2)
    cur = db.execute("UPDATE skus SET stock = stock - ? WHERE id=? AND stock >= ?", (qty, sku["id"], qty))
    if cur.rowcount <= 0:
        db.rollback()
        return None
    cur = db.execute(
        "INSERT INTO orders (content_id,sku_id,buyer_id,seller_id,qty,amount,fee,status,created_at,expire_at)"
        " VALUES (?,?,?,?,?,?,?,'unpaid',?,?)",
        (c["id"], sku["id"], buyer_id, c["user_id"], qty, amount, fee, now(),
         (datetime.now() + timedelta(minutes=ORDER_EXPIRE_MIN)).strftime("%Y-%m-%d %H:%M:%S")))
    oid = cur.lastrowid
    left = db.execute("SELECT COALESCE(SUM(stock),0) s FROM skus WHERE content_id=?",
                      (c["id"],)).fetchone()["s"]
    if left <= 0:
        db.execute("UPDATE contents SET status='closed' WHERE id=?", (c["id"],))
    db.commit()
    return oid


def order_say(o, body, with_card=False):
    """订单进度写进双方业务会话；with_card 时同时挂订单卡"""
    db = get_db()
    c = db.execute("SELECT * FROM contents WHERE id=?", (o["content_id"],)).fetchone()
    if not c:
        return
    conv = deal_conv(c, o["buyer_id"])
    post_msg(conv["id"], 0, body, {"t": "order", "id": o["id"]} if with_card else None)


def help_say(ho, body, with_card=False):
    db = get_db()
    c = db.execute("SELECT * FROM contents WHERE id=?", (ho["content_id"],)).fetchone()
    if not c:
        return
    conv = deal_conv(c, ho["helper_id"])
    post_msg(conv["id"], 0, body, {"t": "help", "id": ho["id"]} if with_card else None)


def deal_conv_id(cid, owner_id, other_id):
    row = get_db().execute("SELECT id FROM conversations WHERE kind='deal' AND user_a=? AND user_b=? AND ref=?",
                           (owner_id, other_id, f"c:{cid}")).fetchone()
    return row["id"] if row else 0


def msg_pin(uid):
    """消息页顶部的进行中订单 / 待回应还价"""
    db = get_db()
    orders = db.execute(
        "SELECT o.*, c.title, s.nickname AS seller_name, b.nickname AS buyer_name, c.user_id AS owner_id "
        "FROM orders o JOIN contents c ON c.id=o.content_id "
        "JOIN users s ON s.id=o.seller_id JOIN users b ON b.id=o.buyer_id "
        "WHERE (o.buyer_id=? OR o.seller_id=?) AND o.status IN ('unpaid','paid','shipped') "
        "ORDER BY o.id DESC LIMIT 5", (uid, uid)).fetchall()
    helps = db.execute(
        "SELECT ho.*, c.title, c.user_id AS owner_id, u.nickname AS helper_name "
        "FROM help_orders ho JOIN contents c ON c.id=ho.content_id JOIN users u ON u.id=ho.helper_id "
        "WHERE (ho.helper_id=? OR c.user_id=?) AND ho.status IN ('working','submitted') "
        "ORDER BY ho.id DESC LIMIT 5", (uid, uid)).fetchall()
    offers = db.execute(
        "SELECT f.*, c.title, u.nickname AS from_name FROM offers f "
        "JOIN contents c ON c.id=f.content_id JOIN users u ON u.id=f.from_id "
        "WHERE f.to_id=? AND f.status='open' ORDER BY f.id DESC LIMIT 5", (uid,)).fetchall()
    return {"orders": orders, "helps": helps, "offers": offers}


@app.route("/msg")
@login_required
def msg_list():
    db = get_db()
    convs = db.execute(
        "SELECT c.*, (SELECT COUNT(*) FROM messages m WHERE m.conv_id=c.id AND m.is_read=0 "
        "AND m.sender_id<>?) AS unread FROM conversations c WHERE c.user_a=? OR c.user_b=? "
        "ORDER BY c.last_at DESC", (g.user["id"], g.user["id"], g.user["id"])).fetchall()
    deals = [c for c in convs if c["kind"] == "deal"]
    others = [c for c in convs if c["kind"] != "deal"]
    return render_template("msg.html", convs=convs, deals=deals, others=others,
                           deal_unread=sum(c["unread"] or 0 for c in deals),
                           pin=msg_pin(g.user["id"]),
                           ORDER_ST={o: s for o, s in [
                               ("unpaid", "待付款"), ("paid", "待交付"), ("shipped", "待收货"),
                               ("done", "已完成"), ("closed", "已关闭"), ("refunding", "退款中"),
                               ("refunded", "已退款")]},
                           HELP_ST={"working": "履约中", "submitted": "待确认", "done": "已结算"})


@app.route("/msg/<int:cid>", methods=["GET", "POST"])
@login_required
def chat(cid):
    db = get_db()
    conv = db.execute("SELECT * FROM conversations WHERE id=?", (cid,)).fetchone()
    if not conv or g.user["id"] not in (conv["user_a"], conv["user_b"]):
        abort(404)
    if request.method == "POST":
        body = request.form.get("body", "").strip()
        if body:
            db.execute("INSERT INTO messages (conv_id,sender_id,body,is_read,created_at) VALUES (?,?,?,0,?)",
                       (cid, g.user["id"], body[:500], now()))
            db.execute("UPDATE conversations SET last_msg=?, last_at=? WHERE id=?",
                       (body[:40], now(), cid))
            db.commit()
        return redirect(url_for("chat", cid=cid))
    db.execute("UPDATE messages SET is_read=1 WHERE conv_id=? AND sender_id<>?", (cid, g.user["id"]))
    db.commit()
    rows = db.execute("SELECT m.*, u.nickname FROM messages m LEFT JOIN users u ON u.id=m.sender_id "
                      "WHERE m.conv_id=? ORDER BY m.id", (cid,)).fetchall()
    msgs = []
    for r in rows:
        m = dict(r)
        m["cv"] = card_view(m.get("card"), g.user["id"])
        msgs.append(m)
    # 会话顶部：当前进行中的业务单
    active = None
    if conv["kind"] == "deal" and conv["ref"].startswith("c:"):
        cid = int(conv["ref"].split(":")[1])
        cc = db.execute("SELECT * FROM contents WHERE id=?", (cid,)).fetchone()
        if cc and cc["form"] == "trade":
            o = db.execute("SELECT o.*, u.nickname AS seller_name, b.nickname AS buyer_name FROM orders o "
                           "JOIN users u ON u.id=o.seller_id JOIN users b ON b.id=o.buyer_id "
                           "WHERE o.content_id=? AND (o.buyer_id=? OR o.seller_id=?) "
                           "AND o.status IN ('unpaid','paid','shipped') ORDER BY o.id DESC LIMIT 1",
                           (cid, g.user["id"], g.user["id"])).fetchone()
            if o:
                active = {"t": "order", "o": o, "is_buyer": o["buyer_id"] == g.user["id"],
                          "is_seller": o["seller_id"] == g.user["id"]}
        elif cc and cc["form"] == "help":
            ho = db.execute("SELECT ho.*, c.user_id AS owner_id, u.nickname AS helper_name FROM help_orders ho "
                            "JOIN contents c ON c.id=ho.content_id JOIN users u ON u.id=ho.helper_id "
                            "WHERE ho.content_id=? AND ho.status IN ('working','submitted') "
                            "ORDER BY ho.id DESC LIMIT 1", (cid,)).fetchone()
            if ho:
                hh = db.execute("SELECT * FROM help_req WHERE content_id=?", (cid,)).fetchone()
                active = {"t": "help", "ho": ho, "h": hh, "is_helper": ho["helper_id"] == g.user["id"],
                          "is_owner": ho["owner_id"] == g.user["id"]}
    return render_template("chat.html", conv=conv, msgs=msgs, active=active,
                           ORDER_ST={"unpaid": "待付款", "paid": "待交付", "shipped": "待收货",
                                     "done": "已完成", "closed": "已关闭", "refunding": "退款中",
                                     "refunded": "已退款"},
                           HELP_ST={"working": "履约中", "submitted": "待确认", "done": "已结算", "closed": "已关闭"})


@app.route("/msg/start/<int:uid>", methods=["POST"])
@login_required
def msg_start(uid):
    if uid == g.user["id"]:
        return redirect(url_for("msg_list"))
    conv = get_or_make_conv("private", g.user["id"], uid, f"与 {g.user['nickname']} 的会话", "")
    return redirect(url_for("chat", cid=conv["id"]))


# ============ 我的 / 钱包 / 设置 ============
@app.route("/me")
@login_required
def me():
    db = get_db()
    w = ensure_wallet(g.user["id"])
    stat = {
        "pub": db.execute("SELECT COUNT(*) c FROM contents WHERE user_id=?", (g.user["id"],)).fetchone()["c"],
        "buy": db.execute("SELECT COUNT(*) c FROM orders WHERE buyer_id=?", (g.user["id"],)).fetchone()["c"],
        "sell": db.execute("SELECT COUNT(*) c FROM orders WHERE seller_id=?", (g.user["id"],)).fetchone()["c"],
        "help": db.execute("SELECT COUNT(*) c FROM help_orders WHERE helper_id=?", (g.user["id"],)).fetchone()["c"],
    }
    return render_template("me.html", w=w, stat=stat, schools=user_schools_of(g.user["id"]),
                           cur_school=current_school(g.user),
                           partner=db.execute("SELECT * FROM partners WHERE user_id=?", (g.user["id"],)).fetchall())


@app.route("/wallet")
@login_required
def wallet():
    db = get_db()
    w = ensure_wallet(g.user["id"])
    logs = db.execute("SELECT * FROM wallet_logs WHERE user_id=? ORDER BY id DESC LIMIT 50",
                      (g.user["id"],)).fetchall()
    wd = db.execute("SELECT * FROM withdrawals WHERE user_id=? ORDER BY id DESC LIMIT 20",
                    (g.user["id"],)).fetchall()
    return render_template("wallet.html", w=w, logs=logs, wd=wd, channels=pays.channels(db))


@app.route("/wallet/recharge", methods=["POST"])
@login_required
def recharge():
    try:
        amount = round(float(request.form.get("amount", "0")), 2)
    except ValueError:
        amount = 0
    if amount <= 0 or amount > 500:
        flash("充值金额需在 0.01 到 500 元之间", "error")
        return redirect(url_for("wallet"))
    channel = request.form.get("channel", "sandbox")
    no = create_payment("recharge", g.user["id"], amount, channel)
    try:
        res = pays.create_channel_payment(get_db(), channel, no, amount, "校园集市-余额充值", base_url())
    except Exception as e:
        get_db().execute("UPDATE payments SET status='failed', raw=? WHERE out_trade_no=?", (str(e)[:500], no))
        get_db().commit()
        flash(f"拉起支付失败：{e}", "error")
        return redirect(url_for("wallet"))
    if res["mode"] == "instant":
        complete_payment(no, "SANDBOX", "sandbox")
        flash(f"充值 ¥{amount:.2f} 成功（沙箱）", "ok")
        return redirect(url_for("wallet"))
    if res["mode"] == "redirect":
        return render_template("pay_redirect.html", action=res["action"], params=res["params"], no=no)
    return render_template("pay_qr.html", code_url=res["code_url"], no=no, o=None)


@app.route("/wallet/withdraw", methods=["POST"])
@login_required
def withdraw():
    db = get_db()
    try:
        amount = round(float(request.form.get("amount", "0")), 2)
    except ValueError:
        amount = 0
    w = ensure_wallet(g.user["id"])
    if not g.user["realname"]:
        flash("提现需先完成实名认证", "error")
        return redirect(url_for("settings"))
    if amount < 1 or amount > w["available"]:
        flash("提现金额不合法或超过可用余额", "error")
        return redirect(url_for("wallet"))
    db.execute("INSERT INTO withdrawals (user_id,amount,channel,status,created_at) VALUES (?,?,?,'pending',?)",
               (g.user["id"], amount, request.form.get("channel", "wechat"), now()))
    db.execute("UPDATE wallets SET available = available - ?, frozen = frozen + ? WHERE user_id=?",
               (amount, amount, g.user["id"]))
    db.commit()
    wlog(g.user["id"], "freeze", amount, "提现冻结", "withdraw")
    flash("提现申请已提交，等待审核（T+1）", "ok")
    return redirect(url_for("wallet"))


@app.route("/orders")
@login_required
def my_orders():
    db = get_db()
    role = request.args.get("role", "buy")
    field = "buyer_id" if role == "buy" else "seller_id"
    rows = db.execute(f"SELECT o.*, c.title, u.nickname AS other FROM orders o "
                      f"JOIN contents c ON c.id=o.content_id "
                      f"JOIN users u ON u.id={'seller_id' if role == 'buy' else 'buyer_id'} "
                      f"WHERE o.{field}=? ORDER BY o.id DESC", (g.user["id"],)).fetchall()
    return render_template("orders.html", rows=rows, role=role,
                           reviewed={r["ref_id"] for r in db.execute(
                               "SELECT ref_id FROM reviews WHERE kind='order' AND from_id=?",
                               (g.user["id"],)).fetchall()})


@app.route("/my/contents")
@login_required
def my_contents():
    db = get_db()
    rows = db.execute("SELECT c.*, cat.name AS cat_name,"
                      " (SELECT MIN(price) FROM skus s WHERE s.content_id=c.id) AS min_price,"
                      " (SELECT reward FROM help_req h WHERE h.content_id=c.id) AS reward"
                      " FROM contents c JOIN categories cat ON cat.id=c.cat_id "
                      "WHERE c.user_id=? ORDER BY c.id DESC", (g.user["id"],)).fetchall()
    t = datetime.now()
    out = []
    for r in rows:
        d = dict(r)
        has_value = (r["form"] == "trade" and (r["min_price"] or 0) > 0) or \
                    (r["form"] == "help" and (r["reward"] or 0) > 0)
        cd = 0
        if r["bumped_at"]:
            try:
                cd = int(BUMP_COOLDOWN_MIN - (t - datetime.strptime(r["bumped_at"], "%Y-%m-%d %H:%M:%S")).total_seconds() / 60)
            except ValueError:
                cd = 0
        d["has_value"] = has_value
        d["cooldown"] = max(0, cd)
        d["can_bump"] = has_value and r["audit"] == "online" and r["status"] == "open" and d["cooldown"] == 0
        out.append(d)
    return render_template("my_contents.html", rows=out)


@app.route("/my/helps")
@login_required
def my_helps():
    db = get_db()
    mine = db.execute("SELECT c.*, h.reward, h.quota, h.taken FROM contents c "
                      "JOIN help_req h ON h.content_id=c.id WHERE c.user_id=? ORDER BY c.id DESC",
                      (g.user["id"],)).fetchall()
    took = db.execute("SELECT ho.*, c.title, c.id AS cid, h.reward FROM help_orders ho "
                      "JOIN contents c ON c.id=ho.content_id JOIN help_req h ON h.content_id=c.id "
                      "WHERE ho.helper_id=? ORDER BY ho.id DESC", (g.user["id"],)).fetchall()
    return render_template("my_helps.html", mine=mine, took=took,
                           reviewed={r["ref_id"] for r in db.execute(
                               "SELECT ref_id FROM reviews WHERE kind='help' AND from_id=?",
                               (g.user["id"],)).fetchall()})


@app.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    db = get_db()
    if request.method == "POST":
        act = request.form.get("act", "profile")
        if act == "password":
            old = request.form.get("old", "")
            new = request.form.get("new", "")
            new2 = request.form.get("new2", "")
            if g.user["pwd_set"] and not check_password_hash(g.user["password_hash"], old):
                flash("原密码不对", "error")
            elif len(new) < 6:
                flash("新密码至少 6 位", "error")
            elif new != new2:
                flash("两次输入不一致", "error")
            else:
                db.execute("UPDATE users SET password_hash=?, pwd_set=1 WHERE id=?",
                           (generate_password_hash(new), g.user["id"]))
                db.commit()
                flash("密码已设置，之后可用账号密码登录", "ok")
            return redirect(url_for("settings"))

        nickname = request.form.get("nickname", "").strip()
        realname = request.form.get("realname", "").strip()
        phone = request.form.get("phone", "").strip()
        if nickname and not (2 <= len(nickname) <= 20):
            flash("昵称需 2-20 个字", "error")
            return redirect(url_for("settings"))
        if nickname and nickname != g.user["nickname"]:
            db.execute("UPDATE users SET nickname=? WHERE id=?", (nickname, g.user["id"]))
            # 微信账号的登录名跟随昵称，保留唯一性
            if g.user["wx_openid"]:
                db.execute("UPDATE users SET username=? WHERE id=?",
                           (_uniq_username(db, nickname), g.user["id"]))
        db.execute("UPDATE users SET realname=?, phone=?, signature=? WHERE id=?",
                   (realname, phone, request.form.get("signature", "").strip()[:60], g.user["id"]))
        # 头像：上传优先，其次「改回微信头像」
        f = request.files.get("avatar")
        if f and f.filename:
            ext = f.filename.rsplit(".", 1)[-1].lower()
            if ext in ALLOWED_EXT:
                name = f"ava_{uuid.uuid4().hex}.{ext}"
                f.save(os.path.join(UPLOAD_DIR, name))
                db.execute("UPDATE users SET avatar=? WHERE id=?", (name, g.user["id"]))
            else:
                flash("头像仅支持 png/jpg/jpeg/gif/webp", "error")
        elif request.form.get("avatar_reset"):
            db.execute("UPDATE users SET avatar='' WHERE id=?", (g.user["id"],))
        db.commit()
        flash("资料已保存", "ok")
        return redirect(url_for("settings"))
    wx = wx_login_conf()
    return render_template("settings.html", wx_on=(wx["wx_login_on"] == "1" and bool(wx["wx_login_appid"])))


# ============ 我的校园（多校园） ============
@app.route("/my/schools")
@login_required
def my_schools():
    joined = user_schools_of(g.user["id"])
    joined_ids = {s["id"] for s in joined}
    joinable = [s for s in schools_joinable() if s["id"] not in joined_ids]
    return render_template("schools.html", joined=joined, joinable=joinable,
                           cur=g.user["school_id"] or 0, next=request.args.get("next", ""))


@app.route("/my/schools/join", methods=["POST"])
@login_required
def my_schools_join():
    try:
        sid = int(request.form.get("school_id", "0") or 0)
    except ValueError:
        sid = 0
    okj, msg = join_school(g.user["id"], sid)
    flash("已加入该校园" if okj else msg, "ok" if okj else "error")
    return redirect(url_for("my_schools", next=request.form.get("next", "")))


@app.route("/my/schools/switch", methods=["POST"])
@login_required
def my_schools_switch():
    try:
        sid = int(request.form.get("school_id", "0") or 0)
    except ValueError:
        sid = 0
    oks, msg = switch_school(g.user["id"], sid)
    flash("已切换当前校园" if oks else msg, "ok" if oks else "error")
    return redirect(request.form.get("next") or url_for("my_schools"))


@app.route("/s/<int:sid>")
def school_home(sid):
    """校园主页：他人点进来看的是预览模式，只读，不能发布"""
    db = get_db()
    s = school_by_id(sid)
    if not s:
        abort(404)
    items = db.execute(
        "SELECT c.*, u.nickname, u.avatar FROM contents c JOIN users u ON u.id=c.user_id "
        "WHERE c.school_id=? AND c.audit='online' AND c.status='open' AND IFNULL(c.visible,1)=1 "
        "ORDER BY IFNULL(c.weight,100) ASC,"
        " COALESCE(NULLIF(c.bumped_at,''), c.created_at) DESC, c.id DESC LIMIT 60",
        (sid,)).fetchall()
    data = []
    for it in items:
        d = dict(it)
        if it["form"] == "trade":
            sk = db.execute("SELECT MIN(price) p FROM skus WHERE content_id=?", (it["id"],)).fetchone()
            d["price"] = sk["p"] or 0
        elif it["form"] == "help":
            h = db.execute("SELECT reward,quota,taken FROM help_req WHERE content_id=?", (it["id"],)).fetchone()
            d["reward"] = h["reward"] if h else 0
            d["quota"] = h["quota"] if h else 1
            d["taken"] = h["taken"] if h else 0
        data.append(d)
    joined = bool(g.user) and bool(db.execute(
        "SELECT 1 FROM user_schools WHERE user_id=? AND school_id=?", (g.user["id"], sid)).fetchone())
    stat = {"members": db.execute("SELECT COUNT(*) c FROM user_schools WHERE school_id=?", (sid,)).fetchone()["c"],
            "partners": db.execute("SELECT COUNT(*) c FROM users WHERE role='partner' AND status='active' "
                                   "AND school_id=?", (sid,)).fetchone()["c"],
            "posts": len(data)}
    return render_template("school.html", s=s, items=data, joined=joined, cur_sid=(g.user["school_id"] or 0) if g.user else 0,
                           stat=stat, is_cur=bool(g.user) and (g.user["school_id"] or 0) == sid)


# ============ 五星评价 ============
def _review_target(kind, rid):
    """返回 (ok, err, ctx)：ctx 含 to_id / content_id / title"""
    db = get_db()
    if kind == "order":
        o = db.execute("SELECT o.*, c.title, c.user_id AS owner FROM orders o "
                       "JOIN contents c ON c.id=o.content_id WHERE o.id=?", (rid,)).fetchone()
        if not o:
            return False, "订单不存在", None
        if g.user["id"] not in (o["buyer_id"], o["seller_id"]):
            return False, "不是这笔订单的当事人", None
        if o["status"] != "done":
            return False, "订单还没完成，先完成后才能评价", None
        to_id = o["seller_id"] if g.user["id"] == o["buyer_id"] else o["buyer_id"]
        return True, "", {"to_id": to_id, "content_id": o["content_id"], "title": o["title"],
                          "ref": o["id"]}
    h = db.execute("SELECT ho.*, c.title, c.user_id AS owner FROM help_orders ho "
                   "JOIN contents c ON c.id=ho.content_id WHERE ho.id=?", (rid,)).fetchone()
    if not h:
        return False, "互助单不存在", None
    if g.user["id"] not in (h["helper_id"], h["owner"]):
        return False, "不是这笔互助的当事人", None
    if h["status"] != "done":
        return False, "互助还没结算，结算后才能评价", None
    to_id = h["owner"] if g.user["id"] == h["helper_id"] else h["helper_id"]
    return True, "", {"to_id": to_id, "content_id": h["content_id"], "title": h["title"], "ref": h["id"]}


@app.route("/review/<kind>/<int:rid>", methods=["GET", "POST"])
@login_required
def review(kind, rid):
    if kind not in ("order", "help"):
        abort(404)
    okt, msg, ctx = _review_target(kind, rid)
    if not okt:
        flash(msg, "error")
        return redirect(url_for("my_orders" if kind == "order" else "my_helps"))
    done = review_of(kind, rid, g.user["id"])
    if request.method == "POST":
        if done:
            flash("你已经评价过这笔交易", "warn")
        else:
            try:
                stars = int(request.form.get("stars", "5") or 5)
            except ValueError:
                stars = 5
            okr, msg = add_review(kind, rid, g.user["id"], ctx["to_id"], ctx["content_id"],
                                  stars, request.form.get("comment", "").strip())
            flash("评价已提交，感谢反馈" if okr else msg, "ok" if okr else "error")
            done = review_of(kind, rid, g.user["id"])
        return redirect(url_for("user_profile", uid=ctx["to_id"]))
    other = get_db().execute("SELECT * FROM users WHERE id=?", (ctx["to_id"],)).fetchone()
    return render_template("review.html", kind=kind, rid=rid, ctx=ctx, other=other, done=done)


# ============ 第三方接入（与「合伙人」是两种完全不同的身份） ============
@app.route("/partner", methods=["GET", "POST"])
@login_required
def partner_center():
    """任何个人用户都能申请：填名称 + 接口地址 → 联系管理员人工审核

    通过后只是在「拓展功能」里多一个入口，不会获得任何管理权限；
    合伙人则是二级管理员（共享管理后台、只能管本校），由管理员在后台单独任命。
    """
    db = get_db()
    contact = get_setting("admin_contact", "") or "管理员（请在管理后台「审批规则」里填写联系方式）"
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        url = request.form.get("url", "").strip()
        if not name or not url.startswith("https://"):
            flash("名称必填，接口地址必须是 https 开头", "error")
        elif db.execute("SELECT 1 FROM partners WHERE user_id=? AND status='pending'",
                        (g.user["id"],)).fetchone():
            flash("你还有一条待审核的申请，请等管理员处理后再提交", "warn")
        else:
            db.execute("INSERT INTO partners (user_id,name,subcat,intro,url,status,school_id,created_at)"
                       " VALUES (?,?,?,?,?,'pending',?,?)",
                       (g.user["id"], name, request.form.get("subcat", ""),
                        request.form.get("intro", ""), url, g.user["school_id"] or 0, now()))
            db.commit()
            for a in db.execute("SELECT id FROM users WHERE role='admin'").fetchall():
                notify(a["id"], "notice", "新的第三方接入申请",
                       f"{g.user['nickname']} 申请接入「{name}」：{url[:40]}", "admin")
            flash(f"已提交。请联系管理员审核，管理员联系方式：{contact}", "ok")
            return redirect(url_for("partner_center", done="1"))
        return redirect(url_for("partner_center"))
    mine = db.execute("SELECT * FROM partners WHERE user_id=? ORDER BY id DESC", (g.user["id"],)).fetchall()
    return render_template("partner.html", mine=mine, contact=contact,
                           is_manager=g.user["role"] in ("partner", "admin"),
                           just_done=(request.args.get("done") == "1"))


# ============ 个人主页 ============
@app.route("/u/<int:uid>")
def user_profile(uid):
    db = get_db()
    u = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not u:
        abort(404)
    rows = db.execute("SELECT c.*, cat.name AS cat_name FROM contents c "
                      "JOIN categories cat ON cat.id=c.cat_id "
                      "WHERE c.user_id=? AND c.audit='online' AND c.status='open' AND IFNULL(c.visible,1)=1 "
                      "ORDER BY c.id DESC LIMIT 60", (uid,)).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        if r["form"] == "trade":
            s = db.execute("SELECT MIN(price) p FROM skus WHERE content_id=?", (r["id"],)).fetchone()
            d["min_price"] = s["p"] if s else 0
        elif r["form"] == "help":
            h = db.execute("SELECT reward,quota,taken FROM help_req WHERE content_id=?", (r["id"],)).fetchone()
            d["reward"] = h["reward"] if h else 0
            d["quota"] = h["quota"] if h else 1
            d["taken"] = h["taken"] if h else 0
        items.append(d)
    return render_template("profile.html", u=u, items=items, rep=reputation(uid),
                           schools=user_schools_of(uid), revs=reviews_about(uid),
                           is_self=(g.user and g.user["id"] == uid))


# ============ 独立管理端 ============
@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        u = request.form.get("username", "").strip()
        p = request.form.get("password", "")
        row = get_db().execute("SELECT * FROM users WHERE username=?", (u,)).fetchone()
        if not row or not check_password_hash(row["password_hash"], p):
            flash("账号或密码错误", "error")
        elif row["role"] not in ("admin", "partner"):
            flash("该账号没有管理权限（学生账号无法进入控制台）", "error")
        elif row["status"] == "banned":
            flash("账号已被封禁", "error")
        elif row["role"] == "partner" and not (row["school_id"] or 0):
            flash("合伙人账号还没绑定学校，请联系管理员设置后再登录", "error")
        else:
            session.clear()
            session["uid"] = row["id"]
            return redirect(url_for("admin"))
    if g.user and g.user["role"] in ("admin", "partner"):
        return redirect(url_for("admin"))
    return render_template("admin_login.html")


def _guard_school(sid):
    """管理员可管全站；合伙人仅本校"""
    if not g.user:
        abort(403)
    if g.user["role"] == "admin":
        return True
    if g.user["role"] == "partner" and g.user["school_id"] and int(sid or 0) == int(g.user["school_id"]):
        return True
    abort(403)


@app.route("/mod/content/<int:cid>/remove", methods=["POST"])
@login_required
def mod_content_remove(cid):
    db = get_db()
    c = db.execute("SELECT * FROM contents WHERE id=?", (cid,)).fetchone()
    if not c:
        abort(404)
    _guard_school(c["school_id"])
    reason = request.form.get("reason", "").strip()[:100]
    h = db.execute("SELECT * FROM help_req WHERE content_id=?", (cid,)).fetchone()
    db.execute("UPDATE contents SET status='deleted', del_reason=? WHERE id=?", (reason, cid))
    db.commit()
    refund = 0.0
    if h and h["escrowed"]:
        refund = round((h["amount_total"] or 0) - (h["settled"] or 0), 2)
        db.execute("UPDATE help_req SET escrowed=0 WHERE content_id=?", (cid,))
        db.commit()
        if refund > 0:
            platform_out(refund, "删帖退回悬赏", f"help:{cid}")
            credit(c["user_id"], refund, "帖子被删除，悬赏退回", f"help:{cid}")
    notify(c["user_id"], "notice", "内容已被删除",
           f"「{c['title'][:16]}」被管理员删除" + (f"，原因：{reason}" if reason else "。")
           + (f" 托管悬赏 ¥{refund:.2f} 已退回余额。" if refund > 0 else ""), f"c:{cid}")
    flash("已删除", "ok")
    return redirect(request.referrer or url_for("admin"))


@app.route("/mod/user/<int:uid>/mute", methods=["POST"])
@login_required
def mod_user_mute(uid):
    db = get_db()
    u = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not u:
        abort(404)
    _guard_school(u["school_id"])
    if u["role"] == "admin":
        flash("不能禁言管理员", "error")
        return redirect(request.referrer or url_for("admin"))
    try:
        hours = int(request.form.get("hours", "24") or 24)
    except ValueError:
        hours = 24
    until = (datetime.now() + timedelta(hours=max(1, hours))).strftime("%Y-%m-%d %H:%M:%S")
    db.execute("UPDATE users SET muted_until=? WHERE id=?", (until, uid))
    db.commit()
    notify(uid, "notice", "你被禁言",
           f"{g.user['nickname']} 将你禁言至 {until}，期间不能发布、评论与还价。", "settings")
    flash(f"已禁言至 {until}", "ok")
    return redirect(request.referrer or url_for("admin"))


@app.route("/mod/user/<int:uid>/unmute", methods=["POST"])
@login_required
def mod_user_unmute(uid):
    db = get_db()
    u = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not u:
        abort(404)
    _guard_school(u["school_id"])
    db.execute("UPDATE users SET muted_until='' WHERE id=?", (uid,))
    db.commit()
    flash("已解除禁言", "ok")
    return redirect(request.referrer or url_for("admin"))


@app.route("/mod/user/<int:uid>/banreq", methods=["POST"])
@login_required
def mod_ban_request(uid):
    """合伙人只能提申请，管理员终审"""
    db = get_db()
    u = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not u:
        abort(404)
    _guard_school(u["school_id"])
    if g.user["role"] != "partner":
        abort(403)
    if db.execute("SELECT 1 FROM ban_requests WHERE target_id=? AND status='pending'", (uid,)).fetchone():
        flash("该用户已有待审核的封禁申请", "warn")
        return redirect(request.referrer or url_for("partner_console"))
    db.execute("INSERT INTO ban_requests (school_id,partner_id,target_id,reason,status,created_at)"
               " VALUES (?,?,?,?,'pending',?)",
               (g.user["school_id"], g.user["id"], uid, request.form.get("reason", "")[:120], now()))
    db.commit()
    for a in db.execute("SELECT id FROM users WHERE role='admin'").fetchall():
        notify(a["id"], "notice", "新的封禁申请",
               f"{g.user['nickname']} 申请封禁「{u['nickname']}」：{request.form.get('reason', '')[:40]}", "admin")
    flash("已提交给管理员审核", "ok")
    return redirect(request.referrer or url_for("partner_console"))


@app.route("/admin/user/<int:uid>/ban", methods=["POST"])
@admin_required
def admin_user_ban(uid):
    db = get_db()
    u = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not u or u["role"] == "admin":
        flash("不能操作该账号", "error")
        return redirect(url_for("admin", tab="users"))
    on = request.form.get("on") == "1"
    db.execute("UPDATE users SET status=?, ban_reason=? WHERE id=?",
               ("banned" if on else "active", request.form.get("reason", "")[:100] if on else "", uid))
    db.commit()
    flash("已封禁" if on else "已解封", "ok")
    return redirect(url_for("admin", tab="users"))


@app.route("/admin/banreq/<int:rid>/<action>", methods=["POST"])
@admin_required
def admin_ban_request(rid, action):
    db = get_db()
    r = db.execute("SELECT * FROM ban_requests WHERE id=?", (rid,)).fetchone()
    if not r:
        abort(404)
    ok = action == "ok"
    db.execute("UPDATE ban_requests SET status=?, handled_at=?, admin_id=? WHERE id=?",
               ("approved" if ok else "rejected", now(), g.user["id"], rid))
    if ok:
        db.execute("UPDATE users SET status='banned', ban_reason=? WHERE id=? AND role<>'admin'",
                   ((r["reason"] or "合伙人申请封禁")[:100], r["target_id"]))
    db.commit()
    notify(r["target_id"], "notice", "账号处理结果", "你的账号已被封禁" if ok else "封禁申请未通过", "settings")
    notify(r["partner_id"], "notice", "封禁申请已处理",
           ("已通过，账号已封禁" if ok else "已驳回"), "admin")
    flash("已处理", "ok")
    return redirect(url_for("admin", tab="banreq"))


@app.route("/admin/rule/save", methods=["POST"])
@mod_required
def admin_rule_save():
    if g.user["role"] == "partner":
        # 合伙人可调本校内容是否自动审批，但改动记一条通知给管理员
        set_setting("auto_audit_on", "1" if request.form.get("auto_audit_on") else "0")
        off = [f for f in ("trade", "help", "post") if request.form.get(f"need_review_{f}")]
        set_setting("auto_audit_off_forms", ",".join(off))
        for a in get_db().execute("SELECT id FROM users WHERE role='admin'").fetchall():
            notify(a["id"], "notice", "审批规则被修改",
                   f"{g.user['nickname']}（{g.user['school'] or '未设学校'}）修改了自动审批规则", "admin")
    else:
        set_setting("auto_audit_on", "1" if request.form.get("auto_audit_on") else "0")
        off = [f for f in ("trade", "help", "post") if request.form.get(f"need_review_{f}")]
        set_setting("auto_audit_off_forms", ",".join(off))
    set_setting("admin_contact", (request.form.get("admin_contact") or "").strip()[:60])
    flash("审批规则已保存", "ok")
    return redirect(url_for("admin", tab="rule"))


@app.route("/admin/school/save", methods=["POST"])
@admin_required
def admin_school_save():
    db = get_db()
    name = (request.form.get("name") or "").strip()
    sid = request.form.get("id", "")
    if sid:
        db.execute("UPDATE schools SET name=?, status=? WHERE id=?",
                   (name, request.form.get("status", "on"), int(sid)))
    elif name:
        if not db.execute("SELECT 1 FROM schools WHERE name=?", (name,)).fetchone():
            db.execute("INSERT INTO schools (name,status,created_at) VALUES (?,'on',?)", (name, now()))
    db.commit()
    flash("学校已保存", "ok")
    return redirect(url_for("admin", tab="schools"))


PURGE_TABLES = [
    "payments", "wallet_logs", "wallets", "withdrawals", "offers", "messages",
    "conversations", "help_orders", "orders", "help_req", "comments", "skus",
    "trade_items", "contents", "reviews", "shop_reviews", "shops", "partners",
    "announcements", "ban_requests", "api_tokens",
]


@app.route("/admin/maintenance/purge-demo", methods=["POST"])
@admin_required
def admin_purge_demo():
    """正式上线前的清库：清空全部业务数据 + 非管理员账号，只留管理员与学校/分类配置。

    要求：当前管理员重新输入密码 + 手输确认词，且先自动备份数据库文件。
    """
    import shutil

    db = get_db()
    pwd = request.form.get("password", "")
    word = (request.form.get("confirm", "") or "").strip()
    new_pwd = (request.form.get("new_password", "") or "").strip()
    if not g.user["pwd_set"] or not check_password_hash(g.user["password_hash"], pwd):
        flash("管理员密码不正确，未执行清理", "error")
        return redirect(url_for("admin", tab="users"))
    if word != "清除演示数据":
        flash("确认词不正确（需手输：清除演示数据）", "error")
        return redirect(url_for("admin", tab="users"))

    backup = ""
    try:
        if os.path.exists(DB_PATH):
            backup = DB_PATH + ".bak-" + datetime.now().strftime("%Y%m%d%H%M%S")
            shutil.copy2(DB_PATH, backup)
    except Exception as e:  # 备份失败就拒绝清理
        flash("数据库备份失败，已中止：%s" % e, "error")
        return redirect(url_for("admin", tab="users"))

    admin_ids = [r["id"] for r in db.execute("SELECT id FROM users WHERE role='admin'").fetchall()]
    marks = ",".join("?" * len(admin_ids)) or "0"
    removed = {}
    for tb in PURGE_TABLES:
        try:
            removed[tb] = db.execute("DELETE FROM %s" % tb).rowcount
        except Exception:
            removed[tb] = 0
    # 账号：只保留管理员
    removed["users"] = db.execute(
        "DELETE FROM users WHERE role<>'admin'").rowcount
    # 校园关系：只保留管理员的归属
    if admin_ids:
        db.execute("DELETE FROM user_schools WHERE user_id NOT IN (%s)" % marks, tuple(admin_ids))
    else:
        db.execute("DELETE FROM user_schools")
    # 测试用的学校清掉（名称含“测试”），并把已删学校的关系一并清空
    gone = db.execute("SELECT id FROM schools WHERE name LIKE '%测试%'").fetchall()
    for s in gone:
        db.execute("DELETE FROM user_schools WHERE school_id=?", (s["id"],))
        db.execute("DELETE FROM schools WHERE id=?", (s["id"],))
    if new_pwd:
        if len(new_pwd) < 8:
            flash("新密码至少 8 位，密码未修改（其余清理已完成）", "error")
        else:
            db.execute("UPDATE users SET password_hash=? WHERE role='admin'",
                       (generate_password_hash(new_pwd),))
    db.commit()
    kept = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    flash("清理完成：删除内容 %s 条、订单 %s 笔、账号 %s 个、测试学校 %s 所；现存账号 %s 个（仅管理员）。数据库备份：%s"
          % (removed.get("contents", 0), removed.get("orders", 0) + removed.get("help_orders", 0),
             removed.get("users", 0), len(gone), kept, os.path.basename(backup) or "无"),
          "ok")
    return redirect(url_for("admin", tab="users"))


@app.route("/admin/user/<int:uid>/edit", methods=["POST"])
@admin_required
def admin_user_edit(uid):
    db = get_db()
    u = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not u:
        abort(404)
    school = (request.form.get("school") or "").strip()
    role = request.form.get("role") or u["role"]
    if u["role"] == "admin" and role != "admin":
        flash("不能降级超级管理员", "error")
        return redirect(url_for("admin", tab="users"))
    sid = school_id_by_name(db, school) if school else 0
    db.execute("UPDATE users SET school=?, school_id=?, role=? WHERE id=?", (school, sid, role, uid))
    if sid:
        # 归属学校同时记入「已加入」，保证个人主页的校园列表与权限一致
        db.execute("INSERT OR IGNORE INTO user_schools (user_id,school_id,created_at) VALUES (?,?,?)",
                   (uid, sid, now()))
    db.commit()
    flash("已保存", "ok")
    return redirect(url_for("admin", tab="users"))


@app.route("/partner/console")
@login_required
def partner_console():
    """旧入口保留：合伙人与管理员共用 /admin，直接跳过去"""
    if g.user["role"] not in ("partner", "admin"):
        abort(403)
    return redirect(url_for("admin", tab="content"))


# ============ 管理后台（管理员 + 合伙人共享同一套界面，合伙人只看本校） ============
@app.route("/admin")
def admin():
    if not g.user or g.user["role"] not in ("admin", "partner"):
        abort(403)
    db = get_db()
    is_admin = g.user["role"] == "admin"
    sid = int(g.user["school_id"] or 0) if not is_admin else 0
    if not is_admin and not sid:
        flash("你的账号还没有归属学校，请联系管理员在你名下设置学校后再进入治理台", "error")
        return redirect(url_for("me"))
    tab = request.args.get("tab") or ("audit" if is_admin else "content")
    allowed = ({"audit", "content", "schools", "users", "banreq", "rule", "cats",
                "partners", "withdraw", "dispute", "notice", "pay"} if is_admin
               else {"audit", "content", "users", "banreq", "rule", "partners"})
    if tab not in allowed:
        tab = "content"
    cscope = "" if is_admin else " AND c.school_id=?"
    cargs = () if is_admin else (sid,)
    uscope = "" if is_admin else " AND u.school_id=?"
    uargs = () if is_admin else (sid,)
    bscope = "" if is_admin else " WHERE r.partner_id=?"
    bargs = () if is_admin else (g.user["id"],)
    # 第三方接入：管理员看全站全部学校，合伙人只看自己归属学校
    pscope = "" if is_admin else " AND IFNULL(p.school_id,0)=?"
    pargs = () if is_admin else (sid,)
    data = {
        "contents": db.execute("SELECT c.*, u.nickname, cat.name AS cat_name FROM contents c "
                               "JOIN users u ON u.id=c.user_id JOIN categories cat ON cat.id=c.cat_id "
                               "WHERE c.audit='pending'" + cscope + " ORDER BY c.id DESC", cargs).fetchall(),
        # 内容管理：不再只列「在线且开放」，隐藏/已下架的内容也要能在这里重新显示与上架
        "open": db.execute("SELECT c.*, u.nickname, cat.name AS cat_name, s.name AS school_name"
                           " FROM contents c JOIN users u ON u.id=c.user_id"
                           " JOIN categories cat ON cat.id=c.cat_id"
                           " LEFT JOIN schools s ON s.id=c.school_id"
                           " WHERE c.audit='online' AND IFNULL(c.status,'open')<>'deleted'" + cscope +
                           " ORDER BY IFNULL(c.weight,100) ASC, c.id DESC LIMIT 100", cargs).fetchall(),
        # 分类：不分固定/运营，全部按后台权重排
        "cats": db.execute("SELECT c.*, (SELECT COUNT(*) FROM contents x WHERE x.cat_id=c.id) AS cnt "
                           "FROM categories c ORDER BY c.weight ASC, c.id ASC").fetchall(),
        "partners": db.execute("SELECT p.*, u.nickname, s.name AS school_name FROM partners p"
                               " JOIN users u ON u.id=p.user_id"
                               " LEFT JOIN schools s ON s.id=p.school_id"
                               " WHERE p.status='pending'" + pscope + " ORDER BY p.id DESC",
                               pargs).fetchall(),
        "partners_online": db.execute("SELECT p.*, u.nickname, s.name AS school_name FROM partners p"
                                      " JOIN users u ON u.id=p.user_id"
                                      " LEFT JOIN schools s ON s.id=p.school_id"
                                      " WHERE p.status<>'pending' AND p.status<>'rejected'" + pscope +
                                      " ORDER BY p.weight ASC, p.id ASC", pargs).fetchall(),
        "withdraws": db.execute("SELECT w.*, u.nickname FROM withdrawals w JOIN users u ON u.id=w.user_id "
                                "WHERE w.status='pending' ORDER BY w.id DESC").fetchall(),
        "users": db.execute("SELECT u.*, s.name AS school_name FROM users u "
                            "LEFT JOIN schools s ON s.id=u.school_id WHERE 1=1" + uscope +
                            " ORDER BY u.school_id, u.role DESC, u.id", uargs).fetchall(),
        "disputes": db.execute("SELECT o.*, c.title, u.nickname AS buyer FROM orders o "
                               "JOIN contents c ON c.id=o.content_id JOIN users u ON u.id=o.buyer_id "
                               "WHERE o.status IN ('refunding') ORDER BY o.id DESC").fetchall(),
        "schools": db.execute("SELECT s.*, (SELECT COUNT(*) FROM users x WHERE x.school_id=s.id) AS users,"
                              " (SELECT COUNT(*) FROM contents c WHERE c.school_id=s.id) AS posts,"
                              " (SELECT COUNT(*) FROM users p WHERE p.role='partner' AND p.status='active'"
                              "  AND p.school_id=s.id) AS partners"
                              " FROM schools s ORDER BY s.id").fetchall(),
        "banreqs": db.execute("SELECT r.*, t.nickname AS target, p.nickname AS partner "
                              "FROM ban_requests r JOIN users t ON t.id=r.target_id "
                              "JOIN users p ON p.id=r.partner_id" + bscope +
                              " ORDER BY r.id DESC LIMIT 60", bargs).fetchall(),
        "rule": {"on": get_setting("auto_audit_on", "1"),
                 "off": get_setting("auto_audit_off_forms", "")},
        "pend_ban": db.execute("SELECT COUNT(*) c FROM ban_requests WHERE status='pending'" +
                               ("" if is_admin else " AND partner_id=?") +
                               "", () if is_admin else (g.user["id"],)).fetchone()["c"],
    }
    # 用户管理：按身份 / 按学校 两种分组
    by = request.args.get("by", "role")
    if by not in ("role", "school"):
        by = "role"
    groups = {}
    for u in data["users"]:
        key = (ROLES.get(u["role"], u["role"]) if by == "role"
               else (u["school_name"] or "未归属学校"))
        groups.setdefault(key, []).append(u)
    if by == "role":
        order = ["管理员", "合伙人", "学生"]
        ugroups = [(k, groups[k]) for k in order if k in groups]
    else:
        ugroups = sorted(groups.items(), key=lambda kv: (kv[0] == "未归属学校", kv[0]))
    wscope = "" if is_admin else " WHERE u.school_id=?"
    stats = {
        "pending": len(data["contents"]) + (len(data["partners"]) + len(data["withdraws"]) if is_admin else 0),
        "users": db.execute("SELECT COUNT(*) c FROM users u" + (" WHERE 1=1" + uscope if uscope else ""),
                            uargs).fetchone()["c"],
        "online": db.execute("SELECT COUNT(*) c FROM contents c WHERE c.audit='online'"
                             " AND c.status='open' AND IFNULL(c.visible,1)=1" + cscope,
                             cargs).fetchone()["c"],
        "gmv": db.execute("SELECT IFNULL(SUM(o.amount),0) s FROM orders o JOIN contents c ON c.id=o.content_id "
                          "WHERE o.status IN ('paid','shipped','done')" + cscope, cargs).fetchone()["s"],
        "fee": db.execute("SELECT IFNULL(SUM(o.fee),0) s FROM orders o JOIN contents c ON c.id=o.content_id "
                          "WHERE o.status='done'" + cscope, cargs).fetchone()["s"],
    }
    return render_template("admin.html", tab=tab, d=data, stats=stats, roles=ROLES, by=by, ugroups=ugroups,
                           is_admin=is_admin, my_school=(None if is_admin else current_school(g.user)),
                           pay=pays.conf(db), channels=pays.channels(db), base=base_url(), wx=wx_login_conf(),
                           admin_contact=get_setting("admin_contact", ""))


@app.route("/admin/audit/<kind>/<int:oid>", methods=["POST"])
@admin_required
def admin_audit(kind, oid):
    db = get_db()
    ok = request.form.get("result") == "ok"
    if kind == "content":
        db.execute("UPDATE contents SET audit=? WHERE id=?", ("online" if ok else "rejected", oid))
    elif kind == "partner":
        p = db.execute("SELECT * FROM partners WHERE id=?", (oid,)).fetchone()
        db.execute("UPDATE partners SET status=? WHERE id=?", ("online" if ok else "rejected", oid))
        if p:
            # 第三方接入 ≠ 合伙人：只上线入口，不给任何管理权限
            notify(p["user_id"], "notice", "第三方接入审核结果",
                   ("已通过，「" + (p["name"] or "") + "」已上线到首页拓展功能")
                   if ok else "未通过，可修改接口信息后重新提交", "third")
    elif kind == "withdraw":
        w = db.execute("SELECT * FROM withdrawals WHERE id=?", (oid,)).fetchone()
        if w:
            if ok:
                db.execute("UPDATE withdrawals SET status='paid', handled_at=? WHERE id=?", (now(), oid))
                db.execute("UPDATE wallets SET frozen = frozen - ? WHERE user_id=?", (w["amount"], w["user_id"]))
                wlog(w["user_id"], "out", w["amount"], "提现到账", "withdraw")
            else:
                db.execute("UPDATE withdrawals SET status='rejected', handled_at=? WHERE id=?", (now(), oid))
                db.execute("UPDATE wallets SET frozen = frozen - ?, available = available + ? WHERE user_id=?",
                           (w["amount"], w["amount"], w["user_id"]))
                wlog(w["user_id"], "unfreeze", w["amount"], "提现驳回退回", "withdraw")
    db.execute("INSERT INTO audits (kind,target_id,result,reason,admin_id,created_at) VALUES (?,?,?,?,?,?)",
               (kind, oid, "ok" if ok else "no", request.form.get("reason", ""), g.user["id"], now()))
    db.commit()
    flash("已处理", "ok")
    return redirect(request.referrer or url_for("admin"))


@app.route("/admin/partner/<int:pid>/move", methods=["POST"])
@mod_required
def admin_partner_move(pid):
    """拓展功能排序：上移/下移，直接体现在 /third 的展示顺序（不再有分类）。"""
    db = get_db()
    p = db.execute("SELECT * FROM partners WHERE id=?", (pid,)).fetchone()
    if not p:
        abort(404)
    _guard_school(p["school_id"])          # 合伙人只能动本校的接入
    direction = request.form.get("dir", "up")
    scope = "" if g.user["role"] == "admin" else " AND IFNULL(school_id,0)=?"
    args = () if g.user["role"] == "admin" else (g.user["school_id"] or 0,)
    rows = db.execute("SELECT id FROM partners WHERE status<>'pending' AND status<>'rejected'"
                      + scope + " ORDER BY weight ASC, id ASC", args).fetchall()
    ids = [r["id"] for r in rows]
    if pid not in ids:
        flash("该接入还没上架，先上架再排序", "error")
        return redirect(url_for("admin", tab="partners"))
    i = ids.index(pid)
    j = i - 1 if direction == "up" else i + 1
    if j < 0 or j >= len(ids):
        flash("已经到头了", "error")
        return redirect(url_for("admin", tab="partners"))
    ids[i], ids[j] = ids[j], ids[i]
    # 重新编号 weight=10,20,30… 保证顺序稳定可复现
    for n, pid_ in enumerate(ids, start=1):
        db.execute("UPDATE partners SET weight=? WHERE id=?", (n * 10, pid_))
    db.commit()
    flash("顺序已更新", "ok")
    return redirect(url_for("admin", tab="partners"))


@app.route("/admin/partner/<int:pid>/save", methods=["POST"])
@mod_required
def admin_partner_save(pid):
    """第三方接入编辑：名称/子类/简介/地址/权重/学校归属/显示/上下架，一次全给。"""
    db = get_db()
    p = db.execute("SELECT * FROM partners WHERE id=?", (pid,)).fetchone()
    if not p:
        abort(404)
    _guard_school(p["school_id"])
    f = request.form
    name = (f.get("name") or "").strip()[:40] or p["name"]
    subcat = (f.get("subcat") or "").strip()[:20]
    intro = (f.get("intro") or "").strip()[:200]
    url = (f.get("url") or "").strip()[:300]
    visible = 1 if f.get("visible") else 0
    status = f.get("status") if f.get("status") in ("online", "off") else p["status"]
    if status == "pending":
        status = p["status"]
    try:
        weight = int(f.get("weight") or p["weight"] or 100)
    except ValueError:
        weight = 100
    school_id = p["school_id"]
    if g.user["role"] == "admin" and f.get("school_id") not in (None, ""):
        try:
            school_id = int(f.get("school_id") or 0)
        except ValueError:
            school_id = p["school_id"]
    db.execute("UPDATE partners SET name=?, subcat=?, intro=?, url=?, weight=?, visible=?,"
               " status=?, school_id=? WHERE id=?",
               (name, subcat, intro, url, weight, visible, status, school_id, pid))
    db.commit()
    flash("接入信息已保存", "ok")
    return redirect(url_for("admin", tab="partners"))


@app.route("/admin/partner/<int:pid>/<action>", methods=["POST"])
@mod_required
def admin_partner_action(pid, action):
    """第三方接入开关：隐藏/显示、上架/下架。"""
    db = get_db()
    p = db.execute("SELECT * FROM partners WHERE id=?", (pid,)).fetchone()
    if not p:
        abort(404)
    _guard_school(p["school_id"])
    if action == "hide":
        db.execute("UPDATE partners SET visible=0 WHERE id=?", (pid,))
    elif action == "show":
        db.execute("UPDATE partners SET visible=1 WHERE id=?", (pid,))
    elif action == "on":
        db.execute("UPDATE partners SET status='online' WHERE id=?", (pid,))
    elif action == "off":
        db.execute("UPDATE partners SET status='off' WHERE id=?", (pid,))
    else:
        abort(404)
    db.commit()
    flash("已更新", "ok")
    return redirect(url_for("admin", tab="partners"))


@app.route("/admin/partners/batch", methods=["POST"])
@mod_required
def admin_partners_batch():
    """一键：管理员作用于全部学校，合伙人只作用于自己归属学校。"""
    db = get_db()
    action = request.form.get("action", "")
    scope = "" if g.user["role"] == "admin" else " AND IFNULL(school_id,0)=?"
    args = [] if g.user["role"] == "admin" else [g.user["school_id"] or 0]
    sql = {"on_all": "UPDATE partners SET status='online' WHERE status<>'pending' AND status<>'rejected'",
           "off_all": "UPDATE partners SET status='off' WHERE status<>'pending' AND status<>'rejected'",
           "show_all": "UPDATE partners SET visible=1 WHERE 1=1",
           "hide_all": "UPDATE partners SET visible=0 WHERE 1=1"}.get(action)
    if not sql:
        abort(400)
    # 待审核/已驳回的不参与批量上下架，避免绕过审核
    db.execute(sql + scope, tuple(args))
    db.commit()
    where = "全站" if g.user["role"] == "admin" else "本校"
    flash(f"已按「{where}」批量更新第三方接入", "ok")
    return redirect(url_for("admin", tab="partners"))


@app.route("/admin/cat/save", methods=["POST"])
@admin_required
def admin_cat_save():
    """分类：不再有固定项，全部可改名/改形态/改权重的排序值"""
    db = get_db()
    cid = request.form.get("id", "")
    name = request.form.get("name", "").strip()
    form = request.form.get("form", "post")
    weight = request.form.get("weight", "100")
    visible = 1 if request.form.get("visible") else 0
    try:
        weight = int(weight)
    except ValueError:
        weight = 100
    if cid:
        db.execute("UPDATE categories SET name=?, form=?, weight=?, visible=? WHERE id=?",
                   (name, form, weight, visible, int(cid)))
    elif name:
        db.execute("INSERT INTO categories (name,ctype,form,weight,visible,status,created_at)"
                   " VALUES (?,'ops',?,?,?,'on',?)", (name, form, weight, visible, now()))
    db.commit()
    flash("分类已保存", "ok")
    return redirect(url_for("admin", tab="cats"))


@app.route("/admin/cat/<int:cid>/<action>", methods=["POST"])
@admin_required
def admin_cat_action(cid, action):
    """分类开关：隐藏/显示、下架/上架、上移/下移（排序）"""
    db = get_db()
    c = db.execute("SELECT * FROM categories WHERE id=?", (cid,)).fetchone()
    if not c:
        abort(404)
    if action in ("up", "down"):
        ids = [r["id"] for r in db.execute(
            "SELECT id FROM categories ORDER BY weight ASC, id ASC").fetchall()]
        i = ids.index(cid)
        j = i - 1 if action == "up" else i + 1
        if j < 0 or j >= len(ids):
            flash("已经到头了", "error")
            return redirect(url_for("admin", tab="cats"))
        ids[i], ids[j] = ids[j], ids[i]
        for n, cid_ in enumerate(ids, start=1):
            db.execute("UPDATE categories SET weight=? WHERE id=?", (n * 10, cid_))
    elif action == "archive":          # 下架
        db.execute("UPDATE categories SET status='archived' WHERE id=?", (cid,))
    elif action == "restore":          # 上架
        db.execute("UPDATE categories SET status='on' WHERE id=?", (cid,))
    elif action == "toggle":           # 隐藏 / 显示
        db.execute("UPDATE categories SET visible = 1 - visible WHERE id=?", (cid,))
    else:
        abort(404)
    db.commit()
    flash("已更新", "ok")
    return redirect(url_for("admin", tab="cats"))


@app.route("/admin/content/<int:cid>/<action>", methods=["POST"])
@mod_required
def admin_content_action(cid, action):
    """内容管理：隐藏/显示、下架/上架、置顶/取消置顶（管理员全站，合伙人本校）"""
    db = get_db()
    c = db.execute("SELECT * FROM contents WHERE id=?", (cid,)).fetchone()
    if not c:
        abort(404)
    _guard_school(c["school_id"])
    if action == "hide":
        db.execute("UPDATE contents SET visible=0 WHERE id=?", (cid,))
    elif action == "show":
        db.execute("UPDATE contents SET visible=1 WHERE id=?", (cid,))
    elif action == "off":              # 下架：不删除，历史仍可打开
        db.execute("UPDATE contents SET status='closed' WHERE id=?", (cid,))
    elif action == "on":               # 上架
        db.execute("UPDATE contents SET status='open' WHERE id=?", (cid,))
    elif action == "top":              # 置顶：权重压到当前最小值之前
        mn = db.execute("SELECT IFNULL(MIN(weight),100) m FROM contents").fetchone()["m"]
        db.execute("UPDATE contents SET weight=? WHERE id=?", (int(mn) - 10, cid))
    elif action == "untop":
        db.execute("UPDATE contents SET weight=100 WHERE id=?", (cid,))
    else:
        abort(404)
    db.commit()
    flash("已更新", "ok")
    return redirect(url_for("admin", tab="content"))


@app.route("/admin/user/<int:uid>/toggle", methods=["POST"])
@admin_required
def admin_user_toggle(uid):
    db = get_db()
    u = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if u and u["role"] != "admin":
        db.execute("UPDATE users SET status=? WHERE id=?",
                   ("banned" if u["status"] == "active" else "active", uid))
        db.commit()
        flash("已更新用户状态", "ok")
    return redirect(url_for("admin", tab="users"))


@app.route("/admin/announce", methods=["POST"])
@admin_required
def admin_announce():
    db = get_db()
    title = request.form.get("title", "").strip()
    body = request.form.get("body", "").strip()
    if title:
        db.execute("INSERT INTO announcements (title,body,push,author_id,created_at) VALUES (?,?,1,?,?)",
                   (title, body, g.user["id"], now()))
        db.commit()
        for u in db.execute("SELECT id FROM users WHERE status='active'").fetchall():
            notify(u["id"], "notice", f"公告：{title}", body[:60], "notice")
        flash("公告已推送全体用户", "ok")
    return redirect(url_for("admin", tab="notice"))


@app.route("/admin/pay/save", methods=["POST"])
@admin_required
def admin_pay_save():
    db = get_db()
    flags = ["pay_sandbox_on", "pay_epay_on", "pay_wx_on", "wx_login_on", "wx_mini_sec_on"]
    texts = ["pay_epay_gateway", "pay_epay_pid", "pay_epay_key", "pay_epay_type",
             "pay_wx_appid", "pay_wx_mchid", "pay_wx_serial", "pay_wx_keypath",
             "pay_wx_pubkeypath", "pay_wx_apiv3", "pay_wx_notify", "pay_base_url",
             "wx_login_appid", "wx_login_secret", "wx_login_redirect",
             "wx_mini_appid", "wx_mini_secret", "pay_wx_mini_appid"]
    for k in flags:
        v = "1" if request.form.get(k) else "0"
        db.execute("INSERT INTO settings (k,v) VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))
    for k in texts:
        v = request.form.get(k, "").strip()
        if k in SECRET_KEYS and not v:
            continue      # 密钥留空＝保持服务器上原值不变
        db.execute("INSERT INTO settings (k,v) VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))
    db.commit()
    flash("支付配置已保存", "ok")
    return redirect(url_for("admin", tab="pay"))


@app.errorhandler(403)
def e403(e):
    return render_template("error.html", code=403, msg="没有权限"), 403


@app.errorhandler(404)
def e404(e):
    return render_template("error.html", code=404, msg="内容不存在或已下架"), 404


init_db()
app.jinja_env.globals["deal_conv_id"] = deal_conv_id

# 小程序 / 第三方客户端用的 JSON API
from api import api_bp  # noqa: E402
app.register_blueprint(api_bp)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5002)), debug=False)