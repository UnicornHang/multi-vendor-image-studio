# ProductFlow Python 化改造方案

> 本文是改造的设计合同。执行任务卡在 `docs/audits/tasks/`；当前实现事实仍以代码与测试为准。
> 上游参照：`origin/main`（Python 底座）与 `origin/codex/development`（Go 能力全集）。

## 0. 决策基线

| 决策项 | 结论 |
|---|---|
| 底座 | `origin/main` 的 Python/FastAPI 版（19,120 行生产码 + 15,193 行测试） |
| 目标 | **1:1 对齐** `origin/codex/development` 的能力全集（87,374 行 Go 生产码 + 66,604 行测试） |
| 前端 | **复用 Go 分支的 `web/`**（73,974 行 React 19 + React Flow + TanStack Query），零重写 |
| Agent runtime | **复用 Go 分支的 `agent-service/`**（Node 22 + Pi SDK），零重写。Python 无 Pi SDK 等价物 |
| 供应商适配层 | 现有 `shared/adapters/` + `server/src/adapters/` **2,268 行 JS → Python**（不是 Go） |
| `/v1` 开放 API | Python 实现，Go 分支无此层 |
| 多租户 | **商家下多成员账号**（超出上游范围：上游 2026-08 已移除成员表） |
| 计费 | 只做配额计量（内部单位），不接真实支付 |
| 研发流程 | Go 分支的 AGENTS 体系：根 `AGENTS.md` + `python/AGENTS.md` + `web/AGENTS.md` + `.cursor/rules/*.mdc` + `docs/audits/tasks/` 看板 |
| 仓库主干 | 本仓库 `image-1.0.0` 分支；`flow/` 内容整体并入 |

### 0.1 「全部 Python」的技术边界

「全部 Python」= **业务后端全 Python**。三处例外是硬约束，不是取舍：

1. **前端是 React/TypeScript**（两版上游都是 React，Python 无前端等价物）
2. **Agent runtime 是 Node**（Pi SDK `@earendil-works/pi-coding-agent` 仅 Node 版）
3. **交付渲染的 WebP 编码走 CGO**（Python 侧需 `pillow` + `libwebp`，Python 版已有 Pillow 依赖）

## 1. 目标形态

### 1.1 运行单元

| 单元 | 技术 | 端口 | 职责 |
|---|---|---|---|
| Web | React 19 + Vite 7 | 29283 | 浏览器 SPA |
| API | FastAPI (Python) | 29280 | 业务 HTTP，含 `/api/*` 与 `/v1/*` |
| Worker | Dramatiq (Python) | — | 生图/图运行/交付/局部修/Agent 同步 |
| Dispatcher | Python 独立进程 | — | 5 域业务恢复 + 额度待对账过期 |
| Agent service | Node 22 + Pi SDK | 29284 | 对话式 Agent（复用） |
| PostgreSQL 16 | — | 5432 | 业务权威状态 |
| Redis 7 | — | 6379 | 队列 broker + 认证限流 |
| Storage | 本地盘 | — | 媒体字节 |

### 1.2 组件清单（22 个能力域）

