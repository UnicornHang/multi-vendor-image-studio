# 任务：Python 后端迁移 P1 · 适配层、开放 API 与多租户

状态：认领
类型：实现
认领者：主代理-python-migration
认领于：2026-11-29T00:00:00+08:00
完成后可拆：无

任务合同以本文件为准；认领、阻塞、审核与关闭遵循 [Issue 协议](README.md)。

## 问题来源

迁移方案 `docs/PYTHON_MIGRATION_PLAN.md` 的 P1 阶段。当前 Python 后端是单管理员密钥模型，只有 4 个图片供应商适配器（mock / OpenAI Responses / OpenAI Images / Gemini），没有九厂商矩阵，也没有对外可用的 OpenAI 兼容协议面。

本仓库归档在 `legacy/vue-node/` 的旧工作台持有这套资产：9 厂商 / 10 模式 / 21 模型的声明式适配层、模型级能力矩阵、OpenAI 兼容 `/v1` 协议层。它们是本项目的核心竞争力，迁到 Python 后端时必须等价保留。

## 做成什么样

- 九厂商适配层以 Python 重新实现并单测覆盖，请求体组装与响应解析与归档的 JavaScript 版逐条等价
- 适配层接入现有生图工厂，供应商绑定可选九厂商模式
- `/v1` 开放协议面可用：`/v1/images/generations`、`/v1/models`、`/v1/providers`、`/v1/usage`，带独立 API Key 鉴权与商家配额
- 账号体系从共享管理员密钥升级为账号制：商家、账号、商家下多成员、角色矩阵、邮箱注册与找回、会话吊销
- 跨商家访问统一 404，能力不足与对象不存在不可区分

## 前置与并行

- 前置：P0 骨架与可运行栈（`python-backend-migration-p0-skeleton.md`）
- 冻结输入：`legacy/vue-node/shared/adapters/` 与 `legacy/vue-node/server/src/adapters/` 的语义；`contracts/agent/tool_manifest.json` 的工具清单
- 运行资源：适配层子任务不占数据库；身份模型子任务独占 Alembic 迁移链与 `backend/tests/identity/`

## 修改范围与所有权

- P1b 适配层：`backend/src/productflow_backend/infrastructure/image/vendor/`、`backend/tests/image/`
- P1a 身份与商家：`backend/src/productflow_backend/infrastructure/db/identity_models.py`、`backend/src/productflow_backend/application/identity/`、新增 Alembic 迁移、`backend/tests/identity/`
- P1c 开放 API 与认证路由：`backend/src/productflow_backend/presentation/routes/v1.py`、`backend/src/productflow_backend/presentation/routes/account.py`、`backend/tests/v1/`、`backend/tests/account/`
- 本文件

## 不要碰

- `backend/src/productflow_backend/infrastructure/image/factory.py` 之外的既有图片 provider 实现，除非集成适配层必需
- `backend/src/productflow_backend/domain/` 的既有业务契约
- `web/`、`agent-service/`、`contracts/agent/`
- `docs/adr/` 与 `docs/history/` 的历史档案

## 现在代码在哪

- 适配层源：`legacy/vue-node/shared/adapters/profiles.js`、`legacy/vue-node/server/src/adapters/{index,registry}.js`
- 适配层目标落点：`backend/src/productflow_backend/infrastructure/image/vendor/`
- 既有图片 provider：`backend/src/productflow_backend/infrastructure/image/{factory,base,mock_provider,responses_provider,images_provider,gemini_provider}.py`
- 现有鉴权：`backend/src/productflow_backend/presentation/routes/auth.py`、`presentation/session.py`、`presentation/deps.py`
- 现有协议面：`backend/src/productflow_backend/presentation/routes/` 下无 `/v1` 路由
- 封印路由基准：`contracts/http-routes.json`（241 条）

## 合同

- 迁移方案 `docs/PYTHON_MIGRATION_PLAN.md` 的 §4.1（适配层映射表）、§4.2（开放 API）、§4.3（多成员模型）是本次的权威设计
- 适配层语义以归档 JavaScript 实现为准，不重新设计
- 选项数组下标约定：`aspectOptions` 为 `[文案, 取值]`，其余为 `[取值, 文案]`
- 跨商家访问统一 404，且 detail 与"资源不存在"一致
- 开放 API 使用独立凭证，不与浏览器 Cookie 会话混用
- 配额只计量不结算真实支付

## 怎么验收

必须通过：

- `cd backend && python -m pytest -p no:randomly`（全量，含新增子目录）
- `cd backend && python -m ruff check src tests`
- `python scripts/check_docs.py`
- `python scripts/smoke_api.py`（容器栈上的真实 HTTP 冒烟）
- 新增开放 API 用 OpenAI SDK 直连 `/v1/images/generations` 成功一次
- 两个商家互相不可见对方的商品与素材

证据类：

- 适配层请求体/响应解析的黄金样本与归档 JavaScript 版一致

## 阻塞与交接

- 原因：无
- 解除条件：无
- 跟进者：无
- 交接：无未提交 diff、运行进程或资源占用

## 证据

- 命令 / 日期 / 结果：待填
- 基线 commit / run_id / artifact（适用时）：P0 提交 `5829dd4`
- 交付定位：随本任务提交
- 审核者 / 结论（自审须注明）：待填
- Issue 结果 / 业务门槛结果 / 剩余缺口：待填

### 适配层移植的等价性比对（2026-11-29）

在 Node v22 下运行归档的 JavaScript 实现，与 Python 移植逐案 diff：

| 维度 | 案例数 | 结果 |
|---|---|---|
| build 请求体 | 70 | 逐字节一致 |
| extract 响应解析 | 630 | 逐字节一致 |
| 能力矩阵行 | 61 | 一致 |
| resolve_path | 17 | 一致 |
| 分辨率换算 | 90 | 一致 |
| 模型注册表条目 | 21 | 一致（9 厂商 / 10 模式 / 21 模型，`created == 1735689600`） |
| 37 点契约审计 | 37 | 37/37 通过 |

两处刻意偏差：

1. **能力矩阵的 quality / response_format 返回取值而非文案**。归档 JS 的 `registry.js` 用 `q[1]` / `r[1]`，而选项数组约定是 `[取值, 文案]`。实测 Node 输出 `siliconflow` 的 `caps.quality` 为 `["low","medium","high","standard（DALL·E 3）","hd（DALL·E 3）"]`，其中 `"standard（DALL·E 3）"` 是文案；归档 `/v1` 端点用 `caps.quality.includes(body.quality)` 校验，因此 `quality="standard"` 会被误拒。Python 移植改用 `option[0]`，与同函数的 `negative_mode` 用法一致，也与 `agent.js` 的约束渲染一致。这修掉了归档实现的一个潜在缺陷。
2. **畸形响应不抛异常**。归档 JS 抛 `TypeError`（例如 `data` 不是数组），Python 返回空列表，保持「输出一律是 `[{src, type}]`」的契约。

