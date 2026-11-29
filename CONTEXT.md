# ProductFlow Context

> **迁移状态**：本文定义领域词汇与稳定不变量，业务后端正在从 Go 迁回 Python。词汇表按目标领域模型给出，跨迁移保持稳定；每条涉及实现的表述标注它在 Python 侧的当前状态：**已具备**指 `backend/` 已验证落地，**目标态，尚未实现** 指该机制只在 Go 版存在、待 P0–P6 分阶段补齐。阶段与能力对照见 [`docs/PYTHON_MIGRATION_PLAN.md`](docs/PYTHON_MIGRATION_PLAN.md) 与 [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) §5。

## Product

ProductFlow 是电商视觉素材工作台。用户上传真实商品参考图，指定要产出的图片类型与数量，工作台在可编辑的活图（live graph）上编排生成，产出商品主图、卖点图、规格图、SKU 图、场景图与细节图，并按渠道要求导出交付规格。

目标产品形态是自托管、多商家 SaaS，项目方也以运营服务商形态部署。每个普通账号自有一个商家；平台管理员通过显式目标商家授权跨商操作商品。

Python 侧当前状态：账号体系尚未建立，鉴权是单一 `admin_access_key` 门禁加 `session` cookie，会话里只有 `is_authenticated` 标记；`merchants`、`users`、`merchant_members`、`auth_sessions`、`registration_challenges`、`password_recovery_challenges` 属于 P1 范围，**目标态，尚未实现**。商家隔离、成员角色矩阵、额度计量与 Operator 跨商后台同属目标态。

当前实现是快速开发期的基线，没有商业商家用户。稳定版前允许破坏性变更，不设通用兼容窗口与双运行时；跟随该基线可能需要重建数据库与 storage。首个稳定版起，支持的**经营数据** N→N+1 升级走 [`release/README.md`](release/README.md) 的合同（precheck → backup → pin swap → migrate → smoke；migrate 失败停止应用层并回滚到升级前备份）。该合同不覆盖已退役的 V1/v2 与实验数据。

界面的语言与主题属于账号；商家命名属于商家本身。停用商家不关闭个人资料、密码与会话管理。

## Online Flow

1. `/products/new` 是唯一的商品创建入口。
2. 图片类型初始未选。选中一个类型时其数量初始化为 2；「应用推荐套图」补齐封面 2、卖点 4、规格 1、SKU 1、场景 1、细节 1，且不覆盖已选类型的数量。
3. 每个选中类型的数量在 1 到 6 之间，计划产出图片总数不超过 30。
4. 用户上传 1 到 6 张通过校验的参考图，并应至少包含一张能识别真实商品或权威商品渲染的图。后端确定性校验数量、归属、字节数与媒体格式；语义充分性属于 Agent 与用户复核责任。
5. Agent-first 创建可以从只有名称的商品开始。
   - 持久化 Product、一张活的 schema-v3 图、一个商品归属的 `AgentSession` 与一个商品作用域的 `AgentConversation`。仅有名称的图含一个 `product_source` 节点；表单齐备的图与直接创建用同一份模板。
   - 创建过程不产生 `WorkflowDraft`、onboarding `AgentTask` 或自动 Turn。商品 intake（图片类型、数量、参考素材 id）挂在 Product 上。
   - 用户在该对话里上传 1 到 6 张参考图并用文字点名图片类型，Agent 用 `finalize_product_intake_v1` 落库。该写入从与表单创建相同的摄影/信息图模板展开仅有名称的出生图（每个产出类型一个组 + 一个提示词节点 + N 个图片节点）。后续改图走 Graph Command 的操作名，封闭的操作表由 Agent 工具 JSON Schema 与 `ops_parse` 共同拥有（`create_node`、`connect_nodes` 等）。
   - 创建表单仍可先收集类型与文件作为捷径，也是直接创建的必选路径。直接创建持久化商品、参考图与 schema-v3 图，不建对话。创建页可调用提示词 provider 对上传参考图起草 `source_note`；返回的 `fields` 变成可编辑规格表，照片未显示的值保持空值留给用户填写。
   - 打开画布 Agent 侧栏时若尚无会话则挂接商品归属会话。缺图片类型或参考图不阻断 Agent Turn。
   - `AgentSession` 是较长期的交流容器。画布会话归属一个商品，全局 Dock 会话不归属商品。Turn runtime 仍使用对话投影。
