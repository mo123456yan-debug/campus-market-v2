const api = require('../../utils/api')
const fontBehavior = require('../../utils/fontmode.js')
const ST = { unpaid: '待付款', paid: '待交付', shipped: '待收货', done: '已完成', closed: '已关闭', refunding: '退款中', refunded: '已退款' }
Page({
  behaviors: [fontBehavior],
  data: { role: 'buy', items: [] },
  onLoad(q) { if (q && q.role) this.setData({ role: q.role }) },
  onShow() { this.load() },
  load() {
    api.get('/api/orders', { role: this.data.role }).then(r => this.setData({
      items: r.items.map(x => ({ ...x, st: ST[x.status] || x.status }))
    })).catch(e => api.toast(e.msg))
  },
  setRole(e) { this.setData({ role: e.currentTarget.dataset.r }); this.load() },
  goOrder(e) { wx.navigateTo({ url: '/pages/order/order?id=' + e.currentTarget.dataset.id }) },
  goReview(e) { wx.navigateTo({ url: '/pages/review/review?kind=order&id=' + e.currentTarget.dataset.id }) }
})
