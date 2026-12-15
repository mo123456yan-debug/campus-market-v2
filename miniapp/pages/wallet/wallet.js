const api = require('../../utils/api')
const fontBehavior = require('../../utils/fontmode.js')
const CH = { recharge: '充值', freeze: '提现冻结', unfreeze: '解冻退回', out: '提现到账', in: '入账' }
Page({
  behaviors: [fontBehavior],
  data: { available: 0, frozen: 0, logs: [], withdrawals: [], realname: '', channels: [], mode: 'recharge', amount: '', channel: 'sandbox' },
  onShow() { this.load() },
  load() {
    api.get('/api/wallet').then(r => this.setData({
      available: r.available, frozen: r.frozen, realname: r.realname,
      channels: r.channels,
      logs: r.logs.map(x => ({ ...x, cn: CH[x.type] || x.type })),
      withdrawals: r.withdrawals.map(x => ({ ...x, st: x.status === 'pending' ? '审核中' : (x.status === 'paid' ? '已到账' : '已驳回') })),
      channel: (r.channels.find(c => c.k === 'sandbox') || r.channels[0] || {}).k || 'sandbox'
    })).catch(e => api.toast(e.msg))
  },
  setMode(e) { this.setData({ mode: e.currentTarget.dataset.m }) },
  onAmount(e) { this.setData({ amount: e.detail.value }) },
  pickChannel(e) { this.setData({ channel: e.currentTarget.dataset.k }) },
  submit() {
    const amt = Number(this.data.amount)
    if (!amt || amt <= 0) return api.toast('请输入金额')
    const path = this.data.mode === 'recharge' ? '/api/wallet/recharge' : '/api/wallet/withdraw'
    api.post(path, { amount: amt, channel: this.data.channel }).then(r => {
      if (r.paid) { api.toast('充值成功'); this.setData({ amount: '' }); this.load(); return }
      if (r.mode === 'jsapi') {
        const p = r.params
        wx.requestPayment({
          timeStamp: p.timeStamp, nonceStr: p.nonceStr, package: p.package, signType: p.signType, paySign: p.paySign,
          success: () => { api.toast('充值成功'); setTimeout(() => this.load(), 1200) },
          fail: () => api.toast('支付未完成')
        })
        return
      }
      api.toast(r.msg || '已提交')
      this.setData({ amount: '' })
      this.load()
    }).catch(e => api.toast(e.msg))
  }
})
