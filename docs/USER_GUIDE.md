# ProductFlow 用户指南

本文是**当前可用操作**的权威正文，覆盖 Python 后端已提供的路由与页面操作。业务后端正在从 Go 迁回 Python，尚未接通的页面在第 8 节列出并标明落地阶段。产品内 `/help`（`web/src/pages/HelpPage.tsx`）是本文的产品内投影，同步安排见文末说明。本文适合在仓库中检索和排障。

## 1. 登录

### 1.1 管理员密钥登录

1. 打开 `/login`，输入管理员密钥 `ADMIN_ACCESS_KEY`，提交后建立会话。
2. 会话以 `session` cookie 维持；页面刷新不需要重新输入密钥。
3. 退出登录调用 `DELETE /api/auth/session`，会清除会话并删除 cookie。

会话接口共三条：

| 接口 | 作用 |
|---|---|
| `POST /api/auth/session` | 提交管理员密钥换取会话 |
| `GET /api/auth/session` | 查询当前会话状态与是否要求密钥 |
| `DELETE /api/auth/session` | 注销并清除 cookie |

会话 cookie 的时间戳取单调钟，墙钟跳变不会让会话提前失效。服务未开启 `admin_access_required` 时直接放行，用于本地开发；该状态下所有受保护路由均可访问。

### 1.2 退出后行为

注销后 `/products`、`/settings`、`/image-chat` 等受保护页面返回未授权，前端应跳回 `/login`。当前部署只有单一管理员身份，没有多账号切换、成员角色或商家切换。

## 2. 设置页

设置页位于 `/settings`，挂载在 `/api/settings` 前缀下，共 13 个端点。

### 2.1 解锁

部分设置端点需要先解锁：

1. `GET /api/settings/lock-state` 查询是否已配置解锁令牌、当前会话是否已解锁。
2. `POST /api/settings/unlock` 提交 `SETTINGS_ACCESS_TOKEN` 解锁。未配置令牌时返回 503，令牌不匹配时返回 401。
3. 解锁状态记在会话里。`GET /api/settings`、`GET /api/settings/provider-config`、`GET /api/settings/export`、`POST /api/settings/import/preview`、`POST /api/settings/import`、`POST /api/settings/provider-profiles`、`PATCH /api/settings/provider-profiles/{profile_id}`、`DELETE /api/settings/provider-profiles/{profile_id}`、`PATCH /api/settings/provider-bindings/{purpose}`、`PATCH /api/settings` 都需要已解锁。

### 2.2 供应商档案

档案描述一家供应商。`POST /api/settings/provider-profiles` 创建，`PATCH /api/settings/provider-profiles/{profile_id}` 修改，`DELETE /api/settings/provider-profiles/{profile_id}` 删除。

档案字段：

| 字段 | 说明 |
|---|---|
| `name` | 显示名称 |
| `provider_type` | `openai_compatible` 或 `google_gemini` |
| `base_url` | 接口地址 |
| `api_key` | 密钥，按 secret 存储 |
| `capabilities_json` | 能力列表 |
| `default_models_json` | 默认模型 |
| `config_json` | 扩展配置 |
| `enabled` | 启用状态 |

能力取值为 `text_responses`（OpenAI Responses 形态文本）、`image_responses`（OpenAI Responses 形态图片）、`image_images`（OpenAI Images 形态图片）、`image_google_gemini`（Google Gemini 形态图片）。

`api_key` 保存后不回显。更新档案时把密钥字段留空，不会把已保存的 secret 返回浏览器。删除档案时引用它的绑定会置空，解析层随后返回明确的配置错误。

### 2.3 用途绑定

`PATCH /api/settings/provider-bindings/{purpose}` 为一个用途选择档案、模型与请求参数。当前用途枚举为 `text` 与 `image`，一个用途只绑定一个供应商。

绑定要求所选档案具备对应能力。档案被禁用、绑定缺失或模型为空时，解析层返回明确的配置错误，不静默回落到 mock。

已实现的 provider：

| 类别 | `provider_kind` |
|---|---|
| 图片 | `mock`、`openai_responses`、`openai_images`、`google_gemini_image` |
| 文本 | `mock`、`openai` |

`mock` 是本地桩，不发外部请求，适合在无厂商密钥时验证接线。

### 2.4 运行时配置

`GET /api/settings/runtime` 读取运行时配置，`PATCH /api/settings` 修改。运行时设置由 `app_settings` 键值表覆盖同名环境变量默认，数据库值优先；删除覆盖行即回到当前环境默认。

可覆盖项涵盖：

