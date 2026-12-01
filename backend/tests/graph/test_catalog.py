"""Node Catalog 契约测试。

对应 Go ``internal/graph/catalog.go`` 的行为断言：节点类型闭集、accepts 矩阵、
可编辑 config 字段表（hidden / affects_digest / required）、归一与校验。
"""

from __future__ import annotations

import pytest

from productflow_backend.application.graph.catalog import (
    CATALOG_ACCEPTANCE_ORDER,
    DEFAULT_DELIVERY_SPEC,
    DEFAULT_GENERATION_SPEC,
    FORBIDDEN_CONFIG_KEYS,
    IMAGE_ASSET_ROLE_ORDER,
    catalog_accepts,
    catalog_digest_keys,
    catalog_visual_overlay,
    fill_default_node_config,
    graph_input_contract,
    graph_node_output_type,
    is_processing_node,
    node_config_fields,
    normalize_node_config,
    require_graph_connection,
    required_config_incomplete,
    required_run_contracts,
)
from productflow_backend.application.graph.errors import GraphValidationError
from productflow_backend.application.graph.types import (
    CATALOG_VERSION,
    SCHEMA_VERSION,
    EdgeDataType,
    EdgeRole,
    NodeType,
)

# 6 种节点类型的 kind 与输出数据类型（对应 Go catalog_json.go 的 kind 判定）。
EXPECTED_NODE_KINDS = {
    NodeType.PRODUCT_SOURCE: ("source", EdgeDataType.PRODUCT_FACTS),
    NodeType.IMAGE_ASSET: ("source", EdgeDataType.IMAGE_ASSET),
    NodeType.CREATIVE_BRIEF: ("document", EdgeDataType.CREATIVE_BRIEF),
    NodeType.VISUAL_SYSTEM: ("document", EdgeDataType.VISUAL_SYSTEM),
    NodeType.IMAGE_PROMPT: ("document", EdgeDataType.PROMPT),
    NodeType.IMAGE_GENERATION: ("effect", EdgeDataType.IMAGE_ASSET),
}

# 每种节点类型的可编辑 config 字段集合（顶层 key 顺序与 Go 一致）。
EXPECTED_CONFIG_KEYS = {
    NodeType.PRODUCT_SOURCE: ["source_product_id", "fact_set_version_id"],
    NodeType.IMAGE_ASSET: ["role", "label"],
    NodeType.CREATIVE_BRIEF: ["title", "goal", "key_messages", "required_elements", "fact_gaps", "prohibitions"],
    NodeType.VISUAL_SYSTEM: ["visual_system_version_id", "visual_overlay"],
    NodeType.IMAGE_PROMPT: ["image_type_key", "produce_route", "text_settings", "prompt"],
    NodeType.IMAGE_GENERATION: [
        "image_type_key",
        "produce_route",
        "variation_instruction",
        "prompt_overrides",
        "text_override",
        "generation_spec",
        "delivery_spec",
        "visual_overlay",
    ],
}

# accepts 矩阵：(源输出数据类型, 目标节点类型) -> (端口角色, max_count, required_to_run)。
EXPECTED_ACCEPTANCE = {
    (EdgeDataType.PRODUCT_FACTS, NodeType.CREATIVE_BRIEF): (EdgeRole.FACTS, 1, False),
    (EdgeDataType.IMAGE_ASSET, NodeType.CREATIVE_BRIEF): (EdgeRole.REFERENCE, None, False),
    (EdgeDataType.PRODUCT_FACTS, NodeType.VISUAL_SYSTEM): (EdgeRole.FACTS, 1, False),
    (EdgeDataType.IMAGE_ASSET, NodeType.VISUAL_SYSTEM): (EdgeRole.REFERENCE, None, False),
    (EdgeDataType.PRODUCT_FACTS, NodeType.IMAGE_PROMPT): (EdgeRole.FACTS, None, False),
    (EdgeDataType.IMAGE_ASSET, NodeType.IMAGE_PROMPT): (EdgeRole.REFERENCE, None, False),
    (EdgeDataType.CREATIVE_BRIEF, NodeType.IMAGE_PROMPT): (EdgeRole.BRIEF, 1, False),
    (EdgeDataType.VISUAL_SYSTEM, NodeType.IMAGE_PROMPT): (EdgeRole.VISUAL_GUIDANCE, 1, False),
    (EdgeDataType.IMAGE_ASSET, NodeType.IMAGE_GENERATION): (EdgeRole.REFERENCE, None, False),
    (EdgeDataType.VISUAL_SYSTEM, NodeType.IMAGE_GENERATION): (EdgeRole.VISUAL_GUIDANCE, 1, False),
    (EdgeDataType.PROMPT, NodeType.IMAGE_GENERATION): (EdgeRole.PROMPT, 1, True),
}


