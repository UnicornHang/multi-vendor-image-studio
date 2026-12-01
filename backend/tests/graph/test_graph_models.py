"""schema-v3 图引擎 11 张表的契约测试：建表、字段、约束、索引与级联行为。

测试分三层：

- 模型层：表/列/CHECK/索引/外键的静态契约，与 Go 版 ``constraints.go`` 逐条对齐；
- 行为层：部分唯一索引与 CHECK 约束真的拒绝非法写入；
- 迁移层：Alembic 迁移后的库结构与 ORM 元数据不漂移。
"""

from __future__ import annotations

from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.config import Config
from alembic import command
from sqlalchemy.orm import Session, sessionmaker

from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.graph_models import (
    GraphDocumentOrigin,
    GraphNodeType,
    GraphRunScope,
    WorkflowGraph,
    WorkflowGraphArtifact,
    WorkflowGraphEdge,
    WorkflowGraphGroup,
    WorkflowGraphNode,
    WorkflowGraphNodeRun,
    WorkflowGraphProposal,
    WorkflowGraphProviderEffect,
    WorkflowGraphRun,
    WorkflowGraphRunEvent,
    WorkflowOperationGroup,
    graph_table_names,
)
from productflow_backend.infrastructure.db.models import Base, Product, new_id

EXPECTED_TABLE_NAMES = {
    "workflow_graphs",
    "workflow_graph_nodes",
    "workflow_graph_edges",
    "workflow_graph_groups",
    "workflow_graph_runs",
    "workflow_graph_node_runs",
    "workflow_graph_artifacts",
    "workflow_graph_provider_effects",
    "workflow_graph_run_events",
    "workflow_graph_proposals",
    "workflow_operation_groups",
}


def _check_constraint_names(table: sa.Table) -> set[str]:
    return {
        constraint.name
        for constraint in table.constraints
        if isinstance(constraint, sa.CheckConstraint) and constraint.name is not None
    }


def _index_names(table: sa.Table) -> set[str]:
    return {index.name for index in table.indexes}


def _unique_constraint_names(table: sa.Table) -> set[str]:
    return {
        constraint.name
        for constraint in table.constraints
        if isinstance(constraint, sa.UniqueConstraint) and constraint.name is not None
    }


def _foreign_key_map(table: sa.Table) -> dict[str, tuple[str, str | None]]:
    return {
        fk.parent.name: (fk.target_fullname, fk.ondelete)
        for fk in table.foreign_keys
    }


# ----------------------------------------------------------------------
# 建表 / 删表
# ----------------------------------------------------------------------


def test_graph_tables_are_registered_in_base_metadata() -> None:
    assert set(graph_table_names()) == EXPECTED_TABLE_NAMES
    for table_name in EXPECTED_TABLE_NAMES:
        assert table_name in Base.metadata.tables


def test_graph_tables_can_be_created_and_dropped() -> None:
    engine = sa.create_engine("sqlite://")
    tables = [Base.metadata.tables[name] for name in graph_table_names()]

    Base.metadata.create_all(engine, tables=tables)
    assert EXPECTED_TABLE_NAMES <= set(sa.inspect(engine).get_table_names())

    Base.metadata.drop_all(engine, tables=tables)
    assert not EXPECTED_TABLE_NAMES & set(sa.inspect(engine).get_table_names())


# ----------------------------------------------------------------------
# 表级契约：列、CHECK、唯一约束、索引、外键
# ----------------------------------------------------------------------


