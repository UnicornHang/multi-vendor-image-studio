# Session 合同

## 当前实现（Python 后端）

- Cookie 名为 `session`，由 Starlette `SessionMiddleware` 的 `itsdangerous` 签名器签发；`HttpOnly`、`SameSite=Lax`、路径 `/`。`SESSION_COOKIE_SECURE` 控制 Secure，`SESSION_SECRET` 仅来自环境变量。
- 会话内容只保存 `is_authenticated` 布尔位。`ADMIN_ACCESS_KEY` 是共享管理员密钥，登录时 `POST /api/auth/session` 提交 `{"admin_key": "..."}`，比对成功即置位。
- `GET /api/auth/session` 返回 `authenticated` 与 `access_required`。`DELETE /api/auth/session` 清除会话与 Cookie。
- `ADMIN_ACCESS_REQUIRED=false` 时不校验密钥，所有路由开放。该开关只用于本地开发。
- 设置页另需 `SETTINGS_ACCESS_TOKEN` 解锁；该值必须与 `ADMIN_ACCESS_KEY` 不同。
- 响应带 `x-request-id`，请求已带该头时回显。

## 目标态（迁移 P1 落地）

目标态以账号为中心，取代共享密钥：

- Cookie 引用 PostgreSQL `auth_sessions` 表中的会话行。每次请求核对会话未过期、未撤销、账号未停用。
- 公开邮箱注册使用 `POST /api/auth/registration-code` 与 `POST /api/auth/register`，经 SMTP 验证码创建普通账号、自有商家与试用额度。
- 登录使用 `POST /api/auth/session`，body 为 `{ "email": "...", "password": "..." }`。
- `GET /api/auth/session` 返回 `authenticated`、`access_required`、`needs_bootstrap`、`registration_available`；已认证时返回 `user:{id,email,display_name,is_operator}` 与 `merchant:{id,name,status}|null`。
- 普通账号通过商家成员关系访问自有商家；跨商家根对象统一返回 404。管理员通过 `/api/ops/merchants/{merchant_id}/products` 显式管理目标商家商品。
- 浏览器写请求校验配置允许的 Origin/Referer；登录、初始化和验证码入口各自限流。

目标态落地前，`contracts/http-routes.json` 中 `/api/account/*`、`/api/ops/*`、`/api/internal/*` 等路由在 Python 侧尚未提供。

公开错误不得暴露 secret、provider body、文件系统路径或 traceback。
