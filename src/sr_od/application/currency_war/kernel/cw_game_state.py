"""货币战争 GameState:局内已知事实快照,单例每局新建,只描述「此刻」;画面 op 与决策 op 写,策略器读。
字段来源两态 + 随机扩展:observation(观察)/logic(动作推算直写,策略器立即可读)/logic_rand(随机效果采样,观察覆盖差异预期内非 bug);
历史序列归遥测不经本结构,派生量(席空数/席满/羁绊计数等)现算不存储;以实际观察为准:下一帧实读覆盖 logic。
状态遥测无条件常开,sink 缺席只是行不落盘、写路径照常;字段与行为规格见 skills/sr-od-dev-currency-war/references/game-state.md。
"""
from __future__ import annotations

import contextvars
import dataclasses
import hashlib
import json
import subprocess
import time
import weakref
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    # cw_economy/cw_events 运行时反向 import 本模块,这两个 import 必须留在 TYPE_CHECKING 内防循环 import。
    from sr_od.application.currency_war.kernel.cw_economy import LostNodeRef
    from sr_od.application.currency_war.kernel.cw_events import (
        ChimeraOption,
        DreamDanceOption,
        EncounterOption,
        MachinistModuleOption,
        PlannerOption,
        SupplyOption,
    )
from pathlib import Path
from typing import TYPE_CHECKING, Any, Generic, Literal, TypeVar

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_decision_ctx import (
    take_decision_tag,
)
from sr_od.application.currency_war.kernel.cw_effect_inventory import (
    ActiveEffectInventory,
    CounterKey,
    apply_effect_expiry_grants,
)
from sr_od.application.currency_war.kernel.cw_encounter_selection import (
    EncounterLog,
    SettlementRing,
)
from sr_od.application.currency_war.kernel.cw_mismatch_policy import (
    fire_reconcile_andon,
    lookup_mismatch_exempt,
)
from sr_od.application.currency_war.kernel.cw_node_schedule import (
    PLANE_NODE_TABLES,
    NodePos,
    sequence_next,
)
from sr_od.application.currency_war.kernel.cw_ore_reward import (
    OreReward,
)
from sr_od.application.currency_war.kernel.cw_overlay_register import (
    ScreenChanges,
)
from sr_od.application.currency_war.kernel.cw_registry import DEFAULT_REGISTRY
from sr_od.application.currency_war.kernel.cw_state_journal import (
    ensure_journal_assembly,
)
from sr_od.application.currency_war.kernel.cw_world_decl import WorldDecl
from sr_od.application.currency_war.knowledge.cw_aura_facts import (
    DEFAULT_TEAM_SIZE_PER_UNIT,
)

if TYPE_CHECKING:
    pass


# ============================================================ 常量

#: 备战席容量默认恒 9,不随等级/职级变化;现役同口径常量 = ``cw_state.BENCH_CAPACITY``。
#: 唯一改写源 = 节省工位时限效果(激活期 3,3 节点后自动回 9)。
BENCH_CAPACITY_DEFAULT: int = 9

#: 上阵前排物理槽位数,恒 4;同值常量 = ``cw_exec_state.DEPLOYED_FRONT_CAPACITY``。
DEPLOYED_FRONT_CAPACITY_DEFAULT: int = 4
#: 上阵后排基线槽位数,动态容量 6-9 的下限;同值常量 = ``cw_exec_state.DEPLOYED_BACK_CAPACITY``。
DEPLOYED_BACK_CAPACITY_DEFAULT: int = 6

#: 行级 schema 版本,域版本映射见 ``DEFAULT_GS_SCHEMA``。
#: 版本 2 = 上阵域合卷为 deployed 单字段;旧档 restore 经迁移函数单次转换(见 ``restore_state_snapshot``)。
GAME_STATE_SCHEMA_VERSION: int = 2

#: 域粒度版本映射的当前全集(缺域键 = 该域未建模,禁建「None=未建模」占位
#: 字段)。域增删或字段语义破坏性变更时 bump 对应域版本。
DEFAULT_GS_SCHEMA: dict[str, int] = {
    'node': 2,              # node/node_path/node_path_baseline(域版本 2 =
                            # node_path 值形 NodeChain 载体(逐格 TokenCell 元数据)
                            # + 基线链字段 node_path_baseline)
    'units': 4,             # deployed(单字段 DeployedView 完整槽位表)/bench/back_layout
                            # 域版本 4 = Unit 增 corner_equip(卡片左上角件,不占 equips 的装备位)
    'economy': 1,           # gold/level/xp/streak/hp/level_up_cost
    'match_facts': 8,       # 职级/对局类型/敌人难度/boss/词缀/环境/持卡/定时道具队列
                            # refresh_counters 域不在状态容器:三字段住效果账本 ActiveEffectInventory(统一计算)。
    'node_screen_refresh': 4,  # 节点屏刷新计数组(遭遇/补给/环境/策略逐卡)
    'invest_opts': 1,          # 投资双画面候选槽(选择族八新槽;str 原文名)
    'chimera_opts': 1,          # 奇兽花园选择候选槽(list[ChimeraOption],typed,名字原文不归一)
    'chimera_panel_kind': 1,    # 奇兽花园选择面板类型('recruit' 招聘 / 'item' 道具使用)
    'chimera_refresh_left': 1,  # 奇兽花园选择刷新剩余次数(int;None = 画面无刷新区)
    'chimera_selected': 1,      # 奇兽花园选择是否已有选中卡(bool)
    'dream_dance_opts': 1,          # 梦境交织共舞候选槽(list[DreamDanceOption],typed,名字原文不归一)
    'dream_dance_selected_slots': 1,  # 梦境交织共舞已选候选 1 基槽位集(tuple[int, ...],升序)
    'dream_dance_ready': 1,     # 梦境交织共舞确认钮是否可点(bool;红提示条不在场)
    'machinist_module_opts': 1,          # 机心巧匠改装候选槽(list[MachinistModuleOption],typed,名字原文不归一)
    'machinist_module_selected_slot': 1,  # 机心巧匠改装已选候选 1 基槽位号(int | None;卡底白描边判定)
    'machinist_module_ready': 1,         # 机心巧匠改装确认钮是否可点(bool;红提示条不在场)
    'planner_opts': 1,         # 骇入策划候选槽(list[PlannerOption],typed)
    'star_tome_opts': 1,       # 星徽秘典候选槽(str)
    'star_tome_opts_xy': 1,    # 星徽秘典选项坐标伴随域(选择坐标观察上报,op-layer.md §1.1)
    'box_card_names': 1,       # 武装箱候选槽(str)
    'box_card_names_xy': 1,    # 武装箱选项坐标伴随域(键名随名字域 box_card_names;选择坐标观察上报,op-layer.md §1.1)
    'supply_opts_xy': 1,       # 补给选项坐标伴随域(候选点击位置没建档 → 观察上报,动作 op 按槽位读)
    'invest_env_opts_xy': 1,   # 投资环境选项坐标伴随域(同上)
    'invest_strategy_opts_xy': 1,  # 投资策略选项坐标伴随域(同上)
    'invest_strategy_groups': 1,   # 投资策略候选的分组(分组形态:组标题 + 组内卡位;不分组 = 空元组)
    'aura_selected_slot': 1,   # 被选中的光环卡位(主角光环选择画面观察上报;动作 op 点卡前读)
    'tea_break_opts': 1,       # 幕后茶歇交互选项槽(str;随局随机无标准注册表,不适用观察标准化门)
    'tea_break_opts_xy': 1,    # 幕后茶歇选项坐标伴随域(选择坐标观察上报,op-layer.md §1.1)
    'adventure_partner_name': 1,  # 茶歇对话伙伴名(str;观察数据只进 game state)
    'adventure_card_opts': 1,  # 茶歇对话选项卡槽(str;随局随机无标准注册表,同 tea_break_opts 口径)
    'adventure_card_opts_xy': 1,  # 茶歇对话选项卡坐标伴随域(选择坐标观察上报,op-layer.md §1.1)
    'aura_select_opts': 1,     # 主角光环卡名固定二槽(str;左=idx 0;观察标准化门适用,svc.spot_lights 注册表)
    'aura_protagonist': 1,     # 中央主角槽里显示的角色规范名(本轮选定主角;拖进去就变,
                               # 确认前就可读;空槽/没认出 = None 不写沿用旧值)
    'aura': 2,                 # (域版本 2 = 新增 chosen_aura 选中光环标准名,与 aura_slot
                                # 同属主角光环归属事实。持久局面事实非画面附加载荷,不入 _PAYLOAD_DOMAINS——光环跨帧存续)
    'team_size': 1,            # team_size_used 团队规模占用数观察值(「X/Y」的 X;
                                # 派生值 team_size_used_of 为计算函数不入字段)
    'convert_marker': 1,       # phainon_convert_ready 盗火行者「可转化」标记观察值(白厄卡片上部的紫色标记)
    'expert_invite': 2,        # 专家邀请函选卡载体(ExpertInvitePayload;域版本 2 =
                               # payload 扩选项坐标字段 card_points/cash_point(选择坐标观察上报,op-layer.md §1.1)
    'train_shop': 1,          # 开拓商店三字段 train_shop_balance/train_shop_cards/train_shop_spent
                               # (观察上报唯一写端;买商品、刷新两个动作 op 上报零写)
    'inventory': 1,  # equips/consumables;免战牌不在本域(余量在 effect_inventory.remaining_uses)
    'spheres': 1,           # 晶矿(不占席)
    'ore_rewards': 1,       # 矿附着奖励域(
                            # 随机态,键 = 矿身份最新观察坐标 'x,y')。
                            # 独立版本键,不并入 spheres 的 bump——spheres 本体未变,并入会对旧档谎报域内容变更
    'ore_declared_pending': 1,  # 声明待兑现队列(同迭代;元素 (env, plane, gold),
                                # 电平入队/消费/过期三个登记入口,契约细则见 flow/projection_contract.md §2)
    'ore_declared_done': 1,  # 声明已消费标记(元素 (env, plane),位面过渡随 pending 同清理)
                                # 元素 (env, plane),位面过渡随 pending 同清理)
    'env_grants_done': 1,       # 环境条件发放已发标记(正本 =
                                # flow/projection_contract.md §2;元素 (env,条件键),发放刻追加局内恒存)。
                                # 独立版本键,不并入他域 bump(他域本体未变)
    'env_grant_deploy_locks': 1,  # 环境发放角色上场锁(星核猎手契约;
                                # 实例粒度,元素 (char_id, uid, 解锁序位 NodePos))。独立版本键,不并入他域 bump
    'env_grant_uid_seq': 1,     # 环境发放实例号发号计数器(int 保型
                                # 直通免 rebuild 登记)。独立键版本 1,同上
    'pending_item_opens': 1,    # 环境倒计时件开盒队列(正本 =
                                # kernel/cw_gain_chain.py 倒计时开盒通道;元素 (件名, 解锁序位 NodePos))。独立版本键,不并入他域 bump
    'pending_strategy_offers': 1,  # 策略延时 offer 倒计时队列(元素
                                # (触发卡规范名, 剩余节拍))。独立版本键,不并入他域 bump
    'pending_strategy_grants': 1,  # 策略延时发放倒计时队列(元素
                                # (触发卡规范名, 剩余节拍);与 offer 族并列独立域)。独立版本键,不并入他域 bump
    'strategy_conditional_done': 1,  # 策略卡条件发放已发标记(策略卡
                                # 条件条目「首次」封账;元素 = 规范卡名,发放成功刻追加局内恒存,详设见 cw_gain_chain 检查实现 docstring)。
                                # 独立版本键,不并入他域 bump
    'strategy_char_grant_bindings': 1,  # 绑定型随机角色授予名字绑定域
                                # (键 = 卡规范名,值 = 获得时点采样掷得的绑定角色名)。独立版本键,不并入他域 bump
    'strategy_hp_loss_accum': 1,  # 损血档位触发累积器(保险;周期型
                                # 触发器全程累计实际损血,发放刻取模,无 done 一次性标志位)。独立版本键,不并入他域 bump
    'strategy_bond_battle_armed': 1,  # 策略卡羁绊条件战后发放武装标记
                                # (两拍制:结算拍评估条件置 True,节点窗拍交付后置 False;三态 None=未观察/
                                # False=已消费/True=武装,None 系设计语义不种开局初始值)。独立版本键,不并入他域 bump
    'strategy_death_save_used': 1,  # 死亡救援一次性标志位(藏一手;每局首次
                                # 致死触发救援发放刻置位,局内恒存;三态 None=未判定/False=已判定未触发/
                                # True=已用,None 系设计语义不种开局初始值)。独立版本键,不并入他域 bump
    'strategy_gold_next_nodes_left': 1,
                                # 分期金剩余发放条数(长期主义:「现在及接下来 count 次进节点每次 amount 金」的递减状态;
                                # 键 = 卡规范名,值 = 该卡剩余发金条目数(自然数);拿卡落地拍初始化 = 注册值 gold_next_nodes_count,
                                # 节点窗收入段每窗递减,sim 门控写 live 零写)。独立版本键,不并入他域 bump
    'strategy_bond_tier_fired': 1,
                                # 策略卡羁绊档位条件发放已发档位一次性标志位(元素 = '<卡名>#<档位>' 复合键,逐档「首次」封账,
                                # 发放落位刻追加局内恒存,判据见 cw_gain_chain 检查实现 docstring)。独立版本键,不并入他域 bump
    'strategy_grants_done': 1,  # 策略卡赠礼条件双条目已发标记(元素 =
                                # '<卡名>#<条目键>' 复合键,「首次」封账,发放落位刻追加局内恒存,判据见 cw_gain_chain 检查实现 docstring)。
                                # 独立版本键,不并入他域 bump
    'pending_kechuan_leaves': 1,  # 佩佩客串离场倒计时队列(元素 =
                                # (单位 uid, 剩余节拍);拿卡后第 N 后继节点窗收尾离场)。独立版本键,不并入他域 bump
    'unlocked_experts': 1,      # 本局已解锁入池专家顾问规范名(获得链
                                # 解锁原语 _unlock_experts 追加去重)。独立版本键,不并入他域 bump
    'forge_privilege_charges_left': 1,  # 刃锻特权化剩余生效次数(锻冶
                                # 专家:刃的次数账,获得链计数钩子充能,缺省开局 1)。独立版本键,不并入他域 bump
    'forge_privilege_gained_count': 1,  # 刃锻特权化装备获得计数器(锻冶
                                # 专家:刃「每获得10件」扩次账,获得链计数 +1,缺省开局 0)。独立版本键,不并入他域 bump
    'giftbox_sight': 1,         # 战利品区惊喜盒板件 ⏳N 读数观察域(纯旁路
                                # 证据域;元素 = 最近一次上报帧的可读读数集 tuple[int, ...])。独立版本键,不并入他域 bump
    'node_seq_by_plane': 1,     # 逐位面节点序列场字段(「人身意外险」设计迭代:
                                # 键 = 位面 1 基,值 = 节点类型序;逻辑态,注册后恒全量;
                                # 双写端与 None 回退契约见字段定义注释)。独立版本键,不并入他域 bump
    'substate': 1,          # 分类子态/事件浮层
    'shop': 2,              # 商店开态 payload(域版本 2 = ShopPayload 扩
                            # 牌行点击坐标字段 card_points(选择坐标观察上报,op-layer.md §1.1))
    'encounter': 2,         # 遭遇屏 payload(域版本 2 = options 形状
                            # 升级 typed EncounterOption)
    'supply': 4,            # 补给屏 payload(域版本 4 = SupplyOption 扩
                            # kind/anchor_text 卡名行类型字段(箱组合卡/未知文本三分类);域版本 3 扩
                            # extra_equips 附加装备元组(列 = 角色+装备组,过剩经费))
    'event_choices': 1,     # 十事件屏 chosen_*(事件选择)
    'settlement': 1,        # 结算真值组 + hp 保底事件位
    'effects': 1,           # 在场效果激活账本(非 Field 载体)
    'derivation': 5,  # 逻辑态派生域与画面上下文域(域版本 5 = 节点域换 (位面,轮) 元组键 node_pos/node_hist_pos)
                            # 节点域换 (位面,轮) 元组键,由 node_pos/node_hist_pos 承载)
    'receipts': 1,  # 动作回执域:普通 Field 域滚动窗,唯一写点 = note_action_receipt
    'match_final': 1,       # 局终域(runs 并入载体:一段一行,
                            # 恢复局跨段 = 多行,game 级聚合取段序末行;唯一写点 = write_match_final)
    'round_ledger': 1,      # 轮内新鲜度账(round_fresh_buys;渠道②动作上报,
                            # 值形状 {'phase': (plane, round_num)|None, 'names': list[str]},经 record_fresh_buy 唯一入口)
}

#: 画面附加 payload 域:非当前画面 = None,离屏置 None 是结构事实非失读。
#: 值 = (属屏建档屏名, route_clearable);False = 路由清点跳过、由专门入口清(如 ``shop``);``prep_obs`` 不入映射。
#: ``*_opts_xy`` 坐标伴随域与名字域同属屏、离屏同清,防跨屏携陈值。
_PAYLOAD_DOMAINS: dict[str, tuple[str, bool]] = {
    'shop': ('货币战争-备战-开商店', False),
    'encounter': ('货币战争-遭遇节点', True),
    'supply': ('货币战争-补给', True),
    'supply_opts_xy': ('货币战争-补给', True),
    'invest_strategy_opts': ('货币战争-投资策略', True),
    'invest_strategy_opts_xy': ('货币战争-投资策略', True),
    'invest_strategy_groups': ('货币战争-投资策略', True),
    'invest_env_opts': ('货币战争-投资环境', True),
    'invest_env_opts_xy': ('货币战争-投资环境', True),
    # 奇兽花园选择面板四槽(属屏 = 奇兽花园选择;离屏四槽同清,漏一个 = 跨屏携陈值)
    'chimera_opts': ('货币战争-备战-奇兽花园选择', True),
    'chimera_panel_kind': ('货币战争-备战-奇兽花园选择', True),
    'chimera_refresh_left': ('货币战争-备战-奇兽花园选择', True),
    'chimera_selected': ('货币战争-备战-奇兽花园选择', True),
    # 梦境交织共舞弹窗三槽(属屏 = 本画面;离屏三槽同清,漏一个 = 跨屏携陈值)
    'dream_dance_opts': ('货币战争-备战-梦境交织共舞', True),
    'dream_dance_selected_slots': ('货币战争-备战-梦境交织共舞', True),
    'dream_dance_ready': ('货币战争-备战-梦境交织共舞', True),
    # 机心巧匠改装弹窗三槽(属屏 = 本画面;离屏三槽同清,漏一个 = 跨屏携陈值)
    'machinist_module_opts': ('货币战争-备战-机心巧匠改装', True),
    'machinist_module_selected_slot': ('货币战争-备战-机心巧匠改装', True),
    'machinist_module_ready': ('货币战争-备战-机心巧匠改装', True),
    'planner_opts': ('货币战争-银狼升星', True),
    'star_tome_opts': ('货币战争-星徽秘典弹窗', True),
    'star_tome_opts_xy': ('货币战争-星徽秘典弹窗', True),
    'box_card_names': ('货币战争-备战-武装箱选择', True),
    'box_card_names_xy': ('货币战争-备战-武装箱选择', True),
    'expert_invite': ('货币战争-备战-专家邀请函', True),
    # 商品池离屏即清;同屏的余额、累计消费进度是跨帧存续事实,不入映射
    'train_shop_cards': ('货币战争-备战-开拓商店', True),
    'tea_break_opts': ('货币战争-幕后茶歇', True),
    'tea_break_opts_xy': ('货币战争-幕后茶歇', True),
    'adventure_partner_name': ('货币战争-茶歇对话', True),
    'adventure_card_opts': ('货币战争-茶歇对话', True),
    'adventure_card_opts_xy': ('货币战争-茶歇对话', True),
    'aura_select_opts': ('货币战争-主角光环选择', True),
    'aura_protagonist': ('货币战争-主角光环选择', True),
    'aura_selected_slot': ('货币战争-主角光环选择', True),
}


#: 同屏分档画面的属屏别名:同一视觉画面的互斥子态分档建档(身份锚不同),任一档
#: 命中都视作「属屏在屏」——不清场(否则选项档帧会把观察刚写进状态的卡选项清掉)。
#: 键 = _PAYLOAD_DOMAINS 的属屏名,值 = 额外视作在屏的画面名;消费点 = clear_stale_payloads。
_PAYLOAD_SCREEN_ALIASES: dict[str, tuple[str, ...]] = {
    '货币战争-茶歇对话': ('货币战争-茶歇对话-选项',),
}


# ---- 画面上下文域常量 ----

#: 干净备战帧画面标识(画面建档 screen_name);也是备战锚定写端 ``observe_node_anchor`` 的 trigger_screen。
SCREEN_PREP_FRAME: str = '货币战争-备战'

#: 商店面板块画面标识;商店对任意节点类型都开,节点类型不直定,走 ``chain_node_type`` 查现行链。
SCREEN_SHOP_PANEL: str = '货币战争-备战-开商店'

#: 战斗/结算段内相位 token;段内多物理屏,无法对到单个建档屏名,按分支级记录。
BATTLE_WAIT_CONTEXT: str = '货币战争-战斗等待'

#: BOSS 简报画面标识,BOSS 类型直定的 trigger_screen;
#: 直定写端 = ``kernel/cw_screen_report/boss_briefing.py``。
SCREEN_BOSS_BRIEFING: str = '货币战争-BOSS简报'

#: 结算屏画面标识,动作后果声明 ``next_screen`` 用的值;与建档档名 currency_war_settlement.yml、sim 后端呈现屏同名。
SCREEN_SETTLE: str = '货币战争-结算'


#: 帧观察完整度三档(关键结构 2)。
FrameObsLevel = Literal['full', 'view', 'none']

#: 来源五分类字面量(observation/logic = 两态制本态,logic_rand =
#: 逻辑随机态扩展,carried/prior = obs 族来源子模)。
FieldSource = Literal['observation', 'logic', 'logic_rand', 'carried', 'prior']

#: sim 合成口统一 evidence 标记(sim 侧真值合成恒带)。
SIM_SYNTHESIZED: str = 'sim:synthesized'


# ============================================================ 渠道签名

#: 渠道族封闭集:obs = 画面 op 观察 / logic_action = 动作 op 逻辑计算 /
#: logic_hook = 流程 hook 驱动的逻辑计算(含节点推进派生规则);集外值报错。
#: carried/prior/synthesized 不是第四源,是 obs 族内的来源子模(由 mode 承载)。
CHANNEL_FAMILIES: tuple[str, ...] = ('obs', 'logic_action', 'logic_hook')

#: obs 族子模词表(mode):真读 / 失读沿用 / 开局先验 / sim 真值合成。
OBS_MODES: tuple[str, ...] = ('read', 'carried', 'prior', 'synthesized')

#: obs_event 事件词表封闭集:arbitrate=拒读/仲裁拒绝留存证据 / miss=失读留存证据 /
#: popup=弹窗类流程异常留存证据 / chain_diff=链基线 vs 现行差异证据行,零状态变更;集外值报错。
OBS_EVENT_EVENTS: tuple[str, ...] = ('arbitrate', 'miss', 'popup', 'chain_diff')

#: logic 两族子模:恒 compute(逻辑计算,无观察质量语义)。
LOGIC_MODES: tuple[str, ...] = ('compute',)


def _journal_emit(row: dict) -> None:
    """状态流水行外送(写入口共用;缺省关 + 局外拒写 + best-effort)。"""
    sink = _STATE_JOURNAL_SINK
    if sink is None:
        return
    try:
        if not _current_run_id_safe():
            return   # 局外写入拒绝:不写假行,诚实缺失
        sink(row)
    except Exception as e:  # noqa: BLE001  记录层 best-effort,不毒化写入链
        log.debug(f'[cw-gs] journal row skip: {e}')


def _validate_sig(sig: ChannelSig, allowed_families: tuple[str, ...]) -> None:
    """写入口的渠道族校验:family 不在 allowed_families 直接抛错。actor 仅作身份标注,不设白名单闸。"""
    if sig.family not in allowed_families:
        raise ValueError(
            f'渠道族 {sig.family!r} 不属本写入口合法族 {allowed_families}'
            f'(§3.2.4 硬约束 2 渠道封闭集)')


@dataclass(frozen=True)
class ChannelSig:
    """渠道签名:每次写入携带的「谁写的、从哪写的、质量如何」标注,随状态流水行落盘。
    - family = 渠道族(CHANNEL_FAMILIES 封闭集);actor = 写入者身份标注;group_id = 一次逻辑计算打包的组标识
    - screen = 画面标识(obs = 画面建档 screen_name / logic_hook = 关联画面 / logic_action = None);
    - mode = 渠道族子模(obs 族 OBS_MODES / logic 两族恒 compute);quality = 字段名→标记(真读/兜底可分);quality dict 勿就地变更(冻结只保引用位)。
    """

    family: str
    actor: str
    screen: str | None = None
    mode: str | None = None          # None = 按 family 取缺省(obs→read/logic→compute)
    quality: dict[str, str] = field(default_factory=dict)
    group_id: str | None = None

    def __post_init__(self) -> None:
        if self.family not in CHANNEL_FAMILIES:
            raise ValueError(
                f'渠道族 {self.family!r} 集外(封闭集 = {CHANNEL_FAMILIES};'
                f'§3.2.1 硬约束 2)')
        if self.mode is None:
            object.__setattr__(
                self, 'mode',
                'compute' if self.family in ('logic_action', 'logic_hook')
                else 'read')
        legal = (LOGIC_MODES if self.family in ('logic_action', 'logic_hook')
                 else OBS_MODES)
        if self.mode not in legal:
            raise ValueError(
                f'mode {self.mode!r} 不属渠道族 {self.family} 的合法子模 '
                f'{legal}(§3.2.1 mode 词表)')

    def to_json(self) -> dict:
        """行内 sig 形态(键序固定,同态同形)。
        ``actor`` 是行写出的那一刻取的来源名:MCP 这条路写的行带 ``@mcp`` 后缀(:func:`_actor_with_source_mark`),签名对象自己的 ``actor`` 字段不变;``group_id`` 里的名字不加后缀(它已经用 ``@`` 隔开序号)。
        """
        return {
            'family': self.family,
            'actor': _actor_with_source_mark(self.actor,
                                              _row_on_mcp_write_path()),
            'screen': self.screen,
            'mode': self.mode, 'quality': dict(self.quality),
            'group_id': self.group_id,
        }

#: Field 泛型的值类型参数;运行期不做 isinstance 校验,类型由写入端调用点保证。
_T = TypeVar('_T')


# ============================================================ 字段状态容器


@dataclass(frozen=True)
class Field(Generic[_T]):
    """一个字段:值 + 来源 + 可选源注记,只存正式值。
    - observation = 亲眼看到的;logic = 动作推算的预期效果(策略器立即可读,保持不翻 observation 直到下次观察覆盖);
    - logic_rand = 随机效果动作的采样快照(观察覆盖差异预期内,策略消费前必须重观察);
    - carried = 失读沿用上次好值,evidence 必带 ``carried:<来源帧>:from=<被沿用值的来源>``;prior = 历史遥测先验(开局 hp),仅限显式登记条目;frozen = 写入只能经 GameState API 换新帧,禁原地改旧帧后跨耗时段写回。
    """

    value: Any | None = None
    source: FieldSource = 'observation'
    evidence: str | None = None


def carried_value_origin(field: Field) -> str:
    """字段现值的真实来源:非 carried = 来源本身;carried = 证据串 ``from=`` 位
    (沿用链穿透——被沿用的一帧自己也是沿用,取它带的来源);解析不出 =
    'carried'(保守:按非观察来源处置)。"""
    if field.source != 'carried':
        return field.source
    ev = field.evidence or ''
    idx = ev.rfind(':from=')
    return ev[idx + len(':from='):] if idx >= 0 else 'carried'


# ============================================================ 单位与槽位


@dataclass(frozen=True)
class Unit:
    """一个单位(前台/后台通用):角色带星级、装备与左上角件。
    阵营与槽位都不存:阵营由 char_id 查角色注册表派生(唯一例外开拓者,前台=记忆/后台=欢愉,随排推导);
    位置 = 所在子表下标派生(deployed = front_slots/back_slots 下标,bench = slots 下标),跨域流动由动作载荷携带。
    """

    char_id: str
    star: int                       # 星级 1..3(合成上限;观察期快照)
    equips: list[str] = field(default_factory=list)
    # 实例号,发放刻由环境/策略发放链经 env_grant_uid_seq 计数器赋号;商店购入/观察重建恒 None。
    # 合成产物承继规则 = cw_gain_chain._merge_inherit_uid(素材已发号 uid 取最小,全未发号则 None)。
    # 实例粒度上场锁的匹配键,语义见 env_grant_deploy_locks 字段注释。
    uid: int | None = None
    # 卡片左上角那件装备的名字(骇客改件,不占卡片下面的 3 个装备位、不计入 equips);None = 没有。
    # 上场位的写端 = 穿戴上报(骇客改件)与对账续接;角色离开上场位时清空 → 备战席恒 None。
    corner_equip: str | None = None


def unit_worn_items(u: Any) -> list[str]:
    """角色身上全部装备名 = 卡片下面的装备位(``equips``) + 卡片左上角件(``corner_equip``),
    序 = equips 在前、左上角件在尾。鸭子类型读:缺 ``corner_equip`` 属性的旧形状对象当没有。"""
    corner = getattr(u, 'corner_equip', None)
    items = list(getattr(u, 'equips', None) or [])
    if corner:
        items.append(corner)
    return items


#: 后排物理格数上限,布局值域 {6..9} 的上界:平常 6,宝钻/召唤物最多 9;
#: 观察写端槽位合法性硬边界,超此 = 读链漂移,丢弃并留存证据。
DEPLOYED_BACK_CAPACITY_MAX: int = 9


@dataclass(frozen=True)
class DeployedView:
    """上阵统一槽位视图:front_slots[i] = 前排物理槽 i+1(定长 4,0 基下标);back_slots[j] = 后排物理槽 j+1
    (动态容量 6-9,随布局扩容);空槽 = None 显式。一次写 = 一次完整语义变更(单字段整值替换,frozen 帧替换)。
    """

    front_slots: list[Unit | None] = field(default_factory=list)
    back_slots: list[Unit | None] = field(default_factory=list)


