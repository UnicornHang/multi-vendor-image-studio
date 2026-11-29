# 安全策略

[中文](SECURITY.md) | [English](SECURITY.en.md)

ProductFlow 是自托管项目。部署者负责保护自己的管理员密钥、模型 API key、数据库、Redis、文件存储和反向代理入口。

本仓库当前处于**业务后端架构迁移期**：后端从 Go 迁移到 Python / FastAPI。本文的描述按 Python 版后端的当前实现书写，迁移合同见 [docs/PYTHON_MIGRATION_PLAN.md](docs/PYTHON_MIGRATION_PLAN.md)。

## 支持范围

当前安全修复优先覆盖默认分支上的最新代码。项目处于早期阶段，暂不维护多个长期支持版本。

## 报告安全问题

请不要在公开 issue 中贴出真实密钥、数据库 URL、Cookie、模型 API key、私有图片或生产日志。

如果你发现安全问题，请通过私有渠道联系维护者；如果仓库托管平台支持 private vulnerability reporting，请优先使用该功能。报告中建议包含：

- 影响范围和复现步骤。
- 受影响的 commit 或版本。
- 相关配置是否使用默认值。
- 最小化的日志或截图，且不要包含真实 secret。

## 当前安全模型

Python 后端当前是**单管理员模型**：

- 登录入口是 `POST /api/auth/session`，请求体携带 `admin_key`，与 `ADMIN_ACCESS_KEY` 比较。
- 登录态写入签名 Cookie `session`；除 `/healthz` 与 FastAPI 自带的文档端点外，业务接口都要求该会话。`POST /api/auth/session` 是登录入口本身。
- 配置管理另有 `SETTINGS_ACCESS_TOKEN` 解锁态，通过 `POST /api/settings/unlock` 换取会话内的 `settings_unlocked` 标记；供应商档案的导入导出接口要求解锁态。
- `ADMIN_ACCESS_REQUIRED=false` 时，`require_admin` 依赖直接放行，`POST /api/auth/session` 也会直接标记为已登录。该开关只适合隔离的本地环境。
- `DELETION_ENABLED` 控制删除类接口是否开放，默认关闭。

多商家账号、成员角色、邮箱验证码注册与找回属 P1；认证限流、跨商家 404 隔离与操作审计属 P1–P5，当前尚未实现。

## 会话与 Cookie

- 会话中间件基于 Starlette `SessionMiddleware`，签名密钥是 `SESSION_SECRET`（要求 16 位以上），签名算法为 `itsdangerous` 的 `TimestampSigner`。
- Cookie 名固定为 `session`，`SameSite=Lax`，`HttpOnly` 由框架默认设置，`Secure` 由 `SESSION_COOKIE_SECURE` 控制（默认 `false`）。
- 生产环境必须把 `SESSION_COOKIE_SECURE` 置为 `true`，并通过 HTTPS 提供服务。
- Cookie 是签名而非加密的，客户端可读取其中内容。当前只写入 `is_authenticated` 与 `settings_unlocked` 之类的布尔标记，不要往会话里放敏感数据。
- 会话中间件使用进程内单调时间戳（`ClockStableSessionMiddleware`），系统时钟回拨不会延长已签名 Cookie 的有效期；进程重启后该保护不再连续。
- 状态变更接口依赖 Cookie 会话、`SameSite=Lax` 与 CORS 白名单组合做跨站防护，没有独立的 CSRF token。

## 供应商密钥

- 供应商档案保存在 `provider_profiles` 表，`api_key` 列是明文 `Text`，没有做信封加密。数据库文件、备份与只读副本都按凭据级数据保护。
- 档案列表接口只返回 `has_api_key` 布尔值，不回显密钥内容。
- **设置导出接口 `GET /api/settings/export` 会输出各档案的明文 `api_key`。** 该接口要求管理员会话与设置解锁态，导出文件按凭据级数据保存，不要贴进 issue、PR、文档或聊天记录。
- `SETTINGS_ACCESS_TOKEN` 必须与 `ADMIN_ACCESS_KEY` 取不同值；配置加载时会做校验，相同则启动失败。
- 供应商 API key 只放在私有环境变量或设置页中。

## 上传与媒体存储