```
backend/src/productflow_backend/
├── domain/                 纯业务：enums / errors / workflow_rules / durable_generation_tasks
├── application/            用例编排（按能力域竖切，对齐 Go 的 internal/）
│   ├── identity/            账号/商家/成员/会话/注册/找回      ← Go: internal/auth
│   ├── product/             商品 CRUD / intake                ← Go: internal/product
│   ├── graph/               schema-v3 图引擎 / Catalog / 12 op  ← Go: internal/graph
│   ├── media/               素材三层编排                       ← Go: internal/media
│   ├── library/             全局素材库 / 整理 Draft            ← Go: internal/library
│   ├── recipe/              配方库                            ← Go: internal/recipe
│   ├── delivery/            交付 spec / rendition / adoption  ← Go: internal/delivery
│   ├── localedit/           局部修                             ← Go: internal/localedit
│   ├── imagesession/        连续生图会话                        ← Go: internal/imagesession
│   ├── agent/               Turn 投影 / journal / lease / 对账  ← Go: internal/agent
│   ├── quota/               额度账本                           ← Go: internal/quota
│   ├── settings/            provider profile / binding / 运行时配置 ← Go: internal/settings
│   ├── brand/               品牌                               ← Go: internal/brand
│   ├── visual_system/       视觉方案版本                       ← Go: internal/visualsystem
│   ├── layout/              受控排版                           ← Go: internal/layout
│   ├── ops/                 运营跨商                           ← Go: cmd + /api/ops
│   ├── imageeval/           生图质量评测                       ← Go: internal/imageeval
│   └── provider_config/     供应商档案与绑定                    ← Go: internal/providers + settings
├── infrastructure/
│   ├── db/                  models / session / schema 迁移
│   ├── image/               供应商适配层（9 厂商）
│   ├── text/                文案 provider
│   ├── storage/             媒体字节 + 变体
│   ├── queue/               Dramatiq broker + 恢复
│   ├── platform/            apperr / httpx / tx / canonjson / log / metrics / notify / generation
│   └── ...
└── presentation/
    ├── routes/              241 条契约路由 + /v1 开放 API
    ├── schemas/             Pydantic DTO
    └── deps.py              鉴权与商家作用域依赖
```

## 2. 仓库合并方案

`flow/`（= 上游 `codex/development`）整体并入本仓库 `image-1.0.0` 分支。

| 目标路径 | 来源 | 处理 |
|---|---|---|
| `backend/` | `origin/main` 的 `backend/` | **底座**。逐阶段叠加 Go 分支能力 |
| `web/` | `flow/web/`（Go 分支） | **零改动**直接采用，覆盖 `origin/main` 的旧 web |
| `agent-service/` | `flow/agent-service/` | **零改动**直接采用 |
| `contracts/` | `flow/contracts/` | 采用。241 条路由封印快照成为 Python 侧 drift 基准 |
| `evals/`、`ops/`、`release/`、`scripts/`、`justfile`、`docker-compose*.yml` | `flow/` | 采用（`scripts/` 中的 Go 专属脚本按 Python 改写） |
| `docs/audits/tasks/` | `flow/docs/audits/tasks/` | 采用。改 `CODE_OWNERS` 路径 |
| `docs/adr/` | `flow/docs/adr/` | 采用。新增本方案相关的 ADR |
| `AGENTS.md`、`web/AGENTS.md`、`.cursor/rules/` | `flow/` | 采用；根 `AGENTS.md` 改写 Go→Python 表述 |
| `go/AGENTS.md` | `flow/go/AGENTS.md` | → **`python/AGENTS.md`**，按 Go 版规则改写为 Python 版 |
| `go/` | `flow/go/` | **不并入**（它是待移植的能力来源，留在 `productflow-upstream` 作参照） |
| `.trellis/`、`.agents/`、`.claude/`、`.codex/` | `origin/main` | **不并入**（改用 AGENTS 体系） |
| `legacy/`、`shared/`、`server/`、`web/`(旧 Vue) | 本仓库现有 | 移入 `legacy/vue-node/`；`shared/`+`server/` 的适配层作为**移植源**，移植完成后归档 |
| `docs/漫画制作Agent*.md` | 本仓库现有 | 移入 `legacy/vue-node/`，不再作为主线 |

### 2.1 合并后的顶层目录

```
AGENTS.md  python/AGENTS.md  web/AGENTS.md  .cursor/rules/
backend/  web/  agent-service/  contracts/  evals/  ops/  release/
docs/      scripts/  justfile    docker-compose*.yml
legacy/vue-node/     # 旧 Vue+Node 资产（移植源 + 对照）
```

## 3. 后端分层映射

Go 是「按能力域竖切 + platform 原语」，Python `main` 是「ports&adapters 四层」。不是一一对应，映射规则：