6. Agent 询问缺失事实，并应用或提出图 ChangeSet。它可以建议计划变更，不能静默改动已确认的用户选择或事实。商品工作流的 Agent 不能提出、确认或持久化 `WorkflowDraft`。
7. 直接创建与 Agent-first 创建都在创建事务里持久化一张活的 schema-v3 图。工作台在持久化后读图；图的组装不在浏览器里增量完成。
8. 关闭或从未打开 Agent 对话时，添加、连线、检查、运行、撤销与配方保持可用。Turn 的 `running` / `unknown` / `failed` 不锁画布。
9. 同一个商品归属的 Agent 对话在商品工作台里与可编辑工作流并行。Agent 检查、解释、应用一条可逆 ChangeSet 或提出多节点 ChangeSet，并可以请求运行。商品 Goal 是显式的 `AgentTask`，由用户在可运行的图上发起。Turn 或 `WorkflowGraphRun` 结束不把 Goal 标记为完成；由用户标记完成。

以上流程整体属于**目标态，尚未实现**。Python 侧当前落地的是其中的商品主链路与旧 DAG 工作流切片（见 [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) §2.3），Agent-first 创建、活图与 Goal 托管环尚未接线。

## Authorities

- PostgreSQL 是商品、事实、素材、素材整理 Draft 版本、工作流、配方、供应商配置与业务作业状态的权威。
- PostgreSQL 同时是 Agent Turn 事件 journal（`agent_turn_events`）的权威。Node.js / Pi 适配器拥有自己的 session 文件用于模型 loop；这些文件不是持久化业务权威，也不证明后台恢复、副作用对账或多实例抢占。Node 重启恢复只确认或排空可证明的 WAL 前缀。
  - Python 侧当前状态：`agent_turn_events` 表与 journal 投影**目标态，尚未实现**（P4）。Python 侧现有的等价机制是 `image_session_generation_tasks` 的 durable 任务表，语义相同：PostgreSQL 持有业务终态，Dramatiq 只负责投递尝试。
- 在途执行失去后的唯一终态作者是租约过期扫描。停等输入（`requires_input`）与待确认（`awaiting_confirmation`）保持停等，不被误标 `unknown`。无法证明的结果保持 `unknown`。
  - Python 侧当前状态：租约与 fencing 机制**目标态，尚未实现**；Python 侧以 `is_retryable` 与恢复扫描的 `reset_stale_running` 表达同类语义。
- ProductFlow 保存 Agent 状态的 Web 投影。PostgreSQL journal 写入增量折叠活动 Turn 状态与 `output_text` / `thinking_text` / `tool_steps` 列表摘要；Turn 读取与 start/resume worker 不从 Node session 快照刷新这些字段。对话渲染回放 Turn journal，PostgreSQL 不重建第二份模型 transcript。
  - `agent-service` 侧归属：`runtime-manager.ts` 拥有进程调度，`runtime-scope.ts` 拥有合同校验，`turn-runtime.ts` 拥有租约绑定的执行与提问/终态编排，`runtime-journal.ts` 与 `journal-publisher.ts` 提供 journal 线格式与 ACK 边界，`tool-step-projection.ts` 提供有界 UI 摘要，`pi-runtime.ts` 拥有单 Turn 的 Pi session / model / chunk / Skill / Tool 适配。
- `AgentTask` 在一个 `AgentSession` 下保存一个业务目标与一次任务专属运行。持久化的运行身份列是 `harness_run_id`。商品工作流对话上，Turn 或图运行的成功、失败、取消或 `unknown` 让任务停在 `waiting_user` 且 `waiting_reason=goal_loop`；只有用户的完成/取消端点结束 Goal。读路径的图运行同步不能覆盖这些用户持有的状态。`AgentTurnProjection` 可以指向一个任务与一个有界的 `AgentPageContextSnapshot`。路由变化更新后续 Turn 的环境上下文，不改写任务目标。
- `MediaObject` 标识不可变的媒体字节。`MediaLibraryAsset` 标识一个全局素材库资产及其来源。`ProductImageAsset` 标识商品命名空间内的一张图片。`WorkflowMediaLibraryAsset` 记录工作流使用关联，不持有另一份媒体副本。
- 工作流节点与封面引用 `ProductImageAsset` id，不引用 storage 路径或平行数组下标。
- 已退役的 V1/v2 源行、归档与切换门不是产品权威。不要为它们新增读取器、重建或升级路径。

