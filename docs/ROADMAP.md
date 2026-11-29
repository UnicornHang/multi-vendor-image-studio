# ProductFlow 迁移路线图

校准日期：2026-11-29。本文的唯一总纲是**业务后端从 Go 迁回 Python 的 P0–P6 分阶段路线**。当前实现事实以 [`ARCHITECTURE.md`](ARCHITECTURE.md) 为准，用户可做的操作以 [`PRD.md`](PRD.md) 与 [`USER_GUIDE.md`](USER_GUIDE.md) 为准，阶段范围与移植映射以 [`PYTHON_MIGRATION_PLAN.md`](PYTHON_MIGRATION_PLAN.md) 为准。任务卡在 [`audits/tasks/`](audits/tasks/README.md) 看板登记，业务组章程见 [`audits/README.md`](audits/README.md)。

上游原有的方向性条目（支付、团队、投放、视频、K8s）保留在第 9 节，统一标注「迁移完成后评估」，在 P6 收口前不占用迁移期的实现容量。

## 1. 路线总览

### 1.1 迁移的基本盘

| 项 | 结论 |
|---|---|
| 底座 | `origin/main` 的 Python/FastAPI 版 |
| 目标 | 1:1 对齐 `origin/codex/development` 的 Go 能力全集（241 条封印路由 + `/v1` 4 条） |
| 前端 | 复用 Go 分支的 `web/`（73,974 行 React 19 + React Flow + TanStack Query），零重写 |
| Agent runtime | 复用 Go 分支的 `agent-service/`（Node 22 + Pi SDK），零重写。Python 无 Pi SDK 等价物 |
| 供应商适配层 | 仓库 `legacy/vue-node/` 中的 JS 适配层（`shared/adapters/` + `server/src/adapters/`，约 800 行）移植为 Python |
| `/v1` 开放 API | Python 实现，Go 分支无此层 |
| 多租户 | 商家下多成员账号，超出上游范围（上游 2026-08 已移除成员表） |
| 计费 | 只做配额计量（内部单位），不接真实支付 |
| 队列 | 保留 Dramatiq + Redis broker，与 Go 侧 River 语义等价、机制不同 |

「全部 Python」指业务后端全 Python。三处例外是硬约束：前端是 React/TypeScript，Agent runtime 是 Node（Pi SDK 仅 Node 版），交付渲染的 WebP 编码走 Pillow 的 webp 能力。

### 1.2 阶段速览

| 阶段 | 主题 | 状态 |
|---|---|---|
| P0 | 仓库合并与骨架 | 进行中。目录合并基本完成，`go/` 移除与命令段切换未完成 |
| P1 | 九厂商适配层 + `/v1` 开放 API + 多租户 | 未开始 |
| P2 | schema-v3 图引擎 | 未开始，当前最大单块 |
| P3 | 素材三层 + 全局素材库 + 配方 + 交付 + 局部修 + 视觉与品牌 | 未开始 |
| P4 | 连续生图会话对齐 + Agent 接入 | 未开始 |
| P5 | 额度 + Operator + 评测 + release | 未开始 |
| P6 | 1:1 对齐验收 | 未开始，drift 回归与逐能力打勾在此收口 |

每一阶段独立可交付、可验收。后一阶段不依赖前一阶段的内部结构，只依赖其对外契约。

## 2. P0 仓库合并与骨架

### 2.1 范围

1. Go 分支的 `web/`、`agent-service/`、`contracts/`、`evals/`、`ops/`、`release/`、`scripts/`、`justfile`、`docker-compose*.yml` 并入本仓库并切换到 Python 命令段。
2. 根 `AGENTS.md`、`web/AGENTS.md`、`.cursor/rules/` 采用并改写 Go 表述；`go/AGENTS.md` 改写为 `python/AGENTS.md`。
3. `docs/audits/tasks/` 建立看板。
4. 旧 Vue/Node 资产移入 `legacy/vue-node/`，`shared/` 与 `server/` 的 JS 适配层作为移植源保留，移植完成后归档。
5. `docs/ARCHITECTURE.md`、`PRD.md`、`USER_GUIDE.md`、`ROADMAP.md` 按 Python 现状改写。
6. 移除 `go/` 目录。

