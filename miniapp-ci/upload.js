// 一键上传小程序（体验版）
// 用法：
//   npm i miniprogram-ci
//   node upload.js <APPID> <私钥文件绝对路径> [版本号] [描述]
// 私钥获取：mp.weixin.qq.com → 开发 → 开发管理 → 开发设置 → 小程序代码上传 → 生成密钥
const ci = require('miniprogram-ci')
const path = require('path')

const [, , appid, keyPath, version = '1.0.0', desc = '校园集市 首版'] = process.argv
if (!appid || !keyPath) {
  console.error('用法: node upload.js <APPID> <private.xxxx.key 路径> [版本号] [描述]')
  process.exit(1)
}

;(async () => {
  const project = new ci.Project({
    appid,
    type: 'miniProgram',
    projectPath: path.resolve(__dirname, '../miniapp'),
    privateKeyPath: path.resolve(keyPath),
    ignores: ['node_modules/**/*']
  })

  const uploadResult = await ci.upload({
    project,
    version,
    desc,
    setting: {
      es6: true,
      es7: true,
      minify: true,
      autoPrefixWXSS: true,
      // 首次联调可放开域名校验；正式版请务必关闭并在后台配置合法域名
      urlCheck: false
    },
    onProgressUpdate: (t) => console.log('[upload]', t)
  })

  console.log('上传完成:', uploadResult)
  console.log('下一步：mp.weixin.qq.com → 版本管理 → 开发版本 → 选为体验版 / 提交审核')
})().catch((e) => {
  console.error('上传失败:', e.message || e)
  process.exit(1)
})