const api = require('../../utils/api')
const fontBehavior = require('../../utils/fontmode.js')
const ORDER_ST = { unpaid: '待付款', paid: '待交付', shipped: '待收货', done: '已完成', closed: '已关闭', refunding: '退款中', refunded: '已退款' }
const HELP_ST = { working: '履约中', submitted: '待确认', done: '已结算' }
Page({
  behaviors: [fontBehavior],
  data: { id: 0, conv: null, msgs: [], text: '', canReply: true, orderSt: ORDER_ST, helpSt: HELP_ST, scrollTo: '' },
  onLoad(opt) { this.setData({ id: Number(opt.id) }); this.load() },
  onShow() { if (this.data.id) this.load() },
  load() {
    api.get('/api/msg/' + this.data.id).then(r => {
      const msgs = r.msgs.map(m => {
        if (m.card) {
          m.card.st_cn = m.card.t === 'order' ? (ORDER_ST[m.card.status] || m.card.status) : (HELP_ST[m.card.status] || m.card.status)
        }
        return m
      })
      this.setData({ conv: r.conv, msgs, canReply: r.conv.can_reply, scrollTo: 'b' + (msgs.length ? msgs[msgs.length - 1].id : 0) })
      wx.setNavigationBarTitle({ title: r.conv.title })
    }).catch(e => api.toast(e.msg))
  },
  onInput(e) { this.setData({ text: e.detail.value }) },
  send() {
    const t = (this.data.text || '').trim()
    if (!t) return
    api.post('/api/msg/' + this.data.id, { body: t }).then(() => {
      this.setData({ text: '' })
      this.load()
    }).catch(e => api.toast(e.msg))
  },
  acceptCard(e) {
    api.post('/api/offer/' + e.currentTarget.dataset.id + '/accept').then(r => {
      api.toast('已同意')
      if (r.order_id) wx.navigateTo({ url: '/pages/order/order?id=' + r.order_id })
      this.load()
    }).catch(err => api.toast(err.msg))
  },
  rejectCard(e) {
    api.post('/api/offer/' + e.currentTarget.dataset.id + '/reject').then(() => { api.toast('已拒绝'); this.load() })
      .catch(err => api.toast(err.msg))
  },
  goOrder(e) { wx.navigateTo({ url: '/pages/order/order?id=' + e.currentTarget.dataset.id }) },
  goContent(e) { wx.navigateTo({ url: '/pages/detail/detail?id=' + e.currentTarget.dataset.id }) }
})