def deployed_view_of_hits(front_hits: list, back_hits: list,
                          back_capacity: int | None = None, *,
                          unknown_front: Iterable[int] = (),
                          unknown_back: Iterable[int] = ()) -> DeployedView:
    """观察读链命中 → 上阵视图。
    - hits 元素 = (排内 1 基槽号, Unit)(Unit 本体无槽位信息位,位置只在读链局部存在);
    - back_capacity = 后排读到的槽位数,缺省按 6 基线,合法命中(≤ 布局上界 9)可越给定提示扩容;槽位越界命中丢弃并 log;
    - unknown_front / unknown_back = 上场未知格的排内 1 基槽号(取值时机 = 调用方本帧确认门的结论),这些槽位放 :func:`unknown_unit`;
      槽位越界的号丢弃并 log,同命中越界。
    """
    front: list[Unit | None] = [None] * DEPLOYED_FRONT_CAPACITY_DEFAULT
    for s, u in (front_hits or []):
        if 1 <= int(s) <= DEPLOYED_FRONT_CAPACITY_DEFAULT:
            front[int(s) - 1] = u
        else:
            log.warning('[cw!][identity] 上阵读链前排槽位越界丢弃:'
                        'slot=%s char=%s(SIFT/星级读链漂移信号)',
                        s, getattr(u, 'char_id', ''))
    for s in (unknown_front or ()):
        if 1 <= int(s) <= DEPLOYED_FRONT_CAPACITY_DEFAULT:
            front[int(s) - 1] = unknown_unit()
        else:
            log.warning('[cw!][identity] 上阵读链前排未知格槽位越界丢弃:'
                        'slot=%s(>前排 4 格,读链漂移信号)', s)
    cap = max(int(back_capacity or 0), 6)
    back: list[Unit | None] = [None] * cap
    for s, u in (back_hits or []):
        _s = int(s)
        if 1 <= _s <= DEPLOYED_BACK_CAPACITY_MAX:
            while len(back) < _s:
                back.append(None)   # 合法命中越提示容量 → 扩容落位
            back[_s - 1] = u
        else:
            log.warning('[cw!][identity] 上阵读链后排槽位越界丢弃:'
                        'slot=%s char=%s(>布局上界 9,读链漂移信号)',
                        s, getattr(u, 'char_id', ''))
    for s in (unknown_back or ()):
        _s = int(s)
        if 1 <= _s <= DEPLOYED_BACK_CAPACITY_MAX:
            while len(back) < _s:
                back.append(None)   # 同命中:合法槽位越提示容量 → 扩容落位
            back[_s - 1] = unknown_unit()
        else:
            log.warning('[cw!][identity] 上阵读链后排未知格槽位越界丢弃:'
                        'slot=%s(>布局上界 9,读链漂移信号)', s)
    return DeployedView(front_slots=front, back_slots=back)


def deployed_view_sequential(front_units, back_units,
                             back_capacity: int | None = None) -> DeployedView:
    """紧缩单位序 → 上阵视图(顺延落位:第 k 个单位落槽 k)。
    前排恒 4 容量;后排容量 = 给定值或 max(单位数, 6)。"""
    front: list[Unit | None] = list(front_units or [])
    while len(front) < DEPLOYED_FRONT_CAPACITY_DEFAULT:
        front.append(None)
    cap = int(back_capacity or 0) or max(len(list(back_units or [])), 6)
    back: list[Unit | None] = list(back_units or [])
    while len(back) < cap:
        back.append(None)
    return DeployedView(front_slots=front, back_slots=back)


def deployed_rows_of_view(view: DeployedView | None,
                          ) -> tuple[list[Unit], list[Unit]]:
    """上阵视图 → 紧缩单位行(前排在前;空槽跳过)。"""
    if view is None:
        return [], []
    return ([u for u in (view.front_slots or []) if u is not None],
            [u for u in (view.back_slots or []) if u is not None])


def deployed_indexed_of_view(view: DeployedView | None,
                             ) -> list[Unit | None]:
    """上阵视图 → 定长 10 下标工作表(合成仿真/满栏买计数的工作副本坐标系)。
    下标 0-3 = 前排槽 1-4;4-9 = 后排槽 1-6(后排 7-9 扩展格超出动作坐标系表示域,截断丢弃)。"""
    view = view if view is not None else DeployedView()
    back = list(view.back_slots or [])[:DEPLOYED_BACK_CAPACITY_DEFAULT]
    while len(back) < DEPLOYED_BACK_CAPACITY_DEFAULT:
        back.append(None)
    return list(view.front_slots or []) + back


def deployed_view_of_indexed(dep: list[Unit | None] | None,
                             orig: DeployedView | None = None,
                             ) -> DeployedView:
    """定长 10 下标工作表 → 上阵视图(deployed_indexed_of_view 的逆桥)。
    后排容量继承 orig(工作表不覆盖容量——容量变化只经观察/布局改写),orig 缺席按 6。
    工作表触不到的后排 7-9 扩展格原样保留 orig 值。"""
    dep = list(dep or [])
    orig = orig if orig is not None else DeployedView()
    front = [dep[i] if i < len(dep) else None
             for i in range(DEPLOYED_FRONT_CAPACITY_DEFAULT)]
    back_len = max(len(orig.back_slots or []),
                   DEPLOYED_BACK_CAPACITY_DEFAULT)
    back = [dep[DEPLOYED_FRONT_CAPACITY_DEFAULT + j]
            if DEPLOYED_FRONT_CAPACITY_DEFAULT + j < len(dep)
            else None
            for j in range(DEPLOYED_BACK_CAPACITY_DEFAULT)]
    _orig_back = list(orig.back_slots or [])
    while len(_orig_back) < len(back):
        _orig_back.append(None)
    for j in range(DEPLOYED_BACK_CAPACITY_DEFAULT, back_len):
        back.append(_orig_back[j])
    return DeployedView(front_slots=front, back_slots=back)


@dataclass(frozen=True)
class BenchSlot:
    """备战席一槽:六种内容之一(unit/supply_box/tome/bookcard/unknown/empty)。
    占席 = slot_occupies:unit/supply_box/tome/bookcard/unknown 占 1 槽,empty 不占(晶矿不占席,它是点击目标不是席位居民);
    sim 合成帧「箱不占席」是 sim 内部约定,本记录模型按实机真值。
    bookcard = 书册卡细分(成员 = 专家邀请函 + 5费聘用书):开卡动作按 kind 分派,误当开箱处理必败。
    unknown = 有东西但认不出:占位、不算角色、不可操作。
    """

    kind: Literal['unit', 'supply_box', 'tome', 'bookcard', 'unknown', 'empty'] = 'empty'
    unit: Unit | None = None        # kind='unit' 时有效
    # 道具类 kind 必带钉名道具名;一致性权威 = cw_investments.BENCH_ITEM_KINDS,授予通道
    # 道具类槽一律 item=<名> 且 kind == BENCH_ITEM_KINDS[item];unit/unknown/empty 恒 None,旧档缺键容 None。
    # tome=星徽秘典按「席位内容物」建模即占席(待实机证实,证伪时改归不占席域)。
    item: str | None = None


def unknown_unit() -> Unit:
    """上场未知格:这一格看得出有东西、认不出是谁。char_id 空是唯一的判据;
    star 填 1 只因为字段是整数、读它的代码按 1..3 处理,不表示读到了星级。
    规则出处 game-state.md「读不到就不写」的例外(格子的身份)。"""
    return Unit(char_id='', star=1)


def unit_is_unknown(u: Unit | None) -> bool:
    """上场一格是不是未知格。全仓判未知只走它,不直接比空字符串。"""
    return u is not None and u.char_id == ''


def bench_slot_is_unknown(s: BenchSlot) -> bool:
    """备战席一格是不是未知格(有东西但认不出;占位、不算角色、不可操作)。"""
    return s.kind == 'unknown'


@dataclass(frozen=True)
class BenchView:
    """备战席统一槽位视图 = 槽位表 + 容量(capacity 随效果改写,默认恒 9;唯一临时改写 = 节省工位时限效果)。
    slots[i] = 物理槽 i+1(0 基列表下标 ↔ 1 基屏幕槽位)。
    席空数/席满判定 = 派生计算(bench_free_slots/bench_is_full),不入 schema。
    """

    slots: list[BenchSlot] = field(default_factory=list)
    capacity: int = BENCH_CAPACITY_DEFAULT


@dataclass(frozen=True)
class OreSight:
    """晶矿观察面:数量/颜色——交互机会信号,不占席。
    colors = 画面读取到的颜色标签元组;count None = 未读到。
    """

    count: int | None = None
    colors: tuple[str, ...] = ()
    # [索引定义] 点击目标载荷,每项 = (color, x, y, r) 平铺元组;晶矿无槽号,像素坐标必须随识别进状态容器,
    # 点击列由 ``ore_click_targets_of`` 还原消费。取值时机 = 备战入口 heavy 每帧实读覆盖;
    # 写入端 = CwScreenPrep 观察写端。
    points: tuple[tuple[str, int, int, int], ...] = ()


# ============================================================ 节点与画面载荷


@dataclass(frozen=True)
class NodeKey:
    """当前节点坐标系(跨位面 round 重启,plane 必在键内)。"""

    plane: int = 1
    # [索引定义] round_num = 位面内轮次,1 基(跨位面重启,与 plane 组成
    # 复合键);取值时机 = 备战帧节点条现读(权威写端)。
    round_num: int = 1
    kind: str = 'prep'              # battle/encounter/supply/reward/boss/prep/…


@dataclass(frozen=True)
class ShopCard:
    """商店一张牌。
    升星预览不入存储——派生计算函数自算;牌位点击坐标不入存储——入存储的是槽号(见 slot 字段),
    执行侧按槽号从 screen_info「商店牌-N」区域现取坐标。
    """

    name: str = ''
    faction: str = ''
    cost: int = 0
    star: int = 1
    # 信源位,原值透传不折叠:badge=费用徽章直读 / roster=注册表查表(sim/replay 构造缺省) /
    # roster_fallback=徽章失读退查表;消费侧禁把 roster_fallback 并进 roster,失读分级要保住。
    cost_source: str = 'badge'
    # [索引定义] 物理槽位 = 商店牌行 1-5(左→右,screen_info「商店牌-N」序号,1 基);
    # 取值时机 = 进店观察帧快照(写入端 = read_shop_cards);0 = 未知(sim/replay 构造缺省)。
    # 紧凑下标 ≠ 物理槽位:游戏买入后牌行打洞不压缩,按下标取槽坐标会落空槽框。
    slot: int = 0
    # 试用形态标记(与帧版 cw_vocab.ShopCard.trial 同语义,映射透传):
    # 牌面红「试用」标签命中 = True;写入端 = 读链 read_shop_cards。
    trial: bool = False
    # 卡类:'character'=角色卡(缺省)/'aha_equip'=阿哈装备卡/'aha_special'=特殊效果卡;
    # shop_payload_content_cards 按本字段滤非角色卡。
    card_type: str = 'character'


@dataclass(frozen=True)
class ShopSlot:
    """商店一槽:三态之一(定长五槽的元素)。
    kind='content' 时 card 有效;empty = 识别确证无内容;unknown = 应为内容但识别失败,决策一律跳过。
    物理槽位 = 数组下标 + 1(1 基,= screen_info「商店牌-N」序号);无 slot 字段,数组下标即槽位。
    """

    kind: Literal['content', 'empty', 'unknown'] = 'empty'
    card: ShopCard | None = None   # kind='content' 时有效


@dataclass(frozen=True)
class ShopPayload:
    """商店开态附加:五张牌与概率条。非当前画面 = None(例外)。"""

    #: 定长 5,下标 0-4 ↔ 物理槽 1-5;买光 = [empty×5](合法真值,≠ None 离屏);unknown 槽决策一律跳过。
    cards: list[ShopSlot] = field(default_factory=list)
    refresh_probs: dict[int, float] = field(default_factory=dict)  # 费用档→概率(契约)
    # [索引定义] 牌行点击坐标,坐标系 = 数组下标 + 1 = 物理槽(1-5,与 ShopSlot 槽位同格,BuyCard 词表 slot 直接作键零换算);
    # 取值时机 = 进店观察期快照,动作执行期恒稳,写入端 = 入口观察上报;
    # None = 未观察(上报接入未落地;sim 无画面识别恒 None),上报后定长 5(与 cards 定长对齐)。
    card_points: tuple[tuple[int, int], ...] | None = None


def shop_payload_content_cards(payload: ShopPayload | None) -> list:
    """ShopPayload → 内容牌紧缩视图:content 槽的 card 列表,序 = 槽序,empty/unknown 跳过。
    列表下标 = content 序(≠ 物理槽)。
    只含角色卡:非角色卡(card_type≠'character':'aha_equip'/'aha_special')不入——入列会被当角色卡误决。
    """
    if payload is None:
        return []
    return [s.card for s in payload.cards
            if s.kind == 'content' and s.card is not None
            and getattr(s.card, 'card_type', 'character') == 'character']


# —— 选项类宿主 = cw_events(反向 import 循环禁,TYPE_CHECKING 承载见文件头)——


@dataclass(frozen=True)
class EncounterPayload:
    """遭遇屏附加:分支选项,options 元素 = EncounterOption。"""

    options: list[EncounterOption] = field(default_factory=list)


@dataclass(frozen=True)
class SupplyPayload:
    """补给屏附加:列数动态——通常 4 选 1,效果改写 3-5,勿写死。
    options 元素 = SupplyOption:一列 = 卡(角色/武装箱/未知)+ 附加装备组;
    卡类型三分类见 cw_events.SupplyOption.kind docstring。"""

    options: list[SupplyOption] = field(default_factory=list)


@dataclass(frozen=True)
class ExpertInvitePayload:
    """专家邀请函弹窗附加:选卡决策双输入载体(kernel ``choose_expert_index`` 的两参打包)。
    [索引定义] card_bonds = 四卡区羁绊解析,坐标系 = 画面「卡-1..卡-4」物理区序(0 基下标即判据返回的卡下标,恒稳);
    取值时机 = 弹窗帧 OCR 解析期快照,写入端 = CwScreenExpertInvite。
    board = 弹窗帧时点的上阵阵容羁绊计数(与 GameState.board 同一个量的一次快照);空表 = 判据侧落现金为王兜底。"""
    card_bonds: list[str | None] = field(default_factory=list)
    board: dict[str, int] = field(default_factory=dict)
    # [索引定义] card_points = 四卡区点击坐标,0 基下标与 card_bonds 同一卡下标坐标系(选卡词表 param.idx 同序);
    # 取值时机 = 弹窗帧观察期快照(area 中心解析),动作执行期恒稳。
    # cash_point = idx=-1(现金为王)独立坐标,不进列表防 -1 负下标歧义;二者 sim 恒 None,上报未接入前亦恒 None。
    card_points: list[tuple[int, int]] | None = None
    cash_point: tuple[int, int] | None = None


#: 候选名单里「这一格认不出」的标记值。裸名单域(元素只是名字字符串的候选名单)用它占住那一格;
#: 名单里的名字都是游戏内的名字,没有这个纯英文小写词,不会撞。
CANDIDATE_UNKNOWN: str = 'unknown'


def candidate_is_unknown(name: object) -> bool:
    """候选名单的一格是不是认不出(裸名单域的元素)。全仓判认不出只走它,不直接比标记值。"""
    return isinstance(name, str) and name == CANDIDATE_UNKNOWN


def candidate_unknown_slots(payload: object) -> tuple[int, ...]:
    """候选名单载荷里认不出的格位。
    [索引定义] 元素 = 1 基卡位(载荷列表下标 + 1,与选卡动作参数 ``slot`` 同基),升序;
    取值时机 = 调用那一刻现读对局状态。判法按载荷形状分:裸名单看元素标记;商店牌看
    ``ShopSlot.kind``;开拓商店看条目的 ``kind`` 键;专家邀请函看羁绊是不是 ``None``。
    离屏(``None``)和不认识的形状 = 空元组。"""
    if payload is None:
        return ()
    if isinstance(payload, ShopPayload):
        return tuple(i for i, s in enumerate(payload.cards, 1)
                     if s.kind == 'unknown')
    if isinstance(payload, ExpertInvitePayload):
        return tuple(i for i, bond in enumerate(payload.card_bonds, 1)
                     if bond is None)
    if isinstance(payload, (list, tuple)):
        return tuple(
            i for i, item in enumerate(payload, 1)
            if candidate_is_unknown(item)
            or (isinstance(item, dict) and item.get('kind') == 'unknown'))
    return ()


def candidate_default_reject_on() -> bool:
    """候选格认不出的默认拒绝(动作 op 构造期那一道)现在生不生效:只在手动局生效。
    一条龙打的局不设这道闸,动作 op 的行为照旧。读不到对局容器时按自动局算 = 不拦。"""
    return match_is_manual()


def candidate_replaced_known(previous: list[str] | None, current: list[str],
                             *, by_slot: bool) -> bool:
    """这一帧的认不出有没有盖掉上一帧已知的名字(留证的判据,纯函数)。
    ``previous`` = 写之前的名单;``current`` = 这一帧写进去的名单,认不出的格是标记。
    by_slot=True(卡位固定的画面):同一格上一帧已知、这一帧认不出。
    by_slot=False(自由排布,格号按读到的顺序数,不能按格号比):上一帧的已知名字里有不在这一帧
    已知名字里的,而这一帧又有认不出的格。"""
    if previous is None or not current:
        return False
    unknown_now = [candidate_is_unknown(n) for n in current]
    if not any(unknown_now):
        return False
    if by_slot:
        return any(unknown_now[s - 1] and 1 <= s <= len(previous)
                   and not candidate_is_unknown(previous[s - 1])
                   for s in range(1, len(current) + 1))
    known_prev = {n for n in previous if not candidate_is_unknown(n)}
    known_now = {n for n, u in zip(current, unknown_now, strict=True) if not u}
    return bool(known_prev - known_now)


def supply_unreadable_slots(payload: object) -> tuple[int, ...]:
    """补给名单里什么内容都没读出来的格位(补给动作 op 构造期默认拒绝的判法)。
    [索引定义] 元素 = 1 基列号(补给列物理槽位,载荷列表下标 + 1),升序;
    取值时机 = 调用那一刻现读对局状态。
    一列要三条同时成立才算:卡名行没认出类型(``kind`` 是 ``'unknown'``)、没有角色名、
    一条装备文字都没有。补给不归 :func:`candidate_unknown_slots` 判:它的 ``kind`` 是
    ``'unknown'`` 只说明卡名那一行分不出类型,装备名可能都读得出;
    武装箱组合卡没有角色名是规则值,它的类型是 ``'supply_box'``,也不算。"""
    supply = payload.options if isinstance(payload, SupplyPayload) else None
    if not supply:
        return ()
    return tuple(i for i, o in enumerate(supply, 1)
                 if o.kind == 'unknown' and not o.char
                 and not o.equip and not o.extra_equips)


@dataclass(frozen=True)
class Settlement:
    """结算屏真值组:战斗后覆盖更新的数据源。伤害不入本结构。
    金仅胜局有值(败局结算屏无收入面板);等级/经验仅胜局结算页可读。
    """

    hp_after: int | None = None
    streak_after: int | None = None                 # 带符号
    killed: bool | None = None
    progress_delta: int | None = None
    gold: int | None = None                         # 仅胜局
    level: int | None = None                        # 仅胜局结算页可读
    xp: int | None = None


# ============================================================ 局终域

#: 终局类型词表封闭集(局终收束一行;词表 = win/loss/stopped,
#: 非完结/无收束行 = abnormal)。
FINAL_WIN: str = 'win'
FINAL_LOSS: str = 'loss'
FINAL_STOPPED: str = 'stopped'
FINAL_ABNORMAL: str = 'abnormal'
MATCH_FINAL_TYPES: tuple[str, ...] = (
    FINAL_WIN, FINAL_LOSS, FINAL_STOPPED, FINAL_ABNORMAL)

#: 局终域字段名(行寻址键;判定面/装配器/判读读面同引此常量,禁散落字面量)。
MATCH_FINAL_FIELD: str = 'match_final'


def _resolve_code_commit() -> str:
    """主仓 git 短哈希(版本戳取值,模块导入时点解析一次)。
    非 git 环境/命令失败 = 返 ''。仓库根按本模块位置向上定位(以 pyproject.toml 为基准),不用 cwd(server/GUI 工作目录不可信)。
    """
    module_path = Path(__file__).resolve()
    repo = next((c for c in module_path.parents
                 if (c / 'pyproject.toml').is_file()), module_path.parents[4])
    try:
        r = subprocess.run(['git', 'rev-parse', '--short', 'HEAD'],
                           cwd=str(repo), capture_output=True, text=True,
                           timeout=5)
        if r.returncode == 0:
            return str(r.stdout).strip()
    except Exception:   # noqa: BLE001  版本戳观测 best-effort
        pass
    return ''


def _normalize_stamp_value(o: Any) -> Any:
    """递归规范化为可稳定 JSON 化的结构:dataclass 转 dict(asdict 不递归集合内成员,此处补),
    dict 键 str 化并按键排序;set 先试原生排序、不可比退 JSON 串序;list/tuple 转 list。"""
    if dataclasses.is_dataclass(o) and not isinstance(o, type):
        return _normalize_stamp_value(dataclasses.asdict(o))
    if isinstance(o, dict):
        return {str(k): _normalize_stamp_value(v) for k, v in sorted(
            ((str(k), v) for k, v in o.items()), key=lambda kv: kv[0])}
    if isinstance(o, (set, frozenset)):
        elems = [_normalize_stamp_value(x) for x in o]
        try:
            return sorted(elems)
        except TypeError:
            return sorted(elems, key=lambda x: json.dumps(
                x, sort_keys=True, ensure_ascii=False, default=repr))
    if isinstance(o, (list, tuple)):
        return [_normalize_stamp_value(x) for x in o]
    return o


def _resolve_registry_fingerprint() -> str:
    """决策注册表内容指纹(sha256 前 12 位;注册表值变更即变)。
    追注册表现值不追 git 历史,工作区未提交改动也反映在指纹里。
    终 dumps 挂 default=repr 兜底(指纹炸 = 终局行整行丢失)。
    """
    payload = json.dumps(
        _normalize_stamp_value(dataclasses.asdict(DEFAULT_REGISTRY)),
        sort_keys=True, ensure_ascii=False, default=repr)
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()[:12]


#: 写入时点版本戳(code commit + 注册表指纹),由 ``write_match_final`` 落账时填充。
#: 模块级常量 = 进程导入时解析一次,同进程各局戳一致。
#: 取值口径同 telemetry/version_stamp,因禁止 kernel→telemetry import 就地复刻。
_CODE_COMMIT: str = _resolve_code_commit()
_REGISTRY_FINGERPRINT: str = _resolve_registry_fingerprint()


@dataclass(frozen=True)
class MatchFinal:
    """局终域行载荷:一段一行;恢复局跨段 = 多行,game 级聚合取段序末行。
    - final_type = MATCH_FINAL_TYPES 封闭集;abnormal = 异常终局段内补写(backfilled = True,行注记 recovered 区分真伪);
    - at_version = 本行自身版本 id(与行头 ``v`` 恒等);code_commit/registry_fingerprint = 写入时点版本戳;
    - 终局快照七读数(level/hp/gold/streak/plane/round_num/node_kind)= 写入时点各域现值直读;duration_s = 段级对局时长,跨段总时长由判读侧按段序聚合。
    """

    final_type: str
    at_version: int
    code_commit: str = ''
    registry_fingerprint: str = ''
    plane: int | None = None
    round_num: int | None = None
    node_kind: str | None = None
    level: int | None = None
    hp: int | None = None
    gold: int | None = None
    streak: int | None = None
    duration_s: float | None = None
    backfilled: bool = False
    cw4_counters: dict[str, int] | None = None
    # 策略行为观测计数的局终聚合:取值 = 收束时点自策略 state(mandate_v1 StrategyState.cw4_counters)
    # 现读,落载荷时浅拷贝一份(后写不串)。None = 无策略载体/历史段补写无源;空 dict = 局内真实零计数,两型可辨;
    # 旧档案局终行缺本键 = 旧格式数据,按缺键读。


# ============================================================ 缺陷台账插入位置

#: 缺陷行缓冲(进程内,供装配点取走/测试断言);容量截断防长局堆积。
_DEFECT_BUFFER: list[dict] = []
_DEFECT_BUFFER_CAP: int = 200
#: 逐行外送钩子,缺省关(只缓冲不外送),生产装配点接遥测。
_DEFECT_SINK: Callable[[dict], None] | None = None


def set_defect_sink(fn: Callable[[dict], None] | None) -> None:
    """注入缺陷台账外送钩子(None = 关,缺省态;注入槽模式)。"""
    global _DEFECT_SINK
    _DEFECT_SINK = fn


def consume_defect_sink() -> list[dict]:
    """取走并清空缺陷行缓冲(装配点消费口;防跨局残留)。"""
    rows = list(_DEFECT_BUFFER)
    _DEFECT_BUFFER.clear()
    return rows


#: 观察覆盖 logic 失配的抑制前缀:evidence 命中的失配缺陷不落 buffer 不告警——
#: sim 链自身对账差异归 sim 质量面不进生产台账('sim:engine' = sim 状态副本写入覆盖逻辑直写,
#: 是 sim 建模结构形态非推算 bug;'sim:synthesized' 同性质);实机链零 sim 写点,零触达。
_MISMATCH_SUPPRESS_PREFIXES: tuple[str, ...] = ('sim:engine', SIM_SYNTHESIZED)


def _rows_unit_key(u: Any) -> tuple[str, int, tuple[str, ...], str | None]:
    """行写端单位多重集键(纯重排吸收用):键 = (char_id, star, 装备集排序元组, 左上角件)。
    槽位号/行内顺序不在键内(键相等 = 同单位多重集);装备集与左上角件入键 = 穿戴变化不算纯重排,走真失配分流。"""
    return (str(getattr(u, 'char_id', '') or ''),
            int(getattr(u, 'star', 1) or 1),
            tuple(sorted(str(e) for e in (getattr(u, 'equips', None) or []))),
            getattr(u, 'corner_equip', None))


def _unknown_slot_anchors(field_name: str, view: Any) -> list[tuple[str, int]]:
    """备战席 / 上阵视图里未知格的位置(别的字段、类型不对或没有未知格 = 空表)。
    [索引定义] 元素 = (域, 槽号),域取 'bench' / 'front' / 'back',槽号 = 该域 1 基物理槽号(= 表下标 + 1)。"""
    if field_name == 'bench' and isinstance(view, BenchView):
        return [('bench', i + 1) for i, s in enumerate(view.slots)
                if bench_slot_is_unknown(s)]
    if field_name == 'deployed' and isinstance(view, DeployedView):
        return [(row, i + 1)
                for row, sub in (('front', view.front_slots),
                                 ('back', view.back_slots))
                for i, u in enumerate(sub or []) if unit_is_unknown(u)]
    return []


def _unreachable_unknown_anchors(field_name: str, logic: Any,
                                 observed: Any) -> list[tuple[str, int]]:
    """观察视图里推算值够不着的未知格:槽号大于推算值那一排的长度(后排扩档那一帧新多出来的槽位)。
    [索引定义] 元素同 :func:`_unknown_slot_anchors`:(域, 该域 1 基物理槽号)。"""
    if field_name == 'bench' and isinstance(logic, BenchView) \
            and isinstance(observed, BenchView):
        return [a for a in _unknown_slot_anchors(field_name, observed)
                if a[1] > len(logic.slots)]
    if field_name == 'deployed' and isinstance(logic, DeployedView) \
            and isinstance(observed, DeployedView):
        return [a for a in _unknown_slot_anchors(field_name, observed)
                if a[1] > len((logic.front_slots if a[0] == 'front'
                               else logic.back_slots) or [])]
    return []


def _fill_unknown_slots(field_name: str, logic: Any, observed: Any) -> Any:
    """观察视图里的未知格换成推算值同一格的内容:只给失配比对用的副本,不写回;
    推算值类型不对或够不着的格子原样留着。"""
    if field_name == 'bench' and isinstance(logic, BenchView) \
            and isinstance(observed, BenchView):
        return BenchView(
            slots=[logic.slots[i] if (bench_slot_is_unknown(s)
                                      and i < len(logic.slots)) else s
                   for i, s in enumerate(observed.slots)],
            capacity=observed.capacity)
    if field_name == 'deployed' and isinstance(logic, DeployedView) \
            and isinstance(observed, DeployedView):
        def _row(logic_sub, obs_sub):
            return [logic_sub[i] if (unit_is_unknown(u)
                                     and i < len(logic_sub or [])) else u
                    for i, u in enumerate(obs_sub or [])]

        return DeployedView(
            front_slots=_row(logic.front_slots, observed.front_slots),
            back_slots=_row(logic.back_slots, observed.back_slots))
    return observed


def _slot_brief(slot: Any) -> str:
    """一格的简写(逐格差异日志用):空 / 未知 / 名字★星级;备战席物品写件名。"""
    if slot is None or (isinstance(slot, BenchSlot) and slot.kind == 'empty'):
        return '空'
    if isinstance(slot, BenchSlot):
        if bench_slot_is_unknown(slot):
            return '未知'
        if slot.unit is None:
            return str(slot.item or slot.kind)
        slot = slot.unit
    return '未知' if unit_is_unknown(slot) else f'{slot.char_id}★{slot.star}'


def _slot_diff_text(field_name: str, logic: Any, observed: Any) -> str:
    """两个席位视图逐格不同的位置,形如「前排2: 未知→刃★1;后排1: 姬子★1→空」。
    [索引定义] 位置里的数字 = 该域 1 基物理槽号(备战席 / 前排 / 后排)。"""
    if field_name == 'bench':
        rows = (('备战席', getattr(logic, 'slots', None),
                 getattr(observed, 'slots', None)),)
    else:
        rows = (('前排', getattr(logic, 'front_slots', None),
                 getattr(observed, 'front_slots', None)),
                ('后排', getattr(logic, 'back_slots', None),
                 getattr(observed, 'back_slots', None)))
    out: list[str] = []
    for name, logic_sub, obs_sub in rows:
        for i in range(max(len(logic_sub or []), len(obs_sub or []))):
            a = (logic_sub or [])[i] if i < len(logic_sub or []) else None
            b = (obs_sub or [])[i] if i < len(obs_sub or []) else None
            if a != b:
                out.append(f'{name}{i + 1}: {_slot_brief(a)}→{_slot_brief(b)}')
    return ';'.join(out) or '无'


def _route_logic_mismatch(*, field_name: str, expected: Any, actual: Any,
                          observed_evidence: str | None,
                          logic_evidence: str | None,
                          sig: ChannelSig) -> None:
    """观察覆盖 logic 失配三分流路由(observe() 失配比对处接入),按序判定命中即停:
    1. 豁免命中(EXEMPT_REGISTRY)→ 落 exempt_mismatch 台账行,无告警无停机;2. sim 证据前缀命中 → 不落生产台账直接返回;
    3. 真失配 → 缺陷行 + 告警 + 失配告警钩子;MCP 路径上的真失配只告警不停机(判定在 _emit_defect)。"""
    entry = lookup_mismatch_exempt(sig.screen, field_name, logic_evidence)
    if entry is not None:
        _emit_defect(field_name=field_name, expected=expected, actual=actual,
                     evidence=observed_evidence, sig=sig,
                     logic_evidence=logic_evidence, kind='exempt_mismatch')
        return
    if observed_evidence is not None and any(
            observed_evidence.startswith(p)
            for p in _MISMATCH_SUPPRESS_PREFIXES):
        return
    _emit_defect(field_name=field_name, expected=expected, actual=actual,
                 evidence=observed_evidence, sig=sig,
                 logic_evidence=logic_evidence)


def _multiset_note(expected: Any, actual: Any) -> str:
    """名单多重集判别注记(观察覆盖 logic 失配告警尾注,equips 名单行专用):
    Counter 相等 = 内容相同仅序差(纯重排,吸收器辖区);不等 = 一行给出多出/缺清单
    (多出 = 实读有预期无,缺 = 预期有实读无)。非 list 值返回空串。"""
    if not isinstance(expected, list) or not isinstance(actual, list):
        return ''
    extra = Counter(actual) - Counter(expected)
    missing = Counter(expected) - Counter(actual)
    if not extra and not missing:
        return '多重集=相等(仅序差)'
    return (f'多重集=不等(多出:{sorted(extra.elements())}'
            f' 缺:{sorted(missing.elements())})')


