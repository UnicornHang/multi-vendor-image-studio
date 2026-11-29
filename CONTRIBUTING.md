# 贡献 ProductFlow

[中文](CONTRIBUTING.md) | [English](CONTRIBUTING.en.md)

感谢你考虑为 ProductFlow 贡献代码、文档或问题反馈。ProductFlow 定位为开源自托管项目，优先保证本地可运行、文档真实、数据和密钥边界清晰。

本仓库当前处于**业务后端架构迁移期**：后端从 Go 迁移到 Python / FastAPI，迁移合同见 [docs/PYTHON_MIGRATION_PLAN.md](docs/PYTHON_MIGRATION_PLAN.md)。本文描述的路径、命令与门禁按迁移期现状书写。

## 开始前

首次了解或配置项目时，参考 `README.md` 的定位和启动说明。日常修改遵循 [AGENTS.md](AGENTS.md)，按任务读取材料，已读且未变化的上下文可复用：

- 后端修改读取 [python/AGENTS.md](python/AGENTS.md) 的分层、依赖方向与合同约定，并检查相关实现与测试。前端修改读取 `web/AGENTS.md`。
- 涉及领域或产品语义时查 `CONTEXT.md`、`docs/PRD.md` 的相关定义；不清楚代码归属时查 `docs/ARCHITECTURE.md` 对应章节。
- 编辑文档时查 `docs/README.md` 的职责；未完成方向写在 `docs/ROADMAP.md`。`docs/adr/` 只用于历史追溯。
- 已归档的 Vue 3 + Express 工作台在 `legacy/vue-node/`，用于对照与适配层移植源，不在主线继续开发。
- 不要提交 `.env`、`web/.env`、storage、缓存、构建产物、日志或本地数据库 dump。

## 本地开发

```bash
cp .env.example .env
cp .env.dev.example .env.dev
cp web/.env.example web/.env

cd backend && uv sync --extra dev      # 没有 uv 时：python -m venv .venv && pip install -e ".[dev]"
source backend/.venv/bin/activate       # Windows: backend\.venv\Scripts\activate
```

`just` 配方通过 `scripts/with_dev_env.sh` 调用 PATH 上的 `python3` / `python`，先激活虚拟环境，配方才会用到装有项目依赖的解释器。

```bash
docker compose up -d productflow-postgres productflow-redis
just web-install
just agent-service-install
just dev
```

`just dev` 停止残留进程、启动 PostgreSQL 与 Redis、应用迁移，然后并行拉起 API、worker、Agent service 与 Web。分开运行时：

```bash
just migrate
just api
just worker
just agent-service-run
just web-dev
```

`just web-dev` 把 `/api/` 代理到 `http://127.0.0.1:${APP_PORT:-29282}`。默认 `mock` provider 不需要真实 API key。

不用 `just` 时，Python 侧的直接命令是：

```bash
cd backend && uv run --extra dev alembic upgrade head
cd backend && uv run --extra dev uvicorn productflow_backend.main:app --host 127.0.0.1 --port 29282 --reload
cd backend && uv run --extra dev dramatiq productflow_backend.workers
```

## 代码所有权

仓库采用**一个文件或紧密耦合模块一个写者**的所有权模型（见 [AGENTS.md](AGENTS.md) 的 Multi-Agent Delivery 一节）。具体规则：

- 并行切片之间不得有相交的文件写入范围，也不得触碰对方的冻结输入与运行资源（共享 provider 设置、数据库、worker 进程、采证目录）。
- 一处改动牵涉的紧耦合模块保留在同一交付里，不按文件数量或前后端边界机械拆分。
- 共享工作区只有一个指定 Git 写者，默认是主代理；子代理不自建认领 commit，也不 push、reset、revert。
- 看板任务的所有权以任务文件与看板登记为准，登记本身不产生提交。
- 提交前用 `git status --short` 核对实际改动与提交归属。

## 看板协议

仓库内的公共任务池在 [docs/audits/tasks/](docs/audits/tasks/README.md)，业务组章程与职责裁定在 [docs/audits/README.md](docs/audits/README.md)。

- 任务文件是状态与交付合同的权威，看板表格是同步索引，`just docs-check` 校验两处一致。
- 任务生命周期：`开放 -> 认领 -> 完成 -> archive`。认领、范围调整、阻塞与交接都即时同步两处，不单独提交状态记录。
- 认领是任务级分析的前置条件，包括只读调查。认领前只读协作规则、看板与候选任务包，用来做冲突检查。
- 完成前必须具备任务合同要求的验证证据；缺凭据、未执行或无效运行不能记为完成。
- 关闭时把任务移入 `archive/`、更新看板与归档索引，跑 `just docs-check`，把成果、测试、必要活文档与归档合为一次交付提交。
- 直接交办的修复、设计实现与只读调查无需建单，但仍要尊重已登记的写入范围与冻结资源。

