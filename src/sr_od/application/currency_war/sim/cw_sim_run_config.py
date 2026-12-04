"""sim 单局运行配置(局级输入):开局参数由调用方给定,sim 内不猜开局条件分布。
本 dataclass 是唯一的字段清单汇总面,各域模块一律引用此处,不再各自加字段。
seed 与开局手牌不入本配置(seed 是 reset 的独立参数,开局手牌由 sim 生成)。
设计权威版本见 sim-design.md。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RunConfig:
    """单局开局参数(调用方给定;值域与缺省语义见类注释)。"""

    #: 职级(开局确认屏所选档,'A1'..'A8' 及 A8 子档;状态容器 selected_difficulty 同名同义)。
    #: 开局 HP 查表唯一实证档 = 'A8',其余档报错索样本,不外推。
    selected_difficulty: str
    #: 数值难度档(局内左上敌方难度读数数值;开局 HP 查表实证档 = 108)。
    #: None = 调用方未给定(开局 HP 查表即报错索样本)。
    enemy_difficulty: int | None
    #: 敌人词缀名单(简报 OCR 原名,开局 HP 修正查表键;「开局不利」恒 −20 由 kernel/cw_opening_hp 承载,词缀采样分支禁再实现)。
    #: 缺省 () = 常规局由 sim 后端 reset 按 reset/affixes 流键采样(池 = affix_effects_data 注册表键集);非空 = 定向测试定词缀,跳过采样直用。
    #: 开局 HP 修正仍按本名单查表(override 或采样结果同一消费面)。
    enemy_affixes: tuple[str, ...] = ()
    #: 对局类型(标准博弈/超频博弈);sim 首版适用范围 = 标准博弈,
    #: 非标准值在 sim 后端构造期显式拒,不在本配置层猜差异。
    game_mode: str = '标准博弈'
    #: 投资环境在场。False = 无环境支路,entry 跳过环境屏;True = 开局环境 offer 由 sim 后端按机制采样。
    env_present: bool = False
    #: boss 名单覆盖:三位面 boss 名,下标 = 位面−1;元素 None = 该位面按内置表。
    #: 整体 None = 全部用 sim 内置逐位面 boss 表。
    boss_roster_override: tuple[str | None, str | None, str | None] | None = None
    #: 位面强化词(首版不建模;非 None 时后端披露未建模)。
    plane_reinforce: str | None = None
    #: 优势布局(首版不建模)。
    advantage_layout: str | None = None
    #: 昔涟诗篇(首版不建模)。
    ripple_poem: str | None = None
