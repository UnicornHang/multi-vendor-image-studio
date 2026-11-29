# 任务：Python 后端迁移 P0 · 仓库合并与可运行骨架

状态：完成
类型：实现
认领者：主代理-python-migration
认领于：2026-11-29T00:00:00+08:00
完成后可拆：无

任务合同以本文件为准；认领、阻塞、审核与关闭遵循 [Issue 协议](README.md)。

## 问题来源

用户决定把本仓库改造成 ProductFlow 形态的电商商品素材工作台，并明确选定**以 ProductFlow 的 Python 版为主干、1:1 对齐 Go 分支的能力全集**。

合并前的仓库状态是 Vue 3 + Express 的多厂商生图工作台（`server/` `web/` `shared/` `legacy/`），与目标形态无技术栈交集。上游同时维护两条线：`origin/main` 是 Python 版（19 表 / 19,120 行生产码），`origin/codex/development` 是 Go 版（70 表 / 87,374 行 Go 生产码 + 73,974 行 React 前端 + Node Agent runtime）。用户把 Go 分支内容拷进了 `flow/`，但没有 `.git`，且 Python 版源码不在本地。

本任务交付 P0：把两条上游线合成一个仓库，产出可构建、可启动、可测试的骨架，并让迁移状态在文档中可读。

## 做成什么样

- 本仓库以 Python 版为业务后端底座，承载 Go 分支的前端、Agent runtime、合同快照、评测与运维资产
- `just` 命令面覆盖 Python 后端：迁移、测试、API、worker、前端构建、文档门
- Docker Compose 能拉起 PostgreSQL、Redis、Python API、Python worker、React Web
- 跨语言合同产物语言中立化，`agent-service` 不再依赖 `go/` 目录即可构建
- 文档与看板反映当前实现（Python 62 端点 / 19 表）与目标态（241 条封印路由）的差距

## 前置与并行

- 前置：无
- 冻结输入：上游 `origin/main`（Python 底座）与 `origin/codex/development`（Go 能力全集）的文件内容，本次不改动上游克隆
- 运行资源：独占 `.venv/`、Docker Compose 默认项目名、`backend/storage-dev/`

## 修改范围与所有权

- 旧 Vue/Node 资产归档：`legacy/vue-node/`（`server/` `web/` `shared/` `legacy/*` 与两份漫画 Agent 文档）
- Python 底座：`backend/`（来自 `origin/main`）
- 上游 Go 分支资产：`web/` `agent-service/` `contracts/` `evals/` `ops/` `release/` `scripts/` `justfile` `docker-compose*.yml` `AGENTS.md` `web/AGENTS.md` `.cursor/rules/`
- 跨语言合同：`contracts/agent/`（`prompts/` `global_draft_schema.json` `tool_manifest.json` `graph_command_ops.json`）、`agent-service/scripts/generate-contract-artifacts.ts`、`agent-service/Dockerfile`
- 运维层：`scripts/with_dev_env.sh` `scripts/release*.sh` `scripts/check_docs.py` `scripts/saas_capacity/start_stack.sh` `release/*`
- 约定文档：`AGENTS.md` `python/AGENTS.md` `docs/README.md` `docs/ARCHITECTURE.md` `CONTEXT.md` `docs/PRD*.md` `docs/USER_GUIDE*.md` `docs/ROADMAP*.md` `README*.md` `CONTRIBUTING*.md` `SECURITY*.md`
- 本文件

## 不要碰

- `docs/adr/` 历史档案与 `docs/history/` 时间线：不改写历史结论
- `docs/audits/tasks/archive/` 已归档 issue
- 上游克隆目录 `D:\project\productflow-upstream` 及其 worktree

## 现在代码在哪

- Python 后端：`backend/src/productflow_backend/`，四层 `domain/ application/ infrastructure/ presentation/`，19 张表在 `infrastructure/db/models.py`，62 个端点在 `presentation/routes/`
- 前端：`web/src/`，路由表在 `web/src/App.tsx`，API 门面 `web/src/lib/api.ts`，DTO `web/src/lib/types.ts`
- Agent runtime：`agent-service/src/`，工具清单 `src/tool-manifest.ts`，Graph Command op 表 `src/graph-command-schema.ts`
- 合同生成器：`agent-service/scripts/generate-contract-artifacts.ts`，原先生成 Go 源码产物，现改为生成 `contracts/agent/*.json`
- 文档门：`scripts/check_docs.py`，校验看板协议、路由一致性、链接、索引、代码所有权

