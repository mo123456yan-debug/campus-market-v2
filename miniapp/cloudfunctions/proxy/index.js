// 微信云开发 · 云函数代理
// 作用：小程序没有备案域名时，用云函数把请求转发到现有后端（后端仍部署在 Altare，无需迁移数据库）
// 部署：微信开发者工具 → 右键 cloudfunctions/proxy → 「上传并部署：云端安装依赖」
const cloud = require('wx-server-sdk')
const https = require('https')
const { URL } = require('url')

cloud.init({ env: cloud.DYNAMIC_CURRENT_ENV })

// 后端地址（与网页版同一个服务）
const BASE = 'https://campus-market-v2.go.altare.global'

function httpsRequest(urlStr, method, body, headers) {
  return new Promise((resolve, reject) => {
    const u = new URL(urlStr)
    const opts = {
      hostname: u.hostname,
      path: u.pathname + (u.search || ''),
      method: method,
      headers: headers,
      timeout: 12000
    }
    const r = https.request(opts, (res) => {
      let raw = ''
      res.setEncoding('utf8')
      res.on('data', (c) => { raw += c })
      res.on('end', () => resolve({ statusCode: res.statusCode, raw: raw, headers: res.headers }))
    })
    r.on('timeout', () => { r.destroy(new Error('timeout')) })
    r.on('error', reject)
    if (body) r.write(body)
    r.end()
  })
}

exports.main = async (event) => {
  const path = event.path || '/'
  const method = (event.method || 'GET').toUpperCase()
  const token = event.token || ''
  const data = event.data || {}

  const headers = { 'Accept': 'application/json', 'User-Agent': 'wxcloud-proxy/1.0' }
  if (token) headers['X-Token'] = token

  let url = BASE + path
  let body = null

  if (method === 'GET') {
    const qs = Object.keys(data)
      .filter((k) => data[k] !== undefined && data[k] !== null && data[k] !== '')
      .map((k) => encodeURIComponent(k) + '=' + encodeURIComponent(data[k]))
      .join('&')
    if (qs) url += (url.indexOf('?') >= 0 ? '&' : '?') + qs
  } else {
    body = JSON.stringify(data)
    headers['Content-Type'] = 'application/json'
    headers['Content-Length'] = Buffer.byteLength(body)
  }

  try {
    const res = await httpsRequest(url, method, body, headers)
    let parsed = null
    try { parsed = JSON.parse(res.raw) } catch (e) { parsed = { ok: false, msg: '后端返回非 JSON' } }
    return { statusCode: res.statusCode, body: parsed }
  } catch (e) {
    return { statusCode: 502, body: { ok: false, msg: '代理请求失败：' + (e.message || e) } }
  }
}