"""Node Catalog：schema-v3 图引擎的「词汇表」。

对应 Go ``internal/graph/catalog.go``（节点类型目录、端口角色、accepts 矩阵、
可编辑 config 字段、默认 DeliverySpec / GenerationSpec、校验与归一）。

这里定义的是图引擎能说什么：有哪些节点类型、节点之间允许什么连线、
每个节点上哪些 config 键可以改。ChangeSet 写入时未登记的 config 键必须被拒绝，
退役的 plan 键（prompt_plan_key / image_plan_key / document_origin /
visual_overrides）同样拒绝。
"""

from __future__ import annotations

import copy
import math
import re
from dataclasses import dataclass, replace
from typing import Any

from productflow_backend.application.graph.errors import GraphValidationError
from productflow_backend.application.graph.types import EdgeDataType, EdgeRole, NodeType

# forbidden_config_keys 是 ChangeSet config 不得引入的退役 plan key 与拓扑字段。
# 未登记 key 由 validate_config_fields 拒绝。
FORBIDDEN_CONFIG_KEYS: frozenset[str] = frozenset(
    {
        "prompt_plan_key",
        "image_plan_key",
        "prompt_plan_keys",
        "image_plan_keys",
        "document_origin",
        "visual_overrides",
    }
)

# image_asset 节点的 role 闭集。
IMAGE_ASSET_ROLE_ORDER: tuple[str, ...] = ("product_identity", "environment", "style", "evidence")

# generation_spec 的缺省值（模型出图参数）。
DEFAULT_GENERATION_SPEC: dict[str, Any] = {
    "aspect_ratio": "1:1",
    "resolution_tier": "high",
    "quality_intent": "high",
    "reference_fidelity": "high",
    "background_intent": "auto",
}

# delivery_spec 的缺省值（交付规格；不进 image digest）。
DEFAULT_DELIVERY_SPEC: dict[str, Any] = {
    "width": 1200,
    "height": 1200,
    "format": "png",
    "max_byte_size": None,
    "fit": "contain",
    "background_color": None,
    "crop_anchor": None,
}

# catalog_acceptance_order 是 accepts 矩阵的稳定顺序（源数据类型 -> 目标节点类型）。
CATALOG_ACCEPTANCE_ORDER: tuple[tuple[EdgeDataType, NodeType], ...] = (
    (EdgeDataType.PRODUCT_FACTS, NodeType.CREATIVE_BRIEF),
    (EdgeDataType.IMAGE_ASSET, NodeType.CREATIVE_BRIEF),
    (EdgeDataType.PRODUCT_FACTS, NodeType.VISUAL_SYSTEM),
    (EdgeDataType.IMAGE_ASSET, NodeType.VISUAL_SYSTEM),
    (EdgeDataType.PRODUCT_FACTS, NodeType.IMAGE_PROMPT),
    (EdgeDataType.IMAGE_ASSET, NodeType.IMAGE_PROMPT),
    (EdgeDataType.CREATIVE_BRIEF, NodeType.IMAGE_PROMPT),
    (EdgeDataType.VISUAL_SYSTEM, NodeType.IMAGE_PROMPT),
    (EdgeDataType.IMAGE_ASSET, NodeType.IMAGE_GENERATION),
    (EdgeDataType.VISUAL_SYSTEM, NodeType.IMAGE_GENERATION),
    (EdgeDataType.PROMPT, NodeType.IMAGE_GENERATION),
)

# visual_overlay 只保留 style / colors 两个键。
VISUAL_OVERLAY_KEYS: frozenset[str] = frozenset({"style", "colors"})

# 出图路线闭集。
PRODUCE_ROUTE_SUBJECT_PRESERVE = "subject_preserve"
PRODUCE_ROUTE_GENERATIVE = "generative"

# 图种族：evidence / infographic / photography。决定文字设置与默认比例。
_EVIDENCE_IMAGE_TYPE_KEYS: frozenset[str] = frozenset({"certification", "factory"})
_INFOGRAPHIC_IMAGE_TYPE_KEYS: frozenset[str] = frozenset(
    {
        "selling_point",
        "dimensions",
        "specifications",
        "after_sales",
        "precautions",
        "faq",
        "shipping",
        "brand_story",
    }
)

# 保留主体路线的图种。
_SUBJECT_PRESERVE_IMAGE_TYPE_KEYS: frozenset[str] = frozenset({"hero", "detail", "sku", "packaging"})

# 图种默认比例。
_ASPECT_RATIO_BY_IMAGE_TYPE: dict[str, str] = {
    "hero": "3:4",
    "selling_point": "3:4",
    "dimensions": "3:4",
    "specifications": "3:4",
    "after_sales": "3:4",
    "precautions": "3:4",
    "faq": "3:4",
    "shipping": "3:4",
    "scene": "4:3",
    "brand_story": "16:9",
    "factory": "16:9",
}

_ASPECT_RATIO_PATTERN = re.compile(r"^[1-9][0-9]{0,2}:[1-9][0-9]{0,2}$")
_HEX_COLOR_PATTERN = re.compile(r"^#[0-9A-Fa-f]{6}$")

# delivery_spec 的总像素上限。
DELIVERY_SPEC_MAX_TOTAL_PIXELS = 64 * 1024 * 1024