## 合同

- 迁移方案以 `docs/PYTHON_MIGRATION_PLAN.md` 为准；P0 交付骨架，不交付功能对齐
- 三处硬边界不变：前端 React/TS、Agent runtime Node（Pi SDK 仅 Node 版）、WebP 编码 CGO
- 业务终态以 PostgreSQL 为权威，Dramatiq 只做投递
- 241 条封印路由是目标态，Python 侧要写 drift 回归；P0 阶段 Python 侧 62 端点与目标态的差距必须在文档中可见

## 怎么验收

必须通过：

- `cd backend && pytest -p no:randomly`
- `pnpm --dir agent-service build` 与 `pnpm --dir agent-service test`
- `pnpm --dir agent-service run check-contract-artifacts`（合同产物无漂移）
- `pnpm --dir web test:run`、`pnpm --dir web lint`、`pnpm --dir web build`
- `python3 scripts/check_docs.py`
- `docker compose config` 通过；`docker compose up -d --wait productflow-postgres productflow-redis` 后 API `/healthz` 返回 `status=ok`
- `alembic upgrade head` 在空库上成功

证据类：

- 合同产物迁移前后逐字节一致（`runtime-policy.generated.ts` 与 web 侧 TS 产物哈希不变）

## 阻塞与交接

- 原因：无
- 解除条件：无
- 跟进者：无
- 交接：无未提交 diff、运行进程或资源占用

## 证据

- 命令 / 日期 / 结果（2026-11-29）：
  - `cd backend && python -m pytest -p no:randomly` → **298 passed, 0 failed**（环境 `backend/.venv`，由 `uv.lock` 锁定）
  - `pnpm --dir agent-service build` / `pnpm --dir agent-service test` → 通过
  - `pnpm --dir agent-service run check-contract-artifacts` → 无漂移
  - `pnpm --dir web test:run` → **114 文件 / 781 测试通过**
  - `pnpm --dir web lint` → 通过（含设计 token 校验）
  - `pnpm --dir web build` → 通过
  - `python scripts/check_docs.py` → 通过
  - `docker compose config` → 通过；`docker compose build productflow-backend productflow-web` → 通过；`docker compose --profile agent build productflow-agent-service` → 通过
  - `docker compose up -d --wait` → postgres/redis/backend/worker/web 全部 healthy，migrate 正常退出
  - `python scripts/smoke_api.py` → **14/14 通过**（真实 HTTP：健康检查、登录、商品创建与上传、历史、图片会话提交、异步生图到终态、缩略图、队列总览、运行时设置）
  - `curl http://127.0.0.1:29281/healthz` → `ok`；`/` 返回 SPA；`/api/healthz` 经 nginx 反代到 API → `{"status":"ok"}`
- 合同产物迁移前后逐字节一致：`runtime-policy.generated.ts` 与 `web/src/pages/workbench/agent/toolManifest.generated.ts` 的 SHA-256 与迁移前相同；`runtime-policy.md` 的 digest `ee8a8b0c…` 与 `agent-service/harness/manifest.json` 的 pin 一致
- 基线 commit / run_id / artifact（适用时）：上游 `origin/main` = `47b220f`，`origin/codex/development` = `1e1e8ad`
- 交付定位：随本任务提交
- 审核者 / 结论（自审须注明）：主代理自审
- Issue 结果 / 业务门槛结果 / 剩余缺口：
  - Issue 结果：P0 完成
  - 业务门槛结果：Python 侧 62 端点对封印快照 241 条路由的差距已在 `docs/ARCHITECTURE.md` §5 迁移状态表中逐项标注（P1–P6）
  - 剩余缺口（按阶段推进，非本任务范围）：
    - P1：九厂商适配层、`/v1` 开放 API、商家/成员多租户
    - P2：schema-v3 图引擎
    - P3：三层素材 + 全局素材库 + 配方 + 交付 + 局部修 + 视觉方案
    - P4：图片会话对齐 + Agent internal 路由
    - P5：额度账本 + Operator 跨商 + 评测 + release 升级合同 + 独立 dispatcher 进程
    - P6：241 条路由 drift 回归与 1:1 对齐验收
    - 前端页面与后端路由未对齐，`docs/USER_GUIDE.md` §8 已列出迁移中不可用清单