| Go 竖切包 | Python 落点 | 备注 |
|---|---|---|
| `internal/graph` | `application/graph/` + `domain/workflow_rules.py` | `workflow_rules.py` 的拓扑/就绪算法已在 Python 版存在，可直接对齐 |
| `internal/providers` | `infrastructure/image/`（扩展现有）+ `application/provider_config/` | 现有 `factory.py` 扩成 9 厂商 |
| `internal/settings` | `application/settings/` | 现有 `provider_config.py` 拆分 |
| `internal/platform/*` | `infrastructure/platform/` | 新增子包 |
| `internal/agent` | `application/agent/` | 新增 |
| `internal/{auth,quota,product,media,library,recipe,delivery,localedit,imagesession,brand,visualsystem,layout,imageeval}` | `application/<同名>/` | 新增 |
| `internal/ocr`、`internal/subjectextract`、`internal/mediaarchive` | `application/<同名>/` | 新增（上游能力，上游自己未完工） |

**依赖约束**（对齐 `go/AGENTS.md:9`，改写为 Python 版）：

- `application/graph/` 不得 import `application/product/`、`application/recipe/`、`application/delivery/`（跨域走注入的 Protocol）
- `application/agent/` 不得直接写 graph 表，必须调 `application/graph/` 的公开函数
- `domain/` 不得 import SQLAlchemy 或任何框架

## 4. 三项新增/变更的核心设计

### 4.1 九厂商适配层（JS → Python）

**来源**：`shared/adapters/profiles.js`（553 行）、`shared/adapters/resolvePath.js`（32 行）、`server/src/adapters/index.js`（122 行）、`server/src/adapters/registry.js`（91 行）。

**移植映射表**

| JS 构件 | Python 落点 | 说明 |
|---|---|---|
| `PROFILES[provider].modes[]` | `infrastructure/image/vendor/profiles.py` 的 `VendorProfile` / `VendorMode` | 9 厂商 / 10 模式 / 21 模型 |
| `mode.build(ctx)` | `VendorMode.build(ctx) -> dict` | 签名不变，body 结构 1:1 |
| `mode.extract(json, ctx)` | `VendorMode.extract(payload, ctx) -> list[ImageItem]` | 输出仍是 `[{src, type}]` |
| `mode.defaults` | `VendorMode.defaults` | |
| `mode.models` | `VendorMode.models` | |
| `mode.modelCaps` | **落库**：`vendor_model_caps` 表（Go 分支无此概念） | 模型级能力覆盖，如 `dall-e-3` 只支持 `1792x1024` |
| `mode.aspectOptions` / `resolutions` / `qualities` / `responseFormats` / `negativeModes` | `VendorMode.options` | 保留 JS 的**下标约定**：`aspectOptions` 是 `[文案, 取值]`，其余是 `[取值, 文案]` |
| `mode.supports` | `VendorMode.supports` | `quality/seed/optimizer/responseFormat/reference/resolution/refType` |
| `buildContext()` | `infrastructure/image/vendor/context.py: build_context()` | ctx 字段不变 |
| `buildPayload/buildUrl/buildHeaders` | `infrastructure/image/vendor/request.py` | |
| `resolvePath()` | `infrastructure/image/vendor/resolve_path.py` | 支持 `a.b` / `a[].b` / `a[0].b` / `a.b[]` |
| `tierToLongSide/ratioToSize/seedreamSize` | `infrastructure/image/vendor/resolution.py` | 1K/1.5K/2K ↔ 长边；Seedream 档位对照表 |
| `modeCapabilities()` | `infrastructure/image/vendor/capability.py` | `modelCaps` 优先于 mode 默认 |
| `listModelEntries()` | `GET /v1/models` 的数据源 | |
| `sizeToRatio()` | `infrastructure/image/vendor/resolution.py` | |

**与 Go 分支 `GenerationSpec` 的对齐**：JS 侧的 `aspect/quality/seed/negative/responseFormat/resolution` 需映射进 Go 分支的 `GenerationSpec`（`aspect_ratio` / `quality_intent` / `resolution_tier` / `reference_fidelity` / `background_intent`）。映射表：