# 每个 config 字段的控件缺省值（control 为空时按 value_kind 选）。
_DEFAULT_CONTROL_BY_KIND: dict[str, str] = {
    "boolean": "checkbox",
    "number": "number",
    "string_list": "string_list",
    "object_or_null": "optional_object",
    "object": "group",
}


@dataclass(frozen=True, slots=True)
class VisibleWhen:
    """字段的显示条件：某个同级字段取值落在 values 内才显示。"""

    field: str
    op: str
    values: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ConfigField:
    """Catalog 登记的一个可编辑 config 字段。

    hidden 字段仍参与校验；affects_digest 为 False 的字段不进 input digest。
    """

    key: str
    value_kind: str
    control: str
    required: bool = False
    affects_digest: bool = False
    label_key: str = ""
    hint_key: str = ""
    toggle_label_key: str = ""
    choices: tuple[str, ...] = ()
    min_value: int | None = None
    max_value: int | None = None
    max_length: int | None = None
    default_value: Any = None
    panel: str = ""
    visible_when: VisibleWhen | None = None
    fields: tuple[ConfigField, ...] = ()


@dataclass(frozen=True, slots=True)
class InputContract:
    """一条入边契约：源数据类型 -> 目标节点的命名端口。"""

    data_type: EdgeDataType
    role: EdgeRole
    max_count: int | None
    required_to_run: bool


@dataclass(frozen=True, slots=True)
class RunInputContract:
    """跑图时必须存在的入边端口（data_type + role）。"""

    data_type: EdgeDataType
    role: EdgeRole


def _fld(
    key: str,
    value_kind: str,
    control: str = "",
    *,
    required: bool = False,
    affects_digest: bool | None = None,
    label_key: str = "",
    hint_key: str = "",
    toggle_label_key: str = "",
    choices: tuple[str, ...] = (),
    min_value: int | None = None,
    max_value: int | None = None,
    max_length: int | None = None,
    default_value: Any = None,
    panel: str = "",
    visible_when: VisibleWhen | None = None,
    fields: tuple[ConfigField, ...] = (),
) -> ConfigField:
    """声明一个 Catalog 可编辑字段。

    control 为空则按 value_kind 选默认控件；hidden 控件默认不影响 digest。
    改 key/kind 必须同步 Web/Agent CatalogJSON 与 normalize_node_config，
    否则旧图或提案会校验失败。
    """
    resolved_control = control
    if resolved_control == "":
        resolved_control = _DEFAULT_CONTROL_BY_KIND.get(value_kind, "text")
    digest = resolved_control != "hidden" if affects_digest is None else affects_digest
    return ConfigField(
        key=key,
        value_kind=value_kind,
        control=resolved_control,
        required=required,
        affects_digest=digest,
        label_key=label_key,
        hint_key=hint_key,
        toggle_label_key=toggle_label_key,
        choices=choices,
        min_value=min_value,
        max_value=max_value,
        max_length=max_length,
        default_value=copy.deepcopy(default_value),
        panel=panel,
        visible_when=visible_when,
        fields=fields,
    )


def _hid(
    key: str,
    value_kind: str,
    *,
    affects_digest: bool = False,
    choices: tuple[str, ...] = (),
    default_value: Any = None,
) -> ConfigField:
    """声明一个隐藏字段：不出现在编辑面板，但仍参与校验。"""
    return ConfigField(
        key=key,
        value_kind=value_kind,
        control="hidden",
        required=False,
        affects_digest=affects_digest,
        choices=choices,
        default_value=copy.deepcopy(default_value),
    )


def _visual_overlay_fields() -> tuple[ConfigField, ...]:
    """visual_overlay 的子字段表。"""
    return (
        _fld("style", "string_list", label_key="graph.inspector.visualStyle"),
        _fld(
            "colors",
            "object_list",
            "visual_background",
            label_key="graph.inspector.visualBackground",
            max_length=32,
            fields=(
                _fld("role", "string", max_length=80),
                _fld("value", "string", max_length=7),
                _fld("label", "string", max_length=255),
            ),
        ),
    )


