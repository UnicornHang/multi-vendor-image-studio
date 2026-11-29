# ProductFlow PRD

> **迁移状态**：本文描述 2026-11-29 仓库的**当前实现**与**迁移期目标**。业务后端正在从 Go 迁回 Python：`backend/` 是 Python 3.12 / FastAPI 底座；`web/`、`agent-service/`、`contracts/`、`evals/`、`ops/`、`release/`、`scripts/` 自 Go 分支零改动采用。阶段划分见 [`PYTHON_MIGRATION_PLAN.md`](PYTHON_MIGRATION_PLAN.md)，实现事实见 [`ARCHITECTURE.md`](ARCHITECTURE.md)。本文只把已验证落地的能力写进「当前可用」；未落地项写在「目标能力」并标明落地阶段。

## 1. 产品定位

ProductFlow 是电商商品素材工作台。商家提供真实商品参考图与交付目标，工作台在可编辑、可执行、可复用的商品图片生产流程上编排生成，产出主图、卖点图、规格图、SKU 图、场景图与细节图，并按渠道要求导出交付规格。

目标产品形态是自托管的多商家 SaaS：同一站点服务多个商家，项目方也以运营服务商形态部署同一套产品。普通账号归属一个商家，平台管理员通过显式目标商家授权跨商操作。

当前仓库处于**架构迁移期**。前端 `web/`、Agent runtime `agent-service/`、机器可读合同 `contracts/` 已自 Go 分支零改动到位；业务后端 `backend/` 是 Python 底座，已具备商品主链路、连续生图会话、旧 DAG 工作流、供应商配置与画廊等切片。前端依赖的 `/api/v2`、`/api/v3`、`/api/media-library`、`/api/ops`、`/api/account` 路由由 Python 后端在 P1–P5 分阶段提供，`agent-service` 依赖的 56 条 `/api/internal/v1/*` 路由在 P4 提供。迁移期允许破坏性变更，跟随该基线可能需要重建数据库与 storage。

### 1.1 身份与作用域的当前边界

当前鉴权是**单一管理员密钥**门禁：`ADMIN_ACCESS_KEY` 比对通过后写入 `session` cookie，其余 6 个路由分组挂 `require_admin` 依赖；删除类操作另加 `require_deletion_enabled` 开关，设置页另有 `SETTINGS_ACCESS_TOKEN` 解锁门禁。仓库内没有 `users`、`merchants`、成员表，也没有邮箱注册流程。商家隔离、成员角色矩阵、额度计量与 Operator 跨商后台同属 P1/P5 范围。

`admin_access_required` 关闭时直接放行，用于本地开发。

### 1.2 目标用户

- 需要持续生产电商商品图的独立商家。
- 需要对提示词、参考图、比例、画质和交付尺寸保留人工控制的设计者。
- 希望通过对话式 Agent 完成需求澄清，同时保留可视化流程编辑能力的用户。

## 2. 当前可用能力

以下能力在 Python 后端已验证落地，并由 `backend/tests/` 覆盖。

### 2.1 登录与会话

- `POST /api/auth/session` 提交管理员密钥换取会话；`GET /api/auth/session` 查询会话状态；`DELETE /api/auth/session` 注销并清除 cookie。
- 会话 cookie 名 `session`，由 `ClockStableSessionMiddleware` 签发与校验，时间戳取单调钟，避免墙钟跳变导致会话提前失效。
- 每个响应带 `x-request-id`；请求头带 `x-request-id` 时沿用该值。

### 2.2 商品创建与资料

商品主链路覆盖 5 张表：`products`、`source_assets`、`creative_briefs`、`copy_sets`、`poster_variants`，共 11 个端点。

- `POST /api/products` 创建商品：表单提交商品名称、类目、价格、商品说明、主图与参考图，可选画布模板与模板语种；主图与参考图均走上传校验。
- `GET /api/products`、`GET /api/products/{product_id}` 读取列表与详情；列表支持状态过滤与分页。
- `POST /api/products/{product_id}/reference-images` 追加参考图；`DELETE /api/source-assets/{asset_id}` 删除参考图。
- `PATCH /api/copy-sets/{copy_set_id}` 编辑文案；`POST /api/copy-sets/{copy_set_id}/confirm` 确认文案并推进状态。
- `GET /api/products/{product_id}/history` 读取商品历史。
- `GET /api/posters/{poster_id}/download`、`GET /api/source-assets/{asset_id}/download` 下载产物与源素材，支持 `variant` 查询参数返回 `original` / `preview` / `thumbnail` 三档变体。
- `DELETE /api/products/{product_id}` 删除商品，受站点删除开关与业务限制约束。