- 图片工具允许字段与默认值。
- 最大生图单边尺寸。
- 上传字节数、像素数与参考图数量上限。
- 生成并发上限 `generation_max_concurrent_tasks`（默认 3）。
- 图片 provider 调用超时 `workflow_image_generation_provider_timeout_seconds`（默认 900 秒）。
- 连续生图 stale 阈值与 worker failsafe 时限。
- 提示词模板。
- 管理员访问开关 `admin_access_required` 与业务删除开关 `deletion_enabled`（默认关闭，用于体验站禁止整条商品和会话被删除，保留溯源证据）。

首次启动时 `ensure_provider_config_bootstrapped` 把旧的 `text_*` / `image_*` 环境键迁移成档案与绑定。迁移后的档案可在设置页继续调整。

### 2.5 导入与导出

`GET /api/settings/export` 导出当前配置格式；`POST /api/settings/import/preview` 预检导入内容；`POST /api/settings/import` 在预检通过后写入。导入失败时事务回滚，配置保持导入前状态。

## 3. 商品创建与资料

### 3.1 创建商品

在 `/products/new` 填写表单并提交，调用 `POST /api/products`。表单字段：

| 字段 | 必填 | 说明 |
|---|---|---|
| `name` | 是 | 商品名称，最多 255 字符 |
| `image` | 是 | 主图文件 |
| `reference_images` | 否 | 参考图文件列表，数量受上限约束 |
| `category` | 否 | 类目，最多 120 字符 |
| `price` | 否 | 价格 |
| `source_note` | 否 | 商品说明，最多 4000 字符 |
| `canvas_template_key` | 否 | 画布模板键 |
| `template_language` | 否 | 模板语种 |

创建成功后返回商品详情，包含已保存的原始图与参考图。

### 3.2 上传校验

上传内容在写入存储前完成校验，任一项不通过都会拒绝并给出对应状态码：

| 校验项 | 不通过时 |
|---|---|
| 声明 MIME 在白名单内 | 415 |
| 字节数不超过上限 | 413 |
| 内容可解码为图片 | 400 |
| 真实格式在白名单内 | 415 |
| 真实格式与声明 `Content-Type` 一致 | 400 |
| 像素数不超过上限 | 400 |
| 参考图数量不超过上限 | 400 |

图片应是能看清商品外形、结构、颜色和关键细节的真实照片。Logo、认证、包装、工厂或说明书等内容只有在实际提供时才能作为依据。

### 3.3 画布模板

`GET /api/workflow/canvas-templates` 列出可用画布模板。内置模板共 18 个，覆盖主图、淘宝主图、多角度、SKU 变体、卖点信息图、尺寸规格、比例参照、包装清单、使用步骤、对比图、模特场景、场景图、细节材质、活动促销、短视频封面与白底图等图种。

创建商品时带上 `canvas_template_key` 会按模板落一张旧 DAG 工作流；不带模板则只创建商品与素材。工作台的「用户模板组」可另行保存：`POST /api/products/{product_id}/workflow/user-template-groups` 创建，`PATCH /api/workflow/user-template-groups/{template_id}` 改名或调整，`DELETE /api/workflow/user-template-groups/{template_id}` 删除。

### 3.4 参考图

- `POST /api/products/{product_id}/reference-images` 追加参考图，返回更新后的商品详情。
- `DELETE /api/source-assets/{asset_id}` 删除一张参考图。只有 `REFERENCE_IMAGE` 类型的源素材可删，主图不受此接口影响。

### 3.5 文案

- `PATCH /api/copy-sets/{copy_set_id}` 修改文案内容。
- `POST /api/copy-sets/{copy_set_id}/confirm` 确认文案，文案状态由草稿推进到已确认。

### 3.6 历史与下载

- `GET /api/products/{product_id}/history` 读取该商品的历史记录。
- `GET /api/products` 列出商品，支持状态过滤、`page` 与 `page_size`（1–100，默认 20）分页。
- `GET /api/products/{product_id}` 读取商品详情。

下载接口按资产定位存储路径，不接受任意文件路径：

| 接口 | 说明 |
|---|---|
| `GET /api/source-assets/{asset_id}/download` | 下载源素材 |
| `GET /api/posters/{poster_id}/download` | 下载海报产物 |

两个接口都支持 `variant` 查询参数，取 `original`、`preview`、`thumbnail` 三档变体；缺文件时返回 404。

### 3.7 删除商品

`DELETE /api/products/{product_id}` 删除商品，受站点删除开关 `require_deletion_enabled` 与现有业务限制约束。开关关闭时该接口不执行删除。

## 4. 连续生图会话

连续生图页面为 `/image-chat`，覆盖 13 个端点。