def _field(node_type: NodeType, key: str):
    fields = node_config_fields(node_type)
    assert fields is not None
    for field in fields:
        if field.key == key:
            return field
    raise AssertionError(f"{node_type} 没有 {key} 字段")


def _child(field, key: str):
    for child in field.fields:
        if child.key == key:
            return child
    raise AssertionError(f"{field.key} 没有 {key} 子字段")


# ---------------------------------------------------------------- 版本与节点闭集


def test_schema_version_is_three_and_catalog_version_is_separate():
    assert SCHEMA_VERSION == 3
    assert CATALOG_VERSION == 9


def test_six_node_types_are_in_catalog():
    assert set(EXPECTED_NODE_KINDS) == set(NodeType)
    assert len(NodeType) == 6


@pytest.mark.parametrize("node_type", sorted(EXPECTED_NODE_KINDS, key=lambda item: item.value))
def test_node_output_data_type(node_type: NodeType):
    _, output = EXPECTED_NODE_KINDS[node_type]
    assert graph_node_output_type(node_type) == output


def test_unknown_node_type_output_is_rejected():
    with pytest.raises(GraphValidationError):
        graph_node_output_type("not_a_node_type")  # type: ignore[arg-type]


# ---------------------------------------------------------------- config 字段表


@pytest.mark.parametrize("node_type", sorted(EXPECTED_CONFIG_KEYS, key=lambda item: item.value))
def test_config_field_keys_per_node_type(node_type: NodeType):
    fields = node_config_fields(node_type)
    assert fields is not None
    assert [field.key for field in fields] == EXPECTED_CONFIG_KEYS[node_type]


def test_hidden_fields_stay_hidden():
    assert _field(NodeType.PRODUCT_SOURCE, "source_product_id").control == "hidden"
    assert _field(NodeType.PRODUCT_SOURCE, "fact_set_version_id").control == "hidden"
    assert _field(NodeType.CREATIVE_BRIEF, "title").control == "hidden"
    assert _field(NodeType.CREATIVE_BRIEF, "fact_gaps").control == "hidden"
    assert _field(NodeType.VISUAL_SYSTEM, "visual_system_version_id").control == "hidden"
    assert _field(NodeType.IMAGE_PROMPT, "image_type_key").control == "hidden"
    assert _field(NodeType.IMAGE_GENERATION, "image_type_key").control == "hidden"
    # 待确认的事实不能当作创作要求编辑。
    assert _field(NodeType.CREATIVE_BRIEF, "fact_gaps").control == "hidden"


def test_hidden_fields_still_participate_in_validation():
    with pytest.raises(GraphValidationError):
        normalize_node_config(NodeType.PRODUCT_SOURCE, {"source_product_id": 123})


def test_creative_brief_affects_digest_flags():
    fields = {field.key: field for field in node_config_fields(NodeType.CREATIVE_BRIEF) or ()}
    assert fields["title"].affects_digest is False
    assert fields["goal"].affects_digest is True
    assert fields["key_messages"].affects_digest is True
    assert fields["required_elements"].affects_digest is True
    assert fields["fact_gaps"].affects_digest is True
    assert fields["prohibitions"].affects_digest is True