- 上传接口只接受 `UPLOAD_ALLOWED_IMAGE_MIME_TYPES` 白名单内的类型，默认 `image/png`、`image/jpeg`、`image/webp`。
- 单文件体积上限 `UPLOAD_MAX_IMAGE_BYTES`（默认 10 MiB），像素上限 `UPLOAD_MAX_PIXELS`（默认 1600 万），参考图数量上限 `UPLOAD_MAX_REFERENCE_IMAGES`（默认 6）。
- 服务端用 Pillow 实际解码图片，确认内容可解码、真实格式在白名单内，且真实格式与请求声明的 `Content-Type` 一致；声明类型与内容不符会被拒绝。
- 存储路径必须是相对路径，`LocalStorage.resolve()` 解析后强制校验仍位于存储根目录内，绝对路径与越界路径会被拒绝，防止路径穿越。
- 落盘文件名使用 UUID，原文件名只取扩展名，不进入目录结构。
- 缩略图与预览图由 Pillow 派生，写入临时文件后再原子替换，避免读到半写文件。
- 上传目录和生成文件目录应定期备份，并按业务需要设置访问控制。

## 网络与反向代理

- `BACKEND_CORS_ORIGINS` 是逗号分隔的精确来源白名单，配合 `allow_credentials=True` 使用。生产环境只填实际浏览器来源，不要填 `*`。
- Redis 和 PostgreSQL 不应暴露到公网。当前 Redis 只承担 Dramatiq 队列 broker，业务权威状态在 PostgreSQL。
- 保留 `X-Request-ID` 请求头与响应头，便于把客户端请求与服务端日志对齐。
- Python 后端当前不读取 `TRUSTED_PROXY_CIDRS`、`METRICS_BEARER_TOKEN`、`SMTP_*`、`AUTH_RATE_LIMIT_*`、`AGENT_SERVICE_*` 等变量；`.env.example` 把这些条目标注为迁移期预留，迁移阶段落地前不生效。
- `productflow-agent-service` 声明了 Compose profile `agent`，默认不启动。启用前确认其内部令牌与后端配置一致。

## 数据库与迁移

- `DATABASE_URL`、`REDIS_URL`、`SESSION_SECRET`、`ADMIN_ACCESS_KEY` 只从环境变量读取，不接受数据库内的运行时覆盖。
- Schema 权威是 Alembic 迁移（`backend/alembic/versions/`，当前 29 个版本）；生产路径不使用 SQLAlchemy `create_all`。
- 迁移会改写表结构与约束，升级前按 [release/README.md](release/README.md) 做备份。

## 日志

- 日志按 `LOG_DIR` 落盘，`LOG_MAX_BYTES`、`LOG_BACKUP_COUNT` 控制轮转，`LOG_RETENTION_DAYS` 控制保留天数；应用启动时清理过期日志。
- 日志可能包含商品标题、提示词、供应商响应摘要与文件路径。生产环境不要把日志目录挂到公网可读位置。

## 部署者安全清单

- 修改 `ADMIN_ACCESS_KEY`、`SESSION_SECRET`、`POSTGRES_PASSWORD`，不要使用示例占位符；`SETTINGS_ACCESS_TOKEN` 另设一个独立随机值。
- 生产环境设置 `SESSION_COOKIE_SECURE=true`，并在反向代理层启用 HTTPS。
- 正确配置 `BACKEND_CORS_ORIGINS`，只允许可信来源访问后台。
- 不要提交 `.env`、`web/.env`、storage、日志、设置导出文件或数据库 dump。
- 限制数据库与存储目录的访问权限；设置导出文件按凭据处理并设置保留期限。
- 定期轮换 `ADMIN_ACCESS_KEY`、`SESSION_SECRET` 与供应商 API key。

## 已知边界

以下能力当前尚未实现，部署者需要自行在网关与运维层面补齐：

- 认证限流。登录与设置解锁接口没有速率限制，`ADMIN_ACCESS_KEY` 的比对是普通字符串比较。
- 多用户与权限模型。当前只有一把共享管理员密钥，没有账号、角色与对象级访问控制。
- 邮箱验证码注册、密码找回与登录通知（P1）。
- 审计日志与操作追踪（P1–P5）。
- 供应商密钥加密存储与轮换（P1 起规划）。
- FastAPI 自带的 `/docs`、`/redoc` 与 `/openapi.json` 默认对所有访问者开放。生产环境应在反向代理层限制这些路径，或在应用层关闭。
- 当前版本不适合直接暴露为公众多用户服务。
