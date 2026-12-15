# 校园集市 · 免备案反向代理网关（微信云托管）
# 后端仍跑在 Altare，这里只做一个转发壳：小程序请求打到云托管默认域名（腾讯云已备案），
# 由它转发到 https://campus-market-v2.go.altare.global
FROM nginx:alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80