def test_delivery_spec_does_not_affect_image_digest():
    fields = {field.key: field for field in node_config_fields(NodeType.IMAGE_GENERATION) or ()}
    assert fields["delivery_spec"].affects_digest is False
    assert fields["generation_spec"].affects_digest is True
    assert "delivery_spec" not in catalog_digest_keys(NodeType.IMAGE_GENERATION)
    assert "generation_spec" in catalog_digest_keys(NodeType.IMAGE_GENERATION)


def test_prompt_document_does_not_affect_digest():
    fields = {field.key: field for field in node_config_fields(NodeType.IMAGE_PROMPT) or ()}
    assert fields["prompt"].affects_digest is False
    assert fields["text_settings"].affects_digest is True
    assert fields["image_type_key"].affects_digest is True


def test_visual_system_overlay_does_not_affect_digest():
    fields = {field.key: field for field in node_config_fields(NodeType.VISUAL_SYSTEM) or ()}
    assert fields["visual_overlay"].affects_digest is False


def test_digest_keys_cover_brief_content_fields():
    keys = catalog_digest_keys(NodeType.CREATIVE_BRIEF)
    assert keys is not None
    for key in ("goal", "key_messages", "required_elements", "prohibitions", "fact_gaps"):
        assert key in keys


def test_generation_spec_is_the_only_required_field():
    required = {
        node_type: [field.key for field in (node_config_fields(node_type) or ()) if field.required]
        for node_type in NodeType
    }
    assert required[NodeType.IMAGE_GENERATION] == ["generation_spec"]
    for node_type in (
        NodeType.PRODUCT_SOURCE,
        NodeType.IMAGE_ASSET,
        NodeType.CREATIVE_BRIEF,
        NodeType.VISUAL_SYSTEM,
        NodeType.IMAGE_PROMPT,
    ):
        assert required[node_type] == []


def test_generation_spec_is_incomplete_when_missing():
    assert required_config_incomplete(NodeType.IMAGE_GENERATION, {}) is True
    assert required_config_incomplete(NodeType.IMAGE_GENERATION, {"generation_spec": {"aspect_ratio": "1:1"}}) is False
    assert required_config_incomplete(NodeType.CREATIVE_BRIEF, {}) is False


def test_image_asset_role_choices():
    field = _field(NodeType.IMAGE_ASSET, "role")
    assert field.choices == IMAGE_ASSET_ROLE_ORDER
    assert field.max_length == 120
    label = _field(NodeType.IMAGE_ASSET, "label")
    assert label.control == "textarea"
    assert label.max_length == 255


def test_produce_route_choices():
    for node_type in (NodeType.IMAGE_PROMPT, NodeType.IMAGE_GENERATION):
        field = _field(node_type, "produce_route")
        assert field.choices == ("subject_preserve", "generative")


def test_generation_spec_children_bounds():
    spec = _field(NodeType.IMAGE_GENERATION, "generation_spec")
    assert spec.default_value == DEFAULT_GENERATION_SPEC
    assert spec.value_kind == "object"
    assert spec.control == "group"

    aspect = _child(spec, "aspect_ratio")
    assert aspect.control == "aspect_ratio"
    assert aspect.default_value == "1:1"
    assert aspect.panel == "basic"

    resolution = _child(spec, "resolution_tier")
    assert resolution.choices == ("standard", "high", "ultra")
    assert resolution.default_value == "high"


def test_delivery_spec_children_bounds():
    spec = _field(NodeType.IMAGE_GENERATION, "delivery_spec")
    assert spec.default_value == DEFAULT_DELIVERY_SPEC
    assert spec.control == "optional_object"
    assert spec.panel == "advanced"
    assert spec.toggle_label_key == "agentWorkbench.nodeEditor.deliveryEnabled"

    width = _child(spec, "width")
    assert width.min_value == 1
    assert width.max_value == 16384
    assert width.default_value == 1200

    fmt = _child(spec, "format")
    assert fmt.choices == ("png", "jpeg", "webp")

    background = _child(spec, "background_color")
    assert background.max_length == 7
    assert background.visible_when is not None
    assert background.visible_when.field == "fit"
    assert background.visible_when.op == "in"
    assert background.visible_when.values == ("contain",)


