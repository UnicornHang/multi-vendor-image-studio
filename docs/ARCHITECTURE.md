# ProductFlow Architecture

> **迁移状态**：本文描述 2026-11-29 仓库的**当前实现**。业务后端正在从 Go 迁回 Python：`backend/` 是 Python 3.12 / FastAPI 底座；`web/`、`agent-service/`、`contracts/`、`evals/`、`ops/`、`release/`、`scripts/` 自 Go 分支零改动采用。目标态与 P0–P6 分阶段路线见 [`PYTHON_MIGRATION_PLAN.md`](PYTHON_MIGRATION_PLAN.md)。本文只写已验证落地的实现；未落地项集中在 §5 迁移状态表标注阶段，不在正文里当作现有能力描述。

## 1. 系统边界

### 1.1 运行单元

系统由七个运行单元组成：

| 单元 | 技术 | 进程 / 端口 | 职责 | 当前状态 |
|---|---|---|---|---|
| Web | React 19 + Vite 7 + TypeScript + TanStack Query + React Flow + Tailwind v4 | Vite dev server，`WEB_PORT` 默认 29283（preview 29281） | 浏览器 SPA | 已到位（自 Go 分支零改动采用，73,974 行） |
| Python API | FastAPI 0.115 + Uvicorn | `uvicorn productflow_backend.main:app`，`APP_PORT` 默认 29280 | 业务 HTTP，62 个业务端点 + `/healthz` | 已具备 |
| Python worker | Dramatiq 1.18 + Redis broker | `dramatiq productflow_backend.workers`，无监听端口 | 执行 3 个 actor：商品工作流调度、商品工作流节点、连续生图任务 | 已具备 |
| Python dispatcher | Python 独立进程 | 无监听端口 | 业务恢复扫描（目标 5 个域） | 目标态 P5；当前恢复入口挂在 API 启动 lifespan 与 worker 启动路径，独立常驻进程随恢复域扩展落地 |
| Node agent-service | Node.js 22 + Pi SDK | `AGENT_LISTEN_ADDRESS` 默认 `127.0.0.1:29284` | 对话式 Agent runtime | 已到位（零改动采用）；Python 后端尚未提供 `/api/internal/v1/*` 路由，agent-service 暂无可对接的后端 |
| PostgreSQL | PostgreSQL 16 | 5432（Compose 宿主口 15432） | 业务权威状态；Alembic schema 权威 | 已具备，19 张表 / 29 个迁移 |
| Redis + 本地 storage | Redis 7 / 本地磁盘 | 6379（Compose 宿主口 16379） | 队列 broker；媒体字节 | 已具备 |

浏览器只访问 Web 与 Python API。Redis 只承担 Dramatiq 投递，业务终态始终落在 PostgreSQL。`web/` 的 Vite 代理把 `/api` 转发到 `VITE_DEV_PROXY_TARGET`（默认 `http://127.0.0.1:29282`）。

### 1.2 「全部 Python」的三处硬边界

「全部 Python」指**业务后端全 Python**。三处例外是硬约束：

1. **前端是 React/TypeScript**（上游两版都是 React，Python 没有前端等价物）。
2. **Agent runtime 是 Node**（Pi SDK `@earendil-works/pi-coding-agent` 只有 Node 版，Python 侧无等价物）。
3. **交付渲染的 WebP 编码走 CGO**（上游用 CGO 编 libwebp；Python 侧用 Pillow 的 webp 能力，通过 `PIL.features.check("webp")` 探测后决定扩展名，能力缺失时退回其它格式）。

### 1.3 权威边界

- PostgreSQL 是业务状态的权威来源：商品、素材、连续生图会话、旧 DAG 工作流、供应商配置、画廊条目、durable 任务行。
- Redis / Dramatiq 只是投递尝试。信封丢失或 worker 崩溃后，恢复流程依据 PostgreSQL 里的 durable 行重建投递，业务终态不依赖 broker。
- `agent-service` 的 Pi session 文件是模型 loop 的私有 WAL，不是业务权威，也不证明后台恢复、副作用对账或多实例抢占。
- 本地磁盘是媒体字节的权威位置；数据库只保存相对路径、MIME、字节数等元数据。
- 机器可读合同在 [`../contracts/`](../contracts/)：`http-routes.json`（241 条路由的 2026-08-29 历史封印快照，Go 版对照尺）、`errors.md`、`sse.md`、`queue.md`、`session.md`。封印快照默认不重生。

### 1.4 与语言无关、继续生效的设计要点

以下设计在 Go 版与 Python 版同样成立，迁移期间照旧执行：

- **业务行与队列作业同事务**：受理业务时在同一个数据库事务里写业务行与投递意图，事务提交后才允许消息出队。
- **unknown 语义**：无法证明结果的外部调用保持 `unknown`，不重试、不猜测成功。已被应用层消费、终态已持久化的作业不再由队列重投。
- **供应商副作用对账**：供应商侧已发生、但本地无法证明结果的调用进入对账流程，由对账逻辑决定是否重放；重放需要幂等键。
- **契约封印**：`contracts/` 是唯一事实源，路由注册表相对封印快照的偏差必须在显式白名单内，drift 回归进 CI。
- **看板纪律**：内部任务在 [`audits/tasks/`](audits/tasks/) 看板登记，任务文件是状态与交付合同的权威。

