"""清晰度（分辨率档位）换算。

移植自 ``legacy/vue-node/shared/adapters/profiles.js`` 里的
``tierToLongSide`` / ``ratioToSize`` / ``seedreamSize`` 与 ``SEEDREAM_SIZE`` 表。
"""

from __future__ import annotations

import math
import re

# 档位写法：``1K`` / ``1.5K`` / ``2K``
_TIER_RE = re.compile(r"^([\d.]+)\s*[kK]$")

# 比例写法：``16:9``（允许冒号两侧有空格）
_RATIO_RE = re.compile(r"^(\d+)\s*:\s*(\d+)$")

# 豆包 Seedream：档位 × 比例 → 具体宽高（官方对照表）
SEEDREAM_SIZE: dict[str, dict[str, str]] = {
    "1K": {
        "1:1": "1024x1024",
        "4:3": "1152x864",
        "3:4": "864x1152",
        "16:9": "1280x720",
        "9:16": "720x1280",
        "3:2": "1248x832",
        "2:3": "832x1248",
        "21:9": "1512x648",
    },
    "2K": {
        "1:1": "2048x2048",
        "4:3": "2304x1728",
        "3:4": "1728x2304",
        "16:9": "2848x1600",
        "9:16": "1600x2848",
        "3:2": "2496x1664",
        "2:3": "1664x2496",
        "21:9": "3136x1344",
    },
    "4K": {
        "1:1": "4096x4096",
        "4:3": "4704x3520",
        "3:4": "3520x4704",
        "16:9": "5504x3040",
        "9:16": "3040x5504",
        "3:2": "4992x3328",
        "2:3": "3328x4992",
        "21:9": "6240x2656",
    },
}


def _js_round(value: float) -> int:
    """等价于 JS 的 ``Math.round``（向 +∞ 取整，而非 Python 的银行家舍入）。"""
    return math.floor(value + 0.5)


def tier_to_long_side(tier: str | None) -> int:
    """档位 → 长边像素。``1K``→1024、``1.5K``→1536、``2K``→2048。"""
    match = _TIER_RE.match(str(tier or ""))
    if not match:
        return 0
    try:
        return _js_round(float(match.group(1)) * 1024)
    except ValueError:
        return 0


def ratio_to_size(ratio: str | None, long_side: int | None) -> dict[str, int] | None:
    """比例 + 长边 → 宽高。

    MiniMax 的 width/height 约束：范围 [512, 2048]、必须是 8 的倍数、需成对设置。
    解析不了比例或长边为 0 时返回 ``None``。
    """
    match = _RATIO_RE.match(str(ratio or ""))
    if not match or not long_side:
        return None
    ratio_value = int(match.group(1)) / int(match.group(2))
    if ratio_value >= 1:
        width = long_side
        height = _js_round((long_side / ratio_value) / 8) * 8
    else:
        width = _js_round((long_side * ratio_value) / 8) * 8
        height = long_side
    width = min(2048, max(512, width))
    height = min(2048, max(512, height))
    return {"width": width, "height": height}


def seedream_size(ratio: str | None, tier: str | None) -> str:
    """Seedream 的 size：档位 × 比例 → 宽高。

    比例不在表里时直接回落到档位字符串（Ark 也接受 ``2K`` 这种写法）。
    """
    tier_key = tier or "2K"
    table = SEEDREAM_SIZE.get(tier_key)
    if not table:
        return tier_key
    return table.get(ratio, tier_key) if ratio else tier_key
