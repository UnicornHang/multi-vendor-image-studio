"""schema-v3 图引擎的数据模型。

这组表描述「商品上的唯一在线图」及其执行账本：

- ``workflow_graphs`` 是商品上唯一 active 的 schema-v3 live 图；
- ``workflow_graph_nodes`` / ``workflow_graph_edges`` / ``workflow_graph_groups``
  是图的静态结构（节点、边、一层视觉分组）；
- ``workflow_graph_artifacts`` 是节点的产物与 lineage；
- ``workflow_graph_runs`` / ``workflow_graph_node_runs`` / ``workflow_graph_run_events``
  是一次图执行的运行记录、节点记录与有序事件流；
- ``workflow_graph_provider_effects`` 是 provider 调用对账（无法证明时记 unknown）；
- ``workflow_graph_proposals`` 是 Agent 提出的多节点 ChangeSet，确认前不写 live 图；
- ``workflow_operation_groups`` 是可撤销的 Graph Command 操作组及其 inverse。

枚举列统一使用 ``String`` + ``CHECK`` 约束（不建 PG 原生 enum），
保证 SQLite 测试库与 PG 生产库结构一致。

约束名与 Go 版 ``internal/platform/db/schema/constraints.go`` 对齐，
便于两侧结构逐条比对。
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from productflow_backend.infrastructure.db.models import Base, TimestampMixin, new_id, utcnow

SCHEMA_VERSION = 3


class GraphNodeType(StrEnum):
    """schema-v3 节点类型。"""

    PRODUCT_SOURCE = "product_source"
    IMAGE_ASSET = "image_asset"
    CREATIVE_BRIEF = "creative_brief"
    VISUAL_SYSTEM = "visual_system"
    IMAGE_PROMPT = "image_prompt"
    IMAGE_GENERATION = "image_generation"


class GraphDocumentOrigin(StrEnum):
    """内容节点文稿来源：seed / generated / authored / collaborative。"""

    SEED = "seed"
    GENERATED = "generated"
    AUTHORED = "authored"
    COLLABORATIVE = "collaborative"


class GraphEdgeDataType(StrEnum):
    """边上流动的数据类型。"""

    PRODUCT_FACTS = "product_facts"
    IMAGE_ASSET = "image_asset"
    CREATIVE_BRIEF = "creative_brief"
    VISUAL_SYSTEM = "visual_system"
    PROMPT = "prompt"


class GraphEdgeRole(StrEnum):
    """边的角色，等于 React Flow 的 handle id。"""

    FACTS = "facts"
    REFERENCE = "reference"
    BRIEF = "brief"
    VISUAL_GUIDANCE = "visual_guidance"
    PROMPT = "prompt"


class GraphRunScope(StrEnum):
    """一次图运行的执行范围。"""

    NODE = "node"
    TO_NODE = "to_node"
    GRAPH = "graph"
    SELECTION = "selection"


class GraphRunStatus(StrEnum):
    """一次图运行的状态。"""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


class GraphNodeRunStatus(StrEnum):
    """单节点在一次图运行中的状态。"""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    UNKNOWN = "unknown"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class GraphNodeRunProgressPhase(StrEnum):
    """节点运行的进度阶段。"""

    CLAIMED = "claimed"
    PREPARED = "prepared"
    PROVIDER_CALL = "provider_call"
    PROVIDER_RESULT_RECEIVED = "provider_result_received"
    UNKNOWN_PROVIDER_EFFECT = "unknown_provider_effect"
    REQUEUED_AFTER_IDLE = "requeued_after_idle"


class GraphNodeRunPlannedAction(StrEnum):
    """节点运行前的计划动作。"""

    GENERATE = "generate"
    REUSE = "reuse"
    FROZEN = "frozen"
    BLOCKED = "blocked"


class GraphArtifactType(StrEnum):
    """节点产物的类型。"""

    CREATIVE_BRIEF = "creative_brief"
    VISUAL_SYSTEM = "visual_system"
    PROMPT = "prompt"
    IMAGE = "image"


class GraphArtifactDocumentAction(StrEnum):
    """产物对文稿的动作。"""

    COMPLETE = "complete"
    REWRITE = "rewrite"
    REPLACE = "replace"


class GraphProviderEffectResult(StrEnum):
    """provider 调用的结果。"""

    PENDING = "pending"
    APPLIED = "applied"
    FAILED = "failed"
    UNKNOWN = "unknown"


class GraphProviderReconciliationState(StrEnum):
    """provider 调用的对账状态。"""

    NOT_REQUESTED = "not_requested"
    APPLIED = "applied"
    NOT_APPLIED = "not_applied"
    UNKNOWN = "unknown"
    UNSUPPORTED = "unsupported"


class GraphRunEventKind(StrEnum):
    """图运行事件类型。"""

    RUN_QUEUED = "run.queued"
    RUN_STARTED = "run.started"
    RUN_COMPLETED = "run.completed"
    RUN_FAILED = "run.failed"
    RUN_CANCELLED = "run.cancelled"
    RUN_UNKNOWN = "run.unknown"
    NODE_CLAIMED = "node.claimed"
    NODE_STARTED = "node.started"
    NODE_PROGRESS = "node.progress"
    NODE_SUCCEEDED = "node.succeeded"
    NODE_FAILED = "node.failed"
    NODE_SKIPPED = "node.skipped"
    NODE_CANCELLED = "node.cancelled"


class GraphProposalStatus(StrEnum):
    """Agent 提案的状态。"""

    PENDING = "pending"
    CONFIRMED = "confirmed"
    DISCARDED = "discarded"


class GraphOperationActorType(StrEnum):
    """图操作的发起方。"""

    USER = "user"
    AGENT = "agent"
    RECIPE = "recipe"
    SYSTEM = "system"


class GraphOperationHistoryKind(StrEnum):
    """图操作账本的方向：edit 可撤销；undo 的 inverse 供 redo。"""

    EDIT = "edit"
    UNDO = "undo"
    REDO = "redo"


def _in_check(column: str, values: tuple[str, ...]) -> str:
    """生成 ``column IN (...)`` 的 CHECK 表达式。"""

    rendered = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({rendered})"


GRAPH_NODE_TYPE_VALUES = tuple(member.value for member in GraphNodeType)
GRAPH_DOCUMENT_ORIGIN_VALUES = tuple(member.value for member in GraphDocumentOrigin)
GRAPH_EDGE_DATA_TYPE_VALUES = tuple(member.value for member in GraphEdgeDataType)
GRAPH_EDGE_ROLE_VALUES = tuple(member.value for member in GraphEdgeRole)
GRAPH_RUN_SCOPE_VALUES = tuple(member.value for member in GraphRunScope)
GRAPH_RUN_STATUS_VALUES = tuple(member.value for member in GraphRunStatus)
GRAPH_NODE_RUN_STATUS_VALUES = tuple(member.value for member in GraphNodeRunStatus)
GRAPH_NODE_RUN_PROGRESS_PHASE_VALUES = tuple(member.value for member in GraphNodeRunProgressPhase)
GRAPH_NODE_RUN_PLANNED_ACTION_VALUES = tuple(member.value for member in GraphNodeRunPlannedAction)
GRAPH_ARTIFACT_TYPE_VALUES = tuple(member.value for member in GraphArtifactType)
GRAPH_ARTIFACT_DOCUMENT_ACTION_VALUES = tuple(member.value for member in GraphArtifactDocumentAction)
GRAPH_PROVIDER_EFFECT_RESULT_VALUES = tuple(member.value for member in GraphProviderEffectResult)
GRAPH_PROVIDER_RECONCILIATION_STATE_VALUES = tuple(member.value for member in GraphProviderReconciliationState)
GRAPH_RUN_EVENT_KIND_VALUES = tuple(member.value for member in GraphRunEventKind)
GRAPH_PROPOSAL_STATUS_VALUES = tuple(member.value for member in GraphProposalStatus)
GRAPH_OPERATION_ACTOR_TYPE_VALUES = tuple(member.value for member in GraphOperationActorType)
GRAPH_OPERATION_HISTORY_KIND_VALUES = tuple(member.value for member in GraphOperationHistoryKind)


class WorkflowGraph(Base, TimestampMixin):
    """商品上唯一 active 的 schema-v3 live 图。"""

    __tablename__ = "workflow_graphs"
    __table_args__ = (
        CheckConstraint("revision > 0", name="ck_workflow_graphs_positive_revision"),
        CheckConstraint("schema_version = 3", name="ck_workflow_graphs_schema_version"),
        Index("ix_workflow_graphs_product_id", "product_id"),
        Index(
            "uq_workflow_graphs_one_active_per_product",
            "product_id",
            unique=True,
            postgresql_where=text("active = true"),
            sqlite_where=text("active = 1"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    product_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("products.id", ondelete="CASCADE", name="fk_workflow_graphs_product_id"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=SCHEMA_VERSION)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class WorkflowGraphGroup(Base, TimestampMixin):
    """画布一层视觉分组：没有执行状态，也没有端口。"""

    __tablename__ = "workflow_graph_groups"
    __table_args__ = (
        CheckConstraint("sort_order >= 0", name="ck_workflow_graph_groups_non_negative_order"),
        Index("ix_workflow_graph_groups_graph_id", "graph_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    graph_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workflow_graphs.id", ondelete="CASCADE", name="fk_workflow_graph_groups_graph_id"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class WorkflowGraphNode(Base, TimestampMixin):
    """schema-v3 节点；``document_origin`` 标记内容节点文稿的来源。"""

    __tablename__ = "workflow_graph_nodes"
    __table_args__ = (
        CheckConstraint(
            _in_check("node_type", GRAPH_NODE_TYPE_VALUES),
            name="ck_workflow_graph_nodes_type",
        ),
        CheckConstraint(
            "document_origin IS NULL OR " + _in_check("document_origin", GRAPH_DOCUMENT_ORIGIN_VALUES),
            name="ck_workflow_graph_nodes_document_origin",
        ),
        CheckConstraint(
            "node_type NOT IN ('creative_brief', 'visual_system', 'image_prompt') OR "
            + _in_check("document_origin", GRAPH_DOCUMENT_ORIGIN_VALUES),
            name="ck_workflow_graph_nodes_content_origin_required",
        ),
        Index("ix_workflow_graph_nodes_graph_id", "graph_id"),
        Index("ix_workflow_graph_nodes_bound_image_asset_id", "bound_image_asset_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    graph_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workflow_graphs.id", ondelete="CASCADE", name="fk_workflow_graph_nodes_graph_id"),
        nullable=False,
    )
    node_type: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    position_x: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    position_y: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    # bound_image_asset_id 指向商品图片资产（product_image_assets）。该表属于素材层，
    # 尚未落地，因此这里只保留列与索引，不建外键。
    bound_image_asset_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    group_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("workflow_graph_groups.id", ondelete="SET NULL", name="fk_workflow_graph_nodes_group_id"),
        nullable=True,
    )
    current_artifact_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey(
            "workflow_graph_artifacts.id",
            ondelete="SET NULL",
            name="fk_workflow_graph_nodes_current_artifact_id",
        ),
        nullable=True,
    )
    pending_candidate_artifact_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey(
            "workflow_graph_artifacts.id",
            ondelete="SET NULL",
            name="fk_workflow_graph_nodes_pending_candidate_artifact_id",
        ),
        nullable=True,
    )
    document_origin: Mapped[str | None] = mapped_column(String(40), nullable=True)


class WorkflowGraphEdge(Base, TimestampMixin):
    """schema-v3 边；``role`` 等于 React Flow handle id。"""

    __tablename__ = "workflow_graph_edges"
    __table_args__ = (
        CheckConstraint(
            _in_check("data_type", GRAPH_EDGE_DATA_TYPE_VALUES),
            name="ck_workflow_graph_edges_data_type",
        ),
        CheckConstraint(
            _in_check("role", GRAPH_EDGE_ROLE_VALUES),
            name="ck_workflow_graph_edges_role",
        ),
        CheckConstraint("sort_order >= 0", name="ck_workflow_graph_edges_non_negative_order"),
        UniqueConstraint(
            "graph_id",
            "source_node_id",
            "target_node_id",
            "role",
            name="uq_workflow_graph_edges_pair_role",
        ),
        Index("ix_workflow_graph_edges_graph_id", "graph_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    graph_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workflow_graphs.id", ondelete="CASCADE", name="fk_workflow_graph_edges_graph_id"),
        nullable=False,
    )
    source_node_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workflow_graph_nodes.id", ondelete="CASCADE", name="fk_workflow_graph_edges_source_node_id"),
        nullable=False,
    )
    target_node_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workflow_graph_nodes.id", ondelete="CASCADE", name="fk_workflow_graph_edges_target_node_id"),
        nullable=False,
    )
    data_type: Mapped[str] = mapped_column(String(40), nullable=False)
    role: Mapped[str] = mapped_column(String(40), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class WorkflowGraphArtifact(Base, TimestampMixin):
    """节点产物与 lineage；image_generation 产物不是 compile 闸门。"""

    __tablename__ = "workflow_graph_artifacts"
    __table_args__ = (
        CheckConstraint(
            _in_check("artifact_type", GRAPH_ARTIFACT_TYPE_VALUES),
            name="ck_workflow_graph_artifacts_type",
        ),
        CheckConstraint("schema_version = 3", name="ck_workflow_graph_artifacts_schema_version"),
        CheckConstraint("graph_revision > 0", name="ck_workflow_graph_artifacts_positive_revision"),
        CheckConstraint("length(input_digest) = 64", name="ck_workflow_graph_artifacts_input_digest"),
        CheckConstraint("length(payload_hash) = 64", name="ck_workflow_graph_artifacts_payload_hash"),
        CheckConstraint(
            "document_action IS NULL OR " + _in_check("document_action", GRAPH_ARTIFACT_DOCUMENT_ACTION_VALUES),
            name="ck_workflow_graph_artifacts_document_action",
        ),
        CheckConstraint(
            "base_document_hash IS NULL OR length(base_document_hash) = 64",
            name="ck_workflow_graph_artifacts_base_document_hash",
        ),
        UniqueConstraint("node_run_id", name="uq_workflow_graph_artifacts_node_run_id"),
        Index("ix_workflow_graph_artifacts_graph_id", "graph_id"),
        Index("ix_workflow_graph_artifacts_node_id", "node_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    graph_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workflow_graphs.id", ondelete="CASCADE", name="fk_workflow_graph_artifacts_graph_id"),
        nullable=False,
    )
    node_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey(
            "workflow_graph_nodes.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_workflow_graph_artifacts_node_id",
        ),
        nullable=True,
    )
    node_run_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey(
            "workflow_graph_node_runs.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_workflow_graph_artifacts_node_run_id",
        ),
        nullable=True,
    )
    artifact_type: Mapped[str] = mapped_column(String(40), nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=SCHEMA_VERSION)
    graph_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    input_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    document_action: Mapped[str | None] = mapped_column(String(24), nullable=True)
    base_document_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # product_image_asset_id 指向商品图片资产（product_image_assets）。该表属于素材层，
    # 尚未落地，因此这里只保留列，不建外键。
    product_image_asset_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    provider_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    provider_model: Mapped[str | None] = mapped_column(String(255), nullable=True)


class WorkflowGraphRun(Base, TimestampMixin):
    """独立业务执行记录；用户点运行即可创建，不必先有 Agent Session。"""

    __tablename__ = "workflow_graph_runs"
    __table_args__ = (
        CheckConstraint("graph_revision > 0", name="ck_workflow_graph_runs_positive_revision"),
        CheckConstraint(
            _in_check("run_scope", GRAPH_RUN_SCOPE_VALUES),
            name="ck_workflow_graph_runs_scope",
        ),
        CheckConstraint(_in_check("status", GRAPH_RUN_STATUS_VALUES), name="ck_workflow_graph_runs_status"),
        CheckConstraint(
            "(execution_lease_token IS NULL) = (execution_lease_expires_at IS NULL)",
            name="ck_workflow_graph_runs_execution_lease_pair",
        ),
        Index("ix_workflow_graph_runs_graph_id", "graph_id"),
        Index("ix_workflow_graph_runs_graph_started", "graph_id", text("started_at DESC"), text("id DESC")),
        Index(
            "ix_workflow_graph_runs_execution_lease",
            "execution_lease_expires_at",
            "id",
            postgresql_where=text("status = 'running'"),
            sqlite_where=text("status = 'running'"),
        ),
        Index(
            "uq_workflow_graph_runs_one_active_per_graph",
            "graph_id",
            unique=True,
            postgresql_where=text("status = 'running'"),
            sqlite_where=text("status = 'running'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    queue_execution_id: Mapped[str] = mapped_column(String(36), nullable=False, default=new_id)
    graph_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workflow_graphs.id", ondelete="CASCADE", name="fk_workflow_graph_runs_graph_id"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(40), nullable=False, default=GraphRunStatus.QUEUED.value)
    run_scope: Mapped[str] = mapped_column(String(40), nullable=False, default=GraphRunScope.GRAPH.value)
    requested_node_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    graph_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_retryable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    progress_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    execution_lease_token: Mapped[str | None] = mapped_column(String(36), nullable=True)
    execution_lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WorkflowGraphNodeRun(Base, TimestampMixin):
    """一次图运行里单个节点的执行记录。"""

    __tablename__ = "workflow_graph_node_runs"
    __table_args__ = (
        CheckConstraint(
            _in_check("status", GRAPH_NODE_RUN_STATUS_VALUES),
            name="ck_workflow_graph_node_runs_status",
        ),
        CheckConstraint(
            "progress_phase IS NULL OR " + _in_check("progress_phase", GRAPH_NODE_RUN_PROGRESS_PHASE_VALUES),
            name="ck_workflow_graph_node_runs_progress_phase",
        ),
        CheckConstraint(
            "planned_action IS NULL OR " + _in_check("planned_action", GRAPH_NODE_RUN_PLANNED_ACTION_VALUES),
            name="ck_workflow_graph_node_runs_planned_action",
        ),
        CheckConstraint("sort_order >= 0", name="ck_workflow_graph_node_runs_non_negative_order"),
        CheckConstraint("attempt_count >= 0", name="ck_workflow_graph_node_runs_non_negative_attempt_count"),
        Index("ix_workflow_graph_node_runs_run_node", "graph_run_id", "node_id"),
        Index(
            "uq_workflow_graph_node_runs_one_active_per_node",
            "node_id",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
            sqlite_where=text("status IN ('queued', 'running')"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    graph_run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workflow_graph_runs.id", ondelete="CASCADE", name="fk_workflow_graph_node_runs_run_id"),
        nullable=False,
    )
    node_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey(
            "workflow_graph_nodes.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_workflow_graph_node_runs_node_id",
        ),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(String(40), nullable=False, default=GraphNodeRunStatus.QUEUED.value)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    compiled_context_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    output_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    active_attempt_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    progress_phase: Mapped[str | None] = mapped_column(String(80), nullable=True)
    progress_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    planned_action: Mapped[str | None] = mapped_column(String(40), nullable=True)


class WorkflowGraphRunEvent(Base, TimestampMixin):
    """一次图运行的有序事件流。"""

    __tablename__ = "workflow_graph_run_events"
    __table_args__ = (
        CheckConstraint("sequence > 0", name="ck_workflow_graph_run_events_positive_sequence"),
        CheckConstraint(
            _in_check("kind", GRAPH_RUN_EVENT_KIND_VALUES),
            name="ck_workflow_graph_run_events_kind",
        ),
        UniqueConstraint("graph_run_id", "sequence", name="uq_workflow_graph_run_events_run_sequence"),
        Index("ix_workflow_graph_run_events_run_sequence", "graph_run_id", "sequence"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    graph_run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workflow_graph_runs.id", ondelete="CASCADE", name="fk_workflow_graph_run_events_graph_run_id"),
        nullable=False,
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    node_run_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey(
            "workflow_graph_node_runs.id",
            ondelete="SET NULL",
            name="fk_workflow_graph_run_events_node_run_id",
        ),
        nullable=True,
    )
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class WorkflowGraphProviderEffect(Base, TimestampMixin):
    """图节点 provider 调用对账；无法证明则记 unknown。"""

    __tablename__ = "workflow_graph_provider_effects"
    __table_args__ = (
        CheckConstraint(
            _in_check("effect_result", GRAPH_PROVIDER_EFFECT_RESULT_VALUES),
            name="ck_workflow_graph_provider_effects_effect_result",
        ),
        CheckConstraint(
            _in_check("reconciliation_state", GRAPH_PROVIDER_RECONCILIATION_STATE_VALUES),
            name="ck_workflow_graph_provider_effects_reconciliation_state",
        ),
        CheckConstraint("length(request_hash) = 64", name="ck_workflow_graph_provider_effects_request_hash"),
        UniqueConstraint("node_run_id", name="uq_workflow_graph_provider_effects_node_run_id"),
        UniqueConstraint("operation_key", name="uq_workflow_graph_provider_effects_operation_key"),
        Index(
            "ix_workflow_graph_provider_effects_reconciliation",
            "effect_result",
            "reconciliation_state",
            "updated_at",
            "id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    node_run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "workflow_graph_node_runs.id",
            ondelete="CASCADE",
            name="fk_workflow_graph_provider_effects_node_run_id",
        ),
        nullable=False,
    )
    operation_key: Mapped[str] = mapped_column(String(255), nullable=False)
    effect_kind: Mapped[str] = mapped_column(String(80), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_name: Mapped[str] = mapped_column(String(80), nullable=False)
    attempt_id: Mapped[str] = mapped_column(String(36), nullable=False)
    effect_result: Mapped[str] = mapped_column(String(20), nullable=False)
    reconciliation_state: Mapped[str] = mapped_column(String(20), nullable=False)
    provider_response_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    provider_status: Mapped[str | None] = mapped_column(String(80), nullable=True)
    request_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    result_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    # quota_key 为空表示本次调用没有预留图片额度。
    quota_key: Mapped[str | None] = mapped_column(String(200), nullable=True)


class WorkflowGraphProposal(Base, TimestampMixin):
    """Agent 提出的多节点 ChangeSet，确认前不写入 live 图。"""

    __tablename__ = "workflow_graph_proposals"
    __table_args__ = (
        CheckConstraint(
            _in_check("status", GRAPH_PROPOSAL_STATUS_VALUES),
            name="ck_workflow_graph_proposals_status",
        ),
        CheckConstraint("base_graph_revision >= 0", name="ck_workflow_graph_proposals_non_negative_base"),
        Index(
            "uq_workflow_graph_proposals_one_pending_per_graph",
            "graph_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
            sqlite_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    graph_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workflow_graphs.id", ondelete="CASCADE", name="fk_workflow_graph_proposals_graph_id"),
        nullable=False,
    )
    # conversation_id 指向 Agent 会话（agent_conversations）。Agent 会话表由 Agent 侧持有，
    # 尚未落地，因此这里只保留列，不建外键。
    conversation_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=GraphProposalStatus.PENDING.value)
    summary: Mapped[str] = mapped_column(String(500), nullable=False)
    base_graph_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    change_set_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    operation_group_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey(
            "workflow_operation_groups.id",
            ondelete="SET NULL",
            name="fk_workflow_graph_proposals_operation_group_id",
        ),
        nullable=True,
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WorkflowOperationGroup(Base, TimestampMixin):
    """一次可撤销的 Graph Command 操作组及其 inverse。"""

    __tablename__ = "workflow_operation_groups"
    __table_args__ = (
        CheckConstraint(
            _in_check("actor_type", GRAPH_OPERATION_ACTOR_TYPE_VALUES),
            name="ck_workflow_operation_groups_actor_type",
        ),
        CheckConstraint(
            _in_check("history_kind", GRAPH_OPERATION_HISTORY_KIND_VALUES),
            name="ck_workflow_operation_groups_history_kind",
        ),
        CheckConstraint("base_revision >= 0", name="ck_workflow_operation_groups_non_negative_base"),
        CheckConstraint(
            "result_revision = (base_revision + 1)",
            name="ck_workflow_operation_groups_revision_step",
        ),
        UniqueConstraint("graph_id", "result_revision", name="uq_workflow_operation_groups_graph_revision"),
        Index("ix_workflow_operation_groups_graph_id", "graph_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    graph_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workflow_graphs.id", ondelete="CASCADE", name="fk_workflow_operation_groups_graph_id"),
        nullable=False,
    )
    actor_type: Mapped[str] = mapped_column(String(40), nullable=False, default=GraphOperationActorType.USER.value)
    summary: Mapped[str] = mapped_column(String(500), nullable=False)
    base_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    result_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    operations_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    inverse_operations_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    history_kind: Mapped[str] = mapped_column(String(16), nullable=False, default=GraphOperationHistoryKind.EDIT.value)


def graph_table_names() -> tuple[str, ...]:
    """返回 schema-v3 图引擎相关表名，供迁移自检与测试使用。"""

    return (
        WorkflowGraph.__tablename__,
        WorkflowGraphGroup.__tablename__,
        WorkflowGraphNode.__tablename__,
        WorkflowGraphEdge.__tablename__,
        WorkflowGraphRun.__tablename__,
        WorkflowGraphNodeRun.__tablename__,
        WorkflowGraphArtifact.__tablename__,
        WorkflowGraphProviderEffect.__tablename__,
        WorkflowGraphRunEvent.__tablename__,
        WorkflowGraphProposal.__tablename__,
        WorkflowOperationGroup.__tablename__,
    )