## 2. 后端分层

### 2.1 四层职责与依赖方向

`backend/src/productflow_backend/` 采用 ports & adapters 风格的四层：

| 层 | 职责 | 允许的依赖 |
|---|---|---|
| `domain/` | 纯业务：枚举、错误类型、工作流规则、durable 生成任务合同 | 只依赖 `domain/` 自身。当前 `domain/` 的全部 import 只有 `domain.enums` 与 `domain.errors`，不含 SQLAlchemy 或任何框架 |
| `application/` | 用例编排：事务边界、状态迁移、队列投递、生成准入 | 依赖 `domain/` 与 `infrastructure/`（当前实现直连会话工厂与 provider 工厂，未做协议注入抽象） |
| `infrastructure/` | 外部系统：数据库、图片 provider、文本 provider、本地存储、海报渲染、队列、供应商档案解析、日志 | 依赖 `domain/`、`application/` 之外的第三方库 |
| `presentation/` | HTTP 边界：路由、Pydantic DTO、鉴权依赖、异常映射、会话中间件、上传校验、图片变体 | 依赖 `application/`、`domain/`、`infrastructure/` |

实际 import 方向：`presentation/` → `application/` → {`domain/`, `infrastructure/`}；`domain/` 是叶子。`domain/durable_generation_tasks.py` 定义 `DurableGenerationTaskContract`，把「业务行状态 ↔ actor 名 ↔ 恢复入口」写成可断言的合同，`workers.py` 在导入期用 `assert_actor_uses_durable_generation_contract` 校验 actor 的 `max_retries=0`，防止 actor 绕过应用层的持久化失败状态。

`infrastructure/` 子包：

| 子包 | 内容 |
|---|---|
| `db/` | SQLAlchemy 2.0 声明式模型、会话工厂 |
| `image/` | 4 个图片 provider（mock / openai_responses / openai_images / google_gemini）、chat service、factory |
| `text/` | 2 个文本 provider（mock / openai）、factory |
| `storage/` | 本地磁盘存储，`original` / `preview` / `thumbnail` 三档图片变体 |
| `poster/` | 海报渲染（当前输出 PNG） |
| `queue/` | Dramatiq broker 封装、投递函数、两域恢复扫描 |
| `provider_config.py` | 供应商档案 / 绑定解析、运行时设置覆盖、bootstrap 迁移 |
| `prompts.py` | 内置提示词模板 |
| `logging.py` | 日志配置、request_id / 作业 id 上下文、滚动文件清理 |

### 2.2 路由清单

8 个路由分组，62 个业务端点 + 1 个内联健康检查：

| # | 路由分组 | 模块 | 前缀 | 端点数 |
|---|---|---|---|---|
| 1 | 健康检查 | `presentation/api.py` 内联 | `/healthz` | 1 |
| 2 | 认证会话 | `presentation/routes/auth.py` | `/api/auth` | 3 |
| 3 | 生成队列概览 | `presentation/routes/generation_queue.py` | `/api/generation-queue` | 1 |
| 4 | 画廊 | `presentation/routes/gallery.py` | `/api/gallery` | 2 |
| 5 | 商品与素材 | `presentation/routes/products.py` | `/api` | 11 |
| 6 | 商品工作流（旧 DAG） | `presentation/routes/product_workflows.py` | `/api` | 19 |
| 7 | 连续生图会话 | `presentation/routes/image_sessions.py` | `/api` | 13 |
| 8 | 设置与供应商 | `presentation/routes/settings.py` | `/api/settings` | 13 |

端点明细：

