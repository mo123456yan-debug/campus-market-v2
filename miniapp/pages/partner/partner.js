const api = require('../../utils/api')
const fontBehavior = require('../../utils/fontmode.js')
const ST = { pending: '待审核', online: '已上线', rejected: '已驳回' }
Page({
  behaviors: [fontBehavior],
  data: { items: [], name: '', url: '', subcat: '', intro: '' },
  onShow() { this.load() },
  load() {
    api.get('/api/partner').then(r => this.setData({
      items: r.items.map(x => ({ ...x, st: ST[x.status] || x.status }))
    })).catch(e => api.toast(e.msg))
  },
  onF(e) { this.setData({ [e.currentTarget.dataset.f]: e.detail.value }) },
  submit() {
    api.post('/api/partner', { name: this.data.name, url: this.data.url, subcat: this.data.subcat, intro: this.data.intro })
      .then(() => { api.toast('已提交审核'); this.setData({ name: '', url: '', subcat: '', intro: '' }); this.load() })
      .catch(e => api.toast(e.msg))
  }
})
