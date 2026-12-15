"""部署引导：仅在数据库为空时灌入演示数据，已有数据绝不覆盖。"""
import sqlite3

from app import DB_PATH


def main():
    empty = True
    try:
        db = sqlite3.connect(DB_PATH)
        try:
            n = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            empty = (n == 0)
        finally:
            db.close()
    except Exception:
        empty = True

    if empty:
        print("[bootstrap] users 表为空，导入演示数据")
        import seed
        seed.main()
    else:
        print("[bootstrap] 已有数据，跳过灌数据")


if __name__ == "__main__":
    main()