def test_prompt_overrides_only_expose_three_sections():
    overrides = _field(NodeType.IMAGE_GENERATION, "prompt_overrides")
    assert [field.key for field in overrides.fields] == ["composition", "content", "atmosphere"]
    composition = _child(overrides, "composition")
    assert [child.key for child in composition.fields] == ["viewpoint", "product_share_percent", "layout"]
    # 覆盖项不带默认值，也不允许改 copy_regions。
    assert all(child.default_value is None for child in composition.fields)


def test_text_override_carries_text_settings_and_copy_regions():
    override = _field(NodeType.IMAGE_GENERATION, "text_override")
    assert [field.key for field in override.fields] == [
        "policy",
        "language",
        "headline",
        "subtitle",
        "body",
        "copy_regions",
    ]


def test_prompt_document_sections():
    prompt = _field(NodeType.IMAGE_PROMPT, "prompt")
    assert [field.key for field in prompt.fields] == [
        "schema_version",
        "design_goal",
        "shared_rules",
        "creative_boundary",
        "product_fidelity",
        "composition",
        "content",
        "text",
        "atmosphere",
        "visual_variant_key",
    ]
    fidelity = _child(prompt, "product_fidelity")
    assert [field.key for field in fidelity.fields] == [
        "complex_structure",
        "product_present",
        "picture_in_picture",
        "requirements",
    ]
    # 商品约束是隐藏且不可覆盖的。
    assert _child(fidelity, "complex_structure").control == "hidden"


# ---------------------------------------------------------------- accepts 矩阵


def test_acceptance_order_has_eleven_entries():
    assert len(CATALOG_ACCEPTANCE_ORDER) == 11
    assert len(EXPECTED_ACCEPTANCE) == 11


def test_accepts_matrix_matches_catalog():
    for (data_type, target), (role, max_count, required) in EXPECTED_ACCEPTANCE.items():
        contracts = [c for c in catalog_accepts(target) if c.data_type == data_type]
        assert len(contracts) == 1, f"{data_type} -> {target} 应只有一条契约"
        contract = contracts[0]
        assert contract.role == role
        assert contract.max_count == max_count
        assert contract.required_to_run == required


def test_only_prompt_to_image_generation_is_required_to_run():
    required = [
        (contract.data_type, contract.role)
        for node_type in NodeType
        for contract in catalog_accepts(node_type)
        if contract.required_to_run
    ]
    assert required == [(EdgeDataType.PROMPT, EdgeRole.PROMPT)]


def test_source_nodes_accept_nothing():
    assert catalog_accepts(NodeType.PRODUCT_SOURCE) == ()
    assert catalog_accepts(NodeType.IMAGE_ASSET) == ()


def test_port_roles_cover_all_five_roles():
    roles = {contract.role for node_type in NodeType for contract in catalog_accepts(node_type)}
    assert roles == {
        EdgeRole.FACTS,
        EdgeRole.REFERENCE,
        EdgeRole.BRIEF,
        EdgeRole.VISUAL_GUIDANCE,
        EdgeRole.PROMPT,
    }
    assert len(EdgeRole) == 5


def test_required_run_contracts_only_covers_prompt_port():
    contracts = required_run_contracts(NodeType.IMAGE_GENERATION)
    assert len(contracts) == 1
    assert contracts[0].data_type == EdgeDataType.PROMPT
    assert contracts[0].role == EdgeRole.PROMPT
    assert required_run_contracts(NodeType.IMAGE_PROMPT) == ()
    assert required_run_contracts(NodeType.PRODUCT_SOURCE) == ()


def test_graph_input_contract_resolves_by_output_type():
    contract = graph_input_contract(NodeType.IMAGE_PROMPT, NodeType.IMAGE_GENERATION)
    assert contract is not None
    assert contract.data_type == EdgeDataType.PROMPT
    assert contract.role == EdgeRole.PROMPT
    assert contract.required_to_run is True