def _prompt_fields() -> tuple[ConfigField, ...]:
    """image_prompt.config.prompt 的字段表。改 key 必须同步 Web/Agent 与归一。"""
    return (
        _hid("schema_version", "number"),
        _fld("design_goal", "string", "textarea", label_key="workflowConfirmation.designGoal"),
        _fld("shared_rules", "string_list", label_key="workflowConfirmation.sharedRules"),
        _fld("creative_boundary", "string_list", label_key="workflowConfirmation.creativeBoundary"),
        _fld(
            "product_fidelity",
            "object",
            "group",
            label_key="workflowConfirmation.productFidelity",
            fields=(
                _hid("complex_structure", "boolean"),
                _hid("product_present", "boolean", default_value=True),
                _hid(
                    "picture_in_picture",
                    "string",
                    choices=("none", "allowed", "required"),
                    default_value="none",
                ),
                _fld("requirements", "string_list", label_key="agentWorkbench.nodeEditor.requirements"),
            ),
        ),
        _fld(
            "composition",
            "object",
            "group",
            label_key="workflowConfirmation.composition",
            fields=(
                _fld("viewpoint", "string", label_key="agentWorkbench.nodeEditor.viewpoint"),
                _fld(
                    "product_share_percent",
                    "number",
                    label_key="agentWorkbench.nodeEditor.productShare",
                    min_value=1,
                    max_value=100,
                    default_value=70,
                ),
                _fld("layout", "string", "textarea", label_key="agentWorkbench.nodeEditor.layout"),
                _fld("copy_regions", "string_list", label_key="agentWorkbench.nodeEditor.copyRegions"),
            ),
        ),
        _fld(
            "content",
            "object",
            "group",
            label_key="workflowConfirmation.content",
            fields=(
                _fld("focus", "string_list", label_key="agentWorkbench.nodeEditor.focus"),
                _fld("selling_points", "string_list", label_key="agentWorkbench.nodeEditor.sellingPoints"),
                _fld("background", "string", "textarea", label_key="agentWorkbench.nodeEditor.background"),
                _fld("decorations", "string_list", label_key="agentWorkbench.nodeEditor.decorations"),
            ),
        ),
        _fld(
            "text",
            "object",
            "group",
            label_key="workflowConfirmation.textContent",
            fields=(
                _fld("headline", "string_or_null", label_key="agentWorkbench.nodeEditor.headline"),
                _fld("subtitle", "string_or_null", label_key="agentWorkbench.nodeEditor.subtitle"),
                _fld("body", "string_or_null", "textarea", label_key="agentWorkbench.nodeEditor.body"),
            ),
        ),
        _fld(
            "atmosphere",
            "object",
            "group",
            label_key="workflowConfirmation.atmosphere",
            fields=(
                _fld("keywords", "string_list", label_key="agentWorkbench.nodeEditor.keywords"),
                _fld("lighting", "string", "textarea", label_key="agentWorkbench.nodeEditor.lighting"),
            ),
        ),
        _hid("visual_variant_key", "string_or_null"),
    )


def _generation_spec_fields() -> tuple[ConfigField, ...]:
    """generation_spec 的子字段表（模型出图参数）。"""
    return (
        _fld(
            "aspect_ratio",
            "string",
            "aspect_ratio",
            label_key="agentWorkbench.nodeEditor.aspectRatio",
            panel="basic",
            default_value="1:1",
        ),
        _fld(
            "resolution_tier",
            "string",
            "select",
            label_key="agentWorkbench.nodeEditor.resolution",
            choices=("standard", "high", "ultra"),
            panel="basic",
            default_value="high",
        ),
        _fld(
            "quality_intent",
            "string",
            "select",
            label_key="agentWorkbench.nodeEditor.quality",
            choices=("draft", "standard", "high"),
            panel="basic",
            default_value="high",
        ),
        _fld(
            "reference_fidelity",
            "string",
            "select",
            label_key="agentWorkbench.nodeEditor.referenceFidelity",
            choices=("low", "medium", "high"),
            panel="advanced",
            default_value="high",
        ),
        _fld(
            "background_intent",
            "string",
            "select",
            label_key="agentWorkbench.nodeEditor.backgroundIntent",
            choices=("auto", "opaque", "transparent"),
            panel="advanced",
            default_value="auto",
        ),
    )


def _text_settings_fields() -> tuple[ConfigField, ...]:
    """文字设置字段表（是否带文案 + 语言）。"""
    return (
        _fld(
            "policy",
            "string",
            "select",
            choices=("none", "required"),
            label_key="agentWorkbench.nodeEditor.textPolicy",
        ),
        _fld(
            "language",
            "string_or_null",
            label_key="agentWorkbench.nodeEditor.textLanguage",
            max_length=80,
            visible_when=VisibleWhen(field="policy", op="in", values=("required",)),
        ),
    )


def _image_prompt_override_fields() -> tuple[ConfigField, ...]:
    """image_generation.prompt_overrides 的字段表：只放开 prompt 的三段。"""
    out: list[ConfigField] = []
    for field in _prompt_fields():
        if field.key not in {"composition", "content", "atmosphere"}:
            continue
        if field.key == "composition":
            # 覆盖只改视角与占比；copy_regions 由 text_override 承担。
            children = tuple(
                replace(child, default_value=None)
                for child in field.fields
                if child.key != "copy_regions"
            )
            field = replace(field, fields=children)
        out.append(field)
    return tuple(out)


def _image_text_override_fields() -> tuple[ConfigField, ...]:
    """image_generation.text_override 的字段表：文字设置 + 文案三字段 + 落位区域。"""
    fields = list(_text_settings_fields())
    for field in _prompt_fields():
        if field.key == "text":
            fields.extend(field.fields)
    fields.append(_fld("copy_regions", "string_list", label_key="agentWorkbench.nodeEditor.copyRegions"))
    return tuple(fields)


