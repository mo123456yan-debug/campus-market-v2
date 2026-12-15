App({
  globalData: {
    // 部署到这里：后端与 Web 版同一个服务
    baseUrl: 'https://campus-market-v2.go.altare.global',
    token: '',
    user: null
  },
  onLaunch() {
    this.globalData.token = wx.getStorageSync('token') || ''
    this.globalData.user = wx.getStorageSync('user') || null
  },
  setAuth(token, user) {
    this.globalData.token = token || ''
    this.globalData.user = user || null
    wx.setStorageSync('token', this.globalData.token)
    wx.setStorageSync('user', this.globalData.user)
  },
  clearAuth() {
    this.globalData.token = ''
    this.globalData.user = null
    wx.removeStorageSync('token')
    wx.removeStorageSync('user')
  }
})
