"""生成 V2 演示数据：python seed.py"""
import os
import sqlite3
from datetime import datetime, timedelta

from werkzeug.security import generate_password_hash

from app import DB_PATH, SCHEMA, UPLOAD_DIR


def ts(days=0, hours=0):
    return (datetime.now() - timedelta(days=days, hours=hours)).strftime("%Y-%m-%d %H:%M:%S")


def main():
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)

    # 学校（固定 id，方便下面直接引用；只有带合伙人的学校才开放注册/加入）
    for sid, name in [(1, "甘肃中医药大学"), (2, "兰州大学")]:
        db.execute("INSERT OR IGNORE INTO schools (id,name,status,created_at) VALUES (?,?,'on',?)",
                   (sid, name, ts(40)))

    # 用户
    users = [
        ("admin", "平台管理员", "admin123", "学生工作处", "admin", 1),
        ("lin", "小林", "123456", "公共卫生学院", "student", 1),
        ("zhou", "周周", "123456", "药学院", "student", 1),
        ("wang", "王珂", "123456", "针灸推拿学院", "student", 1),
        ("liyue", "李月", "123456", "护理学院", "student", 1),
        ("hezuo", "打印店老王", "123456", "校内商户", "partner", 1),
        ("zhang", "张老师", "123456", "后勤服务中心", "partner", 2),
    ]
    for i, (u, n, p, col, role, sid) in enumerate(users):
        db.execute("INSERT INTO users (username,nickname,password_hash,school,college,role,status,realname,phone,school_id,created_at)"
                   " VALUES (?,?,?,?,?,?, 'active', ?, '', ?, ?)",
                   (u, n, generate_password_hash(p), "甘肃中医药大学" if sid == 1 else "兰州大学",
                    col, role, "小林" if u == "lin" else "", sid, ts(30 - i)))
        db.execute("INSERT OR IGNORE INTO user_schools (user_id,school_id,created_at) VALUES (?,?,?)",
                   (i + 1, sid, ts(30 - i)))
    # 钱包
    for uid, amt in [(0, 0), (1, 500), (2, 120), (3, 80), (4, 50), (5, 30), (6, 200), (7, 60)]:
        db.execute("INSERT INTO wallets (user_id,available,frozen,pending) VALUES (?,?,0,0)", (uid, amt))

    # 分类
    cats = [("交易", "fixed", "trade", 1, 1), ("求助", "fixed", "help", 2, 1), ("帖子", "fixed", "post", 3, 1),
            ("代取", "ops", "help", 10, 1), ("寻物", "ops", "help", 11, 1),
            ("拼单", "ops", "trade", 12, 1), ("二手求购", "ops", "trade", 13, 1)]
    for name, ctype, form, w, vis in cats:
        db.execute("INSERT INTO categories (name,ctype,form,weight,visible,status,created_at)"
                   " VALUES (?,?,?,?,?,'on',?)", (name, ctype, form, w, vis, ts(20)))
    # id: 1交易 2求助 3帖子 4代取 5寻物 6拼单 7求购

    def add_content(uid, cat, form, title, body, audit="online", status="open", days=0, views=30):
        cur = db.execute("INSERT INTO contents (user_id,cat_id,form,title,body,cover,contact,audit,status,views,created_at)"
                         " VALUES (?,?,?,?,?,'','',?,?,?,?)",
                         (uid, cat, form, title, body, audit, status, views, ts(days)))
        return cur.lastrowid

    # 交易 1：单件
    c1 = add_content(3, 1, "trade", "索尼 WH-1000XM4 降噪耳机 九成新",
                     "去年双十一买的，耳罩无脱皮，降噪正常，配原装收纳盒。\n换了 AirPods 所以出，可小刀。三教楼下自提。", days=1, views=86)
    db.execute("INSERT INTO trade_items (content_id,multi,cond,place) VALUES (?,0,'九成新','三教楼下')", (c1,))
    db.execute("INSERT INTO skus (content_id,name,price,stock,sold) VALUES (?, '默认', 780, 0, 1)", (c1,))

    # 交易 2：多规格（军训服）
    c2 = add_content(3, 1, "trade", "军训服 多码数 全新未拆",
                     "社团统一采购多出来的，全新未拆封，三个尺码各剩几套，按尺码下单即可。", days=2, views=54)
    db.execute("INSERT INTO trade_items (content_id,multi,cond,place) VALUES (?,1,'全新','南门快递点')", (c2,))
    for name, price, stock in [("165/S", 30, 2), ("170/M", 30, 3), ("175/L", 28, 1)]:
        db.execute("INSERT INTO skus (content_id,name,price,stock) VALUES (?,?,?,?)", (c2, name, price, stock))

    # 交易 3：台灯
    c3 = add_content(2, 1, "trade", "护眼台灯 三档调光 35 出",
                     "宿舍用了一个学期，三档亮度正常，USB 供电。搬宿舍不带走了。", days=1, views=41)
    db.execute("INSERT INTO trade_items (content_id,multi,cond,place) VALUES (?,0,'九成新','二号楼 302')", (c3,))
    db.execute("INSERT INTO skus (content_id,name,price,stock) VALUES (?, '默认', 35, 1)", (c3,))

    # 交易 4：自行车
    c4 = add_content(3, 1, "trade", "山地自行车 26 寸 刹车需调",
                     "骑了两年，链条有点锈，后刹偏软需要调一下。车锁一起给，校门口看车。", days=3, views=63)
    db.execute("INSERT INTO trade_items (content_id,multi,cond,place) VALUES (?,0,'有使用痕迹','南门口')", (c4,))
    db.execute("INSERT INTO skus (content_id,name,price,stock) VALUES (?, '默认', 260, 1)", (c4,))

    # 求助 5：代取（已托管）
    c5 = add_content(5, 4, "help", "帮取三个快递，送到二号楼（悬赏 10 元）",
                     "两个中通一个菜鸟，都在南门驿站，取件码私聊发你。今天 18:00 前送到二号楼 302 即可。", days=0, views=22)
    db.execute("INSERT INTO help_req (content_id,reward,quota,taken,deadline,escrowed,amount_total,settled)"
               " VALUES (?,10,1,0,?,1,10,0)",
               (c5, (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")))

    # 求助 6：已在平台托管的低额悬赏
    c6 = add_content(4, 2, "help", "求推荐能自习到 10 点半的教室（送 ¥3 红包）",
                     "图书馆位置太抢手，想找个人少、有插座的教室，晚上能待到 10 点半那种。", days=1, views=38)
    db.execute("INSERT INTO help_req (content_id,reward,quota,taken,deadline,escrowed,amount_total,settled)"
               " VALUES (?,3,3,1,?,1,9,0)",
               (c6, (datetime.now() + timedelta(days=4)).strftime("%Y-%m-%d")))

    # 求助 7：搬宿舍（已托管，已有人接单）
    c7 = add_content(2, 2, "help", "周六下午帮忙搬宿舍，2 人，各 20 元",
                     "从 3 号楼搬到 6 号楼，东西不多：两个行李箱、一箱书、一个收纳箱。\n周六 14:00 开始，大概一小时。", days=0, views=17)
    db.execute("INSERT INTO help_req (content_id,reward,quota,taken,deadline,escrowed,amount_total,settled)"
               " VALUES (?,20,2,1,?,1,40,0)",
               (c7, (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d")))
    db.execute("INSERT INTO help_orders (content_id,helper_id,status,created_at) VALUES (?,?,'working',?)",
               (c7, 4, ts(0, 2)))

    # 帖子
    c8 = add_content(2, 3, "post", "三教 502 丢了一个黑色耳机盒（内有 AirPods）",
                     "上午 10 点上完解剖课忘在抽屉里，中午回去已经没了。黑色磨砂盒，背面贴了蓝色小贴纸。捡到的同学麻烦联系我，必有重谢。", days=0, views=56)
    c9 = add_content(3, 3, "post", "图书馆三楼捡到一张校园卡（马*）",
                     "在一楼自助借还机旁边捡到，已交到图书馆一楼服务台，失主带学生证去认领。", days=1, views=44)
    c10 = add_content(4, 3, "post", "周六早上拼车去兰州西站，还差 2 人",
                      "周六 7:20 南门出发，走高速到西站，人均 25 左右，准点出发不等人。", audit="pending", days=0, views=0)

    # 评论
    for uid, body in [(3, "我昨天在三教看到一个黑色的盒子，帮你问问。"), (4, "顶一下，希望能找回来。")]:
        db.execute("INSERT INTO comments (content_id,user_id,body,created_at) VALUES (?,?,?,?)",
                   (c8, uid, body, ts(0, 3)))

    # 订单：已完成（耳机）
    db.execute("INSERT INTO orders (content_id,sku_id,buyer_id,seller_id,qty,amount,fee,status,created_at,paid_at,done_at,expire_at)"
               " VALUES (?,?,?,?,1,780,39,'done',?,?,?,'')",
               (c1, 1, 2, 3, ts(1, 6), ts(1, 5), ts(1, 2)))
    # 订单：已付款托管中（台灯）
    db.execute("INSERT INTO orders (content_id,sku_id,buyer_id,seller_id,qty,amount,fee,status,created_at,paid_at,done_at,expire_at)"
               " VALUES (?,?,?,?,1,35,1.75,'paid',?,?,'','')",
               (c3, 3, 4, 2, ts(0, 3), ts(0, 2)))

    # 第三方
    db.execute("INSERT INTO partners (user_id,name,subcat,intro,url,status,clicks,weight,school_id,created_at)"
               " VALUES (?,?,?,?,?,'online',126,10,1,?)",
               (6, "三教自助打印", "打印复印", "A4 黑白 0.1 元/页，扫码即取，支持装订", "https://example.com/print", ts(6)))
    db.execute("INSERT INTO partners (user_id,name,subcat,intro,url,status,clicks,weight,school_id,created_at)"
               " VALUES (?,?,?,?,?,'pending',0,100,1,?)",
               (7, "校园洗衣代收", "生活服务", "下单后上门取衣，48 小时送回", "https://example.com/wash", ts(1)))

    # 五星评价（信用分来源）：已完成订单 + 一条已结算互助
    db.execute("INSERT INTO reviews (kind,ref_id,content_id,school_id,from_id,to_id,stars,comment,created_at)"
               " VALUES ('order',1,?,1,2,3,5,'耳机和描述一致，交付很准时',?)", (c1, ts(1, 1)))
    db.execute("INSERT INTO help_orders (content_id,helper_id,status,created_at) VALUES (?,1,'done',?)",
               (c5, ts(2)))
    hid = db.execute("SELECT last_insert_rowid() id").fetchone()["id"]
    db.execute("INSERT INTO reviews (kind,ref_id,content_id,school_id,from_id,to_id,stars,comment,created_at)"
               " VALUES ('help',?,?,1,5,1,4,'取件很快，就是晚了十分钟',?)", (hid, c5, ts(1, 5)))

    # 校园周边：店铺 + 五星评价
    shops = [
        ("兰州牛肉面（西门）", "美食", "学校西门对面 30 米", "人均 12，牛肉给得多", 1),
        ("蜜雪冰城（正门口）", "饮品", "正门东侧 20 米", "柠檬水 4 元，夏天排队", 1),
        ("桌游吧·伍贰零", "娱乐", "地铁口 B 出口 2 楼", "包间 30/小时，可自带零食", 1),
    ]
    shop_ids = []
    for name, kind, addr, intro, sid in shops:
        db.execute("INSERT INTO shops (school_id,name,kind,address,intro,created_by,status,created_at)"
                   " VALUES (?,?,?,?,?,2,'on',?)", (sid, name, kind, addr, intro, ts(2)))
        shop_ids.append(db.execute("SELECT last_insert_rowid() id").fetchone()["id"])
    shop_rev = [
        (shop_ids[0], 2, 1, 5, "牛肉面 11 块，加肉 4 块，汤很香"),
        (shop_ids[0], 3, 1, 4, "味道不错，就是中午人多要等"),
        (shop_ids[1], 4, 1, 4, "价格便宜，甜度可以选"),
        (shop_ids[2], 5, 1, 3, "环境一般，桌游种类挺多"),
    ]
    for shop_id, uid, sid, stars, cm in shop_rev:
        db.execute("INSERT INTO shop_reviews (shop_id,user_id,school_id,stars,comment,created_at)"
                   " VALUES (?,?,?,?,?,?)", (shop_id, uid, sid, stars, cm, ts(1, 4)))

    # 平台配置：管理员联系方式（第三方接入审核提示）
    db.execute("INSERT OR REPLACE INTO settings (k,v) VALUES ('admin_contact','13800000000（微信同号）')")

    # 公告
    db.execute("INSERT INTO announcements (title,body,push,author_id,created_at) VALUES (?,?,1,?,?)",
               ("期末周自习室延长开放至 23:00", "图书馆与三教自习室自本周起延长至 23:00，请同学们注意闭馆时间，保管好个人物品。", 1, ts(0)))

    # 给所有用户生成一条公告会话
    for uid in range(1, 7):
        db.execute("INSERT INTO conversations (kind,user_a,user_b,title,ref,last_msg,last_at)"
                   " VALUES ('notice',0,?,'公告：期末周自习室延长开放至 23:00','notice',?,?)",
                   (uid, "图书馆与三教自习室延长至 23:00", ts(0)))
        cid = db.execute("SELECT last_insert_rowid() id").fetchone()["id"]
        db.execute("INSERT INTO messages (conv_id,sender_id,body,is_read,created_at) VALUES (?,0,?,0,?)",
                   (cid, "图书馆与三教自习室自本周起延长至 23:00，请同学们注意闭馆时间。", ts(0)))

    db.commit()
    # 灌完数据再跑一次迁移：补 school_id、归档「寻物 / 二手求购」等旧分类
    from app import migrate
    migrate(db)
    db.close()
    print("V2 演示数据已生成")
    print("管理员 admin/admin123 · 学生 lin/123456 · 合伙人 hezuo/123456")


if __name__ == "__main__":
    main()