### 4.1 会话管理

| 操作 | 接口 |
|---|---|
| 列出会话 | `GET /api/image-sessions` |
| 新建会话 | `POST /api/image-sessions`（可选 `title`） |
| 读取会话 | `GET /api/image-sessions/{image_session_id}` |
| 改名 | `PATCH /api/image-sessions/{image_session_id}`（`title` 必填） |
| 删除会话 | `DELETE /api/image-sessions/{image_session_id}` |
| 查询进度 | `GET /api/image-sessions/{image_session_id}/status` |

### 4.2 参考图

- `POST /api/image-sessions/{image_session_id}/reference-images` 追加上下文参考图。
- `DELETE /api/image-sessions/{image_session_id}/reference-images/{asset_id}` 移除一张参考图。

### 4.3 提交一轮生成

`POST /api/image-sessions/{image_session_id}/generate` 提交一轮，请求体字段：

| 字段 | 默认与约束 |
|---|---|
| `prompt` | 必填，非空，长度受运行时上限约束 |
| `size` | 默认 `1024x1024`，须是受支持的尺寸 |
| `base_asset_id` | 可选，分支基图 |
| `selected_reference_asset_ids` | 可选，最多 6 个 |
| `generation_count` | 1–10，默认 1 |
| `tool_options` | 可选高级参数 |

`tool_options` 支持 `model`、`quality`（`auto` / `low` / `medium` / `high`）、`output_format`（`png` / `jpeg` / `webp`）、`output_compression`（0–100）、`background`、`moderation`、`action`（`auto` / `generate` / `edit`）、`input_fidelity`（`low` / `high`）、`partial_images`（0–3）、`n`（1–10）。

提交返回 202，任务先进入 `queued`。同一会话同时只有一个活动执行。

### 4.4 任务控制

- `POST /api/image-sessions/{image_session_id}/generation-tasks/{task_id}/retry` 重试任务。仅 `is_retryable` 为真的失败可重试。
- `POST /api/image-sessions/{image_session_id}/generation-tasks/{task_id}/cancel` 取消任务。

任务的业务权威在 PostgreSQL 的 durable 行上。Dramatiq 只投递尝试；worker 崩溃或信封丢失后，恢复扫描依据数据库里的任务行重建投递。

### 4.5 候选处理

- `POST /api/image-sessions/{image_session_id}/assets/{asset_id}/attach-to-product` 把候选转入某个商品的图片库。
- `GET /api/image-session-assets/{asset_id}/download` 下载候选，支持 `variant` 参数。

### 4.6 失败提示

供应商报错归入 9 类：`rate_limit`、`quota`、`content_policy`、`connection`、`timeout`、`provider_5xx`、`unsupported_parameters`、`bad_request`、`unknown`。每类带 `retryable` 标记与 `retry_hint`（`retry_later` / `revise_input` / `check_settings`），提示语对应三种处理方向：稍后重试、修改输入、检查设置。失败原因在写入前完成脱敏，API key、token、authorization、base_url、提示词、URL、临时路径与堆栈都被过滤。

## 5. 旧 DAG 工作流图

旧工作流是 schema-v3 落地前的对照实现，共 19 个端点，节点类型为 `product_context`、`reference_image`、`copy_generation`、`image_generation`。

### 5.1 查看

- `GET /api/products/{product_id}/workflow` 读取工作流的节点、连线与运行记录。
- `GET /api/products/{product_id}/workflow/status` 读取工作流状态概览。

### 5.2 编辑节点与连线

| 操作 | 接口 |
|---|---|
| 新建节点 | `POST /api/products/{product_id}/workflow/nodes` |
| 按模板建组 | `POST /api/products/{product_id}/workflow/template-groups` |
| 复制节点组 | `POST /api/products/{product_id}/workflow/node-groups/duplicate` |
| 改节点配置 | `PATCH /api/workflow-nodes/{node_id}` |
| 复制节点 | `PATCH /api/workflow-nodes/{node_id}/copy` |
| 给节点生成图 | `POST /api/workflow-nodes/{node_id}/image` |
| 换节点的图来源 | `POST /api/workflow-nodes/{node_id}/image-source` |
| 连线 | `POST /api/products/{product_id}/workflow/edges` |
| 删连线 | `DELETE /api/workflow-edges/{edge_id}` |
| 删节点 | `DELETE /api/workflow-nodes/{node_id}` |

同一节点同时只有一个活动执行，由数据库的部分唯一索引保证。

### 5.3 运行

