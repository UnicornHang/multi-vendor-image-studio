<p align="center">
  <img src="docs/assets/productflow-brand-concept.png" alt="ProductFlow 商品工作流品牌图" width="168">
</p>

# ProductFlow

[中文](README.md) | [English](README.en.md)

<p align="center">
  <a href="https://draw.devbin.de"><strong>体验站 / Live Demo</strong></a>
</p>

ProductFlow 是面向商品视觉生产的开源工作台。用户上传真实商品参考图、选择所需图片类型和数量，工作流 Agent 通过对话补齐价格、风格、文字语种、文案要求等信息，产出可编辑、可运行的图片生产工作流。

本仓库当前处于**业务后端架构迁移期**：后端从 Go 迁移到 Python / FastAPI。迁移合同写在 [docs/PYTHON_MIGRATION_PLAN.md](docs/PYTHON_MIGRATION_PLAN.md)。

> ### 迁移状态
>
> 迁移分 P0–P6 七个阶段。P0（仓库合并与骨架）已落地：Python 底座、前端、Agent 服务、契约快照与归档目录已就位，`justfile`、`docker-compose*.yml`、AGENTS 体系与发行脚本也已改写为 Python 形态。P1–P5 的能力对齐尚未开始。
>
> **当前可用**
>
> | 目录 | 内容 | 状态 |
> |---|---|---|
> | `backend/` | Python 3.12 + FastAPI + SQLAlchemy 2.0 + Alembic + Dramatiq/Redis，代码在 `backend/src/productflow_backend/`，当前提供 62 个 HTTP 端点、29 条 Alembic 迁移、22 个 pytest 模块 | 可用 |
> | `web/` | React 19 + Vite 7 + TypeScript + TanStack Query + React Flow + Tailwind v4，从 Go 分支零改动采用（73,974 行） | 前端实现完整；与后端联调待 `/api/v2` 等路由补齐 |
> | `agent-service/` | Node 22 + Pi SDK 对话式 Agent 运行时，从 Go 分支零改动采用 | 可用；对接 Python 后端的 `/api/internal/v1/*` 属 P4 |
> | `contracts/` | 241 条 HTTP 路由的历史封印快照 | 迁移期的契约基准 |
> | `legacy/vue-node/` | 本仓库原有的 Vue 3 + Express 多厂商生图工作台 | 已归档，保留 Git 历史与适配层移植源 |
>
> **当前待补齐**
>
> - Python 后端目前只提供 `/api/auth`、`/api/products`、`/api/settings`、`/api/image-sessions`、`/api/gallery`、`/api/generation-queue` 等 62 个端点，其中 27 个与契约快照逐条重合。前端依赖的 `/api/v2`（68 条）、`/api/v3`（38 条）、`/api/media-library`（21 条）、`/api/ops`（13 条）、`/api/account`（7 条）、`/api/internal`（56 条）路由由 P1–P5 补齐。
> - **迁移完成前，完整工作台不可用。** 依赖这些路由的页面操作会收到 404。
> - P1 = 九厂商适配层 + `/v1` 开放 API + 多租户成员模型；P2 = schema-v3 图引擎；P3 = 素材三层 / 配方 / 交付 / 局部修；P4 = 图片会话与 Agent 接入；P5 = 额度 / Operator / 评测 / 发行。
> - 工具链已完成 Python 化改造：`justfile` 提供 `just migrate` / `just api` / `just worker` / `just api-test` / `just gate`，`docker-compose.yml` 的服务是 `productflow-backend` / `productflow-worker` / `productflow-migrate` / `productflow-agent-service` / `productflow-web`。
> - 独立 dispatcher 进程形态尚未落地。业务恢复在 API 启动钩子与 worker 启动入口执行。
>
> 本文只描述已验证的现状。未实现的方向一律标注为未实现。

## 当前产品能力

下列能力描述前端（`web/`）已实现的完整工作台行为。每项标注 Python 后端当前是否提供对应接口；标注「待补齐」的接口在迁移完成前不可用。

### Agent 创建商品

- `/products/new` 是唯一正式创建入口。填商品名称即可进入 Agent 对话；参考图和图片需求在对话框提交。
- 用户也可在创建页选择图片类型并上传 1 至 6 张参考图，用于直接创建画布。支持 PNG、JPEG 和 WebP。
- Agent 可追问商品价格、生图风格、图片文字语种、文案要求和视觉体系等缺失信息。
- 开始对话即写入 live schema-v3 图并进入商品工作台；Agent 用 ChangeSet 改现图，多节点改图在画布上确认。