def _emit_defect(*, field_name: str, expected: Any, actual: Any,
                 evidence: str | None,
                 sig: ChannelSig,
                 logic_evidence: str | None = None,
                 kind: str = 'observe_vs_logic_mismatch') -> None:
    """缺陷台账行发出口(观察覆盖 logic 失配 = 推算 bug,留存证据;best-effort,钩子异常不阻塞观察主链)。
    行形状:kind/field/expected/actual/observed_evidence/ts/screen/actor/group_id/logic_evidence。
    真失配行落盘后触发失配告警钩子(行落盘先于钩子);MCP 路径上真失配 kind 改 mcp_mismatch,只告警不停机。"""
    on_mcp_path = _row_on_mcp_write_path()
    if kind == 'observe_vs_logic_mismatch' and on_mcp_path:
        kind = 'mcp_mismatch'
    # 发出口兜底:吸收族落台账行不经 _route_logic_mismatch 路由层,防绕行。
    # 豁免行不抑制:sim 证据+豁免条目同击时路由层已裁定豁免先落行,再抑制会翻转该裁定。
    if kind != 'exempt_mismatch' and evidence is not None and any(
            evidence.startswith(p)
            for p in _MISMATCH_SUPPRESS_PREFIXES):
        return
    row: dict = {'kind': kind, 'field': field_name,
                 'expected': expected, 'actual': actual,
                 'observed_evidence': evidence,
                 'ts': datetime.now().isoformat(timespec='seconds'),
                 'screen': sig.screen,
                 'actor': _actor_with_source_mark(sig.actor, on_mcp_path),
                 'group_id': sig.group_id, 'logic_evidence': logic_evidence}
    _DEFECT_BUFFER.append(row)
    if len(_DEFECT_BUFFER) > _DEFECT_BUFFER_CAP:
        del _DEFECT_BUFFER[:len(_DEFECT_BUFFER) - _DEFECT_BUFFER_CAP]
    if _DEFECT_SINK is not None:
        try:
            _DEFECT_SINK(dict(row))
        except Exception as e:  # noqa: BLE001  留存证据 best-effort
            log.debug(f'[cw-gs] defect sink skip: {e}')
    note = _multiset_note(expected, actual) if field_name == 'equips' else ''
    if kind == 'mcp_mismatch':
        log.warning(f'[cw!][mcp] 观察覆盖 logic 失配:{field_name} '
                    f'预期[{expected}] 实读[{actual}]'
                    f'{" " + note if note else ""}(MCP 路径:只告警不停机)')
        return
    if kind != 'observe_vs_logic_mismatch':
        return   # 豁免等非真失配行:留存证据即止,无告警无停机
    log.warning(f'[cw!][gs] 观察覆盖 logic 失配:{field_name} '
                f'预期[{expected}] 实读[{actual}]'
                f'{" " + note if note else ""}(§2.3 观察赢)')
    fire_reconcile_andon(dict(row))


# ============================================================ 状态流水 sink

#: 状态流水外送钩子(进程内单槽,行落盘的在场门)。缺省 None = 无落盘实例(测试/工具),
#: 此时 Field 写入照常、仅行不外送。槽契约:接收一行完整行 dict,自担序列化/缓冲/落盘;
#: 落盘实现 = kernel/cw_state_journal。
_STATE_JOURNAL_SINK: Callable[[dict], None] | None = None

#: run 归属供给槽:kernel 禁依 telemetry(依赖倒置),run_id 读取函数
#: 由生产装配点经 decision_assembly.install_match_telemetry 注入。
_RUN_ID_PROVIDER: Callable[[], str] | None = None


def set_state_journal_sink(fn: Callable[[dict], None] | None) -> None:
    """接通/复位状态流水外送钩子(None = 无落盘实例,缺省态)。
    本槽不是行为开关:sink 缺席 = 行不落盘,Field 写入与版本分配照常。"""
    global _STATE_JOURNAL_SINK
    _STATE_JOURNAL_SINK = fn


def set_run_id_provider(fn: Callable[[], str] | None) -> None:
    """注入 run 归属读取函数(None = 关;缺省态 = 视为局外全拒写——不写假行)。"""
    global _RUN_ID_PROVIDER
    _RUN_ID_PROVIDER = fn


def _current_run_id_safe() -> str:
    """run 归属现读(经供给槽;槽缺席/读取失败 = 视为局外,拒写假行)。"""
    if _RUN_ID_PROVIDER is None:
        return ''
    try:
        return str(_RUN_ID_PROVIDER() or '')
    except Exception:   # noqa: BLE001  归属读取失败 = 视为局外(拒写假行)
        return ''


def current_run_id_safe() -> str:
    """run 归属现读公开口:跨模块取 run_id 的唯一读口,别另写第二份实现。"""
    return _current_run_id_safe()


# ============================================================ MCP 路径的来源标记

#: 「当前这段代码正走在 MCP 这条路上」的标记(上下文变量,各线程各一份,缺省 False)。
#: 用上下文变量而非给写入口加参数:同一段观察/建容器代码既被 bot 画面 op 调也被
#: MCP 入口调,「从哪条路来」是调用上下文的属性,逐层传参漏一处就分不出来路。
_in_mcp_write_path: contextvars.ContextVar[bool] = contextvars.ContextVar(
    'sr_od_cw_mcp_write_path', default=False)


def in_mcp_write_path() -> bool:
    """当前是不是在 :func:`mcp_write_path` 的范围里(缺省 False)。"""
    return _in_mcp_write_path.get()


@contextmanager
def mcp_write_path() -> Iterator[None]:
    """把当前调用上下文标记为「MCP 这条路上的写入」的上下文管理器。

    进入置真;退出(含异常退出)复位到进入前的值——嵌套时内层退出不会把外层
    的标记也清掉。效果限于当前执行线程 / 任务的上下文副本。
    """
    token = _in_mcp_write_path.set(True)
    try:
        yield
    finally:
        _in_mcp_write_path.reset(token)


#: 「现在的对局容器是不是手动局的」供给槽:kernel 禁依对局容器类,
#: 读取函数由生产装配注入。缺省 None = 恒假(按 bot 局处理)。
_MATCH_IS_MANUAL_PROVIDER: Callable[[], bool] | None = None


def set_match_is_manual_provider(fn: Callable[[], bool] | None) -> None:
    """注入「现在的对局容器是不是手动局的」读取函数(None = 关;缺省态 = 恒假)。"""
    global _MATCH_IS_MANUAL_PROVIDER
    _MATCH_IS_MANUAL_PROVIDER = fn


def match_is_manual() -> bool:
    """现在的对局容器是不是手动局的(经供给槽现读;槽缺席/读取失败 = 假,按 bot 局处理)。
    每次调用都现读,不许缓存结果:容器会在一次 op 执行中途被换掉。
    """
    if _MATCH_IS_MANUAL_PROVIDER is None:
        return False
    try:
        return bool(_MATCH_IS_MANUAL_PROVIDER())
    except Exception:  # noqa: BLE001  读取失败 = 当假(按 bot 局处理)
        return False


#: MCP 这条路写出的行,来源名(actor)带的后缀;「@」前面仍是写入者本名。
#: 按本名查登记表的地方先剥掉这个后缀,两种行走同一套规则。
MCP_ACTOR_SUFFIX: str = '@mcp'


def _row_on_mcp_write_path() -> bool:
    """这一行是不是 MCP 这条路写的(来源标记判定式,行写出的那一刻现查)。
    两项取「或」:上下文变量盖住观察器/开局原语直接写的行;容器是手动局盖住动作 op 上报的行
    (动作 op 是 bot 和 MCP 共用的代码,不设上下文变量)。容器会在一次 op 执行中途被换掉,每写一行现查。
    """
    return in_mcp_write_path() or match_is_manual()


def _actor_with_source_mark(actor: str, on_mcp_path: bool) -> str:
    """行里的来源名:MCP 这条路写的加 MCP_ACTOR_SUFFIX 后缀,否则原样。
    只在行写出时加,签名对象的 actor 字段不改(有的签名是模块导入时构造的常量,构造时加带不上后缀)。
    """
    return f'{actor}{MCP_ACTOR_SUFFIX}' if on_mcp_path else actor


# ============================================================ 派生计算(不存储)


def slot_occupies(kind: str) -> bool:
    """槽位占席谓词(实机真值):unit/supply_box/tome/bookcard
    占 1 槽,empty 不占。席满判定/席空数同源派生的基础。"""
    return kind != 'empty'


def bench_free_slots(gs: GameState) -> int | None:
    """席空数(派生计算,不入 schema)。bench 从未观察 → None
    (= 不确定,**禁猜 0**);已观察 → max(capacity − 占席槽数, 0)。"""
    view = gs.bench.value
    if view is None:
        return None
    used = sum(1 for s in view.slots if slot_occupies(s.kind))
    return max(view.capacity - used, 0)


def bench_is_full(gs: GameState) -> bool | None:
    """席满判定 = 同源派生(席空数 == 0;含商店开态满栏买牌判定);bench 未观察 → None(不确定)。"""
    free = bench_free_slots(gs)
    return None if free is None else free == 0


@dataclass(frozen=True)
class _BoardValue:
    """羁绊计数的读口载体(GameState.board 的返回值,只带 value)。
    故意不带 source/evidence:羁绊计数不是状态容器字段,可信度与 deployed 相同,要确定决策就查 deployed 的来源。
    写入口对它抛错:carry/write_logic 抛 AttributeError,其余入口抛 KeyError——都写不进去。
    """
    value: dict[str, int]


# ============================================================ 双 ShopCard 映射
# 两个同名 ShopCard 长期并存:容器版(本模块)与帧版(cw_vocab,带点击坐标 x)。
# 转换只许走本节两个映射函数,禁散落内联转换。

def shop_card_to_container(card) -> ShopCard:
    """旧状态容器牌 → 状态容器牌。
    name/faction/cost/star/cost_source/slot 原值透传(slot = 物理槽号,执行点击取坐标的依据);
    x(点击坐标)不入存储,坐标由执行侧按槽号从 screen_info 现取。
    """

    return ShopCard(name=str(getattr(card, 'name', '') or ''),
                    faction=str(getattr(card, 'faction', '') or ''),
                    cost=int(getattr(card, 'cost', 0) or 0),
                    star=int(getattr(card, 'star', 1) or 1),
                    cost_source=str(getattr(card, 'cost_source', '')
                                    or 'roster'),
                    slot=int(getattr(card, 'slot', 0) or 0),
                    trial=bool(getattr(card, 'trial', False) or False),
                    card_type=str(getattr(card, 'card_type', 'character')
                                  or 'character'))


def shop_cards_to_legacy(cards: list[ShopCard]) -> list:
    """状态容器牌列表 → 旧状态容器牌列表。
    name/faction/cost/star/cost_source/slot 自状态容器透传(slot = 物理槽号);
    x 置 0 不消费:决策不用坐标,执行侧 buy 从 screen_info「商店牌-N」区域按 slot 现取。
    """
    from sr_od.application.currency_war.kernel.cw_vocab import (
        ShopCard as _LegacyShopCard,
    )
    out: list = []
    for c in cards:
        out.append(_LegacyShopCard(
            x=0,
            slot=int(c.slot or 0),
            faction=str(c.faction or ''),
            name=str(c.name or ''),
            cost=int(c.cost or 0),
            star=int(c.star or 1),
            cost_source=str(c.cost_source or 'roster'),
            trial=bool(c.trial or False),
            card_type=str(getattr(c, 'card_type', 'character') or 'character')))
    return out


# ============================================================ 动作回执域

#: 动作回执滚动窗容量(有界列表先进先出;8 = 单节点动作批的量级上界,
#: 过窗历史归流水行)。
RECEIPTS_WINDOW_CAP: int = 8


def game_state_from_ctx(ctx: object) -> GameState | None:
    """ctx → 局 GameState(cw_match.session 旁表现读;无局/解析失败 = None)。
    动作 op 写入点的统一供给口:无局(独立跑/测试桩)静默 None,写入点自行跳过。"""
    try:
        match = getattr(ctx, 'cw_match', None)
        session = getattr(match, 'session', None) if match is not None else None
        if session is None:
            return None
        return game_state_of(session)
    except Exception:   # noqa: BLE001  供给口不炸调用链
        return None


def payload_xy_value(points: list[tuple[int, int]] | None,
                     expected_len: int) -> list[tuple[int, int]] | None:
    """把观察载体里的点击点整成选项坐标伴随域(``*_opts_xy`` 族)的值:None 或长度与名单对不上 → None
    (宁可当没有坐标,也不用一组错位的点)。写 None 的语义是把上一帧读到的旧坐标清掉。
    """
    if points is None or len(points) != expected_len:
        return None
    return [(int(x), int(y)) for x, y in points]


def clear_stale_payloads(gs: GameState, screen_name: str | None, *,
                         actor: str) -> None:
    """画面附加域离屏清点:把不属于当前画面的画面附加载荷清成 None——不清的话上一屏留下的旧名单/
    旧坐标会让动作 op 按旧值点卡。screen_name = 当前认出的画面名,None = 没识别出画面(可清的槽
    全清);属屏按 _PAYLOAD_SCREEN_ALIASES 视作在屏(同屏分档画面见该表);_PAYLOAD_DOMAINS 里
    route_clearable 为假的槽跳过;已是 None 的槽不写;actor = 清点行来源名。
    """
    for slot_name, (own_screen, route_clearable) in _PAYLOAD_DOMAINS.items():
        if not route_clearable:
            continue
        if screen_name is not None and (own_screen == screen_name
                or screen_name in _PAYLOAD_SCREEN_ALIASES.get(own_screen, ())):
            continue
        slot = getattr(gs, slot_name)
        if slot.value is None:
            continue
        gs.leave_screen(slot, sig=ChannelSig(family='obs', actor=actor,
                                             screen=screen_name or '', mode='read'))


def note_action_receipt(gs: GameState, *, op: str,
                        reason: str = '', detail: str = '',
                        screen: str = '',
                        actor: str, extra: dict | None = None) -> None:
    """动作执行回执写入(receipts 域唯一写点):回执 = 动作 op 自报的机械事实,本口零成败判定(禁读屏核验、禁落地推断)。
    reason = '' = 动作已正常发出,非空 = 未发出/受阻码:「未执行:团队规模超限(规模占用>上限)」「未执行:下一节点是幕后茶歇」「未执行:备战席无空格(状态容器判席满)」;
    末条为点晶矿特例受阻形态:点击已机械发出但预计零开启,非分派前拦截(其余受阻码 = 动作未发出);
    动作发出并上报后恰写一条,op 内部失败(round_fail/参数守卫断言)不写;滚动窗 = RECEIPTS_WINDOW_CAP 条先进先出。
    """
    try:
        receipt: dict = {'op': str(op), 'reason': str(reason or '')}
        if detail:
            receipt['detail'] = str(detail)
        if screen:
            receipt['screen'] = str(screen)
        if extra:
            receipt.update(dict(extra))
        dtag = take_decision_tag()   # 读后清:一帧 dtag 至多进一条回执
        if dtag:
            receipt['dtag'] = dtag
        old = gs.receipts.value or []
        window = (list(old) + [receipt])[-RECEIPTS_WINDOW_CAP:]
        seq = gs.write_seq + 1
        sig = ChannelSig(family='logic_action', actor=actor, mode='compute',
                         group_id=f'act:{actor}@{seq}')
        gs.write_logic(gs.receipts, window, produced_by=actor, sig=sig)
    except Exception as e:  # noqa: BLE001  记录层 best-effort,不毒化动作链
        log.debug(f'[cw-gs] action receipt skip: {e}')


# ============================================================ 账本→字段桥

def _bridge_sig(gs: GameState) -> ChannelSig:
    """效果桥写入的渠道③签名(单一构造点;③组 id =
    hook:<登记名>@<seq>;签名必填)。"""
    return ChannelSig(family='logic_hook', actor='EffectLedgerBridge',
                      mode='compute',
                      group_id=f'hook:EffectLedgerBridge@{gs.write_seq + 1}')


def apply_effect_burst_grant(gs: GameState, spec: Any, *,
                             frame: str = '') -> None:
    """桥·burst 形态(选卡一次性):登记时点把效果声明的免费刷新额度一次性累加进免费刷新剩余次数
    (载体 = payload.free_refresh_burst)。「一次性」由登记时点单次调用承载,其余插入位置不得重复调本函数;
    剩余次数 None = 0 起算;额度 0 或 payload 无此字段 = no-op。
    """
    n = int(getattr(getattr(spec, 'payload', None), 'free_refresh_burst', 0) or 0)
    if n <= 0:
        return
    _ev = f'effect_burst@{frame}' if frame else 'effect_burst'
    left = gs.free_refresh_left.value
    gs.write_logic(gs.free_refresh_left, (0 if left is None else int(left)) + n,
                   produced_by=(f'EffectLedgerBridge:'
                                f'{getattr(spec, "name", "") or "unknown"}'),
                   evidence=_ev, sig=_bridge_sig(gs))


def apply_effect_plane_refire_grant(gs: GameState, spec: Any, *,
                                    frame: str = '') -> None:
    """桥·位面开始形态·中途拿卡补发:登记时点判「当前位面已开始」(gs.node 在场即已开始)→ 把本条目
    payload.free_refresh_per_plane 声明的位面开始额度全额补发(非按比例)——位面开始桥只对登记后
    到达的 (plane,1) 推进边界发放,拿卡晚于位面开始时该位面段靠本桥补,两桥互不重复;范围 = 仅本拍
    登记条目(全账本迭代会双发);node 缺席 = 保守零补发(禁猜);额度 0 = no-op;XP 补发归 sim 侧
    apply_strategy_plane_refire_xp,不在本桥。"""
    n = int(getattr(getattr(spec, 'payload', None),
                    'free_refresh_per_plane', 0) or 0)
    if n <= 0 or gs.node.value is None:
        return
    _ev = (f'effect_plane_refire@{frame}' if frame
           else 'effect_plane_refire')
    left = gs.free_refresh_left.value
    gs.write_logic(gs.free_refresh_left, (0 if left is None else int(left)) + n,
                   produced_by=(f'EffectLedgerBridge:'
                                f'{getattr(spec, "name", "") or "unknown"}'),
                   evidence=_ev, sig=_bridge_sig(gs))