- `POST /api/products/{product_id}/workflow/run` 发起运行，可选 `start_node_id` 指定起始节点。
- `POST /api/products/{product_id}/workflow/runs/{run_id}/cancel` 取消运行。
- `POST /api/products/{product_id}/workflow/runs/{run_id}/retry` 重试运行。只有失败且 `is_retryable` 为真的运行可重试。

运行记录保存在 `workflow_runs`（`status`、`failure_reason`、`is_retryable`、`progress_metadata`）与 `workflow_node_runs`（`output_json`、`failure_reason`、`copy_set_id`、`poster_variant_id`）。生成准入上限为 `generation_max_concurrent_tasks`，默认 3。

队列不可用时接口返回 `QUEUE_UNAVAILABLE_DETAIL`，任务行保留 `queued` 状态等待恢复扫描。

## 6. 画廊

- `GET /api/gallery` 列出画廊条目。
- `POST /api/gallery` 保存条目，请求体带 `image_session_asset_id`，把一张连续生图候选收录进画廊。

同一候选重复保存时返回 200 与既有条目；首次保存返回 201。

## 7. 生成队列概览

`GET /api/generation-queue` 汇总工作流与连续生图各自的 queued / running 占用，用于判断排队情况与生成并发是否触顶。

## 8. 迁移中，以下页面暂不可用

下列前端页面已到位（自 Go 分支零改动采用），但它们依赖的路由由 Python 后端在后续阶段提供。当前打开会得到未授权或路由缺失的响应。

| 页面 | 依赖路由 | 落地阶段 |
|---|---|---|
| 商品工作台画布 `/products/:productId` | `/api/v2`、`/api/v3` | P2 |
| 全局素材库 `/media-library` | `/api/media-library` | P3 |
| Agent Dock | `/api/internal/v1/*`（56 条） | P4 |
| 运营后台 `/ops`、`/ops/merchants/:merchantId`、`/ops/merchants/:merchantId/products/:productId` | `/api/ops`（13 条） | P5 |
| 账号设置 `/account` | `/api/account`（7 条） | P1 |
| 公开邮箱恢复 `/password-recovery` | `/api/auth` 的注册与找回路由 | P1 |

阶段划分见 [`PYTHON_MIGRATION_PLAN.md`](PYTHON_MIGRATION_PLAN.md)。当前实现事实见 [`ARCHITECTURE.md`](ARCHITECTURE.md)。

## 9. 常见问题

### 登录后页面仍然跳回登录页

确认 `ADMIN_ACCESS_KEY` 与部署配置一致；确认 `session` cookie 未被浏览器拦截；确认 `admin_access_required` 处于期望状态。`GET /api/auth/session` 可直接查询当前会话状态。

### 提示设置页未解锁

`GET /api/settings/lock-state` 返回 `configured` 为假时，说明部署未配置 `SETTINGS_ACCESS_TOKEN`，设置页需要联系部署者补齐；`configured` 为真而 `unlocked` 为假时，提交正确令牌调用 `POST /api/settings/unlock`。

### 生图失败

先检查对应用途的绑定、档案是否启用、模型是否为空。解析层在档案被禁用、绑定缺失或模型为空时返回明确错误，不会静默使用 mock。错误分类与提示语见 4.6。

### 生图任务一直排队

`GET /api/generation-queue` 查看 queued 与 running 占用。全库生成准入上限为 `generation_max_concurrent_tasks`，默认 3。确认 Redis 可用；队列不可用时接口返回 `QUEUE_UNAVAILABLE_DETAIL`，任务行保留 `queued`，恢复扫描会重新投递。

### 上传图片被拒绝

对照 3.2 的校验表确认是哪一项不通过：MIME 白名单、字节上限、可解码性、真实格式、格式一致性、像素上限或参考图数量上限。

### 下载返回 404

确认资产存在且 `variant` 取值正确。`variant` 可取 `original`、`preview`、`thumbnail`；变体文件缺失时同样返回 404。

### 参考图删不掉

`DELETE /api/source-assets/{asset_id}` 只接受 `REFERENCE_IMAGE` 类型的源素材。主图需要通过商品删除接口处理。

### 日志里是否保存了完整 secret

应用日志不记录 API key、session token、完整上传字节或 data URL。发现包含 secret 的日志应按安全问题处理。

自托管排障时看 `storage-dev/logs/`（Compose 为挂载 storage 下的 `logs/`）。每行一条可读记录，字段含时间、级别、logger 名，以及 `request_id`、`workflow_run_id`、`workflow_node_run_id`、`image_session_generation_task_id` 等上下文。

## 10. 产品内帮助的同步安排

`HelpPage.tsx` 的产品内投影待 P6 与本文件同步。
