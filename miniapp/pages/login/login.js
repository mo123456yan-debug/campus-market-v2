const api = require('../../utils/api')
const fontBehavior = require('../../utils/fontmode.js')
Page({
  behaviors: [fontBehavior],
  data: { username: '', password: '', mode: 'login', loading: false, schools: [], schoolIndex: -1, schoolId: 0 },
  onLoad() {
    api.get('/api/schools').then(r => this.setData({ schools: r.joinable || [] })).catch(() => {})
  },
  onUser(e) { this.setData({ username: e.detail.value }) },
  pickSchool(e) {
    const i = Number(e.detail.value)
    const s = this.data.schools[i]
    this.setData({ schoolIndex: i, schoolId: s ? s.id : 0 })
  },
  onPwd(e) { this.setData({ password: e.detail.value }) },
  switchMode() { this.setData({ mode: this.data.mode === 'login' ? 'reg' : 'login' }) },
  wxLogin() {
    if (this.data.loading) return
    this.setData({ loading: true })
    wx.login({
      success: (res) => {
        if (!res.code) { this.setData({ loading: false }); return api.toast('微信登录失败') }
        api.post('/api/wxlogin', { code: res.code, nickname: '微信用户' })
          .then(r => this.done(r))
          .catch(e => {
            this.setData({ loading: false })
            wx.showModal({
              title: '微信登录暂不可用',
              content: (e.msg || '') + '。可用下方账号密码登录。',
              showCancel: false
            })
          })
      },
      fail: () => { this.setData({ loading: false }); api.toast('微信登录失败') }
    })
  },
  submit() {
    const { username, password, mode, schoolId } = this.data
    if (!username || !password) return api.toast('请填写账号和密码')
    if (mode === 'reg' && !schoolId) return api.toast('请选择你所在学校')
    this.setData({ loading: true })
    if (mode === 'reg') {
      api.post('/api/register', { username, password, nickname: username, school_id: schoolId })
        .then(() => api.post('/api/login', { username, password }))
        .then(r => this.done(r))
        .catch(e => { this.setData({ loading: false }); api.toast(e.msg) })
    } else {
      api.post('/api/login', { username, password })
        .then(r => this.done(r))
        .catch(e => { this.setData({ loading: false }); api.toast(e.msg) })
    }
  },
  done(r) {
    getApp().setAuth(r.token, r.user)
    this.setData({ loading: false })
    wx.showToast({ title: '登录成功', icon: 'success' })
    setTimeout(() => wx.switchTab({ url: '/pages/index/index' }), 500)
  }
})
