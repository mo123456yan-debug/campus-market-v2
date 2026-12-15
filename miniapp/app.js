App({
  globalData: {
    // ===== 网络通道三选一（改这里，其余代码不用动）=====
    // 1) direct：已有 ICP 备案域名 → 填该域名，apiChannel 保持 'direct'
    // 2) cloud ：没有备案域名 → 用微信云开发的 proxy 云函数转发，apiChannel 设为 'cloud' 并填 cloudEnv
    // 3) gateway：用微信云托管/其他已备案反代域名 → 填该域名，apiChannel 保持 'direct'
    apiChannel: 'direct',
    cloudEnv: '',                       // 仅 channel=cloud 时填写，如 'campus-market-1g2h3i'
    baseUrl: 'https://campus-market-v2.go.altare.global',

    token: '',
    user: null
  },
  onLaunch() {
    this.globalData.token = wx.getStorageSync('token') || ''
    this.globalData.user = wx.getStorageSync('user') || null
    // 云函数通道需要先初始化云开发环境
    if (this.globalData.apiChannel === 'cloud' && wx.cloud) {
      try {
        wx.cloud.init({
          env: this.globalData.cloudEnv || undefined,
          traceUser: true
        })
      } catch (e) {}
    }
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