后端依赖：`/api/v2/agent-product-workspaces`、`/api/v2/products`、`/api/v2/products/{product_id}/agent-conversations`、`/api/internal/v1/*`。**待补齐（P1–P4）**。

### 工作流画布

- 当前节点类型是 `product_source`、`image_asset`、`creative_brief`、`visual_system`、`image_prompt`、`image_generation`。
- 画布保留节点拖动、自由添加、连线、删除、多选、缩放、平移、自动布局和快捷键。
- 文件夹用于收纳局部流程，降低大型 DAG 的排线和浏览压力。
- 节点详情可编辑提示词、参考图绑定、视觉体系覆盖、生图比例、分辨率、质量、文字策略和交付规格。
- 生图结果写入对应节点，同时进入该商品的统一图片库。
- 工作流复用只来自用户主动保存的 `WorkflowRecipe` 或局部 `recipe_fragment`。

后端依赖：`/api/v3/products/{product_id}/workflows/*`。**待补齐（P2）**。Python 后端当前有一组早期工作流接口（`/api/products/{product_id}/workflow*`），该接口族不在 241 条契约快照内。

### 图片库与连续生图

- `/media-library` 是跨商品长期保存的全局素材库，支持搜索、文件夹、标签、归档/恢复和批量组织；工作流子图库通过关联使用全局素材，不复制媒体文件。
- 商品图片库使用类似资源管理器的目录树、文件夹、筛选、排序、重命名、移动、预览、批量选择和下载。
- 每个图片节点只绑定自己的当前承载图；图片库保存商品的全部上传图、工作流生成图和会话转入图。
- 商品封面从图片资产自动选择，仍可通过当前封面 API 显式调整。
- `/image-chat` 支持参考图、分支基图、多候选生成、取消、重试、下载和保存到商品图片库。

后端依赖：`/api/media-library`（**待补齐，P3**）、`/api/v2/product-image-assets`（**待补齐，P3**）、`/api/image-sessions`（**已提供**，12 个端点）。

### Provider 与运行

- `/settings` 管理供应商档案和 `prompt`、`agent`、`image` 三类用途绑定。
- 供应商档案保存 Base URL、API Key、能力和默认模型；列表接口只回显 `has_api_key` 布尔值。
- 图片用途支持 OpenAI Responses、OpenAI Images 兼容接口和 Google Gemini 图片能力。
- 高级图片参数包括质量、格式、压缩、背景、审核、action、input fidelity 和 partial images；生成数量由业务选择决定。
- Agent Turn 使用独立 Node.js 22 服务和 Pi SDK ProductFlow adapter，SSE 支持断线续传；Pi 不启用操作系统工具。
- 图片生成和交付图任务由 Dramatiq worker + Redis 执行，PostgreSQL 保存业务状态，storage 保存媒体字节。

后端依赖：`/api/settings`（**已提供**，13 个端点）、`/api/internal/v1/*`（**待补齐，P4**）。

## 当前边界

- Python 后端当前是单管理员模型：用 `ADMIN_ACCESS_KEY` 登录，登录态放在签名 Cookie `session` 里。商家下多成员账号、邮箱验证码注册与找回属 P1。
- 不提供多组织切换、团队界面、真实支付、自动上架、广告投放或视频生成。额度计量只做内部单位，不接真实支付（属 P5）。
- 认证限流、跨商家 404 隔离与操作审计属 P1–P5。
- 公网体验站数据和本地开发库都可以在破坏性更新时重建。
- 空库和已有库都跑 Alembic 迁移（`alembic upgrade head`）。主仓库不为旧数据写回填或兼容层。

## 页面入口

| 路由 | 用途 | 后端状态 |
|---|---|---|
| `/login` | 管理员密钥登录 | 已提供（`/api/auth/session`） |
| `/account` | 本人资料、密码与有效会话 | 待补齐（P1，`/api/account`） |
| `/ops` | 管理员商家与商品管理、任务记录和额度账本 | 待补齐（P5，`/api/ops`） |
| `/password-recovery` | 邮箱验证码恢复密码 | 待补齐（P1） |
| `/home` | 功能导航与真实商品素材展示 | 待补齐（依赖 `/api/v2/products`） |
| `/products` | 商品列表 | 待补齐（P2–P3，`/api/v2/products`） |
| `/products/new` | Agent 创建商品 | 待补齐（P1–P2） |
| `/products/:productId` | Agent 对话 + schema-v3 工作流 + 图片库 | 待补齐（P2–P3） |
| `/image-chat` | 连续文/图生图 | 部分可用（`/api/image-sessions` 已提供） |
| `/media-library` | 全局素材库 | 待补齐（P3） |
| `/settings` | Provider 与运行时配置 | 已提供（`/api/settings`） |
| `/help` | 产品内帮助 | 静态页面，可用 |

