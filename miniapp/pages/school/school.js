const api = require('../../utils/api')
const fontBehavior = require('../../utils/fontmode.js')
Page({
  behaviors: [fontBehavior],
  data: { sid: 0, school: {}, items: [], stat: {}, joined: false, preview: true, loading: true },
  onLoad(q) {
    this.setData({ sid: Number(q.id || 0) })
    this.load()
  },
  load() {
    api.get('/api/school/' + this.data.sid).then(r => {
      this.setData({
        school: r.school || {}, items: r.items || [], stat: r.stat || {},
        joined: r.joined, preview: r.preview, loading: false
      })
      wx.setNavigationBarTitle({ title: (r.school && r.school.name) || '校园主页' })
    }).catch(e => { this.setData({ loading: false }); api.toast(e.msg) })
  },
  join() {
    api.post('/api/me/schools', { action: 'join', sid: this.data.sid }).then(() => {
      wx.showToast({ title: '已加入', icon: 'success' })
      this.load()
    }).catch(e => api.toast(e.msg))
  },
  use() {
    api.post('/api/me/schools', { action: 'switch', sid: this.data.sid }).then(() => {
      wx.showToast({ title: '已设为当前', icon: 'success' })
      this.load()
    }).catch(e => api.toast(e.msg))
  },
  openDetail(e) { wx.navigateTo({ url: '/pages/detail/detail?id=' + e.currentTarget.dataset.id }) }
})