def test_graph_table_contract() -> None:
    table = WorkflowGraph.__table__
    assert table.c.id.type.length == 36
    assert not table.c.id.nullable
    assert table.c.id.default.arg.__name__ == new_id.__name__
    assert table.c.product_id.type.length == 36
    assert not table.c.product_id.nullable
    assert table.c.title.type.length == 255
    assert not table.c.title.nullable
    assert not table.c.active.nullable
    assert table.c.active.default.arg is True
    assert not table.c.schema_version.nullable
    assert table.c.schema_version.default.arg == 3
    assert not table.c.revision.nullable
    assert not table.c.created_at.nullable
    assert not table.c.updated_at.nullable
    assert _check_constraint_names(table) == {
        "ck_workflow_graphs_positive_revision",
        "ck_workflow_graphs_schema_version",
    }
    assert _index_names(table) == {
        "ix_workflow_graphs_product_id",
        "uq_workflow_graphs_one_active_per_product",
    }
    assert _foreign_key_map(table) == {"product_id": ("products.id", "CASCADE")}


def test_graph_node_table_contract() -> None:
    table = WorkflowGraphNode.__table__
    assert table.c.id.type.length == 36
    assert table.c.graph_id.type.length == 36
    assert not table.c.graph_id.nullable
    assert table.c.node_type.type.length == 40
    assert not table.c.node_type.nullable
    assert table.c.title.type.length == 255
    assert not table.c.position_x.nullable
    assert not table.c.position_y.nullable
    assert isinstance(table.c.config_json.type, sa.JSON)
    assert not table.c.config_json.nullable
    assert table.c.bound_image_asset_id.nullable
    assert table.c.group_id.nullable
    assert table.c.current_artifact_id.nullable
    assert table.c.pending_candidate_artifact_id.nullable
    assert table.c.document_origin.type.length == 40
    assert table.c.document_origin.nullable
    assert _check_constraint_names(table) == {
        "ck_workflow_graph_nodes_type",
        "ck_workflow_graph_nodes_document_origin",
        "ck_workflow_graph_nodes_content_origin_required",
    }
    assert _index_names(table) == {
        "ix_workflow_graph_nodes_graph_id",
        "ix_workflow_graph_nodes_bound_image_asset_id",
    }
    assert _foreign_key_map(table) == {
        "graph_id": ("workflow_graphs.id", "CASCADE"),
        "group_id": ("workflow_graph_groups.id", "SET NULL"),
        "current_artifact_id": ("workflow_graph_artifacts.id", "SET NULL"),
        "pending_candidate_artifact_id": ("workflow_graph_artifacts.id", "SET NULL"),
    }


def test_graph_edge_table_contract() -> None:
    table = WorkflowGraphEdge.__table__
    assert table.c.source_node_id.type.length == 36
    assert not table.c.source_node_id.nullable
    assert table.c.target_node_id.type.length == 36
    assert not table.c.target_node_id.nullable
    assert table.c.data_type.type.length == 40
    assert not table.c.data_type.nullable
    assert table.c.role.type.length == 40
    assert not table.c.role.nullable
    assert not table.c.sort_order.nullable
    assert _check_constraint_names(table) == {
        "ck_workflow_graph_edges_data_type",
        "ck_workflow_graph_edges_role",
        "ck_workflow_graph_edges_non_negative_order",
    }
    assert _unique_constraint_names(table) == {"uq_workflow_graph_edges_pair_role"}
    assert _index_names(table) == {"ix_workflow_graph_edges_graph_id"}
    assert _foreign_key_map(table) == {
        "graph_id": ("workflow_graphs.id", "CASCADE"),
        "source_node_id": ("workflow_graph_nodes.id", "CASCADE"),
        "target_node_id": ("workflow_graph_nodes.id", "CASCADE"),
    }


def test_graph_group_table_contract() -> None:
    table = WorkflowGraphGroup.__table__
    assert not table.c.graph_id.nullable
    assert table.c.title.type.length == 255
    assert not table.c.sort_order.nullable
    assert _check_constraint_names(table) == {"ck_workflow_graph_groups_non_negative_order"}
    assert _index_names(table) == {"ix_workflow_graph_groups_graph_id"}
    assert _foreign_key_map(table) == {"graph_id": ("workflow_graphs.id", "CASCADE")}