- **认证会话**：`POST /api/auth/session`、`GET /api/auth/session`、`DELETE /api/auth/session`。当前只有单一 `admin_access_key` 门禁与 `session` cookie，没有用户 / 商家 / 成员模型。
- **生成队列概览**：`GET /api/generation-queue`，汇总工作流与连续生图的 queued / running 占用。
- **画廊**：`GET /api/gallery`、`POST /api/gallery`，管理 `image_gallery_entries`。
- **商品与素材**：`POST /api/products`、`GET /api/products`、`GET /api/products/{product_id}`、`DELETE /api/products/{product_id}`、`POST /api/products/{product_id}/reference-images`、`PATCH /api/copy-sets/{copy_set_id}`、`POST /api/copy-sets/{copy_set_id}/confirm`、`GET /api/posters/{poster_id}/download`、`GET /api/source-assets/{asset_id}/download`、`DELETE /api/source-assets/{asset_id}`、`GET /api/products/{product_id}/history`。
- **商品工作流**：`GET /api/products/{product_id}/workflow`、`GET /api/products/{product_id}/workflow/status`、`GET /api/workflow/canvas-templates`、`POST /api/products/{product_id}/workflow/user-template-groups`、`PATCH /api/workflow/user-template-groups/{template_id}`、`DELETE /api/workflow/user-template-groups/{template_id}`、`POST /api/products/{product_id}/workflow/nodes`、`POST /api/products/{product_id}/workflow/template-groups`、`POST /api/products/{product_id}/workflow/node-groups/duplicate`、`PATCH /api/workflow-nodes/{node_id}`、`PATCH /api/workflow-nodes/{node_id}/copy`、`POST /api/workflow-nodes/{node_id}/image`、`POST /api/workflow-nodes/{node_id}/image-source`、`POST /api/products/{product_id}/workflow/edges`、`DELETE /api/workflow-edges/{edge_id}`、`DELETE /api/workflow-nodes/{node_id}`、`POST /api/products/{product_id}/workflow/run`、`POST /api/products/{product_id}/workflow/runs/{run_id}/cancel`、`POST /api/products/{product_id}/workflow/runs/{run_id}/retry`。
- **连续生图会话**：`GET/POST /api/image-sessions`、`GET/PATCH/DELETE /api/image-sessions/{image_session_id}`、`GET /api/image-sessions/{image_session_id}/status`、`POST /api/image-sessions/{image_session_id}/reference-images`、`DELETE /api/image-sessions/{image_session_id}/reference-images/{asset_id}`、`POST /api/image-sessions/{image_session_id}/generate`、`POST /api/image-sessions/{image_session_id}/generation-tasks/{task_id}/retry`、`POST /api/image-sessions/{image_session_id}/generation-tasks/{task_id}/cancel`、`POST /api/image-sessions/{image_session_id}/assets/{asset_id}/attach-to-product`、`GET /api/image-session-assets/{asset_id}/download`。
- **设置与供应商**：`GET /api/settings/lock-state`、`POST /api/settings/unlock`、`GET /api/settings`、`GET /api/settings/provider-config`、`GET /api/settings/export`、`POST /api/settings/import/preview`、`POST /api/settings/import`、`POST /api/settings/provider-profiles`、`PATCH /api/settings/provider-profiles/{profile_id}`、`DELETE /api/settings/provider-profiles/{profile_id}`、`PATCH /api/settings/provider-bindings/{purpose}`、`GET /api/settings/runtime`、`PATCH /api/settings`。

鉴权：除认证路由外，其余 6 个路由分组都挂 `require_admin` 依赖；`require_admin` 读 `admin_access_required` 开关与 `session` 里的 `is_authenticated` 标记。删除类操作另加 `require_deletion_enabled` 开关。商家级作用域、成员角色与跨商 404 属于 P1/P5 范围，当前未实现。

前端 `web/` 依赖的 `/api/v2`、`/api/v3`、`/api/media-library`、`/api/ops`、`/api/account` 路由在 Python 后端尚未提供，逐条补齐见 §5。

### 2.3 表清单

19 张表，按域分组：

| 域 | 表 |
|---|---|
| 运行时配置 | `app_settings` |
| 供应商 | `provider_profiles`、`provider_bindings` |
| 画布模板 | `user_canvas_templates` |
| 商品与素材 | `products`、`source_assets`、`creative_briefs`、`copy_sets`、`poster_variants` |
| 旧 DAG 工作流 | `product_workflows`、`workflow_nodes`、`workflow_edges`、`workflow_runs`、`workflow_node_runs` |
| 连续生图会话 | `image_sessions`、`image_session_assets`、`image_session_rounds`、`image_session_generation_tasks` |
| 画廊 | `image_gallery_entries` |

要点：

- `workflow_node_runs` 上有部分唯一索引 `uq_workflow_node_runs_one_active_per_node`（`node_id` 上 `status IN ('queued','running')`），保证同一节点同时只有一个活动执行。
- `workflow_runs` 保存 `status`、`failure_reason`、`is_retryable`、`progress_metadata`；`workflow_node_runs` 保存节点级 `output_json`、`failure_reason`、`copy_set_id`、`poster_variant_id`。
- `image_session_generation_tasks` 是 durable 任务行：状态机 `queued → running → succeeded/failed/cancelled`，另有 `attempts`、`is_retryable`、`progress_phase`、`progress_updated_at`、`provider_response_id`、`failure_reason`。这张表是连续生图的业务权威。
- `provider_bindings.purpose` 上有唯一索引 `uq_provider_bindings_purpose`，一个用途只绑定一个供应商。

### 2.4 队列与恢复语义

Python 侧用 Dramatiq + Redis broker。上游用 PostgreSQL 原生队列。这是与上游唯一的**机制性偏离**：语义等价，机制不同；差异需要写进 ADR（`docs/adr/` 只作历史档案，不再新增）。

