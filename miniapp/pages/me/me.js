const api = require('../../utils/api')
const fontBehavior = require('../../utils/fontmode.js')
const AUDIT = { pending: '待审核', online: '已上线', rejected: '已驳回' }
Page({
  behaviors: [fontBehavior],
  data: { logged: false, user: null, stat: null, items: [], tab: 'mine' },
  onShow() {
    if (this.getTabBar && this.getTabBar()) this.getTabBar().setSelected(5)
    const logged = !!getApp().globalData.token
    this.setData({ logged })
    if (logged) { this.load(); this.loadMine() }
  },
  onPullDownRefresh() { this.load(); this.loadMine(() => wx.stopPullDownRefresh()) },
  load() {
    api.get('/api/me').then(r => this.setData({
      user: r.user, stat: r.stat,
      avatar: (r.user.nickname || '?').slice(0, 1),
      isAdmin: r.user.role === 'admin'
    })).catch(() => {})
  },
  loadMine(done) {
    api.get('/api/my/contents').then(r => {
      this.setData({ items: r.items.map(x => ({ ...x, audit_cn: AUDIT[x.audit] || x.audit })) })
    }).catch(() => {}).then(() => done && done())
  },
  bump(e) {
    api.post('/api/content/' + e.currentTarget.dataset.id + '/bump').then(() => { api.toast('已刷新'); this.loadMine() })
      .catch(err => api.toast(err.msg))
  },
  goDetail(e) { wx.navigateTo({ url: '/pages/detail/detail?id=' + e.currentTarget.dataset.id }) },
  goLogin() { wx.navigateTo({ url: '/pages/login/login' }) },
  openAdmin(e) {
    const tab = e.currentTarget.dataset.tab || 'audit'
    wx.navigateTo({ url: '/pages/admin/admin?tab=' + tab })
  },
  goPage(e) {
    wx.navigateTo({ url: e.currentTarget.dataset.url })
  },
  logout() {
    api.post('/api/logout').catch(() => {}).then(() => {
      getApp().clearAuth(); this.setData({ logged: false, user: null, items: [] })
    })
  }
})
