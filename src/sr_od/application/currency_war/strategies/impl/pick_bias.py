"""货币战争 采购拍值平表:星徽秘典选卡拍值打分钩子的「名字 → 标定权重」数据表,钩子消费面读表取值。"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PickBiasTable:
    """单帧单发采购拍值平表;数值出处 = 停用前策略钩子的内联值。"""
    # 星徽秘典四选一(decide_star_tome)
    tome_target_faction: float = 40.0     # 终局线需要的阵营星徽
    tome_board_hit: float = 8.0           # 板上已有该阵营(每件;边际高)
    tome_framework_faction: float = 15.0  # 过渡配方框架阵营(双轨期)

PICK_BIAS = PickBiasTable()
