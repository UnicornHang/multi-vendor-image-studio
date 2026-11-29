"""响应路径解析（自定义模板模式用）。

移植自 ``legacy/vue-node/shared/adapters/resolvePath.js``。

支持四种写法：

- ``a.b``       —— 逐层取值
- ``a[].b``     —— 展开数组后逐个取值
- ``a[0].b``    —— 取数组第 0 项
- ``a.b[]``     —— 把数组摊平进结果

返回数组（可能为空），与 JS 版行为一致。
"""

from __future__ import annotations

import re
from typing import Any

# 形如 ``a[0]`` 的下标段
_INDEX_SEGMENT_RE = re.compile(r"^(.+)\[(\d+)\]$")

# JS 的 undefined 在 Python 里的替身：用于区分「键不存在」与「键存在但值为 null」
_MISSING: Any = object()


def _get_key(obj: Any, key: str) -> Any:
    """按 JS 属性读取语义取值，取不到返回 ``_MISSING``。"""
    if isinstance(obj, dict):
        return obj[key] if key in obj else _MISSING
    if isinstance(obj, list):
        # JS 里 arr["0"] 等价于 arr[0]
        if key.isdigit():
            index = int(key)
            return obj[index] if 0 <= index < len(obj) else _MISSING
        return _MISSING
    return _MISSING


def resolve_path(obj: Any, path: str | None) -> list[Any]:
    """按路径从响应 JSON 里取值。

    :param obj: 响应 JSON
    :param path: 形如 ``data[].url`` 的路径
    :return: 命中的值列表
    """
    current: list[Any] = [obj]
    for segment in [part for part in str(path or "").split(".") if part]:
        following: list[Any] = []
        index_match = _INDEX_SEGMENT_RE.match(segment)
        if index_match:
            key = index_match.group(1)
            index = int(index_match.group(2))
            for item in current:
                value = _get_key(item, key)
                if isinstance(value, list) and 0 <= index < len(value):
                    following.append(value[index])
        else:
            flatten = segment.endswith("[]")
            key = segment[:-2] if flatten else segment
            for item in current:
                if item is None or item is _MISSING:
                    continue
                value = _get_key(item, key)
                if value is _MISSING:
                    continue
                if flatten and isinstance(value, list):
                    following.extend(value)
                else:
                    following.append(value)
        current = following
    return current
