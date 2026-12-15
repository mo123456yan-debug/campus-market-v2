
function req(path, method, data) {
  return new Promise((resolve, reject) => {
    const token = (getApp().globalData.token) || ''
    wx.request({
      url: getApp().globalData.baseUrl + path,
      method: method || 'GET',
      data: data || {},
      header: token ? { 'X-Token': token } : {},
      success(res) {
        const d = res.data || {}
        if (res.statusCode === 401) {
          getApp().clearAuth()
          wx.navigateTo({ url: '/pages/login/login' })
          reject(d)
          return
        }
        if (d.ok) resolve(d)
        else reject(d)
      },
      fail(e) { reject({ ok: false, msg: '网络异常，请检查后端地址' }) }
    })
  })
}

function toast(msg) { wx.showToast({ title: String(msg || '操作失败').slice(0, 16), icon: 'none' }) }

function fmtPrice(n) { return '¥' + Number(n || 0).toFixed(2) }

module.exports = { req, toast, fmtPrice, get: (p, d) => req(p, 'GET', d), post: (p, d) => req(p, 'POST', d) }
