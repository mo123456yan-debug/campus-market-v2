const api = require('../../utils/api')
Page({
  data: { cats: [], cat: 0, q: '', items: [], notices: [], loading: false, logged: false },
  onLoad() {
    this.setData({ logged: !!getApp().globalData.token })
    api.get('/api/cats').then(r => this.setData({ cats: r.items })).catch(() => {})
    this.load()
  },
  onShow() { this.setData({ logged: !!getApp().globalData.token }) },
  onPullDownRefresh() { this.load(() => wx.stopPullDownRefresh()) },
  load(done) {
    this.setData({ loading: true })
    api.get('/api/feed', { cat: this.data.cat || '', q: this.data.q })
      .then(r => this.setData({ items: r.items, notices: r.notices || [] }))
      .catch(e => api.toast(e.msg))
      .then(() => { this.setData({ loading: false }); done && done() })
  },
  onSearch(e) { this.setData({ q: e.detail.value }); this.load() },
  onCat(e) { const id = e.currentTarget.dataset.id; this.setData({ cat: id, q: '' }); this.load() },
  goDetail(e) { wx.navigateTo({ url: '/pages/detail/detail?id=' + e.currentTarget.dataset.id }) },
  goPublish() { wx.switchTab({ url: '/pages/publish/publish' }) },
  goLogin() { wx.navigateTo({ url: '/pages/login/login' }) }
})
