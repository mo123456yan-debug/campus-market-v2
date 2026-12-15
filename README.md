# 校园集市 V2 · 四 Tab 校园平台

Flask + SQLite 的可运行原型：首页 / 发布 / 消息 / 我的，内容三形态（交易、求助、帖子）＋ 可后台配置分类 ＋ 第三方接入 ＋ 余额与支付。

## 跑起来

```bash
pip3 install -r requirements.txt
python3 bootstrap.py     # 空库时建表 + 建管理员（不灌演示数据）
python3 app.py           # http://127.0.0.1:5002
```

账号与密钥只存在服务器端（SQLite + settings 表），仓库、网页前端与小程序代码里都不含任何账号口令。

- 正式环境首次启动：`ADMIN_INIT_PASSWORD=<至少8位>` 决定管理员初始密码；不配则随机生成并打印到部署日志。
- 需要演示数据（仅开发/演示环境）：`SEED_DEMO=1 python3 bootstrap.py && python3 seed.py`。
- 已有的演示数据可以在后台「用户管理 → 正式上线 · 清空演示数据」一键清空（会先自动备份 campus.db）。

## 目录

```
app.py            路由、资金、订单/求助状态机、后台
payments.py       支付适配层：沙箱 / 易支付 / 微信支付 APIv3
seed.py           演示数据
templates/        22 个页面
static/style.css  移动端样式（480px 居中 + 底部 tabbar）
preview/          10 张截图
```

## 支付通道（重点）

`payments.py` 把「收银台」抽象成三个实现，后台勾选即切换，业务代码不用改。

**1. 沙箱（默认开启）** —— 无商户号也能全流程跑通：点一下即视为支付成功，货款进平台托管账户。

**2. 易支付通用接口（彩虹易支付协议）**
- 下单：拼参数（`pid / type / out_trade_no / notify_url / return_url / name / money / sitename`）→ MD5 签名（参数按字典序 `k=v&` 拼接后直接加 `Key`）→ 自动 POST 到 `网关/submit.php`。
- 异步通知 `GET|POST /pay/notify/epay`：重算签名比对 → 校验 `trade_status=TRADE_SUCCESS` → 校验金额 → 幂等入账 → 回 `success`。
- 同步返回 `/pay/return/<单号>`：先主动查一次 `网关/api.php?act=order`，避免通知延迟导致页面显示未付款。
- 后台需要填：网关地址、PID、商户 Key、默认通道（alipay / wxpay）。

**3. 微信支付 APIv3（开放平台 AppID + 商户号）**
- 下单：`POST /v3/pay/transactions/native`，请求头 `WECHATPAY2-SHA256-RSA2048`（商户私钥 RSA-SHA256 签名），拿到 `code_url` 渲染二维码页。
- 二维码页每 2 秒轮询 `/pay/status/<单号>`，服务端主动查单兜底。
- 回调 `/pay/notify/wechat`：用平台证书/公钥验签 → AES-256-GCM 解密 `resource` → 校验 `trade_state=SUCCESS` 与金额 → 入账。
- 后台需要填：AppID、mchid、证书序列号、APIv3 密钥、`apiclient_key.pem` 路径、平台公钥/证书路径、回调地址。
- 已用自签证书对「RSA 验签 + AES-GCM 解密」链路做过验证（正常报文解出订单号、篡改报文被拒）。

**接入真商户时**：后台 → 支付配置 → 填参数 → 勾选启用 → 把站点外网地址填好（回调按它拼接）。微信 JSAPI/APP 支付复用同一套签名方法，只需换成 `jsapi`/`app` 下单接口并补 `payer.openid`。

资金三科目：`available / frozen / pending`，平台代收账户 `user_id=0`，每笔变动写 `wallet_logs`。平台抽成 5%，只在订单完成时从货款里留。

## 三条交互设计

1. **微信一键登录**：登录页绿色按钮走 `/auth/wechat`。后台「支付配置 → 微信登录」填 AppID / Secret 后走 https://open.weixin.qq.com/connect/qrconnect 扫码授权；未配置时进入演示身份（同一个微信号反复登录同一个账号）。首次登录用微信名建号，`pwd_set=0`，可在「我的 → 设置」免旧密码设置密码，之后既能微信登录也能账号密码登录；改昵称时用户名同步改为新昵称（自动去重）。
2. **不填标题**：发布页只有「想说的话」一个正文框，标题由正文前 40 字自动生成，仅后台列表内部使用。首页卡片正文显示 96 字，CSS 三行截断，超出以「…」结尾。
3. **刷新置顶**：我的发布里，带价格（交易）或带佣金（求助）的内容显示「刷新」，点击写 `bumped_at`，首页按 `COALESCE(bumped_at, created_at)` 倒序；30 分钟内只能刷一次，按钮处显示剩余冷却。

## 主要规则

