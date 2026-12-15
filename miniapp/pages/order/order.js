const api = require('../../utils/api')
const sub = require('../../utils/subscribe')
const fontBehavior = require('../../utils/fontmode.js')
const ST = { unpaid: '待付款', paid: '待交付', shipped: '待收货', done: '已完成', closed: '已关闭', refunding: '退款中', refunded: '已退款' }
Page({
  behaviors: [fontBehavior],
  data: { id: 0, o: null, stCn: '', paying: false, channel: 'balance', channels: [] },
  onLoad(opt) { this.setData({ id: Number(opt.id) }); this.load() },
  onShow() { if (this.data.id) this.load() },
  load() {
    api.get('/api/order/' + this.data.id).then(r => {
      const chs = [{ c: 'balance', n: '余额支付 ¥' + r.data.balance }, { c: 'sandbox', n: '沙箱模拟支付（联调）' }]
      if (r.data.wx_pay) chs.unshift({ c: 'wechat', n: '微信支付' })
      this.setData({ o: r.data, stCn: ST[r.data.status] || r.data.status, channels: chs, channel: chs[0].c })
    }).catch(e => api.toast(e.msg))
  },
  pickChannel(e) { this.setData({ channel: e.currentTarget.dataset.c }) },
  pay() {
    if (this.data.paying) return
    sub.ask('order')
    this.setData({ paying: true })
    api.post('/api/order/' + this.data.id + '/pay', { channel: this.data.channel }).then(r => {
      if (r.paid) {
        this.setData({ paying: false })
        api.toast('支付成功，货款由平台托管')
        this.load()
        return
      }
      if (r.mode === 'jsapi') {
        const p = r.params
        wx.requestPayment({
          timeStamp: p.timeStamp, nonceStr: p.nonceStr, package: p.package,
          signType: p.signType, paySign: p.paySign,
          success: () => {
            this.setData({ paying: false })
            wx.showToast({ title: '支付成功' })
            setTimeout(() => this.load(), 1200)
          },
          fail: (e) => {
            this.setData({ paying: false })
            if (e.errMsg && e.errMsg.indexOf('cancel') >= 0) api.toast('已取消支付')
            else api.toast('支付未完成')
          }
        })
        return
      }
      this.setData({ paying: false })
      wx.showModal({ title: '需要跳转支付', content: '该通道需在网页版收银台完成支付。', showCancel: false })
    }).catch(e => { this.setData({ paying: false }); api.toast(e.msg) })
  },
  act(e) {
    const action = e.currentTarget.dataset.a
    api.post('/api/order/' + this.data.id + '/action', { action }).then(() => { api.toast('操作成功'); this.load() })
      .catch(err => api.toast(err.msg))
  },
  goContent() { wx.navigateTo({ url: '/pages/detail/detail?id=' + this.data.o.content_id }) }
})