Python 侧当前落地的权威边界：`products`、`source_assets`、`creative_briefs`、`copy_sets`、`poster_variants`、`product_workflows`、`workflow_nodes`、`workflow_edges`、`workflow_runs`、`workflow_node_runs`、`image_sessions`、`image_session_assets`、`image_session_rounds`、`image_session_generation_tasks`、`image_gallery_entries`、`provider_profiles`、`provider_bindings`、`app_settings`、`user_canvas_templates` 共 19 张表；媒体字节在本地磁盘，数据库只存相对路径与元数据。

## Workflow Invariants

本节描述 schema-v3 活图的领域模型，它是迁移的目标形态，也是跨迁移保持稳定的不变量集合；各项约束在 Python 侧随 P2 起逐条落地。

- 唯一在线工作流 schema 是版本 3，存放在 `workflow_graphs`。
  - Python 侧当前状态：**目标态，尚未实现**（P2）。Python 侧现有的 `product_workflows` / `workflow_nodes` / `workflow_edges` 是旧 DAG 形态，作为对照实现保留，schema-v3 落地后不复活。
- Node Catalog 拥有连接规则与可编辑配置键。ChangeSet 的 `config` 不能引入未登记的键或已退役的计划键。Catalog 字段声明 `affects_digest` 与 `required`。图片摘要不含 `delivery_spec`。
- 拓扑动词（`create_node`、`connect_nodes` 及其余 Graph Command 操作）由 Agent 工具 JSON Schema 与 `ops_parse` 拥有；Skill 与 Context 散文不复述第三套矩阵。
- 节点类型为 `product_source`、`image_asset`、`creative_brief`、`visual_system`、`image_prompt`、`image_generation`。
- 处理节点按 Catalog 的 `accepts` 角色暴露一个有名字的输入端口；React Flow 的 handle id 等于持久化的 edge `role`。连接检查只看类型、基数与环；就绪是运行时检查。
- `creative_brief`、`visual_system`、`image_prompt` 在 `config_json` 里保留一份已发布文稿。内容节点的 `document_origin`（`seed` | `generated` | `authored`）是 `workflow_graph_nodes` 上的一列。模板创建是 seed；检查器可见字段保存成为 authored；生成后采用通过 ChangeSet 写成 generated。Fill cook 只对 seed 文稿调用提示词 provider。`image_generation` 消费活的 `config.prompt` 文稿；产物是运行血缘，不是编译门。运行内容节点不触发下游图片节点。检查器与 Agent 的 `update_node_config` 在 `base_graph_revision` 落后时仍能落地，前提是中间历史没有改过该节点；同节点丢失更新保持 409。
- `image_asset` 节点恰好绑定一个商品图片素材。绑定与下游 `reference` 边是两件事。
- 一张计划产出的图片由一个可运行的图片节点表示。重跑更新它的当前素材，先前结果保留在素材库与运行历史里。
- 商品事实、视觉方案、提示词、配方与执行输入保留被先前运行使用的不可变版本。
- `GenerationSpec` 描述模型生成意图。provider 生效参数与实测输出单独可观测。
- `DeliverySpec` 描述确定性的交付渲染工作。改变交付尺寸或格式不触发图片模型调用，也不替换已生成的源图。
- 画布分组是一层视觉分组。它们没有执行状态、端口、嵌套、运行、取消或重试行为。产出图片类型持久化为一个组，含一个提示词节点与 N 个图片节点；证据类型持久化为未绑定的 `image_asset` 占位。
- 图编译器的运行时输入只包含经目标节点的入边抵达的事实、参考、创作要求与视觉指引。断开一条边会移除该输入；编译器不扫描图的其他部分。
- 运行作用域为 `graph`、`node`、`to_node`、`selection`。`force` 只在 `node|to_node|selection` 且显式给出目标时有效。镜头「运行此场景」与「重试失败节点」各提交一次 `selection` 运行。
- 一张图同时最多有一个 `running` 的 `WorkflowGraphRun`；后续提交进入 FIFO 排队，出队时再快照。相同作用域与相同目标的重复请求合并。
- 节点运行状态为 `queued|running|succeeded|failed|unknown|skipped|cancelled`。摘要未变或被冻结的节点以 `skipped` 结束，并对下游计为就绪。取消写入 `cancelled`。
- 一个 `WorkflowGraphRun` worker 可以同时对互不依赖的处理节点调用 provider，受 `generation_max_concurrent_tasks` 限制。无依赖路径上的失败或 `unknown` 节点不影响其兄弟节点；失败或 `unknown` 处理节点的下游标记为失败。取消运行仍会停掉剩余的 queued 与 running 节点。
- 创建期上传绑定为 role 为 `product_identity` 的 `image_asset` 节点。该 role 字符串就是发给提示词与图片 provider 的用途值。
- 配方只由用户从活的 schema-v3 图上显式保存产生（整图、分组或选区）。把配方应用到另一个商品时，先预览将要出现的节点与边，再由一次确认通过 Graph Command 写入该商品的活图。整图配方不能合入已有活图的商品；片段配方合入已有 v3 图或返回明确冲突。配方不保存商品身份、绑定素材、生成结果或媒体字节。