def test_graph_run_table_contract() -> None:
    table = WorkflowGraphRun.__table__
    assert table.c.queue_execution_id.type.length == 36
    assert not table.c.queue_execution_id.nullable
    assert not table.c.status.nullable
    assert table.c.status.type.length == 40
    assert not table.c.run_scope.nullable
    assert table.c.run_scope.type.length == 40
    assert table.c.requested_node_id.nullable
    assert not table.c.graph_revision.nullable
    assert isinstance(table.c.snapshot_json.type, sa.JSON)
    assert not table.c.snapshot_json.nullable
    assert not table.c.is_retryable.nullable
    assert table.c.execution_lease_token.nullable
    assert table.c.execution_lease_expires_at.nullable
    assert not table.c.started_at.nullable
    assert table.c.finished_at.nullable
    assert _check_constraint_names(table) == {
        "ck_workflow_graph_runs_positive_revision",
        "ck_workflow_graph_runs_scope",
        "ck_workflow_graph_runs_status",
        "ck_workflow_graph_runs_execution_lease_pair",
    }
    assert _index_names(table) == {
        "ix_workflow_graph_runs_graph_id",
        "ix_workflow_graph_runs_graph_started",
        "ix_workflow_graph_runs_execution_lease",
        "uq_workflow_graph_runs_one_active_per_graph",
    }
    assert _foreign_key_map(table) == {"graph_id": ("workflow_graphs.id", "CASCADE")}


def test_graph_node_run_table_contract() -> None:
    table = WorkflowGraphNodeRun.__table__
    assert not table.c.graph_run_id.nullable
    assert table.c.node_id.nullable
    assert not table.c.status.nullable
    assert not table.c.sort_order.nullable
    assert table.c.compiled_context_json.nullable
    assert table.c.output_json.nullable
    assert table.c.active_attempt_id.nullable
    assert not table.c.attempt_count.nullable
    assert table.c.progress_phase.type.length == 80
    assert table.c.progress_phase.nullable
    assert table.c.planned_action.type.length == 40
    assert table.c.planned_action.nullable
    assert _check_constraint_names(table) == {
        "ck_workflow_graph_node_runs_status",
        "ck_workflow_graph_node_runs_progress_phase",
        "ck_workflow_graph_node_runs_planned_action",
        "ck_workflow_graph_node_runs_non_negative_order",
        "ck_workflow_graph_node_runs_non_negative_attempt_count",
    }
    assert _index_names(table) == {
        "ix_workflow_graph_node_runs_run_node",
        "uq_workflow_graph_node_runs_one_active_per_node",
    }
    assert _foreign_key_map(table) == {
        "graph_run_id": ("workflow_graph_runs.id", "CASCADE"),
        "node_id": ("workflow_graph_nodes.id", "SET NULL"),
    }


def test_graph_artifact_table_contract() -> None:
    table = WorkflowGraphArtifact.__table__
    assert not table.c.graph_id.nullable
    assert table.c.node_id.nullable
    assert table.c.node_run_id.nullable
    assert not table.c.artifact_type.nullable
    assert not table.c.schema_version.nullable
    assert table.c.schema_version.default.arg == 3
    assert not table.c.graph_revision.nullable
    assert isinstance(table.c.payload_json.type, sa.JSON)
    assert not table.c.payload_hash.nullable
    assert table.c.payload_hash.type.length == 64
    assert not table.c.input_digest.nullable
    assert table.c.input_digest.type.length == 64
    assert table.c.document_action.nullable
    assert table.c.base_document_hash.nullable
    assert table.c.product_image_asset_id.nullable
    assert table.c.provider_name.nullable
    assert table.c.provider_model.nullable
    assert _check_constraint_names(table) == {
        "ck_workflow_graph_artifacts_type",
        "ck_workflow_graph_artifacts_schema_version",
        "ck_workflow_graph_artifacts_positive_revision",
        "ck_workflow_graph_artifacts_input_digest",
        "ck_workflow_graph_artifacts_payload_hash",
        "ck_workflow_graph_artifacts_document_action",
        "ck_workflow_graph_artifacts_base_document_hash",
    }
    assert _unique_constraint_names(table) == {"uq_workflow_graph_artifacts_node_run_id"}
    assert _index_names(table) == {
        "ix_workflow_graph_artifacts_graph_id",
        "ix_workflow_graph_artifacts_node_id",
    }
    assert _foreign_key_map(table) == {
        "graph_id": ("workflow_graphs.id", "CASCADE"),
        "node_id": ("workflow_graph_nodes.id", "SET NULL"),
        "node_run_id": ("workflow_graph_node_runs.id", "SET NULL"),
    }