def _delivery_spec_fields() -> tuple[ConfigField, ...]:
    """delivery_spec 的子字段表（交付规格；不进 image digest）。"""
    return (
        _fld(
            "width",
            "number",
            label_key="agentWorkbench.nodeEditor.width",
            min_value=1,
            max_value=16384,
            default_value=1200,
        ),
        _fld(
            "height",
            "number",
            label_key="agentWorkbench.nodeEditor.height",
            min_value=1,
            max_value=16384,
            default_value=1200,
        ),
        _fld(
            "format",
            "string",
            "select",
            label_key="agentWorkbench.nodeEditor.format",
            choices=("png", "jpeg", "webp"),
            default_value="png",
        ),
        _hid("max_byte_size", "number_or_null"),
        _fld(
            "fit",
            "string",
            "select",
            label_key="agentWorkbench.nodeEditor.fit",
            choices=("contain", "cover"),
            default_value="contain",
        ),
        _fld(
            "background_color",
            "string_or_null",
            label_key="agentWorkbench.nodeEditor.backgroundColor",
            max_length=7,
            visible_when=VisibleWhen(field="fit", op="in", values=("contain",)),
        ),
        _fld(
            "crop_anchor",
            "string_or_null",
            "select",
            label_key="agentWorkbench.nodeEditor.cropAnchor",
            choices=("center", "top", "bottom", "left", "right"),
            visible_when=VisibleWhen(field="fit", op="in", values=("cover",)),
        ),
    )


# node_config_fields 返回该类型可编辑字段。未知类型返回 None。
# hidden 字段仍参与校验；affects_digest 为 False 的不进 input digest。
_NODE_CONFIG_FIELDS: dict[NodeType, tuple[ConfigField, ...]] = {
    NodeType.PRODUCT_SOURCE: (
        _hid("source_product_id", "string_or_null"),
        _hid("fact_set_version_id", "string_or_null", affects_digest=True),
    ),
    NodeType.IMAGE_ASSET: (
        _fld(
            "role",
            "string_or_null",
            "select",
            label_key="graph.inspector.assetRole",
            choices=IMAGE_ASSET_ROLE_ORDER,
            max_length=120,
        ),
        _fld(
            "label",
            "string_or_null",
            "textarea",
            label_key="graph.inspector.assetLabel",
            max_length=255,
        ),
    ),
    NodeType.CREATIVE_BRIEF: (
        _hid("title", "string"),
        _fld("goal", "string", "textarea", label_key="nodeDetail.briefGoal"),
        _fld("key_messages", "string_list", label_key="graph.inspector.designGoals"),
        _fld("required_elements", "string_list", label_key="graph.inspector.requiredCopy"),
        _hid("fact_gaps", "string_list", affects_digest=True),
        _fld("prohibitions", "string_list", label_key="nodeDetail.prohibitions"),
    ),
    NodeType.VISUAL_SYSTEM: (
        _hid("visual_system_version_id", "string_or_null"),
        _fld(
            "visual_overlay",
            "object_or_null",
            "group",
            affects_digest=False,
            fields=_visual_overlay_fields(),
        ),
    ),
    NodeType.IMAGE_PROMPT: (
        _hid("image_type_key", "string", affects_digest=True),
        _fld(
            "produce_route",
            "string",
            "select",
            label_key="agentWorkbench.nodeEditor.produceRoute",
            choices=(PRODUCE_ROUTE_SUBJECT_PRESERVE, PRODUCE_ROUTE_GENERATIVE),
            affects_digest=True,
        ),
        _fld(
            "text_settings",
            "object",
            "group",
            label_key="workflowConfirmation.textContent",
            fields=_text_settings_fields(),
        ),
        _fld(
            "prompt",
            "object",
            "group",
            label_key="graph.inspector.promptSection",
            affects_digest=False,
            fields=_prompt_fields(),
        ),
    ),
    NodeType.IMAGE_GENERATION: (
        _hid("image_type_key", "string", affects_digest=True),
        _fld(
            "produce_route",
            "string",
            "select",
            label_key="agentWorkbench.nodeEditor.produceRoute",
            choices=(PRODUCE_ROUTE_SUBJECT_PRESERVE, PRODUCE_ROUTE_GENERATIVE),
            affects_digest=True,
        ),
        _fld(
            "variation_instruction",
            "string_or_null",
            "textarea",
            label_key="nodeDetail.supplement",
            max_length=4000,
        ),
        _fld(
            "prompt_overrides",
            "object_or_null",
            "group",
            fields=_image_prompt_override_fields(),
        ),
        _fld(
            "text_override",
            "object_or_null",
            "group",
            fields=_image_text_override_fields(),
        ),
        _fld(
            "generation_spec",
            "object",
            "group",
            label_key="agentWorkbench.nodeEditor.generationSettings",
            required=True,
            default_value=DEFAULT_GENERATION_SPEC,
            fields=_generation_spec_fields(),
        ),
        _fld(
            "delivery_spec",
            "object_or_null",
            "optional_object",
            label_key="workflowConfirmation.deliverySpec",
            toggle_label_key="agentWorkbench.nodeEditor.deliveryEnabled",
            panel="advanced",
            affects_digest=False,
            default_value=DEFAULT_DELIVERY_SPEC,
            fields=_delivery_spec_fields(),
        ),
        _fld(
            "visual_overlay",
            "object_or_null",
            "group",
            fields=_visual_overlay_fields(),
        ),
    ),
}

