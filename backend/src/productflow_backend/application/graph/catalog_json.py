"""Node Catalog 的机器可读投影。

对应 Go ``internal/graph/catalog_json.go``：``CatalogJSON()`` 与
``CatalogIndexJSON()``，Web 与 Agent 共用同一份节点合同。

Web/Agent 的契约与 Go 版逐字段一致：节点类型、输出数据类型、kind、accepts、
config_fields、document_actions、document_sections。index 版只保留 config 字段的 key。
"""

from __future__ import annotations

from typing import Any

from productflow_backend.application.graph.catalog import (
    ConfigField,
    catalog_accepts,
    graph_node_output_type,
    node_config_fields,
)
from productflow_backend.application.graph.types import (
    CATALOG_VERSION,
    DocumentAction,
    DocumentSectionDefinition,
    NodeType,
)

# catalog_node_order 是节点目录的稳定顺序。
CATALOG_NODE_ORDER: tuple[NodeType, ...] = (
    NodeType.PRODUCT_SOURCE,
    NodeType.IMAGE_ASSET,
    NodeType.CREATIVE_BRIEF,
    NodeType.VISUAL_SYSTEM,
    NodeType.IMAGE_PROMPT,
    NodeType.IMAGE_GENERATION,
)

# 内容节点（持有可编辑文稿）。它们才有 document_actions 与 document_sections。
_CONTENT_NODE_TYPES: frozenset[NodeType] = frozenset(
    {NodeType.CREATIVE_BRIEF, NodeType.VISUAL_SYSTEM, NodeType.IMAGE_PROMPT}
)

# 文稿候选可独立应用的 section。未知节点类型没有 section。
_DOCUMENT_SECTIONS: dict[NodeType, tuple[DocumentSectionDefinition, ...]] = {
    NodeType.CREATIVE_BRIEF: (
        DocumentSectionDefinition(key="objective", fields=("goal", "key_messages")),
        DocumentSectionDefinition(key="requirements", fields=("required_elements",)),
        DocumentSectionDefinition(key="gaps", fields=("fact_gaps",)),
        DocumentSectionDefinition(key="guardrails", fields=("prohibitions",)),
    ),
    NodeType.VISUAL_SYSTEM: (
        DocumentSectionDefinition(key="style", fields=("style",)),
        DocumentSectionDefinition(key="palette", fields=("colors",)),
    ),
    NodeType.IMAGE_PROMPT: (
        DocumentSectionDefinition(key="objective", fields=("design_goal",)),
        DocumentSectionDefinition(key="subject", fields=("product_fidelity",)),
        DocumentSectionDefinition(
            key="composition",
            fields=(
                "composition.layout",
                "composition.viewpoint",
                "composition.product_share_percent",
                "content.background",
            ),
        ),
        DocumentSectionDefinition(
            key="visual_style",
            fields=("content.focus", "content.selling_points", "content.decorations", "atmosphere"),
        ),
        DocumentSectionDefinition(key="copy", fields=("text", "composition.copy_regions")),
        DocumentSectionDefinition(key="constraints", fields=("shared_rules", "creative_boundary")),
    ),
}


def is_content_node_type(node_type: NodeType) -> bool:
    """内容节点持有可编辑文稿，因此有 document_actions 与 document_sections。"""
    return node_type in _CONTENT_NODE_TYPES


def catalog_document_actions(node_type: NodeType) -> list[str]:
    """内容节点支持补全 / 重写 / 替换三种文稿动作；其余节点没有。"""
    if not is_content_node_type(node_type):
        return []
    return [DocumentAction.COMPLETE, DocumentAction.REWRITE, DocumentAction.REPLACE]


def document_sections(node_type: NodeType) -> list[dict[str, Any]] | None:
    """文稿候选可独立应用的 section；未知类型返回 None（与 Go 的 nil 一致）。"""
    sections = _DOCUMENT_SECTIONS.get(node_type)
    if sections is None:
        return None
    return [{"key": section.key, "fields": list(section.fields)} for section in sections]


def catalog_json() -> dict[str, Any]:
    """完整的节点目录投影。"""
    nodes: list[dict[str, Any]] = []
    for node_type in CATALOG_NODE_ORDER:
        fields = node_config_fields(node_type) or ()
        kind = "source"
        if is_content_node_type(node_type):
            kind = "document"
        elif node_type == NodeType.IMAGE_GENERATION:
            kind = "effect"
        nodes.append(
            {
                "node_type": node_type,
                "output_data_type": graph_node_output_type(node_type),
                "kind": kind,
                "accepts": [
                    {
                        "data_type": contract.data_type,
                        "role": contract.role,
                        "max_count": contract.max_count,
                        "required_to_run": contract.required_to_run,
                    }
                    for contract in catalog_accepts(node_type)
                ],
                "config_fields": [config_field_json(field) for field in fields],
                "document_actions": catalog_document_actions(node_type),
                "document_sections": document_sections(node_type),
            }
        )
    return {"version": CATALOG_VERSION, "nodes": nodes}


def catalog_index_json() -> dict[str, Any]:
    """catalog_json 的瘦身版：config_fields 只保留 key 列表。"""
    full = catalog_json()
    nodes: list[dict[str, Any]] = []
    for node in full["nodes"]:
        item = {key: value for key, value in node.items() if key != "config_fields"}
        item["config_field_keys"] = [field["key"] for field in node["config_fields"]]
        nodes.append(item)
    return {"version": full["version"], "nodes": nodes}


def config_field_json(field: ConfigField) -> dict[str, Any]:
    """把 Catalog 字段投成 Web/Agent JSON。choices 缺省是空数组不是 null。"""
    visible: dict[str, Any] | None = None
    if field.visible_when is not None:
        visible = {
            "field": field.visible_when.field,
            "op": field.visible_when.op,
            "values": list(field.visible_when.values),
        }
    return {
        "key": field.key,
        "value_kind": field.value_kind,
        "control": field.control,
        "required": field.required,
        "label_key": field.label_key or None,
        "hint_key": field.hint_key or None,
        "toggle_label_key": field.toggle_label_key or None,
        "choices": list(field.choices),
        "min_value": field.min_value,
        "max_value": field.max_value,
        "max_length": field.max_length,
        "default": _clone_json(field.default_value),
        "panel": field.panel or None,
        "visible_when": visible,
        "affects_digest": field.affects_digest,
        "fields": [config_field_json(child) for child in field.fields],
    }


def _clone_json(value: Any) -> Any:
    """深拷贝 dict / list；标量原样返回。"""
    if isinstance(value, dict):
        return {key: _clone_json(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_clone_json(item) for item in value]
    if isinstance(value, tuple):
        return [_clone_json(item) for item in value]
    return value
