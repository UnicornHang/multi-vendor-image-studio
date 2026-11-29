# Python Backend Guidelines

默认运行时：`just api`（FastAPI）与 `just api-worker`（Dramatiq）；业务恢复由 worker 入口执行，独立 dispatcher 进程形态仍在计划中。schema 权威是 Alembic，迁移版本在 `backend/alembic/versions/`（`just api-migrate`，等价原始命令 `cd backend && alembic upgrade head`）；`SQLAlchemy.create_all` 不用于生产路径，只出现在测试夹具里。取代已退役 Go 二进制的 `productflow-migrate` 控制台入口尚未建成。

命令路径的事务用 SQLAlchemy `Session`（`get_session_factory()`）配 ORM 模型（`session.add` / `session.get` / `session.delete` / `session.execute(update(...))`，事务块用 `with session.begin():`）。部分更新只写传入的字段，或用 `session.execute(update(Model).where(...).values(**fields))`，不用带默认零值的 ORM 实例覆盖已有列。命令路径不写裸 SQL（`session.execute(text(...))`、字符串拼 SQL、直连 engine）；原始 DDL 只允许出现在 `backend/alembic/versions/` 的 `op.execute()` 里。PostgreSQL 连接池留给健康检查与恢复入口。不用 ORM relationship 级联替换既有显式删除路径；新增级联要在改动里写清它替换的是哪条删除路径。

## Layout

`backend/src/productflow_backend/` 分四层：

- `domain/`：纯业务。枚举、错误、工作流规则、持久化生成任务合同。不 import SQLAlchemy 或任何框架。
- `application/`：用例编排，按能力域竖切。当前落位是 `product_workflow/` 与 `image_sessions.py` 等；迁移后按 [`docs/PYTHON_MIGRATION_PLAN.md`](../docs/PYTHON_MIGRATION_PLAN.md) 的能力域拆成 `identity/`、`product/`、`graph/`、`media/`、`library/`、`recipe/`、`delivery/`、`localedit/`、`imagesession/`、`agent/`、`quota/`、`settings/`、`brand/`、`visual_system/`、`layout/`、`ops/`、`imageeval/`、`provider_config/`。
- `infrastructure/`：技术实现。`db/`（models / session）、`image/`（供应商适配层）、`text/`（文案 provider）、`storage/`（媒体字节）、`queue/`（Dramatiq broker 与恢复）、`logging.py`、`prompts.py`、`provider_config.py`。
- `presentation/`：HTTP 层。`routes/`、`schemas/`、`deps.py`、`errors.py`、`session.py`。

依赖方向禁令（能力域落位后生效）：`application/graph/` 不得 import `application/product/`、`application/recipe/`、`application/delivery/`，跨域协作走注入的 Protocol；`application/agent/` 不得直接写 graph 表，必须调用 `application/graph/` 的公开函数；`domain/` 不得 import SQLAlchemy 或任何框架。当前 `application/product_workflow/` 与 `application/image_sessions.py` 还没按能力域改名，改名时保持同样的依赖方向。

固定模型提示词正文随迁移落在 `backend/src/productflow_backend/infrastructure/prompts/`（当前只有 `infrastructure/prompts.py` 负责模板渲染，这个目录尚未建立），由 graph、供应商与 agent 加载。agent-service 在生成/构建期打包 runtime policy 文本，路径随这次迁移同步调整。Skill 正文、JSON schema 和种子装配分支不进该目录。

日志：终端输出可读行（时间、级别、进程、消息、`key=value`）。文件日志在 `LOG_DIR` 下的 `productflow.log` 轮转，保留 uvicorn 的访问状态短语，`LOG_DIR` 默认 `backend/storage/logs`，`LOG_LEVEL` 控制级别；`LOG_FORMAT=json` 这类 JSON 落盘形态尚未实现。`/healthz` 与 Agent 心跳按 Debug 处理（除非 `LOG_LEVEL=DEBUG`，否则只进文件）。相关回归：`backend/tests/test_logging_behavior.py`。

## Contracts

- Cookie 名 `session`。错误体 `{"detail":"..."}`：业务错误由 `domain/errors.py` 的 `BusinessError` 映射状态码，校验错误带 `{"detail":"...","errors":[...]}`。
- JSON 拒绝未知字段：`ConfigDict(extra="forbid")`，对应 Go 侧 `DisallowUnknownFields` 的 `400 请求体无效` 语义。新增请求 schema 都要设；当前 schema 尚未统一开启，随能力域迁移逐个补齐。
- 业务终态以 PostgreSQL 为权威，队列只负责投递。业务行落库并提交后投递 Dramatiq 作业；投递失败按 `application/queue_submission.py` 把已持久化任务标为失败。Redis 与 PostgreSQL 不共享事务，业务行与队列作业无法同事务提交，恢复语义因此是合同的一部分：worker 入口按 PG 状态复位未收尾的工作流运行与连续生图任务（`recover_unfinished_workflow_runs` / `recover_unfinished_image_session_generation_tasks`）。恢复保持执行身份，显式业务重试才旋转身份。
- 队列 actor 名与 Go 版一一对应：`run_workflow_graph_run` / `run_image_session_generation_task` / `run_delivery_rendition_job` / `run_local_image_edit_task` / `run_agent_turn_sync`。当前已实现 `run_product_workflow_run`、`run_product_workflow_node_run`、`run_image_session_generation_task`，其余随迁移阶段落地。
- 无法证明的供应商结果保持 `unknown`，不按失败自动重试，也不因此再次调用供应商。

## Tests

本地改动跑受影响模块和离改动行为最近的回归，带开发环境变量。共享合同、持久化或 schema 改动要覆盖受影响的读写方；schema 改动加一条聚焦的迁移回归。跨共享平台行为或完整后端发布门用 `just api-test`（等价原始命令 `cd backend && pytest`）。只改文档的走根文档检查。

任务或环境变化要求全新一次运行时，用显式的新鲜执行：

```bash
bash scripts/with_dev_env.sh bash -lc 'cd backend && pytest -p no:randomly'
```

装了 `pytest-randomly` 的环境加 `-p no:randomly`，保证失败顺序可复现。

需要 PostgreSQL 的测试在没有 `DATABASE_URL` 时 skip；隔离库命名为 `<dbname>_pytest_<package>`（首次使用时创建并迁移），不连开发库；`pytest` 串行跑，避免并发 `CREATE DATABASE` 与首次迁移互相踩。这套 PostgreSQL 隔离库是迁移后要补的一步：当前 `backend/tests/conftest.py` 用每测试独立的 SQLite 文件加 `Base.metadata.create_all`。

**skip 掉的数据库测试不构成持久化证据。** 相关代码与环境未变时复用已有有效结果；按任务声明需要时启用 opt-in 的容量门与真实供应商门。同一模块数据库的并发测试要协调。

命中管理员路由的测试要打开运行时设置 `admin_access_required`（`app_settings.admin_access_required`），否则会话门会放行。