# 每个节点类型的唯一输出数据类型。
_OUTPUT_TYPE: dict[NodeType, EdgeDataType] = {
    NodeType.PRODUCT_SOURCE: EdgeDataType.PRODUCT_FACTS,
    NodeType.IMAGE_ASSET: EdgeDataType.IMAGE_ASSET,
    NodeType.CREATIVE_BRIEF: EdgeDataType.CREATIVE_BRIEF,
    NodeType.VISUAL_SYSTEM: EdgeDataType.VISUAL_SYSTEM,
    NodeType.IMAGE_PROMPT: EdgeDataType.PROMPT,
    NodeType.IMAGE_GENERATION: EdgeDataType.IMAGE_ASSET,
}

# accepts 矩阵：(源输出数据类型, 目标节点类型) -> 入边契约。
_ACCEPTANCE: dict[tuple[EdgeDataType, NodeType], InputContract] = {
    (EdgeDataType.PRODUCT_FACTS, NodeType.CREATIVE_BRIEF): InputContract(
        EdgeDataType.PRODUCT_FACTS, EdgeRole.FACTS, 1, False
    ),
    (EdgeDataType.IMAGE_ASSET, NodeType.CREATIVE_BRIEF): InputContract(
        EdgeDataType.IMAGE_ASSET, EdgeRole.REFERENCE, None, False
    ),
    (EdgeDataType.PRODUCT_FACTS, NodeType.VISUAL_SYSTEM): InputContract(
        EdgeDataType.PRODUCT_FACTS, EdgeRole.FACTS, 1, False
    ),
    (EdgeDataType.IMAGE_ASSET, NodeType.VISUAL_SYSTEM): InputContract(
        EdgeDataType.IMAGE_ASSET, EdgeRole.REFERENCE, None, False
    ),
    (EdgeDataType.PRODUCT_FACTS, NodeType.IMAGE_PROMPT): InputContract(
        EdgeDataType.PRODUCT_FACTS, EdgeRole.FACTS, None, False
    ),
    (EdgeDataType.IMAGE_ASSET, NodeType.IMAGE_PROMPT): InputContract(
        EdgeDataType.IMAGE_ASSET, EdgeRole.REFERENCE, None, False
    ),
    (EdgeDataType.CREATIVE_BRIEF, NodeType.IMAGE_PROMPT): InputContract(
        EdgeDataType.CREATIVE_BRIEF, EdgeRole.BRIEF, 1, False
    ),
    (EdgeDataType.VISUAL_SYSTEM, NodeType.IMAGE_PROMPT): InputContract(
        EdgeDataType.VISUAL_SYSTEM, EdgeRole.VISUAL_GUIDANCE, 1, False
    ),
    (EdgeDataType.IMAGE_ASSET, NodeType.IMAGE_GENERATION): InputContract(
        EdgeDataType.IMAGE_ASSET, EdgeRole.REFERENCE, None, False
    ),
    (EdgeDataType.VISUAL_SYSTEM, NodeType.IMAGE_GENERATION): InputContract(
        EdgeDataType.VISUAL_SYSTEM, EdgeRole.VISUAL_GUIDANCE, 1, False
    ),
    (EdgeDataType.PROMPT, NodeType.IMAGE_GENERATION): InputContract(
        EdgeDataType.PROMPT, EdgeRole.PROMPT, 1, True
    ),
}


def node_config_fields(node_type: NodeType) -> tuple[ConfigField, ...] | None:
    """返回该节点类型的可编辑 config 字段；未知类型返回 None。"""
    return _NODE_CONFIG_FIELDS.get(node_type)


def catalog_accepts(node_type: NodeType) -> tuple[InputContract, ...]:
    """返回该节点类型接受的全部入边契约（稳定顺序）。"""
    return tuple(
        _ACCEPTANCE[key] for key in CATALOG_ACCEPTANCE_ORDER if key[1] == node_type
    )


def graph_node_output_type(node_type: NodeType) -> EdgeDataType:
    """返回该节点类型的唯一输出数据类型；不支持的类型抛 Validation。"""
    output = _OUTPUT_TYPE.get(node_type)
    if output is None:
        raise GraphValidationError("不支持的 Graph 操作")
    return output


def graph_input_contract(source_type: NodeType, target_type: NodeType) -> InputContract | None:
    """查 Catalog accepts：源输出类型能否连到目标。"""
    output = _OUTPUT_TYPE.get(source_type)
    if output is None:
        return None
    return _ACCEPTANCE.get((output, target_type))


def require_graph_connection(source_type: NodeType, target_type: NodeType) -> InputContract:
    """类型不兼容时抛 Validation，供 ConnectNodes 使用。"""
    contract = graph_input_contract(source_type, target_type)
    if contract is None:
        raise GraphValidationError("节点类型不兼容，不能创建连线")
    return contract


def required_run_contracts(node_type: NodeType) -> tuple[RunInputContract, ...]:
    """该节点类型跑图时必须存在的入边端口（data_type + role）。

    当前 Catalog 只有 image_generation 的 prompt 口 required_to_run 为 True；
    参考图等可选边不会出现在此列表。不要用它判断「能不能连边」。
    """
    return tuple(
        RunInputContract(contract.data_type, contract.role)
        for contract in catalog_accepts(node_type)
        if contract.required_to_run
    )


def is_processing_node(node_type: NodeType) -> bool:
    """为 True 的类型才进 GraphRun：creative_brief、visual_system、image_prompt、image_generation。"""
    return node_type in {
        NodeType.CREATIVE_BRIEF,
        NodeType.VISUAL_SYSTEM,
        NodeType.IMAGE_PROMPT,
        NodeType.IMAGE_GENERATION,
    }


