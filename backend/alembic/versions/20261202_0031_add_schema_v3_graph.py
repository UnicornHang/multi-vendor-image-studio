"""add schema-v3 graph engine tables

Revision ID: 20261202_0031
Revises: 20261129_0030
Create Date: 2026-12-02

新增 schema-v3 图引擎的 11 张表：图本体（graphs/nodes/edges/groups）、
执行账本（runs/node_runs/run_events）、产物与 provider 对账
（artifacts/provider_effects）、Agent 提案（proposals）与可撤销操作组
（operation_groups）。

枚举列一律用 ``String`` + ``CHECK`` 约束，不建 PG 原生 enum，
保证 SQLite 测试库与 PG 生产库结构一致。约束名与
``internal/platform/db/schema/constraints.go`` 对齐，便于两侧逐条比对。
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import inspect

from alembic import op

revision = "20261202_0031"
down_revision = "20261129_0030"
branch_labels = None
depends_on = None


def _inspector() -> sa.Inspector:
    return inspect(op.get_bind())


def _table_exists(table_name: str) -> bool:
    return _inspector().has_table(table_name)


def _index_exists(table_name: str, index_name: str) -> bool:
    inspector = _inspector()
    if not inspector.has_table(table_name):
        return False
    return any(index["name"] == index_name for index in inspector.get_indexes(table_name))


def _unique_constraint_exists(table_name: str, constraint_name: str) -> bool:
    inspector = _inspector()
    if not inspector.has_table(table_name):
        return False
    return any(
        constraint["name"] == constraint_name
        for constraint in inspector.get_unique_constraints(table_name)
    )


def _foreign_key_exists(table_name: str, constraint_name: str) -> bool:
    inspector = _inspector()
    if not inspector.has_table(table_name):
        return False
    return any(
        foreign_key["name"] == constraint_name for foreign_key in inspector.get_foreign_keys(table_name)
    )


def _create_index(
    index_name: str,
    table_name: str,
    columns: list,
    *,
    unique: bool = False,
    where: str | None = None,
) -> None:
    """创建索引；已存在则跳过，保证迁移幂等。

    ``where`` 是部分索引的谓词。PG 与 SQLite 的布尔字面量写法不同，
    因此两个方言各给一份谓词。
    """

    if _index_exists(table_name, index_name):
        return
    kwargs: dict = {}
    if where is not None:
        postgresql_where, sqlite_where = where
        kwargs["postgresql_where"] = sa.text(postgresql_where)
        kwargs["sqlite_where"] = sa.text(sqlite_where)
    op.create_index(index_name, table_name, columns, unique=unique, **kwargs)


def _ensure_unique_constraint(table_name: str, constraint_name: str, columns: list[str]) -> None:
    """补齐唯一约束；已存在则跳过。

    SQLite 不支持 ``ALTER TABLE ADD CONSTRAINT``，用 batch 模式
    （重建表）代替；PG 上 batch 模式会退化成普通 ALTER。
    """

    if _unique_constraint_exists(table_name, constraint_name):
        return
    with op.batch_alter_table(table_name) as batch_op:
        batch_op.create_unique_constraint(constraint_name, columns)


def upgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    # ------------------------------------------------------------------
    # workflow_graphs：商品上唯一 active 的 schema-v3 live 图。
    # ------------------------------------------------------------------
    if not _table_exists("workflow_graphs"):
        op.create_table(
            "workflow_graphs",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("product_id", sa.String(length=36), nullable=False),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("active", sa.Boolean(), nullable=False),
            sa.Column("schema_version", sa.Integer(), nullable=False),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("revision > 0", name="ck_workflow_graphs_positive_revision"),
            sa.CheckConstraint("schema_version = 3", name="ck_workflow_graphs_schema_version"),
            sa.ForeignKeyConstraint(
                ["product_id"], ["products.id"], ondelete="CASCADE", name="fk_workflow_graphs_product_id"
            ),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index("ix_workflow_graphs_product_id", "workflow_graphs", ["product_id"])
    _create_index(
        "uq_workflow_graphs_one_active_per_product",
        "workflow_graphs",
        ["product_id"],
        unique=True,
        where=("active = true", "active = 1"),
    )

    # ------------------------------------------------------------------
    # workflow_graph_groups：画布一层视觉分组，无端口无执行语义。
    # ------------------------------------------------------------------
    if not _table_exists("workflow_graph_groups"):
        op.create_table(
            "workflow_graph_groups",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("graph_id", sa.String(length=36), nullable=False),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("sort_order", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("sort_order >= 0", name="ck_workflow_graph_groups_non_negative_order"),
            sa.ForeignKeyConstraint(
                ["graph_id"], ["workflow_graphs.id"], ondelete="CASCADE", name="fk_workflow_graph_groups_graph_id"
            ),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index("ix_workflow_graph_groups_graph_id", "workflow_graph_groups", ["graph_id"])

    # ------------------------------------------------------------------
    # workflow_graph_runs：一次图运行的执行记录。
    # ------------------------------------------------------------------
    if not _table_exists("workflow_graph_runs"):
        op.create_table(
            "workflow_graph_runs",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("queue_execution_id", sa.String(length=36), nullable=False),
            sa.Column("graph_id", sa.String(length=36), nullable=False),
            sa.Column("status", sa.String(length=40), nullable=False),
            sa.Column("run_scope", sa.String(length=40), nullable=False),
            sa.Column("requested_node_id", sa.String(length=36), nullable=True),
            sa.Column("graph_revision", sa.Integer(), nullable=False),
            sa.Column("snapshot_json", sa.JSON(), nullable=False),
            sa.Column("failure_reason", sa.Text(), nullable=True),
            sa.Column("is_retryable", sa.Boolean(), nullable=False),
            sa.Column("progress_metadata", sa.JSON(), nullable=True),
            sa.Column("execution_lease_token", sa.String(length=36), nullable=True),
            sa.Column("execution_lease_expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("graph_revision > 0", name="ck_workflow_graph_runs_positive_revision"),
            sa.CheckConstraint(
                "run_scope IN ('node', 'to_node', 'graph', 'selection')",
                name="ck_workflow_graph_runs_scope",
            ),
            sa.CheckConstraint(
                "status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled', 'unknown')",
                name="ck_workflow_graph_runs_status",
            ),
            sa.CheckConstraint(
                "(execution_lease_token IS NULL) = (execution_lease_expires_at IS NULL)",
                name="ck_workflow_graph_runs_execution_lease_pair",
            ),
            sa.ForeignKeyConstraint(
                ["graph_id"], ["workflow_graphs.id"], ondelete="CASCADE", name="fk_workflow_graph_runs_graph_id"
            ),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index("ix_workflow_graph_runs_graph_id", "workflow_graph_runs", ["graph_id"])
    _create_index(
        "ix_workflow_graph_runs_graph_started",
        "workflow_graph_runs",
        ["graph_id", sa.text("started_at DESC"), sa.text("id DESC")],
    )
    _create_index(
        "ix_workflow_graph_runs_execution_lease",
        "workflow_graph_runs",
        ["execution_lease_expires_at", "id"],
        where=("status = 'running'", "status = 'running'"),
    )
    _create_index(
        "uq_workflow_graph_runs_one_active_per_graph",
        "workflow_graph_runs",
        ["graph_id"],
        unique=True,
        where=("status = 'running'", "status = 'running'"),
    )

    # ------------------------------------------------------------------
    # workflow_graph_nodes：schema-v3 节点。
    # current_artifact_id / pending_candidate_artifact_id 指向
    # workflow_graph_artifacts，与 artifacts.node_id 构成环：
    # SQLite 允许建表时前向引用，直接内联；PG 需要后置 ALTER。
    # ------------------------------------------------------------------
    if not _table_exists("workflow_graph_nodes"):
        node_foreign_keys = [
            sa.ForeignKeyConstraint(
                ["graph_id"], ["workflow_graphs.id"], ondelete="CASCADE", name="fk_workflow_graph_nodes_graph_id"
            ),
            sa.ForeignKeyConstraint(
                ["group_id"], ["workflow_graph_groups.id"], ondelete="SET NULL", name="fk_workflow_graph_nodes_group_id"
            ),
        ]
        if is_sqlite:
            node_foreign_keys.append(
                sa.ForeignKeyConstraint(
                    ["current_artifact_id"],
                    ["workflow_graph_artifacts.id"],
                    ondelete="SET NULL",
                    name="fk_workflow_graph_nodes_current_artifact_id",
                )
            )
            node_foreign_keys.append(
                sa.ForeignKeyConstraint(
                    ["pending_candidate_artifact_id"],
                    ["workflow_graph_artifacts.id"],
                    ondelete="SET NULL",
                    name="fk_workflow_graph_nodes_pending_candidate_artifact_id",
                )
            )
        op.create_table(
            "workflow_graph_nodes",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("graph_id", sa.String(length=36), nullable=False),
            sa.Column("node_type", sa.String(length=40), nullable=False),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("position_x", sa.Integer(), nullable=False),
            sa.Column("position_y", sa.Integer(), nullable=False),
            sa.Column("config_json", sa.JSON(), nullable=False),
            sa.Column("bound_image_asset_id", sa.String(length=36), nullable=True),
            sa.Column("group_id", sa.String(length=36), nullable=True),
            sa.Column("current_artifact_id", sa.String(length=36), nullable=True),
            sa.Column("pending_candidate_artifact_id", sa.String(length=36), nullable=True),
            sa.Column("document_origin", sa.String(length=40), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint(
                "node_type IN ('product_source', 'image_asset', 'creative_brief', 'visual_system', "
                "'image_prompt', 'image_generation')",
                name="ck_workflow_graph_nodes_type",
            ),
            sa.CheckConstraint(
                "document_origin IS NULL OR document_origin IN "
                "('seed', 'generated', 'authored', 'collaborative')",
                name="ck_workflow_graph_nodes_document_origin",
            ),
            sa.CheckConstraint(
                "node_type NOT IN ('creative_brief', 'visual_system', 'image_prompt') OR document_origin IN "
                "('seed', 'generated', 'authored', 'collaborative')",
                name="ck_workflow_graph_nodes_content_origin_required",
            ),
            *node_foreign_keys,
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index("ix_workflow_graph_nodes_graph_id", "workflow_graph_nodes", ["graph_id"])
    _create_index(
        "ix_workflow_graph_nodes_bound_image_asset_id",
        "workflow_graph_nodes",
        ["bound_image_asset_id"],
    )

    # ------------------------------------------------------------------
    # workflow_graph_node_runs：一次运行里单个节点的执行记录。
    # ------------------------------------------------------------------
    if not _table_exists("workflow_graph_node_runs"):
        op.create_table(
            "workflow_graph_node_runs",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("graph_run_id", sa.String(length=36), nullable=False),
            sa.Column("node_id", sa.String(length=36), nullable=True),
            sa.Column("status", sa.String(length=40), nullable=False),
            sa.Column("sort_order", sa.Integer(), nullable=False),
            sa.Column("compiled_context_json", sa.JSON(), nullable=True),
            sa.Column("output_json", sa.JSON(), nullable=True),
            sa.Column("failure_reason", sa.Text(), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("active_attempt_id", sa.String(length=36), nullable=True),
            sa.Column("attempt_count", sa.Integer(), nullable=False),
            sa.Column("progress_phase", sa.String(length=80), nullable=True),
            sa.Column("progress_updated_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("planned_action", sa.String(length=40), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint(
                "status IN ('queued', 'running', 'succeeded', 'failed', 'unknown', 'skipped', 'cancelled')",
                name="ck_workflow_graph_node_runs_status",
            ),
            sa.CheckConstraint(
                "progress_phase IS NULL OR progress_phase IN ('claimed', 'prepared', 'provider_call', "
                "'provider_result_received', 'unknown_provider_effect', 'requeued_after_idle')",
                name="ck_workflow_graph_node_runs_progress_phase",
            ),
            sa.CheckConstraint(
                "planned_action IS NULL OR planned_action IN ('generate', 'reuse', 'frozen', 'blocked')",
                name="ck_workflow_graph_node_runs_planned_action",
            ),
            sa.CheckConstraint("sort_order >= 0", name="ck_workflow_graph_node_runs_non_negative_order"),
            sa.CheckConstraint(
                "attempt_count >= 0", name="ck_workflow_graph_node_runs_non_negative_attempt_count"
            ),
            sa.ForeignKeyConstraint(
                ["graph_run_id"],
                ["workflow_graph_runs.id"],
                ondelete="CASCADE",
                name="fk_workflow_graph_node_runs_run_id",
            ),
            sa.ForeignKeyConstraint(
                ["node_id"],
                ["workflow_graph_nodes.id"],
                ondelete="SET NULL",
                name="fk_workflow_graph_node_runs_node_id",
            ),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index(
        "ix_workflow_graph_node_runs_run_node",
        "workflow_graph_node_runs",
        ["graph_run_id", "node_id"],
    )
    _create_index(
        "uq_workflow_graph_node_runs_one_active_per_node",
        "workflow_graph_node_runs",
        ["node_id"],
        unique=True,
        where=("status IN ('queued', 'running')", "status IN ('queued', 'running')"),
    )

    # ------------------------------------------------------------------
    # workflow_graph_artifacts：节点产物与 lineage。
    # ------------------------------------------------------------------
    if not _table_exists("workflow_graph_artifacts"):
        op.create_table(
            "workflow_graph_artifacts",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("graph_id", sa.String(length=36), nullable=False),
            sa.Column("node_id", sa.String(length=36), nullable=True),
            sa.Column("node_run_id", sa.String(length=36), nullable=True),
            sa.Column("artifact_type", sa.String(length=40), nullable=False),
            sa.Column("schema_version", sa.Integer(), nullable=False),
            sa.Column("graph_revision", sa.Integer(), nullable=False),
            sa.Column("payload_json", sa.JSON(), nullable=False),
            sa.Column("payload_hash", sa.String(length=64), nullable=False),
            sa.Column("input_digest", sa.String(length=64), nullable=False),
            sa.Column("document_action", sa.String(length=24), nullable=True),
            sa.Column("base_document_hash", sa.String(length=64), nullable=True),
            sa.Column("product_image_asset_id", sa.String(length=36), nullable=True),
            sa.Column("provider_name", sa.String(length=80), nullable=True),
            sa.Column("provider_model", sa.String(length=255), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint(
                "artifact_type IN ('creative_brief', 'visual_system', 'prompt', 'image')",
                name="ck_workflow_graph_artifacts_type",
            ),
            sa.CheckConstraint("schema_version = 3", name="ck_workflow_graph_artifacts_schema_version"),
            sa.CheckConstraint("graph_revision > 0", name="ck_workflow_graph_artifacts_positive_revision"),
            sa.CheckConstraint("length(input_digest) = 64", name="ck_workflow_graph_artifacts_input_digest"),
            sa.CheckConstraint("length(payload_hash) = 64", name="ck_workflow_graph_artifacts_payload_hash"),
            sa.CheckConstraint(
                "document_action IS NULL OR document_action IN ('complete', 'rewrite', 'replace')",
                name="ck_workflow_graph_artifacts_document_action",
            ),
            sa.CheckConstraint(
                "base_document_hash IS NULL OR length(base_document_hash) = 64",
                name="ck_workflow_graph_artifacts_base_document_hash",
            ),
            sa.ForeignKeyConstraint(
                ["graph_id"], ["workflow_graphs.id"], ondelete="CASCADE", name="fk_workflow_graph_artifacts_graph_id"
            ),
            sa.ForeignKeyConstraint(
                ["node_id"],
                ["workflow_graph_nodes.id"],
                ondelete="SET NULL",
                name="fk_workflow_graph_artifacts_node_id",
            ),
            sa.ForeignKeyConstraint(
                ["node_run_id"],
                ["workflow_graph_node_runs.id"],
                ondelete="SET NULL",
                name="fk_workflow_graph_artifacts_node_run_id",
            ),
            sa.UniqueConstraint("node_run_id", name="uq_workflow_graph_artifacts_node_run_id"),
            sa.PrimaryKeyConstraint("id"),
        )
    _ensure_unique_constraint(
        "workflow_graph_artifacts", "uq_workflow_graph_artifacts_node_run_id", ["node_run_id"]
    )
    _create_index("ix_workflow_graph_artifacts_graph_id", "workflow_graph_artifacts", ["graph_id"])
    _create_index("ix_workflow_graph_artifacts_node_id", "workflow_graph_artifacts", ["node_id"])

    # ------------------------------------------------------------------
    # workflow_graph_edges：schema-v3 边；role 等于 React Flow handle id。
    # ------------------------------------------------------------------
    if not _table_exists("workflow_graph_edges"):
        op.create_table(
            "workflow_graph_edges",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("graph_id", sa.String(length=36), nullable=False),
            sa.Column("source_node_id", sa.String(length=36), nullable=False),
            sa.Column("target_node_id", sa.String(length=36), nullable=False),
            sa.Column("data_type", sa.String(length=40), nullable=False),
            sa.Column("role", sa.String(length=40), nullable=False),
            sa.Column("sort_order", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint(
                "data_type IN ('product_facts', 'image_asset', 'creative_brief', 'visual_system', 'prompt')",
                name="ck_workflow_graph_edges_data_type",
            ),
            sa.CheckConstraint(
                "role IN ('facts', 'reference', 'brief', 'visual_guidance', 'prompt')",
                name="ck_workflow_graph_edges_role",
            ),
            sa.CheckConstraint("sort_order >= 0", name="ck_workflow_graph_edges_non_negative_order"),
            sa.ForeignKeyConstraint(
                ["graph_id"], ["workflow_graphs.id"], ondelete="CASCADE", name="fk_workflow_graph_edges_graph_id"
            ),
            sa.ForeignKeyConstraint(
                ["source_node_id"],
                ["workflow_graph_nodes.id"],
                ondelete="CASCADE",
                name="fk_workflow_graph_edges_source_node_id",
            ),
            sa.ForeignKeyConstraint(
                ["target_node_id"],
                ["workflow_graph_nodes.id"],
                ondelete="CASCADE",
                name="fk_workflow_graph_edges_target_node_id",
            ),
            sa.UniqueConstraint(
                "graph_id",
                "source_node_id",
                "target_node_id",
                "role",
                name="uq_workflow_graph_edges_pair_role",
            ),
            sa.PrimaryKeyConstraint("id"),
        )
    _ensure_unique_constraint(
        "workflow_graph_edges",
        "uq_workflow_graph_edges_pair_role",
        ["graph_id", "source_node_id", "target_node_id", "role"],
    )
    _create_index("ix_workflow_graph_edges_graph_id", "workflow_graph_edges", ["graph_id"])

    # ------------------------------------------------------------------
    # workflow_graph_run_events：一次图运行的有序事件流。
    # ------------------------------------------------------------------
    if not _table_exists("workflow_graph_run_events"):
        op.create_table(
            "workflow_graph_run_events",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("graph_run_id", sa.String(length=36), nullable=False),
            sa.Column("sequence", sa.Integer(), nullable=False),
            sa.Column("kind", sa.String(length=64), nullable=False),
            sa.Column("node_run_id", sa.String(length=36), nullable=True),
            sa.Column("payload_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint("sequence > 0", name="ck_workflow_graph_run_events_positive_sequence"),
            sa.CheckConstraint(
                "kind IN ('run.queued', 'run.started', 'run.completed', 'run.failed', 'run.cancelled', "
                "'run.unknown', 'node.claimed', 'node.started', 'node.progress', 'node.succeeded', "
                "'node.failed', 'node.skipped', 'node.cancelled')",
                name="ck_workflow_graph_run_events_kind",
            ),
            sa.ForeignKeyConstraint(
                ["graph_run_id"],
                ["workflow_graph_runs.id"],
                ondelete="CASCADE",
                name="fk_workflow_graph_run_events_graph_run_id",
            ),
            sa.ForeignKeyConstraint(
                ["node_run_id"],
                ["workflow_graph_node_runs.id"],
                ondelete="SET NULL",
                name="fk_workflow_graph_run_events_node_run_id",
            ),
            sa.UniqueConstraint("graph_run_id", "sequence", name="uq_workflow_graph_run_events_run_sequence"),
            sa.PrimaryKeyConstraint("id"),
        )
    _ensure_unique_constraint(
        "workflow_graph_run_events", "uq_workflow_graph_run_events_run_sequence", ["graph_run_id", "sequence"]
    )
    _create_index(
        "ix_workflow_graph_run_events_run_sequence",
        "workflow_graph_run_events",
        ["graph_run_id", "sequence"],
    )

    # ------------------------------------------------------------------
    # workflow_graph_provider_effects：provider 调用对账。
    # ------------------------------------------------------------------
    if not _table_exists("workflow_graph_provider_effects"):
        op.create_table(
            "workflow_graph_provider_effects",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("node_run_id", sa.String(length=36), nullable=False),
            sa.Column("operation_key", sa.String(length=255), nullable=False),
            sa.Column("effect_kind", sa.String(length=80), nullable=False),
            sa.Column("request_hash", sa.String(length=64), nullable=False),
            sa.Column("provider_name", sa.String(length=80), nullable=False),
            sa.Column("attempt_id", sa.String(length=36), nullable=False),
            sa.Column("effect_result", sa.String(length=20), nullable=False),
            sa.Column("reconciliation_state", sa.String(length=20), nullable=False),
            sa.Column("provider_response_id", sa.String(length=255), nullable=True),
            sa.Column("provider_status", sa.String(length=80), nullable=True),
            sa.Column("request_json", sa.JSON(), nullable=True),
            sa.Column("result_json", sa.JSON(), nullable=True),
            sa.Column("detail", sa.Text(), nullable=True),
            sa.Column("quota_key", sa.String(length=200), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint(
                "effect_result IN ('pending', 'applied', 'failed', 'unknown')",
                name="ck_workflow_graph_provider_effects_effect_result",
            ),
            sa.CheckConstraint(
                "reconciliation_state IN ('not_requested', 'applied', 'not_applied', 'unknown', 'unsupported')",
                name="ck_workflow_graph_provider_effects_reconciliation_state",
            ),
            sa.CheckConstraint(
                "length(request_hash) = 64", name="ck_workflow_graph_provider_effects_request_hash"
            ),
            sa.ForeignKeyConstraint(
                ["node_run_id"],
                ["workflow_graph_node_runs.id"],
                ondelete="CASCADE",
                name="fk_workflow_graph_provider_effects_node_run_id",
            ),
            sa.UniqueConstraint("node_run_id", name="uq_workflow_graph_provider_effects_node_run_id"),
            sa.UniqueConstraint("operation_key", name="uq_workflow_graph_provider_effects_operation_key"),
            sa.PrimaryKeyConstraint("id"),
        )
    _ensure_unique_constraint(
        "workflow_graph_provider_effects", "uq_workflow_graph_provider_effects_node_run_id", ["node_run_id"]
    )
    _ensure_unique_constraint(
        "workflow_graph_provider_effects", "uq_workflow_graph_provider_effects_operation_key", ["operation_key"]
    )
    _create_index(
        "ix_workflow_graph_provider_effects_reconciliation",
        "workflow_graph_provider_effects",
        ["effect_result", "reconciliation_state", "updated_at", "id"],
    )

    # ------------------------------------------------------------------
    # workflow_operation_groups：可撤销的 Graph Command 操作组及其 inverse。
    # ------------------------------------------------------------------
    if not _table_exists("workflow_operation_groups"):
        op.create_table(
            "workflow_operation_groups",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("graph_id", sa.String(length=36), nullable=False),
            sa.Column("actor_type", sa.String(length=40), nullable=False),
            sa.Column("summary", sa.String(length=500), nullable=False),
            sa.Column("base_revision", sa.Integer(), nullable=False),
            sa.Column("result_revision", sa.Integer(), nullable=False),
            sa.Column("operations_json", sa.JSON(), nullable=False),
            sa.Column("inverse_operations_json", sa.JSON(), nullable=False),
            sa.Column("history_kind", sa.String(length=16), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint(
                "actor_type IN ('user', 'agent', 'recipe', 'system')",
                name="ck_workflow_operation_groups_actor_type",
            ),
            sa.CheckConstraint(
                "history_kind IN ('edit', 'undo', 'redo')",
                name="ck_workflow_operation_groups_history_kind",
            ),
            sa.CheckConstraint("base_revision >= 0", name="ck_workflow_operation_groups_non_negative_base"),
            sa.CheckConstraint(
                "result_revision = (base_revision + 1)",
                name="ck_workflow_operation_groups_revision_step",
            ),
            sa.ForeignKeyConstraint(
                ["graph_id"], ["workflow_graphs.id"], ondelete="CASCADE", name="fk_workflow_operation_groups_graph_id"
            ),
            sa.UniqueConstraint("graph_id", "result_revision", name="uq_workflow_operation_groups_graph_revision"),
            sa.PrimaryKeyConstraint("id"),
        )
    _ensure_unique_constraint(
        "workflow_operation_groups",
        "uq_workflow_operation_groups_graph_revision",
        ["graph_id", "result_revision"],
    )
    _create_index("ix_workflow_operation_groups_graph_id", "workflow_operation_groups", ["graph_id"])

    # ------------------------------------------------------------------
    # workflow_graph_proposals：Agent 提出的多节点 ChangeSet。
    # ------------------------------------------------------------------
    if not _table_exists("workflow_graph_proposals"):
        op.create_table(
            "workflow_graph_proposals",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("graph_id", sa.String(length=36), nullable=False),
            sa.Column("conversation_id", sa.String(length=36), nullable=True),
            sa.Column("status", sa.String(length=16), nullable=False),
            sa.Column("summary", sa.String(length=500), nullable=False),
            sa.Column("base_graph_revision", sa.Integer(), nullable=False),
            sa.Column("change_set_json", sa.JSON(), nullable=False),
            sa.Column("operation_group_id", sa.String(length=36), nullable=True),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint(
                "status IN ('pending', 'confirmed', 'discarded')",
                name="ck_workflow_graph_proposals_status",
            ),
            sa.CheckConstraint(
                "base_graph_revision >= 0", name="ck_workflow_graph_proposals_non_negative_base"
            ),
            sa.ForeignKeyConstraint(
                ["graph_id"], ["workflow_graphs.id"], ondelete="CASCADE", name="fk_workflow_graph_proposals_graph_id"
            ),
            sa.ForeignKeyConstraint(
                ["operation_group_id"],
                ["workflow_operation_groups.id"],
                ondelete="SET NULL",
                name="fk_workflow_graph_proposals_operation_group_id",
            ),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index(
        "uq_workflow_graph_proposals_one_pending_per_graph",
        "workflow_graph_proposals",
        ["graph_id"],
        unique=True,
        where=("status = 'pending'", "status = 'pending'"),
    )

    # ------------------------------------------------------------------
    # 补齐 nodes -> artifacts 的两个外键（PG 需要；SQLite 已内联）。
    # ------------------------------------------------------------------
    if not is_sqlite:
        if not _foreign_key_exists("workflow_graph_nodes", "fk_workflow_graph_nodes_current_artifact_id"):
            op.create_foreign_key(
                "fk_workflow_graph_nodes_current_artifact_id",
                "workflow_graph_nodes",
                "workflow_graph_artifacts",
                ["current_artifact_id"],
                ["id"],
                ondelete="SET NULL",
            )
        if not _foreign_key_exists("workflow_graph_nodes", "fk_workflow_graph_nodes_pending_candidate_artifact_id"):
            op.create_foreign_key(
                "fk_workflow_graph_nodes_pending_candidate_artifact_id",
                "workflow_graph_nodes",
                "workflow_graph_artifacts",
                ["pending_candidate_artifact_id"],
                ["id"],
                ondelete="SET NULL",
            )


def downgrade() -> None:
    """图引擎表不做回滚：删除图数据属于破坏性操作，本迁移不提供下行路径。"""