上传校验在持久化前执行：声明 MIME 须在白名单内、字节数不超过上限、内容须可解码为图片、真实格式须在白名单内、真实格式与声明 `Content-Type` 须一致、像素数与参考图数量均不超过上限。不符合条件分别返回 415 / 413 / 400。

### 2.3 连续生图会话

连续生图覆盖 4 张表：`image_sessions`、`image_session_assets`、`image_session_rounds`、`image_session_generation_tasks`，共 13 个端点。

- `GET /api/image-sessions`、`POST /api/image-sessions` 列出与创建会话；`GET/PATCH/DELETE /api/image-sessions/{image_session_id}` 读取、改名与删除会话。
- `GET /api/image-sessions/{image_session_id}/status` 查询进度。
- `POST /api/image-sessions/{image_session_id}/reference-images` 追加上下文参考图；`DELETE /api/image-sessions/{image_session_id}/reference-images/{asset_id}` 移除参考图。
- `POST /api/image-sessions/{image_session_id}/generate` 提交一轮生成：提示词、尺寸、候选数量、分支基图、选中的参考素材与工具参数。
- `POST /api/image-sessions/{image_session_id}/generation-tasks/{task_id}/retry`、`POST /api/image-sessions/{image_session_id}/generation-tasks/{task_id}/cancel` 重试与取消任务。
- `POST /api/image-sessions/{image_session_id}/assets/{asset_id}/attach-to-product` 把候选转入商品图库；`GET /api/image-session-assets/{asset_id}/download` 下载候选。

PostgreSQL 是业务权威：durable 任务行的状态机为 `queued → running → succeeded/failed/cancelled`，另有 `attempts`、`is_retryable`、`progress_phase`、`provider_response_id`、`failure_reason`。Dramatiq 只承担投递尝试。

### 2.4 旧 DAG 工作流图

旧工作流覆盖 5 张表：`product_workflows`、`workflow_nodes`、`workflow_edges`、`workflow_runs`、`workflow_node_runs`，共 19 个端点。节点类型为 `product_context`、`reference_image`、`copy_generation`、`image_generation`。

- `GET /api/products/{product_id}/workflow`、`GET /api/products/{product_id}/workflow/status` 读取工作流与状态。
- `GET /api/workflow/canvas-templates` 列出画布模板；用户模板组可建、改、删：`POST /api/products/{product_id}/workflow/user-template-groups`、`PATCH /api/workflow/user-template-groups/{template_id}`、`DELETE /api/workflow/user-template-groups/{template_id}`。
- 节点与连线：`POST /api/products/{product_id}/workflow/nodes`、`POST /api/products/{product_id}/workflow/template-groups`、`POST /api/products/{product_id}/workflow/node-groups/duplicate`、`PATCH /api/workflow-nodes/{node_id}`、`PATCH /api/workflow-nodes/{node_id}/copy`、`POST /api/workflow-nodes/{node_id}/image`、`POST /api/workflow-nodes/{node_id}/image-source`、`POST /api/products/{product_id}/workflow/edges`、`DELETE /api/workflow-edges/{edge_id}`、`DELETE /api/workflow-nodes/{node_id}`。
- 运行：`POST /api/products/{product_id}/workflow/run` 发起运行，`POST /api/products/{product_id}/workflow/runs/{run_id}/cancel` 取消，`POST /api/products/{product_id}/workflow/runs/{run_id}/retry` 重试。

同一节点同时只有一个活动执行，由 `workflow_node_runs` 上的部分唯一索引保证。该工作流作为 schema-v3 落地前的对照实现保留。

### 2.5 供应商配置

供应商配置分两层落在数据库：档案 `provider_profiles` 与绑定 `provider_bindings`。

