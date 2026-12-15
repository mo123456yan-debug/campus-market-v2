const api = require('../../utils/api')
const fontBehavior = require('../../utils/fontmode.js')
Page({
  behaviors: [fontBehavior],
  data: { items: [], total: 0 },
  onShow() {
    this.load()
    if (this.getTabBar && this.getTabBar()) this.getTabBar().setSelected(1)
  },
  onPullDownRefresh() { this.load(() => wx.stopPullDownRefresh()) },
  load(done) {
    api.get('/api/partners').then(r => {
      const items = (r.items || []).map(p => Object.assign({}, p, { first: String(p.name || '').slice(0, 1) }))
      this.setData({ items, total: r.total || r.items.length })
      done && done()
    }).catch(e => { api.toast(e.msg); done && done() })
  },
  open(e) {
    const p = this.data.items[e.currentTarget.dataset.i]
    if (!p || !p.url) return api.toast('该服务暂无外链')
    wx.setClipboardData({ data: p.url, success() { wx.showToast({ title: '链接已复制，浏览器打开', icon: 'none' }) } })
  },
  apply() { wx.navigateTo({ url: '/pages/partner/partner' }) },
  shop() { wx.navigateTo({ url: '/pages/shops/shops' }) },
  onShowTab() {
    if (this.getTabBar && this.getTabBar()) this.getTabBar().setSelected(1)
  }
})