| JS 参数 | GenerationSpec 字段 | 转换 |
|---|---|---|
| `aspect` | `aspect_ratio` | 直接（`16:9`） |
| `quality` | `quality_intent` | `draft→low` / `standard→medium` / `high→high` |
| `resolutions`（1K/2K/4K） | `resolution_tier` | 直接 |
| `negative` | prompt 内联（`negative_mode=field` 时作为独立字段） | |
| `seed` / `optimizer` | 超出 GenerationSpec 的部分，落到 `ToolOptions` | |
| `responseFormat` | `ToolOptions` | |

**测试一并移植**（资产不可丢）：
`server/test/adapters.test.js`（82 行）、`providers.test.js`（96）、`resolution.test.js`（78）→ `backend/tests/image/test_vendor_*.py`。
`server/test/v1.test.js`（187 行）→ 拆为 `/v1` 契约测试 + 模型注册表测试。

### 4.2 `/v1` 开放 API（Go 分支无此层）

**四个端点**（沿用现有 `server/src/routes/v1.js` 265 行的语义）：

| 端点 | 语义 |
|---|---|
| `POST /v1/images/generations` | OpenAI 兼容生图 |
| `GET /v1/models` | 跨厂商模型注册表 + 能力矩阵 |
| `GET /v1/providers` | 渠道列表（不含密钥） |
| `GET /v1/usage` | 用量统计 |

**鉴权**：Go 分支只有两种身份（浏览器 Cookie `session`、agent-service 内部 Bearer）。开放 API 需要第三种：

```
api_keys 表：
  id, merchant_id FK, key_prefix (展示用, 唯一), key_hash (存储用),
  scopes JSON ["images:generate","models:read","usage:read"],
  created_at, last_used_at, revoked_at
```

- 请求头 `Authorization: Bearer pf_live_xxx`
- 校验：`key_prefix` 查表 → 比对 `key_hash`（bcrypt/argon2）→ 解析 `merchant_id` → 注入商家作用域
- `/v1/*` **不走** Cookie 会话，不与浏览器身份混用
- 错误信封沿用 OpenAI 格式（`{"error":{"message","type","code"}}`），与内部 `{"detail":"..."}` 分离
- 配额：`/v1/images/generations` 消耗商家额度（`merchant_quota_events`），额度不足返回 429 + `insufficient_quota`

**跨厂商同名模型选择**：沿用 `routes/v1.js:117-127` 的排序——按渠道 `enabled` 与 `priority` 排序取首个。

### 4.3 多成员账号模型（超出上游范围）

上游 2026-08 明确移除成员表（`ADR 0016` 上下文：`users.merchant_id` 直接归属，无成员数组）。本项目要恢复并扩展。

**表结构**

```
merchants:      id, name, status(active/suspended)
users:          id, email, password_hash, display_name, is_operator,
                status, locale, theme
                -- 不再直接持有 merchant_id
merchant_members:
                merchant_id FK, user_id FK, role, status, joined_at,
                PRIMARY KEY (merchant_id, user_id)
```

**角色矩阵**

| 角色 | 商品 | 素材 | 生图 | 额度 | 成员管理 | 删除商品 |
|---|---|---|---|---|---|---|
| `owner` | 读写 | 读写 | 可发起 | 读写 | 管理 | 是 |
| `admin` | 读写 | 读写 | 可发起 | 只读 | 管理 | 否 |
| `operator` | 读写 | 读写 | 可发起 | 只读 | 否 | 否 |
| `viewer` | 只读 | 只读 | 否 | 只读 | 否 | 否 |

**作用域解析**：`auth.ScopeMerchant(ctx, q, column)` 的 Python 版要改成
`scope_merchant(ctx, q, column)` → 从 `merchant_members` 取当前用户可访问的商家集合；单商家查询走显式 `merchant_id` 参数 + 成员校验。
跨商访问一律 **404**（防枚举），与 Go 分支 `auth.NotFoundCrossMerchant()` 一致。

**Operator（平台管理员）**：保留 Go 分支的 `/api/ops/*` 语义——显式 `merchant_id` 路径参数 + `is_operator` 校验，**不授予目标商家的普通 UI 权限**。