仓库文档：

- [文档地图](docs/README.md)
- [产品需求](docs/PRD.md)
- [用户指南](docs/USER_GUIDE.md)
- [架构说明](docs/ARCHITECTURE.md)
- [路线图](docs/ROADMAP.md)
- [Python 化改造方案](docs/PYTHON_MIGRATION_PLAN.md)
- [版本记录](CHANGELOG.md)

## 技术栈

- 后端：Python 3.12、FastAPI、SQLAlchemy 2.0、Alembic、Pydantic v2 / pydantic-settings、Dramatiq + Redis、httpx、psycopg 3、Pillow。
- Agent service：Node.js 22.19+、Pi SDK（`@earendil-works/pi-coding-agent`）、TypeScript 5.9、JSONL session 文件和 JSON event 文件。
- 前端：React 19、Vite 7、TypeScript 5.9、React Router、TanStack Query v5、React Flow（XYFlow）12、Tailwind CSS 4。
- 模型 SDK：Python 侧 OpenAI 兼容 adapter 与 Google GenAI；Agent 侧 Pi SDK。
- 存储与中间件：PostgreSQL 16、Redis 7、本地文件系统 storage。
- 工具链：uv / pip、pnpm 10、Docker Compose、just。

## 仓库结构

```text
ProductFlow/
  backend/
    src/productflow_backend/
      domain/           # 纯业务规则：枚举、错误、工作流规则
      application/      # 用例编排
      infrastructure/   # DB、图像/文本供应商、存储、队列
      presentation/     # FastAPI 路由、Pydantic DTO、鉴权依赖
    tests/              # pytest 用例
    alembic/versions/   # 29 条迁移
    alembic.ini
    pyproject.toml
    uv.lock
    Dockerfile
  web/
    src/
    public/
    e2e/
  agent-service/
    src/
    .pi/skills/
    evals/
  contracts/            # 241 条路由的历史封印快照
  docs/
    audits/tasks/       # 内部任务看板
  evals/
  ops/
  release/
  scripts/
  legacy/vue-node/      # 已归档的 Vue 3 + Express 工作台（移植源与对照）
  AGENTS.md
  python/AGENTS.md
  web/AGENTS.md
  CONTEXT.md
  docker-compose.yml
  justfile
```

## Docker Compose 运行

`docker-compose.yml` 已改为 Python 形态。服务与职责：

| 服务 | 技术 | 端口 | 职责 |
|---|---|---|---|
| `productflow-web` | React 构建产物 + nginx | 29281 | 浏览器 SPA，`/api/` 反代到后端 |
| `productflow-backend` | FastAPI（uvicorn） | 29280 | 业务 HTTP；`/healthz` 健康检查 |
| `productflow-worker` | Dramatiq（2 进程 × 4 线程） | — | 生图 / 图运行 / 交付 / 局部修 / Agent 同步；启动时执行业务恢复 |
| `productflow-migrate` | Alembic | — | 独立迁移步骤 `alembic upgrade head`，在 API 启动之前完成 |
| `productflow-agent-service` | Node 22 + Pi SDK | 29284 | 对话式 Agent，默认 profile `agent`，需显式启用 |
| `productflow-postgres` | PostgreSQL 16 | 15432 | 业务权威状态 |
| `productflow-redis` | Redis 7 | 16379 | 队列 broker |

没有独立的 dispatcher 服务：业务恢复在 API 启动钩子与 worker 启动入口执行。

### 1. 准备配置

```bash
cp .env.example .env
```

至少修改 `ADMIN_ACCESS_KEY`、`SESSION_SECRET`、`SETTINGS_ACCESS_TOKEN`、`POSTGRES_PASSWORD`，并让 `SETTINGS_ACCESS_TOKEN` 与 `ADMIN_ACCESS_KEY` 取不同值。

### 2. 启动完整栈

```bash
docker compose up -d --build
```

Agent service 声明了 `profiles: ["agent"]`，默认不启动；需要时显式启用：

```bash
docker compose --profile agent up -d --build
```

生产式端口（不把 PostgreSQL、Redis 发布到宿主，只保留 Web 与后端端口供反向代理）：

```bash
docker compose -f docker-compose.yml -f docker-compose.prod-ports.yml up -d --build
```