### 2.2 验收口径

- `just docs-check` 通过：路由表与 ARCHITECTURE 一致、看板协议自洽、仓库内链接可达。
- `docker compose up` 起 PostgreSQL、Redis、Python API 与 Web，`/healthz` 返回 200。
- `pnpm --dir web test:run` 与 `just web-build` 通过，前端零改动。
- `justfile` 与 `docker-compose*.yml` 中的 Go 命令段全部替换为 Python 命令段，保留 `web-*`、`agent-service-*`、`docs-check`。

### 2.3 依赖

无前置阶段。`docs-check` 当前的 code owner 路径仍指向未并入的上游 Go 包目录，随本阶段切到 Python 路径。

## 3. P1 九厂商适配层 + `/v1` 开放 API + 多租户

### 3.1 范围

**P1a 身份与商家**：`merchants`、`users`、`auth_sessions`、`registration_challenges`、`password_recovery_challenges`、`merchant_members`、`api_keys` 七张表；邮箱注册（真实 SMTP/IMAP 收发验证）、登录、改密、找回、登出、会话列表与吊销；成员表 CRUD 与角色矩阵（`owner` / `admin` / `operator` / `viewer`）；`scope_merchant()` 改造与跨商 404；Redis 原子固定窗口的认证限流。

**P1b 九厂商适配层**：`infrastructure/image/vendor/` 的 `profiles.py`、`context.py`、`request.py`、`resolve_path.py`、`resolution.py`、`capability.py`；9 厂商 / 10 模式 / 21 模型；模型级能力覆盖落库为独立的模型能力表；`factory.py` 扩成 9 厂商并接 `GenerationSpec` 映射；Graph / Chat / LocalEdit 三个业务面各有一个适配入口；JS 侧的单元测试 1:1 移植为 pytest。

**P1c `/v1` 开放 API**：4 个端点加 `api_keys` 鉴权、跨厂商同名模型按渠道 `enabled` 与 `priority` 排序取首个、OpenAI 格式错误信封、`/v1/usage` 接用量。

### 3.2 验收口径

- pytest 全绿。
- `/v1/images/generations` 用真实厂商密钥打通 3 家以上。
- 21 个模型的能力矩阵与 JS 版逐字段一致，用同一份 JSON fixture 做金标准比对。
- 两个商家互相看不到对方数据，跨商访问返回 404。
- `/v1` 的生图请求走额度扣减路径并写入额度事件记录。
- 邮箱注册在真实浏览器与真实 SMTP/IMAP 下跑通：发码成功、邮件经 SMTP 发出并由 IMAP 收取、注册成功进入 `/products`、旧验证码重放返回 410、密码登录返回 200。

### 3.3 依赖

- 依赖 P0 的目录合并与命令段切换。
- `/v1` 的额度扣减验收依赖额度账本。额度五表在迁移方案中列于 P5，两者存在时序差：若 P5 未先行，P1 该条验收以接口返回 `insufficient_quota`（429）作为等效口径，额度扣减的正向记账留到 P5 收口。
- 跨商 404 依赖 P1a 的成员表，`/v1` 的商家作用域依赖同一张表。

## 4. P2 schema-v3 图引擎

### 4.1 范围

本阶段是单块最大的工作。