- 交易：单件闲置（库存 1）与多规格（按 SKU 下单）同一套表；下单即预占库存，15 分钟未支付自动关闭并回滚。
- 求助：有报酬必须先进托管才公开招募；接单 → 提交 → 发布者确认 → 打给接单人；72 小时未确认自动结算。
- 帖子：纯信息流，支持评论。
- 分类：`fixed`（交易/求助/帖子，不可删）与 `ops`（代取/寻物/拼单/求购，可增删改排序显隐）；删除走下架归档，历史内容仍可打开。
- 第三方接入：合伙人提交网址 → 管理员审核 → 首页「第三方服务」入口跳转（记录点击数）。
- 消息：公告推送、私信、订单/售后进度统一走会话表。

## 已知边界

- 沙箱通道只是演示：不产生真实扣款。
- 提现目前是管理员人工打款审核，未接微信商家转账/易支付转账接口（可复用 `payments.py` 的签名方法扩展）。
- 未做图片上传压缩、未做分页（数据量小）。
## 部署

生产启动（任意 Linux 主机 / 容器）：

```bash
pip install -r requirements.txt gunicorn
PORT=5002 gunicorn app:app --bind 0.0.0.0:5002 --workers 4 --keep-alive 75
```

- 端口读环境变量 `PORT`（默认 5002），必须监听 `0.0.0.0`。
- 数据目录可用 `CAMPUS_DATA_DIR` 指到持久卷，SQLite 会落在该目录；不设则用项目目录。
- `SECRET_KEY` 用环境变量覆盖（默认 `campus-v2-demo`，上线务必改）。
- 站点外网域名不用写死：后台「支付配置 → 站点外网地址」留空时，支付回调按当前请求域名自动拼接；换域名不影响回调。

Altare App Hosting（Python 运行时）用仓库根目录的 `Procfile`：

```
web: gunicorn app:app --bind 0.0.0.0:$PORT --workers 4 --keep-alive 75
```

## 订单消息与还价（闲鱼式）

### 1. 接单 / 成单即时消息

- 涉及金额的内容一旦产生成交关系（交易被拍下、求助被接单、还价被同意），双方进入**同一条交易会话**（`conversations.kind='deal'`，`ref=c:<内容id>`），消息里挂订单卡（`messages.card`）。
- **消息页顶部**固定「进行中订单 / 求助单」条：对方、金额、状态 + `去付款` / `我已交付` / `确认履约完毕` 按钮，不用进详情页找。
- **会话页顶部**再固定一张当前单卡，聊天流里只留文字进度，避免重复卡片刷屏。
- 状态机：交易 `unpaid→paid→shipped→done`（15 分钟未付自动关闭、7 天自动确认）；求助 `working→submitted→done`（72 小时自动确认）。

### 2. 还价

- 区间：交易报价 `0.01 ~ 标价-0.01`（多规格按所选 SKU 的价）；求助要价 `悬赏+0.01 ~ 悬赏+max(悬赏×4, 200)`。
- 频次：同一人对同一内容 24 小时最多 3 次；同一时刻只保留 1 条待回应（新还价自动作废旧的）；24 小时无人回应自动过期。
- 发出后进双方交易会话，发布者在消息页顶部看到「待回应还价」，也能在详情页直接同意/拒绝。
- 同意即按该价成交：交易生成待支付订单并预占库存；求助按新价**补足托管差额**（余额不足提示先充值）并生成求助单。
- 拒绝后会话里推送「对方不同意你的还价，可重新还价」，卡片上给「重新还价」入口。

### 3. 新增数据表

- `offers`：还价单（价格、基准价、状态 open/accepted/rejected/cancelled/superseded/expired、关联订单/求助单、会话 id、有效期）。
- `messages.card`：卡片定位 JSON（`{"t":"order|help|offer","id":N}`），渲染时按数据库最新状态出卡。

## 微信小程序（miniapp/）

原生小程序（无框架、无需 npm），**与 Web 版共用同一套后端和数据库**。后端新增了一层 JSON API：`api.py`，挂在 `/api/*`，用 token 认证（`api_tokens` 表，请求头 `X-Token`），业务逻辑直接复用 `app.py` 里的下单、还价、结算函数，所以 web 和小程序看到的是同一份数据、同一套规则。

### 目录

```
miniapp/
├── app.js / app.json / app.wxss      全局配置与样式，baseUrl 在 app.js 里改
├── project.config.json               开发者工具项目配置（默认游客 appid）
├── utils/api.js                      请求封装（自动带 token，401 跳登录）
└── pages/
    ├── index/    首页：分类、搜索、卡片流、公告、下拉刷新
    ├── detail/   详情：规格选择、还价弹窗、立即购买、求助接单、发布者处理还价
    ├── publish/  发布：选分类、写正文、填价格/悬赏、提交审核
    ├── msg/      消息：“消息订单”折叠区（待回应还价 / 进行中订单 / 求助单 / 交易会话）+ 其他会话
    ├── chat/     会话：文字 + 订单卡 / 求助卡 / 还价卡（可直接同意、拒绝）
    ├── order/    订单：余额/沙箱支付、卖家标记交付、买家确认履约完毕
    ├── me/       我的：余额、统计、功能入口、我的发布（刷新排前）、退出
    ├── wallet/   钱包：充值（沙箱/微信/易支付）、提现、余额流水
    ├── orders/   订单：我买到的 / 我卖出的
    ├── helps/    求助：我发布的 / 我接的
    ├── settings/ 设置：昵称、真实姓名、手机号、改密码
    ├── partner/  合作伙伴：申请接入第三方入口
    ├── admin/    原生管理后台：内容审核、分类、用户、提现、第三方、纠纷、支付配置、公告
    └── login/    登录（账号密码 + 微信一键登录）
```