Python 侧当前落地的对应切片：`domain/workflow_rules.py` 已实现拓扑排序、就绪节点判定与选区执行计划，节点类型为 `product_context`、`reference_image`、`copy_generation`、`image_generation`（`domain/enums.py` 的 `WorkflowNodeType`），与上表的目标节点类型集合不同，属于旧 DAG 形态。

## Product Image Invariants

- 上传、工作流结果、显式的图片会话附件与交付渲染都使用统一的媒体模型。
- 商品图库保存当前与历史的全部商品图片结果；商品不自动给成功图片标记 reject/draft 状态。
- 系统目录是查询投影。用户文件夹只有一层深，不替代系统分类。
- 删除用户文件夹只移除组织关系。它不删除素材，也不破坏节点、封面、血缘或交付引用。
- 商品作用域的 Agent 只列有界的商品图库元数据，只检视被选中的图片。全局 Agent 对全局库与工作流子库保持同一边界；任何 Agent Turn 都不接收整库。
- 商品封面是展示元数据。改变封面不改变商品事实，也不改变工作流参考绑定。

Python 侧当前落地：`source_assets` 区分原始主图、参考图与处理后商品图；`poster_variants` 承载商品主图与促销海报两种海报品种；素材字节存本地磁盘，`original` / `preview` / `thumbnail` 三档变体由 Pillow 派生。三层素材模型（`MediaObject` / `ProductImageAsset` / `MediaLibraryAsset`）**目标态，尚未实现**（P3）。

## Gallery And Library Terms

- 收藏画廊是连续生图结果的收藏视图。它保存一条图片结果引用，并展示该结果所属轮次的提示词、尺寸、模型、供应商与候选信息；它是收藏视图，不承担提示词参数库的职责。
- 工作流子图库是全局图库的工作流作用域关联与使用集合。`WorkflowMediaLibraryAsset` 只保存关联；工作流节点、封面、参考绑定与交付血缘使用稳定的工作流侧图片身份，并可追溯到全局素材身份，不复制媒体字节。
- 全局图库限同一商家，是跨会话、可归档、可跨工作流复用的长期图片集合。`/media-library` 是全局入口。
- 配方库保存可复用的工作流结构与配置，与收藏画廊用途不同，也不保存商品图片或生成结果。
- 工作流生成后仍然是用户可以直接编辑与执行的生产工具。关闭或从未打开 Agent 对话时，添加节点、连线、检查器、绑定、运行、取消、重试、撤销与配方保持可用。Turn 的 `running` / `unknown` / `failed` 不锁整张画布。Agent 写入与人写入走同一套 Graph Command；人可以立刻继续改刚被 Agent 改过的节点。Agent 可以辅助配置、检查、批量安排与解释执行结果，它不取代工作流画布、运行按钮、节点重试与人工选择。
- `WorkflowGraphRun` 是独立的业务执行记录。用户从工作流页面点击执行可以直接创建它，无需先创建 Agent Session 或 Agent Task；Agent 代为请求执行时同样复用工作流业务约束。
- Agent Session、Agent Task、`WorkflowGraphRun` 与图片生成会话分别表达长期交流、业务目标、工作流执行与连续生图，四者职责不合并；合并只能通过新增领域对象完成，不能靠重命名现有对象。
- Agent Session 与 Agent Task 保存有界的 operational summary 供 Dock、列表与恢复索引使用；`agent-service` 的 Pi session 文件保存模型 loop 与 compaction 所需的运行时状态。合帧后的 journal（含 `text.chunk`）先写入 PostgreSQL `agent_turn_events`，浏览器对话 SSE 由后端鉴权并只读该表；`agent-service` 不提供本地事件流端点。终态与断线重连走同一 PG 游标回放。控制面走 `GET /api/v2/agent-control/events`。

