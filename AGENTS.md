# Repository Guidelines

## Working Method

从当前 diff 入手，扩展到与任务相关的实现、调用方和测试。进入某个包时加载该包的适用规则。会话中已经读过的文档与验证结果，在其相关输入未变时直接复用；文件、环境、归属或上下文可能变化时重新读取。

按问题读文档：`CONTEXT.md` 管领域词汇与不变量，`docs/ARCHITECTURE.md` 管归属与运行流，`docs/PRD.md` / `docs/USER_GUIDE.md` 管受影响的产品行为，`docs/ROADMAP.md` 管未完成方向。读相关章节，不把这份清单当开场检查表。`docs/adr/` 是历史档案，不作为当前设计依据，也不新增 ADR。代码与文档冲突时，判断是实现错了还是文档过时。只读审查报告差异；已授权的修复更新受影响的实现或活文档。

默认交付一个由单一主代理负责的完整可观察结果。直接交办的设计、功能、迁移或修复，其内部步骤不需要建看板单。把设计与当前实现对照阅读，大块工作先说明范围与验证方式，并在授权目标内连续推进实现、集成与验收。内部排序用一段简短的会话计划，不要求专门的规划阶段或会话日志。

设计文档拥有预期结果、关键取舍、不变量和最终验收标准。实施步骤从真实因果链推导。需要独立委派、交接、并发归属或单独冻结证据时拆分工作；紧密耦合的改动由一个交付负责人承担。这类协调需求，或用户明确要求发布、认领任务时，用共享看板 [`docs/audits/tasks/README.md`](docs/audits/tasks/README.md)。看板既有工作仍受其协议约束。长期决策与证据留在既有文档归属处，不在设计、组文档和索引之间复制实施清单。

改动落在真实因果边界上。复用既有模型、枚举、异常、查询辅助、fixture 和 UI 组件。只有在有可证明的失败模式或不变量时才加守卫或抽象。绝不把已退役的 V1 运行时行为复活成兜底路径。不加兼容垫片、双序列化器或旧数据迁移命令；残留路径直接删除。

跨层改动前先追 `input -> wire schema -> application use case -> persistence/external effect -> response -> frontend projection`。每条校验规则放到信息足够的最窄层，并在漂移会显形的那条边界上测试。改枚举、持久化 JSON 结构、路由、供应商字段或共享 UI 投影前，先搜遍所有读写方。

新增 helper、API、状态仓库、组件或常量前，搜已有实现。只在能消除重复的复杂逻辑或确立唯一真实归属时才抽抽象。删除或合同改名后，扫代码、测试、配置和文档找残留。不为已退役的结构保留读取方。

改文档时用 [`docs/README.md`](docs/README.md) 的归属表。发布、认领、阻塞、审核或关闭看板 issue 时加载 [`docs/audits/tasks/README.md`](docs/audits/tasks/README.md)，完整协调流程由它拥有。看板任务要在做任务专属调查或规划（含主代理的只读探查）之前取得已确认的所有权。直接交办同样要尊重既有文件归属与冻结的运行时资源。

## Multi-Agent Delivery

主代理拥有：

- 现场事实核查、因果分析、架构与合同决策；
- 拆分为可独立验证的实施切片；
- 代理运行期间的文件或模块独占归属分配；
- 审核每个子代理的 diff，并与并发的用户改动对账；
- 跨切片集成、删除过时路径和最终验证；
- 对用户的状态、风险与完成结论。

实施子代理一次拿一张已认领的看板任务，任务给出结果、独占范围、不变量、依赖和完成证据，格式见[任务模板](docs/audits/tasks/_template.md)。一个文件或紧密耦合的模块保持一个写者。并行切片必须写范围不冲突，输入与运行时资源冻结。有四个槽位时，主代理之外最多三个实施代理。worktree 内的提交不构成互斥。

每个执行者自审完整任务 diff 并报告证据；主代理审核每份子代理交付并协调集成。子代理交付后停下等待分配，不得 push、reset、revert，也不得宣布整体计划完成。主代理在用户授权目标内继续必要工作。需要委派或共享归属的新工作，先调整或发布其看板任务并确认归属与依赖。直接交办的内部步骤在检查冲突后可继续；一个切片完成不解除主代理对该结果的责任。超出既有授权的新目标或新动作需要用户批准。

## Project Structure & Module Organization