def test_incompatible_connection_is_rejected():
    assert graph_input_contract(NodeType.CREATIVE_BRIEF, NodeType.IMAGE_GENERATION) is None
    with pytest.raises(GraphValidationError):
        require_graph_connection(NodeType.CREATIVE_BRIEF, NodeType.IMAGE_GENERATION)


# ---------------------------------------------------------------- IsProcessingNode


@pytest.mark.parametrize(
    ("node_type", "expected"),
    [
        (NodeType.PRODUCT_SOURCE, False),
        (NodeType.IMAGE_ASSET, False),
        (NodeType.CREATIVE_BRIEF, True),
        (NodeType.VISUAL_SYSTEM, True),
        (NodeType.IMAGE_PROMPT, True),
        (NodeType.IMAGE_GENERATION, True),
    ],
)
def test_is_processing_node(node_type: NodeType, expected: bool):
    assert is_processing_node(node_type) is expected


# ---------------------------------------------------------------- NormalizeNodeConfig


def test_normalize_rejects_unregistered_config_key():
    with pytest.raises(GraphValidationError, match="未登记字段"):
        normalize_node_config(
            NodeType.PRODUCT_SOURCE,
            {"source_product_id": "prod-1", "unknown_field": True},
        )


def test_normalize_rejects_unregistered_nested_key():
    with pytest.raises(GraphValidationError, match="未登记字段"):
        normalize_node_config(
            NodeType.IMAGE_PROMPT,
            {"prompt": {"unknown": "x"}},
        )


@pytest.mark.parametrize("key", sorted(FORBIDDEN_CONFIG_KEYS))
def test_normalize_rejects_retired_plan_keys(key: str):
    assert key in FORBIDDEN_CONFIG_KEYS
    with pytest.raises(GraphValidationError, match="拓扑字段"):
        normalize_node_config(NodeType.IMAGE_GENERATION, {key: "hero-1"})


def test_forbidden_keys_include_the_documented_plan_keys():
    for key in ("prompt_plan_key", "image_plan_key", "document_origin", "visual_overrides"):
        assert key in FORBIDDEN_CONFIG_KEYS


def test_normalize_rejects_choice_out_of_range():
    with pytest.raises(GraphValidationError, match="choices"):
        normalize_node_config(NodeType.IMAGE_ASSET, {"role": "not_a_role"})


def test_normalize_rejects_too_long_value():
    with pytest.raises(GraphValidationError, match="max_length"):
        normalize_node_config(NodeType.IMAGE_ASSET, {"label": "x" * 256})


def test_normalize_rejects_number_below_minimum():
    with pytest.raises(GraphValidationError, match="不能小于"):
        normalize_node_config(
            NodeType.IMAGE_GENERATION,
            {"delivery_spec": {"width": 0, "height": 1200}},
        )


def test_normalize_rejects_wrong_value_kind():
    with pytest.raises(GraphValidationError, match="value_kind"):
        normalize_node_config(NodeType.CREATIVE_BRIEF, {"goal": 42})


def test_normalize_rejects_inconsistent_text_settings():
    with pytest.raises(GraphValidationError, match="语言"):
        normalize_node_config(NodeType.IMAGE_PROMPT, {"text_settings": {"policy": "required", "language": ""}})
    with pytest.raises(GraphValidationError, match="语言"):
        normalize_node_config(NodeType.IMAGE_PROMPT, {"text_settings": {"policy": "none", "language": "zh-CN"}})


def test_normalize_rejects_product_constraints_override():
    with pytest.raises(GraphValidationError, match="未登记字段"):
        normalize_node_config(NodeType.IMAGE_GENERATION, {"prompt_overrides": {"product_fidelity": {}}})


def test_normalize_accepts_valid_brief_config():
    config = {"goal": "展示杯身", "fact_gaps": ["容量待确认"]}
    normalized = normalize_node_config(NodeType.CREATIVE_BRIEF, config)
    assert normalized["goal"] == "展示杯身"
    # 待确认事实必须原样保留。
    assert normalized["fact_gaps"] == ["容量待确认"]