def test_graph_provider_effect_table_contract() -> None:
    table = WorkflowGraphProviderEffect.__table__
    assert not table.c.node_run_id.nullable
    assert table.c.operation_key.type.length == 255
    assert not table.c.operation_key.nullable
    assert not table.c.effect_kind.nullable
    assert table.c.request_hash.type.length == 64
    assert not table.c.request_hash.nullable
    assert not table.c.provider_name.nullable
    assert not table.c.attempt_id.nullable
    assert not table.c.effect_result.nullable
    assert not table.c.reconciliation_state.nullable
    assert table.c.quota_key.nullable
    assert _check_constraint_names(table) == {
        "ck_workflow_graph_provider_effects_effect_result",
        "ck_workflow_graph_provider_effects_reconciliation_state",
        "ck_workflow_graph_provider_effects_request_hash",
    }
    assert _unique_constraint_names(table) == {
        "uq_workflow_graph_provider_effects_node_run_id",
        "uq_workflow_graph_provider_effects_operation_key",
    }
    assert _index_names(table) == {"ix_workflow_graph_provider_effects_reconciliation"}
    assert _foreign_key_map(table) == {"node_run_id": ("workflow_graph_node_runs.id", "CASCADE")}


def test_graph_run_event_table_contract() -> None:
    table = WorkflowGraphRunEvent.__table__
    assert not table.c.graph_run_id.nullable
    assert not table.c.sequence.nullable
    assert table.c.kind.type.length == 64
    assert not table.c.kind.nullable
    assert table.c.node_run_id.nullable
    assert isinstance(table.c.payload_json.type, sa.JSON)
    assert not table.c.payload_json.nullable
    assert _check_constraint_names(table) == {
        "ck_workflow_graph_run_events_positive_sequence",
        "ck_workflow_graph_run_events_kind",
    }
    assert _unique_constraint_names(table) == {"uq_workflow_graph_run_events_run_sequence"}
    assert _index_names(table) == {"ix_workflow_graph_run_events_run_sequence"}
    assert _foreign_key_map(table) == {
        "graph_run_id": ("workflow_graph_runs.id", "CASCADE"),
        "node_run_id": ("workflow_graph_node_runs.id", "SET NULL"),
    }


def test_graph_proposal_table_contract() -> None:
    table = WorkflowGraphProposal.__table__
    assert not table.c.graph_id.nullable
    assert table.c.conversation_id.nullable
    assert not table.c.status.nullable
    assert table.c.status.type.length == 16
    assert not table.c.summary.nullable
    assert not table.c.base_graph_revision.nullable
    assert isinstance(table.c.change_set_json.type, sa.JSON)
    assert not table.c.change_set_json.nullable
    assert table.c.operation_group_id.nullable
    assert table.c.resolved_at.nullable
    assert _check_constraint_names(table) == {
        "ck_workflow_graph_proposals_status",
        "ck_workflow_graph_proposals_non_negative_base",
    }
    assert _index_names(table) == {"uq_workflow_graph_proposals_one_pending_per_graph"}
    assert _foreign_key_map(table) == {
        "graph_id": ("workflow_graphs.id", "CASCADE"),
        "operation_group_id": ("workflow_operation_groups.id", "SET NULL"),
    }