- **投递**：`infrastructure/queue.py` 提供 `enqueue_workflow_run` / `enqueue_workflow_node_run` / `enqueue_image_session_generation_task` 及对应的延迟投递版本。
- **actor 清单**（当前 3 个）：`run_product_workflow_run`（工作流调度器：发现 ready 节点并派发独立节点任务）、`run_product_workflow_node_run`（执行单个 `WorkflowNodeRun`，完成后唤醒调度器）、`run_image_session_generation_task`（执行连续生图任务）。目标态对齐封印的 5 个 actor 名：`run_workflow_graph_run`、`run_image_session_generation_task`、`run_delivery_rendition_job`、`run_local_image_edit_task`、`run_agent_turn_sync`。
- **重试归属**：actor 一律 `max_retries=0`。业务失败状态由应用层写入 durable 行并持久化，队列层不做业务重试。
- **恢复**：`recover_unfinished_workflow_runs` 与 `recover_unfinished_image_session_generation_tasks` 把数据库里仍处于活动状态的运行补回队列；`reset_stale_running=True` 时把超过阈值的 running 重置为 queued 再补发。API 启动 lifespan 与 worker 启动路径都调用这两个入口。
- **容量**：`generation_max_concurrent_tasks`（默认 3）是全库生成准入上限，由 `application/admission.py` 统一执行；HTTP 受理只写 queued，不占用容量。
- **投递失败**：队列不可用时业务返回 `QUEUE_UNAVAILABLE_DETAIL`（`任务队列暂不可用，请稍后重试`），任务行保留 queued 状态等待恢复扫描。
- **失败分类**：`application/image_generation_failures.py` 把供应商报错归入 9 类（`rate_limit`、`quota`、`content_policy`、`connection`、`timeout`、`provider_5xx`、`unsupported_parameters`、`bad_request`、`unknown`），给出 `retryable` 与 `retry_hint`（`retry_later` / `revise_input` / `check_settings`）。
- **敏感信息脱敏**：失败原因写入前按正则过滤 API key、token、authorization、base_url、prompt、URL、临时路径与堆栈。

### 2.5 schema 权威

Alembic 是唯一 schema 权威，29 个迁移（`20260421_0001_initial` → `20260627_0029_drop_image_session_product_scope`），单一 head。`backend/alembic.ini` 指向 `alembic/versions/`。

- 生产路径不使用 SQLAlchemy `create_all`；表结构只由迁移产生。
- 迁移中用 `op.execute()` 落 CHECK / PostgreSQL enum / 部分唯一索引 / FK 约束层。
- 后续按阶段生成增量迁移，每个阶段一个 head，不逐条翻译 Go 的历史迁移。

## 3. 前端结构

`web/src/App.tsx` 注册当前页面（全部走 `react-router-dom` v7，页面组件 `lazy` 加载）：

- `/login` — 登录
- `/password-recovery` — 公开邮箱恢复
- `/account` — 本人账户
- `/home` — 首页
- `/products` — 商品列表
- `/products/new` — 商品创建（Agent-first）
- `/products/new/agent` — 重定向到 `/products/new`
- `/products/:productId` — 商品工作台
- `/image-chat` — 连续生图会话
- `/media-library` — 全局素材库
- `/ops` — 管理员商家目录
- `/ops/merchants/:merchantId` — 管理员商家商品、任务、额度与操作记录
- `/ops/merchants/:merchantId/products/:productId` — 管理员商品资料与授权媒体
- `/settings` — 设置与供应商档案
- `/help` — 帮助

目录：

| 目录 | 内容 |
|---|---|
| `web/src/pages/` | 页面级组件；`workbench/` 承载商品工作台 |
| `web/src/pages/workbench/agent/` | 页面编排、对话、SSE 事件、问题确认、图提案确认、Goal 托管环 |
| `web/src/pages/workbench/canvas/` | 图画布、节点详情、运行、配方、交付图面板 |
| `web/src/pages/workbench/chrome/` | 画布 chrome、节点卡片、侧栏、快捷键、图片 Explorer |
| `web/src/pages/workbench/local-edit/` | 局部修交互 |
| `web/src/pages/image-chat/` | 连续生图会话页与分支逻辑 |
| `web/src/pages/product-create/` | 商品创建表单 |
| `web/src/pages/ops/` | 管理员跨商页面 |
| `web/src/components/` | 共享组件，含 `GlobalAgentDock.tsx` 与 `ui/` |
| `web/src/lib/` | HTTP client、DTO、i18n、偏好、布局工具 |

工作台依赖方向固定为 `agent → canvas, chrome`，`canvas → chrome`；`chrome` 不引用 agent 或 canvas。

### 3.1 query key 约定

TanStack Query 管理服务端状态；局部表单、选择和画布交互使用 React state。`web/src/lib/api.ts` 是浏览器 HTTP 的统一入口。

query key 形如 `["<资源名>", ...作用域 id]`，按数组下标追加作用域，不使用嵌套对象。实例：

