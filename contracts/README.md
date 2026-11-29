# ProductFlow HTTP 合同包

2026-08-29 历史封印快照的机器可读尺子。行为说明仍以 `docs/PRD.md`、`docs/ARCHITECTURE.md` 和测试为准。

当前业务 API 是 Python（`backend/src/productflow_backend`）。Python 是现行 HTTP 行为的来源：封印文件与 Python 实现不一致时改 Python。json 默认不再重生。

`openapi.json` 与 `http-routes.json` 是 2026-08-29 历史封印快照，封印的是 Go 时代的路由面。Python 侧要写路由漂移回归对齐这份快照，差异项必须进显式白名单。

| 文件 | 内容 |
|---|---|
| `openapi.json` | 2026-08-29 封印的 OpenAPI 3 schema |
| `http-routes.json` | method + path + route name |
| `session.md` | Cookie session |
| `sse.md` | Agent Turn SSE |
| `queue.md` | durable 投递与 actor 名 |
| `errors.md` | 错误 JSON |
| `agent/` | 跨语言 Agent 合同产物：工具清单、Graph Command op 表、运行策略文案、动态草案 schema |

`agent/` 下的产物由 `pnpm --dir agent-service generate-contract-artifacts` 生成，漂移由 `pnpm --dir agent-service check-contract-artifacts` 拦截。Python 后端直接读 `agent/tool_manifest.json` 与 `agent/graph_command_ops.json`。