def test_operation_group_table_contract() -> None:
    table = WorkflowOperationGroup.__table__
    assert not table.c.graph_id.nullable
    assert not table.c.actor_type.nullable
    assert table.c.actor_type.type.length == 40
    assert not table.c.summary.nullable
    assert not table.c.base_revision.nullable
    assert not table.c.result_revision.nullable
    assert isinstance(table.c.operations_json.type, sa.JSON)
    assert not table.c.operations_json.nullable
    assert isinstance(table.c.inverse_operations_json.type, sa.JSON)
    assert not table.c.inverse_operations_json.nullable
    assert not table.c.history_kind.nullable
    assert table.c.history_kind.type.length == 16
    assert _check_constraint_names(table) == {
        "ck_workflow_operation_groups_actor_type",
        "ck_workflow_operation_groups_history_kind",
        "ck_workflow_operation_groups_non_negative_base",
        "ck_workflow_operation_groups_revision_step",
    }
    assert _unique_constraint_names(table) == {"uq_workflow_operation_groups_graph_revision"}
    assert _index_names(table) == {"ix_workflow_operation_groups_graph_id"}
    assert _foreign_key_map(table) == {"graph_id": ("workflow_graphs.id", "CASCADE")}


# ----------------------------------------------------------------------
# 行为层：CHECK 与部分唯一索引真的拒绝非法写入
# ----------------------------------------------------------------------


def _product(session: Session) -> Product:
    product = Product(name="图引擎商品")
    session.add(product)
    session.flush()
    return product


