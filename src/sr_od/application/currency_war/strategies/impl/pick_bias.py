"""货币战争 采购拍值平表(R5;自 decision_v2.scoring 迁入 strategies/impl——
pick 族决策钩子消费面的活单一源)。

蓝图 §4.2-R5:拍值打分钩子(星徽秘典选卡,原 default_strategy 内联魔数)降为
「名字→标定权重」数据平表;本表 = 唯一标定源,钩子消费面读表取值。
decision_v2.scoring 已删除(随统一迁移),本模块为唯一单一源。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PickBiasTable:
    """单帧单发采购拍值平表(R5;数值出处 = 停用前策略钩子内联值,git prior art)。"""
    # 星徽秘典四选一(decide_star_tome)
    tome_target_faction: float = 40.0     # 终局线需要的阵营星徽
    tome_board_hit: float = 8.0           # 板上已有该阵营(每件;边际高)
    tome_framework_faction: float = 15.0  # 过渡配方框架阵营(双轨期)
    # 武装箱四选一常数(box_key_equip/box_key_material)已随该面迁共享机器
    # cw_equip_value 序数分档制停用;材料通用性表同批停用


PICK_BIAS = PickBiasTable()
