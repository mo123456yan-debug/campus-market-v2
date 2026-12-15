const api = require('../../utils/api')
const fontBehavior = require('../../utils/fontmode.js')
Page({
  behaviors: [fontBehavior],
  data: {
    cats: [], catIndex: 0, form: '', text: '', price: '', stock: 1,
    reward: '', quota: 1, deadline: '', total: 0, balance: 0,
    logged: false, submitting: false
  },
  onLoad() { this.loadCats() },
  onShow() {
    this.setData({ logged: !!getApp().globalData.token })
    if (!this.data.cats.length) this.loadCats()
    this.loadBalance()
  },
  loadCats() {
    api.get('/api/cats').then(r => {
      const cats = r.items
      this.setData({ cats, form: cats[0] ? cats[0].form : '' })
    }).catch(e => api.toast(e.msg))
  },
  loadBalance() {
    if (!getApp().globalData.token) return
    api.get('/api/wallet').then(r => this.setData({ balance: r.available || 0 })).catch(() => {})
  },
  pickCat(e) {
    const i = Number(e.detail.value)
    this.setData({ catIndex: i, form: this.data.cats[i].form })
  },
  onText(e) { this.setData({ text: e.detail.value }) },
  onPrice(e) { this.setData({ price: e.detail.value }) },
  onStock(e) { this.setData({ stock: e.detail.value }) },
  onReward(e) { this.setData({ reward: e.detail.value }); this.calc() },
  onQuota(e) { this.setData({ quota: e.detail.value }); this.calc() },
  onDeadline(e) { this.setData({ deadline: e.detail.value }) },
  calc() {
    const unit = Number(this.data.reward || 0)
    const q = Math.max(1, Number(this.data.quota || 1))
    this.setData({ total: Math.round(unit * q * 100) / 100 })
  },
  submit() {
    if (!this.data.logged) return wx.navigateTo({ url: '/pages/login/login' })
    if ((this.data.text || '').trim().length < 4) return api.toast('正文至少 4 个字')
    const cat = this.data.cats[this.data.catIndex]
    if (cat.form === 'help') {
      const unit = Number(this.data.reward || 0)
      if (unit < 0.01) return api.toast('请填写单人报酬')
      if (Number(this.data.balance || 0) + 1e-9 < Number(this.data.total || 0)) {
        return wx.showModal({
          title: '余额不足',
          content: '需要先托管 ¥' + this.data.total.toFixed(2) + '，当前余额 ¥' + Number(this.data.balance).toFixed(2),
          confirmText: '去充值',
          success: (r) => { if (r.confirm) wx.navigateTo({ url: '/pages/wallet/wallet' }) }
        })
      }
    }
    if (this.data.submitting) return
    this.setData({ submitting: true })
    const payload = { cat_id: cat.id, text: this.data.text }
    if (cat.form === 'trade') { payload.price = Number(this.data.price || 0); payload.stock = Number(this.data.stock || 1) }
    if (cat.form === 'help') {
      payload.reward = Number(this.data.reward || 0)
      payload.quota = Math.max(1, Number(this.data.quota || 1))
      payload.deadline = this.data.deadline
    }
    api.post('/api/publish', payload).then(r => {
      this.setData({ submitting: false, text: '', price: '', reward: '', total: 0 })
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