def test_normalize_accepts_valid_generation_config():
    normalized = normalize_node_config(
        NodeType.IMAGE_GENERATION,
        {
            "generation_spec": {
                "aspect_ratio": "3:4",
                "resolution_tier": "ultra",
                "quality_intent": "draft",
                "reference_fidelity": "low",
                "background_intent": "transparent",
            },
            "delivery_spec": {
                "width": 800,
                "height": 600,
                "format": "webp",
                "fit": "cover",
                "crop_anchor": "center",
            },
        },
    )
    assert normalized["generation_spec"]["aspect_ratio"] == "3:4"
    assert normalized["delivery_spec"]["width"] == 800
    assert normalized["delivery_spec"]["max_byte_size"] is None
    assert normalized["delivery_spec"]["background_color"] is None


def test_normalize_fills_generation_spec_defaults():
    normalized = normalize_node_config(
        NodeType.IMAGE_GENERATION,
        {"generation_spec": {"aspect_ratio": "1:1"}},
    )
    assert normalized["generation_spec"] == DEFAULT_GENERATION_SPEC


def test_normalize_rejects_retired_generation_spec_keys():
    for key in ("text_policy", "text_language"):
        spec = dict(DEFAULT_GENERATION_SPEC)
        spec[key] = "none"
        with pytest.raises(GraphValidationError):
            normalize_node_config(NodeType.IMAGE_GENERATION, {"generation_spec": spec})


def test_normalize_rejects_unknown_node_type():
    with pytest.raises(GraphValidationError):
        normalize_node_config("not_a_node_type", {})  # type: ignore[arg-type]


def test_normalize_does_not_mutate_input():
    config = {"generation_spec": {"aspect_ratio": "1:1"}}
    normalize_node_config(NodeType.IMAGE_GENERATION, config)
    assert config == {"generation_spec": {"aspect_ratio": "1:1"}}


# ---------------------------------------------------------------- FillDefaultNodeConfig


def test_fill_default_adds_generation_spec():
    filled = fill_default_node_config(NodeType.IMAGE_GENERATION, {})
    spec = filled["generation_spec"]
    assert spec["aspect_ratio"] == "1:1"
    assert "text_policy" not in spec


def test_fill_default_keeps_existing_keys():
    filled = fill_default_node_config(NodeType.IMAGE_GENERATION, {"generation_spec": {"aspect_ratio": "3:4"}})
    assert filled["generation_spec"]["aspect_ratio"] == "3:4"
    assert "resolution_tier" not in filled["generation_spec"]


def test_fill_default_applies_image_type_aspect_ratio():
    filled = fill_default_node_config(NodeType.IMAGE_GENERATION, {"image_type_key": "hero"})
    assert filled["generation_spec"]["aspect_ratio"] == "3:4"


def test_fill_default_prompt_text_settings_and_route():
    filled = fill_default_node_config(NodeType.IMAGE_PROMPT, {})
    assert filled["text_settings"] == {"policy": "none", "language": None}
    assert filled["produce_route"] == "generative"


def test_fill_default_prompt_inforgraphic_text_settings():
    filled = fill_default_node_config(NodeType.IMAGE_PROMPT, {"image_type_key": "selling_point"})
    assert filled["text_settings"] == {"policy": "required", "language": "zh-CN"}


def test_fill_default_keeps_subject_preserve_route():
    filled = fill_default_node_config(NodeType.IMAGE_GENERATION, {"image_type_key": "hero"})
    assert filled["produce_route"] == "subject_preserve"


def test_fill_default_unknown_node_type_returns_config():
    assert fill_default_node_config("not_a_node_type", {"a": 1}) == {"a": 1}  # type: ignore[arg-type]


# ---------------------------------------------------------------- visual overlay


def test_catalog_visual_overlay_keeps_only_style_and_colors():
    assert catalog_visual_overlay({"style": ["a"], "colors": [], "other": 1}) == {"style": ["a"], "colors": []}
    assert catalog_visual_overlay({"other": 1}) is None
    assert catalog_visual_overlay({}) is None