| key | 作用域 |
|---|---|
| `["session"]` | 无（会话状态，全局单例） |
| `["products"]` / `["product", productId]` | 商品列表 / 单商品 |
| `["product-facts", sourceProductId]` | 商品事实 |
| `["product-image-library", productId]`、`["product-image-library-assets", productId]` | 商品图库 |
| `["workflow-graph", productId]`、`["graph-node-catalog"]` | 图与节点目录 |
| `["graph-runs", productId, graphId]`、`["graph-runs", productId, workflowId]` | 图运行 |
| `["workflow-recipes"]`、`["workflow-recipes", false]` | 配方库 |
| `["workflow-media-library", productId, workflowId]` | 工作流子图库 |
| `["media-library-bootstrap"]`、`["media-library-assets"]` | 全局素材库 |
| `["agent-sessions"]`、`["agent-sessions", true, productId]`、`["agent-tasks"]`、`["agent-task", taskId]` | Agent 会话与任务 |
| `["image-sessions", scope]`、`["image-session-status", sessionId, scope]` | 连续生图会话 |
| `["visual-systems"]`、`["visual-inheritance", productId]`、`["delivery-presets"]`、`["delivery-adoption-current", productId]` | 视觉方案与交付 |
| `["provider-config"]`、`["config"]`、`["runtime-config"]` | 设置与供应商 |
| `["ops-merchant", merchantId]`、`["ops-products", merchantId]`、`["ops-facts", merchantId, productId]`、`["ops-actions", merchantId]` | 管理员跨商 |

### 3.2 两条 SSE 路径

前端消费两条 SSE 路径，都尚未在 Python 后端提供实现。

**路径一：业务事件流**（游标续传，`after` 与 `Last-Event-ID` 取大者，只重放 PostgreSQL 里的事件）

| 端点 | 内容 |
|---|---|
| `GET /api/v2/agent-conversations/{conversationId}/turns/{projectionId}/events` | Agent Turn journal；商品会话与全局会话两个基址各一条 |
| `GET /api/v3/products/{productId}/workflows/{workflowId}/runs/{runId}/events` | 图运行节点事件 |
| `GET /api/image-sessions/{sessionId}/events` | 连续生图进度 |

Agent 对话 runtime（`web/src/pages/workbench/agent/conversation/runtime.ts`）在这条路径上用两种传输：`EventSource` 承载实时推送，`fetch` 承载 JSON 分页补洞（`.../events/page`）。断线重连与终态回放走同一游标。

**路径二：控制面事件流**

| 端点 | 内容 |
|---|---|
| `GET /api/v2/agent-control/events` | Session / Task / lease 变更，供 `GlobalAgentDock` 列表刷新 |

合同细节见 [`../contracts/sse.md`](../contracts/sse.md)：`Content-Type: text/event-stream`，事件块含 `id` / `event` / `data`，`data` JSON 带 `schema_version`、`run_id`、`turn_id`、`sequence`、`created_at`、`kind`、`payload`，心跳 `: heartbeat`，浏览器断开只停止本次订阅，不取消服务端 Turn。

## 4. 供应商架构

### 4.1 profile / binding 二层模型

供应商配置分两层落在数据库：

| 层 | 表 | 内容 |
|---|---|---|
| 档案 | `provider_profiles` | `name`、`provider_type`、`base_url`、`api_key`、`capabilities_json`、`default_models_json`、`config_json`、`enabled`、`archived_at` |
| 绑定 | `provider_bindings` | `purpose`（唯一）、`provider_kind`、`provider_profile_id`（FK，删除档案时置空）、`model_settings_json`、`config_json` |

用途枚举为 `text` 与 `image`，`provider_bindings.purpose` 上有唯一索引，一个用途只绑定一个供应商。档案被禁用、绑定缺失或模型为空时，解析层返回明确的配置错误，不静默回落到 mock。

`provider_type` 取 `openai_compatible` 或 `google_gemini`。`infrastructure/provider_config.py` 负责解析：读绑定 → 读档案 → 合并模型级设置 → 产出 `ResolvedTextProviderConfig` / `ResolvedImageProviderConfig`。

### 4.2 能力声明

档案用 `capabilities_json` 声明可用能力，四个取值：

| 能力 | 含义 |
|---|---|
| `text_responses` | OpenAI Responses 形态的文本生成 |
| `image_responses` | OpenAI Responses 形态的图片生成 |
| `image_images` | OpenAI Images 形态的图片生成 |
| `image_google_gemini` | Google Gemini 形态的图片生成 |

运行时设置由 `app_settings` 键值表覆盖同名环境变量默认（`build_settings_with_overrides`）；数据库覆盖优先，删除覆盖行即回到当前环境默认。`ensure_provider_config_bootstrapped` 在首次启动时把旧的 `text_*` / `image_*` 环境键迁移成档案与绑定。

模型级能力覆盖（如某个模型只支持特定分辨率）当前落在档案的 `config_json` 与绑定的 `model_settings_json`；目标态需要落库为独立的模型能力表，见 §5。

### 4.3 provider 实现清单

图片 provider（4 个，`infrastructure/image/`）：

| `provider_kind` | 实现 | 说明 |
|---|---|---|
| `mock` | `MockImageProvider` | 本地桩，不发外部请求 |
| `openai_responses` | `OpenAIResponsesImageProvider` | OpenAI Responses 形态，支持工具式图片参数 |
| `openai_images` | `OpenAIImagesImageProvider` | OpenAI Images 形态 |
| `google_gemini_image` | `GoogleGeminiImageProvider` | Google Gemini 形态 |

文本 provider（2 个，`infrastructure/text/`）：

