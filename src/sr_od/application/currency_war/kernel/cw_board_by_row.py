"""货币战争 按排羁绊聚合 API(契约包 C6 契约 1,冻结)。

**单一源**:全仓唯一「前后台×标签」羁绊计数聚合入口,不得自算按排聚合
(契约冻结条款;验收 = grep 全仓无第二处按排聚合实现)。

**现行消费方**:只有商店序 2 用 ``board_by_row`` 的单件形态取一张候选牌的阵营与
流派标签。判「羁绊激活了没、激活到第几档」不从本聚合取数——体系判定
(``cw_system_cards``)和策略卡的羁绊条件(``cw_gain_chain``)读激活计数
(``cw_bond_equips.recount_activation``:含装备授予的羁绊,只数三星的千星商会另有
星级门和上场人数的门);本聚合只算角色的阵营与流派,不含装备授予的羁绊,也不设门。
``board_by_row_of`` 便捷入口现在没有调用方。

口径(契约 C6,契约冻结;状态容器行域输入形态):
- 输入 = 状态容器行域 ``(front_row, back_row)``,元素 = 状态容器 ``Unit``(deployed 计算形状),纯逻辑组装,无识别;排归属由行入参原生承载
  (「排归属由下标派生」的行域形态,不再读 position_pref 信息位);
- 标签 = 角色羁绊全集(阵营 factions + 流派 schools,多羁绊角色每系都计——与
  羁绊计数 board 的多阵营计数口径一致);
- 未识别角色(空名/未注册名):注册表派生不可得 = 不可判标签,不计
  (faction 类3 口径「未知名 = '?'」——'?' 不入标签计数,与停用
  换形层 faction='?' 兜底不计同值);
- 排合计:``total()`` 恒等于两行之和,不丢计数。

契约签名(冻结的是单一源语义):
``board_by_row(front_row, back_row) -> BoardByRow``,另给
``board_by_row_of(state)`` 便捷入口(消费方持状态容器 GameState)。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sr_od.application.currency_war.data.cw_chars import (
    get_char,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import (
        GameState,
        Unit,
    )


def _trait_tags(unit: Unit) -> tuple[str, ...]:
    """一个已上阵单位的羁绊标签全集。

    char_id 识别 → CHARACTERS 注册表 factions+schools 全集(多羁绊每系都计);
    未识别/未注册 → 空元组(不可判标签不计,口径见模块头)。
    """
    char_id = str(getattr(unit, 'char_id', '') or '')
    ch = get_char(char_id) if char_id else None
    if ch is None:
        return ()
    return tuple(ch.factions) + tuple(ch.schools)


@dataclass(frozen=True)
class BoardByRow:
    """按排羁绊聚合结果(C6 契约形状):front/back 各自 标签→计数 + 全板合计视图。

    - ``front``/``back``:dict[标签,计数](仅含计数 >0 的标签);
    - ``total()``:全板合计视图(两排之和;契约明示消费方可只看合计,
      如希儿判据「量子≥2 OR 贝≥2 不分排」);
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


def board_by_row_of(gs: GameState) -> BoardByRow:
    """便捷入口(消费方持状态容器 GameState):行域经状态容器读口
    :func:`cw_game_state.deployed_rows_of` 现读后聚合。"""
    from sr_od.application.currency_war.kernel.cw_game_state import (
        deployed_rows_of,
    )
    front, back = deployed_rows_of(gs)
    return board_by_row(front, back)
