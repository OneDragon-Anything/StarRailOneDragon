"""货币战争 按排羁绊聚合 API(契约冻结):全仓唯一「前后排×标签」聚合入口,不得自算按排聚合。
本聚合只算角色的阵营与流派标签,不含装备授予的羁绊、也不设激活门;判「羁绊激活没/到几档」
读激活计数(``cw_bond_equips.recount_activation``)。
输入 = 行域 ``(front_row, back_row)``,元素 = 状态容器 ``Unit``;排归属由行入参承载,不读 position_pref。
未识别角色(空名/未注册)不可判标签不计;标签 = factions+schools 全集,多羁绊角色每系都计。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import (
        Unit,
    )


def _trait_tags(unit: Unit) -> tuple[str, ...]:
    """一个已上阵单位的羁绊标签全集。

    char_id 识别 → CHARACTERS 注册表 factions+schools 全集(多羁绊每系都计);
    未识别/未注册 → 空元组(不可判标签不计,口径见模块头)。
    """
    char_id = str(getattr(unit, 'char_id', '') or '')
    ch = _CW.get_char(char_id) if char_id else None
    if ch is None:
        return ()
    return tuple(ch.factions) + tuple(ch.schools)


@dataclass(frozen=True)
class BoardByRow:
    """按排羁绊聚合结果:front/back 各自 标签→计数 + 全板合计视图。
    - ``front``/``back``:dict[标签,计数](仅含计数 >0 的标签);
    - ``total()``:全板合计视图(两排之和;消费方可只看合计,如希儿判据「量子≥2 OR 贝≥2 不分排」);
    - ``count(tag, row=None)``:单标签计数(row=None = 全板)。
    """

    front: dict[str, int] = field(default_factory=dict)
    back: dict[str, int] = field(default_factory=dict)

    def row(self, row: str) -> dict[str, int]:
        """取单排视图('front'/'back';其余值按后排,同聚合口径)。"""
        return self.front if row == 'front' else self.back

    def total(self) -> dict[str, int]:
        """全板合计视图(两排逐标签求和)。"""
        out: dict[str, int] = dict(self.front)
        for k, v in self.back.items():
            out[k] = out.get(k, 0) + v
        return out

    def count(self, tag: str, row: str | None = None) -> int:
        """单标签计数;``row=None`` = 全板合计。"""
        if row is None:
            return self.total().get(tag, 0)
        return self.row(row).get(tag, 0)


def board_by_row(front_row: list[Unit] | None,
                 back_row: list[Unit] | None) -> BoardByRow:
    """按排羁绊聚合(C6 契约 1 冻结语义;状态容器行域输入,排归属 = 行入参)。"""
    front: dict[str, int] = {}
    back: dict[str, int] = {}
    for units, bucket in ((front_row, front), (back_row, back)):
        for unit in (units or []):
            if unit is None:
                continue
            for t in _trait_tags(unit):
                bucket[t] = bucket.get(t, 0) + 1
    return BoardByRow(front=front, back=back)