1. 11 张 `workflow_graph_*` 表加 `workflow_operation_groups`，含 CHECK、PG enum、部分唯一索引与 FK 约束层，约束用 Alembic 的 `op.execute()` 翻译。
2. Node Catalog：6 种节点类型、5 个端口角色、`accepts` 矩阵、`config_fields`、`document_actions`。
3. 12 个 Graph Command 操作加 `ParseChangeSet`（`extra=forbid`）、apply / invert、revision、stale rebase、undo / redo。
4. `RunScope`（graph / node / to_node / selection）、lease（35 分钟、5 分钟续租）、生成准入。
5. 编译上下文只读入边；产物与 artifact 不可变；provider effect；run event SSE。
6. 契约层提供 `/api/v3/products/{id}/workflows/*` 全套，加提案、确认与丢弃。

### 4.2 验收口径

- Go 分支 `internal/graph` 的行为测试逐条翻译为 pytest 并通过：apply / invert / rebase / lease / recovery / 编译上下文。
- 前端画布零改动可用。
- 契约 `/api/v3/products/:id/workflows/*` 的端点集合与 Go 分支一致。

### 4.3 依赖

- 依赖 P1 的商家作用域，使图运行带上商家归属。
- `domain/workflow_rules.py` 已有的拓扑排序与就绪判定算法可复用为实现起点。
- 前端已按 Go 契约实现画布，Python 侧行为需与前端逐条联调；这一风险从 P1 起就要用真实前端验证，不等到本阶段。

## 5. P3 素材三层 + 全局素材库 + 配方 + 交付 + 局部修 + 视觉与品牌

### 5.1 范围

1. 素材三层与变体：`MediaObject` 校验、补偿删除；`product_image_assets` 等素材表。
2. 全局素材库：9 张表，含 folder、tag、archive、provenance、revision，加整理 Draft。
3. 配方：`workflow_recipes`、`workflow_recipe_versions`、`workflow_recipe_applications` 三张表，支持保存、预览、应用与冲突。
4. 交付：`DeliverySpec`、`delivery_rendition_jobs`、`delivery_adoption_versions`、`delivery_adoption_slots`、质量确认与 ZIP 导出。预设目录为淘宝/天猫首屏 3:4（1200×1600）、京东主图 1:1（1200×1200）、Amazon 主图 1:1（1200×1200）、详情竖图 3:4（1200×1600）、场景横图 4:3（1600×1200）。交付是确定性渲染，不触发新的图片模型调用。
5. 局部修：`local_image_edit_tasks` 4 张表，含 mask 几何、provider 对账与采纳。
6. 视觉方案与品牌：`visual_systems`、`visual_system_versions`、`product_visual_selections`、`brands`，含版本继承解析。
7. `image_gallery_entries` 随全局素材库落地后删除，由 `media_library_assets` 取代。

### 5.2 验收口径

- 前端 `/media-library` 与 `/products/:productId` 的交付页与配方页零改动可用。
- 交付采用快照持久化后重跑不改变历史采用；普通未采用结果不被自动删除。
- 局部修失败不替换节点当前结果，新结果保留来源。
- 交付变体的 WebP 编码通过 Pillow 的 webp 能力探测，能力缺失时退回其它格式。

### 5.3 依赖

- 依赖 P2 的 schema-v3 图。配方保存与应用建立在活的 schema-v3 图上。
- 依赖 P1 的商家作用域，使素材库与交付按商家隔离。
- 交付渲染的 WebP 编码是三处硬边界之一，编码方案随本阶段一并验证。

## 6. P4 连续生图会话对齐 + Agent 接入

### 6.1 范围

1. `image_sessions` 语义对齐 Go：PostgreSQL 权威、候选批次、progress heartbeat、unknown 不可重试；补 `/events` SSE 端点。
2. `application/agent/`：12 张 agent 表、Turn 投影、journal、执行 lease、checkpoint、副作用对账、question/answer。
3. `/api/internal/v1/*` 56 条路由 1:1 对齐，`agent-service` 保持零改动。
4. Agent Turn SSE 与分页补洞。

### 6.2 验收口径