def catalog_digest_keys(node_type: NodeType) -> frozenset[str] | None:
    """进入 input digest 的顶层 config 键；未知节点类型返回 None。"""
    fields = node_config_fields(node_type)
    if fields is None:
        return None
    return frozenset(field.key for field in fields if field.affects_digest)


def fill_default_node_config(node_type: NodeType, config: dict[str, Any] | None) -> dict[str, Any]:
    """填入 Catalog 声明的缺省值；已有键不覆盖。未知节点类型原样返回。"""
    out = _clone_value(config) if config else {}
    fields = node_config_fields(node_type)
    if fields is None:
        return out
    had_generation_spec = "generation_spec" in out
    _apply_config_defaults(fields, out)
    if node_type == NodeType.IMAGE_PROMPT:
        if "text_settings" not in out:
            out["text_settings"] = _default_text_settings(_as_string(out.get("image_type_key")))
    if node_type in {NodeType.IMAGE_PROMPT, NodeType.IMAGE_GENERATION}:
        if "produce_route" not in out:
            out["produce_route"] = _default_produce_route(_as_string(out.get("image_type_key")))
    if node_type == NodeType.IMAGE_GENERATION and not had_generation_spec:
        _apply_image_type_generation_defaults(out)
    return out


def normalize_node_config(node_type: NodeType, config: dict[str, Any] | None) -> dict[str, Any]:
    """拒绝未登记 key 与退役 plan key，并规范化 generation_spec / delivery_spec。"""
    payload = _clone_value(config) if config else {}
    _reject_forbidden_keys(payload)
    fields = node_config_fields(node_type)
    if fields is None:
        raise GraphValidationError("不支持的 Graph 操作")
    _validate_config_fields(fields, payload, "")
    if node_type == NodeType.IMAGE_PROMPT:
        _validate_text_settings(payload.get("text_settings"))
    if node_type == NodeType.IMAGE_GENERATION:
        _validate_text_settings(payload.get("text_override"))
        if "generation_spec" in payload:
            payload["generation_spec"] = _normalize_generation_spec(payload["generation_spec"])
        raw_delivery = payload.get("delivery_spec")
        if "delivery_spec" in payload and raw_delivery is not None:
            payload["delivery_spec"] = _normalize_delivery_spec(raw_delivery)
    return payload


def catalog_visual_overlay(overlay: dict[str, Any] | None) -> dict[str, Any] | None:
    """只保留 style / colors；空则返回 None。"""
    if not overlay:
        return None
    filtered = {key: _clone_value(value) for key, value in overlay.items() if key in VISUAL_OVERLAY_KEYS}
    if not filtered:
        return None
    return filtered


def required_config_incomplete(node_type: NodeType, config: dict[str, Any] | None) -> bool:
    """Catalog 必填字段是否缺失。用于 ConfigIncomplete，不是 HTTP 校验入口。"""
    fields = node_config_fields(node_type)
    if fields is None:
        return False
    return _required_fields_missing(fields, config or {})


def _apply_config_defaults(fields: tuple[ConfigField, ...], payload: dict[str, Any]) -> None:
    """把顶层字段的缺省值写入 payload（已有键不覆盖）。"""
    for field in fields:
        if field.default_value is None:
            continue
        if field.key in payload:
            continue
        payload[field.key] = _clone_value(field.default_value)


def _apply_image_type_generation_defaults(config: dict[str, Any]) -> None:
    """仅在用户没带 generation_spec 时按图种填默认比例；已有 spec 不覆盖。"""
    key = _as_string(config.get("image_type_key")).strip()
    if key == "":
        return
    spec = config.get("generation_spec")
    if not isinstance(spec, dict):
        return
    aspect = _as_string(spec.get("aspect_ratio"))
    if aspect in {"", "1:1"}:
        default = _ASPECT_RATIO_BY_IMAGE_TYPE.get(key, "1:1")
        if default != "1:1":
            spec["aspect_ratio"] = default


def _default_text_settings(image_type: str) -> dict[str, Any]:
    """信息图默认带文案，其余图种默认不带文案。"""
    if _image_type_family(image_type) == "infographic":
        return {"policy": "required", "language": "zh-CN"}
    return {"policy": "none", "language": None}


def _image_type_family(key: str) -> str:
    """把图种分成 photography / infographic / evidence。"""
    if key in _EVIDENCE_IMAGE_TYPE_KEYS:
        return "evidence"
    if key in _INFOGRAPHIC_IMAGE_TYPE_KEYS:
        return "infographic"
    return "photography"


def _default_produce_route(image_type_key: str) -> str:
    """主图 / 细节 / SKU / 包装保留主体，场景等走生成式。"""
    if image_type_key.strip() in _SUBJECT_PRESERVE_IMAGE_TYPE_KEYS:
        return PRODUCE_ROUTE_SUBJECT_PRESERVE
    return PRODUCE_ROUTE_GENERATIVE


def _reject_forbidden_keys(config: dict[str, Any]) -> None:
    illegal = sorted(key for key in config if key in FORBIDDEN_CONFIG_KEYS)
    if illegal:
        raise GraphValidationError("节点配置不能包含拓扑字段: " + ", ".join(illegal))


