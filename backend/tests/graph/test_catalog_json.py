"""Node Catalog 机器可读投影的契约测试。

对应 Go ``internal/graph/catalog_json.go``：``CatalogJSON()`` 与
``CatalogIndexJSON()`` 的结构、字段名与关键取值。Web 与 Agent 共用这份投影。
"""

from __future__ import annotations

from productflow_backend.application.graph.catalog_json import (
    CATALOG_NODE_ORDER,
    catalog_document_actions,
    catalog_index_json,
    catalog_json,
    document_sections,
    is_content_node_type,
)
from productflow_backend.application.graph.types import CATALOG_VERSION, EdgeDataType, EdgeRole, NodeType

# config 字段 JSON 的完整键集合（对应 Go configFieldJSON）。
EXPECTED_FIELD_KEYS = {
    "key",
    "value_kind",
    "control",
    "required",
    "label_key",
    "hint_key",
    "toggle_label_key",
    "choices",
    "min_value",
    "max_value",
    "max_length",
    "default",
    "panel",
    "visible_when",
    "affects_digest",
    "fields",
}

# 节点 JSON 的完整键集合（对应 Go CatalogJSON 的 map 键）。
EXPECTED_NODE_KEYS = {
    "node_type",
    "output_data_type",
    "kind",
    "accepts",
    "config_fields",
    "document_actions",
    "document_sections",
}


def _node(payload: dict, node_type: NodeType) -> dict:
    for node in payload["nodes"]:
        if node["node_type"] == node_type:
            return node
    raise AssertionError(f"目录里没有 {node_type}")


def _field(node: dict, key: str) -> dict:
    for field in node["config_fields"]:
        if field["key"] == key:
            return field
    raise AssertionError(f"{node['node_type']} 没有 {key} 字段")


def test_catalog_version_matches():
    assert catalog_json()["version"] == CATALOG_VERSION
    assert catalog_index_json()["version"] == CATALOG_VERSION


def test_node_order_is_stable():
    assert [node["node_type"] for node in catalog_json()["nodes"]] == list(CATALOG_NODE_ORDER)
    assert CATALOG_NODE_ORDER[0] == NodeType.PRODUCT_SOURCE
    assert CATALOG_NODE_ORDER[-1] == NodeType.IMAGE_GENERATION


def test_six_nodes_with_full_key_set():
    nodes = catalog_json()["nodes"]
    assert len(nodes) == 6
    for node in nodes:
        assert set(node) == EXPECTED_NODE_KEYS


def test_node_kind_and_output_data_type():
    payload = catalog_json()
    assert _node(payload, NodeType.PRODUCT_SOURCE)["kind"] == "source"
    assert _node(payload, NodeType.PRODUCT_SOURCE)["output_data_type"] == EdgeDataType.PRODUCT_FACTS
    assert _node(payload, NodeType.IMAGE_ASSET)["kind"] == "source"
    assert _node(payload, NodeType.IMAGE_ASSET)["output_data_type"] == EdgeDataType.IMAGE_ASSET
    assert _node(payload, NodeType.CREATIVE_BRIEF)["kind"] == "document"
    assert _node(payload, NodeType.CREATIVE_BRIEF)["output_data_type"] == EdgeDataType.CREATIVE_BRIEF
    assert _node(payload, NodeType.VISUAL_SYSTEM)["kind"] == "document"
    assert _node(payload, NodeType.VISUAL_SYSTEM)["output_data_type"] == EdgeDataType.VISUAL_SYSTEM
    assert _node(payload, NodeType.IMAGE_PROMPT)["kind"] == "document"
    assert _node(payload, NodeType.IMAGE_PROMPT)["output_data_type"] == EdgeDataType.PROMPT
    assert _node(payload, NodeType.IMAGE_GENERATION)["kind"] == "effect"
    assert _node(payload, NodeType.IMAGE_GENERATION)["output_data_type"] == EdgeDataType.IMAGE_ASSET


def test_accepts_entry_shape():
    payload = catalog_json()
    image = _node(payload, NodeType.IMAGE_GENERATION)
    accepts = image["accepts"]
    assert len(accepts) == 3
    for accept in accepts:
        assert set(accept) == {"data_type", "role", "max_count", "required_to_run"}
    # 最后一条是 prompt 口，也是唯一 required_to_run 的端口。
    assert accepts[-1]["role"] == EdgeRole.PROMPT
    assert accepts[-1]["required_to_run"] is True
    assert accepts[-1]["max_count"] == 1
    assert accepts[-1]["data_type"] == EdgeDataType.PROMPT
    assert all(accept["required_to_run"] is False for accept in accepts[:-1])


def test_source_nodes_have_empty_accepts():
    payload = catalog_json()
    assert _node(payload, NodeType.PRODUCT_SOURCE)["accepts"] == []
    assert _node(payload, NodeType.IMAGE_ASSET)["accepts"] == []


def test_config_field_json_key_set():
    payload = catalog_json()
    for node in payload["nodes"]:
        for field in node["config_fields"]:
            assert set(field) == EXPECTED_FIELD_KEYS
            for child in field["fields"]:
                assert set(child) == EXPECTED_FIELD_KEYS


def test_choices_default_to_empty_array_not_null():
    payload = catalog_json()
    brief = _node(payload, NodeType.CREATIVE_BRIEF)
    goal = _field(brief, "goal")
    assert goal["choices"] == []
    assert goal["min_value"] is None
    assert goal["max_value"] is None
    assert goal["max_length"] is None
    assert goal["default"] is None
    assert goal["panel"] is None
    assert goal["visible_when"] is None
    assert goal["label_key"] == "nodeDetail.briefGoal"
    assert goal["hint_key"] is None
    assert goal["toggle_label_key"] is None