- `agent-service` 原样启动即连上 Python 后端。
- `just agent-evals-live`（L1）通过。
- 连续生图会话的 SSE 与前端消费代码对齐，前端进度条可用。
- Agent 的 journal、lease、fencing 与 effect reconcile 以 Go 分支 `internal/agent` 的测试为金标准逐条翻译通过。

### 6.3 依赖

- 依赖 P2 的图运行与 SSE 基础设施。
- 依赖 P3 的局部修与交付，因为 Agent 工具需要提交这三类任务。
- `agent-service` 零改动的前提是 Python 侧提供它期望的 56 条内部路由；该前提在本阶段成立前，`agent-service` 暂无可对接的后端。

## 7. P5 额度 + Operator + 评测 + release

### 7.1 范围

1. 额度五表：`merchant_quota_accounts`、`merchant_quota_holds`、`merchant_quota_events`、`quota_price_versions`、`quota_price_entries`；扣减点覆盖图运行、连续生图、局部修与 Agent 四个入口；调账与待对账过期。
2. Operator 跨商后台：`/api/ops/*` 13 条与 `operator_product_actions`。
3. 评测接回：L0 契约测试、L1 跑真实模型、L2 改写为 pytest、L3/L5 复用 agent-service 侧。
4. `release/` 的 N→N+1 升级合同：precheck → backup → pin swap → migrate → smoke。

### 7.2 验收口径

- `just release-dry-run` 与 `release-upgrade` 演练通过。
- 4 个扣减点全部记账并可对账；未知结果进入待对账，到期释放预留。
- Operator 跨商操作记录保留实际操作人、目标、时间与已确认或未知结果。
- L0–L6 评测入口全部可运行。

### 7.3 依赖

- 依赖 P1–P4 的全部业务域，因为额度覆盖四处扣减点，评测覆盖全部能力域。
- P1 的 `/v1` 额度扣减正向记账在本阶段收口。

## 8. P6 1:1 对齐验收

### 8.1 范围

1. `contracts/http-routes.json` 的 drift 回归：Python 路由注册表与 241 条封印快照加 `/v1` 4 条一致，多出的项在显式白名单内。
2. 逐能力对照表逐项打勾，覆盖 [`ARCHITECTURE.md`](ARCHITECTURE.md) §5.1 的全部条目。
3. 容量与故障恢复证据，参照 `scripts/saas_capacity/`。
4. 5 个 actor 名对齐封印：`run_workflow_graph_run`、`run_image_session_generation_task`、`run_delivery_rendition_job`、`run_local_image_edit_task`、`run_agent_turn_sync`。
5. 5 域业务恢复的 dispatcher 独立进程落地。

### 8.2 验收口径

- drift 回归进 CI 必过门。
- 逐能力对照表无未打勾项。
- 容量与故障恢复实验有可复现的运行证据。
- 前端全部页面在 Python 后端下可用，`/help` 的产品内投影与 `USER_GUIDE.md` 同步。

### 8.3 依赖

- 依赖 P0–P5 全部完成。
- 漂移白名单机制沿用 Go 分支 `routes_contract_test.go` 的做法；`/v1` 的 4 条路由不在封印快照内，需要扩展 `contracts/http-routes.json` 并更新例外清单。

## 9. 迁移完成后评估的方向

以下条目来自上游产品方向，保留在路线图里以便在 P6 之后重新排序。迁移期不实现，也不作为 P0–P6 的验收前置。

