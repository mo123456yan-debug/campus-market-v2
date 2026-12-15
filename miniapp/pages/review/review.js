const api = require('../../utils/api')
const fontBehavior = require('../../utils/fontmode.js')
Page({
  behaviors: [fontBehavior],
  data: { kind: 'order', id: 0, stars: 5, comment: '', submitting: false, starList: [1, 2, 3, 4, 5] },
  onLoad(q) {
    this.setData({ kind: q.kind || 'order', id: Number(q.id || 0) })
  },
  pick(e) { this.setData({ stars: Number(e.currentTarget.dataset.s) }) },
  onComment(e) { this.setData({ comment: e.detail.value }) },
  submit() {
    if (this.data.submitting) return
    this.setData({ submitting: true })
    api.post('/api/review', { kind: this.data.kind, id: this.data.id, stars: this.data.stars, comment: this.data.comment })
      .then(r => {
        this.setData({ submitting: false })
        const rep = r.reputation || {}
        wx.showModal({
          title: '评价已提交',
          content: '对方当前信用分：' + (rep.reviews ? rep.score + '（' + rep.level + '）' : '暂无评价'),
          showCancel: false,
          success: () => wx.navigateBack()
        })
      })
      .catch(e => { this.setData({ submitting: false }); api.toast(e.msg) })
  }
})