def test_only_one_active_graph_per_product(db_session: Session) -> None:
    """同一商品只能有一张 active 图：部分唯一索引生效。"""

    product = _product(db_session)
    db_session.add(WorkflowGraph(product_id=product.id, title="第一张", active=True))
    db_session.flush()

    db_session.add(WorkflowGraph(product_id=product.id, title="第二张", active=True))
    with pytest.raises(sa.exc.IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_inactive_graph_does_not_block_second_active_graph(db_session: Session) -> None:
    """非 active 图不占用唯一槽位。"""

    product = _product(db_session)
    db_session.add(WorkflowGraph(product_id=product.id, title="历史图", active=False))
    db_session.flush()

    db_session.add(WorkflowGraph(product_id=product.id, title="在线图", active=True))
    db_session.flush()
    assert db_session.query(WorkflowGraph).filter(WorkflowGraph.active.is_(True)).count() == 1


def test_only_one_active_node_run_per_node(db_session: Session) -> None:
    """同一节点同时最多一个活动 node run：部分唯一索引生效。"""

    product = _product(db_session)
    graph = WorkflowGraph(product_id=product.id, title="图")
    db_session.add(graph)
    db_session.flush()
    node = WorkflowGraphNode(
        graph_id=graph.id,
        node_type=GraphNodeType.IMAGE_GENERATION.value,
        title="生图节点",
    )
    db_session.add(node)
    db_session.flush()
    run = WorkflowGraphRun(graph_id=graph.id, status="running", run_scope=GraphRunScope.NODE.value)
    db_session.add(run)
    db_session.flush()

    db_session.add(WorkflowGraphNodeRun(graph_run_id=run.id, node_id=node.id, status="running"))
    db_session.flush()

    db_session.add(WorkflowGraphNodeRun(graph_run_id=run.id, node_id=node.id, status="queued"))
    with pytest.raises(sa.exc.IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_document_origin_check_rejects_unknown_value(db_session: Session) -> None:
    """document_origin 只接受 seed/generated/authored/collaborative。"""

    product = _product(db_session)
    graph = WorkflowGraph(product_id=product.id, title="图")
    db_session.add(graph)
    db_session.flush()

    db_session.add(
        WorkflowGraphNode(
            graph_id=graph.id,
            node_type=GraphNodeType.IMAGE_PROMPT.value,
            title="提示词节点",
            document_origin="draft",
        )
    )
    with pytest.raises(sa.exc.IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_document_origin_check_accepts_all_four_values(db_session: Session) -> None:
    product = _product(db_session)
    graph = WorkflowGraph(product_id=product.id, title="图")
    db_session.add(graph)
    db_session.flush()

    for origin in GraphDocumentOrigin:
        db_session.add(
            WorkflowGraphNode(
                graph_id=graph.id,
                node_type=GraphNodeType.IMAGE_PROMPT.value,
                title=f"节点-{origin.value}",
                document_origin=origin.value,
            )
        )
    db_session.flush()
    assert db_session.query(WorkflowGraphNode).count() == len(GraphDocumentOrigin)


def test_content_node_requires_a_valid_document_origin(db_session: Session) -> None:
    """内容节点（creative_brief/visual_system/image_prompt）必须带合法 origin。"""

    product = _product(db_session)
    graph = WorkflowGraph(product_id=product.id, title="图")
    db_session.add(graph)
    db_session.flush()

    db_session.add(
        WorkflowGraphNode(
            graph_id=graph.id,
            node_type=GraphNodeType.CREATIVE_BRIEF.value,
            title="缺 origin 的文案节点",
        )
    )
    with pytest.raises(sa.exc.IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_run_scope_check_rejects_unknown_value(db_session: Session) -> None:
    """run_scope 只接受 node/to_node/graph/selection。"""

    product = _product(db_session)
    graph = WorkflowGraph(product_id=product.id, title="图")
    db_session.add(graph)
    db_session.flush()

    db_session.add(WorkflowGraphRun(graph_id=graph.id, status="running", run_scope="everything"))
    with pytest.raises(sa.exc.IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_run_scope_check_accepts_all_four_values(db_session: Session) -> None:
    product = _product(db_session)
    graph = WorkflowGraph(product_id=product.id, title="图")
    db_session.add(graph)
    db_session.flush()

    for scope in GraphRunScope:
        db_session.add(WorkflowGraphRun(graph_id=graph.id, status="queued", run_scope=scope.value))
    db_session.flush()
    assert db_session.query(WorkflowGraphRun).count() == len(GraphRunScope)


def test_graph_schema_version_is_fixed_to_three(db_session: Session) -> None:
    product = _product(db_session)
    db_session.add(WorkflowGraph(product_id=product.id, title="图", schema_version=2))
    with pytest.raises(sa.exc.IntegrityError):
        db_session.flush()
    db_session.rollback()


# ----------------------------------------------------------------------
# 级联行为：SQLite 默认不开外键强制，需要显式打开
# ----------------------------------------------------------------------


@pytest.fixture()
def enforcing_session(tmp_path: Path) -> Session:
    """开 ``PRAGMA foreign_keys=ON`` 的 SQLite 会话，用于验证级联行为。"""

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'cascade.db'}")

    @sa.event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    session = factory()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def test_deleting_graph_cascades_to_nodes_edges_and_runs(enforcing_session: Session) -> None:
    """删图级联到节点/边/分组/运行/节点运行/产物/事件。"""

    session = enforcing_session
    product = _product(session)
    graph = WorkflowGraph(product_id=product.id, title="图")
    session.add(graph)
    session.flush()
    node = WorkflowGraphNode(
        graph_id=graph.id,
        node_type=GraphNodeType.IMAGE_GENERATION.value,
        title="节点",
    )
    session.add(node)
    session.flush()
    group = WorkflowGraphGroup(graph_id=graph.id, title="分组")
    session.add(group)
    session.flush()
    session.add(
        WorkflowGraphEdge(
            graph_id=graph.id,
            source_node_id=node.id,
            target_node_id=node.id,
            data_type="prompt",
            role="prompt",
        )
    )
    run = WorkflowGraphRun(graph_id=graph.id, status="running", run_scope=GraphRunScope.GRAPH.value)
    session.add(run)
    session.flush()
    node_run = WorkflowGraphNodeRun(graph_run_id=run.id, node_id=node.id, status="running")
    session.add(node_run)
    session.flush()
    session.add(
        WorkflowGraphArtifact(
            graph_id=graph.id,
            node_id=node.id,
            node_run_id=node_run.id,
            artifact_type="prompt",
            payload_hash="a" * 64,
            input_digest="b" * 64,
        )
    )
    session.add(
        WorkflowGraphRunEvent(graph_run_id=run.id, sequence=1, kind="run.started", node_run_id=node_run.id)
    )
    session.flush()

    session.delete(graph)
    session.commit()

    assert session.query(WorkflowGraphNode).count() == 0
    assert session.query(WorkflowGraphEdge).count() == 0
    assert session.query(WorkflowGraphGroup).count() == 0
    assert session.query(WorkflowGraphRun).count() == 0
    assert session.query(WorkflowGraphNodeRun).count() == 0
    assert session.query(WorkflowGraphArtifact).count() == 0
    assert session.query(WorkflowGraphRunEvent).count() == 0


def test_deleting_node_sets_artifact_and_node_run_links_to_null(enforcing_session: Session) -> None:
    """删节点时产物与节点运行的 node_id 置空（SET NULL），不连带删除。"""

    session = enforcing_session
    product = _product(session)
    graph = WorkflowGraph(product_id=product.id, title="图")
    session.add(graph)
    session.flush()
    node = WorkflowGraphNode(
        graph_id=graph.id,
        node_type=GraphNodeType.IMAGE_GENERATION.value,
        title="节点",
    )
    session.add(node)
    session.flush()
    run = WorkflowGraphRun(graph_id=graph.id, status="running", run_scope=GraphRunScope.GRAPH.value)
    session.add(run)
    session.flush()
    node_run = WorkflowGraphNodeRun(graph_run_id=run.id, node_id=node.id, status="running")
    session.add(node_run)
    session.flush()
    artifact = WorkflowGraphArtifact(
        graph_id=graph.id,
        node_id=node.id,
        node_run_id=node_run.id,
        artifact_type="prompt",
        payload_hash="a" * 64,
        input_digest="b" * 64,
    )
    session.add(artifact)
    session.flush()

    session.delete(node)
    session.commit()

    session.refresh(artifact)
    session.refresh(node_run)
    assert artifact.node_id is None
    assert node_run.node_id is None


def test_deleting_node_run_cascades_to_provider_effects(enforcing_session: Session) -> None:
    """删节点运行级联删除 provider 对账记录。"""

    session = enforcing_session
    product = _product(session)
    graph = WorkflowGraph(product_id=product.id, title="图")
    session.add(graph)
    session.flush()
    run = WorkflowGraphRun(graph_id=graph.id, status="running", run_scope=GraphRunScope.GRAPH.value)
    session.add(run)
    session.flush()
    node_run = WorkflowGraphNodeRun(graph_run_id=run.id, status="running")
    session.add(node_run)
    session.flush()
    session.add(
        WorkflowGraphProviderEffect(
            node_run_id=node_run.id,
            operation_key="op-1",
            effect_kind="image_generation",
            request_hash="c" * 64,
            provider_name="mock",
            attempt_id="attempt-1",
            effect_result="pending",
            reconciliation_state="not_requested",
        )
    )
    session.flush()

    session.delete(node_run)
    session.commit()

    assert session.query(WorkflowGraphProviderEffect).count() == 0


def test_deleting_operation_group_sets_proposal_link_to_null(enforcing_session: Session) -> None:
    """删操作组时提案的 operation_group_id 置空（SET NULL）。"""

    session = enforcing_session
    product = _product(session)
    graph = WorkflowGraph(product_id=product.id, title="图")
    session.add(graph)
    session.flush()
    operation_group = WorkflowOperationGroup(
        graph_id=graph.id,
        actor_type="agent",
        summary="提案操作组",
        base_revision=0,
        result_revision=1,
    )
    session.add(operation_group)
    session.flush()
    proposal = WorkflowGraphProposal(
        graph_id=graph.id,
        status="pending",
        summary="Agent 提案",
        base_graph_revision=1,
        operation_group_id=operation_group.id,
    )
    session.add(proposal)
    session.flush()

    session.delete(operation_group)
    session.commit()

    session.refresh(proposal)
    assert proposal.operation_group_id is None


def test_deleting_product_cascades_to_graphs(enforcing_session: Session) -> None:
    """删商品级联到图（product_id CASCADE）。"""

    session = enforcing_session
    product = _product(session)
    graph = WorkflowGraph(product_id=product.id, title="图")
    session.add(graph)
    session.flush()

    session.delete(product)
    session.commit()

    assert session.query(WorkflowGraph).count() == 0


# ----------------------------------------------------------------------
# 迁移层：迁移后的库结构与 ORM 元数据不漂移
# ----------------------------------------------------------------------


def _migrated_engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> sa.Engine:
    database_path = tmp_path / "graph-migration.db"
    monkeypatch.setenv("ADMIN_ACCESS_KEY", "super-secret-admin-key")
    monkeypatch.setenv("SESSION_SECRET", "super-secret-session-key-123")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database_path}")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/9")
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path / "storage"))
    get_settings.cache_clear()

    backend_dir = Path(__file__).resolve().parents[2]
    config = Config(str(backend_dir / "alembic.ini"))
    config.set_main_option("script_location", str(backend_dir / "alembic"))
    command.upgrade(config, "head")

    get_settings.cache_clear()
    return sa.create_engine(f"sqlite:///{database_path}")


