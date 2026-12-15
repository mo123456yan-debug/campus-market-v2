const api = require('../../utils/api')
const fontBehavior = require('../../utils/fontmode.js')
Page({
  behaviors: [fontBehavior],
  data: { mine: [], joinable: [], current: null, logged: false },
  onShow() {
    this.setData({ logged: !!getApp().globalData.token })
    this.load()
  },
  load() {
    api.get('/api/schools').then(r => {
      this.setData({ mine: r.mine || [], joinable: r.joinable || [], current: r.current })
    }).catch(e => api.toast(e.msg))
  },
  join(e) {
    const sid = e.currentTarget.dataset.id
    api.post('/api/me/schools', { action: 'join', sid }).then(() => {
      wx.showToast({ title: '已加入', icon: 'success' })
      this.load()
    }).catch(err => api.toast(err.msg))
  },
  use(e) {
    const sid = e.currentTarget.dataset.id
    api.post('/api/me/schools', { action: 'switch', sid }).then(() => {
      wx.showToast({ title: '已切换', icon: 'success' })
      this.load()
    }).catch(err => api.toast(err.msg))
  },
  open(e) {
    wx.navigateTo({ url: '/pages/school/school?id=' + e.currentTarget.dataset.id })
  },
  goHome() { wx.switchTab({ url: '/pages/index/index' }) }
})