Python 侧当前落地：`image_gallery_entries` 表与 `/api/gallery` 端点实现的是收藏画廊（引用连续生图生成资产，不复制图片文件）。全局素材库、三层素材模型与 `WorkflowMediaLibraryAsset` **目标态，尚未实现**（P3）；旧的 `ImageGalleryEntry` 在目标态由 `media_library_assets` 取代。

## Mainline Scope

当前主线是迁移期：Python 侧以 P0–P6 分阶段补齐封印路由与目标能力，每阶段独立可交付、可验收，后一阶段只依赖前一阶段的对外契约。

- **P0** 仓库合并与骨架；**P1** 适配层 + 开放 API + 多租户；**P2** schema-v3 图引擎；**P3** 素材三层 + 图库 + 配方 + 交付 + 局部修 + 视觉/品牌；**P4** 图片会话对齐 + Agent 接入；**P5** 额度 + Operator + 评测 + release；**P6** 1:1 对齐验收。阶段细节见 [`docs/PYTHON_MIGRATION_PLAN.md`](docs/PYTHON_MIGRATION_PLAN.md)。
- 迁移期的行为权威是 `contracts/` 下的封印快照与 Go 分支的测试。Python 侧的路由注册表相对 `contracts/http-routes.json` 的偏差必须落在显式白名单内，drift 回归进 CI。
- 队列机制保留 Dramatiq + Redis broker，业务终态仍以 PostgreSQL 为权威；与上游的 PostgreSQL 原生队列属语义等价、机制不同。5 个 actor 名按封印契约对齐。
- **retired 的 V1/v2 形态不复活**。已退役的 V1/v2 编辑器与执行器、`WorkflowDraft` 写入、归档/切换门、画廊回填与旧 JSON 读取器都不是产品需求。不要为这些已退役范式新增兼容层、双序列化或迁移命令，残留路径直接删除。该禁令不涉及首个稳定版起的经营数据 N→N+1 升级路径（`release-upgrade`），其合同见 [`release/README.md`](release/README.md)。
- 迁移期不提供双运行时。Go 代码树不并入仓库，作为待移植的能力来源与对照。

## Documentation Map

- [`docs/README.md`](docs/README.md): 文档归属与写作规则。
- [`docs/PRD.md`](docs/PRD.md): 当前用户侧产品合同。
- [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md): 页面操作；`web/src/pages/HelpPage.tsx` 是产品内投影，两处共享内容在同一次交付里同步。
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): 当前实现结构与数据流，含 §5 迁移状态对照表。
- [`docs/PYTHON_MIGRATION_PLAN.md`](docs/PYTHON_MIGRATION_PLAN.md): 迁移目标形态与 P0–P6 分阶段路线。
- [`docs/ROADMAP.md`](docs/ROADMAP.md): 尚未成为产品事实的方向。
- [`docs/adr/`](docs/adr/): 历史决策档案，只作历史追溯用途，不作为当前设计依据；不再新增 ADR。当前运行形态以 [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) 为准。
- [`docs/audits/tasks/`](docs/audits/tasks/): 内部任务看板，任务文件是状态与交付合同的权威。
- [`AGENTS.md`](AGENTS.md)、[`web/AGENTS.md`](web/AGENTS.md): 怎么改这个仓库。

代码、测试、迁移与运行时行为是当前实现事实的最终来源。文档与它们不一致时，修正文档。
