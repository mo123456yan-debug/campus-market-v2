const api = require('../../utils/api')
const fontBehavior = require('../../utils/fontmode.js')
const ST = { pending: '待审核', online: '已上线', rejected: '已驳回', active: '正常', banned: '已封禁' }

const PAY_FLAGS = [
  { k: 'pay_sandbox_on', t: '沙箱支付（演示用，点击即成功）' },
  { k: 'pay_epay_on', t: '易支付通用接口' },
  { k: 'pay_wx_on', t: '微信支付（Native 扫码）' },
  { k: 'wx_mini_sec_on', t: '小程序内容安全检测' }
]
const PAY_FIELDS = [
  { g: '基础', k: 'pay_base_url', t: '站点外网地址', ph: 'https://your-domain.com' },
  { g: '易支付', k: 'pay_epay_gateway', t: '网关', ph: 'https://pay.xxx.com/' },
  { g: '易支付', k: 'pay_epay_pid', t: '商户 PID' },
  { g: '易支付', k: 'pay_epay_key', t: '商户密钥 Key', pw: true },
  { g: '易支付', k: 'pay_epay_type', t: '通道类型', ph: 'alipay / wxpay' },
  { g: '微信支付', k: 'pay_wx_appid', t: 'AppID' },
  { g: '微信支付', k: 'pay_wx_mchid', t: '商户号 mchid' },
  { g: '微信支付', k: 'pay_wx_serial', t: '证书序列号' },
  { g: '微信支付', k: 'pay_wx_apiv3', t: 'APIv3 密钥', pw: true },
  { g: '微信支付', k: 'pay_wx_keypath', t: '商户私钥路径', ph: '/path/apiclient_key.pem' },
  { g: '微信支付', k: 'pay_wx_pubkeypath', t: '平台公钥路径', ph: '/path/wechatpay_pub.pem' },
  { g: '微信支付', k: 'pay_wx_notify', t: '回调地址', ph: '留空自动拼接' },
  { g: '小程序', k: 'wx_mini_appid', t: '小程序 AppID' },
  { g: '小程序', k: 'wx_mini_secret', t: '小程序 AppSecret', pw: true },
  { g: '小程序', k: 'pay_wx_mini_appid', t: '小程序支付 AppID', ph: '留空沿用微信支付 AppID' }
]