- 档案含名称、`provider_type`（`openai_compatible` / `google_gemini`）、`base_url`、`api_key`、能力列表、默认模型、扩展配置与启用状态。
- 绑定按用途指向档案，含模型级设置；`provider_bindings.purpose` 上有唯一索引，一个用途只绑定一个供应商。当前用途枚举为 `text` 与 `image`。
- 档案被禁用、绑定缺失或模型为空时，解析层返回明确的配置错误，不静默回落到 mock。
- 档案用 `capabilities_json` 声明能力，取值为 `text_responses`、`image_responses`、`image_images`、`image_google_gemini`。
- 已实现的 provider：`mock`（本地桩）、`openai_responses`、`openai_images`、`google_gemini_image` 四类图片 provider，以及 `mock`、`openai` 两类文本 provider。图片 provider 调用超时由 `workflow_image_generation_provider_timeout_seconds` 控制（默认 900 秒）。
- 运行时设置由 `app_settings` 键值表覆盖同名环境变量默认，数据库值优先；`ensure_provider_config_bootstrapped` 在首次启动时把旧的 `text_*` / `image_*` 环境键迁移成档案与绑定。

设置页共 13 个端点，挂在 `/api/settings`：`GET /lock-state`、`POST /unlock`、`GET /`、`GET /provider-config`、`GET /export`、`POST /import/preview`、`POST /import`、`POST /provider-profiles`、`PATCH /provider-profiles/{profile_id}`、`DELETE /provider-profiles/{profile_id}`、`PATCH /provider-bindings/{purpose}`、`GET /runtime`、`PATCH /`。

`api_key` 只按 secret 读取与写入，不回显、不导出、不进普通日志。

### 2.6 画廊与生成队列概览

- `GET /api/gallery`、`POST /api/gallery` 管理 `image_gallery_entries`；保存入口把连续生图候选收录进画廊。
- `GET /api/generation-queue` 汇总工作流与连续生图的 queued / running 占用。

### 2.7 本地帮助

`/help` 页面提供产品内帮助，其内容是 [`USER_GUIDE.md`](USER_GUIDE.md) 的投影。前端页面已到位，随前端零改动采用；它覆盖的完整操作说明以 `USER_GUIDE.md` 为准。

### 2.8 可靠性与容量

- 队列用 Dramatiq + Redis broker，当前 3 个 actor：`run_product_workflow_run`、`run_product_workflow_node_run`、`run_image_session_generation_task`。
- actor 一律 `max_retries=0`；业务失败状态由应用层写入 durable 行并持久化。
- 恢复入口 `recover_unfinished_workflow_runs` 与 `recover_unfinished_image_session_generation_tasks` 在 API 启动 lifespan 与 worker 启动路径调用；`reset_stale_running=True` 时把超阈值的 running 重置为 queued 再补发。
- 生成准入上限由 `application/admission.py` 统一执行，`generation_max_concurrent_tasks` 默认 3。
- 队列不可用时业务返回 `QUEUE_UNAVAILABLE_DETAIL`，任务行保留 queued 状态等待恢复扫描。
- 供应商报错归入 9 类：`rate_limit`、`quota`、`content_policy`、`connection`、`timeout`、`provider_5xx`、`unsupported_parameters`、`bad_request`、`unknown`，并给出 `retryable` 与 `retry_hint`（`retry_later` / `revise_input` / `check_settings`）。
- 失败原因写入前按正则过滤 API key、token、authorization、base_url、prompt、URL、临时路径与堆栈。

## 3. 目标能力

本节能力均**尚未实现**，逐条标注落地阶段。阶段口径与范围见 [`PYTHON_MIGRATION_PLAN.md`](PYTHON_MIGRATION_PLAN.md)。

### 3.1 九厂商适配层（P1）

把仓库 `legacy/vue-node/` 中的 JS 适配层移植为 Python：`infrastructure/image/vendor/` 提供 9 厂商 / 10 模式 / 21 模型，厂商为 MiniMax、OpenAI、豆包（Ark）、SiliconFlow、智谱、通义万相、Stability、Gemini 与 custom。模式级能力（比例、清晰度档位、画质、种子、负向模式、响应格式）沿用既有下标约定，模型级能力覆盖落库为独立的模型能力表，取代当前写在档案 JSON 里的做法。

### 3.2 `/v1` 开放 API（P1）

四个端点：`POST /v1/images/generations`（OpenAI 兼容生图）、`GET /v1/models`（跨厂商模型注册表与能力矩阵）、`GET /v1/providers`（渠道列表，不含密钥）、`GET /v1/usage`（用量统计）。鉴权使用 `api_keys` 表的第三种身份，`/v1/*` 不与浏览器 Cookie 会话混用，错误信封与内部 `{"detail":"..."}` 分离。