| `provider_kind` | 实现 | 说明 |
|---|---|---|
| `mock` | `MockTextProvider` | 本地桩 |
| `openai` | `OpenAITextProvider` | OpenAI 兼容形态 |

`infrastructure/image/factory.py` 与 `infrastructure/text/factory.py` 是唯一选择入口。图片 provider 的调用超时由 `workflow_image_generation_provider_timeout_seconds` 控制（默认 900 秒）。

目标态的九厂商适配层（9 厂商 / 10 模式 / 21 模型，能力矩阵落库）尚未实现，见 §5。

## 5. 迁移状态

### 5.1 能力对照表

「Python 当前状态」列只写已验证落地的内容；「目标态」列写 Go 版能力全集的目标形态；「落地阶段」列指向 [`PYTHON_MIGRATION_PLAN.md`](PYTHON_MIGRATION_PLAN.md) 的 P0–P6。

| 能力 | Python 当前状态 | 目标态 | 落地阶段 |
|---|---|---|---|
| 仓库骨架与目录合并 | 部分。`backend/` 为 Python 底座；`web/`、`agent-service/`、`contracts/`、`evals/`、`ops/`、`release/`、`scripts/` 已并入；`go/` 未并入，根 `docker-compose*.yml` 与 `justfile` 仍是 Go 命令段 | 移除 `go/` 目录，Compose 与 justfile 切到 Python 命令 | P0 |
| 前端 `web/` | 已具备。73,974 行 React 19 + React Flow + TanStack Query，自 Go 分支零改动采用 | 保持零改动 | P0 完成 |
| Agent runtime `agent-service/` | 已具备。Node 22 + Pi SDK，零改动采用 | 保持零改动 | P0 完成 |
| 业务后端运行时 | 已具备。Python 3.12 / FastAPI / SQLAlchemy 2.0 / Pydantic，19,120 行生产码 + 15,193 行测试 | 1:1 对齐 Go 版能力全集 | P0–P6 |
| 四层分层 | 已具备。`domain/` 纯业务、`application/` 用例编排、`infrastructure/` 外部系统、`presentation/` HTTP | 按能力域继续竖切，保持依赖方向 | P0 保持 / P1–P5 扩展 |
| schema 权威 | 已具备。Alembic 29 个迁移，单一 head | 按阶段增量迁移；CHECK / 枚举 / 部分唯一索引 / FK 用 `op.execute()` 翻译 | P0 保持 / P1–P5 增量 |
| HTTP 路由 | 部分。62 端点 + `/healthz`；前端依赖的 `/api/v2`、`/api/v3`、`/api/media-library`、`/api/ops`、`/api/account` 未提供 | 241 条封印快照 + `/v1` 4 条，drift 回归进 CI | P1–P5 补齐 / P6 验收 |
| 身份与商家 | 缺失。当前只有 `admin_access_key` + `session` cookie 的管理员会话 | `merchants`、`users`、`auth_sessions`、`registration_challenges`、`password_recovery_challenges` + `api_keys` | P1 |
| 多成员账号 | 缺失 | `merchant_members` + 角色矩阵 + 跨商 404 | P1 |
| 公开注册与密码恢复 | 缺失 | SMTP 六位码注册、找回、会话列表与吊销、认证限流 | P1 |
| 开放 API `/v1` | 缺失 | 4 个端点 + `api_keys` 鉴权 + 额度扣减 | P1 |
| 九厂商适配层 | 部分。4 个图片 provider + 2 个文本 provider，能力写在档案 JSON | `infrastructure/image/vendor/` 9 厂商 / 10 模式 / 21 模型 + 模型能力矩阵落库 | P1 |
| 供应商 profile/binding 与运行时设置 | 已具备。两层模型 + `app_settings` 运行时覆盖 + 13 个设置端点 | 保留并接入九厂商能力矩阵 | P0 保持 / P1 扩展 |
| 商品主链路 | 已具备。`products`、`source_assets`、`creative_briefs`、`copy_sets`、`poster_variants`，11 个端点 | 保留并接入商家作用域 | P0 保持 / P1 加作用域 |
| 连续生图会话 | 部分。4 张表 + 13 个端点；PostgreSQL 为权威状态，Dramatiq 只投递；缺 `/events` SSE 端点（前端消费代码已就位） | 对齐 Go 语义 + SSE + 前端可用 | P4 |
| 旧 DAG 工作流 | 已具备。`product_workflows`、`workflow_nodes`、`workflow_edges`、`workflow_runs`、`workflow_node_runs`，19 个端点 | 作为对照实现保留；schema-v3 落地后不复活 | P0 保持 / P2 后退役 |
| schema-v3 live graph | 缺失 | Node Catalog + 12 个 Graph Command op + ChangeSet + undo/redo + lease + `workflow_graph_*` 11 张表 | P2 |
| 三层素材模型与全局素材库 | 缺失。当前只有 `image_gallery_entries` | `MediaObject` / `ProductImageAsset` / `MediaLibraryAsset` + 全局素材库 9 张表 | P3 |
| 配方库 | 缺失 | `workflow_recipes` 三表 + 保存 / 预览 / 应用 | P3 |
| 交付模板与采用快照 | 缺失 | `DeliverySpec` + `delivery_rendition_jobs` + `delivery_adoption_versions` / `delivery_adoption_slots` | P3 |
| 局部修 | 缺失 | `local_image_edit_tasks` 4 张表 + 能力探测 | P3 |
| 视觉方案版本与品牌 | 缺失 | `visual_systems`、`visual_system_versions`、`product_visual_selections`、`brands` | P3 |
| Agent 内部路由与 journal | 缺失。agent-service 已到位，Python 侧 `/api/internal/v1/*` 56 条未提供 | 56 条 1:1 对齐 + journal / lease / fencing / checkpoint 全套 + 12 张 agent 表 | P4 |
| SSE 事件流 | 缺失。Python 侧没有任何 `text/event-stream` 端点 | Agent Turn journal SSE + 图运行 SSE + 生图会话 SSE | P2–P4 |
| 队列 | 部分。Dramatiq + Redis；3 个 actor；恢复入口在 API lifespan 与 worker 启动 | 5 个 actor 名对齐 + 5 域 dispatcher 独立进程 | P2–P5 |
| 额度账本 | 缺失 | 5 张额度表 + 4 个扣减点 + 待对账过期 | P5 |
| Operator 跨商后台 | 缺失 | `/api/ops/*` 13 条 + `operator_product_actions` | P5 |
| 本地存储与图片变体 | 已具备。本地磁盘 + `preview` / `thumbnail` 变体 | 交付渲染 WebP 编码走 Pillow 的 webp 能力 | P0 保持 / P3 交付 |
| 失败分类与敏感信息脱敏 | 已具备。9 类失败分类 + retry_hint + 脱敏正则 | 保留；供应商副作用对账补齐 | P0 保持 / P4 对账 |
| 契约封印与看板 | 部分。`contracts/http-routes.json` 241 条与 `errors.md` / `sse.md` / `queue.md` / `session.md` 已就位；`docs/audits/tasks/` 看板已就位；drift 回归与看板 code owner 路径仍指向 Go 侧 | drift 进 CI；code owner 路径改 Python 侧 | P0 / P6 |
| 评测与 release | 缺失。`evals/`、`release/`、`scripts/` 目录已并入，内容仍来自上游 Go 分支 | L0–L6 评测接回 + N→N+1 升级合同 | P5 |

