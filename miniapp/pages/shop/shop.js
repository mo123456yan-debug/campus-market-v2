const api = require('../../utils/api')
const fontBehavior = require('../../utils/fontmode.js')
Page({
  behaviors: [fontBehavior],
  data: {
    isNew: false, id: 0, shop: null, stat: null, reviews: [], mine: null,
    kinds: ['美食', '饮品', '娱乐', '其他'], kindIndex: 0,
    form: { name: '', address: '', intro: '' },
    stars: 5, starArr: [1, 2, 3, 4, 5], comment: '', saving: false
  },
  onLoad(opt) {
    if (opt.new == 1) { this.setData({ isNew: true }); return }
    this.setData({ id: Number(opt.id) })
    this.load()
  },
  load() {
    api.get('/api/shop/' + this.data.id).then(r => {
      this.setData({
        shop: r.shop, stat: r.stat, reviews: r.reviews, mine: r.mine,
        stars: r.mine ? r.mine.stars : 5, comment: r.mine ? r.mine.comment : ''
      })
    }).catch(e => api.toast(e.msg))
  },
  onName(e) { this.setData({ 'form.name': e.detail.value }) },
  onAddr(e) { this.setData({ 'form.address': e.detail.value }) },
  onIntro(e) { this.setData({ 'form.intro': e.detail.value }) },
  pickKind(e) { this.setData({ kindIndex: Number(e.detail.value) }) },
  pickStar(e) { this.setData({ stars: Number(e.currentTarget.dataset.v) }) },
  onComment(e) { this.setData({ comment: e.detail.value }) },
  create() {
    const f = this.data.form
    if (!f.name || f.name.length < 2) return api.toast('店铺名称至少 2 个字')
    this.setData({ saving: true })
    api.post('/api/shop', {
      name: f.name, kind: this.data.kinds[this.data.kindIndex],
      address: f.address, intro: f.intro
    }).then(r => {
      this.setData({ saving: false, isNew: false, id: r.id })
      api.toast(r.existed ? '该店已存在，可直接评价' : '已添加')
      this.load()
    }).catch(e => { this.setData({ saving: false }); api.toast(e.msg) })
  },
  submit() {
    const c = (this.data.comment || '').trim()
    if (c.length < 2) return api.toast('说两句再提交吧')
    this.setData({ saving: true })
    api.post('/api/shop/' + this.data.id + '/review', { stars: this.data.stars, comment: c })
      .then(r => {
        this.setData({ saving: false, stat: r.stat })
        api.toast('评价已发布')
        this.load()
      }).catch(e => { this.setData({ saving: false }); api.toast(e.msg) })
  }
})