### 3.3 商家与成员多租户（P1）

`merchants`、`users`、`merchant_members` 三张表加角色矩阵（`owner` / `admin` / `operator` / `viewer`）。作用域解析从成员表取当前用户可访问的商家集合；跨商访问一律返回 404，防枚举。

### 3.4 邮箱注册与密码恢复（P1）

`registration_challenges`、`password_recovery_challenges`、`auth_sessions` 三张表加真实 SMTP/IMAP 收发验证的六位验证码流程、认证限流、会话列表与吊销。注册事务创建普通账号、该账号自有的商家与试用额度。

### 3.5 额度计量（P5）

5 张额度表（`merchant_quota_accounts`、`merchant_quota_holds`、`merchant_quota_events`、`quota_price_versions`、`quota_price_entries`）加 4 个扣减点（图运行、连续生图、局部修、Agent）。计费单位为内部单位，只做配额计量，不接真实支付与结算。

### 3.6 schema-v3 画布（P2，图节点与连线；P3，配方）

`workflow_graph_*` 11 张表加 `workflow_operation_groups`。Node Catalog 拥有 6 种节点类型、5 个端口角色、`accepts` 矩阵、`config_fields` 与 `document_actions`；12 个 Graph Command 操作与 `ParseChangeSet` 提供 apply / invert / revision / stale rebase / undo / redo；运行作用域覆盖 graph / node / to_node / selection，带 lease 与生成准入。配方（整图 / 分组 / 选区保存与应用）落在 P3。

### 3.7 全局素材库（P3）

三层素材模型（`MediaObject`、`ProductImageAsset`、`MediaLibraryAsset`）加全局素材库 9 张表，支持文件夹、标签、归档恢复、来源快照与整理 Draft。

### 3.8 交付模板（P3）

`DeliverySpec` 与 `delivery_rendition_jobs`、`delivery_adoption_versions`、`delivery_adoption_slots`。预设目录为 5 个渠道档位：淘宝/天猫首屏 3:4（1200×1600）、京东主图 1:1（1200×1200）、Amazon 主图 1:1（1200×1200）、详情竖图 3:4（1200×1600）、场景横图 4:3（1600×1200）。交付是确定性渲染，不触发新的图片模型调用，也不替换已生成的源图。

### 3.9 对话式 Agent（P4）

`agent-service` 的 Node 22 + Pi SDK runtime 保持零改动，Python 侧补齐 56 条 `/api/internal/v1/*` 路由、12 张 agent 表、Turn 投影、journal、执行租约、checkpoint 与副作用对账，并提供 Agent Turn SSE 与分页补洞。

### 3.10 局部修（P3）

`local_image_edit_tasks` 4 张表加 mask 几何、provider 对账与采纳。编辑结果保留来源，失败不替换节点当前结果。

### 3.11 视觉方案与品牌（P3）

`visual_systems`、`visual_system_versions`、`product_visual_selections`、`brands` 四张表加版本继承解析。继承优先级为本商品显式覆盖、选定视觉方案版本、品牌版本、产品默认值。

## 4. 当前页面

前端页面已到位（自 Go 分支零改动采用），但部分页面依赖的路由由 Python 后端在 P1–P5 提供。下表「当前」列说明页面在当前后端下的可用状态。

| 页面 | 说明 | 当前 |
|---|---|---|
| `/login` | 管理员密钥登录 | 可用 |
| `/home` | 登录后的功能导航 | 可用 |
| `/products` | 商品列表与筛选 | 可用 |
| `/products/new` | 商品创建表单 | 可用 |
| `/products/:productId` | 商品工作台（画布、运行记录、图库） | 迁移中，工作台画布不可用 |
| `/image-chat` | 连续生图会话 | 可用 |
| `/media-library` | 全局素材库 | 迁移中，不可用 |
| `/settings` | 供应商档案与运行时设置 | 可用 |
| `/help` | 产品内帮助 | 可用 |
| `/account` | 本人账户 | 迁移中，不可用 |
| `/password-recovery` | 公开邮箱恢复 | 迁移中，不可用 |
| `/ops` | 管理员商家目录 | 迁移中，不可用 |
| `/ops/merchants/:merchantId` | 管理员商家商品、任务与额度 | 迁移中，不可用 |
| `/ops/merchants/:merchantId/products/:productId` | 管理员商品资料与授权媒体 | 迁移中，不可用 |
| `/products/new/agent` | 重定向到 `/products/new` | 可用 |