Page({
  behaviors: [fontBehavior],
  data: {
    tab: 'audit', stats: {}, contents: [], contentItems: [], cats: [], users: [], withdraws: [],
    partners: [], partnerAll: [], disputes: [], pay: {}, paySet: {}, flags: PAY_FLAGS, fields: PAY_FIELDS,
    catForm: { name: '', form: 'post', weight: 100, visible: 1 },
    notice: { title: '', body: '' }
  },
  onLoad(o) { if (o.tab) this.setData({ tab: o.tab }) },
  onShow() { this.load() },
  onPullDownRefresh() { this.load(() => wx.stopPullDownRefresh()) },
  load(done) {
    const tab = this.data.tab
    api.get('/api/admin/overview', { tab: tab }).then(r => {
      const d = r.data || {}
      const patch = { stats: d.stats || {} }
      if (d.contents) patch.contents = d.contents
      if (d.items) patch.contentItems = d.items
      if (d.cats) patch.cats = d.cats
      if (d.users) patch.users = d.users.map(x => ({ ...x, st: ST[x.status] || x.status }))
      if (d.withdraws) patch.withdraws = d.withdraws
      if (d.partners) {
        if (tab === 'partner_all') patch.partnerAll = d.partners
        else patch.partners = d.partners
      }
      if (d.disputes) patch.disputes = d.disputes
      if (d.pay) patch.pay = d.pay
      if (d.pay_set) patch.paySet = d.pay_set
      this.setData(patch)
    }).catch(e => api.toast(e.msg)).then(() => done && done())
  },
  setTab(e) { this.setData({ tab: e.currentTarget.dataset.t }); this.load() },

  // 审核
  audit(e) {
    const { kind, id, r } = e.currentTarget.dataset
    api.post('/api/admin/audit/' + kind + '/' + id, { result: r }).then(() => {
      api.toast(r === 'ok' ? '已通过' : '已驳回')
      this.load()
    }).catch(err => api.toast(err.msg))
  },
  preview(e) {
    const id = e.currentTarget.dataset.id
    wx.navigateTo({ url: '/pages/detail/detail?id=' + id })
  },

  // 分类
  onCatF(e) { this.setData({ ['catForm.' + e.currentTarget.dataset.f]: e.detail.value }) },
  catPick(e) {
    const forms = ['trade', 'help', 'post']
    this.setData({ 'catForm.form': forms[Number(e.detail.value)] })
  },
  saveCat() {
    const f = this.data.catForm
    if (!f.name.trim()) return api.toast('分类名必填')
    api.post('/api/admin/cat/save', f).then(() => {
      api.toast('已保存')
      this.setData({ catForm: { name: '', form: 'post', weight: 100, visible: 1 } })
      this.load()
    }).catch(e => api.toast(e.msg))
  },
  catAction(e) {
    const { id, a } = e.currentTarget.dataset
    api.post('/api/admin/cat/' + id + '/' + a).then(() => { api.toast('已更新'); this.load() })
      .catch(err => api.toast(err.msg))
  },

  // 内容管理：隐藏/显示、下架/上架、置顶/取消置顶
  contentAction(e) {
    const { id, a } = e.currentTarget.dataset
    api.post('/api/admin/content/' + id + '/' + a).then(() => { api.toast('已更新'); this.load() })
      .catch(err => api.toast(err.msg))
  },

  // 第三方接入管理：隐藏/显示、下架/上架、上移/下移、一键
  partnerAction(e) {
    const { id, a } = e.currentTarget.dataset
    api.post('/api/admin/partner/' + id + '/' + a).then(() => { api.toast('已更新'); this.load() })
      .catch(err => api.toast(err.msg))
  },
  partnersBatch(e) {
    const a = e.currentTarget.dataset.a
    const label = { on_all: '全部上架', off_all: '全部下架', show_all: '全部显示', hide_all: '全部隐藏' }[a] || ''
    const role = (getApp().globalData.user || {}).role
    wx.showModal({
      title: '确认批量操作',
      content: '将对' + (role === 'admin' ? '全站' : '本校') + '第三方接入执行「' + label + '」，待审核与已驳回的不受影响。',
      success: (res) => {
        if (!res.confirm) return
        api.post('/api/admin/partners/batch', { action: a }).then(() => {
          api.toast('已' + label)
          this.load()
        }).catch(err => api.toast(err.msg))
      }
    })
  },

  // 用户
  toggleUser(e) {
    const id = e.currentTarget.dataset.id
    wx.showModal({
      title: '确认操作', content: '封禁/解封该用户？',
      success: (res) => {
        if (!res.confirm) return
        api.post('/api/admin/user/' + id + '/toggle').then(() => { api.toast('已更新'); this.load() })
          .catch(err => api.toast(err.msg))
      }
    })
  },

  // 支付配置
  onPayFlag(e) { this.setData({ ['pay.' + e.currentTarget.dataset.k]: e.detail.value ? '1' : '0' }) },
  onPayInput(e) { this.setData({ ['pay.' + e.currentTarget.dataset.k]: e.detail.value }) },
  savePay() {
    const p = Object.assign({}, this.data.pay)
    api.post('/api/admin/pay', p).then(() => api.toast('配置已保存')).catch(e => api.toast(e.msg))
  },

  // 公告
  onNotice(e) { this.setData({ ['notice.' + e.currentTarget.dataset.f]: e.detail.value }) },
  sendNotice() {
    if (!this.data.notice.title.trim()) return api.toast('标题必填')
    api.post('/api/admin/announce', this.data.notice).then(() => {
      api.toast('已推送全体用户')
      this.setData({ notice: { title: '', body: '' } })
    }).catch(e => api.toast(e.msg))
  }
})
