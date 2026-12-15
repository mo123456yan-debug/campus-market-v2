const api = require('../../utils/api')
const fontBehavior = require('../../utils/fontmode.js')
const ST = { working: '履约中', submitted: '待确认', done: '已结算', closed: '已关闭' }
Page({
  behaviors: [fontBehavior],
  data: { mine: [], took: [], tab: 'mine' },
  onLoad(q) { if (q && q.tab) this.setData({ tab: q.tab }) },
  onShow() { this.load() },
  load() {
    api.get('/api/my/helps').then(r => this.setData({
      mine: r.mine.map(x => ({ ...x, st: x.status === 'open' ? '招募中' : '已结束' })),
      took: r.took.map(x => ({ ...x, st: ST[x.status] || x.status }))
    })).catch(e => api.toast(e.msg))
  },
  setTab(e) { this.setData({ tab: e.currentTarget.dataset.t }) },
  goContent(e) { wx.navigateTo({ url: '/pages/detail/detail?id=' + e.currentTarget.dataset.id }) },
  goReview(e) { wx.navigateTo({ url: '/pages/review/review?kind=help&id=' + e.currentTarget.dataset.id }) }
})
