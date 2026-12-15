const api = require('../../utils/api')
const fontBehavior = require('../../utils/fontmode.js')

// 分类图标字与说明，与网页版 publish.html 的 pgrid 保持一致
const ICO = { trade: '物', help: '求', post: '帖' }
const DESC = {
  trade: '可设规格、单价与库存',
  help: '可挂悬赏，先托管后招募',
  post: '发一条纯信息'
}

Page({
  behaviors: [fontBehavior],
  data: {
    step: 'cats', cats: [], cat: {}, catIndex: 0, form: '', formTip: '',
    text: '', price: '', stock: 1, reward: '', quota: 1, deadline: '',
    total: '0.00', balance: 0, logged: false, submitting: false
  },
  onLoad() { this.loadCats() },
  onShow() {
    this.setData({ logged: !!getApp().globalData.token })
    if (!this.data.cats.length) this.loadCats()
    this.loadBalance()
  },
  loadCats() {
    api.get('/api/cats').then(r => {
      const cats = (r.items || []).map(c => Object.assign({}, c, {
        ico: ICO[c.form] || String(c.name || '').slice(0, 1),
        desc: DESC[c.form] || '发一条纯信息'
      }))
      this.setData({ cats })
    }).catch(e => api.toast(e.msg))
  },
  loadBalance() {
    if (!getApp().globalData.token) return
    api.get('/api/wallet').then(r => this.setData({ balance: r.available || 0 })).catch(() => {})
  },
  pickCat(e) {
    const i = Number(e.currentTarget.dataset.i)
    const cat = this.data.cats[i]
    if (!cat) return
    this.setData({
      step: 'form', catIndex: i, cat: cat, form: cat.form,
      formTip: cat.form === 'help'
        ? '报酬在发布时立即托管到平台：接单完成才打给接单人，到期没接满自动退回余额'
        : (cat.form === 'trade' ? '可以只卖一件，也可以设库存数量' : '内容需管理员审核后展示')
    })
    this.loadBalance()
  },
  backCats() { this.setData({ step: 'cats' }) },
  onText(e) { this.setData({ text: e.detail.value }) },
  onPrice(e) { this.setData({ price: e.detail.value }) },
  onStock(e) { this.setData({ stock: e.detail.value }) },
  onReward(e) { this.setData({ reward: e.detail.value }); this.calc() },
  onQuota(e) { this.setData({ quota: e.detail.value }); this.calc() },
  onDeadline(e) { this.setData({ deadline: e.detail.value }) },
  calc() {
    const unit = Number(this.data.reward || 0)
    const q = Math.max(1, Number(this.data.quota || 1))
    this.setData({ total: (Math.round(unit * q * 100) / 100).toFixed(2) })
  },
  submit() {
    if (!this.data.logged) return wx.navigateTo({ url: '/pages/login/login' })
    if ((this.data.text || '').trim().length < 4) return api.toast('正文至少 4 个字')
    const cat = this.data.cat
    if (cat.form === 'help') {
      const unit = Number(this.data.reward || 0)
      if (unit < 0.01) return api.toast('请填写单人报酬')
      if (Number(this.data.balance || 0) + 1e-9 < Number(this.data.total || 0)) {
        return wx.showModal({
          title: '余额不足',
          content: '需要先托管 ¥' + this.data.total + '，当前余额 ¥' + Number(this.data.balance).toFixed(2),
          confirmText: '去充值',
          success: (r) => { if (r.confirm) wx.navigateTo({ url: '/pages/wallet/wallet' }) }
        })
      }
    }
    if (this.data.submitting) return
    this.setData({ submitting: true })
    const payload = { cat_id: cat.id, text: this.data.text }
    if (cat.form === 'trade') {
      payload.price = Number(this.data.price || 0)
      payload.stock = Number(this.data.stock || 1)
    }
    if (cat.form === 'help') {
      payload.reward = Number(this.data.reward || 0)
      payload.quota = Math.max(1, Number(this.data.quota || 1))
      payload.deadline = this.data.deadline
    }
    api.post('/api/publish', payload).then(r => {
      this.setData({ submitting: false, text: '', price: '', reward: '', total: '0.00', step: 'cats' })
      wx.showModal({
        title: cat.form === 'help' ? '已发布，报酬已托管' : '已提交',
        content: cat.form === 'help'
          ? '已托管 ¥' + Number(r.amount_total || 0).toFixed(2) + '，接单完成打给接单人，到期没接满自动退回。'
          : (r.audited ? '已发布' : '等待管理员审核，通过后即可被看到。'),
        showCancel: false, success: () => wx.switchTab({ url: '/pages/index/index' })
      })
    }).catch(e => { this.setData({ submitting: false }); api.toast(e.msg) })
  }
})