### 5.2 阶段速览

- **P0 仓库合并与骨架** — 进行中。目录合并基本完成，`go/` 移除与命令段切换未完成。
- **P1 适配层 + 开放 API + 多租户** — 未开始。
- **P2 schema-v3 图引擎** — 未开始。当前最大单块。
- **P3 素材三层 + 图库 + 配方 + 交付 + 局部修 + 视觉/品牌** — 未开始。
- **P4 图片会话对齐 + Agent 接入** — 未开始。
- **P5 额度 + Operator + 评测 + release** — 未开始。
- **P6 1:1 对齐验收** — 未开始。drift 回归与逐能力打勾在此收口。

## 6. 配置与安全

### 6.1 环境变量

`backend/src/productflow_backend/config.py` 的 `Settings`（`pydantic-settings`）保存启动前必需的基础设施与 secret：

| 组 | 变量 |
|---|---|
| 服务 | `APP_ENV`、`APP_HOST`、`APP_PORT`（默认 29280）、`BACKEND_CORS_ORIGINS`、`SESSION_COOKIE_SECURE` |
| 鉴权 | `ADMIN_ACCESS_KEY`、`SETTINGS_ACCESS_TOKEN`、`SESSION_SECRET` |
| 持久化 | `DATABASE_URL`、`REDIS_URL`、`STORAGE_ROOT` |
| 日志 | `LOG_DIR`、`LOG_LEVEL`、`LOG_MAX_BYTES`、`LOG_BACKUP_COUNT`、`LOG_RETENTION_DAYS` |
| 供应商（bootstrap 前的默认，迁移进档案后由 `app_settings` 覆盖） | `TEXT_PROVIDER_KIND`、`TEXT_API_KEY`、`TEXT_BASE_URL`、`TEXT_BRIEF_MODEL`、`TEXT_COPY_MODEL`、`IMAGE_PROVIDER_KIND`、`IMAGE_API_KEY`、`IMAGE_BASE_URL`、`IMAGE_GENERATE_MODEL`、`IMAGE_IMAGES_QUALITY`、`IMAGE_IMAGES_STYLE`、`IMAGE_RESPONSES_BACKGROUND_ENABLED`、`IMAGE_TOOL_*` |
| 提示词 | `PROMPT_BRIEF_SYSTEM`、`PROMPT_COPY_SYSTEM`、`PROMPT_POSTER_IMAGE_TEMPLATE`、`PROMPT_POSTER_IMAGE_EDIT_TEMPLATE`、`PROMPT_POSTER_IMAGE_REFERENCE_POLICY`、`PROMPT_IMAGE_CHAT_TEMPLATE` |
| 尺寸与生成 | `IMAGE_MAIN_IMAGE_SIZE`、`IMAGE_PROMO_POSTER_SIZE`、`POSTER_GENERATION_MODE`、`POSTER_FONT_PATH`、`IMAGE_GENERATION_MAX_DIMENSION` |
| 上传限制 | `UPLOAD_MAX_IMAGE_BYTES`、`UPLOAD_MAX_REFERENCE_IMAGES`、`UPLOAD_MAX_PIXELS`、`UPLOAD_ALLOWED_IMAGE_MIME_TYPES` |
| 队列与超时 | `GENERATION_MAX_CONCURRENT_TASKS`、`IMAGE_SESSION_STALE_RUNNING_AFTER_MINUTES`、`IMAGE_SESSION_WORKER_FAILSAFE_TIME_LIMIT_MINUTES`、`WORKFLOW_IMAGE_GENERATION_PROVIDER_TIMEOUT_SECONDS` |
| 开关 | `ADMIN_ACCESS_REQUIRED`、`DELETION_ENABLED` |

