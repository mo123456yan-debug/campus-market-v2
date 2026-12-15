// 统一请求层：同一套业务代码，可在三种网络通道间切换（页面与业务逻辑不变）
//   direct  —— 直连后端域名（需要已备案域名，正式版首选）
//   cloud   —— 微信云开发云函数代理（无需备案域名，后端仍留在 Altare）
//   gateway —— 微信云托管/其他已备案反代域名（只把 baseUrl 换成该域名即可）
// 切换方式：只改 app.js 里的 apiChannel / baseUrl / cloudEnv 三个字段
function conf() {
  const g = (getApp() && getApp().globalData) || {}
  return {
    channel: g.apiChannel || 'direct',
    baseUrl: g.baseUrl || '',
    cloudEnv: g.cloudEnv || ''
  }
}

function handle(d, statusCode, resolve, reject) {
  if (statusCode === 401) {
    getApp().clearAuth()
    wx.navigateTo({ url: '/pages/login/login' })
    reject(d || {})
    return
  }
  if (d && d.ok) resolve(d)
  else reject(d || { ok: false, msg: '请求失败' })
}

function reqDirect(cfg, path, method, data, token) {
  return new Promise((resolve, reject) => {
    wx.request({
      url: cfg.baseUrl + path,
      method: method,
      data: data,
      header: token ? { 'X-Token': token } : {},
      success(res) { handle(res.data || {}, res.statusCode, resolve, reject) },
      fail() { reject({ ok: false, msg: '网络异常，请检查后端地址' }) }
    })
  })
}

function reqCloud(cfg, path, method, data, token) {
  return new Promise((resolve, reject) => {
    if (!wx.cloud) { reject({ ok: false, msg: '当前微信版本不支持云开发，请升级' }); return }
    wx.cloud.callFunction({
      name: 'proxy',
      data: { path: path, method: method, data: data, token: token },
      success(res) {
        const r = (res && res.result) || {}
        handle(r.body || {}, r.statusCode || 200, resolve, reject)
      },
      fail(e) { reject({ ok: false, msg: '云函数调用失败：' + ((e && e.errMsg) || '') }) }
    })
  })
}

function req(path, method, data) {
  const cfg = conf()
  const token = (getApp().globalData.token) || ''
  const m = method || 'GET'
  if (cfg.channel === 'cloud') return reqCloud(cfg, path, m, data || {}, token)
  return reqDirect(cfg, path, m, data || {}, token)
}

function toast(msg) { wx.showToast({ title: String(msg || '操作失败').slice(0, 16), icon: 'none' }) }

function fmtPrice(n) { return '¥' + Number(n || 0).toFixed(2) }

module.exports = { req, toast, fmtPrice, get: (p, d) => req(p, 'GET', d), post: (p, d) => req(p, 'POST', d) }