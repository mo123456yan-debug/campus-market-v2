const api = require('../../utils/api')
const font = require('../../utils/font.js')
const fontBehavior = require('../../utils/fontmode.js')
Page({
  behaviors: [fontBehavior],
  data: { nickname: '', realname: '', phone: '', old: '', neo: '', neo2: '' },
  onLoad() {
    const u = getApp().globalData.user || {}
    this.setData({ nickname: u.nickname || '', realname: u.realname || '', phone: u.phone || '' })
    api.get('/api/me').then(r => this.setData({
      nickname: r.user.nickname, realname: r.user.realname, phone: r.user.phone
    })).catch(() => {})
  },
  onF(e) { this.setData({ [e.currentTarget.dataset.f]: e.detail.value }) },
  onFont(e) {
    const k = e.currentTarget.dataset.k
    font.set(k)
    this.setData({ fsLevel: k })
    api.toast('字号已切换')
  },
  saveProfile() {
    api.post('/api/settings/profile', {
      nickname: this.data.nickname, realname: this.data.realname, phone: this.data.phone
    }).then(r => {
      const app = getApp()
      app.setAuth(app.globalData.token, r.user)
      api.toast('资料已保存')
    }).catch(e => api.toast(e.msg))
  },
  savePassword() {
    api.post('/api/settings/password', { old: this.data.old, new: this.data.neo, new2: this.data.neo2 })
      .then(() => { api.toast('密码已更新'); this.setData({ old: '', neo: '', neo2: '' }) })
      .catch(e => api.toast(e.msg))
  }
})