## 5. 全量能力对照（70 表 / 241 路由 / 22 域）

### 5.1 表增量（19 → 70）

| 组 | 表 | 阶段 |
|---|---|---|
| 身份 | `merchants`, `users`, `auth_sessions`, `registration_challenges`, `password_recovery_challenges` | P1 |
| 成员 | `merchant_members`（新增设计） | P1 |
| 开放 API | `api_keys`（新增设计） | P1 |
| 额度 | `merchant_quota_accounts`, `merchant_quota_holds`, `merchant_quota_events`, `quota_price_versions`, `quota_price_entries` | P5 |
| 素材 | `media_objects`, `product_image_assets`, `media_library_assets`, `media_library_folders`, `media_library_tags`, `media_library_asset_tags`, `media_library_collection_keys`, `media_library_upload_keys`, `product_asset_folders` | P3 |
| 图 | `workflow_graphs`, `workflow_graph_nodes`, `workflow_graph_edges`, `workflow_graph_groups`, `workflow_graph_runs`, `workflow_graph_node_runs`, `workflow_graph_artifacts`, `workflow_graph_provider_effects`, `workflow_graph_run_events`, `workflow_graph_proposals`, `workflow_operation_groups` | P2 |
| 配方 | `workflow_recipes`, `workflow_recipe_versions`, `workflow_recipe_applications` | P3 |
| 交付 | `delivery_rendition_jobs`, `delivery_adoption_versions`, `delivery_adoption_slots` | P3 |
| 局部修 | `local_image_edit_tasks`, `local_image_edit_provider_attempts`, `local_image_edit_task_references`, `local_image_edit_adoption_events` | P3 |
| 视觉/品牌 | `visual_systems`, `visual_system_versions`, `visual_system_version_references`, `product_visual_selections`, `brands` | P3 |
| Agent | `agent_sessions`, `agent_conversations`, `agent_tasks`, `agent_turn_projections`, `agent_turn_events`, `agent_turn_executions`, `agent_turn_checkpoints`, `agent_model_invocations`, `agent_turn_effect_reconciliations`, `agent_tool_mutations`, `agent_page_context_snapshots`, `agent_workflow_run_requests` | P4 |
| 整理/运营 | `library_organization_drafts`, `library_organization_draft_revisions`, `operator_product_actions` | P5 |
| 图库沿用 | `image_gallery_entries`（Go 分支已废弃）→ **删除**，由 `media_library_assets` 取代 | P3 |

约束层：Go 分支 `constraints.go` 1500+ 行的 CHECK / PG enum / 部分唯一索引 / FK 必须 1:1 翻译为 Alembic 的 `op.execute()` DDL。

### 5.2 路由增量（41 → 241 + /v1）

前缀分布（`contracts/http-routes.json`）：`/api/v2` 68、`/api/internal` 56、`/api/v3` 38、`/api/media-library` 21、`/api/ops` 13、`/api/image-sessions` 12、`/api/settings` 11、`/api/auth` 8、`/api/account` 7、根 4、`/api/generation-queue` 1、`/api/image-session-assets` 1、`/api/oauth2-redirect` 1（FastAPI 文档遗留，Go 已移除）。

**新增 `/v1` 4 条不在封印快照内** → 需扩展 `contracts/http-routes.json` 并更新 drift 测试的例外清单（对齐 Go 分支 `routes_contract_test.go` 的 `goOpsExtras` 机制）。

## 6. 分阶段路线

每阶段独立可交付、可验收；后一阶段不依赖前一阶段的**内部结构**，只依赖其**对外契约**。

### P0 · 仓库合并与骨架（1–2 天）