ProductFlow 面向 User/Merchant 边界。商家与成员模型、Operator 初始化和 SMTP 公开注册按 [`docs/PYTHON_MIGRATION_PLAN.md`](docs/PYTHON_MIGRATION_PLAN.md) 的 P1a 落地，尚未建成；当前的 Python 后端用管理员密钥门禁（`POST /api/auth/session`，Cookie `session`）。工作区切换和团队界面在当前范围之外。平台管理员通过显式指定商家的读写删 API 管理商品；完整管理界面仍在计划中。活的业务后端是 `backend/src/productflow_backend/`（FastAPI + SQLAlchemy 2.0 over psycopg + Dramatiq over Redis broker），分层为 `domain/`、`application/`、`infrastructure/`、`presentation/`，当前对外 62 个端点、8 个 router、19 张表。schema 权威是 Alembic：迁移版本放在 `backend/alembic/versions/`，`SQLAlchemy.create_all` 不用于生产路径。主 Agent 服务是 `agent-service/` 里的 Node.js/Pi 适配器；Go 版实现已移出本仓库，作为迁移能力来源留在 `origin/codex/development` 工作区。React/Vite 应用在 `web/src/`，页面在 `web/src/pages/`，共享 UI 在 `web/src/components/`，API 与类型辅助在 `web/src/lib/`。`contracts/http-routes.json` 封存 241 条路由合同快照，Python 侧以它为对照尺。包级规则在 `python/AGENTS.md` 与 `web/AGENTS.md`。已退役的 Vue/Node 资产在 `legacy/vue-node/`，它们只作适配层移植源，不参与运行时。

## Build, Test, and Development Commands

优先用根 `justfile`。其中 Go 段配方（`just go-migrate`、`just go-api`、`just go-worker`、`just go-dispatcher`、`just go-test`）仍指向已退役的 Go 运行时，由于 `go/` 目录已移出本仓库，现在执行会失败；迁移把它们改名为 Python 段（`just api-migrate`、`just api`、`just api-worker`、`just api-dispatcher`、`just api-test`）。改名落地前，每条下面都给出当下可直接运行的等价命令。

- `docker compose up -d productflow-postgres productflow-redis` — 启动本地 PostgreSQL 与 Redis。
- `just api-migrate` — 带开发环境变量应用 `backend/alembic/versions/` 里的 Alembic 迁移。生产路径不使用 `SQLAlchemy.create_all`。等价原始命令：`cd backend && alembic upgrade head`。取代已退役 Go 二进制的 `productflow-migrate` 控制台入口仍在计划中，尚未建成。
- `just api` — 运行 FastAPI 业务 API（默认本地运行时）。等价原始命令：`cd backend && uvicorn productflow_backend.main:app --port ${APP_PORT:-29282}`。
- `just api-worker` — 运行 Dramatiq worker。等价原始命令：`cd backend && dramatiq productflow_backend.workers`。worker 入口同时恢复未收尾的工作流运行与连续生图任务。
- `just api-dispatcher` — 运行业务恢复扫描器。Python 把恢复放进 worker 入口执行；独立 dispatcher 进程仍在计划中，尚未建成。
- `just api-test` — 带开发环境变量运行完整 pytest 套件。等价原始命令：`cd backend && pytest`。
- `just agent-service-install` — 按 lockfile 安装 Node.js/Pi Agent 依赖。
- `just agent-service-run` — 运行 Node.js/Pi 工作流 Agent 服务。
- `just agent-service-test` — 运行 Agent 服务测试。
- `just dev` — 停掉遗留的 API/worker/dispatcher/Agent/Web 进程，启动本地 PostgreSQL/Redis，应用迁移，然后并行运行 Python API、worker、Pi Agent 与 Web。该配方内部仍调用 Go 的 migrate 与服务配方，需要同样的改名。
- `just dev-stop` — 停掉上一次 `just dev` 遗留的 API/worker/dispatcher/Agent/Web 进程。
- `just docs-check` — 校验文档化路由、代码归属路径、本地 Markdown 链接与 issue/看板一致性。
- `just web-install` — 用 pnpm 安装前端依赖。
- `just web-dev` — 带 API 代理运行 Vite。
- `just web-build` — 类型检查、构建前端并检查包体积预算。
- `just web-e2e-live-graph` — opt-in 浏览器门：跳过 Agent 创建、跑完整图流程、用真实提示词/图片供应商。

能用现成的开发栈时用现成的。`just dev` / `just dev-stop` 之前确认它的进程或数据库没有被别的任务占用。真实供应商运行需要任务自己的凭据、预算授权和资源隔离；opt-in 命令本身不授予这些。

## Coding Style & Naming Conventions

`backend/src/productflow_backend/` 下的 Python 模块按 [`python/AGENTS.md`](python/AGENTS.md) 的包布局：模块与函数用 `snake_case`，类用 `PascalCase`，Pydantic DTO 沿用 `presentation/schemas/` 里已有的 `*Request` / `*Response` 后缀。React 组件与页面用 `PascalCase` 文件名，例如 `ProductListPage.tsx`；hook、辅助函数和 API 函数用 `camelCase`。供应商相关代码放在基础设施工厂后面，不泄漏到路由里。

## Testing Guidelines

按被改动的行为及其消费方选择验证方式。固定任务或发布合同可能要求更多验证；除非合同的拥有者在评估前改动了合同，否则保留该要求。

