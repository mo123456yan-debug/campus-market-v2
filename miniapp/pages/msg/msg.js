const api = require('../../utils/api')
const sub = require('../../utils/subscribe')
const fontBehavior = require('../../utils/fontmode.js')
const ORDER_ST = { unpaid: '待付款', paid: '待交付', shipped: '待收货', done: '已完成', closed: '已关闭', refunding: '退款中', refunded: '已退款' }
const HELP_ST = { working: '履约中', submitted: '待确认', done: '已结算' }
Page({
  behaviors: [fontBehavior],
  data: { orders: [], helps: [], offers: [], deals: [], others: [], open: false, logged: false, st: {} },
  onShow() {
    if (this.getTabBar && this.getTabBar()) this.getTabBar().setSelected(4)
    const logged = !!getApp().globalData.token
    this.setData({ logged })
    if (logged) this.load()
  },
  onPullDownRefresh() { this.load(() => wx.stopPullDownRefresh()) },
  load(done) {
    api.get('/api/msgs').then(r => {
      const orders = r.orders.map(o => ({ ...o, st_cn: ORDER_ST[o.status] || o.status }))
      const helps = r.helps.map(h => ({ ...h, st_cn: HELP_ST[h.status] || h.status }))
      this.setData({
        orders, helps, offers: r.offers, deals: r.deals, others: r.others,
        open: this.data.open || r.offers.length > 0
      })
    }).catch(e => api.toast(e.msg)).then(() => done && done())
  },
  toggle() { this.setData({ open: !this.data.open }) },
  goChat(e) {
    const id = e.currentTarget.dataset.id
    if (!id) return api.toast('该单暂无会话，去详情页发起私信')
    wx.navigateTo({ url: '/pages/chat/chat?id=' + id })
  },
  goOrder(e) {
    sub.ask('order')
    wx.navigateTo({ url: '/pages/order/order?id=' + e.currentTarget.dataset.id })
  },
  goContent(e) { wx.navigateTo({ url: '/pages/detail/detail?id=' + e.currentTarget.dataset.id }) },
  acceptOffer(e) {
    api.post('/api/offer/' + e.currentTarget.dataset.id + '/accept').then(() => { api.toast('已同意，等待对方付款'); this.load() })
      .catch(err => api.toast(err.msg))
  },
  rejectOffer(e) {
    api.post('/api/offer/' + e.currentTarget.dataset.id + '/reject').then(() => { api.toast('已拒绝'); this.load() })
      .catch(err => api.toast(err.msg))
  },
  confirmOrder(e) {
    sub.ask('order')
    api.post('/api/order/' + e.currentTarget.dataset.id + '/action', { action: 'confirm' })
      .then(() => { api.toast('已确认履约完毕'); this.load() }).catch(err => api.toast(err.msg))
  },
  goLogin() { wx.navigateTo({ url: '/pages/login/login' }) }
})
