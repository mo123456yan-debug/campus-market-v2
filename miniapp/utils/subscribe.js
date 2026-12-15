// 订阅消息授权：用户点一次「允许」，后续可下发一条对应的通知
const api = require('./api')

function conf() {
  return api.get('/api/subscribe/config').catch(() => ({ on: false }))
}

function ask(kind) {
  // kind: 'order' | 'notice'
  return conf().then(c => {
    if (!c || !c.on) return false
    const tmplId = kind === 'order' ? c.tpl_order : c.tpl_notice
    if (!tmplId) return false
    return new Promise(resolve => {
      if (!wx.requestSubscribeMessage) return resolve(false)
      wx.requestSubscribeMessage({
        tmplIds: [tmplId],
        success(res) { resolve(res[tmplId] === 'accept') },
        fail() { resolve(false) }
      })
    })
  })
}

module.exports = { ask }