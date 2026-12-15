/**
 * 首页：分类、搜索、第三方服务、内容流。注意 - 不要在这里做鉴权跳转，游客也能看首页。
 */
const api = require('../../utils/api')
const fontBehavior = require('../../utils/fontmode.js')
Page({
  behaviors: [fontBehavior],
  data: { cats: [], cat: 0, q: '', items: [], notices: [], partners: [], pTotal: 0, loading: false, logged: false,
    mySchool: '', nSchools: 0, nickname: '' },
  onLoad() {
    this.setData({ logged: !!getApp().globalData.token })
    api.get('/api/cats').then(r => this.setData({ cats: r.items })).catch(() => {})
    this.loadPartners()
    this.loadMine()
    this.load()
  },
  onShow() {
    if (this.getTabBar && this.getTabBar()) this.getTabBar().setSelected(0)
    this.setData({ logged: !!getApp().globalData.token })
    this.loadMine()
  },
  loadMine() {
    if (!getApp().globalData.token) { this.setData({ mySchool: '', nSchools: 0, nickname: '' }); return }
    api.get('/api/me').then(r => {
      this.setData({
        mySchool: (r.schools || []).filter(s => s.is_current).map(s => s.name)[0] || '选择学校',
        nSchools: (r.schools || []).length,
        nickname: (r.user && r.user.nickname) || '我的'
      })
    }).catch(() => {})
  },
  goMe() { wx.switchTab({ url: '/pages/me/me' }) },
  goSchools() { wx.navigateTo({ url: '/pages/schools/schools' }) },
  onPullDownRefresh() { this.loadPartners(); this.load(() => wx.stopPullDownRefresh()) },
  loadPartners() {
    api.get('/api/partners').then(r => {
      const items = (r.items || []).map(p => Object.assign({}, p, { first: String(p.name || '').slice(0, 1) }))
      this.setData({ partners: items, pTotal: r.total || 0 })
    }).catch(() => {})
  },
  goThird() { wx.switchTab({ url: '/pages/third/third' }) },
  goPartner(e) {
    const p = this.data.partners[e.currentTarget.dataset.i]
    if (!p || !p.url) { api.toast('该服务暂无外链'); return }
    wx.setClipboardData({
      data: p.url,
      success() { wx.showToast({ title: '链接已复制，浏览器打开', icon: 'none' }) }
    })
  },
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