def test_generation_spec_default_and_children():
    payload = catalog_json()
    image = _node(payload, NodeType.IMAGE_GENERATION)
    spec = _field(image, "generation_spec")
    assert spec["value_kind"] == "object"
    assert spec["control"] == "group"
    assert spec["required"] is True
    assert spec["default"]["aspect_ratio"] == "1:1"
    assert spec["default"]["resolution_tier"] == "high"

    aspect = next(child for child in spec["fields"] if child["key"] == "aspect_ratio")
    assert aspect["control"] == "aspect_ratio"
    assert aspect["label_key"] == "agentWorkbench.nodeEditor.aspectRatio"
    assert aspect["panel"] == "basic"
    assert aspect["default"] == "1:1"


def test_delivery_spec_default_is_optional_object():
    payload = catalog_json()
    image = _node(payload, NodeType.IMAGE_GENERATION)
    spec = _field(image, "delivery_spec")
    assert spec["control"] == "optional_object"
    assert spec["required"] is False
    assert spec["affects_digest"] is False
    assert spec["panel"] == "advanced"
    assert spec["toggle_label_key"] == "agentWorkbench.nodeEditor.deliveryEnabled"
    assert spec["default"]["width"] == 1200
    assert spec["default"]["fit"] == "contain"

    background = next(child for child in spec["fields"] if child["key"] == "background_color")
    assert background["max_length"] == 7
    assert background["visible_when"] == {"field": "fit", "op": "in", "values": ["contain"]}


def test_hidden_field_keeps_control_hidden():
    payload = catalog_json()
    source = _node(payload, NodeType.PRODUCT_SOURCE)
    field = _field(source, "source_product_id")
    assert field["control"] == "hidden"
    assert field["value_kind"] == "string_or_null"
    assert field["affects_digest"] is False
    assert _field(source, "fact_set_version_id")["affects_digest"] is True


def test_document_actions_only_on_content_nodes():
    payload = catalog_json()
    prompt = _node(payload, NodeType.IMAGE_PROMPT)
    assert prompt["document_actions"] == ["complete", "rewrite", "replace"]
    assert _node(payload, NodeType.PRODUCT_SOURCE)["document_actions"] == []
    assert _node(payload, NodeType.IMAGE_ASSET)["document_actions"] == []
    assert _node(payload, NodeType.IMAGE_GENERATION)["document_actions"] == []


def test_document_sections_per_content_node():
    payload = catalog_json()
    brief = _node(payload, NodeType.CREATIVE_BRIEF)
    assert [section["key"] for section in brief["document_sections"]] == [
        "objective",
        "requirements",
        "gaps",
        "guardrails",
    ]
    assert brief["document_sections"][0]["fields"] == ["goal", "key_messages"]

    visual = _node(payload, NodeType.VISUAL_SYSTEM)
    assert [section["key"] for section in visual["document_sections"]] == ["style", "palette"]

    prompt = _node(payload, NodeType.IMAGE_PROMPT)
    assert [section["key"] for section in prompt["document_sections"]] == [
        "objective",
        "subject",
        "composition",
        "visual_style",
        "copy",
        "constraints",
    ]

    # 非内容节点没有 section，投影为 null（与 Go 的 nil 一致）。
    assert _node(payload, NodeType.PRODUCT_SOURCE)["document_sections"] is None
    assert _node(payload, NodeType.IMAGE_GENERATION)["document_sections"] is None


def test_content_node_predicate():
    assert is_content_node_type(NodeType.CREATIVE_BRIEF) is True
    assert is_content_node_type(NodeType.VISUAL_SYSTEM) is True
    assert is_content_node_type(NodeType.IMAGE_PROMPT) is True
    assert is_content_node_type(NodeType.PRODUCT_SOURCE) is False
    assert is_content_node_type(NodeType.IMAGE_ASSET) is False
    assert is_content_node_type(NodeType.IMAGE_GENERATION) is False


def test_document_actions_helper():
    assert catalog_document_actions(NodeType.IMAGE_PROMPT) == ["complete", "rewrite", "replace"]
    assert catalog_document_actions(NodeType.IMAGE_GENERATION) == []


def test_document_sections_helper():
    assert document_sections(NodeType.PRODUCT_SOURCE) is None
    sections = document_sections(NodeType.CREATIVE_BRIEF)
    assert sections is not None
    assert sections[0]["key"] == "objective"


def test_index_version_keeps_only_config_field_keys():
    index = catalog_index_json()
    assert index["version"] == CATALOG_VERSION
    assert len(index["nodes"]) == 6
    for node in index["nodes"]:
        assert "config_fields" not in node
        assert "config_field_keys" in node
        # index 版保留节点类型、kind、accepts 等其余字段。
        assert set(node) == (EXPECTED_NODE_KEYS - {"config_fields"}) | {"config_field_keys"}


def test_index_config_field_keys_match_full_catalog():
    full = catalog_json()
    index = catalog_index_json()
    for full_node, index_node in zip(full["nodes"], index["nodes"], strict=True):
        assert index_node["node_type"] == full_node["node_type"]
        assert index_node["config_field_keys"] == [field["key"] for field in full_node["config_fields"]]


def test_index_generation_node_keys():
    index = catalog_index_json()
    generation = next(node for node in index["nodes"] if node["node_type"] == NodeType.IMAGE_GENERATION)
    assert generation["config_field_keys"] == [
        "image_type_key",
        "produce_route",
        "variation_instruction",
        "prompt_overrides",
        "text_override",
        "generation_spec",
        "delivery_spec",
        "visual_overlay",
    ]