默认地址：

- Web：`http://127.0.0.1:29281`
- Backend health：`http://127.0.0.1:29280/healthz`
- Web proxy health：`http://127.0.0.1:29281/api/healthz`

### 3. 数据与日志

```bash
docker compose logs -f productflow-backend productflow-worker productflow-web
docker compose down
```

`docker compose down` 保留 volumes。确认需要清空演示数据库、Redis、媒体 storage 和 Agent journal 时执行 `docker compose down -v`。

设置 `STORAGE_HOST_PATH=/absolute/host/path` 可使用宿主机目录；未设置时使用 `productflow-storage` named volume。

## 本地开发

### 1. 准备工具

- Python 3.12+
- Node.js 22.19+ 与 pnpm 10
- Docker / Docker Compose
- `just`（推荐）
- `uv`（可选；`backend/uv.lock` 已锁定依赖版本）

### 2. 准备开发配置

```bash
cp .env.example .env
cp .env.dev.example .env.dev
cp web/.env.example web/.env
```

保持 `.env` 和 `.env.dev` 的 PostgreSQL 密码一致，并为管理员、设置页和内部 Agent 服务分别设置不同的随机密钥。

### 3. 安装后端依赖

```bash
cd backend
uv sync --extra dev
source .venv/bin/activate          # Windows: .venv\Scripts\activate
```

`dev` extra 提供 pytest 与 ruff；只装运行时依赖时用 `uv sync`。依赖锁定在 `backend/pyproject.toml` 与 `backend/uv.lock`。

没有 `uv` 时使用标准 venv：

```bash
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

`just` 配方通过 `scripts/with_dev_env.sh` 调用 PATH 上的 `python3` / `python`，因此先激活虚拟环境，`just api` / `just worker` / `just migrate` 才会用到装有项目依赖的解释器。

### 4. 启动依赖服务与数据库迁移

```bash
docker compose up -d productflow-postgres productflow-redis
just migrate
```

`just migrate` 等价于 `cd backend && alembic upgrade head`，需要 `DATABASE_URL` 指向已就绪的 PostgreSQL。迁移共 29 个版本，schema 权威是 Alembic；SQLAlchemy 的 `create_all` 不用于生产路径。

### 5. 启动本地开发环境

```bash
just dev
```

`just dev` 停止残留进程、启动 PostgreSQL 与 Redis、应用迁移，然后并行拉起 API、worker、Agent service 与 Web。分开运行时：

```bash
just api
just worker
just agent-service-run
just web-dev
```

这些配方都通过 `scripts/with_dev_env.sh` 加载 `.env.dev`。`just web-dev` 把 `/api/` 代理到 `http://127.0.0.1:${APP_PORT:-29282}`。

首次运行前需要安装两侧依赖：

```bash
just web-install
just agent-service-install
```

默认开发地址：

- API：`http://127.0.0.1:29282`
- Agent service：`http://127.0.0.1:29284`
- Web：`http://127.0.0.1:29283`
- 后端健康检查：`http://127.0.0.1:29282/healthz`

不用 `just` 时，Python 侧的直接命令是：

```bash
cd backend && uv run --extra dev alembic upgrade head
cd backend && uv run --extra dev uvicorn productflow_backend.main:app --host 127.0.0.1 --port 29282 --reload
cd backend && uv run --extra dev dramatiq productflow_backend.workers
```

### 6. justfile 命令一览

| 命令 | 作用 |
|---|---|
| `just migrate` | 应用 Alembic schema |
| `just api` | 启动 FastAPI（`${APP_PORT:-29282}`） |
| `just worker` | 启动 Dramatiq worker（2 进程 × 4 线程） |
| `just api-test` | 完整后端门禁 |
| `just api-test-file <path>` | 单文件聚焦回归 |
| `just api-test-live-providers` | 真实供应商门（opt-in） |
| `just web-install` / `web-dev` / `web-build` / `web-test` / `web-lint` / `web-preview-prod` | 前端依赖安装、开发服务器、构建与包体预算、测试、lint、预览 |
| `just agent-service-install` / `-run` / `-test` / `-check-contracts` / `-generate-contracts` | Agent 服务依赖、运行、测试与合同产物 |
| `just agent-evals-*` | Agent 评测层，多数需要真实模型，属 opt-in |
| `just dev` / `just dev-stop` | 一键开发栈与残留进程清理 |
| `just staging-up` / `just staging-down` | 多副本 staging 栈 |
| `just docs-check` | 文档契约检查 |
| `just gate` | 本地完整门禁：`docs-check` + `api-test` + `web-test` + `web-lint` + `web-build` |
| `just release-*` | 发行脚本 |
| `just wipe-dev-data` / `just seed-dev-providers` | 开发数据清理与供应商种子 |