def _validate_config_fields(fields: tuple[ConfigField, ...], payload: dict[str, Any], path: str) -> None:
    """拒绝未登记 key，再逐字段校验 kind。未知 key 抛 Validation，不要静默丢掉。"""
    known = {field.key for field in fields}
    unknown = sorted(key for key in payload if key not in known)
    if unknown:
        scope = path if path else "节点配置"
        raise GraphValidationError(f"{scope}包含未登记字段: {', '.join(unknown)}")
    for field in fields:
        if field.key not in payload:
            continue
        field_path = field.key if not path else f"{path}.{field.key}"
        _validate_config_field(field, payload[field.key], field_path)


def _validate_config_field(field: ConfigField, value: Any, path: str) -> None:
    """校验单个 Catalog 字段的 kind、choices、min/max。hidden object 跳过结构检查。"""
    if field.control == "hidden" and field.value_kind in {"object", "object_or_null", "object_list"}:
        return
    if not _matches_value_kind(field.value_kind, value):
        raise GraphValidationError(f"节点配置字段 {path} 不符合 value_kind={field.value_kind}")
    if value is None:
        return
    if field.choices and isinstance(value, str) and value not in field.choices:
        raise GraphValidationError(f"节点配置字段 {path} 不在 choices 范围内")
    if field.min_value is not None or field.max_value is not None:
        number = _as_finite_number(value)
        if number is None:
            raise GraphValidationError(f"节点配置字段 {path} 不是可比较的 number")
        if field.min_value is not None and number < field.min_value:
            raise GraphValidationError(f"节点配置字段 {path} 不能小于 {field.min_value}")
        if field.max_value is not None and number > field.max_value:
            raise GraphValidationError(f"节点配置字段 {path} 不能大于 {field.max_value}")
    if field.max_length is not None:
        length = _value_len(value)
        if length is not None and length > field.max_length:
            raise GraphValidationError(f"节点配置字段 {path} 不能超过 max_length={field.max_length}")
    if field.value_kind in {"object", "object_or_null"} and field.fields:
        child = _as_map(value)
        if child is not None:
            _validate_config_fields(field.fields, child, path)
    elif field.value_kind == "object_list" and field.fields:
        entries = _as_object_list(value)
        if entries is None:
            return
        for index, entry in enumerate(entries):
            _validate_config_fields(field.fields, entry, f"{path}[{index}]")


def _matches_value_kind(kind: str, value: Any) -> bool:
    """按 Catalog value_kind 认 JSON 类型。未知 kind 返回 False，等于拒绝该字段。"""
    match kind:
        case "string":
            return isinstance(value, str)
        case "string_or_null":
            return value is None or isinstance(value, str)
        case "string_list":
            return _is_string_list(value)
        case "boolean":
            return isinstance(value, bool)
        case "number":
            return _as_finite_number(value) is not None
        case "number_or_null":
            return value is None or _as_finite_number(value) is not None
        case "object":
            return isinstance(value, dict)
        case "object_or_null":
            return value is None or isinstance(value, dict)
        case "object_list":
            return _as_object_list(value) is not None
    return False


