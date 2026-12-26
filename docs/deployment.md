# 通过认证网关接入看板

个人电脑独立运行只需 [快速开始](../README.md)。以下示例适用于同机反向代理、单用户部署。多个人共用一个进程会共享同一份 Cookie 和课程缓存。

## 应用配置

在 `config/settings.json` 写入本机部署参数。示例地址请替换为实际域名。

```json
{
  "mode": "proxy",
  "port": 18100,
  "open_browser": false,
  "home_url": "https://example.org/",
  "browser_url": "https://example.org/apps/chaoxing/",
  "proxy_header": "X-Chaoxing-Proxy-Token"
}
```

1. 在本机安全生成 32 字节随机值，例如使用 Python 的 `secrets.token_hex(32)`，将同一个值以 64 位小写十六进制保存至应用的 `data/chaoxing-proxy-token` 及网关的私有配置。仅授权必要的服务账号读取。不要使用示例密码或将密钥提交到仓库。
2. 网关必须先完成身份认证，在转发前覆盖客户端传入的代理凭据。保护页面、静态资源和所有 API。公网入口需使用 HTTPS。代理令牌不能代替用户登录。
3. 应用始终监听本机。配置缺失但已存在代理凭据时程序拒绝启动。若要改回独立使用，先停掉网络转发，再将凭据安全移出数据目录并切换模式。
4. 升级或搬迁时同时恢复运行配置和对应的代理凭据。改端口时同步修改网关 upstream 及启动管理器的登记端口。

## Nginx 示例

以下片段放入已配置 HTTPS 的 server，假设 Nginx 直接终止 TLS。密码文件和代理头文件需要预先创建，放在 Web 根目录之外。

```nginx
location = /apps/chaoxing {
    return 308 /apps/chaoxing/;
}
location ^~ /apps/chaoxing/ {
    auth_basic "Dashboard";
    auth_basic_user_file /etc/nginx/private/dashboard.htpasswd;
    include /etc/nginx/private/dashboard-token.conf;
    proxy_set_header Host $http_host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header Authorization "";
    proxy_intercept_errors off;
    proxy_pass http://127.0.0.1:18100/;
}
```

私有 include 文件中应使用 `proxy_set_header X-Chaoxing-Proxy-Token <实际令牌>;`，头名与应用配置一致。若 TLS 在前置隧道终止，仅从已核验的可信上游取得外部协议。保留路径末尾斜杠，使相对资源地址和 API 正确解析。不要缓存需登录的响应。

## 验收

- 上线前检查网关配置语法。未登录访问页面和 API 应要求认证，直接向应用端口发送写请求应返回 403。
- 登录后确认页面样式和脚本正常，设置能保存凭据，刷新能显示进度。若出现 403，请核对外部协议、Host 和代理头。
- 应用直连端口可读缓存，任何拥有本机访问权限的程序都可能读取数据。不要经其他入口转发此端口。
- 随附启动脚本适合个人使用。生产部署请选择受管理的 WSGI 服务并保持单个应用进程，后台刷新锁和任务状态保存在进程内。