`app_settings` 表可覆盖同名运行时设置；数据库值优先，删除覆盖行回到当前环境默认。供应商档案的 `api_key` 只按 secret 读取与写入，不回显、不导出、不进普通日志。

### 6.2 会话与请求保护

- 会话 cookie 名 `session`，由 `presentation/session.py` 的 `ClockStableSessionMiddleware` 签发与校验。它基于 `itsdangerous.TimestampSigner`，时间戳取单调钟，避免墙钟跳变导致会话提前失效；`same_site=lax`，`https_only` 跟随 `SESSION_COOKIE_SECURE`。
- CORS 由 `BACKEND_CORS_ORIGINS` 白名单控制，允许携带凭据。
- 每个响应带 `x-request-id`；请求头带 `x-request-id` 时沿用该值。
- 登录凭据用 `ADMIN_ACCESS_KEY` 比对；`admin_access_required` 关闭时直接放行，用于本地开发。
- 设置页另有 `SETTINGS_ACCESS_TOKEN` 门禁与解锁状态机（`GET /api/settings/lock-state`、`POST /api/settings/unlock`）。

### 6.3 上传与下载

`presentation/upload_validation.py` 在持久化前校验：声明 MIME 必须在白名单内、字节数不超过上限、内容必须是可解码图片、真实格式必须在白名单内、真实格式与声明的 `Content-Type` 必须一致、像素数不超过上限、参考图数量不超过上限。不符合条件分别返回 415 / 413 / 400。

下载接口按数据库资产定位 storage 路径，不接受任意文件路径。`presentation/image_variants.py` 按 `variant` 查询参数返回 `original` / `preview` / `thumbnail` 三档，缺文件返回 404。

### 6.4 日志

API、worker 与恢复入口输出可读行，格式为 `时间 级别 [logger 名] request_id=… workflow_run_id=… workflow_node_run_id=… image_session_generation_task_id=… 消息`。同一格式滚动写入 `LOG_DIR` 下的 `productflow.log`（`LOG_DIR` 默认 `backend/storage/logs`），文件按 `LOG_MAX_BYTES` 滚动并保留 `LOG_BACKUP_COUNT` 份，启动时按 `LOG_RETENTION_DAYS` 清理旧日志。uvicorn 的访问日志镜像到同一文件并保留其状态短语。JSON 落盘形态（`LOG_FORMAT=json`）尚未实现。

## 7. 质量门

- **Backend**：`pytest`（`backend/tests/`，22 个测试文件，15,193 行）、`ruff`、Alembic 迁移往返。包级约定见 [`../python/AGENTS.md`](../python/AGENTS.md)。
- **Frontend**：Vitest、ESLint、TypeScript 与 Vite production build；`web/` 侧的 opt-in Playwright 门（`web-e2e-live-graph`、`web-e2e-canvas-document` 等）需要真实后端。
- **Agent service**：`pnpm --dir agent-service test`、`pnpm --dir agent-service build`。
- **文档**：`just docs-check` 校验索引、前端路由、code owner 路径、仓库内链接与看板元数据。该脚本当前的 code owner 路径仍指向未并入的上游 Go 包目录，随 P0 一并切到 Python 路径；在此之前 `just docs-check` 会因上游 Go 目录未并入而失败。
- **跨层变更**需要真实浏览器、真实数据库或真实 provider 验证，验证强度由变更风险决定。

代码与文档同步规则：

- 路由变化同时核对 `web/src/App.tsx`、`web/src/lib/api.ts`、PRD 页面表和用户指南。
- 用户操作变化同时核对 [`USER_GUIDE.md`](USER_GUIDE.md) 和 `web/src/pages/HelpPage.tsx`。
- enum / DTO 变化同时核对 Pydantic schema、`web/src/lib/types.ts`、label map 和 parser 测试。
- transaction / queue / recovery 变化沿 application 入口、durable 行、broker 调用、worker claim 和恢复测试验证。
- 模块移动同时更新本页所有权表和 `AGENTS.md`，删除旧路径引用。
