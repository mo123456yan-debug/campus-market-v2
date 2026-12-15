// 页面行为：把用户字号偏好同步到根节点 class，控制全局字号缩放
const font = require('./font.js')
module.exports = Behavior({
  data: { fsLevel: 'm', fsLevels: font.LEVELS },
  lifetimes: {
    attached() { this.setData({ fsLevel: font.get() }) }
  },
  pageLifetimes: {
    show() {
      const k = font.get()
      if (k !== this.data.fsLevel) this.setData({ fsLevel: k })
    }
  }
})