| 改动 | 必需证据 |
|---|---|
| 只改文档或工程约定 | 相关链接、命令、diff 与 `just docs-check`；改规则时正向与反向触发用例各走一遍。默认不做业务构建和真实运行。 |
| 本地逻辑或交互 | 因果边界上的聚焦回归，加上适用的包静态检查。 |
| 共享 wire 类型、状态机、持久化或 schema | 受影响读写方的测试与跨模块行为；schema 改动加一条聚焦的迁移回归。 |
| 布局、文案或主题 | 受影响的界面，以及 `web/AGENTS.md` 划定的相关视口、语言、主题与输入状态。 |
| 发布、容量或真实模型质量结论 | 对应的完整构建、预算、浏览器或冻结的真实评测门。局部通过不建立更大范围的结论。 |

Python 命令与 PostgreSQL 前置条件在 [`python/AGENTS.md`](python/AGENTS.md)；`backend/` 下的 `pytest` 是后端完整门。Node.js/Pi 代码改动跑聚焦测试，并用 `just agent-service-check-contracts` 检查受影响的生成合同；共享运行时改动或完整服务门用 `just agent-service-test`。产品运行时提示词与 Skill 属于行为改动，不算文档改动。Skill 改动遵循 `agent-service/.pi/skills/README.md`；真实模型评测保持 opt-in，除非任务合同要求。前端检查由 `web/AGENTS.md` 定义。代码、依赖、配置和相关环境未变时复用已有有效结果；出现新证据或输入变化时扩大或重跑检查。

## Completion

一个任务在以下条件都满足时完成：请求的产出已交付，所需行为有相称证据，完整任务 diff 与临时产物、临时进程已复查，必要的文档与获授权的交付提交已收尾。声明未验证项及其影响。只读审查与讨论以发现或决策结束，不授权文件改动。

在授权范围内连续推进实现、验证与集成，不反复请求许可。必需的检查被阻塞时，报告缺失的输入或环境，不宣布完成；可选的更大范围检查不阻塞已验证的局部结果。目标内的其它独立工作尽量做完。不为了跑绿整套测试而扩张到无关修复。停在真正的授权、依赖或资源边界；回合边界不构成停止理由。

## Commit & Pull Request Guidelines

准备本任务首次提交时加载[提交流程](.cursor/rules/module-review-commit.mdc)，规则未变且上下文完整时复用。看板交付与归档机制归任务协议所有。一份已审核的独占交付在同一回合内提交，这是本仓库的长期授权，受用户当前指示约束。不等待单独的提交请求。合并请求描述用户可见改动，报告实际验证与缺口，指出迁移和配置改动，并附相关界面截图。

## Documentation Style

正式文档、发布说明、PR 描述和贡献指南必须具体可验证。避免模板化交付文案和空洞的对比／进度套话：

- 不要用中文句式“这不是……而是……”、“不是……而是……”、“先把……打通”，或宣传式“先……再……”。
- 不要用英文句式“This is not ..., but ...”、“not ..., but ...”、“establishes the main loop”，或宣传式“first ..., then ...”。
- 需要保留真实技术顺序，例如命令顺序、迁移步骤、自动保存先于运行、故障排查步骤。
- 陈述当前事实与已验证结果；未来方向标注为未实现或计划中。

## Security & Configuration Tips

不提交 `.env`、`web/.env`、生成的存储、缓存或构建产物。密钥放在从 `.env.example` / `web/.env.example` 复制出来的文件里。运行时的数据库设置可以覆盖选定的供应商/模型选项，`DATABASE_URL`、`REDIS_URL`、`SESSION_SECRET` 和 `ADMIN_ACCESS_KEY` 只从环境变量读取。

## Repository Metadata

### Issue tracker

产品 issue 与 PRD 在 `yuqie6/ProductFlow` 的 GitHub Issues 跟踪；委派出去的执行任务（含用户独立提出的任务）共用 `docs/audits/tasks/`。本地执行任务不需要 GitHub issue。路由与交叉链接见 `docs/agents/issue-tracker.md`。

### Triage labels

分诊使用默认五标签词汇：`needs-triage`、`needs-info`、`ready-for-agent`、`ready-for-human`、`wontfix`。见 `docs/agents/triage-labels.md`。

### Domain docs

领域文档采用单一 context 布局：根 `CONTEXT.md`。`docs/adr/` 是历史档案，不作为活设计依据。见 `docs/agents/domain.md`。

### Audit task board

每个业务组只有一份文档，写它的职责、合同、门与证据。[`docs/audits/README.md`](docs/audits/README.md) 索引这些文档。合并组时把在用内容合并成一份并删除旧组文件；历史证据移进既有历史文档。组任务与用户独立任务共用 [`docs/audits/tasks/README.md`](docs/audits/tasks/README.md)，认领与冲突检查对两者都适用。

组边界按可独立验证的结果划分。组内自行排序必要的实施与验证任务，消费其它组已经交付且已固定的合同。记录真实的启动阻塞项，不假设未来接口已经存在。独立评测指冻结打分与受保护证据，每次运行不要求人工交接。运行时自进化只保留一次最终用户审批；开发任务的协调与审核仍由共享看板管。
