const api = require('../../utils/api')
const fontBehavior = require('../../utils/fontmode.js')
Page({
  behaviors: [fontBehavior],
  data: { items: [], school: '', loading: false },
  onShow() {
    if (this.getTabBar && this.getTabBar()) this.getTabBar().setSelected(2)
    this.load()
  },
  onPullDownRefresh() { this.load(() => wx.stopPullDownRefresh()) },
  load(done) {
    api.get('/api/shops').then(r => {
      this.setData({ items: r.items || [], school: r.school || '' })
      done && done()
    }).catch(e => { api.toast(e.msg); done && done() })
  },
  open(e) { wx.navigateTo({ url: '/pages/shop/shop?id=' + e.currentTarget.dataset.id }) },
  add() { wx.navigateTo({ url: '/pages/shop/shop?new=1' }) }
})