**改动**
1. `flow/` 内容并入本仓库 `image-1.0.0`
2. `backend/` 换成 `origin/main` 版本
3. `web/`、`agent-service/`、`contracts/`、`evals/`、`ops/`、`release/`、`scripts/`、`justfile`、`docker-compose*.yml` 采用 Go 分支版本
4. `go/AGENTS.md` → `python/AGENTS.md`（改写为 Python 版规则）
5. 根 `AGENTS.md` / `web/AGENTS.md` / `.cursor/rules/` 采用并改写 Go 表述
6. `docs/audits/tasks/` 建立看板，第一张任务卡 = 本方案 P0
7. 旧 Vue/Node 资产移入 `legacy/vue-node/`
8. `docs/ARCHITECTURE.md` / `PRD.md` / `USER_GUIDE.md` / `ROADMAP.md` 按 Python 现状改写
9. `justfile` 的 Go 命令段替换为 Python 命令段（`go-api`→`api` 等），保留 `web-*`、`agent-service-*`、`docs-check`

**验收**
- `just docs-check` 通过（路由表与 ARCHITECTURE 一致、看板协议自洽）
- `docker compose up` 起 PG + Redis + API + Web，`/healthz` 200
- `pnpm --dir web test:run` + `just web-build` 通过（前端零改动）

### P1 · 适配层 + /v1 API + 多租户（用户指定的第一阶段）

**P1a 身份与商家**
- `merchants` / `users` / `auth_sessions` / `registration_challenges` / `password_recovery_challenges` / `merchant_members` / `api_keys`
- 邮箱注册（SMTP/IMAP 真实收发验证）、登录、改密、找回、登出、会话列表与吊销
- 成员表 CRUD + 角色矩阵 + `scope_merchant()` 改造 + 跨商 404
- 认证限流（Redis 原子固定窗口）

**P1b 九厂商适配层**
- `infrastructure/image/vendor/`：`profiles.py` / `context.py` / `request.py` / `resolve_path.py` / `resolution.py` / `capability.py`
- `vendor_model_caps` 表 + 能力矩阵落库
- `factory.py` 扩成 9 厂商 + `GenerationSpec` 映射
- `adapt` 等价物（Graph / Chat / LocalEdit 三个业务面）
- 单元测试从 JS 1:1 移植

**P1c /v1 开放 API**
- 4 个端点 + `api_keys` 鉴权 + 跨厂商模型选择 + 错误信封 + `/v1/usage` 接用量

**验收**
- pytest 全绿；`/v1/images/generations` 用真实厂商密钥打通 ≥3 家
- 21 个模型的能力矩阵与 JS 版逐字段一致（用同一份 JSON fixture 做金标准比对）
- 两个商家互相看不到对方数据（跨商 404）
- `/v1` 扣减商家额度并写 `merchant_quota_events`

### P2 · schema-v3 图引擎（最大的一块）

- 11 张 `workflow_graph_*` / `workflow_operation_groups` 表 + 约束
- Node Catalog：6 种节点类型、5 个端口角色、`accepts` 矩阵、`config_fields`、`document_actions`
- 12 个 Graph Command op + `ParseChangeSet`（`extra=forbid`）+ apply/invert + revision + stale rebase + undo/redo
- `RunScope`（graph / node / to_node / selection）+ lease（35min/5min 续租）+ generation admission
- 编译上下文（只读入边）+ 产物/artifact 不可变 + provider effect + run event SSE
- 契约：`/api/v3/products/:id/workflows/*` 全套 + 提案/确认/丢弃

**验收**
- Go 分支 `internal/graph` 的**行为测试**逐条翻译为 pytest 并通过（apply/invert/rebase/lease/recovery/编译上下文）
- 前端画布零改动可用（前端已按 Go 契约实现）

### P3 · 素材三层 + 图库 + 配方 + 交付 + 局部修 + 视觉/品牌

- 素材三层 + 变体 + `MediaObject` 校验 + 补偿删除
- 全局素材库（folder / tag / archive / provenance / revision）+ 整理 Draft
- 配方（保存 / 预览 / 应用 / 冲突）
- DeliverySpec + rendition job + adoption version/slot + 质量确认 + ZIP 导出
- 局部修（mask 几何 / provider 对账 / 采纳）
- 视觉方案版本 + 继承解析 + 品牌表

