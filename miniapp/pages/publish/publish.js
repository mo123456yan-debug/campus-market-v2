const api = require('../../utils/api')
Page({
  data: { cats: [], catIndex: 0, form: '', text: '', contact: '', price: '', stock: 1, reward: '', quota: 1, deadline: '', logged: false, submitting: false },
  onLoad() { this.loadCats() },
  onShow() { this.setData({ logged: !!getApp().globalData.token }); if (!this.data.cats.length) this.loadCats() },
  loadCats() {
    api.get('/api/cats').then(r => {
      const cats = r.items
      this.setData({ cats, form: cats[0] ? cats[0].form : '' })
    }).catch(e => api.toast(e.msg))
  },
  pickCat(e) {
    const i = Number(e.detail.value)
    this.setData({ catIndex: i, form: this.data.cats[i].form })
  },
  onText(e) { this.setData({ text: e.detail.value }) },
  onContact(e) { this.setData({ contact: e.detail.value }) },
  onPrice(e) { this.setData({ price: e.detail.value }) },
  onStock(e) { this.setData({ stock: e.detail.value }) },
  onReward(e) { this.setData({ reward: e.detail.value }) },
  onQuota(e) { this.setData({ quota: e.detail.value }) },
  onDeadline(e) { this.setData({ deadline: e.detail.value }) },
  submit() {
    if (!this.data.logged) return wx.navigateTo({ url: '/pages/login/login' })
    if ((this.data.text || '').trim().length < 4) return api.toast('正文至少 4 个字')
    if (this.data.submitting) return
    this.setData({ submitting: true })
    const cat = this.data.cats[this.data.catIndex]
    const payload = { cat_id: cat.id, text: this.data.text, contact: this.data.contact }
    if (cat.form === 'trade') { payload.price = Number(this.data.price || 0); payload.stock = Number(this.data.stock || 1) }
    if (cat.form === 'help') { payload.reward = Number(this.data.reward || 0); payload.quota = Number(this.data.quota || 1); payload.deadline = this.data.deadline }
    api.post('/api/publish', payload).then(r => {
      this.setData({ submitting: false, text: '', price: '', reward: '', contact: '' })
      wx.showModal({
        title: '已提交', content: r.need_escrow ? '内容等待审核。悬赏报酬请到网页版完成托管后才会公开招募。' : '内容等待管理员审核，通过后即可被看到。',
        showCancel: false, success: () => wx.switchTab({ url: '/pages/index/index' })
      })
    }).catch(e => { this.setData({ submitting: false }); api.toast(e.msg) })
  }
})