## 5. 产品合同

以下合同在当前实现中成立：

- PostgreSQL 是业务状态权威。Redis 与 Dramatiq 只承担投递尝试，业务终态不依赖 broker。
- 业务行与队列作业同事务：受理业务时在同一个数据库事务里写业务行与投递意图，事务提交后才允许消息出队。
- 无法证明结果的外部调用保持 `unknown`，不重试、不猜测成功。
- 供应商档案与绑定是供应商配置的唯一入口；解析失败返回明确错误，不静默回落 mock。
- 上传内容在持久化前完成类型、体积、可解码性、真实格式与像素校验；下载按资产定位存储路径，不接受任意文件路径。
- 失败原因写入前完成敏感信息脱敏。
- 幂等键固定在受理时，重试与恢复不改归属。
- 队列投递失败时任务行保留 `queued`，由恢复扫描补发。

以下合同属于目标态，随对应阶段落地：

- 用户确认的结构化事实高于未确认输入，未确认输入高于 Agent 图片观察。
- 交付采用快照持久化后，重跑不改变历史采用；普通未采用结果不被自动删除。
- Agent 对话可随时关闭；关闭或从未打开时，画布的添加、连线、检查、运行、撤销与配方保持可用。
- 工作流复用只来自用户主动保存的配方。

## 6. 非目标

- 不做真实支付与结算。计费只做内部单位的配额计量。
- 不做自动上架与投放，不向电商平台或广告平台自动发布。
- 不做视频生成，不做虚拟试穿专用链。
- 不做 Kubernetes / Helm 编排，不做多地域部署；首版交付形态是单主机 Compose。
- 不为已退役的运行时模型保留长期兼容读取器、双序列化或 409 兼容桩。
- 不在 Agent 上下文中一次性加载整个商品图库。
- 不自动判定并删除用户不满意的生成图。

## 7. 成功标准

按迁移阶段给可验收口径。每一阶段独立可交付、可验收。

| 阶段 | 验收口径 |
|---|---|
| P0 仓库合并与骨架 | `docker compose up` 起 PostgreSQL、Redis、Python API 与 Web，`/healthz` 返回 200；`pnpm --dir web test:run` 与 `just web-build` 通过；`justfile` 与 `docker-compose*.yml` 切到 Python 命令段；`go/` 目录移除 |
| P1 适配层 + 开放 API + 多租户 | pytest 全绿；`/v1/images/generations` 用真实厂商密钥打通 3 家以上；21 个模型的能力矩阵与 JS 版逐字段一致；两个商家互相看不到对方数据（跨商 404）；`/v1` 扣减商家额度并写 `merchant_quota_events`；邮箱注册在真实浏览器与真实 SMTP/IMAP 下跑通 |
| P2 schema-v3 图引擎 | Go 侧 `internal/graph` 的行为测试逐条翻译为 pytest 并通过（apply / invert / rebase / lease / recovery / 编译上下文）；前端画布零改动可用 |
| P3 素材三层 + 图库 + 配方 + 交付 + 局部修 + 视觉与品牌 | 前端 `/media-library` 与 `/products/:productId` 的交付页、配方页零改动可用；交付采用快照不因重跑而改变；局部修失败不替换节点当前结果 |
| P4 图片会话对齐 + Agent 接入 | `agent-service` 原样启动即连上 Python 后端，56 条内部路由 1:1 对齐；`just agent-evals-live`（L1）通过；连续生图会话 SSE 与前端可用 |
| P5 额度 + Operator + 评测 + release | 4 个扣减点全部记账并可对账；`/api/ops/*` 13 条与 `operator_product_actions` 可用；L0–L6 评测接回；`just release-dry-run` 与 `release-upgrade` 演练通过 |
| P6 1:1 对齐验收 | Python 路由注册表与 `contracts/http-routes.json` 的 241 条加 `/v1` 4 条的 drift 回归通过；逐能力对照表逐项打勾；容量与故障恢复证据齐备 |

贯穿各阶段的共同口径：

- 当前代码与文档只描述一套在线合同。
- 研发基线仍可能破坏性更新；首个稳定版后的经营数据升级按 `release/README.md` 合同执行。
- 已接线能力与未接线能力在文档中可区分，页面不可用时给出明确原因与落地阶段。
