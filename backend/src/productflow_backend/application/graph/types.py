"""schema-v3 图引擎的核心类型。

对应 Go ``internal/graph/types.go``：节点类型闭集、边数据类型与端口角色、
ChangeSet / Operation、ActorType 与 schema / catalog 版本常量。

这里的类型是「词汇表」层的纯数据，不含 IO。节点目录（可编辑 config 字段、
accepts 矩阵）见 :mod:`productflow_backend.application.graph.catalog`。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

# SchemaVersion 是唯一在线工作流 schema，值为 3。
SCHEMA_VERSION = 3
# CatalogVersion 是 Node Catalog 合同版本；Web 与 Agent 共用同一份投影。
CATALOG_VERSION = 9
# DefaultGraphTitle 是空图画布与出生图未指定标题时的默认名。
DEFAULT_GRAPH_TITLE = "商品创意工作流"


class NodeType(StrEnum):
    """schema-v3 节点类型闭集，持久化在 workflow_graph_nodes.node_type。

    取值 product_source | image_asset | creative_brief | visual_system |
    image_prompt | image_generation。不是商品图种 image_type_key。
    """

    PRODUCT_SOURCE = "product_source"
    IMAGE_ASSET = "image_asset"
    CREATIVE_BRIEF = "creative_brief"
    VISUAL_SYSTEM = "visual_system"
    IMAGE_PROMPT = "image_prompt"
    IMAGE_GENERATION = "image_generation"


class EdgeDataType(StrEnum):
    """边携带的数据类型，由源节点输出类型决定，写入 workflow_graph_edges.data_type。"""

    PRODUCT_FACTS = "product_facts"
    IMAGE_ASSET = "image_asset"
    CREATIVE_BRIEF = "creative_brief"
    VISUAL_SYSTEM = "visual_system"
    PROMPT = "prompt"


class EdgeRole(StrEnum):
    """处理节点的命名输入端口；React Flow handle id 等于持久化边的 role。"""

    FACTS = "facts"
    REFERENCE = "reference"
    BRIEF = "brief"
    VISUAL_GUIDANCE = "visual_guidance"
    PROMPT = "prompt"


class ConfigStatus(StrEnum):
    """节点配置相对 Catalog 必填项与产物 digest 的就绪状态。"""

    INCOMPLETE = "incomplete"
    READY = "ready"
    STALE = "stale"


class ActorType(StrEnum):
    """谁写入这条 ChangeSet，落在 workflow_operation_groups.actor_type。"""

    USER = "user"
    AGENT = "agent"
    RECIPE = "recipe"
    SYSTEM = "system"


class HistoryKind(StrEnum):
    """编辑账本方向：edit 可被 Undo；undo 的 inverse 给 Redo；redo 行为同 edit。"""

    EDIT = "edit"
    UNDO = "undo"
    REDO = "redo"


class DocumentAction(StrEnum):
    """文稿候选的生成动作。"""

    COMPLETE = "complete"
    REWRITE = "rewrite"
    REPLACE = "replace"


@dataclass(frozen=True, slots=True)
class DocumentSectionDefinition:
    """文稿候选里一个可独立应用的 section 及其字段。"""

    key: str
    fields: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AppliedNode:
    """内存中的节点快照，供 Apply、Project 与 compiler 共用。"""

    id: str
    node_type: NodeType
    title: str = ""
    position_x: int = 0
    position_y: int = 0
    config: dict[str, Any] = field(default_factory=dict)
    # BoundAssetID 是 image_asset 绑定的 ProductImageAsset id；None 表示未绑定。绑定不是 reference 边。
    bound_asset_id: str | None = None
    group_id: str | None = None
    # document_origin 是内容节点文稿来源：seed | generated | authored | collaborative。
    document_origin: str = ""


@dataclass(frozen=True, slots=True)
class AppliedEdge:
    """一条已应用的连线；data_type 与 role 由 Catalog 在 Connect 时填入。"""

    id: str
    source_node_id: str
    target_node_id: str
    data_type: EdgeDataType
    role: EdgeRole
    order: int = 0


@dataclass(frozen=True, slots=True)
class AppliedGroup:
    """Apply 之后内存里的一层视觉分组。没有端口、运行、取消或嵌套。"""

    id: str
    title: str = ""


@dataclass(frozen=True, slots=True)
class AppliedGraph:
    """一次 Apply 之后的完整图；revision 随每次成功 ChangeSet 递增。"""

    revision: int = 0
    nodes: list[AppliedNode] = field(default_factory=list)
    edges: list[AppliedEdge] = field(default_factory=list)
    groups: list[AppliedGroup] = field(default_factory=list)


def empty_graph() -> AppliedGraph:
    """revision 0 的空图画布。空画布合法，可运行编辑、撤销和配方预览。"""
    return AppliedGraph(revision=0, nodes=[], edges=[], groups=[])


@dataclass(frozen=True, slots=True)
class CreateNodeOp:
    """创建节点。公开 ChangeSet 不得携带 document_origin。"""

    client_ref: str
    node_type: NodeType
    title: str = ""
    position_x: int = 0
    position_y: int = 0
    config: dict[str, Any] = field(default_factory=dict)
    bound_asset_id: str | None = None
    group_ref: str | None = None
    document_origin: str | None = None


@dataclass(frozen=True, slots=True)
class UpdateNodeConfigOp:
    """合并节点 config。未登记或退役 plan key 会被 Catalog 拒绝。"""

    node_ref: str
    config: dict[str, Any] = field(default_factory=dict)
    bound_asset_id: str | None = None
    # bound_asset_id_set 为 True 时才写入 bound_asset_id，区分「不改绑定」与「清空绑定」。
    bound_asset_id_set: bool = False
    document_origin: str | None = None


@dataclass(frozen=True, slots=True)
class RenameNodeOp:
    """只改节点标题，不影响 input digest，也不改绑定或 config。"""

    node_ref: str
    title: str


@dataclass(frozen=True, slots=True)
class DeleteNodeOp:
    """删节点及其所有关联边（入边 + 出边）；不删 ProductImageAsset。"""

    node_ref: str


@dataclass(frozen=True, slots=True)
class ConnectNodesOp:
    """按 Catalog accepts 推断 data_type 与 role；公开 payload 不带 role。"""

    client_ref: str
    source_ref: str
    target_ref: str
    order: int = 0


@dataclass(frozen=True, slots=True)
class DisconnectEdgeOp:
    """删除一条边。compiler 只读取入边，断开即从运行输入消失。"""

    edge_ref: str


@dataclass(frozen=True, slots=True)
class ReorderEdgesOp:
    """调整同一目标节点同一 role 下多条边的 order。"""

    node_ref: str
    role: EdgeRole
    edge_refs: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class NodeMove:
    """一次画布位移（像素坐标），不改变拓扑、绑定或 digest。"""

    ref: str
    x: int = 0
    y: int = 0


@dataclass(frozen=True, slots=True)
class MoveNodesOp:
    """批量更新节点画布坐标；不碰边、分组或 digest。"""

    nodes: tuple[NodeMove, ...] = ()


@dataclass(frozen=True, slots=True)
class CreateGroupOp:
    """创建一层视觉分组并把 member_refs 的 group_id 指过来。禁止嵌套分组。"""

    client_ref: str
    title: str = ""
    member_refs: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class MoveNodesToGroupOp:
    """把节点移入分组；group_ref 为 None 表示移出分组。"""

    group_ref: str | None = None
    node_refs: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RenameGroupOp:
    """只改分组标题，不移动成员、不影响 digest。"""

    group_ref: str
    title: str


@dataclass(frozen=True, slots=True)
class DissolveGroupOp:
    """删除分组行并把成员的 group_id 置空；节点留在画布上。"""

    group_ref: str


type Operation = (
    CreateNodeOp
    | UpdateNodeConfigOp
    | RenameNodeOp
    | DeleteNodeOp
    | ConnectNodesOp
    | DisconnectEdgeOp
    | ReorderEdgesOp
    | MoveNodesOp
    | CreateGroupOp
    | MoveNodesToGroupOp
    | RenameGroupOp
    | DissolveGroupOp
)

# GraphCommandOpNames 是 schema-v3 ChangeSet 的封闭 op 表，Agent tool JSON Schema 必须与此对齐。
GRAPH_COMMAND_OP_NAMES: tuple[str, ...] = (
    "create_node",
    "update_node_config",
    "rename_node",
    "delete_node",
    "connect_nodes",
    "disconnect_edge",
    "move_nodes",
    "create_group",
    "move_nodes_to_group",
    "rename_group",
    "dissolve_group",
    "reorder_edges",
)


@dataclass(frozen=True, slots=True)
class ChangeSet:
    """一次可逆图命令。Apply 成功后生成 inverse，供 Undo/Redo。"""

    base_graph_revision: int
    summary: str = ""
    actor_type: ActorType = ActorType.USER
    operations: tuple[Operation, ...] = ()


@dataclass(frozen=True, slots=True)
class CommandResult:
    """写入后的图身份与已应用快照。"""

    graph_id: str
    product_id: str
    title: str = ""
    active: bool = True
    schema_version: int = SCHEMA_VERSION
    revision: int = 0
    applied: AppliedGraph = field(default_factory=AppliedGraph)
    operation_group_id: str = ""
    history_kind: HistoryKind = HistoryKind.EDIT