小程序端已覆盖网页版的全部功能，管理后台是**原生页面**，不依赖 web-view（因此不受业务域名限制）。

### 用微信开发者工具跑起来

1. 打开微信开发者工具 → 导入项目 → 选择 `campus-v2/miniapp` 目录。
2. AppID 选「测试号」或点「使用游客模式」；`project.config.json` 里的 `touristappid` 是占位。
3. 详情 → 本地设置 → 勾选 **不校验合法域名、web-view（业务域名）、TLS 版本以及 HTTPS 证书**。
4. 编译。首页会直接拉取线上数据（`app.js` 里 `baseUrl: 'https://campus-market-v2.go.altare.global'`）。
5. 用网页版已注册的账号登录（小程序代码里不含任何账号口令，账号校验都在服务器）。

### 要正式发布，绕不过这三件事

- **域名备案**：小程序 `wx.request` 只能调 HTTPS 且已在小程序后台「服务器域名」里白名单的地址，该域名必须是已备案域名。`*.go.altare.global` 是隧道临时域名，没备案，所以现在只能在开发者工具里勾“不校验合法域名”调试，真机预览/上线会直接报域名不合法。要上线得换一台备案域名指向同一个后端。
- **主体与类目**：电商/二手交易类目对个人主体限制较多，企业主体更顺；同时涉及 UGC，需要接微信内容安全接口（`msgSecCheck`）做文本/图片审核，否则容易被驳回。
- **支付**：小程序里调起微信支付要用 JSAPI 下单（需企业主体 + 已开通的商户号 + 商户 API 证书），后端 `payments.py` 目前的微信通道是 Native 扫码，做小程序要多加一个 JSAPI 分支。当前小程序端先用「余额支付」和「沙箱支付」闭环，真实收款仍在网页版收银台。

### 小程序 API 一览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/login` | 账号密码登录，返回 `token` |
| POST | `/api/register` | 注册 |
| POST | `/api/logout` | 退出（销毁 token） |
| GET | `/api/me` | 我的资料、余额、统计 |
| GET | `/api/cats` | 分类列表 |
| GET | `/api/feed?cat=&q=` | 首页卡片流 + 公告 |
| GET | `/api/content/<id>` | 详情（规格、悬赏、我的还价、待回应还价） |
| POST | `/api/content/<id>/offer` | 发起还价 `{price, sku_id, note}` |
| POST | `/api/offer/<id>/accept|reject|cancel` | 同意 / 拒绝 / 撤回还价 |
| POST | `/api/order` | 下单 `{content_id, sku_id, qty}` |
| GET | `/api/order/<id>` | 订单详情 |
| POST | `/api/order/<id>/pay` | 支付 `{channel: balance|sandbox|...}` |
| POST | `/api/order/<id>/action` | `{action: ship|confirm}` |
| POST | `/api/help/<cid>/take` | 接求助单 |
| POST | `/api/help/order/<hid>/action` | `{action: submit|confirm|dispute}` |
| POST | `/api/publish` | 发布内容 |
| POST | `/api/upload` | 上传图片（multipart `file`） |
| GET | `/api/msgs` | 消息订单折叠数据 + 会话列表 |
| GET / POST | `/api/msg/<cid>` | 会话消息 / 发消息 |
| POST | `/api/msg/start/<uid>` | 与某人开私信 |
| GET | `/api/my/contents` | 我的发布 |
| POST | `/api/content/<cid>/bump` | 刷新排前 |

所有接口返回 `{"ok": true, ...}` 或 `{"ok": false, "msg": "..."}`。

### 上线准备（微信登录 / 内容安全 / JSAPI 支付）

- `POST /api/wxlogin`：小程序 `wx.login` 的 code 经 `jscode2session` 换 openid，自动建号并下发 token。
- `wxmini.py`：access_token 缓存 + `msg_sec_check` 文本检测；已接入发布、还价备注、私信三处，未配置 AppID/Secret 时自动放行。
- 支付新增 `jsapi` 通道（`/v3/pay/transactions/jsapi`），返回 `wx.requestPayment` 所需签名参数，回调仍走 `/pay/notify/wechat`。
- 后台「支付配置」新增「微信小程序（AppID / AppSecret / 内容安全）」区块。
- 提审与备案的完整操作见 `docs/小程序上线材料.md`。
