// 字号偏好：全局存储，所有页面通过 --fs 变量缩放
const KEY = 'fs_level'
const LEVELS = [
  { k: 's', name: '小', scale: 0.9 },
  { k: 'm', name: '标准', scale: 1 },
  { k: 'l', name: '大', scale: 1.15 },
  { k: 'xl', name: '特大', scale: 1.32 }
]
function get() {
  const v = wx.getStorageSync(KEY)
  return LEVELS.some(x => x.k === v) ? v : 'm'
}
function set(k) { wx.setStorageSync(KEY, k) }
module.exports = { LEVELS, get, set }