| 方向 | 上游原始设想 | 迁移后评估要点 |
|---|---|---|
| 支付与结算 | 公开收费站点的套餐、支付确认、订单、退款与对账 | 当前的额度计量只做内部单位。真实支付需先固定币种与最小单位、webhook 验证、幂等与乱序对账合同，且不能凭浏览器支付成功页入账 |
| 团队与多组织 | 工作区切换、成员邀请、Owner/Editor/Viewer 团队角色 | 本项目在 P1 恢复并扩展成员模型，角色矩阵为 `owner` / `admin` / `operator` / `viewer`。工作区切换与多组织仍不实施，公共风格市场、跨商家分享与自动推荐需要独立的权限与许可合同 |
| 投放与渠道发布 | 一键发布到电商平台与广告平台 | 当前以文件交付为边界。平台预设是版本化规格建议，不承诺平台审核通过。自动发布需要各平台的凭证托管与审核责任边界 |
| 视频生成 | 短视频链路与视频编辑 | 当前只做静态图。视频属于独立的执行链与交付格式，排在图像链路收口之后 |
| Kubernetes / Helm 编排 | 多副本与多主机部署 | 首版交付形态是单主机 Compose。多副本需要共享媒体一致性与支持范围证据，不能因为 staging 起了两个 API 就宣称横向扩展已完成 |

其它保留的方向性条目：对象存储作为第二种部署合同、商家自带 provider 密钥、小批量参数化生产、多语种布局适配、服装等高风险类目的专门链、自进化的完整有效开发包。它们各自在 [`audits/`](audits/README.md) 的业务组章程中维护。

## 10. 风险登记册

| # | 风险 | 概率 | 影响 | 对策 |
|---|---|---|---|---|
| R1 | 总量超出预期（Go 87k 行 → Python 估 130k 行） | 高 | 高 | 每阶段独立交付；P1 完成后按实际速率重新估算 P2+；P2 是最大单块，必要时按「Catalog + ChangeSet + apply，后 runs/lease/SSE」拆分 |
| R2 | Agent 语义漂移（unknown / lease / fencing / effect reconcile） | 高 | 高 | 以 Go 分支 `internal/agent` 的测试为金标准逐条翻译；journal 纯函数层先做等价性测试 |
| R3 | 契约漂移（241 路由 + SSE + 错误体） | 高 | 高 | `contracts/` 是唯一事实源，drift 测试进 CI 必过门 |
| R4 | 多成员模型与上游已移除方向冲突 | 中 | 中 | 独立记录设计理由；不假设能同步上游该部分 |
| R5 | 队列机制差异导致恢复语义不一致 | 中 | 中 | 恢复逻辑对齐 Go 的 5 域语义；写故障注入测试，参照 `scripts/saas_capacity/run_fault_recovery.py` |
| R6 | Alembic 一次性大爆炸 | 中 | 中 | 分阶段迁移，每阶段一个 head；每阶段后跑 `just api-test` |
| R7 | 前端零改动假设被打破 | 中 | 中 | P1 起就以真实前端做契约联调，不等到 P2 |
| R8 | 上游同步丢失 | 中 | 中 | 保留上游分支为 remote；定期用 diff 工具核对行为差异并回填 |
| R9 | WebP 编码在 Python 侧不可用 | 低 | 中 | Python 版已有 Pillow；用 `PIL.features.check("webp")` 探测后决定扩展名，能力缺失时退回其它格式 |
| R10 | 上游 Go 分支自身未完工 | 高 | 中 | 不把未完工能力当合同；1:1 对齐的是行为语义，不是上游的未完成状态 |

## 11. 文档归属

- [`docs/adr/`](adr/) 是**历史决策档案**，按历史追溯需要读取，不作为修改前置或当前设计依据，本轮不新增 ADR。已有 ADR 的编号与文件名索引维护在 [`docs/README.md`](README.md)。
- 当前实现事实维护在 [`docs/ARCHITECTURE.md`](ARCHITECTURE.md)，含「迁移状态」对照表。
- 阶段范围与移植映射维护在 [`docs/PYTHON_MIGRATION_PLAN.md`](PYTHON_MIGRATION_PLAN.md)。
- 任务卡与认领状态在 [`docs/audits/tasks/`](audits/tasks/README.md) 看板；业务组章程在 [`docs/audits/README.md`](audits/README.md)。
- 许可为 MIT（[`../LICENSE`](../LICENSE)），本轮不改变许可，也不设立企业授权收费方案。产品名保持 ProductFlow。
