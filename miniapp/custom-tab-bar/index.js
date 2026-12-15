Component({
  data: {
    selected: 0,
    list: [
      { text: '首页', icon: '首', path: '/pages/index/index', tab: true },
      { text: '拓展功能', icon: '拓', path: '/pages/third/third', tab: true },
      { text: '校园周边', icon: '周', path: '/pages/shops/shops', tab: true },
      { text: '发布', icon: '发', path: '/pages/publish/publish', tab: false, main: true },
      { text: '信息', icon: '信', path: '/pages/msg/msg', tab: true },
      { text: '我的', icon: '我', path: '/pages/me/me', tab: true }
    ]
  },
  methods: {
    setSelected(i) { if (this.data.selected !== i) this.setData({ selected: i }) },
    tap(e) {
      const i = Number(e.currentTarget.dataset.i)
      const it = this.data.list[i]
      if (!it) return
      this.setData({ selected: i })
      if (it.tab) wx.switchTab({ url: it.path })
      else wx.navigateTo({ url: it.path })
    }
  }
})