**验收**：前端 `/media-library`、`/products/:id` 的交付与配方页零改动可用

### P4 · 图片会话 + Agent 接入

- `image_sessions` 语义对齐 Go（PG 权威、候选批次、progress heartbeat、unknown 不可重试）
- `application/agent/`：12 张 agent 表 + Turn 投影 + journal + execution lease + checkpoint + effect reconcile + question/answer
- **`/api/internal/v1/*` 56 条路由 1:1 对齐**（agent-service 不改一字节）
- Agent Turn SSE + 分页补洞

**验收**：agent-service 原样启动即连上 Python 后端；`just agent-evals-live`（L1）通过

### P5 · 额度 + Operator + 评测 + release

- 额度五表 + 扣减点（graph / imagesession / localedit / agent）+ 调账 + 待对账过期
- Operator 跨商后台 + `operator_product_actions`
- L0–L6 评测接回：L0 契约测试、L1 跑真实模型、L2 改写为 pytest、L3/L5 复用 agent-service 侧
- `release/` N→N+1 升级合同（precheck → backup → pin swap → migrate → smoke）

**验收**：`just release-dry-run` + `release-upgrade` 演练通过

### P6 · 1:1 对齐验收

- `contracts/http-routes.json` drift 回归：Python 路由注册表 == 241 条 + `/v1` 4 条
- 逐能力对照表逐项打勾
- 容量与故障恢复证据（对齐 `scripts/saas_capacity/`）

## 7. 契约与测试策略

| 层级 | 基准 | Python 侧落地 |
|---|---|---|
| HTTP 路由 | `contracts/http-routes.json` | drift 测试：路由注册表 ⊇ 快照，且多出的项在显式白名单内 |
| 错误体 | `contracts/errors.md` | 内部 `{"detail":"..."}`；`/v1` 用 OpenAI 信封（新增契约文件 `contracts/openapi-v1.md`） |
| SSE | `contracts/sse.md` | 游标语义、`after` 与 `Last-Event-ID` 取大者、15s 心跳 |
| 队列 | `contracts/queue.md` | 5 个 actor 名 1:1 映射到 Dramatiq actor |
| 会话 | `contracts/session.md` | Cookie 名 `session` |
| 行为 | Go 分支的 `*_test.go` | 逐条翻译为 pytest（**这是 1:1 对齐的主要抓手**） |

**测试策略**：Go 分支 66,604 行测试是行为的权威说明。P1–P5 每阶段的验收 = 该阶段对应 Go 包的测试翻译后全部通过。

## 8. 队列与 schema 演进决策

### 8.1 队列：Dramatiq（Redis）保留，不做 River 等价

Go 分支用 River（PG 原生队列）替换 Dramatiq。Python 侧无成熟等价物，**保留 Dramatiq + Redis broker**：

- 业务终态仍以 PG 为权威（Python 版已是此模式：`image_session_generation_tasks` 为 durable 状态机）
- 5 个 actor 名 1:1 映射：`run_workflow_graph_run` / `run_image_session_generation_task` / `run_delivery_rendition_job` / `run_local_image_edit_task` / `run_agent_turn_sync`
- Redis 同时承担认证限流（与 Go 分支一致）
- 恢复语义对齐 Go 的 5 域 dispatcher（`FOR UPDATE SKIP LOCKED` + 心跳判定 + stale 复位）

**差异记录**：这是与 Go 分支唯一的机制性偏离（PG 队列 → Redis broker），必须在 ADR 中写明「语义等价、机制不同」。

### 8.2 Schema：Alembic 保留

Go 分支用 `productflow-migrate`（GORM CreateTable/AddColumn + ExtraDDL）。Python 侧保留 Alembic：

- **不逐条翻译 Go 的历史迁移**（Go 侧迁移历史在 Python 侧不存在）
- 从当前 Alembic head 出发，**按阶段生成增量迁移**，每个阶段一个 head
- 约束（CHECK / PG enum / 部分唯一索引 / FK）用 `op.execute()` 翻译 `constraints.go`
- 禁止 AutoMigrate 等价物：SQLAlchemy `create_all` 不用于生产路径