def grant_effect_node_refresh_balance(gs: GameState, *,
                                      frame: str = '') -> None:
    """桥·每节点发放:节点边界一次,把全部在场条目声明的每节点免费刷新额度累加进免费刷新剩余次数
    (静态载体 = payload.free_refresh_per_node + free_refresh_on_node_enter;条件载体按 gs.gold 现值与上节点花费位评估,金/花费位未读 = 本拍零授予,禁猜)。
    仅在 advance_node 返回 advanced=True 时调用(重复调用即双计);剩余次数 None = 0 起算;位面开始段(固定理财)归 apply_effect_plane_start_grant。
    """
    per_node = 0
    srcs: list[str] = []
    gold = gs.gold.value
    for e in gs.effects.entries:
        payload = e.spec.payload
        n_e = int(getattr(payload, 'free_refresh_per_node', 0) or 0)
        n_e += int(getattr(payload, 'free_refresh_on_node_enter', 0) or 0)
        above = int(getattr(payload, 'free_refresh_cond_gold_above', 0) or 0)
        step = int(getattr(payload, 'free_refresh_cond_gold_step', 0) or 0)
        cap = int(getattr(payload, 'free_refresh_cond_cap', 0) or 0)
        if above > 0 and step > 0 and cap > 0 and gold is not None:
            surplus = int(gold) - above
            if surplus > 0:
                n_e += min(surplus // step, cap)
        # 条件条目·存款回报(上节点未花费才授予):True 不授予,None(未写)保守零授予。
        # 此刻读的是上一节点花费位真值——滚位在本桥返回后才执行。
        n_unspent = int(getattr(payload,
                                'free_refresh_cond_prev_node_unspent', 0) or 0)
        if n_unspent > 0:
            spent = gs.prev_node_spent.value
            if spent is False:
                n_e += n_unspent
        if n_e > 0:
            per_node += n_e
            srcs.append(e.spec.name)
    if per_node <= 0:
        return
    left = gs.free_refresh_left.value
    gs.write_logic(gs.free_refresh_left,
                   (0 if left is None else int(left)) + per_node,
                   produced_by=('EffectLedgerBridge:' + '+'.join(srcs))
                   if srcs else 'EffectLedgerBridge',
                   evidence=f'effect_node@{frame}' if frame else 'effect_node',
                   sig=_bridge_sig(gs))


def apply_effect_plane_start_grant(gs: GameState, *, plane: int,
                                   frame: str = '') -> None:
    """桥·位面开始形态(周期):位面 1 号节点推进边界一次,把全部在场条目声明的位面开始免费刷新额度
    累加进免费刷新剩余次数(首例:固定理财 2;载体 = payload.free_refresh_per_plane;剩余次数
    None = 0 起算;额度 0 或 payload 无此字段 = no-op)。中途拿卡时当前位面(已开始)的补发不归本桥
    (登记拍单次,归 apply_effect_plane_refire_grant);XP 支不在本桥(sim 侧独占写端)。
    """
    total = 0
    srcs: list[str] = []
    for e in gs.effects.entries:
        n = int(getattr(e.spec.payload, 'free_refresh_per_plane', 0) or 0)
        if n > 0:
            total += n
            srcs.append(e.spec.name)
    if total <= 0:
        return
    left = gs.free_refresh_left.value
    gs.write_logic(gs.free_refresh_left,
                   (0 if left is None else int(left)) + total,
                   produced_by=('EffectLedgerBridge:' + '+'.join(srcs))
                   if srcs else 'EffectLedgerBridge',
                   evidence=(f'effect_plane@{frame}' if frame
                             else 'effect_plane'),
                   sig=_bridge_sig(gs))


def mark_gold_spent(gs: GameState, *, produced_by: str,
                    sig: ChannelSig) -> None:
    """金币花费事件置位(存款回报条件输入):现值已 True 判等跳写(write_logic 无同值去重)——
    同节点多笔花费只落一行。本函数是唯一能写 True 的写端,滚位唯一写端 = roll_prev_node_spent;
    买牌免费帧豁免置位(免费购买零金变动不属花费事件,误置位会让存款回报条件输入失真);
    未来新增花费通道(伴生金/自动代买)须补本函数接入调用,禁旁路直写本字段。"""
    if gs.prev_node_spent.value is True:
        return
    gs.write_logic(gs.prev_node_spent, True, produced_by=produced_by,
                   evidence='gold_spent_flag', sig=sig)


def roll_prev_node_spent(gs: GameState, *, frame: str = '') -> None:
    """节点边界滚位:把「上节点是否花费」滚动为 False(新节点起算;无条件滚,不依持卡;现值已 False
    判等跳写)。调用时序 = 发放桥之后(条件条目读上一节点花费位真值,评估毕滚位);
    终局事件式(match_end)零滚位(局终无后继节点,滚位无意义)。"""
    if gs.prev_node_spent.value is False:
        return
    gs.write_logic(gs.prev_node_spent, False, produced_by='NodeBoundaryRoll',
                   evidence=(f'prev_node_spent_roll@{frame}' if frame
                             else 'prev_node_spent_roll'),
                   sig=_bridge_sig(gs))


def grant_xp(gs: GameState, amount: int, *, sig: ChannelSig,
             evidence: str,
             produced_by: str = 'EffectLedgerBridge:成功经验') -> None:
    """白送经验发放原语(与购买经验上报同构的 xp/level 推进对直写;amount 非正零动作)。
    level/xp 任一未观察(None)→ 零动作(无基座不虚构推进对);满级门 = 算子自带,零变化跳写。
    xp_apply_amount 函数内 import(cw_economy 反向 import 本模块读口,模块级 import 会成环)。
    不做 gold/streak 联动(「经验就是财富」改道未建模,改道单点位 = 本函数)。
    """
    if amount <= 0:
        return
    from sr_od.application.currency_war.kernel.cw_economy import (
        XP_TO_NEXT_LEVEL,
        level_cap_of,
        xp_apply_amount,
    )
    lv_v = gs.level.value
    xp_v = gs.xp.value
    if lv_v is None or xp_v is None:
        return
    new_lvl, cur = xp_apply_amount(int(lv_v), int(xp_v[0]), int(amount),
                                   level_cap=level_cap_of(gs))
    if new_lvl == int(lv_v) and cur == int(xp_v[0]):
        return   # 算子零变化(满级封顶支)→ 跳写:level/xp 值不变,零写行
    gs.write_logic(gs.xp, (cur, XP_TO_NEXT_LEVEL.get(new_lvl, cur)),
                   produced_by=produced_by, evidence=evidence, sig=sig)
    if new_lvl != int(lv_v):
        gs.write_logic(gs.level, new_lvl, produced_by=produced_by,
                       evidence=evidence, sig=sig)


def grant_effect_refresh_xp(gs: GameState, sig: ChannelSig) -> None:
    """桥·付费刷新 XP 形态(每次付费刷新事件一次;唯一调用点 = 刷新上报函数付费分支,免费扣减后、
    随机态分支前):把全部在场条目声明的每次刷新经验累加,经 grant_xp 写经验推进对
    (载体 = payload.xp_per_refresh,缺省 0,零卡名硬编码;额度 0 = no-op)。
    插入位置在随机态分支前 = 同帧跨级后本帧发牌采样即用升级后 level;免费帧零 XP(卡文「消耗金币」)。
    """
    total = 0
    srcs: list[str] = []
    for e in gs.effects.entries:
        n = int(getattr(e.spec.payload, 'xp_per_refresh', 0) or 0)
        if n > 0:
            total += n
            srcs.append(e.spec.name)
    if total <= 0:
        return
    grant_xp(gs, total, sig=sig, evidence='effect_refresh_xp',
             produced_by=('EffectLedgerBridge:' + '+'.join(srcs))
             if srcs else 'EffectLedgerBridge')


def settle_xp_observe(gs: GameState, amount: int, *, sig: ChannelSig,
                      evidence: str) -> None:
    """模拟器状态副本经验结算原语(grant_xp 的观察笔镜像;模拟器域 xp/level 观察写唯一合法入口——
    直写 gs.observe 会漏触发跨级连锁)。amount 非正零动作;level/xp 任一未观察(None)→ 零动作
    留待观察覆盖,禁猜;满级零变化跳写。跨级时显式调 on_level_up_change(升级连锁调度器);
    evidence 逐源透传禁合并。
    """
    if amount <= 0:
        return
    from sr_od.application.currency_war.kernel.cw_economy import (
        XP_TO_NEXT_LEVEL,
        level_cap_of,
        xp_apply_amount,
    )
    lv_v = gs.level.value
    xp_v = gs.xp.value
    if lv_v is None or xp_v is None:
        return
    old_lvl = int(lv_v)
    new_lvl, cur = xp_apply_amount(old_lvl, int(xp_v[0]), int(amount),
                                   level_cap=level_cap_of(gs))
    if new_lvl == old_lvl and cur == int(xp_v[0]):
        return   # 算子零变化(满级封顶分支)→ 跳写:level/xp 值不变,零观察行
    gs.observe(gs.level, new_lvl, evidence=evidence, sig=sig)
    gs.observe(gs.xp, (cur, XP_TO_NEXT_LEVEL.get(new_lvl, cur)),
               evidence=evidence, sig=sig)
    if new_lvl != old_lvl:
        from sr_od.application.currency_war.kernel.cw_levelup_callbacks import (
            on_level_up_change,
        )
        on_level_up_change(gs, old_lvl, new_lvl, evidence)


def _record_lv8_window_start(gs: GameState) -> None:
    """升级窗口达成位记录(主插入位置 = 购买经验上报尾段,兜底 = 发放桥每拍复检,两端共用检测体;
    表驱动遍历 payload 带 xp_after_level 的条目,零卡名硬编码)。记达成位 = 当前生效位,当拍不发放
    (「接下来 N 个节点」= 达成当拍的后继 N 节点);主插入位置保证时序对齐:购买经验发生在节点 X
    备战段,此处记 X → 窗口 = X+1 起逐拍对齐(只靠兜底会系统性晚一拍)。生效位未锚定(None)→ 不记录。
    """
    effective = effective_node_pos(gs)
    if effective is None:
        return
    level = level_of(gs)
    for e in gs.effects.entries:
        xp3 = getattr(e.spec.payload, 'xp_after_level', None)
        if not xp3 or e.anchor_pos is not None:
            continue
        if level >= int(xp3[0]):
            gs.effects.set_xp_window_anchor(e.spec.id, effective)


def grant_effect_node_xp(gs: GameState, *, frame: str = '') -> None:
    """桥·升级窗口发放形态(每节点边界一次,调用方已由 advanced 位闸保证每节点恰一次):
    达成位未记录 → 先走达成检测(_record_lv8_window_start),当拍不发放(「接下来 N 个节点」= 达成当拍的后继 N 节点);
    有达成位 ∧ 生效位 > 达成位 ∧ 剩余 > 0 → 每节点 grant_xp 一次,已发放经 CounterKey.XP_GRANTED 单调 +1;生效位未锚定(None)→ 本拍零动作。
    """
    effective = effective_node_pos(gs)
    if effective is None:
        return
    _record_lv8_window_start(gs)   # 兜底达成检测:记位当拍不发放(记位 = 当前生效位)
    for e in list(gs.effects.entries):
        xp3 = getattr(e.spec.payload, 'xp_after_level', None)
        if not xp3 or e.anchor_pos is None:
            continue
        if effective <= e.anchor_pos:
            continue
        if e.counters.get(CounterKey.XP_GRANTED, 0) >= int(xp3[1]):
            continue
        grant_xp(gs, int(xp3[2]), sig=_bridge_sig(gs),
                 evidence=f'effect_xp@{frame}' if frame else 'effect_xp')
        gs.effects.bump(e.spec.id, CounterKey.XP_GRANTED)


#: 环境 XP 窗口通道披露键族(单一源 = 本表,sim 披露集 _BASE_DISCLOSURES
#: 合并消费,值 = 申报短语);每个键登记本通道一处已知偏差或未建模点。
ENV_XP_WINDOW_DISCLOSURES: dict[str, str] = {
    'env_xp_window_late_detect': 'fallback_paths_late_one_node',
    'env_xp_window_level_truth': 'world_gate_by_level_of_not_estimate',
    'env_xp_window_takeover_lost': 'ledger_not_in_snapshot_zero_drive',
    'env_xp_window_live_cover': 'bookkeeping_grant_cover_wins',
    'env_xp_window_xp_to_gold_pending': 'reroute_at_grant_xp_single_point',
    'env_xp_window_level_cap': 'window_burns_zero_advance',
    'env_xp_window_k_reading': 'success_beat_excluded_next3_counted',
    'env_xp_window_channel_mix': 'write_logic_grant_plus_observe_node_xp',
}


def active_capacity_limit(gs: GameState) -> int:
    """活跃备战席容量单一源:账本已登记容量声明取 min(叠加收紧向),零声明 = 默认 9。
    容量推导共用本口,禁再写第二份 min/defaults 推导。"""
    limits = [int(getattr(e.spec.payload, 'capacity_limit', 0) or 0)
              for e in gs.effects.entries]
    limits = [n for n in limits if n > 0]
    return min(limits) if limits else BENCH_CAPACITY_DEFAULT


def project_effect_capacity(gs: GameState) -> None:
    """桥·容量逻辑态直写:按账本已登记容量声明回写备战席容量——激活期 capacity=N,条目到期移除后自动回默认 9
    (多声明取 min;零携带 → 直写默认 9 幂等;bench 从未观察(None)= 跳过)。槽表归一:目标容量 < 槽表长度且容量外全空槽 → 尾截断到容量长;
    容量外有占席槽 → 不截断(禁丢真值)+ log 缺陷级留证(披露键 bench_capacity_shrink_overflow_unmodeled),容量字段照写。
    """
    target = active_capacity_limit(gs)
    view = gs.bench.value
    if view is None:
        return
    slots = list(view.slots)
    if len(slots) > target:
        overflow = slots[target:]
        if any(slot_occupies(s.kind) for s in overflow):
            log.warning('[cw!][effect] 容量投影容量外占席不截断(留证):'
                        'capacity=%s 表长=%s 容量外占席=%d',
                        target, len(slots),
                        sum(1 for s in overflow if slot_occupies(s.kind)))
        else:
            slots = slots[:target]
    projected = BenchView(slots=slots, capacity=target)
    if projected == view:
        return
    gs.write_logic(gs.bench, projected,
                   produced_by='EffectLedgerBridge',
                   evidence='capacity_project', sig=_bridge_sig(gs))


# ============================================================ 备战席观察写端
# 本域无换形层:观察读链直接产状态容器形状,观察写门直写;
# 占位件 kind 细分权威源在读链识别期定(_bench_item_kind_by_slot)。


def _json_safe(value: Any) -> Any:
    """归档值的 JSON 安全化(dataclass → dict;嵌套结构递归;其余原样)。"""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {k: _json_safe(v) for k, v in dataclasses.asdict(value).items()}
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


# ============================================================ 合成升星逻辑直写构造源

def detect_merge_upgrade(cur: Any, proj: Any) -> bool:
    """CwActionBuyCardParam 逻辑态直写是否发生 3 合 1 升星(纯函数):判据 = 同名角色直写后最高星级
    > 直写前同名最高星(合成域 = 全场 bench+deployed;级联合并只看「有抬升」真值,层级数不影响)。
    买新卡不抬同名最高星的唯一例外 = 购买触发翻星——首买零同名则本判定为假,同名低星在场时
    翻转购买构成本判定真值。条目身份读 = cw_merge_simulate._entry_identity;非状态容器形状 = None(fail-closed)。"""
    from sr_od.application.currency_war.kernel.cw_merge_simulate import (
        _entry_identity,
    )

    def _max_star(st: Any) -> dict[str, int]:
        best: dict[str, int] = {}
        for x in (list(getattr(st, 'bench', None) or [])
                  + list(getattr(st, 'deployed', None) or [])):
            ident = _entry_identity(x)
            if ident is None or not ident[0]:
                continue
            cid, s = ident
            if s > best.get(cid, 0):
                best[cid] = s
        return best
    before, after = _max_star(cur), _max_star(proj)
    return any(after.get(cid, 0) > s for cid, s in before.items())


# ============================================================ 结算覆盖写端

def apply_settlement_cover(gs: GameState, *, hp_after: int | None,
                           streak_after: int | None,
                           killed: bool | None = None,
                           progress_delta: int | None = None,
                           gold: int | None = None,
                           level: int | None = None,
                           xp: tuple[int, int] | None = None,
                           note: str = '') -> None:
    """结算屏真值覆盖(接入调用点 = cw_screen_battle_wait 结算块;全部 observation 写入):hp 的战局唯一结算真值入口。
    本屏可读性:hp/streak 带方向真值;金币/等级/经验仅胜局结算页可读;唯一能失配的 = 推算写端如宝物加血,失配按推算 bug 暴露非保旧。
    note = settlement 域行注记透传(接入调用点传 ``battle_done:<node_type>``)。
    """
    _sig = ChannelSig(family='obs', actor='CwScreenBattleWait', mode='read')
    if hp_after is not None:
        gs.observe(gs.hp, int(hp_after), sig=_sig)
    if streak_after is not None:
        gs.observe(gs.streak, int(streak_after), sig=_sig)
    if gold is not None:
        # 金币不走 observe 失配链:节点收入由游戏侧结算前入账,账本与真值的差
        # = 预期边界收入(非推算 bug),经 settle_truth 无条件收束并留差值台账。
        gs.settle_truth(gs.gold, int(gold), sig=_sig)
    if level is not None:
        gs.observe(gs.level, int(level), sig=_sig)
    if xp is not None:
        gs.observe(gs.xp, (int(xp[0]), int(xp[1])), sig=_sig)
    gs.observe(gs.settlement, Settlement(
        hp_after=hp_after, streak_after=streak_after, killed=killed,
        progress_delta=progress_delta, gold=gold, level=level,
        xp=(int(xp[0]), int(xp[1])) if xp is not None else None),
        sig=_sig, note=note)


# ============================================================ 商店动作逻辑态直写

#: 商店动作逻辑态直写的登记面:支持动作集、直写域集(gold/bench/shop payload/xp/
#: deployed/equips/level)随本处登记;None 跳写清单 = gold 与 (level, xp) 对——
#: 任一未读整对跳写,禁缺省 1 参与推进计算;回执缺字段 = 该动作本轮不写逻辑态,未登记写点 = 缺陷。


@dataclass(frozen=True)
class LogicOutcome:
    """动作状态应用的显式结果出参:拒绝 = applied=False + reason + 零字段写;拒绝结论唯一出口 =
    本出参,调用侧禁自判拒绝。live 调用点忽略本出参。
    - bought_count = CwActionBuyCardParam 实际应用张数的权威回声(executed 回执给定或函数自算);
    - income = CwActionSellDeployedParam 卖出回金;fill_cost 现役恒 None(保留为出参契约位)。
    """

    applied: bool
    reason: str = ''
    income: int | None = None
    fill_cost: int | None = None
    bought_count: int | None = None
    #: 动作后果声明:转移类动作 applied=True 出口必构造,拒绝/未发出 = None。
    #: schema 与消费面 = kernel/cw_world_decl.py。
    world_decl: WorldDecl | None = None
    #: 预计开成点集(collect_ore 出参):本批逐点推演中实际会开成的晶矿点击坐标 (x, y),
    #: 席满/缺级跳点与早退拒绝路径不在内;拾矿 op 收尾重读门不按它判(门改判点击点上
    #: 的矿集稳定性),仅随结果带出供判读/测试。
    opened_points: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class ShopActionExecuted:
    """商店动作执行落地门回执(上报函数族 executed 形参):执行期决定量以落地门回执为准,
    禁按动作对象预估。字段缺 None = 该动作本轮不写逻辑态,等观察覆盖;整体可缺省
    (None = 转移函数自算执行期决定量,即理想执行;满栏合成买 k 从 _apply_full_bench_merge_buy 出)。
    """

    #: CwActionBuyCardParam 实购张数(满栏多买 k;单一源 = 执行侧 merge_buy_k 计数)
    bought_count: int | None = None
    #: CwActionLevelUpParam 实际击数(单动作形态恒 1;腾席链多击以回执为准)
    levelup_clicks: int | None = None


def bench_view_of_working(slots: list, capacity_view=None) -> BenchView:
    """工作槽表(list[BenchSlot | None],merge/落位计算的工作副本,可能含 None 洞)→ BenchView 记录形状:
    None → ``kind='empty'`` 归一 + 右侧 pad 到容量。capacity_view = BenchView(随原观察容量)或 int 容量;
    缺省 = 默认容量 9。"""
    cap = (capacity_view.capacity
           if hasattr(capacity_view, 'capacity')
           else (capacity_view if isinstance(capacity_view, int) else None))
    cap = cap or BENCH_CAPACITY_DEFAULT
    out: list[BenchSlot] = [
        s if s is not None else BenchSlot(kind='empty') for s in slots]
    while len(out) < cap:
        out.append(BenchSlot(kind='empty'))
    return BenchView(slots=out, capacity=cap)


# ============================================================ 局终行写口

#: 局终行落盘事件监听槽(复盘触发器插入位置;缺省 None = 关)。消费契约:
#: 接收一行事件 dict(run_id/final_type/plane/round_num/version/backfilled),自担节流与落盘。
#: 触发语义 = 写口受理成功即触发;未武装 sink/局外时行不落而事件照发(run_id=''),消费方自滤。
_MATCH_FINAL_LISTENER: Callable[[dict], None] | None = None


def set_match_final_listener(fn: Callable[[dict], None] | None) -> None:
    """接通/复位局终行落盘监听(None = 关,缺省态;装配点显式接通)。"""
    global _MATCH_FINAL_LISTENER
    _MATCH_FINAL_LISTENER = fn


def write_match_final(gs: GameState, *, final_type: str,
                      plane: int | None = None,
                      round_num: int | None = None,
                      node_kind: str | None = None,
                      level: int | None = None,
                      hp: int | None = None,
                      gold: int | None = None,
                      streak: int | None = None,
                      duration_s: float | None = None,
                      backfilled: bool = False,
                      cw4_counters: dict[str, int] | None = None,
                      note: str = '') -> bool:
    """局终收束写口(局终域唯一写点):终局类型 + 版本 id/版本戳 + 终局快照 + 段级时长装配成单笔 MatchFinal 落一行;duration_s 缺省 = 段级时长自算。
    写前查重 = 段内幂等:本段已有终局行 → no-op 返 False(返回 True = 本调用落了终局行);cw4_counters = 策略行为观测计数局终聚合。
    backfilled=True = 异常终局补写(final_type='abnormal' + backfilled 位,注记缺省 'recovered'),仅限当前段,历史段补写禁走本口。
    """
    if final_type not in MATCH_FINAL_TYPES:
        raise ValueError(
            f'终局类型 {final_type!r} 集外(封闭集 = {MATCH_FINAL_TYPES};'
            f'局终域行载荷词表)')
    if gs.match_final.value is not None:
        return False  # 段内幂等:同段恰一行
    if duration_s is None:
        duration_s = max(time.monotonic() - gs.created_monotonic, 0.0)
    if not note and backfilled:
        note = 'recovered'   # G8 补写行暴露(判读按注记分型,防混计)
    payload = MatchFinal(
        final_type=final_type,
        at_version=gs.write_seq + 1,   # 本行自身版本 id(与行头 v 恒等)
        code_commit=_CODE_COMMIT,
        registry_fingerprint=_REGISTRY_FINGERPRINT,
        plane=plane, round_num=round_num, node_kind=node_kind,
        level=level, hp=hp, gold=gold, streak=streak,
        duration_s=duration_s, backfilled=bool(backfilled),
        cw4_counters=(dict(cw4_counters) if cw4_counters is not None else None))
    seq = gs.write_seq + 1
    sig = ChannelSig(family='logic_hook', actor='MatchClose', screen=None,
                     mode='compute', group_id=f'hook:MatchClose@{seq}')
    gs.write_logic(gs.match_final, payload, produced_by='MatchClose',
                   sig=sig, note=note)
    fn = _MATCH_FINAL_LISTENER
    if fn is not None:
        try:
            fn({'run_id': _current_run_id_safe(),
                'final_type': final_type,
                'plane': plane, 'round_num': round_num,
                'version': payload.at_version,
                'backfilled': bool(backfilled)})
        except Exception as e:  # noqa: BLE001  插入位置 best-effort
            log.debug(f'[cw-gs] match_final listener skip: {e}')
    return True


# ============================================================ 单例宿主


_GS_BY_SESSION: weakref.WeakKeyDictionary[object, GameState] = \
    weakref.WeakKeyDictionary()
#: 第二级兜底:属性不可写对象(__slots__ 族)按 id() 键入本 dict;
#: 能挂对象属性的优先挂属性。
_GS_BY_SESSION_ID: dict[int, GameState] = {}
_GS_ATTR = '_cw_game_state'


def _establish_singleton_journal(
        run_id_provider: Callable[[], str] | None) -> None:
    """局状态容器单例建立点的遥测装配触发(装配只钉本建立点,GameState 构造器零装配逻辑,
    草稿状态容器直构路径不触发遥测)。provider = 建立调用方显式注入的 run 归属读取函数;
    None = 不装配(sim/测试/一次性视图)。已装配幂等直过;装配失败不阻塞状态容器建立(best-effort)。
    """
    if run_id_provider is None:
        return
    try:
        ensure_journal_assembly(run_id_provider)
    except Exception as e:  # noqa: BLE001  装配失败不阻塞状态容器建立
        log.warning('[cw!][gs] journal 装配失败(不阻塞): %s', e)


def gs_of_ctx(ctx: object, session: object) -> GameState:
    """状态容器取口:优先 ``ctx.cw_match.gs`` 持有引用;ctx 无 match / match 无 gs(桩面)→
    fallback 到 session 旁表(:func:`game_state_of`)。两路值同一实例,行为零变化。
    """
    _m = getattr(ctx, 'cw_match', None)
    if _m is not None and getattr(_m, 'gs', None) is not None:
        return _m.gs
    return game_state_of(session)


def bind_session_container(session: object, gs: GameState) -> None:
    """显式绑定局状态容器单例(装配口):sim 后端持有状态副本时,流程侧两条取口(gs_of_ctx 与
    game_state_of)必须同一实例,否则动作上报写进旁表懒建的第二状态容器而策略器读后端的,
    状态副本分裂。生产实机路径不经本口(establish_new_match 建立时即注册);装配方负责随
    session 生命周期同弃。重复绑定不同实例 = 装配错误,响亮报错(静默覆盖会换掉已运行的状态副本)。
    """
    existing = _GS_BY_SESSION.get(session)
    if existing is not None and existing is not gs:
        raise RuntimeError(
            '局状态容器单例重复绑定且实例不同(装配错误;禁静默换状态副本)')
    _GS_BY_SESSION[session] = gs


def game_state_of(session: object, *,
                  run_id_provider: Callable[[], str] | None = None) -> GameState:
    """GameState 单例访问口:session = 局身份,新 session = 新局 = 新 GameState;
    None → 一次性空载体(不缓存——None 的 id 恒定,缓存即跨调用串染);新建即种开局初始值。
    run_id_provider 仅单例新建时点装配遥测,已存在直读不触装配;缺省 None = 不装配。
    """
    if isinstance(session, GameState):
        return session   # 本体直通(身份透传)
    if session is None:
        return GameState(schema_version=GAME_STATE_SCHEMA_VERSION)   # 局外一次性:不装配
    try:
        gs = _GS_BY_SESSION.get(session)
    except TypeError:   # 不可弱引用对象(测试桩)
        gs = getattr(session, _GS_ATTR, None)
        if gs is None:
            _establish_singleton_journal(run_id_provider)
            gs = GameState(schema_version=GAME_STATE_SCHEMA_VERSION)
            seed_opening_state(gs)   # 缓存单例每局全新创建即含开局初始值
            try:
                setattr(session, _GS_ATTR, gs)
            except (AttributeError, TypeError):
                _GS_BY_SESSION_ID[id(session)] = gs
        return gs
    if gs is None:
        _establish_singleton_journal(run_id_provider)
        gs = GameState(schema_version=GAME_STATE_SCHEMA_VERSION)
        seed_opening_state(gs)   # 缓存单例每局全新创建即含开局初始值
        _GS_BY_SESSION[session] = gs
    return gs


# ============================================================ 开局初始值与锚定标志

#: 种子写入者身份:判读与测试按本 actor 过滤种子行。
_SEED_ACTOR: str = 'GsOpeningSeed'
_SEED_EVIDENCE: str = 'seed:opening'
#: 种子写入渠道签名单一构造(logic_action 族恒 compute)。
_SEED_SIG: ChannelSig = ChannelSig(family='logic_action', actor=_SEED_ACTOR,
                                   screen='', mode='compute')


def is_opening_seed(field: Field | None) -> bool:
    """判一个字段的现值是不是开局种子(容器建立时点种的猜测值,evidence =
    'seed:opening';随机态规范见 game-state.md §4)。判据只认 evidence 不按
    source 判:动作随机采样的值同为 logic_rand,不是猜测基线,对不上仍要暴露。"""
    return field is not None and field.evidence == _SEED_EVIDENCE


def seed_opening_state(gs: GameState) -> None:
    """每局新建局状态容器时种开局初始值(唯一调用点 = game_state_of 两个缓存单例建支;
    session=None 一次性支与直构 GameState 不种)。A 类字段经 write_logic_rand 落随机态
    通道(未经观察验证,首观察直接覆盖,决策可信位消费不认);B/C 类字段不种,羁绊 board 不落字段。
    """
    # 函数级懒 import 防模块环
    from sr_od.application.currency_war.kernel.cw_economy import (
        REFRESH_COST_BASE,
        XP_TO_NEXT_LEVEL,
    )
    from sr_od.application.currency_war.kernel.cw_opening_hp import (
        OPENING_HP_BASE,
    )
    sig = _SEED_SIG

    def _seed(target: Field, value: Any) -> None:
        gs.write_logic_rand(target, value, produced_by=_SEED_ACTOR,
                            evidence=_SEED_EVIDENCE, sig=sig)

    # —— 上阵行(空初始值为建立时点真值)——
    _seed(gs.deployed, DeployedView(
        front_slots=[None] * DEPLOYED_FRONT_CAPACITY_DEFAULT,
        back_slots=[None] * DEPLOYED_BACK_CAPACITY_DEFAULT))
    # —— 阵容/装备/晶矿(空初始值 = 建立时点真值;补给 1-1 进入时送达,首观察覆盖)——
    _seed(gs.bench, BenchView(
        slots=[BenchSlot(kind='empty')] * BENCH_CAPACITY_DEFAULT,
        capacity=BENCH_CAPACITY_DEFAULT))
    _seed(gs.equips, [])
    _seed(gs.occupied_equips, {})
    _seed(gs.spheres, OreSight())
    # 晶矿附着奖励与声明通道三域空初始值:域值恒非 None,守卫判定零 None 防御
    _seed(gs.ore_rewards, {})
    _seed(gs.ore_declared_pending, ())
    _seed(gs.ore_declared_done, ())
    # 环境条件发放已发标记:空集 = 本局尚未发过任何条件发放(「本局首次」守卫初始真值)
    _seed(gs.env_grants_done, ())
    # 环境发放上场锁 + 实例号发号计数器:空/零初始值,域值恒非 None,零 None 防御
    _seed(gs.env_grant_deploy_locks, ())
    _seed(gs.env_grant_uid_seq, 0)
    # 环境倒计时件开盒队列:空初始值,域值恒非 None,到点弹除判定零 None 防御
    _seed(gs.pending_item_opens, ())
    # 惊喜盒板件 ⏳N 读数观察域:空初始值(A 类随机态);首观察覆盖,
    # 差异落 logic_rand_outcome 台账行,预期内噪声
    _seed(gs.giftbox_sight, ())
    # node_seq_by_plane 不种(B/C 类字段):None = 未注册态是设计语义。
    # —— 经济与成长:gold=3、level=3、deploy_cap=level+财富宝钻数(开局宝钻 0)、
    # xp 需求查升级表、hp 取遥测实证基线常量——
    _seed(gs.gold, 3)
    _seed(gs.level, 3)
    _seed(gs.xp, (0, XP_TO_NEXT_LEVEL[3]))
    _seed(gs.hp, OPENING_HP_BASE)
    _seed(gs.streak, 0)
    _seed(gs.back_layout, 6)
    _seed(gs.deploy_cap, 3)
    # —— 溢出/环境/持卡/刷新计数(开局真值)——
    _seed(gs.overflow_warning, False)
    _seed(gs.overflow_card, '')
    _seed(gs.active_env, '')
    _seed(gs.active_strategies, [])
    _seed(gs.unlocked_experts, ())
    _seed(gs.pending_item_grants, [])
    # 策略延时 offer 倒计时队列:空初始值,域值恒非 None,递减/到点判定零 None 防御
    _seed(gs.pending_strategy_offers, ())
    # 策略延时发放倒计时队列:空初始值,域值恒非 None,递减/到点判定零 None 防御
    _seed(gs.pending_strategy_grants, ())
    # 策略卡条件发放已发标记:空初始值,域值恒非 None,零 None 防御
    _seed(gs.strategy_conditional_done, ())
    # 绑定型随机角色授予名字绑定域:空初始值;空 dict = 未持绑定卡的正常态
    _seed(gs.strategy_char_grant_bindings, {})
    # 分期金剩余发放条数:空初始值;空 dict = 未持分期卡的正常态
    _seed(gs.strategy_gold_next_nodes_left, {})
    # 策略卡羁绊档位已发标志:空初始值;空 tuple = 无档已发的正常态
    _seed(gs.strategy_bond_tier_fired, ())
    # 策略卡赠礼条件双条目已发标记:空初始值;空 tuple = 无条目已发的正常态
    _seed(gs.strategy_grants_done, ())
    # 佩佩客串离场倒计时队列:空初始值,域值恒非 None,零 None 防御
    _seed(gs.pending_kechuan_leaves, ())
    # 损血档位触发累积器:零初始值;0 = 无累积,种 0 不伪装已触发
    _seed(gs.strategy_hp_loss_accum, 0)
    _seed(gs.enemy_affixes, [])
    _seed(gs.shop_refresh_cost, REFRESH_COST_BASE)
    _seed(gs.prev_node_spent, False)
    _seed(gs.strategy_refresh_left, {})


def prep_anchored_of(session: object) -> bool:
    """锚定标志读口(经 game_state_of 解析,缺省 False)。生产置位写点唯一 =
    reconcile_tracking 写回成功点;测试置位直接赋值 gs.prep_anchored = True,生产禁走。"""
    return bool(game_state_of(session).prep_anchored)


#: 信号代次戳的未观察防御形态(生产不可达,取全序最小值 = 首个节点边界
#: 即按过期代次清)。测试直构域盖真戳,禁依赖本形态。
_SHOP_SIGNAL_GEN_UNOBSERVED: NodePos = (0, 0)


def shop_randomized_pending_of(target: object) -> bool:
    """商店随机态重开信号读口(缺省 False;读端 = 备战第 1 步随机态重开位,策略只读;
    槽语义与写端/清位纪律见 GameState 槽注)。"""
    return game_state_of(target).shop_randomized_pending is not None


def mark_shop_randomized_pending(gs: GameState) -> None:
    """商店随机态重开信号置位(写端唯一 = 升级值变更回调;置位同时盖代次戳 =
    置位时点生效节点序位,未观察防御形态 = _SHOP_SIGNAL_GEN_UNOBSERVED)。
    节点边界清扫据此只清过期代次,节点推进时点源的新信号不被当旧牌面清掉。"""
    stamp = effective_node_pos(gs)
    gs.shop_randomized_pending = (stamp if stamp is not None
                                  else _SHOP_SIGNAL_GEN_UNOBSERVED)


def clear_shop_randomized_pending(gs: GameState) -> None:
    """商店随机态重开信号清位:代次戳随信号一并归 None;清位两出口 = 重开位消费后 +
    节点边界清扫。写端唯一 = 升级值变更回调,经调度器 spy 分支。"""
    gs.shop_randomized_pending = None


def refresh_shop_randomized_pending_stamp(gs: GameState) -> None:
    """商店随机态重开信号代次戳刷新(信号已登记才动作;唯一调用点 = 模拟器间谍商店
    分支执行尾,live 零调用)。免战跳过路径的经验入账在模拟器本地推进序位之前,
    仅靠置位盖戳会把新源信号当过期代次清掉——刷新后戳 = 信号所指牌面所属节点窗。"""
    if gs.shop_randomized_pending is None:
        return
    stamp = effective_node_pos(gs)
    gs.shop_randomized_pending = (stamp if stamp is not None
                                  else _SHOP_SIGNAL_GEN_UNOBSERVED)


def enqueue_levelup_world_decl(gs: GameState, decl: WorldDecl) -> None:
    """升级连锁状态副本声明入簿记队列(写端唯一 = 调度器 spy 分支,且只在模拟器
    装配时写入,live 端口未装配 = no-op)。消费面双处取走即清:买经验上报尾
    读头部 + 模拟器 advance 尾统一排空;槽语义见 GameState 槽注 pending_levelup_world_decls。"""
    gs.pending_levelup_world_decls.append(decl)


def anchor_aware_write(gs: GameState, rand: bool) -> Callable[..., None]:
    """锚定感知写通道择道口:rand=True 或未锚定(prep_anchored_of 为 False)→ write_logic_rand
    (未验证推算,首观察静默覆盖);锚定后按形参,rand=False → write_logic。状态容器写端统一
    经本口择道,禁散写 write_logic_rand if rand 形态。
    """
    if rand or not prep_anchored_of(gs):
        return gs.write_logic_rand
    return gs.write_logic


def tracked_unobserved(session: object) -> bool:
    """tracked 主账是否处于未观察态:判据 = tracked_account_observed 显式 False;
    None(从未写,缺省可信)与 True(已锚定)均为已观察。
    """
    return game_state_of(session).tracked_account_observed.value is False


# ============================================================ GameState 单例


class NodeBooks:
    """节点序列探针簿记组(非 Field,不进快照流水;新局新状态容器天然清零)。
    [索引定义] plane_node_table = 当前位面槽序实读表(位面内恒定);plane_node_table_plane =
    表归属位面号(1-based);plane_lengths_seen 下标 i = 第 i+1 位面。
    取值时机 = 备战观察链每位面首帧采集写入(cw_screen_prep_observer.store_plane_table)。
    """

    plane_node_table: list[str] | None = None
    plane_node_table_plane: int | None = None
    plane_lengths_seen: list[int] | None = None


@dataclass(frozen=True)
class TokenCell:
    """链观察单格读数(逐格元数据随读数落载体)。
    token = 类型 token(封闭集 battle/supply/encounter/reward/boss + 仅标签通道 elite/megastar/invest;None = 本帧未辨)。
    channel 封闭集 {icon, label, sift, none, dim}:icon = 节点图标匹配 / label = 节点名标签 / sift = boss 命中 / none = 未辨 / dim = 已过暗格。
    icon_dist = 1 − 图标匹配分(0 到 1,越小越像);boss_good = 首领头像比对的好匹配数,仅 sift 格记,其余通道两栏 None。
    """

    token: str | None
    channel: str
    icon_dist: float | None = None
    boss_good: int | None = None


@dataclass(frozen=True)
class NodeChain:
    """链值载体:本位面节点类型链,值自带位面防位面切换窗读陈旧链。
    [索引定义] seq 下标 i(0-based)= 该位面第 i+1 轮,与 PlaneNodeLedger.seq_by_plane
    同下标语义。取值时机 = 生成期帧快照:现行链最新权威读数整帧覆盖,不按位合并;
    基线链开局写定一次,此后整局不被覆写。
    """

    plane: int
    seq: list[TokenCell] = field(default_factory=list)


@dataclass
class PlaneNodeLedger:
    """本局 per-plane 节点序列台账 + 逐帧校验的去重/豁免状态。
    宿主 = GameState.plane_node_sequences(非 Field 簿记;经 cw_exec_state.get_node_ledger
    惰性解析;状态容器每局新建天然清零)。
    """

    #: 键 = 位面号(1-based);值 = 节点类型 token 序列,下标 i(0-based)= 该位面第 i+1 轮;
    #: None = 该位次未识别占位,合并时被后续非 None 读数覆盖。每次整行重读时快照写入,
    #: 写入端 = 位面详情采集 / 投资环境选择后重读备战节点行;读端查 seq[round_num - 1]。
    seq_by_plane: dict[int, list[str | None]] = field(default_factory=dict)

    #: 每序列的写入来源('plane_detail' = 位面详情采集 / 'prep_row' = 备战节点行 /
    #: 'transition_row' = 位面过渡屏底部节点行),
    #: 判读侧区分表值的采集通道用(位面详情=彩色渲染态全量,备战行=含 past 遮挡)。
    seq_source: dict[int, str] = field(default_factory=dict)

    #: 位面 → 位面详情底部明文「敌人难度 N」参考值。**只存参考**——生产难度
    #: 主源 = 备战画面敌方难度读数两级管线,本字段供离线交叉核对/缺口排查。
    difficulty_ref: dict[int, int] = field(default_factory=dict)

    #: 投资环境变异窗豁免截止(time.monotonic 时刻;0.0 = 无窗)。窗内查表与
    #: 逐帧校验的不一致不落缺陷台账——环境选择到节点行重读之间节点行正在合法变异。
    #: 写入端:CwScreenInvestEnv 确认前开窗、重读刷新台账后关窗(置 0)。
    env_grace_until: float = 0.0

    #: 已落过缺陷的 (plane, round) 键集(逐帧校验每帧都会跑,同一不一致只落一行)。
    defect_seen: set[str] = field(default_factory=set)


@dataclass
class GameState:
    """局内记录:当前局内状态的唯一一份快照(单例,只描述此刻)。
    写入纪律:op 层一律经 observe/carry/write_prior/write_logic API 写入,
    不直接摸字段;写点以写时刻的单例现引用为基底构造新帧
    (frozen 帧替换——旧 Field 引用保持旧值,持旧引用的读者不被污染)。
    """

    schema_version: int  # 行级版本,无默认值,新局必须显式传入

    # —— 节点 ——
    node: Field[NodeKey] = field(default_factory=Field)          # 当前节点
    # [索引定义] node_path.seq 下标 i(0-based)= 该位面第 i+1 轮(与 PlaneNodeLedger.seq_by_plane 同下标);
    # 取值时机 = 生成期帧快照(整帧覆盖,不按位合并,跨度 = 本位面)。现行链 = 最新权威读数整帧覆盖(策略/环境会中途改写后续节点);
    # 基线链 = 开局写定一次、整局不覆写(开局过渡屏优先,缺席时备战首帧回填);与台账 plane_node_sequences 语义分格,禁互相代读。
    node_path: Field[NodeChain | None] = field(default_factory=Field)          # 现行链(最新权威读数整帧覆盖)
    node_path_baseline: Field[NodeChain | None] = field(default_factory=Field)  # 基线链(开局写定一次,整局不覆写)

    # —— 单位域(含星级与装备)——
    # [索引定义] deployed = 上阵统一槽位视图:front_slots[i] = 前排物理槽 i+1(定长 4),
    # back_slots[j] = 后排物理槽 j+1(动态容量 6-9);空槽 = None 显式;开局 = 4+6 全空槽,首观察覆盖。
    deployed: Field[DeployedView] = field(default_factory=Field)
    bench: Field[BenchView] = field(default_factory=Field)       # 备战席统一槽位视图(capacity 随效果改写;开局初始值每局全新创建即 9 空槽空视图——建立时点确无手牌,开局补给观察覆盖)
    back_layout: Field[int] = field(default_factory=Field)  # 后台格数(值域 6-9:平常 6,宝钻/召唤物扩展,上限 9;>9 域外按 8 格超集运行;开局初始值=6)
    # [索引定义] tracked_account_observed = 席位主账(bench+deployed)的观察确认状态,事件驱动写入。
    # 三态:None = 从未写 = 缺省可信;False = 显式失效(接管/重置/账失效)未锚定,值不可消费;
    # True = reconcile_tracking 对账成功 = 已锚定(唯一锚定写端)。判定读口 = 本模块 tracked_unobserved。
    tracked_account_observed: Field[bool] = field(default_factory=Field)

    # —— 经济与成长 ——
    gold: Field[int] = field(default_factory=Field)              # None=不可读(开局初始值=开局基线值,种子后恒有值,该 None 档生产死化)
    level: Field[int] = field(default_factory=Field)             # 等级(启发式兜底值禁入——非真读走 carried;开局初始值=开局基线级)
    xp: Field[tuple[int, int]] = field(default_factory=Field)    # (当前级已攒,升下一级所需)(同文本两分量成对存;开局初始值=(0,当前级升级所需))
    streak: Field[int] = field(default_factory=Field)            # 带符号:正=连胜/负=连败(开局初始值=0)
    # [索引定义] pending_loss = 败态待清项:上一败掉的战斗类节点引用(LostNodeRef:
    # plane 1 基位面,round_num 位面内 1 基轮),战斗结算失败分支写入、消费后清回 None,
    # 非 supply/reward 节点不消费、败态跨轮保留至下一战斗轮;None = 无待办。
    pending_loss: Field[LostNodeRef | None] = field(default_factory=Field)
    hp: Field[int] = field(default_factory=Field)  # 非真读帧不经 observe(假值防线);写端时序 种子→先验→真读,词缀删除分支经 on_enemy_affixes_logic_write 走 write_prior 先验重算
    level_up_cost: Field[int] = field(default_factory=Field)     # 单击买经验价(None=未读到禁兜底)
    # [索引定义] deploy_cap = 部署容量识别真值(= level + 财富宝钻数,可叠加),
    # 坐标系 = 舞台「X/Y」的 Y;取值时机 = 备战帧观察期快照(双帧一致采信门输出)。
    # 与 back_layout 双存不互推:cap = 识别源,back_layout = 裁决结果,域外态反推会把近似当真值;冲突走缺陷台账。
    deploy_cap: Field[int] = field(default_factory=Field)        # 开局初始值=与 level 种子一致(= level + 财富宝钻数,开局宝钻 0);识别真值观察覆盖
    # [索引定义] team_size_used = 团队规模占用数观察值(舞台「X/Y」的 X):
    # 各单位占用之和(带「占用 2」主角光环且持有者上场 = 单位数 + 1),非单位数;
    # 备战帧快照,与 deploy_cap 同一次读;开局 None,与派生读口 team_size_used_of 两口径并存。
    team_size_used: Field[int | None] = field(default_factory=Field)

    # —— 局级事实 ——
    selected_difficulty: Field[str] = field(default_factory=Field)   # 职级,开局写定恒稳
    game_mode: Field[str] = field(default_factory=Field)             # 对局类型:标准/超频博弈(两屏无建档,接入调用前补档)
    enemy_difficulty: Field[int] = field(default_factory=Field)      # 非单调

    # —— 遭遇选档观测面:结算观测环 = 产结算屏节点的 RoundOutcome 消费子集,
    # 深度 10,同场去重合并;生命周期 = 局,开局清空(relaunch 残留行由写入端 residual 排除)
    settlement_ring: SettlementRing = field(default_factory=SettlementRing)
    # 遭遇经验表:本局全量遭遇行(五/六 Δ 无源档的经验正证据通道;不跨局持久化)
    encounter_log: EncounterLog = field(default_factory=EncounterLog)
    plane_bosses: Field[list[str | None]] = field(default_factory=Field)  # 三位面 boss 名,保位 3 槽;None = 该位面首领名还没读到;接管补采整张名单一起写,不留 None
    active_env: Field[str | None] = field(default_factory=Field)     # 已选投资环境(开局初始值=''=未选择)
    enemy_affixes: Field[list[str]] = field(default_factory=Field)  # 当前词缀名单(≠投资环境;开局初始值=[];写端 = 简报覆写/接管位面详情覆写/获得链删除分支〔敌后破坏失效删 + 退化取尾删〕)
    active_strategies: Field[list[str]] = field(default_factory=Field)   # 持有投资策略名单(品质定序挂建模批;开局初始值=[]未持卡)
    unlocked_experts: Field[tuple[str, ...]] = field(default_factory=Field)  # 本局已解锁入池专家顾问规范名(初始=(),只增不减;专家初始不参与普通商店招募,经投资环境/投资策略/专家邀请函解锁后入商店;写端 = 获得链/装备/条件形态触发三渠道)
    # [索引定义] pending_item_grants = 已登记、未到点发放的定时道具队列,entry =
    # {'env': 来源环境名, 'plane': 位面(1 基), 'round_num': 位面内轮(1 基), 'item': 道具名};
    # 唯一写端 = 获得链登记/到点消费,无观察写端(推算知识,实机局不消费,真值归观察覆盖)。开局 = []。
    pending_item_grants: Field[list[dict]] = field(default_factory=Field)
    # 已获得、待倒计时归零开盒的战利品区倒计时件队列;元素 = (件名, unlock 解锁位),unlock = (位面, 轮次) 1 基字典序。
    # 取值 = 卡获得刻写(生效序位沿日程表步进 open_delay_nodes 步);当前生效序位 ≥ 解锁位即到点弹除。开局初始值 = ()。
    pending_item_opens: Field[tuple[tuple[str, tuple[int, int]], ...]] = field(
        default_factory=Field)
    # 已登记、未到点呈现的策略延时 offer 队列(「N个节点后三选一定品质不可刷新」通道,黄金期货首例);开局初始值 = ()。
    # 元素 = (卡规范名, remaining 剩余节拍),节点边界 tick 递减,remaining <= 0 即到点;实机局不接呈现条目(游戏自己呈现)。
    pending_strategy_offers: Field[tuple[tuple[str, int], ...]] = field(
        default_factory=Field)
    # 已登记、未到点的策略延时发放队列(「N个节点后获得发放物」通道,人才激励首例);开局初始值 = ()。
    # 与 pending_strategy_offers 分域:offer 到点产出 = 选卡屏事件,本族到点 = 状态副本发放写入,消费原语不同不合并。
    # 元素 = (卡规范名, remaining 剩余节拍),节点边界 tick 递减,remaining <= 0 即到点;实机局不接发放条目。
    pending_strategy_grants: Field[tuple[tuple[str, int], ...]] = field(
        default_factory=Field)
    # 佩佩客串(id 331001)离场倒计时队列(策略卡周期离场通道,登记表 = cw_investments.STRATEGY_KECHUAN_LEAVE_GRANTS)。
    # 元素 = (单位 uid, remaining 剩余节拍):uid = 发放刻 env_grant_uid_seq 发的实例号;开局初始值 = ()。
    # remaining 节点边界 tick 递减、<= 0 到点(拿卡节点不计入,首个递减 = 拿卡后第 1 个节点边界);实机局不接弹除条目。
    pending_kechuan_leaves: Field[tuple[tuple[int, int], ...]] = field(
        default_factory=Field)
    # 已完成发放的策略卡条件条目键集合(「首次」一次性标志位,发过不再发);元素 = 规范卡名,或复合键 first_buy_xp#<费用>。
    # 复合键原因:首购经验按费用粒度一发,纯卡名键会让同卡第二费用桶被误短路。
    # 恒稳:局内只追加不删除,卖出/合成使计数回落不回滚已发放;恢复局随快照存续不重发。开局初始值 = ()。
    strategy_conditional_done: Field[tuple[str, ...]] = field(
        default_factory=Field)
    # 绑定型随机角色授予的名字绑定域:键 = 注册表卡规范名,值 = 获得时点采样掷得的绑定角色名;缺键 = 未绑定。
    # 「该角色」按名字绑定:出售/再合成原单位不影响复制发放(desc 无「在场」条件)。
    # live 局零写(掷骰是猜测,假绑定会静默存续且无观察纠偏通道);开局初始值 = {}。
    strategy_char_grant_bindings: Field[dict[str, str]] = field(
        default_factory=Field)
    # 分期金剩余发放条数:键 = 注册表卡规范名,值 = 该卡剩余发金条目数(长期主义「现在及接下来 count 次进新节点每次得 amount 金」);本域只承载「接下来」段。
    # 缺键 = 未持该卡/未初始化;耗尽条目留置 0 不清除;双持姊妹卡各键并存。
    # sim 门控写,live 零写(live 分期发放由游戏自算自显);开局初始值 = {}。
    strategy_gold_next_nodes_left: Field[dict[str, int]] = field(
        default_factory=Field)
    # 策略卡羁绊条件战后发放的武装标记(「激活8个羁绊并完成一场战斗后,进入节点时获得5个随机星徽」——结算拍只评估条件,发放时点在下一节点窗开)。
    # None = 未观察(与未武装同义)/ True = 武装待下一节点窗交付 / False = 已消费。开局不种,初始 None。
    strategy_bond_battle_armed: Field[bool | None] = field(
        default_factory=Field)
    # 策略卡羁绊档位条件发放已发档位一次性标志位(梦境大舞台 252301:战斗中首次激活3/7/10个非独立羁绊,各档首达各发一件)。
    # 元素 = '<卡名>#<档位>' 复合键;局内只追加不删除,降档再回不弹(不回滚已发放);开局初始值 = ()。
    strategy_bond_tier_fired: Field[tuple[str, ...]] = field(
        default_factory=Field)
    # 策略卡条件发放条目已发标记(一卡多条效果条目各自落一次性标志位);元素 = '<卡名>#<条目键>' 复合键。
    # 条目键 = 触发函数模块常量:'faction_count'/'next_reward_node'/'reward_ore'/'p2_boss',随表扩展新条目新常量。
    # 与 strategy_conditional_done 区别:彼域键 = 纯卡名/费用桶形;本域局内只追加不删除,计数回落不回滚已发放。开局初始值 = ()。
    strategy_grants_done: Field[tuple[str, ...]] = field(
        default_factory=Field)
    # 惊喜盒板件 ⏳N 读数(观察域,纯旁路证据;真值 = pending_item_opens 队列,不参与行为分支,永不纠偏队列)。
    # 元素 = 最近一次上报帧的 ⏳ 后数字集(按命中坐标 (x,y) 排序);读到数字整条上报替换现值,读不到不上报(零写,无「空读」形态)。
    giftbox_sight: Field[tuple[int, ...]] = field(default_factory=Field)
    shop_refresh_cost: Field[int] = field(default_factory=Field)     # 刷新费,动态(现场 OCR;免费帧不写,None≠0;开局初始值=刷新基价)
    # 整店锁(锁定后节点切换不自动全刷);None 视读 = 未锁。sim 写端恒 False(动作词表无锁通道,字段先行占位),实机写端待实机补档。
    shop_locked: Field[bool] = field(default_factory=Field)
    # 宝钻计数(UI 可见局内货币);None = 未观察。sim 写端 = 补给带钻分支,实机写端待实机补档。
    diamond_count: Field[int] = field(default_factory=Field)

    # 付费/全量刷新计数不在状态容器字段,留效果账本 ActiveEffectInventory 累计。
    prev_node_spent: Field[bool] = field(default_factory=Field)      # 上节点是否花费(存款回报条件输入,观察需求;开局初始值=False 开局无花费)

    # —— 节点屏刷新计数组 ——
    # 全组 = 剩余语义:屏上「剩余次数」数字即真值,观察 report 摄入为写端(读缺跳写、逐访问覆盖)。
    encounter_refresh_left: Field[int] = field(default_factory=Field)  # 遭遇刷新剩余次数(屏上「剩余次数：N」观察真值,None=未观察;观察写端 = report_screen_encounter_obs,读缺跳写、逐访问覆盖,无开局种子)
    supply_refresh_left: Field[int] = field(default_factory=Field)  # 补给刷新剩余次数(屏上「剩余次数：N」观察真值,None=未观察;观察写端 = report_screen_supply_node_obs,读缺跳写、逐访问覆盖,无开局种子)
    env_refresh_left: Field[int] = field(default_factory=Field)  # 投资环境刷新剩余次数(屏上「剩余次数：N」观察真值;观察写端 = report_screen_invest_env_obs,读缺跳写)
    strategy_refresh_left: Field[dict[str, int]] = field(default_factory=Field)  # 投资策略逐卡刷新剩余次数(键 = 规范卡名 normalize_invest_name 归一,与 STRATEGY_EFFECTS 同键空间;OCR 名经同一函数入键;剩余 ≤0 = 尽)

    # 商店免费刷新剩余次数:三写端 = 入口观察锚定 + 刷新上报扣减 + 效果发放登记(宿主 = cw_effect_inventory)。
    # None 基 = 0 起算,开局无免费次数 = 机制真值。
    free_refresh_left: Field[int] = field(default_factory=Field)         # 商店免费刷新剩余次数(屏上「免费刷新 N」观察真值,None=未观察保守按付费)

    # 轮内新鲜买入账:「本轮已买」名集。值形状 = {'phase': (plane, round_num) | None, 'names': list[str]}(买入动作发出点逐名写入)。
    # phase 失配 = 跨轮整体作废;None = 本局未登记。
    round_fresh_buys: Field[dict | None] = field(default_factory=Field)

    # —— 持久账本组(跨画面保留)——
    # 免战牌不在本组:激活态+剩余次数权威载体 = effect_inventory.remaining_uses,消费走 gs.effects 查询。
    equips: Field[list[str]] = field(default_factory=Field)  # 装备库存(开局初始值=[] 开局真值;写端 = 备战 heavy 装配点、MCP 直调 CwEquipInventoryRefresh、获得链/动作上报效果条目)
    # 已穿装备位置(纯观察审计面,决策面零消费——已穿槽位自 deployed 视图 unit.equips 推导);值 = 件名列表。
    # 键 = 'front:1' 形字符串(row ∈ front|back,slot = 画面物理槽位 1 基,前排 1-4/后排 1-选档 N;tuple 键 JSON 序列化不安全故字符串化)。
    # 取值 = 备战 heavy 观察每入口帧实读覆盖;None = 识别域未就绪。
    occupied_equips: Field[dict[str, list[str]]] = field(default_factory=Field)  # 开局初始值={} 开局真值(无穿戴),观察覆盖
    owned_equip_xy: Field[dict[str, list[tuple[int, int]]]] = field(default_factory=Field)
    # 装备库存坐标伴随域:名 → 格心坐标列表(1080p,同名多条 = 列表多元素);None = 观察域未就绪(反查不到拒单),{} = 真读到空。
    # 决策消费面(穿装记账按坐标反查),与 occupied_equips(审计面)语义不同;陈旧有行为后果(拖错格/错账),禁跨重观察帧复用快照坐标。
    # 只由观察写入(备战装配点/sim 占位同步/MCP 直调刷新),禁策略/动作逻辑写端、禁回填猜值;consumables = 死字段:零读零写,工具件实住 equips,修复待裁。
    owned_equip_cells: Field[list] = field(default_factory=Field)
    # 装备栏逐格伴随读数:占用格列表,按槽位号升序,元素 = {slot, name, cx, cy}(obs/cw_slot_schema.indexed_point_item
    # 形状);slot = 装备栏 1 基槽位号 1..15,name = 那一格东西的名字、空串 = 有东西认不出,cx/cy = 那一格的名义格心
    # (1080p,网格常量值,动作落点用);None = 观察域未就绪,[] = 真读到、装备栏全空。
    # 只由观察写入(备战装配点/sim 占位同步/MCP 直调刷新,与 owned_equip_xy 同一次读、同一个派生入口,两面只差
    # 认不出格的名字表示:这一面空串,给 agent 的读数那一面 'unknown'),禁策略/动作逻辑写端、禁回填猜值;
    # 拖拽以后到下一次读屏之前这份读数是旧的(装备栏每拖一次重排,消费方每用一件前重读屏)。
    # 读口 = owned_equip_cell_at / equip_cells_observed / owned_equip_slots_of / equip_cell_is_unknown(同文件)。
    consumables: Field[list[str]] = field(default_factory=Field)     # 消耗品库存

    # —— 晶矿(不占席)——
    # 域名 spheres 本义即晶矿球,非旧名残留;不能改名(改名即 schema/遥测断档,零收益)。
    spheres: Field[OreSight] = field(default_factory=Field)      # 开局初始值=空读面(晶矿补给在 1-1 进入时点送达,观察覆盖)
    # 晶矿附着奖励:键 'x,y' = 矿身份最新一次观察的 (int(x), int(y)) 拼接字符串(JSON 安全);键随容差配对轨迹重挂,精确键会被检测抖动换键。
    # 取值 = 矿身份首现生成刻,存续至开成摘除/消失清理;写入 = cw_ore_channel.report_spheres_observed + 点击上报摘除。
    # 附着值是随机态猜测,独立成域不进 OreSight.points(spheres 本体是画面真值留观察通道,混进同域会让随机态消费门失灵);策略层禁读。
    ore_rewards: Field[dict[str, OreReward]] = field(default_factory=Field)
    # 声明待兑现队列(逻辑态):元素 = (投资环境规范名, 位面号 1 基, 该位面声明金额卡面直读);开局初始值 = ()。
    # 取值 = 入队检查刻追加、生成刻移除(消费);「已发/未发」不可从 ore_rewards 现值推导(键随点击/清理/重挂消失),本队列是唯一账。
    ore_declared_pending: Field[tuple[tuple[str, int, int], ...]] = field(
        default_factory=Field)
    # 声明已消费标记(逻辑态):元素 = (env, plane),坐标系同 ore_declared_pending;开局初始值 = ()。
    # 幂等守卫:跨备战环重查不重发(op 每环重建,守卫状态只能住本字段);消费刻追加,位面过渡随 pending 同清理。
    ore_declared_done: Field[tuple[tuple[str, int], ...]] = field(
        default_factory=Field)

    # 环境条件发放已发标记(逻辑态):元素 = (env 规范名, 条件键);键形态登记面,新增键形在此登记。局内恒存,「本局首次」整局有效,重查不重发。开局初始值 = ()。
    # 具名键:first_streak/refresh_threshold/interest_threshold/dot_confirm/battle_co_presence;带 # 后载荷键值形:
    # star_grant#<装备名>/boss#<位面>-<轮>/dot_anchor#<位面>-<轮>/dot_battle#<k>/ore_open#<阈值>/bond_tier_<档位>
    env_grants_done: Field[tuple[tuple[str, str], ...]] = field(
        default_factory=Field)

    # 环境发放角色上场锁(逻辑态,实例粒度):元素 = (char_id, uid, 解锁位);解锁位 = 发放刻生效序位沿日程表步进 deploy_lock_nodes 步(1 基字典序)。
    # 守卫 = effective_node_pos(gs) < 解锁位 → 拒上场;匹配键 = uid(char_id 仅披露用),非发放链单位 uid 恒 None 永不匹配。
    # 无 tick 无主动清理:到期 = 生效序位 ≥ 解锁位比对自愈,记录滞留至局终;卖牌/合成消耗被锁张不清理锁记录。开局初始值 = ()。
    env_grant_deploy_locks: Field[tuple[tuple[str, int, tuple[int, int]], ...]] = field(
        default_factory=Field)

    # 环境发放实例号发号计数器:发号 = 现值+1 后写回;恢复局随快照存续,从存续值续号(不与恢复的锁记录 uid 撞号);开局初始值 = 0。
    env_grant_uid_seq: Field[int] = field(default_factory=Field)

    # 损血档位触发累积器(保险 id 130501:「每损失20点小队生命值」按整局累计,发放刻取模、余数跨战结转,无 done 一次性标志位)。
    # 计的是战斗结算 hp 写值差(保底截断后真值,非结算面值);None = 未初始化(函数侧按 0 防御)。开局初始值 = 0。
    strategy_hp_loss_accum: Field[int] = field(default_factory=Field)

    # 刃锻特权化剩余生效次数(锻冶专家:刃次数账权威版本;「耗尽后可充能」,与免战牌 effect_inventory.remaining_uses「用尽即效果离场」契约不同,不骑效果账本)。
    # 穿报刃锻特权化每变换 1 件 −1,获得链计数钩子达扩次阈值充能 +1。开局初始值 = 缺省 1。
    forge_privilege_charges_left: Field[int] = field(
        default_factory=lambda: Field(1))
    # 刃锻特权化装备获得计数器:本局经获得原语 gain_equipment 净新增入栏件数,达 FORGE_PRIVILEGE_GAINS_PER_CHARGE 整倍数触发充能。
    # 仅获得原语写入计数:刃离场期获得不计数;合成/变异/特权化替换件不经原语不计;好运令牌回执桥直写不经原语(已知漏计差集)。开局初始值 = 0。
    forge_privilege_gained_count: Field[int] = field(
        default_factory=lambda: Field(0))

    # [索引定义] 逐位面节点序列场:键 = 位面 1 基(恒 {1,2,3}),值 = 节点类型序(NODE_KINDS 词表);
    # 取值时机 = 环境注册刻落全量 + 策略卡改写刻整表覆盖(一局至多一次,后写赢);None = 未注册态,回退默认表。
    node_seq_by_plane: Field[dict[int, tuple[str, ...]] | None] = field(
        default_factory=Field)

    # —— 交互状态 ——
    prep_substate: Field[str] = field(default_factory=Field)     # 分类子态四档(恢复锁定=会话推断档,零现役写入方——锁定承载在对局流程态 Match.locked_resume)
    event_overlay: Field[str | None] = field(default_factory=Field)  # 'none'=确认无浮层;None=没读到(双义禁令)
    # 合成确认浮层(备战画面拖一件装备到另一件上弹出的确认条)读数,三档:dict = 浮层在场(ok_xy/cancel_xy = ✓/✕ 按钮中心)、
    # 'none' = 本帧确认无浮层、None = 未观察——不以 None 表示无浮层(observe 拒绝写 None,且会把没读到误判成有浮层)。
    # 写入端只有观察上报一个;歧义态/配不成对/商店开着的帧不写,留着的是上一帧旧值。
    synthesis_overlay: Field[dict | str | None] = field(default_factory=Field)

    # 备战席溢出告警:横幅「备战席已满」在场 = 存在未安置溢出件(角色或占席道具),此刻出战点击被游戏忽略,先卖腾位再出战。
    # 取值时机 = 备战 heavy 观察每入口帧实读覆盖。双写端:观察 heavy 写 + 获得链席满溢出落位直写 True;
    # 卖出溢出分支落地后直写 False(推算消亡,下帧实读覆盖)。
    overflow_warning: Field[bool] = field(default_factory=Field)     # 开局初始值=False 无溢出(真值观察覆盖)
    # 溢出位(建档 area「区域-溢出角色」)上的溢出件身份:角色 char_id 或占席道具名(判据 = cw_investments.BENCH_ITEM_NAMES)。
    # '' = 溢出位无卡或身份未识别(与 overflow_warning 配对:True ∧ '' = 有件未识别)。
    # 双写端:观察 heavy + 获得链席满溢出落位直写;溢出卖出分支落地后直写 ''(入位消费)。
    overflow_card: Field[str] = field(default_factory=Field)     # 开局初始值='' 无溢出(真值观察覆盖)

    # 左上角奇兽花园横幅的整份读数字典 {present, layout, capacity, slots, energy, bar, overflow}:
    # 横幅不在场的帧报 present=False 的字典,不是 None(在场性是读数的一部分);备战 heavy 观察每入口帧实读覆盖。
    # 商店开着不读(不写,保上一帧现值);开局不播种(首帧前应为 None)。
    chimera_garden: Field[dict | None] = field(default_factory=Field)

    # overlay 登记簿记宿主:pending 队列 + 触发簿记,值载体与访问口单一源 = kernel/cw_overlay_register.py
    screen_changes: ScreenChanges = field(default_factory=ScreenChanges)
    # —— 节点序列探针簿记宿主(非 Field;宿主,
    # 成员与访问纪律见 :class:`NodeBooks` 类注)——
    node_books: NodeBooks = field(default_factory=NodeBooks)

    # 帧触发代次双槽:分别记最近一次备战域/商店域状态容器观察写点,两槽互不相干禁合并。
    # 值域 'full'|'view'|'none',缺省 'none';消费协议 = 读后即清 'none'(防同帧重复刷新)。
    frame_class_prep: str = 'none'
    frame_class_shop: str = 'none'
    # 锚定标志:本局是否已完成首次成功的备战 heavy 锚定(屏幕真值写回成功),粘性位无复位,缺省 False。
    # 置位写点 = reconcile_tracking 写 tracked_account_observed=True 的同点;读口 = prep_anchored_of(session)。
    prep_anchored: bool = False

    # 商店随机态重开信号:None = 无信号;非 None = 商店有未处理的间谍随机态新牌面(重开读真牌面而非重新发牌),
    # 值 = 置位时点的生效节点序位(代次戳)。边界清扫只清真旧源(戳 ≠ 当前生效序位)——信号可能恰在进入新节点的同一次 advance 内置位,
    # 按「节点号变化即清」会把新牌面误清。清位 = 重开位消费后(戳随信号归 None);禁用商店 unknown 形态承载随机态。
    shop_randomized_pending: NodePos | None = None

    # 商业间谍 spy_shop_refresh 状态副本声明(WorldDecl)待消费队列。写端唯一 = 升级值变更回调 spy 分支,
    # 只在模拟器装配时写入(live 不构造,防队列陈积被误读);消费点双处、取走即清:买经验上报尾 + 模拟器 advance 尾统一排空。
    # 队列非单值槽:同一推进栈内双跨级各产一笔声明,单值槽会覆盖丢笔;动作间隙队列恒空。
    pending_levelup_world_decls: list[WorldDecl] = field(default_factory=list)

    # 局级节点序列台账 PlaneNodeLedger:seq_by_plane 键 = 1 基位面号,序列下标 0 基 = 该位面第 i+1 轮。
    # 访问单一源 = cw_exec_state 三访问函数(get_node_ledger / ledger_node_type / ledger_update_plane),读写禁直摸本字段。
    plane_node_sequences: PlaneNodeLedger = field(
        default_factory=PlaneNodeLedger)

    # —— 画面附加域(当前画面的 payload,非当前画面=None,例外)——
    shop: Field[ShopPayload | None] = field(default_factory=Field)
    encounter: Field[EncounterPayload | None] = field(default_factory=Field)
    supply: Field[SupplyPayload | None] = field(default_factory=Field)
    # 选择族动作化 payload 槽(现役无写无读,写端接入调用待落地)
    invest_strategy_opts: Field[list[str] | None] = field(default_factory=Field)
    invest_env_opts: Field[list[str] | None] = field(default_factory=Field)
    # 补给/投资环境/投资策略三屏的选项坐标伴随域:下标 = 0 基画面卡位序(左→右),与名字域同长同序,
    # 动作 op 取第 slot 个(slot 1 基,先减 1),取值时机 = 本帧观察快照。这三屏候选点击位置没在画面档建档,坐标只能随观察上报;模拟局恒 None。
    # 写端 = 各屏观察上报函数(与名字域同一次调用一并写);坐标域为 None = 对局状态没就绪,带原因失败。
    supply_opts_xy: Field[list[tuple[int, int]] | None] = field(default_factory=Field)
    invest_env_opts_xy: Field[list[tuple[int, int]] | None] = field(default_factory=Field)
    invest_strategy_opts_xy: Field[list[tuple[int, int]] | None] = field(default_factory=Field)
    # 投资策略候选的分组(分组形态):元素 (组标题, 组内卡位),组按画面从左到右,卡位 1 基、与 invest_strategy_opts 同编号;
    # 取值时机 = 本帧观察快照。None = 未观察/离屏;() = 观察到了、不分组。选右组里任意一张 = 整组生效,
    # 动作上报按它展开;所以它和名单同属一屏、离屏同清。
    invest_strategy_groups: Field[tuple[tuple[str, tuple[int, ...]], ...] | None] = field(default_factory=Field)
    # 奇兽花园选择面板读数(观察写端唯一,零逻辑写端):元素自带 1 基物理卡位 slot(对应 chimera_opts[slot - 1]),
    # 取值时机 = 本帧观察快照,值 = ChimeraOption(名字原文 + 效果原文 + 点击坐标)。
    # 三态:None = 未观察/离屏;候选空读缺不写;已观察整表覆盖。
    chimera_opts: Field[list[ChimeraOption] | None] = field(default_factory=Field)
    chimera_panel_kind: Field[str | None] = field(default_factory=Field)   # 'recruit' | 'item'
    chimera_refresh_left: Field[int | None] = field(default_factory=Field)  # None = 画面无刷新区
    chimera_selected: Field[bool | None] = field(default_factory=Field)     # 是否已有选中卡
    # 梦境交织共舞弹窗读数(观察写端唯一,零逻辑写端):dream_dance_opts 元素自带 1 基物理卡位 slot(对应 dream_dance_opts[slot - 1]),
    # 与策略器输出、动作词表 param.slots 同坐标系。dream_dance_selected_slots = 带「已选择」标记的候选 1 基槽位集(升序);
    # 选择事实零逻辑写端,下一帧重读标记,不自己攒账。
    dream_dance_opts: Field[list[DreamDanceOption] | None] = field(default_factory=Field)
    dream_dance_selected_slots: Field[tuple[int, ...] | None] = field(default_factory=Field)
    dream_dance_ready: Field[bool | None] = field(default_factory=Field)    # 确认钮可点(红提示条不在场)
    # 机心巧匠改装弹窗读数(观察写端唯一,零逻辑写端):machinist_module_opts 元素自带 1 基物理卡位 slot
    # (对应 machinist_module_opts[slot - 1]),取值时机 = 本帧观察快照。machinist_module_selected_slot = 已选候选 1 基槽位号
    # (卡底白描边几何判定,None = 没选或描边漏检);选择事实零逻辑写端,下一帧重读描边,不自己攒账。
    machinist_module_opts: Field[list[MachinistModuleOption] | None] = field(default_factory=Field)
    machinist_module_selected_slot: Field[int | None] = field(default_factory=Field)
    machinist_module_ready: Field[bool | None] = field(default_factory=Field)  # 确认钮可点(红提示条不在场)
    planner_opts: Field[list[PlannerOption] | None] = field(default_factory=Field)
    star_tome_opts: Field[list[str] | None] = field(default_factory=Field)
    box_card_names: Field[list[str] | None] = field(default_factory=Field)
    # 选项坐标伴随域两槽(各伴随同名去 _xy 的名字域 star_tome_opts / box_card_names):键 = 名字域列表下标 idx
    # (0 基,左→右,与动作词表 param.idx 同坐标系零换算),值 = (x, y) 1080p;取值时机 = 观察期快照,动作执行期恒稳禁现读。
    # 写端 = 观察上报与名字域同一次调用一并写;接入调用未落地前恒 None。
    star_tome_opts_xy: Field[list[tuple[int, int]] | None] = field(default_factory=Field)
    box_card_names_xy: Field[list[tuple[int, int]] | None] = field(default_factory=Field)
    # —— 专家邀请函槽(写端 = 画面 handler 写槽,消费 = flow 零参入口
    #    expert_invite)——
    expert_invite: Field[ExpertInvitePayload | None] = field(default_factory=Field)
    # 开拓商店三字段(写端唯一 = 观察上报,零逻辑写端):买完补位是随机的,推算写「待补位」会在下帧观察制造假失配。
    # balance = 开拓力余额,spent = 本局累计消费进度(帕姆王「N/500」的 N);None = 本局还没读到过,读不到不写沿用旧值。
    # cards = 商品池定长 4,下标 0 基画面槽序,元素自带 1 基 slot = 画面档「商品卡-N」的 N;不存坐标,点击点由动作 op 按画面档直算。
    train_shop_balance: Field[int | None] = field(default_factory=Field)
    train_shop_cards: Field[list[dict] | None] = field(default_factory=Field)
    train_shop_spent: Field[int | None] = field(default_factory=Field)

    # 幕后茶歇/茶歇对话/主角光环选择观察域:各 xy/preview 域与同名去 _xy 的名字域同构同序,键 = 名字域列表下标 idx
    # (0 基画面物理序),值 = (x, y) 1080p,取值时机 = 观察期快照,动作执行期恒稳。三态:None 未观察 / 读缺跳写
    # (读到空与未读到同判,不设空列表态)/ 整表覆盖。aura_select_opts 走观察标准化门(注册表 svc.spot_lights),茶歇两域不适用。
    tea_break_opts: Field[list[str] | None] = field(default_factory=Field)
    tea_break_opts_xy: Field[list[tuple[int, int]] | None] = field(default_factory=Field)
    adventure_partner_name: Field[str | None] = field(default_factory=Field)
    adventure_card_opts: Field[list[str] | None] = field(default_factory=Field)
    adventure_card_opts_xy: Field[list[tuple[int, int]] | None] = field(default_factory=Field)
    aura_select_opts: Field[list[str] | None] = field(default_factory=Field)
    # 中央主角槽显示的角色规范名(与 Unit.char_id 同注册表):「槽里现在是谁」,观察每帧现读,确认前就可读;
    # 与 chosen_aura/aura_slot(确认点击后动作上报写)是两个阶段——那两个 = 「最终定了谁」。None = 空槽/没认出,读缺不写。
    aura_protagonist: Field[str | None] = field(default_factory=Field)
    # 被选中的光环卡位,1 基画面物理序(1 = 左卡;右卡这一版读不出)。三态:None = 没选中/右卡选中/离屏清场,1 = 左卡选中。
    # 观察上报每帧整写(None 也写——上一帧选中的卡这一帧可能已被换掉);读端 = 选光环动作 op(防反选)。
    aura_selected_slot: Field[int | None] = field(default_factory=Field)

    # 主角光环归属标记:值 = 光环持有者的前排物理槽号,1 基(= DeployedView.front_slots 下标 + 1,建档「前排-N」同序)。
    # None = 未观察/失读保旧值(识别面只有前排四槽,主角落后排可能携带跨位面陈值);写端 = 观察 + 动作上报(后排持有者不写)+ 回滚写回。
    aura_slot: Field[int | None] = field(default_factory=Field)
    # 选中的主角光环标准名(注册表 = svc.spot_lights,与 aura_select_opts 同名单),选择落地事件驱动写(非逐帧),位面重选覆盖写。
    # None = 未选/未记(接管局/恢复局恒 None)。光环被其他效果改主或重选(替罪羊/领猎人/意志传承)无写端,值可能陈旧。
    chosen_aura: Field[str | None] = field(default_factory=Field)
    # 盗火行者「可转化」标记观察值:白厄在上阵的前排或后排时,他卡片上部的紫色发光标记在不在
    # (True = 这个备战阶段还能把 1 个角色转化为火种;False = 已经转化过;None = 未观察)。
    # 写端 = 备战观察(obs/cw_convert_marker);白厄不在场上、合成特效期间、商店开着时不写保旧值:消费前先看 deployed 里有没有白厄。
    phainon_convert_ready: Field[bool | None] = field(default_factory=Field)

    # 十事件屏选择结果:chosen_* 由选择 handler 单次逻辑写入;遭遇例外 = 动作侧即时上报发出即写,兑现后清(单次消费)。
    chosen_encounter: Field[tuple[int, str] | None] = field(default_factory=Field)   # (难度档,奖励文本)
    # 遭遇奖励兑现记录:最近一次伤害达标兑现的遭遇所选值,单槽逐遭遇覆盖;None = 本局未兑现过。
    # 写端 = 结算兑现回调 claim_encounter_reward,兑现即清 chosen_encounter;数值不直写防双源(金币真值 = settle_truth,随机4费 = bench 观察)。
    encounter_reward_claimed: Field[tuple[int, str] | None] = field(default_factory=Field)
    chosen_supply: Field[tuple[str, tuple[str, ...]] | None] = field(default_factory=Field)  # (角色,装备名列表;y 序;带钻与否自列表派生)
    # 补给未选列快照(打捞人才库族「获得上一阶段未选列」的发源域):最近一次补给选定时刻的未选列 = 终屏列 − 选定列。
    # 元素 = SupplyOption,列表序 = 画面物理列序(左→右)0 基,取值时机 = 执行期快照(阶段内刷新重掷以选定时刻终屏为准);
    # None = 无未选定案(未记录/已消费);按列身份计数不按内容去重;双消费端先到即清,消费后写回 None。
    unchosen_supply: Field[tuple[SupplyOption, ...] | None] = field(default_factory=Field)
    chosen_hack: Field[str | None] = field(default_factory=Field)       # 骇入策划(暂无画面建档)
    chosen_expert: Field[str | None] = field(default_factory=Field)     # 专家邀请函
    chosen_tome: Field[str | None] = field(default_factory=Field)       # 星徽秘典弹窗卡名
    chosen_equip: Field[str | None] = field(default_factory=Field)      # 装备三选一(暂无画面建档)

    # 特殊规则演化状态(纯逻辑态,写端 = 动作报告)。银狼LV.999 当前费用档,值域 {3,4,5},
    # 写端 = pick_planner 升费分支 / deploy_move 上阵变费分支;None = 未触发任何变换,语义档 = 起始 3 费;
    # 同名即同档——全场同档,无 per-unit 维度。
    lv999_cost_tier: Field[int] = field(default_factory=Field)

    # 飞光·映月赋予型景元当前费用档(镜流 2 星→景元 3 费、3 星→5 费),值域 {1,3,5};纯逻辑态无观察写端。
    # 写端 = 策略卡效果体拿卡拍初始写 1 + 合并升星入口(镜流 2★→3 / 3★→5,只升不降);None = 未拿卡,语义档 = 起始 5 费。
    # 同名即同档(全场同档,含商店在架卡)。与 lv999_cost_tier 角色互斥、值域与写端族不同,后继读档点禁误并两字段。
    yingyue_cost_tier: Field[int] = field(default_factory=Field)

    # —— 结算(战斗后真值覆盖的数据源)——
    settlement: Field[Settlement | None] = field(default_factory=Field)
    hp_floor_triggered: Field[bool] = field(default_factory=Field)   # hp 保底触发事件位(纯观察登记,无判据载体)
    # 死亡救援一次性标志位(藏一手),坐标系 = 当前局全程恒稳跨节点;写点唯一 = take_strategy_death_save。
    # None = 未判定(开局不种——种子 False 会把「未判定」伪装成「已判定未触发」);消费门 None/False 放行、True 拒绝。
    # live 恒 None(live 零写零消费)。
    strategy_death_save_used: Field[bool] = field(default_factory=Field)
    # 完胜判定改写瞬时位(策略卡「视为完美通关」,坐标系 = 当前场战斗结算):True = 本场救援改写生效
    # (胜利∧损血∧徽携带∧配额>0);False = 判定不成立/不判定;None = 本局尚无判定执行(开局不种,防把未判定伪装成已判定)。
    # 写点唯一 = check_strategy_perfect_rescue(改写先于完胜判据执行);sim 结构性休眠恒 False;非持久,每次结算重写。
    settlement_perfect_rescue: Field[bool] = field(default_factory=Field)

    # 逻辑态派生域与画面上下文域的写点准入:上下文对与顶栏原文唯一写点 = observe_screen_context(观察层);
    # node_pos 写点 = 两态生命周期(锚定态 observe_node_anchor 直写 / 推进态 report_node_advance 写 logic);其余渠道写入 = 越格。
    prev_screen: Field[str] = field(default_factory=Field)       # 上一次分派观察的画面标识(开局前 '')
    current_screen: Field[str] = field(default_factory=Field)    # 最近一次分派观察的画面标识(派生规则输入面)
    # 备战帧顶栏原始文本(如「备战阶段 1-3」OCR 原文)。观察层字段:只落画面原始读数,禁写派生值
    # (序键走两态生命周期,原文才是观察层)。原文缺读 = 不写(禁猜);取值时机 = 备战帧观察期快照。
    top_bar_raw: Field[str] = field(default_factory=Field)
    # 节点序位 (位面, 轮) 二元素整数元组,1 基(cw_node_schedule.NodePos,节点身份唯一表示;字典序 = 序列全序)。
    # 两态序键:锚定态(observe_node_anchor 直写)解锁下一次终结动作上报;推进态(report_node_advance 写)等观察锚定翻态。
    # 生效序读口 = effective_node_pos(派生计算,非存储字段);None = 未定(开局/恢复局首锚定前)。
    node_pos: Field[tuple[int, int]] = field(default_factory=Field)

    # 动作执行回执的滚动窗:list 下标 i = 第 i 条存活回执,先进先出,
    # 容量 = RECEIPTS_WINDOW_CAP;唯一写点 = note_action_receipt。
    receipts: Field[list[dict]] = field(default_factory=Field)

    # 终局行载荷(MatchFinal):一段一行,恢复局跨段 = 多行,game 级聚合取
    # 段序末行;None = 本段未收束。唯一写点 = write_match_final。
    match_final: Field[MatchFinal | None] = field(default_factory=Field)

    # 持续型效果账本:不走 Field 封装,session 级可变账本,
    # 不参与 frozen 帧替换(帧替换管观察/逻辑字段)。
    effects: ActiveEffectInventory = field(default_factory=ActiveEffectInventory)

    # ---- 工程结构(非 Field,关键结构 + 心跳观察者)----
    # 域粒度版本映射(缺域键 = 该域未建模)。
    gs_schema: dict[str, int] = field(
        default_factory=lambda: dict(DEFAULT_GS_SCHEMA))
    # 帧观察完整度标注(full/view/none)——消费即清,不当停更哨兵。
    frame_obs: FrameObsLevel = 'none'
    # 节点开头收入窗口:节点推进落账后置位,首个带金币读数的帧经
    # take_boundary_income_due 取走(读一次即清);期间收到回执字段以外的
    # 逻辑动作族字段写入即作废。
    gold_boundary_due: bool = False
    # 心跳载体:写点序号,只增不减(停更检测哨兵)。
    write_seq: int = 0
    # [索引定义] 本 run 已见最大生效节点序位((位面,轮) 元组键):派生规则
    # 推进去重键的 run 内载体——同序位恰推进一次,后到分支同序零推进;
    # 单调推进,None = 本 run 尚无派生推进。
    node_hist_pos: tuple[int, int] | None = None
    # [索引定义] 链 diff 两帧确认门的待确认候选:上一 clean 备战帧相对基线
    # 的差异链快照,下一 clean 帧读数一致才落 chain_diff 行(单帧翻转不产行);
    # None = 无待确认候选。
    node_path_diff_pending: NodeChain | None = None
    # 段级时长基准(局终 duration_s 自算):状态容器创建时刻的 monotonic 读数
    # (恢复局跨段 = 各段各有起点)。
    created_monotonic: float = 0.0
    def __post_init__(self) -> None:
        """构造守卫:schema_version 正整数 + Field 冻结不变式断言(帧替换语义的结构前提,破即构造炸错不静默)。"""
        if not isinstance(self.schema_version, int) or self.schema_version <= 0:
            raise ValueError('schema_version 必须为正整数(§3.7.1)')
        if not self.created_monotonic:
            object.__setattr__(self, 'created_monotonic', time.monotonic())
        probe = Field(value=None)
        try:
            probe.value = 1  # type: ignore[misc]  # 刻意触发冻结守卫
        except dataclasses.FrozenInstanceError:
            pass
        else:
            raise RuntimeError('Field 必须保持 frozen(§2.4 帧替换语义被破坏)')

    # —— 只读属性(读时现算的派生量,不落字段)——

    @property
    def board(self) -> _BoardValue:
        """上阵羁绊计数(羁绊名 → 人数),**读时按上阵行现算,不落字段**:算法单一源 = ``cw_bond_equips._recount_board``,输入 = 前排 + 后排全子表(:func:`deployed_rows_of_view`,后排第 7–9 格在内)。
        本属性没有 setter、也不是数据类字段,写入口按字段名找不到它(可算出来的不存储);上阵字段没写过时返回 ``{}``。
        取值时机 = 每次读都重算,没有缓存;board 自己没有来源标记,要用它做确定决策先查 ``deployed`` 的来源。
        """
        from sr_od.application.currency_war.kernel.cw_bond_equips import (
            _recount_board,
        )
        view = self.deployed.value
        if view is None:
            return _BoardValue(value={})
        front, back = deployed_rows_of_view(view)
        return _BoardValue(value=_recount_board([*front, *back]))

    # —— 写入 API(op 层经此写,不直接摸字段)——

    def _field_name(self, target: Field) -> str:
        """现引用 → 字段名(身份匹配)。传非本单例的字段实例 = 调用错,
        显式炸错(禁静默写丢)。"""
        for f in dataclasses.fields(self):
            if getattr(self, f.name) is target:
                return f.name
        raise KeyError('target 不是本 GameState 的字段现引用'
                       '(须传 gs.xxx;跨单例引用 = 写丢事故)')

    def _swap(self, name: str, new_field: Field, *,
              sig: ChannelSig,
              note: str = '') -> None:
        """帧替换写点 + 版本 id 分配 + 状态流水行装配(分配与状态变更同临界区,先变更后落行,同一函数内)。
        sig = 显式渠道签名必填;note = 可选行注记(结算事实等语义)。
        金币边界收入窗口在此作废:逻辑动作族字段写入落到回执以外的字段 = 推进落账后已有别的上报。
        """
        old = getattr(self, name)
        same_value = old.value == new_field.value
        if self.gold_boundary_due and name != 'receipts' \
                and sig.family == 'logic_action':
            self.gold_boundary_due = False
        setattr(self, name, new_field)
        self.write_seq += 1
        if _STATE_JOURNAL_SINK is None:
            return
        try:
            run_id = _current_run_id_safe()
            if not run_id:
                return   # 局外写入拒绝:不写假行,诚实缺失
            _journal_emit({
                'v': self.write_seq,
                'ts': datetime.now().isoformat(timespec='seconds'),
                'run_id': run_id,
                'row': 'write',
                'field': name,
                'after': _json_safe(new_field.value),
                'same_value': bool(same_value),
                'state': self.full_state_snapshot(),
                'sig': sig.to_json(),
                'note': note,
                'evidence_refs': [],
            })
        except Exception as e:  # noqa: BLE001  记录层 best-effort,不毒化写入链
            log.debug(f'[cw-gs] journal row skip: {e}')

    def note_obs_event(self, event: str, field_name: str, observed: Any, *,
                       sig: ChannelSig,
                       verdict: str = '', obs_phase: str = '',
                       evidence_refs: list | None = None) -> None:
        """观察事件行(行型 2;**零状态变更**的观察证据):同流、占版本、内嵌当时 state,不触任何 Field。
        event 词表 = :data:`OBS_EVENT_EVENTS` 封闭集(arbitrate|miss|popup|chain_diff),集外显式炸错;sig = 渠道①签名必填。
        """
        _validate_sig(sig, ('obs',))
        if event not in OBS_EVENT_EVENTS:
            raise ValueError(
                f'obs_event 事件 {event!r} 集外(封闭集 = {OBS_EVENT_EVENTS};'
                f'§3.2.3 行型 2 产生面登记清单,硬约束 2 同纪律)')
        if _STATE_JOURNAL_SINK is None:
            return
        try:
            run_id = _current_run_id_safe()
            if not run_id:
                return   # 局外写入拒绝
            self.write_seq += 1   # 占版本(无状态变更;v3.1-N1)
            _journal_emit({
                'v': self.write_seq,
                'ts': datetime.now().isoformat(timespec='seconds'),
                'run_id': run_id,
                'row': 'obs_event',
                'event': event,
                'field': field_name,
                'observed': _json_safe(observed),
                'verdict': verdict,
                'obs_phase': obs_phase,
                'state': self.full_state_snapshot(),
                'sig': sig.to_json(),
                'note': '',
                'evidence_refs': list(evidence_refs or []),
            })
        except Exception as e:  # noqa: BLE001  记录层 best-effort,不毒化写入链
            log.debug(f'[cw-gs] obs_event row skip: {e}')

    def current_version(self) -> int:
        """策略侧版本读口(读不写、不占版本)= 已分配的最大版本号(write_seq 现值,亦是心跳哨兵载体)。"""
        return self.write_seq

    def full_state_snapshot(self) -> dict:
        """写入后完整 state 快照(自足行的行内 state;JSON 安全化 + 序列化规范化——effects 按 spec id 排序,同态同形)。
        含 values(非 None 字段值;另有现算键 ``board`` = 按同一快照里上阵行算出的羁绊计数,上阵字段有值时才带)/ prov(非默认来源注记;不含 board,它没有来源标记,来源看 ``deployed``)/ effects(就地可变域整窗)/ 工程结构。
        """
        values: dict[str, object] = {}
        prov: dict[str, dict] = {}
        for f in dataclasses.fields(self):
            val = getattr(self, f.name, None)
            if not isinstance(val, Field):
                continue
            if val.value is not None:
                values[f.name] = _json_safe(val.value)
            if val.source != 'observation' or val.evidence is not None:
                prov[f.name] = {'source': val.source, 'evidence': val.evidence}
        if 'deployed' in values:
            # 羁绊计数不是字段,快照里带一份现算值(values['board']),
            # 读快照的人不用自己重算。
            values['board'] = dict(self.board.value)
        effects = sorted(
            ({
                'spec_id': str(getattr(e.spec, 'id', '')),
                'spec_name': str(getattr(e.spec, 'name', '')),
                'source': getattr(e, 'source', ''),
                'acquired_key': _json_safe(getattr(e, 'acquired_key', None)),
                'remaining_nodes': getattr(e, 'remaining_nodes', None),
                'remaining_uses': getattr(e, 'remaining_uses', None),
                'counters': dict(getattr(e, 'counters', None) or {}),
            } for e in self.effects.entries),
            key=lambda d: d['spec_id'])
        return {
            'schema_version': self.schema_version,
            'values': values,
            'prov': prov,
            'effects': effects,
            # 装备效果进度侧栏快照(effects 逐条序列化不含侧栏):键 =
            # (装备名,装备者) 串接为「装备名|装备者」;空侧栏 = 空 dict。
            'equip_progress': {f'{k[0]}|{k[1]}': v
                               for k, v
                               in self.effects.equip_progress.items()},
            'frame_obs': self.frame_obs,
            'write_seq': self.write_seq,
            'node_hist_pos': _json_safe(self.node_hist_pos),
            'gs_schema': dict(self.gs_schema),
        }

    def observe(self, target: Field, value: Any, *,
                evidence: str | None = None,
                sig: ChannelSig,
                note: str = '') -> None:
        """观察写入:亲眼看,覆盖旧值(observation)。
        value=None 拒绝(失读不是观察值,走 :meth:`carry` 或画面附加域 :meth:`leave_screen`;字段一旦有过正式值任何失读不得清成 None)。
        覆盖 logic 来源值且失配 → 先过未知格吸收(:func:`_absorb_unknown_slots`,bench / deployed 带未知格的差异不算真失配,只留证据),再过行内重排吸收(:func:`_absorb_slot_reorder`,deployed)与装备库存纯重排吸收(:func:`_absorb_inventory_reorder`,equips),都不命中才三分流处置(:func:`_route_logic_mismatch`;失配默认失配告警停机,MCP 这条路上只告警不停机)。覆盖 logic_rand 来源值且差异 → 预期内(随机效果落地,非 bug):只落 ``logic_rand_outcome`` 台账行,覆盖照常 = 随机结果采新。sig = 渠道①签名必填;note = 可选行注记。
        """
        if value is None:
            raise ValueError('observe 不接受 None(§2.2:失读走 carry/'
                             'leave_screen,禁清正式值)')
        _validate_sig(sig, ('obs',))
        name = self._field_name(target)
        if target.source == 'logic_rand' and target.value is not None \
                and target.value != value:
            # 逻辑随机态被观察覆盖且值不同 = 随机效果落地,预期内非 bug:
            # 不进失配三分流,只落台账行;值相等 = 零新信息不产行。
            _emit_defect(field_name=name, expected=target.value,
                         actual=value, evidence=evidence, sig=sig,
                         logic_evidence=target.evidence,
                         kind='logic_rand_outcome')
        elif target.source == 'logic' and target.value is not None \
                and target.value != value:
            absorbed, filled = self._absorb_unknown_slots(
                name, target, value, evidence, sig)
            if absorbed:
                pass   # 带未知格的差异已吸收(台账行已落),覆盖照常 = 采观察值
            elif self._absorb_slot_reorder(name, target, filled,
                                           evidence, sig):
                pass   # 行内纯重排吸收已落台账行,覆盖照常 = 采新
            elif self._absorb_inventory_reorder(name, target, filled,
                                                evidence, sig):
                pass   # 装备库存多重集纯重排吸收已落台账行,覆盖照常 = 采新
            else:
                _route_logic_mismatch(field_name=name, expected=target.value,
                                      actual=filled,
                                      observed_evidence=evidence,
                                      logic_evidence=target.evidence, sig=sig)
        self._swap(name, Field(value=value, source='observation',
                               evidence=evidence),
                   sig=sig, note=note)

    def _absorb_unknown_slots(self, field_name: str, target: Field, value: Any,
                              observed_evidence: str | None,
                              sig: ChannelSig) -> tuple[bool, Any]:
        """未知格吸收(bench / deployed 专属),返回 (是否吸收, 填好的观察值)。
        推算值里有未知格 → 落 logic_with_unknown_mismatch 台账行,吸收(推算本身可能就是错的,和 bug 分不清)。
        只有观察值里有未知格 → 用推算值同一格的内容填上;填完相等落 unknown_slot_masked 行并吸收,不等不吸收。
        观察值的未知格落在推算值的格数之外(后排扩档那一帧) → 推算值对它没有意见,落 unknown_slot_masked 行并吸收,不论相不相等。
        规则出处 game-state.md §6。"""
        if field_name not in ('bench', 'deployed'):
            return False, value
        if _unknown_slot_anchors(field_name, target.value):
            _emit_defect(field_name=field_name, expected=target.value,
                         actual=value, evidence=observed_evidence, sig=sig,
                         logic_evidence=target.evidence,
                         kind='logic_with_unknown_mismatch')
            log.info('[cw][gs] 推算值带未知格,差异只留证据不下结论:'
                     f'{field_name} 逐格差异 '
                     f'{_slot_diff_text(field_name, target.value, value)}'
                     '(logic_with_unknown_mismatch 留证)')
            return True, value
        if not _unknown_slot_anchors(field_name, value):
            return False, value
        if _unreachable_unknown_anchors(field_name, target.value, value):
            _emit_defect(field_name=field_name, expected=target.value,
                         actual=value, evidence=observed_evidence, sig=sig,
                         logic_evidence=target.evidence,
                         kind='unknown_slot_masked')
            log.info('[cw][gs] 观察值里的未知格在推算值的格数之外,差异只留证据不下结论:'
                     f'{field_name} 逐格差异 '
                     f'{_slot_diff_text(field_name, target.value, value)}'
                     '(unknown_slot_masked 留证)')
            return True, value
        filled = _fill_unknown_slots(field_name, target.value, value)
        if filled != target.value:
            return False, filled
        _emit_defect(field_name=field_name, expected=target.value,
                     actual=value, evidence=observed_evidence, sig=sig,
                     logic_evidence=target.evidence,
                     kind='unknown_slot_masked')
        log.info('[cw][gs] 观察值里的未知格按推算值同一格填上后相等,'
                 f'覆盖照常:{field_name}(unknown_slot_masked 留证)')
        return True, value

    def _absorb_slot_reorder(self, field_name: str, target: Field,
                             value: Any, observed_evidence: str | None,
                             sig: ChannelSig) -> bool:
        """行槽位纯重排吸收(deployed 域专属):游戏侧会在子表内自行重排已上阵单位(排序规则游戏私有,无逻辑写端)——同子表内单元多重集相同、排列不同 = 读数抖动,不是推算 bug。
        命中条件(缺一不可):字段 = deployed;新旧值均为 DeployedView;两子表各自单元多重集相等(键 = :func:`_rows_unit_key`,槽位不在键内,装备集在键内——穿戴变化不算重排)。命中 → 落 ``deploy_slot_reorder`` 台账行后覆盖采新,返回 True = 已吸收(调用方跳过失配分流)。
        换排(跨子表移动)多重集必不等 → 不吸收,照真失配三分流;多重集不变仅尾空槽增减(容量变化读数)同口径吸收;形状不符(缺员/多员/星级差/装备差/换排)返回 False。"""
        if field_name != 'deployed':
            return False
        old, new = target.value, value
        if not isinstance(old, DeployedView) or not isinstance(new, DeployedView):
            return False
        for old_units, new_units in ((old.front_slots, new.front_slots),
                                     (old.back_slots, new.back_slots)):
            if Counter(map(_rows_unit_key, [u for u in old_units or []
                                            if u is not None])) != \
                    Counter(map(_rows_unit_key, [u for u in new_units or []
                                                 if u is not None])):
                return False
        _emit_defect(field_name=field_name, expected=old, actual=new,
                     evidence=observed_evidence, sig=sig,
                     logic_evidence=target.evidence,
                     kind='deploy_slot_reorder')
        log.info('[cw][gs] 行内纯重排吸收:deployed 子表内同单位多重集'
                 '排列差异采新(游戏侧行内重排无逻辑写端,'
                 'deploy_slot_reorder 留证)')
        return True

    def _absorb_inventory_reorder(self, field_name: str, target: Field,
                                  value: Any, observed_evidence: str | None,
                                  sig: ChannelSig) -> bool:
        """装备库存多重集纯重排吸收(equips 域专属,先例 = :meth:`_absorb_slot_reorder` 同族同形):
        装备库存名单的语义 = 内容集合(单件真实位置在坐标伴随域 owned_equip_xy,名单只是内容账);
        账面序 = 动作 append/remove 发生序、实读序 = 模板匹配置信降序,两者天然不同源——
        多重集相等、排列不同的覆盖 = 置信序抖动,不是推算 bug。
        命中条件(缺一不可):字段 = equips;新旧值均为 list;Counter 多重集严格相等
        (同名多件的数量语义天然在内,数量真差不等,不吸收)。命中 → 落
        ``equip_inventory_reorder`` 台账行后覆盖采新,返回 True = 已吸收
        (调用方跳过失配分流);名字差/数量差/缺件多件返回 False,照真失配三分流。"""
        if field_name != 'equips':
            return False
        old, new = target.value, value
        if not isinstance(old, list) or not isinstance(new, list):
            return False
        if Counter(old) != Counter(new):
            return False
        _emit_defect(field_name=field_name, expected=old, actual=new,
                     evidence=observed_evidence, sig=sig,
                     logic_evidence=target.evidence,
                     kind='equip_inventory_reorder')
        log.info('[cw][gs] 装备库存纯重排吸收:equips 多重集相等排列差异采新'
                 f'({_multiset_note(old, new)};账面序 = 动作序、实读序 = '
                 '置信降序,天然不同源,equip_inventory_reorder 留证)')
        return True

    def settle_truth(self, target: Field, value: Any, sig: ChannelSig) -> None:
        """结算屏真值收束(金币专用):无条件以实际观察为准,不走失配三分流——节点收入由游戏侧在结算屏展示前入账,bot 无逻辑写端,账本与结算真值的差 = 预期边界收入而非推算 bug(经 observe 失配链则每场战斗必停局)。
        收束语义:差值落 ``boundary_income_credited`` 台账行留存证据,覆盖照常 = 真值入账;等值观察零新信息不产行。
        边界:仅限结算屏覆盖写端(:func:`apply_settlement_cover`)调用;其余画面/字段的失配仍走 observe 三分流照真失配停。
        """
        _validate_sig(sig, ('obs',))
        name = self._field_name(target)
        if target.source == 'logic' and target.value is not None \
                and target.value != value:
            _emit_defect(field_name=name, expected=target.value,
                         actual=value, evidence=None, sig=sig,
                         logic_evidence=target.evidence,
                         kind='boundary_income_credited')
            log.info(f'[cw][gs] 结算真值收尾:gold 逻辑 {target.value} → '
                     f'结算屏 {value}(+{int(value) - int(target.value)},'
                     f'边界收入随结算入账,boundary_income_credited 留证)')
        self._swap(name, Field(value=value, source='observation',
                               evidence=None), sig=sig)

    def carry(self, target: Field, *, frame: str,
              sig: ChannelSig) -> None:
        """失读处置①:沿用上次好值,evidence = carried:<来源帧>:from=<被沿用值的来源>(被沿用的一帧自己也是沿用就沿用它带的来源);字段从未读过 → 保持 None 不写(不换帧不产行不占版本)。
        现值来源为 logic_rand(逻辑随机态)→ 同样不沿用——随机态值不是「上次好值」,禁被失读分支换帧洗成可信 carried(假值防线)。sig 必填。"""
        if target.value is None or target.source == 'logic_rand':
            return
        _validate_sig(sig, ('obs',))
        name = self._field_name(target)
        self._swap(name, Field(value=target.value, source='carried',
                               evidence=f'carried:{frame}:from={carried_value_origin(target)}'),
                   sig=sig)

    def write_prior(self, target: Field, value: Any, *,
                    evidence: str,
                    sig: ChannelSig) -> None:
        """先验写入(prior 类,开局 hp):evidence 必带
        ``prior:`` 前缀;本类仅限显式申报条目,禁扩散。sig 必填()。"""
        if not evidence.startswith('prior:'):
            raise ValueError('prior 写入 evidence 必带 prior: 前缀(§2.1)')
        _validate_sig(sig, ('obs',))
        name = self._field_name(target)
        self._swap(name, Field(value=value, source='prior', evidence=evidence),
                   sig=sig)

    def leave_screen(self, target: Field,
                     sig: ChannelSig) -> None:
        """画面附加域离屏(显式例外):置 None 是结构事实非失读,
        不受 carried 硬边界覆盖。仅 shop/encounter/supply 三域合法,整局
        字段禁走此口(显式炸错防误用扩散)。sig 必填()。"""
        _validate_sig(sig, ('obs',))
        name = self._field_name(target)
        if name not in _PAYLOAD_DOMAINS:
            raise ValueError(f'{name} 非画面附加域,禁离屏清值(§2.2 硬边界)')
        self._swap(name, Field(value=None, source='observation',
                               evidence='left_screen'),
                   sig=sig)

    def write_logic(self, target: Field, value: Any, *,
                    produced_by: str, evidence: str | None = None,
                    sig: ChannelSig,
                    note: str = '') -> None:
        """逻辑直写(两态制标准写通道):决策动作按游戏规则推算的预期效果直接写入字段(source=logic),策略器立即可读——「在观察态到来之前供决策使用」是逻辑态的全部职能;随机效果口径走 :meth:`write_logic_rand`。
        落到现值来源为 logic_rand 的字段时本口升格随机态落帧(污染继承,见 :meth:`_write_logic_frame`)。非免检通道:字段值之后仍受观察覆盖(以实际观察为准),推算与实读失配 = 推算代码 bug,缺陷台账留存证据后修推算代码。
        produced_by = 产生者标识(op/handler 名);evidence = 可选来源注记;sig = 渠道②③签名必填;note = 可选行注记。
        """
        _validate_sig(sig, ('logic_action', 'logic_hook'))
        self._write_logic_frame(target, value, source='logic',
                                produced_by=produced_by, evidence=evidence,
                                sig=sig, note=note)

    def write_logic_rand(self, target: Field, value: Any, *,
                         produced_by: str, evidence: str | None = None,
                         sig: ChannelSig,
                         note: str = '') -> None:
        """逻辑随机直写:**效果随机的动作采样链**写入字段(source=logic_rand),策略器立即可读。值语义 = **一个可能局面的快照**(三形态:采样值/未变标记——未抽中类型的域值原样仅翻来源/确定外壳),不承诺真值。
        与 :meth:`write_logic` 的语义分界:观察覆盖差异 = 随机效果落地,预期内非 bug——只落 ``logic_rand_outcome`` 台账行,不进失配三分流;策略器消费前必须重观察(查询口 = :meth:`logic_rand_fields`)。
        污染传递:采样链上全部写入标随机态;跨动作继承在写入口自动生效(:meth:`_write_logic_frame`「污染继承」)。边界:gold 结算屏真值收束(:meth:`settle_truth`)不经随机面,logic_rand gold 与结算真值的差不落 boundary_income 行;其余契约与 :meth:`write_logic` 同一条。
        """
        _validate_sig(sig, ('logic_action', 'logic_hook'))
        self._write_logic_frame(target, value, source='logic_rand',
                                produced_by=produced_by, evidence=evidence,
                                sig=sig, note=note)

    def _write_logic_frame(self, target: Field, value: Any, *,
                           source: FieldSource, produced_by: str,
                           evidence: str | None,
                           sig: ChannelSig, note: str) -> None:
        """逻辑族落帧共用体(write_logic/write_logic_rand 单一实现;source 由调用方定)。行域写旧值快照必须在换帧前取(禁就地改)。
        逻辑写尾挂字段级回调(deployed 值域回调级联 / enemy_affixes HP 先验跟随 = cw_opening_hp.on_enemy_affixes_logic_write / level 升级连锁 = cw_levelup_callbacks.on_level_up_change——升级连锁对任意经验来源的跨级生效,不只买经验动作;观察写经验的连锁归 settle_xp_observe 显式调);观察写不经本方法 = 零回调,logic/logic_rand 两通道同经;xp 分支 = 预留扩展位,现役零回调。「观察覆盖词缀后 HP 重算」是被否决的形态,勿接回。
        **污染继承(写入口根)**:确定面写(source=logic)落到现值来源为 logic_rand 的字段 → 升格 logic_rand 落帧——不升格则确定性写会把基座里的未验证采样洗成确定性账,观察修正采样差异时预期内随机落地被判真失配停机。写入口根实现而非各上报函数自判,逐字段判定暴露面更小。
        """
        if source == 'logic' and target.source == 'logic_rand':
            source = 'logic_rand'
        name = self._field_name(target)
        old_row_value = target.value if name == 'deployed' else None
        old_affixes = target.value if name == 'enemy_affixes' else None
        old_level = target.value if name == 'level' else None
        self._swap(name, Field(value=value, source=source, evidence=evidence),
                   sig=sig, note=note)
        if name == 'deployed':
            from sr_od.application.currency_war.kernel.cw_faction_callbacks import (
                on_deployed_logic_write,
            )
            on_deployed_logic_write(self, old_row_value, value,
                                    source=produced_by)
        elif name == 'enemy_affixes':
            # 回调宿主模块级依赖本模块,模块级 import 会成环 → 函数内惰性取。
            from sr_od.application.currency_war.kernel.cw_opening_hp import (
                on_enemy_affixes_logic_write,
            )
            on_enemy_affixes_logic_write(self, old_affixes, value,
                                         source=produced_by)
        elif name == 'level':
            # 回调宿主模块级依赖本模块,模块级 import 会成环 → 函数内惰性取。
            from sr_od.application.currency_war.kernel.cw_levelup_callbacks import (
                on_level_up_change,
            )
            on_level_up_change(self, old_level, value, produced_by)

    def relay(self, target: Field, value: Any,
              sig: ChannelSig) -> bool:
        """载体中继(不设专用中继来源类,中继复用 logic 来源):接管/初始化把会话已知事实补写进**从未写过的字段**;source = logic + evidence = 'session_carrier'(已核实事实的搬运,非本帧观察,禁标 observation)。
        已有正式值的字段一律跳过(返回 False)——真写端(write_logic/观察覆盖)优先。
        空值 = 未知态禁中继:字符串非空、列表/元组非空才中继——会话载体的默认空值(''/[])是「未知」不是「已知事实」,中继空值会把未知固化成正式值;恢复局新 session 的镜像字段停在空默认,靠本闸拒写,真值后到时可正常落。sig = 渠道③签名必填。
        """
        if target.value is not None:
            return False
        if isinstance(value, str) and not value.strip():
            return False
        if isinstance(value, (list, tuple, dict, set)) and not value:
            return False
        _validate_sig(sig, ('logic_hook',))
        name = self._field_name(target)
        self._swap(name, Field(value=value, source='logic',
                               evidence='session_carrier'),
                   sig=sig)
        return True

    def logic_written_fields(self) -> list[str]:
        """全部 logic 来源字段名(已直写、尚未被观察重新确认——对账巡检用)。
        逻辑随机态字段不覆盖(随机口径非严格推算承诺,不进对账巡检面;
        查询口 = :meth:`logic_rand_fields`)。"""
        return [f.name for f in dataclasses.fields(self)
                if isinstance(getattr(self, f.name), Field)
                and getattr(self, f.name).source == 'logic']

    def logic_rand_fields(self) -> list[str]:
        """全部 logic_rand 来源字段名(逻辑随机态,效果随机待重观察——
        策略消费门用):决策消费这些字段的值前必须安排重观察(值是随机
        口径不是真值,见 :meth:`write_logic_rand` 注)。被观察覆盖后
        字段翻 observation,自然移出本清单。"""
        return [f.name for f in dataclasses.fields(self)
                if isinstance(getattr(self, f.name), Field)
                and getattr(self, f.name).source == 'logic_rand']

    def any_logic_rand(self, field_names: list[str]) -> bool:
        """任一名字段现来源为 logic_rand(**跨动作污染查询口**):动作上报入口可查「本次要读的输入域中是否有随机态」作分支判据(早退/拒单/跳写等)。
        污染的随机态继承本身在写入口自动生效(:meth:`_write_logic_frame`),不依赖本查询接线。field_names = 状态容器 Field 字段名子集;未登记名字跳过(容错,不炸)。"""
        for n in field_names:
            f = getattr(self, n, None)
            if isinstance(f, Field) and f.source == 'logic_rand':
                return True
        return False

    def observe_screen_context(self, screen_name: str, *,
                               top_raw: str | None = None,
                               sig: ChannelSig | None = None) -> None:
        """画面上下域写入(观察汇聚模块唯一写点,生产接入调用 = read_game_state 漏斗)。
        旧 ``current_screen`` 转 ``prev_screen`` 后写新值,成对变更同 group。顶栏原文:top_raw 非空 ∧ 干净备战帧 → ``observe(top_bar_raw)`` 落画面原始读数(观察层唯一落点;缺读 = None 不写禁猜)。商店分支:商店面板(非专属)→ 查现行链(:func:`chain_node_type`)直定类型,链缺/位越界/未辨 = 零写(禁猜,零内建回落)。
        适用范围:本口已退出推进域——节点推进唯一落账入口 = :func:`advance_node_effective`;``gs.node`` 观察镜像写端保留在漏斗(零派生零推进)。写入无条件。
        """
        if not screen_name:
            raise ValueError('observe_screen_context 拒绝空画面标识'
                             '(§2.2 同义硬边界:无观察不写)')
        seq = self.write_seq + 1
        if sig is None:
            sig = ChannelSig(family='obs', actor='cw_observation',
                             screen=screen_name, mode='read',
                             group_id=f'obs:cw_observation@{seq}')
        else:
            _validate_sig(sig, ('obs',))
        prev_val = self.current_screen.value or ''
        self._swap('prev_screen',
                   Field(value=prev_val, source='observation'),
                   sig=sig)
        self._swap('current_screen',
                   Field(value=screen_name, source='observation'),
                   sig=sig)
        # —— 观察层:顶栏原始文本(只落原始读数,禁派生值;字段层次终极版)——
        if screen_name == SCREEN_PREP_FRAME and top_raw:
            self.observe(self.top_bar_raw, top_raw, sig=sig)
        # —— 类型派生(商店查现行链)——
        # 商店对任意节点类型都开 → 查现行链:链在位 = 直定写,链缺/越界/未辨 =
        # 零写(禁猜)。目标取生效序与观察镜像的最新者,只取 hist 会回写上一节点。
        if screen_name == SCREEN_SHOP_PANEL:
            _shop_target = _shop_panel_type_target(self)
            if _shop_target is not None:
                _chain_q = chain_node_type(self, _shop_target[0],
                                           _shop_target[1])
                if _chain_q.token is not None:
                    _write_derived_node_type(
                        self, _chain_q.token, target_pos=_shop_target,
                        actor='derive_node_type',
                        trigger_screen=screen_name, seq=seq)

    # —— 心跳观察者(关键结构 2)——

    def heartbeat(self) -> int:
        """单调推进量现值(写点序号,只增不减);停更检测哨兵的唯一合法
        载体——帧观察完整度标注消费即清,当不了哨兵。"""
        return self.write_seq

    def mark_frame_obs(self, level: FrameObsLevel) -> None:
        """标注本帧观察完整度(写入端;消费即清语义见 consume)。"""
        if level not in ('full', 'view', 'none'):
            raise ValueError(f'非法帧观察完整度:{level}')
        self.frame_obs = level

    def consume_frame_obs(self) -> FrameObsLevel:
        """消费帧观察完整度(消费即清 → 'none');不影响心跳计数。"""
        cur = self.frame_obs
        self.frame_obs = 'none'
        return cur

    def take_boundary_income_due(self) -> bool:
        """取走节点开头收入窗口(读一次即清 → False)。"""
        cur = self.gold_boundary_due
        self.gold_boundary_due = False
        return cur


# ============================================================ 坐标伴随域反查

def resolve_item_by_xy(gs: GameState, src_cx: int, src_cy: int) -> str | None:
    """坐标伴随域反查装备名((cx,cy) → 名;记账路径总契约适用)。唯一性前提 =
    同一快照内坐标↔名一一对应;反查不到(坐标不在表/伴随域未就绪)= None → 调用侧
    拒单零写,下帧观察重派自愈。条目量级 ≤28 格线性遍历,无性能面。"""
    xy_map = gs.owned_equip_xy.value or {}
    for name, cands in xy_map.items():
        if (int(src_cx), int(src_cy)) in [(int(a), int(b)) for a, b in cands]:
            return name
    return None


# ============================================================ 装备栏逐格伴随读数读口(内核不碰几何,只查 owned_equip_cells 这张表)

def equip_cell_is_unknown(cell: dict | None) -> bool:
    """格子元素是不是「有东西认不出」:是格子元素且名字是空串。不直接比字符串,
    认不出的表示(空串)只在派生入口(obs/cw_observe_full._owned_equip_cells_of)改一次。
    None(空格/没读到)不算认不出。"""
    return cell is not None and cell.get('name', '') == ''


def owned_equip_cell_at(gs: GameState, slot: int) -> dict | None:
    """装备栏第 ``slot`` 格的元素({slot, name, cx, cy})| None。None 两种可能,本口不区分:
    对局状态没读到装备栏(None)、读到了但那一格是空格;要分开用 :func:`equip_cells_observed`。
    元素是浅拷贝,改它不影响对局状态。"""
    cells = gs.owned_equip_cells.value or []
    for cell in cells:
        if cell.get('slot') == slot:
            return dict(cell)
    return None


def equip_cells_observed(gs: GameState) -> bool:
    """装备栏逐格读数读到了没有:读到了 → True(空列表也算读到);没读到 → False。
    消费方用它分开「没读到」(不判,留给运行时)和「读到过、那一格是空」。"""
    return gs.owned_equip_cells.value is not None


def owned_equip_slots_of(gs: GameState, name: str) -> list[int]:
    """叫这个名字的东西所在的槽位号列表(升序);读数没读到、或名单里没有它 → 空列表。
    同名多条 = 多个槽位号。"""
    cells = gs.owned_equip_cells.value or []
    return [cell.get('slot') for cell in cells
            if cell.get('name') == name and cell.get('slot') is not None]


# ============================================================ 节点类型派生与生效序读口

def _derive_write(gs: GameState, target: Field, value: int | NodeKey, *,
                  actor: str, trigger_screen: str, seq: int,
                  note: str = '') -> None:
    """派生写入(逻辑层统一形态):签名 family=logic_hook,组 id = 'hook:<登记名>@<seq>'。
    value = 节点键(NodeKey,类型派生写 node.kind);节点序推进不走本口——
    序号前进唯一入口 = advance_node_effective。"""
    sig = ChannelSig(family='logic_hook', actor=actor, screen=trigger_screen,
                     mode='compute', group_id=f'hook:{actor}@{seq}')
    gs.write_logic(target, value, produced_by=actor, sig=sig, note=note)


def effective_node_pos(gs: GameState) -> NodePos | None:
    """生效序读口(派生计算,非存储字段)= max(node_pos 字段现值, node_hist_pos):
    字段现值 = 最近一次写入,hist = run 内已见最大序位;取 max 即生效语义,
    None 安全(双空 = 未定)。一切序比较/节点判定一律经本读口,不消费 top_bar_raw 原文。"""
    vals = [v for v in (gs.node_pos.value, gs.node_hist_pos)
            if v is not None]
    return max(vals) if vals else None


def _obs_node_pos(gs: GameState) -> NodePos | None:
    """node 观察镜像的节点序位(派生计算:镜像 NodeKey 直接取
    (plane, round_num);镜像空 = None)。镜像由读链在非备战帧也写
    (店开帧 votes 读),可领先推进水位——它是「当前节点」的观察权威源。"""
    cur = gs.node.value
    if cur is None:
        return None
    return (int(cur.plane), int(cur.round_num))


def _shop_panel_type_target(gs: GameState) -> NodePos | None:
    """商店查链类型派生的目标节点序位 = 生效序位与观察镜像的最新者
    (双源全空 = 目标不可知,禁猜零写)。不单取 hist:店开帧读链可把镜像写到
    推进分支尚未计数的新序位,只取 hist 会把类型直定回写上一节点,真读即失配告警。"""
    poss = [v for v in (effective_node_pos(gs), _obs_node_pos(gs))
            if v is not None]
    return max(poss) if poss else None


def tick_effect_boundary(gs: GameState) -> None:
    """效果推进段(接入 advance_node_effective 尾段,独立可调供直测/sim):
    effective None → 整段跳过(未观察不当真进节点);经济参数直读 active_strategies
    (空/None → 聚合缺省);吞 Exception 记 warning 不上抛,不毒化派生链。
    """
    try:
        _tick_effect_boundary_impl(gs)
    except Exception as e:   # noqa: BLE001  best-effort 不毒化派生链
        log.warning(f'[cw][effect] 效果推进段失败(不阻塞): {e}')


def _tick_pending_strategy_offers(gs: GameState) -> None:
    """策略延时 offer 倒计时递减(节点边界 tick 内联条目,advanced 闸内——
    同节点重放零递减,跨节点跳进一次 tick 只减 1):remaining > 0 才递减,
    0 悬置待呈现不越减为负;队列空/无变化判等跳写。仅逻辑写,无观察写端。"""
    queue = tuple(gs.pending_strategy_offers.value or ())
    if not queue:
        return
    updated = tuple((name, remaining - 1) if remaining > 0
                    else (name, remaining) for name, remaining in queue)
    if updated == queue:
        return
    gs.write_logic(gs.pending_strategy_offers, updated,
                   produced_by='NodeBoundaryRoll',
                   evidence='tick_pending_strategy_offers',
                   sig=_bridge_sig(gs))


def _tick_pending_strategy_grants(gs: GameState) -> None:
    """策略延时发放倒计时递减(节点边界 tick 内联条目,advanced 闸内——
    同节点重放零递减,跨节点跳进一次 tick 只减 1):remaining > 0 才递减,
    0 悬置待发放不越减为负;队列空/无变化判等跳写。仅逻辑写,无观察写端。"""
    queue = tuple(gs.pending_strategy_grants.value or ())
    if not queue:
        return
    updated = tuple((name, remaining - 1) if remaining > 0
                    else (name, remaining) for name, remaining in queue)
    if updated == queue:
        return
    gs.write_logic(gs.pending_strategy_grants, updated,
                   produced_by='NodeBoundaryRoll',
                   evidence='tick_pending_strategy_grants',
                   sig=_bridge_sig(gs))


def _tick_pending_kechuan_leaves(gs: GameState) -> None:
    """佩佩客串离场倒计时递减(节点边界 tick 内联条目,advanced 闸内——
    同节点重放零递减,跨节点跳进一次 tick 只减 1):remaining > 0 才递减,
    0 悬置待弹除不越减为负;队列空/无变化判等跳写。仅逻辑写,无观察写端。"""
    queue = tuple(gs.pending_kechuan_leaves.value or ())
    if not queue:
        return
    updated = tuple((uid, remaining - 1) if remaining > 0
                    else (uid, remaining) for uid, remaining in queue)
    if updated == queue:
        return
    gs.write_logic(gs.pending_kechuan_leaves, updated,
                   produced_by='NodeBoundaryRoll',
                   evidence='tick_pending_kechuan_leaves',
                   sig=_bridge_sig(gs))


def _tick_strategy_conditional_grants(gs: GameState) -> None:
    """策略卡条件发放检查实现(节点边界 tick 内联条目,advanced 闸内——
    同节点重放零重复检查)。cw_gain_chain 模块级依赖本模块,反向模块级
    import 即环,故函数内惰性取;本体住 cw_gain_chain.check_strategy_conditional_grants。"""
    from sr_od.application.currency_war.kernel.cw_gain_chain import (
        check_strategy_conditional_grants,
    )
    check_strategy_conditional_grants(gs)


def _tick_effect_boundary_impl(gs: GameState) -> None:
    effective = effective_node_pos(gs)
    if effective is None:
        return
    # frame = 「位面-轮」节点身份标识,随键直拼;只进 evidence 与效果刷新余额账。
    frame = f'{effective[0]}-{effective[1]}'
    advanced, expired = gs.effects.advance_node(effective)
    for _eff in expired:
        log.warning('[cw!][effect] 效果到期移除:%s(尾款触发面;金面走观察覆盖兜底)',
                    _eff.spec.name)
    if expired:
        # 到期发放:金面防双计的禁直写裁定不辖装备(装备无金面双计风险);
        # 一次性由构造保证(到期即移除,无重入面),发放体见 apply_effect_expiry_grants。
        apply_effect_expiry_grants(gs, expired, frame=frame)
    if advanced:
        _tick_pending_strategy_offers(gs)
        grant_effect_node_refresh_balance(gs, frame=frame)
        if effective[1] == 1:
            # 位面 1 号节点 = 位面开始:「第 N 位面开始时」类发放落该位面
            # 1 号节点推进边界,sim 侧同窗同判。
            apply_effect_plane_start_grant(gs, plane=effective[0],
                                           frame=frame)
        # 顶满捕获必须在滚位(roll_prev_node_spent)之前调用:读的是滚位前
        # 「上节点是否花费」真值,放滚位后会恒读 False 使顶满恒发。
        from sr_od.application.currency_war.kernel.cw_gain_chain import (
            capture_strategy_interest_topup,
        )
        capture_strategy_interest_topup(gs, frame=frame)
        roll_prev_node_spent(gs, frame=frame)   # 存款回报条件评估毕,滚位新节点
        grant_effect_node_xp(gs, frame=frame)
        _tick_strategy_conditional_grants(gs)
        _tick_pending_strategy_grants(gs)
        _tick_pending_kechuan_leaves(gs)
    project_effect_capacity(gs)


# ============================================================ 节点推进动作上报

#: 动作推进 trigger 封闭集(集外显式炸错)。
#: settle_confirm = 结算页「继续挑战」;pick_supply = 补给选卡确认即推进节点
#: (确认后直接进下一节点,无备战帧无结算屏);supply_finish = 补给节点
#: 出战完成即推进节点(选完回备战,无战斗无结算屏);
#: tea_break_finish = 茶歇奖励页「开启」(确认后直接进下一节点,无结算屏)。
NODE_ADVANCE_TRIGGERS: frozenset[str] = frozenset(
    {'settle_confirm', 'pick_supply', 'supply_finish', 'tea_break_finish'})

#: trigger → 缺省来源名(调用方未传 sig 时上报行用的来源名;
#: 校验只按 family,来源名不校验)。
_NODE_ADVANCE_ACTORS: dict[str, str] = {
    'settle_confirm': 'CwOpSettleConfirm',
    'pick_supply': 'CwActionPickSupplyParam',
    'supply_finish': 'CwActionStartBattleParam',
    'tea_break_finish': 'CwOpenTeaBreakReward',
}

#: node_advance 声明的推进分派类别(值闭集 = sim 后端 advance 分派表键集)。
_NODE_ADVANCE_DECL_TRIGGER: str = 'node_advance'

#: 位面切换后的下一画面档名(screen_info 建档名,与 sim 后端呈现屏同档名)。
_NODE_PLANE_TRANSITION_SCREEN: str = '货币战争-位面过渡'


def window_stable_screen_now(gs: GameState) -> str:
    """当前生效节点窗的稳态落点屏预测(含自动弹店与节点弹窗的顶层稳态;
    reconcile 断言对象 = 顶层屏)。与 node_screen_now 的区别:彼 = 「返回底层」类
    动作的落点(恒备战/位面过渡),此 = 顶层稳态。恒非空串,降级形态回备战档。
    """
    pos = effective_node_pos(gs)
    if pos is None:
        return SCREEN_PREP_FRAME
    seqs = gs.node_seq_by_plane.value
    tables = seqs if seqs is not None else PLANE_NODE_TABLES
    seq = tables.get(pos[0])
    if seq is None or pos[1] > len(seq):
        return SCREEN_PREP_FRAME
    if pos[0] > 1 and pos[1] == 1:
        return _NODE_PLANE_TRANSITION_SCREEN
    kind = seq[pos[1] - 1]
    if kind == 'supply':
        return '货币战争-补给'
    if kind == 'encounter':
        return '货币战争-遭遇节点'
    if kind == 'boss':
        return SCREEN_BOSS_BRIEFING
    if pos == (1, 1):
        return SCREEN_PREP_FRAME
    return SCREEN_SHOP_PANEL


def successor_window_stable_screen(gs: GameState) -> str:
    """生效序位后继节点窗的稳态落点屏预测(免战跳过声明与补给选卡确认
    被观察态门挡声明共用)。与 :func:`window_stable_screen_now` 同族,但求值
    对象 = 生效序位的后继序位——上报构造时点生效序位仍是当前节点,不能
    直调该函数。序 = 生效序位 → :func:`cw_node_schedule.sequence_next`
    后继 → 位面首(``pos[0] > 1 and pos[1] == 1`` 全式,与
    ``window_stable_screen_now`` 同式)= 位面过渡屏;弹窗型节点(补给/
    遭遇/BOSS 简报)= 节点弹窗档;battle/reward = 开商店档;1-1 = 备战档。
    序列权威源 = 场字段 ``node_seq_by_plane`` 现值(None 回退默认表,与
    ``window_stable_screen_now`` 逐字同源,禁直查默认表——改节点序列
    环境下声明预测与呈现才真同源)。

    后继 None / 表外位面 / 槽越界 = 局终事件式空串(消费端 = sim
    ``_on_node_advance_terminal`` 终局分支,禁任何 SETTLE 类回退;
    现役规则集下各调用点的节点都不在位面末,本臂不可达)。
    """
    pos = effective_node_pos(gs)
    nxt = (sequence_next(pos, gs.node_seq_by_plane.value)
           if pos is not None else None)
    if nxt is None:
        return ''
    seqs = gs.node_seq_by_plane.value
    tables = seqs if seqs is not None else PLANE_NODE_TABLES
    seq = tables.get(nxt[0])
    if seq is None or nxt[1] > len(seq):
        return ''
    if nxt[0] > 1 and nxt[1] == 1:
        return _NODE_PLANE_TRANSITION_SCREEN
    kind = seq[nxt[1] - 1]
    if kind == 'supply':
        return '货币战争-补给'
    if kind == 'encounter':
        return '货币战争-遭遇节点'
    if kind == 'boss':
        return SCREEN_BOSS_BRIEFING
    if nxt == (1, 1):
        return SCREEN_PREP_FRAME
    return SCREEN_SHOP_PANEL


def _node_advance_next_screen(gs: GameState) -> str:
    """node_advance 声明的 next_screen 推导(构造时点 = 推进落账后,node_pos 已是
    新节点序位):表外位面/位面内轮次超序列长 = ''(局终),其余委托
    window_stable_screen_now。禁读 gs.node 作推导口——它是观察镜像,此处读到的恒是旧节点。
    """
    pos = effective_node_pos(gs)
    if pos is None:
        return ''   # 不可达(构造点保证 eff 在场;防御性诚实缺省)
    # 序列源 = 场字段现值,None = 回退默认表;禁直查 node_sequence_of(表外
    # 位面会抛错停机)——先判位面在表再取长,表外位面 = 优雅局终。
    seqs = gs.node_seq_by_plane.value
    tables = seqs if seqs is not None else PLANE_NODE_TABLES
    seq = tables.get(pos[0])
    if seq is None:
        return ''
    if pos[1] > len(seq):
        return ''
    return window_stable_screen_now(gs)


def node_screen_now(gs: GameState) -> str:
    """当前生效节点的呈现屏档名(「返回节点屏」类动作声明的 next_screen 权威源)。
    恒非空串:生效序位缺位/表外位面/槽越界回退备战档——空串 = 局终语义,
    声明面禁空串。位面首节点例外 = 位面过渡屏(窗起点,非模态)。
    """
    pos = effective_node_pos(gs)
    if pos is None:
        return SCREEN_PREP_FRAME
    seqs = gs.node_seq_by_plane.value
    tables = seqs if seqs is not None else PLANE_NODE_TABLES
    seq = tables.get(pos[0])
    if seq is None or pos[1] > len(seq):
        return SCREEN_PREP_FRAME
    if pos[0] > 1 and pos[1] == 1:
        return _NODE_PLANE_TRANSITION_SCREEN
    return SCREEN_PREP_FRAME


def advance_node_effective(gs: GameState, candidate: NodePos, *,
                           actor: str, sig: ChannelSig,
                           source: FieldSource = 'logic') -> bool:
    """推进生效原语:序位前进的唯一落账入口——不经本原语序位前进会漏效果尾段,永久漏每节点发放。
    candidate = (位面,轮) 元组键,比较 = 元组字典序;candidate <= 生效序位返回 False(幂等),
    生效序位 None = 本 run 首建放行;source 由调用方定(动作上报 = logic,锚定补推 = observation)。
    """
    if source not in ('logic', 'observation'):
        raise ValueError(f'推进原语 source 非法: {source!r}(仅 logic/observation)')
    effective = effective_node_pos(gs)
    if effective is not None and candidate <= effective:
        return False
    if source == 'logic':
        gs.write_logic(gs.node_pos, candidate, produced_by=actor, sig=sig)
    else:
        gs._swap('node_pos', Field(value=candidate, source='observation'), sig=sig)
    if gs.node_hist_pos is None or candidate > gs.node_hist_pos:
        gs.node_hist_pos = candidate
    tick_effect_boundary(gs)
    return True


def report_node_advance(gs: GameState, *, trigger: str,
                        sig: ChannelSig | None = None) -> LogicOutcome:
    """终结动作上报推进(动作路径唯一入口)。观察态门双条件:node_pos value 在场 ∧ source == observation 才放行
    (value 守卫不可省:新状态容器 = (None, 'observation'),只查 source 会在开局/恢复局误放行)。
    终局 candidate = None 零写入返回 applied=True, reason='match_end';门挡/零推进 = applied=False 且声明 None。
    推进落账出口在最后一步开金币边界收入窗口(gold_boundary_due;门挡/去重/局终三出口不开窗;
    之后首个带金币读数的帧经 take_boundary_income_due 取走,或被逻辑动作族写入作废)。
    """
    if trigger not in NODE_ADVANCE_TRIGGERS:
        raise ValueError(f'推进 trigger 集外: {trigger!r}'
                         f'(封闭集 = {sorted(NODE_ADVANCE_TRIGGERS)})')
    actor = _NODE_ADVANCE_ACTORS[trigger]
    if sig is None:
        sig = ChannelSig(family='logic_action', actor=actor, mode='compute',
                         group_id=f'act:{actor}@{gs.write_seq + 1}')
    else:
        _validate_sig(sig, ('logic_action',))
    cur = gs.node_pos
    if cur.value is None or cur.source != 'observation':
        gs.note_obs_event(
            'arbitrate', 'node_pos',
            {'value': cur.value, 'source': cur.source, 'trigger': trigger},
            verdict='观察态门挡(value 在场且 observation 锚定态才可动作推进)',
            sig=ChannelSig(family='obs', actor=actor, mode='read',
                           group_id=f'gate:{actor}@{gs.write_seq + 1}'))
        return LogicOutcome(applied=False, reason='observation_gate_blocked')
    effective = effective_node_pos(gs)
    if effective is None:
        # 不可达(value 在场 ⇒ 生效序位在场;防御性保留)
        return LogicOutcome(applied=False, reason='no_effective_ord')
    candidate = sequence_next(effective, gs.node_seq_by_plane.value)
    if candidate is None:
        # 终局事件式:零写入零效果 tick,applied=True 只申明终结事实
        return LogicOutcome(
            applied=True, reason='match_end',
            world_decl=WorldDecl(next_screen='',
                                 trigger=_NODE_ADVANCE_DECL_TRIGGER))
    advanced = advance_node_effective(gs, candidate, actor=actor,
                                      sig=sig, source='logic')
    if not advanced:
        return LogicOutcome(applied=False, reason='advance_deduped')
    if trigger == 'settle_confirm':
        # 同战条件发放检查:在真推进之后执行(重复上报 deduped 提前返回,
        # 结构性不重查);本分支 effective_node_pos = 战斗节点的后继第一节点
        # (解锁序位计算基准)。cw_env_grants 反向依赖本模块,惰性 import 防环。
        from sr_od.application.currency_war.kernel.cw_env_grants import (
            check_env_battle_grants,
        )
        check_env_battle_grants(gs, sig)
        # 完胜判定改写检查:必须先于下方两完胜判据执行(它们消费瞬时位
        # settlement_perfect_rescue,改写先于消费);惰性 import 防反向成环。
        from sr_od.application.currency_war.kernel.cw_env_grants import (
            check_strategy_perfect_rescue,
        )
        check_strategy_perfect_rescue(gs, sig)
        # 完胜提前检查(英雄登场):完胜属战斗域,只挂 settle_confirm 触发
        # (触发封闭集 = NODE_ADVANCE_TRIGGERS)。
        from sr_od.application.currency_war.kernel.cw_env_grants import (
            check_env_deploy_lock_perfect,
        )
        check_env_deploy_lock_perfect(gs, sig)
        # 完胜回退检查(命运礼物):判据同族(结算环帧),改写域 =
        # pending_item_opens(倒计时件队列解锁位回退);惰性 import 防反向成环。
        from sr_od.application.currency_war.kernel.cw_env_grants import (
            check_env_item_open_perfect,
        )
        check_env_item_open_perfect(gs, sig)
    gs.gold_boundary_due = True
    return LogicOutcome(
        applied=True, reason=f'node_pos→{candidate[0]}-{candidate[1]}',
        world_decl=WorldDecl(next_screen=_node_advance_next_screen(gs),
                             trigger=_NODE_ADVANCE_DECL_TRIGGER))


def clear_pending_loss(gs: GameState, *, sig: ChannelSig) -> None:
    """败态待清项消费清账(pending_loss 域专用写口):消费后清回 None——None 写 =
    待办结构性清空(消费事实)非失读,不经通用 observe/write_logic 的 None 闸。
    消费判据(非 supply/reward 节点才消费)归调用方,本口只做清账。"""
    gs._swap('pending_loss',
             Field(value=None, source='logic', evidence='loss:consumed'),
             sig=sig)


def observe_node_anchor(gs: GameState, pos: NodePos, *,
                        trigger_screen: str, actor: str,
                        sig: ChannelSig | None = None) -> str:
    """观察锚定 helper(备战帧顶栏/补给屏节点条两写端共用;入参 = (位面,轮) 元组键)。
    位面 ∉ 序列表键集 → 不写水位留证返回 out_of_domain_dropped(OCR 位面误读形态,
    越域写入会毒化单调水位并伪造终局);返回处置 token(first_anchor/advance/reanchor/stale_dropped/out_of_domain_dropped)。
    """
    if sig is None:
        sig = ChannelSig(family='obs', actor=actor, screen=trigger_screen,
                         mode='read', group_id=f'anchor:{actor}@{gs.write_seq + 1}')
    else:
        _validate_sig(sig, ('obs',))
    _seqs = gs.node_seq_by_plane.value
    _tables = _seqs if _seqs is not None else PLANE_NODE_TABLES
    if int(pos[0]) not in _tables:
        gs.note_obs_event(
            'arbitrate', 'node_pos',
            {'reading': f'{pos[0]}-{pos[1]}'},
            verdict='越域读数丢弃留证(位面无序列表;OCR 位面误读形态,'
                    '禁写水位防伪造终局)',
            sig=sig)
        return 'out_of_domain_dropped'
    v = gs.node_pos.value
    if v is None:
        advance_node_effective(gs, pos, actor=actor, sig=sig,
                               source='observation')
        return 'first_anchor'
    if pos > v:
        advance_node_effective(gs, pos, actor=actor, sig=sig,
                               source='observation')
        return 'advance'
    if pos == v:
        gs._swap('node_pos', Field(value=v, source='observation'), sig=sig)
        return 'reanchor'
    gs.note_obs_event(
        'arbitrate', 'node_pos',
        {'reading': f'{pos[0]}-{pos[1]}', 'current': f'{v[0]}-{v[1]}'},
        verdict='倒退读数丢弃留证(倒退免疫;R<v 不写)',
        sig=sig)
    return 'stale_dropped'


def _write_derived_node_type(gs: GameState, kind: str, *, target_pos: NodePos,
                             actor: str, trigger_screen: str, seq: int) -> None:
    """类型派生写入:专属画面直定该节点类型,NodeKey 由目标序位直建,经节点域写 gs.node。
    倒退免疫:镜像现值序位 > 目标序位(元组字典序)= 镜像更鲜活,直定旧节点会把
    新节点回写旧键 → 丢弃留证不写。同节点类型不一致 → 留证 + 最新直定值落位。
    """
    key = NodeKey(plane=target_pos[0], round_num=target_pos[1], kind=kind)
    cur = gs.node.value
    # 直定倒退免疫比较:元组字典序直判(键表示下零序列查询依赖)。
    if cur is not None and (int(cur.plane), int(cur.round_num)) > target_pos:
        gs.note_obs_event(
            'arbitrate', 'node',
            {'mirror': f'{cur.plane}-{cur.round_num}-{cur.kind}',
             'target_pos': f'{target_pos[0]}-{target_pos[1]}',
             'target_kind': kind},
            verdict='类型直定倒退丢弃留证(R3 规则三倒退免疫;镜像序位 > '
                    '目标序位,不回写旧节点)',
            sig=ChannelSig(family='obs', actor=actor, screen=trigger_screen,
                           mode='read',
                           group_id=f'hook:{actor}@{seq}'))
        return
    if cur is not None and cur.plane == key.plane \
            and cur.round_num == key.round_num and cur.kind != kind:
        gs.note_obs_event(
            'arbitrate', 'node',
            {'old_kind': cur.kind, 'new_kind': kind,
             'node_pos': f'{target_pos[0]}-{target_pos[1]}'},
            verdict='类型直定冲突留证(同节点两直定值不一致,最新直定赢)',
            sig=ChannelSig(family='obs', actor=actor, screen=trigger_screen,
                           mode='read',
                           group_id=f'hook:{actor}@{seq}'))
    _derive_write(gs, gs.node, key, actor=actor,
                  trigger_screen=trigger_screen, seq=seq)


# ============================================================ 现行链查询接口

@dataclass(frozen=True)
class ChainQuery:
    """现行链单点查询返回值。
    token = 现行链该位原值,零内建回落——None = 「现行链不知道」(链缺/位越界/
    本帧未辨/past 位),不是「该位不存在」,调用方按自身仲裁序兜底。
    icon_dist = 图标匹配距离(置信参考);本查询口恒 None。
    """

    token: str | None = None
    icon_dist: float | None = None


def chain_node_type(gs: GameState, plane: int, round_num: int) -> ChainQuery:
    """现行链节点类型查询(只读,零读屏零 OCR,查询面 = node_path)。链未写/位面
    不匹配/位越界/该格 token None → None,零内建回落——禁把基线/台账当兜底。
    链在位时位寻址 = seq[i] 第 i+1 轮(round 基 1)。
    """
    chain = gs.node_path.value
    if not isinstance(chain, NodeChain):
        return ChainQuery(token=None)
    if int(chain.plane) != int(plane):
        return ChainQuery(token=None)
    idx = int(round_num) - 1
    if idx < 0 or idx >= len(chain.seq):
        return ChainQuery(token=None)
    cell = chain.seq[idx]
    token = str(cell.token) if cell is not None and cell.token else None
    return ChainQuery(token=token)


#: 仅标签通道识别的 token 集:基线走 icon、现行走 label,现行 token ∈ 本集
#: = 两写端识别能力不同,非环境改写。
_LABEL_ONLY_TOKENS: frozenset[str] = frozenset({'elite', 'megastar', 'invest'})


@dataclass(frozen=True)
class ChainDiff:
    """基线链 vs 现行链的结构差异(实机与 sim 共用)。
    rewrites = 改写位集(双 token 非 None 且不等,且差非通道受限);channel_limited = 通道受限差位集(基线 icon、现行 label 且现行 token ∈ 仅标签集——识别能力差异,非改写);
    length_changed = 链长差;first_diff_pos = 首个差异位(0 基,无 = None);
    baseline_coverage = 基线 None 洞位集(基线首写帧未辨位)。
    """

    rewrites: tuple[int, ...]
    channel_limited: tuple[int, ...]
    length_changed: bool
    first_diff_pos: int | None
    baseline_coverage: tuple[int, ...]


def chain_diff(baseline: NodeChain, current: NodeChain) -> ChainDiff:
    """基线链 vs 现行链结构差异(纯函数,实机与 sim 共用)。"""
    rewrites: list[int] = []
    limited: list[int] = []
    coverage: list[int] = []
    first: int | None = None
    n = max(len(baseline.seq), len(current.seq))
    for i in range(n):
        in_b = i < len(baseline.seq)
        b = baseline.seq[i] if in_b else None
        c = current.seq[i] if i < len(current.seq) else None
        bt = b.token if b is not None else None
        ct = c.token if c is not None else None
        if in_b and bt is None:
            coverage.append(i)
        if bt is not None and ct is not None and bt != ct:
            if first is None:
                first = i
            if b.channel == 'icon' and c.channel == 'label' \
                    and ct in _LABEL_ONLY_TOKENS:
                limited.append(i)
            else:
                rewrites.append(i)
    return ChainDiff(rewrites=tuple(rewrites), channel_limited=tuple(limited),
                     length_changed=len(baseline.seq) != len(current.seq),
                     first_diff_pos=first,
                     baseline_coverage=tuple(coverage))


def _chain_cells_payload(chain: NodeChain) -> list[dict]:
    """链载荷序列化(逐格 token/channel/icon_dist/boss_good;diff 行内嵌用)。"""
    return [{'token': c.token, 'channel': c.channel, 'icon_dist': c.icon_dist,
             'boss_good': c.boss_good}
            for c in chain.seq]


def maybe_emit_chain_diff(gs: GameState, *, snapshot: bool,
                          in_mutation_window: bool,
                          sig: ChannelSig) -> bool:
    """链 diff 触发面:基线在场 ∧ 和现行链是同一个位面 ∧ 差异非空才评估(基线/现行任一缺 = diff 通道关闭);两条链不同位面时逐格比长度和类型没有意义,不比、清候选。
    触发纪律:备战帧触发须连续两个 clean 帧读数一致才落行(待确认候选 = ``node_path_diff_pending``,单帧翻转不产行);离场快照豁免两帧门(单帧即终审);变异窗内豁免并清候选(窗关后按两帧确认补比对)。
    行载荷(行型 2,零状态变更、占版本、内嵌当时 state)= baseline/current 两链逐格序列(token/channel/icon_dist/boss_good)+ rewrites/channel_limited/length_changed/first_diff_pos/baseline_coverage + snapshot 标记(离场快照 = True);verdict 留空,改写身份归因 = 消费侧 join active_env/active_strategies 同帧快照。返回是否落行。
    """
    baseline = gs.node_path_baseline.value
    current = gs.node_path.value
    if baseline is None or current is None:
        return False
    if baseline.plane != current.plane:
        gs.node_path_diff_pending = None
        return False
    diff = chain_diff(baseline, current)
    if not (diff.rewrites or diff.channel_limited or diff.length_changed):
        gs.node_path_diff_pending = None
        return False
    if in_mutation_window:
        gs.node_path_diff_pending = None
        return False
    if not snapshot:
        if gs.node_path_diff_pending != current:
            gs.node_path_diff_pending = current   # 首见候选,等下帧确认
            return False
        gs.node_path_diff_pending = None   # 连续两帧一致 → 落行

    payload = {
        'baseline': {'plane': baseline.plane,
                     'seq': _chain_cells_payload(baseline)},
        'current': {'plane': current.plane,
                    'seq': _chain_cells_payload(current)},
        'rewrites': list(diff.rewrites),
        'channel_limited': list(diff.channel_limited),
        'length_changed': diff.length_changed,
        'first_diff_pos': diff.first_diff_pos,
        'baseline_coverage': list(diff.baseline_coverage),
        'snapshot': snapshot,
    }
    gs.note_obs_event('chain_diff', 'node_path', payload, verdict='',
                      sig=sig)
    return True


def _unit_from_dict(d: dict) -> Unit:
    """Unit 快照 dict 重建(restore 各重建点共用;宽容读:缺席字段走值缺省;旧档快照 Unit dict
    无 uid / corner_equip 键 → 缺省 None)。"""
    return Unit(char_id=str(d.get('char_id') or ''),
                star=int(d.get('star') or 1),
                equips=list(d.get('equips') or []),
                uid=int(d['uid']) if d.get('uid') is not None else None,
                corner_equip=d.get('corner_equip') or None)


def _restore_deployed_view(d: dict) -> DeployedView:
    """快照 deployed 域重建:值形状 = DeployedView 序列化 dict;元素 Unit dict 缺席/畸形 → None 空槽(宽容读);旧档迁移分支传入已构建的 DeployedView 实例 → 直通透传。"""
    if isinstance(d, DeployedView):
        return d
    front = [(_unit_from_dict(u) if isinstance(u, dict) else None)
             for u in (d.get('front_slots') or [])]
    while len(front) < DEPLOYED_FRONT_CAPACITY_DEFAULT:
        front.append(None)
    back = [(_unit_from_dict(u) if isinstance(u, dict) else None)
            for u in (d.get('back_slots') or [])]
    while len(back) < DEPLOYED_BACK_CAPACITY_DEFAULT:
        back.append(None)
    return DeployedView(front_slots=front, back_slots=back)


def _migrate_rows_snapshot_to_deployed(front_raw, back_raw) -> DeployedView:
    """旧档迁移(schema 1 紧凑行域两列表 → DeployedView)。
    旧档 Unit dict 自带 slot 信息位(1 基排内画面槽号)——按槽位落位;slot 缺席(0)/越界按占用序顺延兜底。"""
    def _place(units_raw, cap: int) -> list[Unit | None]:
        out: list[Unit | None] = [None] * cap
        cursor = 0
        for u in (units_raw or []):
            if not isinstance(u, dict):
                continue
            unit = _unit_from_dict(u)
            s = int(u.get('slot') or 0)
            idx = s - 1 if 1 <= s <= cap else -1
            if idx < 0 or out[idx] is not None:
                while cursor < cap and out[cursor] is not None:
                    cursor += 1
                idx = cursor if cursor < cap else -1
                cursor += 1
            if idx >= 0:
                out[idx] = unit
        return out

    front = _place(front_raw, DEPLOYED_FRONT_CAPACITY_DEFAULT)
    back_cap = max(DEPLOYED_BACK_CAPACITY_DEFAULT,
                   max((int(u.get('slot') or 0) for u in (back_raw or [])
                        if isinstance(u, dict)), default=0))
    back = _place(back_raw, back_cap)
    return DeployedView(front_slots=front, back_slots=back)


def restore_state_snapshot(gs: GameState, snap: dict) -> None:
    """行内 state 快照 → 状态容器域恢复(回放/Δ池 journal 的离线判读面;序列化 = :meth:`GameState.full_state_snapshot`)。
    直 setattr 重建 Field(绕 _swap:零流水行、零版本分配——恢复是离线读面非生产写路径);values 键缺位 = 域保持 None;source/evidence 取 prov 面(缺 = observation/None 缺省);write_seq/工程结构不恢复。
    复杂域按字段名重建(node/deployed/bench/shop/ore_rewards/ore_declared_pending/ore_declared_done/env_grants_done/node_seq_by_plane/node_pos),其余域直透;旧档迁移:schema 1 的 front_row/back_row 两键而无 deployed 键 → 经 :func:`_migrate_rows_snapshot_to_deployed` 单次转换;旧编号键(node_ord 值键 / node_hist_ord 顶层键)自然忽略,零迁移。
    """
    values = snap.get('values') if isinstance(snap, dict) else None
    if not isinstance(values, dict):
        return
    if 'deployed' not in values \
            and ('front_row' in values or 'back_row' in values):
        values = dict(values)
        values['deployed'] = _migrate_rows_snapshot_to_deployed(
            values.get('front_row'), values.get('back_row'))
        values.pop('front_row', None)
        values.pop('back_row', None)
    prov = snap.get('prov') if isinstance(snap.get('prov'), dict) else {}

    def _bench_view(d: dict) -> BenchView:
        slots: list[BenchSlot] = []
        for sd in d.get('slots') or []:
            sd = sd if isinstance(sd, dict) else {}
            u = sd.get('unit')
            slots.append(BenchSlot(
                kind=str(sd.get('kind') or 'empty'),
                unit=_unit_from_dict(u) if isinstance(u, dict) else None,
                # 旧档槽值无 item 键,.get 容忍 None 兼容读
                item=sd.get('item')))
        return BenchView(slots=slots,
                         capacity=int(d.get('capacity')
                                      or BENCH_CAPACITY_DEFAULT))

    def _shop_payload(d: dict) -> ShopPayload:
        # cards 元素 = {kind, card} 槽字典;旧扁平卡字典(过渡期快照)
        # 兼容读按 content 顺延。
        def _slot(c):
            if isinstance(c, dict) and 'kind' in c:
                cc = c.get('card')
                card = ShopCard(
                    name=str((cc or {}).get('name') or ''),
                    faction=str((cc or {}).get('faction') or '?'),
                    cost=int((cc or {}).get('cost') or 1),
                    star=int((cc or {}).get('star') or 1),
                    cost_source=str((cc or {}).get('cost_source') or ''),
                    slot=int((cc or {}).get('slot') or 0),
                    card_type=str((cc or {}).get('card_type') or 'character'),
                ) if isinstance(cc, dict) and cc.get('name') else None
                return ShopSlot(kind=str(c.get('kind') or 'empty'),
                                card=card)
            if isinstance(c, dict) and c.get('name'):
                return ShopSlot(kind='content', card=ShopCard(
                    name=str(c.get('name') or ''),
                    faction=str(c.get('faction') or '?'),
                    cost=int(c.get('cost') or 1),
                    star=int(c.get('star') or 1),
                    cost_source=str(c.get('cost_source') or ''),
                    slot=int(c.get('slot') or 0)))
            return ShopSlot(kind='empty')

        cards = [_slot(c) for c in d.get('cards') or []
                 if isinstance(c, dict)]
        while len(cards) < 5:
            cards.append(ShopSlot(kind='empty'))
        probs = {int(k): float(v)
                 for k, v in (d.get('refresh_probs') or {}).items()}
        return ShopPayload(cards=cards, refresh_probs=probs)

    rebuild = {
        'node': lambda d: NodeKey(plane=int(d.get('plane') or 1),
                                  round_num=int(d.get('round_num') or 1),
                                  kind=str(d.get('kind') or '')),
        'deployed': _restore_deployed_view,
        'bench': _bench_view,
        'shop': _shop_payload,
        # 晶矿附着奖励与声明通道三域:_json_safe 无类型标(dataclass→dict、
        # tuple→list),不登记重建则恢复面拿到 dict/list 静默类型漂移;
        # done 标记随快照存续 = 恢复局不重发声明。
        'ore_rewards': lambda d: {str(k): OreReward(**v)
                                  for k, v in d.items()},
        'ore_declared_pending': lambda d: tuple(
            (str(e[0]), int(e[1]), int(e[2])) for e in d),
        'ore_declared_done': lambda d: tuple(
            (str(e[0]), int(e[1])) for e in d),
        # 环境条件发放已发标记:tuple 化重建(_json_safe 落盘为 list-of-lists),
        # 随快照存续 = 恢复局不重发。
        'env_grants_done': lambda d: tuple(
            (str(e[0]), str(e[1])) for e in d),
        # 环境发放上场锁:tuple 化重建(元素 = (char_id, uid, (位面,轮))),
        # 随快照存续 = 接管局锁不丢。
        'env_grant_deploy_locks': lambda d: tuple(
            (str(e[0]), int(e[1]), (int(e[2][0]), int(e[2][1]))) for e in d),
        # 环境倒计时件开盒队列:tuple 化重建(元素 = (件名, (位面,轮))),
        # 随快照存续 = 接管局队列不丢。
        'pending_item_opens': lambda d: tuple(
            (str(e[0]), (int(e[1][0]), int(e[1][1]))) for e in d),
        # 策略延时 offer 倒计时队列:tuple 化重建(元素 = (卡名, 剩余节拍)),
        # 随快照存续 = 恢复局倒计时不丢。
        'pending_strategy_offers': lambda d: tuple(
            (str(x[0]), int(x[1])) for x in d),
        # 策略延时发放倒计时队列:tuple 化重建(元素 = (卡名, 剩余节拍)),
        # 随快照存续 = 恢复局倒计时不丢。
        'pending_strategy_grants': lambda d: tuple(
            (str(x[0]), int(x[1])) for x in d),
        # 佩佩客串离场倒计时队列:tuple 化重建(元素 = (uid, 剩余节拍) int 对),
        # 随快照存续 = 恢复局倒计时不丢(uid 身份在 bench/deployed 快照同存续,
        # 弹除判定可命中)。
        'pending_kechuan_leaves': lambda d: tuple(
            (int(x[0]), int(x[1])) for x in d),
        # 策略卡条件发放已发标记:tuple 化重建(元素 = 规范卡名),
        # 随快照存续 = 恢复局不重发。
        'strategy_conditional_done': lambda d: tuple(str(x) for x in d),
        # 策略卡羁绊档位一次性已发标记:tuple 化重建(元素 = '<卡名>#<档位>' 复合键),
        # 随快照存续 = 恢复局不重发。
        'strategy_bond_tier_fired': lambda d: tuple(str(x) for x in d),
        # 策略卡赠礼条件双条目已发标记:tuple 化重建(元素 = '<卡名>#<条目键>' 复合键),
        # 随快照存续 = 恢复局不重发。
        'strategy_grants_done': lambda d: tuple(str(x) for x in d),
        # 绑定型随机角色授予名字绑定:str→str 显式化重建,防快照路径键/值
        # 类型漂移;随快照存续 = 恢复局复制发放判据不丢。
        'strategy_char_grant_bindings': lambda d: {
            str(k): str(v) for k, v in d.items()},
        # 分期金剩余发放条数:str→int 显式化重建,防快照路径键/值类型漂移;
        # 随快照存续 = 恢复局剩余发放条数不丢。
        'strategy_gold_next_nodes_left': lambda d: {
            str(k): int(v) for k, v in d.items()},
        # 惊喜盒板件 ⏳N 读数观察域(纯旁路证据):tuple 化重建(int 保型),
        # 随快照存续 = 恢复局最近上报帧读数不丢。
        'giftbox_sight': lambda d: tuple(int(n) for n in d),
        # 逐位面节点序列:键 int 化 + 值 tuple 化重建(_json_safe 落盘为
        # str 键 dict-of-list);随快照存续 = 恢复局坐标系不断;
        # None 值域不入快照(只存非 None,往返一致)。
        'node_seq_by_plane': lambda d: {
            int(k): tuple(str(x) for x in v) for k, v in d.items()},
        # 节点序位:快照落 [p, r] list,重建为 (位面,轮) 元组。
        'node_pos': lambda d: (int(d[0]), int(d[1])),
        # 本局已解锁入池专家:tuple 化重建(直透会静默 list/tuple 类型漂移),
        # 随快照存续 = 恢复局解锁状态不丢。
        'unlocked_experts': lambda d: tuple(str(n) for n in d),
    }
    for name, raw in values.items():
        target = getattr(gs, name, None)
        if not isinstance(target, Field):
            continue
        fn = rebuild.get(name)
        try:
            value = fn(raw) if fn is not None else raw
        except (TypeError, ValueError, KeyError, AttributeError):
            continue   # 畸形域诚实跳过(宽容读契约同向)
        p = prov.get(name) if isinstance(prov.get(name), dict) else {}
        setattr(gs, name, Field(value=value,
                                source=str(p.get('source') or 'observation'),
                                evidence=p.get('evidence')))


# ============================================================ 决策面公共读口
# 未观察字段在状态容器侧是 None:读口负责返回缺省值,
# 禁各消费点自写兜底。


def plane_of(gs: GameState) -> int:
    """位面读口(未观察缺省 1 = 引导窗)。"""
    node = gs.node.value
    return int(node.plane) if node is not None else 1


def round_num_of(gs: GameState) -> int:
    """轮次读口(未观察缺省 1)。"""
    node = gs.node.value
    return int(node.round_num) if node is not None else 1


def node_kind_of(gs: GameState) -> str | None:
    """节点类型读口(None = 未识别)。"""
    node = gs.node.value
    return str(node.kind) if node is not None else None


def gold_of(gs: GameState) -> int:
    """金读口:未观察缺省 0;值是否可信经 :attr:`Field.source` 判,读口只供值。"""
    v = gs.gold.value
    return int(v) if v is not None else 0


def level_of(gs: GameState) -> int:
    """等级读口(未观察缺省 1)。"""
    v = gs.level.value
    return int(v) if v is not None else 1


def deployed_rows_of(gs: GameState) -> tuple[list[Unit], list[Unit]]:
    """上阵席位行域读口:``deployed`` 视图 → 紧缩单位行(前排在前,空槽跳过;子表序 = 物理槽序);视图未观察(None)按空行计。
    紧缩序不含位置信息——需要物理槽位的消费面(装备分配 occupied 键/落位计划)改读 ``gs.deployed.value`` 按下标直址,禁从本口输出反推槽位。"""
    return deployed_rows_of_view(getattr(gs.deployed, 'value', None))


def bench_units_of(gs: GameState) -> list[Unit]:
    """备战席单位读口:BenchView 槽序中 ``kind='unit'`` 槽的内嵌 ``Unit``(frozen 本体,顺序 = 物理槽序);bench 未观察 = []。
    占位件(kind ∈ tome/bookcard/supply_box)与空槽不计,占位件消费面走 ``gs.bench.value.slots`` 的 kind 面。"""
    view = gs.bench.value
    if view is None:
        return []
    return [s.unit for s in view.slots
            if s is not None and s.kind == 'unit' and s.unit is not None]


def bench_leftmost_unit_of(gs: GameState) -> Unit | None:
    """备战席最左侧单位读口:槽序头第一单位(占位件/空槽跳过,复用 :func:`bench_units_of` 槽序保序读口)。
    bench 未观察/无单位 = None;cost=0 系统单位照常返回(零发放门在消费端 xp>0)。"""
    units = bench_units_of(gs)
    return units[0] if units else None


def bench_entries_of(gs: GameState) -> list[BenchSlot]:
    """备战席占席条目读口(紧缩序):BenchView 槽序中占席槽(``kind != 'empty'``,单位与占位件都在内)的 ``BenchSlot``,顺序 = 物理槽序;bench 未观察 = []。
    占位件恒在域内,消费端按 kind 分流;只要单位身份的读数走 :func:`bench_units_of`。"""
    view = gs.bench.value
    if view is None:
        return []
    return [s for s in view.slots if s is not None and slot_occupies(s.kind)]


def bench_view_slots_of(gs: GameState) -> list[BenchSlot | None]:
    """备战席槽位表读口(全槽含空):BenchView.slots 原序(slots[i] = 物理槽 i+1;空槽与占位件都在域内);bench 未观察 = []。
    守卫/对位类消费(按状态容器下标取槽、断言槽身份);身份读数经 ``cw_exec_state.bench_slot_unit`` 解包。"""
    view = gs.bench.value
    return list(view.slots) if view is not None else []


def back_capacity_of(gs: GameState) -> int:
    """后排格数读口:back_layout 真值(值域 6-9,平常 6/宝钻扩展 7/8/9,>9 域外 8 格超集);未观察帧退机制基线 6。
    ``max_units_of`` 封顶域与本读口同式,消费面禁内联第二份。"""
    back = gs.back_layout.value
    return int(back) if back is not None else 6


def observed_back_slot_count(gs: GameState) -> int | None:
    """后排格数的观察读口:字段来源是观察且值非空才返回,否则 None。
    没传 ``back_slot_count`` 的动作 op(拖角色、穿装备、用工具、卖场上角色)用它取点击档位。开局预填的 6 来源是 ``logic_rand``、不是读到的画面;没预填过的容器来源缺省是观察但值为空——两种都说明还没读过屏,调用方按「对局状态没就绪」带原因失败。
    与 :func:`back_capacity_of`(未观察退基线 6)分工:那个给策略算容量,这个给动作 op 取档位,不许拿基线顶上。
    """
    layout = gs.back_layout
    if layout.source == 'observation' and layout.value is not None:
        return int(layout.value)
    return None


def cap_observed_of(gs: GameState) -> bool:
    """可上阵上限读数就绪与否:deploy_cap 或 level 有观察读数才算;开局预填(来源
    logic_rand 的猜测值)与缺读都不算,与 :func:`observed_back_slot_count` 同口径。
    消费面 = 统一拖动 op 的上阵已满闸与策略生成端的同判据前置(单一源,禁第二份内联)。"""
    cap = gs.deploy_cap
    if cap.source == 'observation' and cap.value is not None:
        return True
    level = gs.level
    return level.source == 'observation' and level.value is not None


def deployed_count_of(gs: GameState) -> int:
    """上阵**单位数**读口(两行现值单位计数;``deployed_rows_of`` 缺行 = 空行缺省)。
    团队规模占用数口径见 :func:`team_size_used_of`(单位数 + 主角光环持有者额外占用)——席位/板满判定应用后者。"""
    front, back = deployed_rows_of(gs)
    return len(front) + len(back)


def team_size_of_units(units: Iterable[Unit | None], aura_cost: int,
                       aura_slot: int | None) -> int:
    """上阵规模占用数 = 单位数 + 主角光环持有者的额外占用。
    [索引定义] units = 上阵槽位表按物理槽序摊平:前排 4 格在前(DEPLOYED_FRONT_CAPACITY_DEFAULT 个位置,空格为 None)、
    后排接在后面;aura_slot = 前排 1 基物理槽号(1..4),取值时机 = 调用方给的那一刻(读链给当帧读数、
    读口给对局状态现值);aura_cost = 所选光环的团队规模代价,代价不大于 1 或归属槽上没有单位时不加。"""
    slots = list(units)
    size = sum(1 for u in slots if u is not None)
    if aura_slot is None or aura_cost <= DEFAULT_TEAM_SIZE_PER_UNIT:
        return size
    slot = int(aura_slot)
    if not (1 <= slot <= DEPLOYED_FRONT_CAPACITY_DEFAULT) or slot > len(slots):
        return size
    if slots[slot - 1] is None:
        return size
    return size + aura_cost - DEFAULT_TEAM_SIZE_PER_UNIT


def team_size_used_of(gs: GameState) -> int:
    """上阵规模占用数读口 = 上阵单位数 + 主角光环持有者的额外占用;额外占用只在「持有者在场上 ∧ 所选光环代价 > 1」(``chosen_aura`` × ``aura_slot`` 指向的前排槽非空)时计入,对应官方原文「**上阵**该角色占用 N 团队规模」。
    光环代价事实单一源 = :func:`knowledge.cw_aura_facts.aura_team_size_cost`(注册表效果原文派生);持有者不在场/归属槽未知/无光环/代价 1 → 与 :func:`deployed_count_of` 逐位相同;sim 无光环选择呈现面,恒等于单位数。
    板满/空位判定消费本读口(``max_units_of`` 为上限):占用 > 上限即超限态(游戏红字告警、出战被静默拒绝),常规口径「上限 − 单位数」识别不出它。"""
    from sr_od.application.currency_war.knowledge.cw_aura_facts import (
        aura_team_size_cost,
    )
    cost = aura_team_size_cost(gs.chosen_aura.value)
    slot = gs.aura_slot.value
    view = gs.deployed.value
    if view is None:
        return team_size_of_units((), cost, slot)
    front = list(view.front_slots or [])
    front += [None] * (DEPLOYED_FRONT_CAPACITY_DEFAULT - len(front))
    return team_size_of_units(front + list(view.back_slots or []), cost, slot)


def team_size_over_cap_of(gs: GameState) -> bool:
    """团队规模超限判定(派生):占用之和 > 可上阵上限(``max_units_of``)。"""
    return team_size_used_of(gs) > max_units_of(gs)


def max_units_of(gs: GameState) -> int:
    """可上阵数状态容器版派生:deploy_cap 真值(≥level 才采信,防抖漏网兜底 level)封顶 = 前排恒 4 + back_layout 动态真值(缺省 6 = 机制基线,值域 6-9;封顶取值单一源 = :func:`back_capacity_of`)。"""
    from sr_od.application.currency_war.kernel.cw_exec_state import (
        DEPLOYED_FRONT_CAPACITY,
    )
    level = level_of(gs)
    cap = gs.deploy_cap.value
    base = cap if (cap is not None and cap >= level) else level
    return min(base, DEPLOYED_FRONT_CAPACITY + back_capacity_of(gs))


def scalar_projection_state(gold: int, level: int, plane: int,
                            round_num: int,
                            strategies: list[str] | None = None) -> GameState:
    """无 session 标量投影结构(一次性视图):服务「只有标量、无 session/无现成状态容器」的调用面,现役唯一消费 = ``cw_economy.get_node_goal`` 全参支。
    字段契约要点:node = NodeKey(plane, round_num, kind='')(帧未识别的忠实镜像,禁写词表值冒充真值);xp/streak/deploy_cap/plane_bosses/enemy_affixes/active_env/equips/level_up_cost/selected_difficulty 不写(保持 None)。
    一次性视图禁向状态流水落行(投影非局内事实);actor = 本函数登记名。
    """
    gs = GameState(schema_version=GAME_STATE_SCHEMA_VERSION)
    global _STATE_JOURNAL_SINK
    _saved_sink = _STATE_JOURNAL_SINK
    _STATE_JOURNAL_SINK = None
    try:
        _ev = SIM_SYNTHESIZED
        _sig = ChannelSig(family='obs', actor='scalar_projection_state',
                          mode='synthesized')
        gs.observe(gs.node,
                   NodeKey(plane=int(plane), round_num=int(round_num),
                           kind=''),
                   evidence=_ev, sig=_sig)
        gs.observe(gs.gold, int(gold), evidence=_ev, sig=_sig)
        gs.observe(gs.level, int(level), evidence=_ev, sig=_sig)
        gs.observe(gs.back_layout, 6, evidence=_ev, sig=_sig)
        gs.observe(gs.bench,
                   BenchView(slots=[BenchSlot(kind='empty')]
                             * BENCH_CAPACITY_DEFAULT,
                             capacity=BENCH_CAPACITY_DEFAULT),
                   evidence=_ev, sig=_sig)
        gs.leave_screen(gs.shop, sig=_sig)
        gs.leave_screen(gs.encounter, sig=_sig)
        gs.leave_screen(gs.supply, sig=_sig)
        if strategies:
            gs.observe(gs.active_strategies, list(strategies),
                       evidence=_ev, sig=_sig)
        from sr_od.application.currency_war.kernel.cw_economy import (
            REFRESH_COST_BASE,
        )
        gs.observe(gs.shop_refresh_cost, int(REFRESH_COST_BASE),
                   evidence=_ev, sig=_sig)
        gs.mark_frame_obs('full')
    finally:
        _STATE_JOURNAL_SINK = _saved_sink
    return gs


