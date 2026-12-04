"""证明声明常数白名单:登记历史证明件原文声明的阈值/参数
(非注册表机制真值、非可从注册表重算的推导量、非标定注入量)。
白名单出处形态仅限三项,禁类推扩用:证明件原文出处/用户裁定的实证扫描常数/登记表自证的数学平凡界;
新增条目须附出处;消费位全灭 ⇒ 条目转停用存档态(符号保留溯源,注释标「已停用,禁入任何消费位」)。
判据模块一律 import 符号名消费,判据侧写字面量 = ruff 红。
"""
from __future__ import annotations

# : ①段界 0.1,停用存档态:符号保留溯源,禁入任何消费位;
# : 阈值类消费一律走扫描带形态,带端点须按 PL 键主表重扫。
LAMBDA_SEGMENT_BOUND: float = 0.1

#: ②λ₃ 视界 = 3 轮(λ_death 是 3 轮窗累积危险率)。
LAMBDA3_WINDOW: int = 3

#: ③κ 窗因子 = 3。
KAPPA_WINDOW: int = 3

# : ④阈值扫描带端点 (0.40, 0.65),停用存档态:禁沿用本存档带常数;
# : 未来新阈值类消费位须按 PL 键主表重扫带端点。
ADV_SCAN_BAND: tuple[float, float] = (0.40, 0.65)

# : ⑤金→轮折算率下界 5.8,停用存档态:折算率改走 provisional 槽位
# : CONV_GOLD_PER_ROUND(语料拟合,依附 λ 表版本);
# : 槽位落地前为 None = 窗口帧 C_stay/χ 项 fail-closed。
CONV_GOLD_PER_ROUND_LB: float = 5.8

#: 停用存档态条目集(消费位全灭 ⇒ 转存档;import 检测的测试断言消费)。
RETIRED: frozenset[str] = frozenset({
    'LAMBDA_SEGMENT_BOUND', 'ADV_SCAN_BAND', 'CONV_GOLD_PER_ROUND_LB',
})

#: 现役(可消费)条目集。
ACTIVE: frozenset[str] = frozenset({'LAMBDA3_WINDOW', 'KAPPA_WINDOW'})

__all__ = [
    'ACTIVE', 'ADV_SCAN_BAND', 'CONV_GOLD_PER_ROUND_LB', 'KAPPA_WINDOW',
    'LAMBDA3_WINDOW', 'LAMBDA_SEGMENT_BOUND', 'RETIRED',
]