## 9. 风险登记册

| # | 风险 | 概率 | 影响 | 对策 |
|---|---|---|---|---|
| R1 | **总量超出预期**（Go 87k 行 → Python 估 130k 行） | 高 | 高 | 每阶段独立交付；P1 完成后按实际速率重新估算 P2+；P2 是最大单块，必要时按「先 Catalog + ChangeSet + apply，后 runs/lease/SSE」拆分 |
| R2 | Agent 语义漂移（unknown / lease / fencing / effect reconcile） | 高 | 高 | 以 Go 分支 `internal/agent` 测试为金标准逐条翻译；journal 纯函数层先做等价性测试 |
| R3 | 契约漂移（241 路由 + SSE + 错误体） | 高 | 高 | `contracts/` 为唯一事实源，drift 测试进 CI 必过门 |
| R4 | 多成员模型与上游已移除方向冲突 | 中 | 中 | 独立 ADR 记录设计理由；不假设能同步上游该部分 |
| R5 | 队列机制差异导致恢复语义不一致 | 中 | 中 | 恢复逻辑对齐 Go 的 5 域语义；写故障注入测试（对齐 `scripts/saas_capacity/run_fault_recovery.py`） |
| R6 | Alembic 一次性大爆炸 | 中 | 中 | 分阶段迁移，每阶段一个 head；每阶段后跑 `just api-test` |
| R7 | 前端零改动假设被打破（某路由 Python 侧行为与 Go 有细微差） | 中 | 中 | P1 起就以真实前端做契约联调（`just dev` 起全栈），不等到 P2 |
| R8 | 上游同步丢失（我们停在 Python 分支，Go 分支仍在演进） | 中 | 中 | 保留 `origin/codex/development` 为 upstream remote；定期用 diff 工具核对行为差异并回填 |
| R9 | WebP/CGO 在 Python 侧不可用 | 低 | 中 | Python 版已有 Pillow；WebP 编码用 Pillow 的 `webp` 支持验证；必要时退回 JPEG |
| R10 | 上游 Go 分支自身未完工（品牌表 `brand_table_not_ready`、满载容量未测） | 高 | 中 | 不把未完工能力当合同；1:1 对齐的是**行为语义**，不是上游的未完成状态 |

## 10. 需新建的 ADR

1. **业务后端回到 Python**（替代 ADR 0011 / 0016 的决策；说明为何弃用 Go 竖切）
2. **保留 Node agent-service**（Pi SDK 仅 Node 版；Python 重写不可行）
3. **前端复用 Go 分支 `web/`**（后端语言无关；避免重写 73,974 行）
4. **多成员账号模型**（上游已移除；本项目恢复并定义角色矩阵）
5. **`/v1` 开放 API 的鉴权与配额模型**（第三种身份：API Key）
6. **队列保留 Dramatiq + Redis**（与 Go 分支 River 的语义等价、机制差异）
7. **供应商适配层的 Python 契约**（9 厂商 / 10 模式 / 21 模型 / 模型级能力矩阵落库）

> 约定：ADR 只写**决策与理由**，不复述交付内容。当前实现事实维护在 `docs/ARCHITECTURE.md`。

## 11. 立即执行

1. 建 `docs/audits/tasks/` 看板 + P0 任务卡（`_template.md` 12 段格式）
2. P0 的具体动作按 §2 目录映射表逐条执行
3. 同步更新 `docs/ROADMAP.md`，把本方案的 7 个 ADR 列为待写

### 11.1 已完成的准备（本次会话）

- 上游已克隆到 `D:\project\productflow-upstream`（含 `origin/main`、`origin/codex/development`、`v0.1.0`）
- `D:\project\pf-main` = `origin/main` worktree（Python 底座）
- `D:\project\pf-dev` = `origin/codex/development` worktree（Go 能力全集，= 现有 `flow/`）
- `D:\project\pf-python` = `v0.1.0` worktree（历史参照）
