const api = require('../../utils/api')
const fontBehavior = require('../../utils/fontmode.js')

// 角色文案，与网页版 me.html 的标签一致
const ROLE_CN = { admin: '管理员', partner: '合伙人' }

Page({
  behaviors: [fontBehavior],
  data: {
    logged: false, user: null, stat: { pub: 0, buy: 0, sell: 0, help: 0 },
    schools: [], schoolName: '', nSchools: 0, avatar: '', roleCn: '', isStaff: false
  },
  onShow() {
    if (this.getTabBar && this.getTabBar()) this.getTabBar().setSelected(5)
    const logged = !!getApp().globalData.token
    this.setData({ logged })
    if (logged) this.load()
  },
  onPullDownRefresh() { this.load(() => wx.stopPullDownRefresh()) },
  load(done) {
    api.get('/api/me').then(r => {
      const schools = r.schools || []
      const cur = schools.filter(s => s.is_current)[0]
      this.setData({
        user: r.user,
        stat: r.stat || {},
        schools: schools,
        nSchools: schools.length,
        schoolName: (cur && cur.name) || '还没选择学校',
        avatar: (r.user.nickname || '?').slice(0, 1),
        roleCn: ROLE_CN[r.user.role] || '',
        isStaff: r.user.role === 'admin' || r.user.role === 'partner'
      })
    }).catch(() => {}).then(() => done && done())
  },
  goLogin() { wx.navigateTo({ url: '/pages/login/login' }) },
  goPage(e) { wx.navigateTo({ url: e.currentTarget.dataset.url }) },
  goSchools() { wx.navigateTo({ url: '/pages/schools/schools' }) },
  openAdmin() { wx.navigateTo({ url: '/pages/admin/admin' }) },
  logout() {
    api.post('/api/logout').catch(() => {}).then(() => {
      getApp().clearAuth()
      this.setData({ logged: false, user: null, schools: [], schoolName: '', nSchools: 0 })
    })
  }
})