def test_migration_creates_all_graph_tables(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    engine = _migrated_engine(tmp_path, monkeypatch)
    try:
        table_names = set(sa.inspect(engine).get_table_names())
        assert EXPECTED_TABLE_NAMES <= table_names
    finally:
        engine.dispose()


def test_migrated_schema_matches_orm_metadata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """迁移建出的列、CHECK、唯一约束与索引要和 ORM 元数据一致。"""

    engine = _migrated_engine(tmp_path, monkeypatch)
    try:
        inspector = sa.inspect(engine)
        for table_name in EXPECTED_TABLE_NAMES:
            model_table = Base.metadata.tables[table_name]
            migrated_columns = {column["name"] for column in inspector.get_columns(table_name)}
            assert migrated_columns == {column.name for column in model_table.columns}, table_name

            migrated_checks = {
                constraint["name"]
                for constraint in inspector.get_check_constraints(table_name)
                if constraint["name"]
            }
            assert migrated_checks == _check_constraint_names(model_table), table_name

            migrated_uniques = {
                constraint["name"]
                for constraint in inspector.get_unique_constraints(table_name)
                if constraint["name"]
            }
            assert migrated_uniques == _unique_constraint_names(model_table), table_name

            migrated_indexes = {index["name"] for index in inspector.get_indexes(table_name)}
            assert migrated_indexes == _index_names(model_table), table_name
    finally:
        engine.dispose()


def test_migration_is_idempotent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """重复执行迁移不报错（每张表与每个索引都有存在性守卫）。"""

    database_path = tmp_path / "graph-idempotent.db"
    monkeypatch.setenv("ADMIN_ACCESS_KEY", "super-secret-admin-key")
    monkeypatch.setenv("SESSION_SECRET", "super-secret-session-key-123")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database_path}")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/9")
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path / "storage"))
    get_settings.cache_clear()

    backend_dir = Path(__file__).resolve().parents[2]
    config = Config(str(backend_dir / "alembic.ini"))
    config.set_main_option("script_location", str(backend_dir / "alembic"))
    command.upgrade(config, "head")

    # 回退到上一版本再升级一次，模拟迁移重跑。
    command.stamp(config, "20261129_0030")
    command.upgrade(config, "head")

    engine = sa.create_engine(f"sqlite:///{database_path}")
    try:
        table_names = set(sa.inspect(engine).get_table_names())
        assert EXPECTED_TABLE_NAMES <= table_names
    finally:
        engine.dispose()
        get_settings.cache_clear()