没有独立的 dispatcher 配方：业务恢复在 API 启动钩子与 worker 启动入口执行。

## 常用验证

本地完整门禁是一个命令：

```bash
just gate
```

`just gate` 依次执行 `just docs-check`、`just api-test`、`just web-test`、`just web-lint`、`just web-build`。单独跑其中一项：

```bash
just docs-check
just api-test
just web-test
just web-lint
just web-build
just agent-service-test
```

后端测试在没有 `DATABASE_URL` 时跳过需要 PostgreSQL 的用例；当前 `backend/tests/conftest.py` 用每测试独立的 SQLite 文件与本地临时 storage 目录运行。依赖真实 provider 的门是显式 opt-in：

```bash
just api-test-live-providers
```

浏览器级真实出图 gate 需要跑通全栈并在设置页绑定真实供应商，当前后端接口尚未补齐，因此不可执行。

## 发布脚本

```bash
just release-dry-run
just release
just release-build-images
just release-pack
just release-backup
just release-restore
just release-upgrade
```

`release-build-images` 构建三个镜像：`backend/Dockerfile`（Python 后端与 worker）、`agent-service/Dockerfile`（Node Agent）、`web/Dockerfile`（React 构建产物 + nginx）。发行合同与备份恢复 runbook 见 [release/README.md](release/README.md)。

## 主要 API 资源

Python 后端当前提供的端点按前缀分布：

| 前缀 | 端点数 | 说明 |
|---|---|---|
| `/api/products` | 16 | 商品 CRUD、参考图上传、工作流 DAG 读写、运行与取消 |
| `/api/settings` | 13 | 运行时配置、供应商档案与用途绑定、导入导出 |
| `/api/image-sessions` | 12 | 连续生图会话、生成任务、取消重试、转入商品 |
| `/api/workflow-nodes` | 5 | 节点编辑、文案、图片与图片源绑定 |
| `/api/auth` | 3 | 会话创建、读取与注销 |
| `/api/workflow` | 3 | 画布模板与用户模板组 |
| `/api/gallery` | 2 | 生成图库 |
| `/api/copy-sets` | 2 | 文案确认 |
| `/api/source-assets` | 2 | 源图下载与删除 |
| `/api/generation-queue` | 1 | 生成队列总览 |
| `/api/image-session-assets` | 1 | 会话素材下载 |
| `/api/workflow-edges` | 1 | 连线删除 |
| `/api/posters` | 1 | 海报下载 |
| 合计 | 62 | 另有 `GET /healthz` 健康检查 |

契约快照 `contracts/http-routes.json` 记录 241 条路由（`/api/v2` 68、`/api/internal` 56、`/api/v3` 38、`/api/media-library` 21、`/api/ops` 13、`/api/image-sessions` 12、`/api/settings` 11、`/api/auth` 8、`/api/account` 7、根 4 等），是迁移期的对齐目标。P6 的漂移回归要求 Python 路由注册表覆盖该快照。

与快照逐条重合的是 27 个端点：`/api/auth` 3、`/api/settings` 11、`/api/image-sessions` 11、`/api/image-session-assets` 1、`/api/generation-queue` 1。其余 35 个端点属于 v0.1.0 期的接口族（`/api/products`、`/api/gallery`、`/api/workflow`、`/api/workflow-nodes`、`/api/workflow-edges`、`/api/copy-sets`、`/api/source-assets`、`/api/posters`，以及 3 条不在快照内的会话与设置端点），这些路径不在 241 条快照内。

## 开源与安全

- License：MIT，见 [LICENSE](LICENSE)。
- 贡献指南：[CONTRIBUTING.md](CONTRIBUTING.md)。
- 安全报告：[SECURITY.md](SECURITY.md)。
- 上游致谢：本仓库的业务后端与前端源自开源项目 [yuqie6/ProductFlow](https://github.com/yuqie6/ProductFlow)（MIT License），Copyright (c) 2026 ProductFlow contributors。上游许可与归属在本仓库继续适用。
- 不要提交 `.env`、`web/.env`、storage、构建产物、缓存、日志或数据库 dump。
- Provider API key 只放在私有配置中。

ProductFlow 在开发过程中使用 OpenAI Codex。感谢 [LinuxDo](https://linux.do) 社区。