## 常用检查

按 [AGENTS.md 的验证矩阵](AGENTS.md#testing-guidelines) 选择检查。局部逻辑改动运行贴近触发点的回归；共享合同、持久化和跨模块改动扩大到相关读写方。必需验证与可选扩大检查分别记录。

提交前要跑的门：

| 门 | 命令 | 说明 |
|---|---|---|
| 本地完整门禁 | `just gate` | 依次执行 `docs-check`、`api-test`、`web-test`、`web-lint`、`web-build` |
| 文档门 | `just docs-check` | 校验文档索引、路由表、看板同步与仓库内链接 |
| 后端门 | `just api-test` | 完整后端测试；聚焦单文件用 `just api-test-file <path>` |
| 前端门 | `just web-test`、`just web-lint`、`just web-build` | `web-build` 含包体预算 |
| Agent 门 | `just agent-service-test` | Agent 服务测试；合同产物用 `just agent-service-check-contracts` |

`just api-test` 在没有 `DATABASE_URL` 时跳过需要 PostgreSQL 的用例；当前 `backend/tests/conftest.py` 用每测试独立的 SQLite 文件。真实供应商门是显式 opt-in：`just api-test-live-providers`。

真实 provider、容量和固定模型评测按任务合同或所作声明触发，需具备相应环境、授权和资源隔离。报告实际命令、结果及未验证项；通过局部检查不代表完整发布门禁通过。完成标准见 [AGENTS.md](AGENTS.md#completion)。

## 文档风格

正式文档、发布说明、PR 描述和贡献说明应保持具体、可验证，避免模板化交付腔：

- 不使用“这不是……而是……”“不是……而是……”这类空泛对比句。
- 不使用“先把……打通”或宣传式“先……再……”脚手架来包装进度。
- 英文文档不使用 “This is not ..., but ...”“not ..., but ...”“establishes the main loop” 或宣传式 “first ..., then ...”。
- 可以保留真实技术顺序，例如命令执行顺序、迁移步骤、自动保存后运行、故障排查步骤。
- 写当前事实和已验证结果；未来方向要明确标为未实现或计划。

## 代码约定

- 业务后端按能力域竖切，代码在 `backend/src/productflow_backend/`，分 `domain/`（纯业务规则）、`application/`（用例编排）、`infrastructure/`（DB、供应商、存储、队列）、`presentation/`（FastAPI 路由与 DTO）四层。依赖方向自外向内，`domain/` 不引入框架。详细约定见 [python/AGENTS.md](python/AGENTS.md)。
- 供应商 SDK 调用留在 `infrastructure/image/` 与 `infrastructure/text/`，路由不直接调用供应商。
- 前端 API 请求集中在 `web/src/lib/api.ts`，DTO 类型集中在 `web/src/lib/types.ts`。
- 数据库 schema 变更走 Alembic 迁移（`backend/alembic/versions/`），约束用 `op.execute()` 补齐；生产路径不使用 `create_all`。
- 涉及上传、storage、secret、provider key 的改动要优先考虑安全边界。

## 提交和 PR

建议一个 PR 聚焦一个主题。PR 描述请包含：

- 用户可见变化。
- 关键实现说明。
- 是否包含迁移或配置变更。
- 已运行的验证命令和结果。
- UI 变更截图或录屏（如适用）。

正式版本 tag 使用 annotated tag，并写中英双语说明。tag message 应包含版本定位、主要包含内容、已验证命令和明确边界；不要把一次性的发布准备清单写进仓库文档。建议格式：

```text
ProductFlow vX.Y.Z

中文：
<一句话版本定位>

包含：
- ...

已验证：
- ...

边界：
- ...

English:
<One-sentence release positioning>

Includes:
- ...

Verified:
- ...

Boundaries:
- ...
```

## 工程知识位置

`AGENTS.md` 保存仓库和分层工程约束，`CONTEXT.md` 保存当前领域边界。`docs/adr/` 是历史档案。产品需求与 PRD 使用 GitHub Issues；委派执行任务的合同和状态由 [本地公共任务池](docs/audits/tasks/README.md) 中的任务文件维护，看板是同步索引。直接修复不强制建单，Git 状态用于检查实际改动和提交归属。
