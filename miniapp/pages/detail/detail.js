const api = require('../../utils/api')
const fontBehavior = require('../../utils/fontmode.js')
Page({
  behaviors: [fontBehavior],
  data: {
    id: 0, d: null, skuIndex: 0, qty: 1,
    showOffer: false, offerPrice: '', offerNote: '',
    balance: 0, logged: false, st: {}, comments: [], commentText: ''
  },
  onLoad(opt) { this.setData({ id: Number(opt.id) }); this.load(); this.loadComments() },
  onShow() { if (this.data.id) this.load() },
  load() {
    const app = getApp()
    this.setData({ logged: !!app.globalData.token })
    api.get('/api/content/' + this.data.id).then(r => {
      const d = r.data
      const st = { trade: '交易', help: '求助', post: '帖子' }
      const base = getApp().globalData.baseUrl
      d.coverUrl = d.cover ? (d.cover.indexOf('http') === 0 ? d.cover : base + '/static/uploads/' + d.cover) : ''
      this.setData({ d, formCn: st[d.form] || '' })
      if (d.form === 'trade' && d.skus.length) {
        this.setData({ minPrice: d.skus[0].price })
      }
      if (d.is_owner) wx.setNavigationBarTitle({ title: '我发布的内容' })
    }).catch(e => api.toast(e.msg))
    if (app.globalData.token) api.get('/api/me').then(r => this.setData({ balance: r.user.balance })).catch(() => {})
  },
  pickSku(e) { this.setData({ skuIndex: Number(e.detail.value) }) },
  onQty(e) { this.setData({ qty: Math.max(1, Number(e.detail.value) || 1) }) },

  openOffer() {
    if (!this.data.logged) return this.goLogin()
    if (!this.data.d.can_offer) return api.toast(this.data.d.my_offer ? '你已有一条待回应还价' : '当前不能还价')
    const off = this.data.d.offer || {}
    // 默认给一个中间价
    let mid = off.min ? ((Number(off.min) + Number(off.max)) / 2).toFixed(2) : ''
    this.setData({ showOffer: true, offerPrice: mid, offerNote: '' })
  },
  closeOffer() { this.setData({ showOffer: false }) },
  onOfferPrice(e) { this.setData({ offerPrice: e.detail.value }) },
  onOfferNote(e) { this.setData({ offerNote: e.detail.value }) },
  submitOffer() {
    const p = Number(this.data.offerPrice)
    if (!p || p <= 0) return api.toast('请输入有效金额')
    const sku = this.data.d.skus[this.data.skuIndex] || {}
    api.post('/api/content/' + this.data.id + '/offer', {
      price: p, sku_id: sku.id || 0, note: this.data.offerNote
    }).then(r => {
      this.setData({ showOffer: false })
      api.toast('还价已发出，去消息里看回复')
      this.load()
    }).catch(e => api.toast(e.msg))
  },
  cancelOffer() {
    api.post('/api/offer/' + this.data.d.my_offer.id + '/cancel').then(() => { api.toast('已撤回'); this.load() })
      .catch(e => api.toast(e.msg))
  },

  buy() {
    if (!this.data.logged) return this.goLogin()
    const d = this.data.d
    const sku = d.skus[this.data.skuIndex]
    if (!sku || sku.stock < 1) return api.toast('该规格已售完')
    api.post('/api/order', { content_id: d.id, sku_id: sku.id, qty: this.data.qty })
      .then(r => wx.navigateTo({ url: '/pages/order/order?id=' + r.order_id }))
      .catch(e => api.toast(e.msg))
  },
  take() {
    if (!this.data.logged) return this.goLogin()
    api.post('/api/help/' + this.data.id + '/take').then(() => {
      api.toast('接单成功，完成后提交')
      this.load()
    }).catch(e => api.toast(e.msg))
  },
  goContent() { wx.navigateTo({ url: '/pages/detail/detail?id=' + this.data.id }) },

  acceptOffer(e) {
    api.post('/api/offer/' + e.currentTarget.dataset.id + '/accept').then(r => {
      api.toast('已同意，等待对方付款')
      this.load()
      if (r.order_id) wx.navigateTo({ url: '/pages/order/order?id=' + r.order_id })
    }).catch(e => api.toast(e.msg))
  },
  rejectOffer(e) {
    api.post('/api/offer/' + e.currentTarget.dataset.id + '/reject').then(() => {
      api.toast('已拒绝')
      this.load()
    }).catch(e => api.toast(e.msg))
  },
  chatSeller() {
    if (!this.data.logged) return this.goLogin()
    // 通过内容对应的业务会话：先看是否已有（还价后才会有），否则开私信
    api.post('/api/msg/start/' + (this.data.d.seller_id || 0)).then(r => {
      wx.navigateTo({ url: '/pages/chat/chat?id=' + r.conv_id })
    }).catch(() => api.toast('暂时无法发起私信'))
  },
  loadComments() {
    api.get('/api/content/' + this.data.id + '/comments')
      .then(r => this.setData({ comments: r.items })).catch(() => {})
  },
  onComment(e) { this.setData({ commentText: e.detail.value }) },
  sendComment() {
    const t = (this.data.commentText || '').trim()
    if (!t) return
    if (!this.data.logged) return this.goLogin()
    api.post('/api/content/' + this.data.id + '/comment', { body: t }).then(() => {
      this.setData({ commentText: '' })
      this.loadComments()
    }).catch(e => api.toast(e.msg))
  },
  goLogin() { wx.navigateTo({ url: '/pages/login/login' }) },
  preview() {
    if (this.data.d && this.data.d.coverUrl) wx.previewImage({ urls: [this.data.d.coverUrl] })
  }
})