def _as_finite_number(value: Any) -> float | None:
    """只认有限数字。NaN/Inf 与非数字返回 None，避免 digest 或校验放进非法 number。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return float(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    return None


def _value_len(value: Any) -> int | None:
    """字符串按字符数、列表按元素数；其他类型没有长度概念。"""
    if isinstance(value, str):
        return len(value)
    if isinstance(value, (list, tuple)):
        return len(value)
    return None


def _is_string_list(value: Any) -> bool:
    if not isinstance(value, (list, tuple)):
        return False
    return all(isinstance(item, str) for item in value)


def _as_object_list(value: Any) -> list[dict[str, Any]] | None:
    if not isinstance(value, (list, tuple)):
        return None
    out: list[dict[str, Any]] = []
    for item in value:
        entry = _as_map(item)
        if entry is None:
            return None
        out.append(entry)
    return out


def _as_map(value: Any) -> dict[str, Any] | None:
    return value if isinstance(value, dict) else None


def _as_string(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _clone_value(value: Any) -> Any:
    """深拷贝 dict / list，标量原样返回。改图与 digest 前必须拷贝，避免共享 config 被原地改。"""
    if isinstance(value, dict):
        return {key: _clone_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_clone_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_clone_value(item) for item in value)
    return value


def _required_fields_missing(fields: tuple[ConfigField, ...], payload: dict[str, Any]) -> bool:
    """递归检查 Catalog required 字段是否空。用于 ConfigIncomplete，不是 HTTP 校验入口。"""
    for field in fields:
        if field.required and _document_field_empty(payload.get(field.key)):
            return True
        if not field.fields:
            continue
        child = _as_map(payload.get(field.key))
        if child is None:
            if field.required:
                return True
            continue
        if _required_fields_missing(field.fields, child):
            return True
    return False


def _document_field_empty(value: Any) -> bool:
    """把 None、空白串、空列表、全空子对象视为空。"""
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    if isinstance(value, (list, tuple)):
        return len(value) == 0
    if isinstance(value, dict):
        if not value:
            return True
        return all(_document_field_empty(item) for item in value.values())
    return False


def _validate_text_settings(value: Any) -> None:
    """文字设置必须是 map；带文字必须指定语言，无文字时语言必须为空。"""
    if value is None:
        return
    settings = _as_map(value)
    if settings is None:
        raise GraphValidationError("文字设置无效")
    policy = _str_or(settings, "policy", "none")
    language = _as_string(settings.get("language")).strip()
    if policy not in {"none", "required"} or (policy == "required" and language == "") or (
        policy == "none" and language != ""
    ):
        raise GraphValidationError("带文字时必须指定语言，无文字时语言必须为空")


def _normalize_generation_spec(value: Any) -> dict[str, Any]:
    """规范化 generation_spec：只认模型出图参数，文字归提示词文稿管。"""
    raw = _as_map(value)
    if raw is None:
        raise GraphValidationError("generation_spec 无效")
    known = {
        "aspect_ratio",
        "resolution_tier",
        "quality_intent",
        "reference_fidelity",
        "background_intent",
    }
    if any(key not in known for key in raw):
        raise GraphValidationError("generation_spec 无效")
    aspect = _as_string(raw.get("aspect_ratio"))
    if not _ASPECT_RATIO_PATTERN.match(aspect):
        raise GraphValidationError("generation_spec 无效")
    resolution = _str_or(raw, "resolution_tier", "high")
    if resolution not in {"standard", "high", "ultra"}:
        raise GraphValidationError("generation_spec 无效")
    quality = _str_or(raw, "quality_intent", "high")
    if quality not in {"draft", "standard", "high"}:
        raise GraphValidationError("generation_spec 无效")
    fidelity = _str_or(raw, "reference_fidelity", "high")
    if fidelity not in {"low", "medium", "high"}:
        raise GraphValidationError("generation_spec 无效")
    background = _str_or(raw, "background_intent", "auto")
    if background not in {"auto", "opaque", "transparent"}:
        raise GraphValidationError("generation_spec 无效")
    return {
        "aspect_ratio": aspect,
        "resolution_tier": resolution,
        "quality_intent": quality,
        "reference_fidelity": fidelity,
        "background_intent": background,
    }


def _normalize_delivery_spec(value: Any) -> dict[str, Any]:
    """规范化 delivery_spec：拒绝未知 key，宽高校 1–16384。不进 image digest。"""
    raw = _as_map(value)
    if raw is None:
        raise GraphValidationError("delivery_spec 无效")
    known = {
        "width",
        "height",
        "format",
        "max_byte_size",
        "fit",
        "background_color",
        "crop_anchor",
    }
    if any(key not in known for key in raw):
        raise GraphValidationError("delivery_spec 无效")
    width = _as_int(raw.get("width"))
    if width is None or width < 1 or width > 16384:
        raise GraphValidationError("delivery_spec 无效")
    height = _as_int(raw.get("height"))
    if height is None or height < 1 or height > 16384:
        raise GraphValidationError("delivery_spec 无效")
    image_format = _as_string(raw.get("format"))
    if image_format not in {"png", "jpeg", "webp"}:
        raise GraphValidationError("delivery_spec 无效")
    fit = _as_string(raw.get("fit"))
    if fit not in {"contain", "cover"}:
        raise GraphValidationError("delivery_spec 无效")
    if width * height > DELIVERY_SPEC_MAX_TOTAL_PIXELS:
        raise GraphValidationError(
            f"delivery_spec 无效: 交付规格总像素不能超过 {DELIVERY_SPEC_MAX_TOTAL_PIXELS}"
        )
    max_byte: int | None = None
    raw_size = raw.get("max_byte_size")
    if raw_size is not None:
        size = _as_int(raw_size)
        if size is None or size < 1:
            raise GraphValidationError("delivery_spec 无效")
        max_byte = size
    background: str | None = None
    raw_color = raw.get("background_color")
    if raw_color is not None:
        color = _as_string(raw_color)
        if not _HEX_COLOR_PATTERN.match(color):
            raise GraphValidationError("delivery_spec 无效")
        background = color
    crop: str | None = None
    raw_crop = raw.get("crop_anchor")
    if raw_crop is not None:
        anchor = _as_string(raw_crop)
        if anchor not in {"center", "top", "bottom", "left", "right"}:
            raise GraphValidationError("delivery_spec 无效")
        crop = anchor
    if fit == "contain" and crop is not None:
        raise GraphValidationError("delivery_spec 无效: contain 交付规格不能指定 crop_anchor")
    if fit == "cover" and background is not None:
        raise GraphValidationError("delivery_spec 无效: cover 交付规格不能指定 background_color")
    return {
        "width": width,
        "height": height,
        "format": image_format,
        "max_byte_size": max_byte,
        "fit": fit,
        "background_color": background,
        "crop_anchor": crop,
    }


def _str_or(raw: dict[str, Any], key: str, fallback: str) -> str:
    value = raw.get(key)
    return value if isinstance(value, str) else fallback


def _as_int(value: Any) -> int | None:
    """从 JSON number 收整数；非有限或带小数的返回 None。"""
    number = _as_finite_number(value)
    if number is None:
        return None
    if number != math.trunc(number):
        return None
    return int(number)
