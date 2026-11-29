# Durable 队列合同

PostgreSQL 业务表拥有业务终态、供应商 effect 和额度。Dramatiq 的 Redis broker 拥有任务投递、延迟与有限基础设施重试；Redis 同时用于认证限流。

```text
同一 SQL 事务：业务受理 + 队列入队准备
  -> COMMIT
  -> Dramatiq worker 领取
  -> 业务行锁内核对商家与执行身份
  -> 已持久化的成功 / 失败 / unknown / 取消
```

- 业务受理与入队必须在同一显式事务内完成。入队失败落库为失败终态，不静默丢弃。
- 队列只承担投递尝试。**PostgreSQL 是业务状态的唯一权威**；已持久化的业务终态结束本次投递，队列重投不授权再次调用供应商。
- Provider 结果无法证明时保持 `unknown`，不当作失败自动重试。Delivery 不使用 unknown。
- actor 使用 `max_retries=0`：应用层负责重试语义，业务 attempt 与租约拒绝旧 worker 回写。
- 显式业务重试旋转执行身份；自动恢复与候选续跑保持身份。
- 连续生图默认闲置恢复阈值为 90 分钟；工作流运行的执行租约为 35 分钟、每 5 分钟续租。
- `productflow-dispatcher` 进程形态仍在计划中（迁移 P5）。当前业务恢复由 worker 启动路径承担，覆盖工作流运行与连续生图两个域。

## 任务类型

actor 名与封印快照保持一致，Python 侧逐个实现：

| actor | 业务行 | 状态 |
|---|---|---|
| `run_workflow_graph_run` | `WorkflowGraphRun` | 目标态（P2） |
| `run_image_session_generation_task` | `ImageSessionGenerationTask` | 已实现 |
| `run_delivery_rendition_job` | `DeliveryRenditionJob` | 目标态（P3） |
| `run_local_image_edit_task` | `LocalImageEditTask` | 目标态（P3） |
| `run_agent_turn_sync` | `AgentTurnProjection` | 目标态（P4） |

当前 Python 实现的三个 actor 是 `run_product_workflow_run`、`run_product_workflow_node_run` 与 `run_image_session_generation_task`；它们与上表 actor 名的对应关系由迁移阶段收敛。

队列选型的历史比较与切换记录见 [路线 §16](../docs/ROADMAP.md)。
