"""货币战争读数「按位置编号」共享构造辅助。

统一口径（见 skill sr-od-dev-currency-war SKILL.md §1.4）：
- 所有位置从 1 数，数组第 1 个元素的 slot = 1，空格也带 slot；
- 坐标统一放在同一元素内，键名 cx、cy（1080p 整数）。

通过本模块构造带位置语义的 extras 元素，靠结构本身保证不漏 slot 或写错坐标键名。
"""

from __future__ import annotations

from typing import Any


def indexed_item(slot: int, **fields: Any) -> dict[str, Any]:
    """构造带 1 基 slot 的读数元素字典。

    Args:
        slot: 1 基槽位号（>= 1），数组第 1 个元素为 1。
        **fields: 该元素的其余业务字段。
    """
    if isinstance(slot, bool) or not isinstance(slot, int) or slot < 1:
        raise ValueError(f'slot 必须为 >= 1 的整数，收到: {slot!r}')
    item: dict[str, Any] = {'slot': slot}
    item.update(fields)
    return item


def indexed_point_item(slot: int, cx: int, cy: int, **fields: Any) -> dict[str, Any]:
    """构造带 1 基 slot 与 1080p 坐标 (cx, cy) 的读数元素字典。

    Args:
        slot: 1 基槽位号（>= 1），数组第 1 个元素为 1。
        cx: 1080p 横坐标。
        cy: 1080p 纵坐标。
        **fields: 该元素的其余业务字段。
    """
    item = indexed_item(slot, **fields)
    item['cx'] = int(cx)
    item['cy'] = int(cy)
    return item
