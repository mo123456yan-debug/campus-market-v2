"""部署引导：只在数据库完全没有账号时初始化，已有数据绝不覆盖。

两种模式：
1. 正式模式（默认）：建表 + 默认分类 + 一个管理员账号，不灌任何演示数据。
   管理员初始密码取环境变量 ADMIN_INIT_PASSWORD；没配则随机生成并打印到部署日志。
   学校、分类、第三方接入等运营配置由管理员登录后台自行维护。
2. 演示模式：设置环境变量 SEED_DEMO=1 时才导入 seed.py 的演示数据（仅供开发/演示环境）。

账号、密钥一类的信息只存在于服务器端，仓库与小程序代码中不含任何账号口令。
"""
import os
import secrets
import sqlite3

from werkzeug.security import generate_password_hash

from app import DB_PATH, SCHEMA

DEFAULT_CATS = [
    ("交易", "fixed", "trade", 1),
    ("求助", "fixed", "help", 2),
    ("帖子", "fixed", "post", 3),
    ("代取", "ops", "help", 10),
]


def _empty():
    try:
        db = sqlite3.connect(DB_PATH)
        try:
            return db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
        finally:
            db.close()
    except Exception:
        return True


def _init_production():
    from datetime import datetime

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    pwd = (os.environ.get("ADMIN_INIT_PASSWORD") or "").strip()
    generated = False
    if len(pwd) < 8:
        pwd = secrets.token_urlsafe(9)
        generated = True
    db = sqlite3.connect(DB_PATH)
    try:
        db.executescript(SCHEMA)
        for name, ctype, form, weight in DEFAULT_CATS:
            db.execute("INSERT INTO categories (name,ctype,form,weight,visible,status,created_at)"
                       " VALUES (?,?,?,?,1,'on',?)", (name, ctype, form, weight, now))
        db.execute("INSERT INTO users (username,nickname,password_hash,school,college,role,status,"
                   "realname,phone,school_id,created_at)"
                   " VALUES ('admin','平台管理员',?,'','', 'admin','active','','',0,?)",
                   (generate_password_hash(pwd), now))
        uid = db.execute("SELECT id FROM users WHERE username='admin'").fetchone()[0]
        db.execute("INSERT INTO wallets (user_id,available,frozen,pending) VALUES (0,0,0,0)")
        db.execute("INSERT INTO wallets (user_id,available,frozen,pending) VALUES (?,0,0,0)", (uid,))
        db.commit()
    finally:
        db.close()
    print("[bootstrap] 已初始化空库：仅创建管理员账号 admin")
    if generated:
        print("[bootstrap] 管理员初始密码（请立即登录修改）：%s" % pwd)
    print("[bootstrap] 请在后台「学校」里添加学校，再注册用户/任命合伙人")


def main():
    if not _empty():
        print("[bootstrap] 已有数据，跳过初始化")
        return
    if os.environ.get("SEED_DEMO") == "1":
        print("[bootstrap] SEED_DEMO=1，导入演示数据（仅限开发/演示环境）")
        import seed
        seed.main()
        return
    _init_production()


if __name__ == "__main__":
    main()
