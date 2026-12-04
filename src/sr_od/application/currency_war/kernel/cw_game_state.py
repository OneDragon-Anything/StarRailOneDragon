"""货币战争 GameState 局内记录(迁移批次一骨架)。

**字段级规格** = 本模块各字段定义处注释(语义/取值时机/写入端/边界逐字段就地声明);
**状态容器行为规范**(值怎么进来、怎么算对错、字段怎么设计)=
``skills/sr-od-dev-currency-war/references/game-state.md``。
GameState(正名前暂名 BoardState,后果节+ 待裁决7)= 当前仍为真的局内已知事实快照:单例,每局新建,
只描述「此刻」;画面 op 与决策 op 写,策略器读(设计 §1)。历史序列归遥测,
不经本结构。

**局面表示单一载体**(benchchar-retirement P5 起):本状态容器 = 实机真值
记录模型(只记录实机会产生的已知事实),sim 后端/实机操作链/策略决策
同吃状态容器。旧推演内核帧与帧→状态容器合成口已停用(benchchar-retirement P5)——生产写入 = **写入口直写**(sim 状态副本写入分支
obs 写点与动作分支 logic_action 上报函数族,统一经渠道签名写入口落字,
渠道族封闭集见下文遥测段);
测试种子 = 测试仓 builder 直写状态容器域(与观察链同写入口)。字段准入按设计 §8.8 治理三件:派生量(席空数/席满判定/羁绊计数
board/羁绊下档阈值)是计算函数不存储(board 读时按上阵行现算,见 :attr:`GameState.board`);识别质量位是写入闸门不存储(失读统一口径 =
carried/机制性 None)。

**两个关键结构**(设计 §2.4;预期条目表已废,勿复活):
1. 帧观察完整度标注 + 心跳——标注(full/view/none)消费即清;停更检测
   哨兵用只增不减的写点序号 :attr:`GameState.write_seq`,不用标注现值。
2. gs_schema——域粒度版本映射(缺域键 = 该域未建模)。

**两态直写**(2026-09-11 用户裁定):字段来源只保留 observation
与 logic 两种——逻辑推算值经 :meth:`GameState.write_logic` 直接写字段
(source=logic,策略器立即可读),expect/confirm 两步机制(预期条目表/
PendingEntry/confirm 转正/discard_expected)全套废除;逻辑态错误 =
代码 bug(修推算代码,不靠运行时待办对账兜底)。以实际观察为准原则不变:
下一帧实读覆盖 logic,失配缺陷台账留存证据。

**逻辑随机态**(来源 logic_rand,:meth:`GameState.write_logic_rand` 直写):
逻辑态的随机效果扩展——**效果随机的动作采样链**写入:上报函数真掷
随机,把采样结果当真实发生走完整确定性链;值 = 一个可能局面的快照
(采样值/未变标记/确定外壳三形态),真值结构上不可由推算钉死(实机上
采样是猜测,sim 里采样即状态副本真值——同一上报函数两副面孔)。与逻辑态的
两条语义分界:①观察覆盖差异 = 随机效果落地,**预期内非 bug**——只落
``logic_rand_outcome`` 台账行留存证据(无告警无停机,随机模型校准遥测面),
不进失配三分流;②策略器消费前**必须重观察**(查询口 =
:meth:`GameState.logic_rand_fields`;跨动作污染继承在写入口自动生效,
见 :meth:`GameState._write_logic_frame`「污染继承」节)。

**开局初始值与锚定标志**:局状态容器经 :func:`game_state_of` 缓存单例支每局全新创建
即以开局初值播种 A 类字段(:func:`seed_opening_state`,随机态通道——
确定值外壳未验证,首观察静默覆盖,差异只落 ``logic_rand_outcome`` 台账
行);:attr:`GameState.prep_anchored` = 锚定标志,首次备战 heavy 锚定成功
置位(生产唯一写点 = reconcile 同点,粘性无复位),未锚定期状态容器逻辑写
通道规则的解析读口 = :func:`prep_anchored_of`、择道口 =
:func:`anchor_aware_write`;carry 失读沿用对随机态
来源不适用(随机态值不是「上次好值」,不洗白)。

**单例宿主** = session 旁表(:func:`game_state_of`;同 ``cw_exec_state``
旁表模式,弱引用表 + 桩面兜底)——session 对象 = 局身份,新局新 session
即天然新建,符合「单例,每局新建」。

**统一 state 遥测升级(常开化后形态)**:写入 API 全部带**必填**渠道签名
(:class:`ChannelSig`,渠道族封闭集 obs/logic_action/logic_hook + 字段级
质量元数据;R5 迁移规划,集内无空 actor 行);:attr:`GameState.write_seq`
升格为**版本 id**(每次写入单调分配,不重不漏,:meth:`GameState.current_version`
读口);每次写入落一行**自足状态流水**(行 = 改了什么 + 渠道签名 + 版本 id +
写入后完整 state 快照,行行自足查询直接读——无快照基准/无对账自检/无前溯推导,
禁回归)。落盘由 :mod:`sr_od.application.currency_war.kernel.cw_state_journal`
承载,**无条件常开**(生产装配接入点两处 = ``currency_war_app`` 的
``CurrencyWarApp.__init__`` 与手动局开局原语 ``CwMatchContextBegin``,都经
``decision_assembly.install_match_telemetry``;另加局状态容器单例建立点
兜底——遥测装配 = game state 职责(用户裁定 2026-09-15 精化令):触发
只钉 :func:`game_state_of` 建立路径,GameState 构造器零装配逻辑;无开关;
行落盘另以 sink 在场与 run_id 在场为准,sink 缺席 = 行不落而写路径照常——
记录被动,不改写路径语义)。新增**逻辑态
派生域与画面上下文域**:``prev_screen``/``current_screen``
(①观察汇聚写)+ ``top_bar_raw``(顶栏原文,**观察层**,observe() 只落原始
读数)+ ``node_pos``(**两态序键**:观察锚定态 = observe_node_anchor 直写
observation / 推进未确认态 = 终结动作上报 write_logic;值载体 =
``(位面, 轮)`` 元组键(:data:`cw_node_schedule.NodePos`),全局编号
表示已废弃)。
**节点推进触发模型(动作上报化,四推断分支已停用)**:序位前进唯一
落账入口 = 推进生效原语 :func:`advance_node_effective`(动作上报
:func:`report_node_advance` / 观察锚定补推 :func:`observe_node_anchor`
两路径,效果推进尾段同临界区);跨位面由后继原语
:func:`cw_node_schedule.sequence_next` 承载;推进去重键 =(run_id,
生效序位)。类型派生 = BOSS 简报屏直定
(经 ``kernel/cw_screen_report/boss_briefing.py``,目标 = 现 hist)+商店
面板查现行链(``observe_screen_context`` 商店分支;链观察载体
TokenCell/NodeChain,写端 = 过渡屏 transition_row + 备战帧 prep_row,
字段 node_path/node_path_baseline)。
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
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    # LostNodeRef 宿主 = cw_economy(其运行时 import 本模块,反向即循环;
    # pending_loss 字段类型面 TYPE_CHECKING 承载)
    from sr_od.application.currency_war.kernel.cw_economy import LostNodeRef

    # 选项类宿主 = cw_events(其模块级 import 本模块,反向 import 即循环;
    # TYPE_CHECKING 承载,运行时零依赖)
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

# 决策帧关联标记读口(kernel→kernel 单向依赖,对方零 import 不成环):回执
# 写行时 take 读后清并入 dtag,键语义 = note_action_receipt docstring 的
# dtag 条(回执契约权威版本 = 该 docstring)。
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

# 失配处置策略(豁免注册表 + 失配告警钩子槽;kernel→kernel 单向依赖,
# 对方零依赖本模块)。observe() 失配三分流路由消费(见 _route_logic_mismatch)。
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

# 同桶直调(kernel→kernel 合法;遥测装配 = game state 初始化职责,用户
# 裁定 2026-09-15)。本模块无反向模块级 import(其 kernel 依赖均为函数内
# 惰性),模块级 import 不成环。
from sr_od.application.currency_war.kernel.cw_state_journal import (
    ensure_journal_assembly,
)
from sr_od.application.currency_war.kernel.cw_world_decl import WorldDecl

if TYPE_CHECKING:
    pass


# ============================================================ 常量

#: 备战席容量默认恒 9,不随等级/职级变化(现役同口径常量 =
#: ``cw_state.BENCH_CAPACITY``)。唯一改写源 = 节省工位时限效果(激活期 3、
#: 3 节点后自动回 9,经效果账本 §5.1 逻辑写入)。
BENCH_CAPACITY_DEFAULT: int = 9

#: 上阵前排物理槽位数(恒 4;同值常量 = ``cw_exec_state.DEPLOYED_FRONT_CAPACITY``,
#: 3.1 状态容器合并起状态容器侧自有单一源,换算层停用后唯一)。
DEPLOYED_FRONT_CAPACITY_DEFAULT: int = 4
#: 上阵后排基线槽位数(动态容量 6-9 的下限;同值常量 =
#: ``cw_exec_state.DEPLOYED_BACK_CAPACITY``)。定长 10 下标工作表(3.1
#: 窗口期桥/tracked 主账坐标系)的后排段长 = 本值,扩展格 7-9 超出其
#: 表示域(既有 tracked 硬上限边界,3.2 随 tracked 停用续覆盖)。
DEPLOYED_BACK_CAPACITY_DEFAULT: int = 6

#: 行级 schema 版本。域版本映射见 ``DEFAULT_GS_SCHEMA``。
#: 版本 2 = 上阵域合卷(front_row/back_row 两紧凑行域 → deployed 单字段
#: DeployedView 完整槽位表旧档 restore 经迁移函数
#: 单次转换,见 ``restore_state_snapshot``)。
GAME_STATE_SCHEMA_VERSION: int = 2

#: 域粒度版本映射的当前全集(缺域键 = 该域未建模,禁建「None=未建模」占位
#: 字段)。域增删或字段语义破坏性变更时 bump 对应域版本。
DEFAULT_GS_SCHEMA: dict[str, int] = {
    'node': 2,              # node/node_path/node_path_baseline(域版本 2 =
                            # node_path 值形 NodeChain 载体(逐格 TokenCell 元数据)
                            # + 基线链字段 node_path_baseline)
    'units': 3,             # deployed(单字段 DeployedView 完整槽位表)/bench/back_layout
                            # (域版本 3 = Unit 值形状扩尾字段
                            # uid(实例号,typed 结构扩字段 = 值形状变更,域版本
                            # bump 契约先例 = supply 域版本 3;旧档 Unit dict 无
                            # uid 键,_unit_from_dict 宽容读缺省 None = 旧档
                            # 兼容);版本 2 = front_row/back_row 两紧凑行域
                            # 合卷为 deployed 单字段(状态容器合并,
                            # 空槽 None 显式、位置 = 子表下标派生);版本 1 = 紧凑行域两字段)
    'economy': 1,           # gold/level/xp/streak/hp/level_up_cost
    'match_facts': 8,       # 职级/对局类型/敌人难度/boss/词缀/环境/持卡/定时道具队列
                            # (域版本 8 = board 字段退役为读时现算,快照
                            # values.board 保留为现算键;域版本 7 = 新增
                            # yingyue_cost_tier 飞光·映月策略赋予型景元当前
                            # 费用档;域版本 6 = 新增
                            # pending_item_grants 定时道具发放队列;域版本 5 =
                            # 恢复局旗标 resumed_match 已停用删除(零逻辑消费,勿复活);
                            # 域版本 4 = 新增 lv999_cost_tier 银狼LV.999 当前费用档;域版本 3 =
                            # 接管补采计数/完成标志两字段停用——补采编排归
                            # CwEntryPlaneIntel,真值经写门落
                            # plane_bosses/enemy_affixes;域版本 2 = 接管/恢复字段迁入,
                            # 渠道③接管协议 logic_hook)
    # (refresh_counters 域不在状态容器:三字段住效果
    #  账本 ActiveEffectInventory(统一计算,写端 = 刷新上报函数)。)
    'node_screen_refresh': 4,  # 节点屏刷新计数组(遭遇/补给/环境/策略逐卡)
                               # 域版本 4 = encounter 侧换剩余语义(旧「已用」计数与
                               # per-visit 位停用,新增顶层字段 encounter_refresh_left);
                               # 域版本 3 = supply 侧换剩余语义(旧「已用」计数停用,
                               # 新增顶层字段 supply_refresh_left)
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
    'aura_selected_slot': 1,   # 被选中的光环卡位(主角光环选择画面观察上报;动作 op 点卡前读)
    'tea_break_opts': 1,       # 幕后茶歇交互选项槽(str;随局随机无标准注册表,不适用观察标准化门)
    'tea_break_opts_xy': 1,    # 幕后茶歇选项坐标伴随域(选择坐标观察上报,op-layer.md §1.1)
    'adventure_partner_name': 1,  # 茶歇对话伙伴名(str;观察数据唯一去处 = game state,白话禁令裁定)
    'adventure_card_opts': 1,  # 茶歇对话选项卡槽(str;随局随机无标准注册表,同 tea_break_opts 口径)
    'adventure_card_opts_xy': 1,  # 茶歇对话选项卡坐标伴随域(选择坐标观察上报,op-layer.md §1.1)
    'aura_select_opts': 1,     # 主角光环卡名固定二槽(str;左=idx 0;观察标准化门适用,cw_spot_lights 注册表)
                               # (光环卡中心/预览槽坐标两伴随域已退场:槽位是固定建档几何,
                               # 动作直接读画面档〔备战部署同口径〕,agent 走 analyze_screen extras;
                               # 旧档携两键 restore 自然忽略,零迁移)
    'aura_protagonist': 1,     # 中央主角槽里显示的角色规范名(本轮选定主角;拖进去就变,
                               # 确认前就可读;空槽/没认出 = None 不写沿用旧值)
    'aura': 2,                 # (域版本 2 = 新增 chosen_aura 选中光环标准名,与 aura_slot
                                # 同属主角光环归属事实、选择记账同拍写;版本 1 = 仅
                                # aura_slot 归属槽。持久局面事实非画面附加载荷,
                                # 不入 _PAYLOAD_DOMAINS——光环跨帧存续)
    'team_size': 1,            # team_size_used 团队规模占用数观察值(「X/Y」的 X;
                                # 派生值 team_size_used_of 为计算函数不入字段)
    'expert_invite': 2,        # 专家邀请函选卡载体(ExpertInvitePayload;域版本 2 =
                               # payload 扩选项坐标字段 card_points/cash_point
                               # (选择坐标观察上报,op-layer.md §1.1);版本 1 =
                               # 契约扩员 12→15)
    'train_shop': 1,          # 开拓商店三字段 train_shop_balance/train_shop_cards/train_shop_spent
                               # (观察上报唯一写端;买商品、刷新两个动作 op 上报零写)
    'inventory': 1,         # equips/consumables/免战牌(〔勘误:免战牌权威版本=effect_inventory.remaining_uses——本域不含其字段〕)
    'spheres': 1,           # 晶矿(不占席)
    'ore_rewards': 1,       # 矿附着奖励域(
                            # 随机态,键 = 矿身份最新观察坐标 'x,y')。独立键
                            # 不并入 spheres bump——spheres 本体未变,bump 会
                            # 对旧档谎报域内容变更
    'ore_declared_pending': 1,  # 声明待兑现队列(同迭代;元素 (env, plane, gold),
                                # 电平入队/消费/过期三个登记入口,正本 =
                                # flow/projection_contract.md §2)
    'ore_declared_done': 1,     # 声明已消费标记(同迭代;幂等守卫第二分支,
                                # 元素 (env, plane),位面过渡随 pending 同清理)
    'env_grants_done': 1,       # 环境条件发放已发标记(正本 =
                                # flow/projection_contract.md §2;元素
                                # (env,条件键),发放刻追加局内恒存)。
                                # 独立键版本 1
                                # 不并入他域 bump——他域本体未变,先例 =
                                # ore_rewards 不并入 spheres
    'env_grant_deploy_locks': 1,  # 环境发放角色上场锁(星核猎手契约;
                                # 实例粒度,元素 (char_id, uid, 解锁序位
                                # NodePos))。独立键版本 1,同 env_grants_done
                                # 先例不并入他域 bump
    'env_grant_uid_seq': 1,     # 环境发放实例号发号计数器(int 保型
                                # 直通免 rebuild 登记)。独立键版本 1,同上
    'pending_item_opens': 1,    # 环境倒计时件开盒队列(正本 =
                                # kernel/cw_gain_chain.py 倒计时开盒通道;
                                # 元素 (件名, 解锁序位 NodePos))。独立键
                                # 版本 1,同 env_grants_done 先例不并入
                                # 他域 bump
    'pending_strategy_offers': 1,  # 策略延时 offer 倒计时队列(元素
                                # (触发卡规范名, 剩余节拍))。独立键
                                # 版本 1,同 env_grants_done 先例不并入
                                # 他域 bump——他域本体未变
    'pending_strategy_grants': 1,  # 策略延时发放倒计时队列(元素
                                # (触发卡规范名, 剩余节拍);与 offer
                                # 族并列独立域,发放条目 = 状态副本发放写入)。
                                # 独立键版本 1,同 env_grants_done 先例
                                # 不并入他域 bump——他域本体未变
    'strategy_conditional_done': 1,  # 策略卡条件发放已发标记(策略卡
                                # 条件条目「首次」封账;元素 = 规范卡名,
                                # 发放成功刻追加局内恒存,详设 =
                                # cw_gain_chain 检查实现 docstring)。独立
                                # 键版本 1,同 env_grants_done 先例不
                                # 并入他域 bump——他域本体未变
    'strategy_char_grant_bindings': 1,  # 绑定型随机角色授予名字绑定域
                                # (键 = 卡规范名,值 = 获得时点采样掷得
                                # 的绑定角色名;每节点复制发放实现唯一发放
                                # 判据,获得效果体 sim 门控写,live 零写
                                # = live 局复制发放实现结构性零触发)。独立
                                # 键版本 1,同 env_grants_done 先例不
                                # 并入他域 bump——他域本体未变
    'strategy_hp_loss_accum': 1,  # 损血档位触发累积器(保险;周期型
                                # 触发器全程累计实际损血,发放刻取模,
                                # 无 done 一次性标志位;int 保型直通免 rebuild
                                # 登记,同 env_grant_uid_seq 先例)。
                                # 独立键版本 1,同 env_grants_done
                                # 先例不并入他域 bump——他域本体未变
    'strategy_bond_battle_armed': 1,  # 策略卡羁绊条件战后发放武装标记
                                # (两拍制:结算拍评估条件置 True、节点
                                # 窗拍交付后置 False;三态 None=未观察/
                                # False=已消费/True=武装,None 系设计
                                # 语义不种开局初始值;bool 保型直通免
                                # rebuild 登记,同 env_grant_uid_seq
                                # 先例)。独立键版本 1,同 env_grants_
                                # done 先例不并入他域 bump——他域
                                # 本体未变
    'strategy_death_save_used': 1,  # 死亡救援一次性标志位(藏一手;每局首次
                                # 致死触发救援发放刻置位,局内恒存,
                                # 三态 None=未判定/False=已判定未触发/
                                # True=已用,None 系设计语义不种开局
                                # 初始值(同 strategy_bond_battle_armed
                                # 先例);bool 保型直通免 rebuild 登记,
                                # 同 env_grant_uid_seq 先例)。独立键
                                # 版本 1,同 env_grants_done 先例不并入
                                # 他域 bump——他域本体未变
    'strategy_gold_next_nodes_left': 1,
                                # 分期金剩余发放条数状态容器(长期主义系「现在及
                                # 接下来 count 次进节点每次 amount 金」的
                                # 递减状态;键 = 卡规范名,值 = 该卡剩余
                                # 发金条目数自然数;拿卡落地拍初始化 =
                                # 注册值 gold_next_nodes_count,节点窗
                                # 收入段每窗递减,sim 门控写,live 零写)。
                                # 独立键版本 1,同 env_grants_done 先例
                                # 不并入他域 bump——他域本体未变
    'strategy_bond_tier_fired': 1,
                                # 策略卡羁绊档位条件发放已发档位一次性标志位(元素
                                # = '<卡名>#<档位>' 复合键,逐档「首次」
                                # 封账,发放落位刻追加局内恒存;判据单一
                                # 源 = cw_gain_chain 检查实现 docstring)。
                                # 独立键版本 1,同 env_grants_done 先例
                                # 不并入他域 bump——他域本体未变
    'strategy_grants_done': 1,  # 策略卡赠礼条件双条目已发标记(元素 =
                                # '<卡名>#<条目键>' 复合键,「首次」封账,
                                # 发放落位刻追加局内恒存;判据单一源 =
                                # cw_gain_chain 检查实现 docstring)。独立
                                # 键版本 1,同 env_grants_done 先例不
                                # 并入他域 bump——他域本体未变
    'pending_kechuan_leaves': 1,  # 佩佩客串离场倒计时队列(元素 =
                                # (单位 uid, 剩余节拍);发放刻入队 =
                                # cw_gain_effects 具名角色工厂,节点边界
                                # tick 递减 / sim 窗收尾弹除回写,拿卡
                                # 后第 N 后继节点窗收尾离场)。独立键
                                # 版本 1,同 env_grants_done 先例不
                                # 并入他域 bump——他域本体未变
    'unlocked_experts': 1,      # 本局已解锁入池专家顾问规范名(获得链
                                # advisor 道解锁原语 _unlock_experts 追加
                                # 去重;池派生消费 = cw_pool。独立键版本 1,
                                # 同 env_grants_done 先例不并入他域 bump
                                # ——他域本体未变)
    'forge_privilege_charges_left': 1,  # 刃锻特权化剩余生效次数(锻冶
                                # 专家:刃次数账权威版本;穿报刃锻支消耗/
                                # 获得链计数钩子充能,Field 缺省承载
                                # 开局 1 零置位写状态分支)。独立键版本 1,同
                                # env_grants_done 先例不并入他域 bump
                                # ——他域本体未变
    'forge_privilege_gained_count': 1,  # 刃锻特权化装备获得计数器(锻冶
                                # 专家:刃「每获得10件」扩次账;获得链
                                # 原语尾段 +1,Field 缺省承载开局 0)。
                                # 独立键版本 1,同 env_grants_done 先例
                                # 不并入他域 bump——他域本体未变
    'giftbox_sight': 1,         # 战利品区惊喜盒板件 ⏳N 读数观察域(纯旁路
                                # 证据域;元素 = 最近
                                # 一次上报帧的可读读数集 tuple[int, ...])。
                                # 独立键版本 1,同 env_grants_done 先例
                                # 不并入他域 bump
    'node_seq_by_plane': 1,     # 逐位面节点序列场字段(「人身意外险」设计迭代:
                                # 键 = 位面 1 基,值 = 节点类型序;逻辑态,
                                # 注册后恒全量;双写端与 None 回退契约见
                                # 字段定义注释。独立键版本 1,同 env_grants_done
                                # 先例不并入他域 bump)
    'substate': 1,          # 分类子态/事件浮层
    'shop': 2,              # 商店开态 payload(域版本 2 = ShopPayload 扩
                            # 牌行点击坐标字段 card_points(选择坐标观察上报,
                            # op-layer.md §1.1))
    'encounter': 2,         # 遭遇屏 payload(域版本 2 = options 形状
                            # 升级 typed EncounterOption)
    'supply': 4,            # 补给屏 payload(域版本 4 = SupplyOption 扩
                            # kind/anchor_text 卡名行类型字段(箱组合卡/
                            # 未知文本三分类;typed 选项结构扩字段 = 值形状
                            # 变更,域版本 bump 契约);域版本 3 = SupplyOption
                            # 扩 extra_equips 附加装备元组(列 = 角色+装备组,
                            #  过剩经费;域版本 2 = options
                            # 形状升级 typed SupplyOption)
    'event_choices': 1,     # 十事件屏 chosen_*(事件选择)
    'settlement': 1,        # 结算真值组 + hp 保底事件位
    'effects': 1,           # 在场效果激活账本(非 Field 载体)
    'derivation': 5,        # 逻辑态派生域与画面上下文域(R1 §3.1.4;域版本 5 =
                            # 节点域换键(序键字段整体停用换 (位面,轮) 元组键
                            # node_pos/node_hist_pos 承载);历史:4 = node_ord
                            # 两态生命周期 + 四推断分支整体停用(切换批:
                            # 推进 =
                            # 终结动作上报/观察锚定,弹窗/位面过渡/BOSS简报/
                            # 备战四条分支与守卫族常量删除);
                            # 3 = 字段层次终极版,1=R1 两条分支双字段,2=单字段双层)
    'receipts': 1,          # 动作回执域(R2 §3.1.1-4/§3.2.5:普通 Field 域滚动窗,唯一写点 = note_action_receipt)
    'match_final': 1,       # 局终域(runs 并入载体:一段一行,
                            # 恢复局跨段 = 多行,game 级聚合取段序末行;唯一
                            # 写点 = write_match_final,actor=MatchClose)
    'round_ledger': 1,      # 轮内新鲜度账(round_fresh_buys;渠道②动作上报,
                            # 值形状 {'phase': (plane, round_num)|None,
                            # 'names': list[str]},经 record_fresh_buy 唯一入口)
}

#: 画面附加域(显式例外):语义 = 「当前画面的 payload,非当前画面
#: =None」——离开画面置 None 是结构事实非失读,不受 carried 硬边界覆盖。
#: 值 = (属屏, route_clearable) 二元组(路由清点:属屏 = 分发键
#: 建档屏名;route_clearable=False = 插入位置跳过,清点源独占)。`shop` 保留
#: 映射内 False(leave_screen 域守卫依赖,清点由既有两处显式口独占);
#: `prep_obs` 不入映射(语义豁免)。选项坐标伴随域(`*_opts_xy` 族 /
#: payload 坐标字段,选择坐标观察上报 = op-layer.md §1.1)与名字域同属屏、
#: 同 route_clearable 已登记——离屏清场坐标域与名字域同格,防跨屏携陈值。
_PAYLOAD_DOMAINS: dict[str, tuple[str, bool]] = {
    'shop': ('货币战争-备战-开商店', False),
    'encounter': ('货币战争-遭遇节点', True),
    'supply': ('货币战争-补给', True),
    'supply_opts_xy': ('货币战争-补给', True),
    'invest_strategy_opts': ('货币战争-投资策略', True),
    'invest_strategy_opts_xy': ('货币战争-投资策略', True),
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
    # 开拓商店商品池四槽(属屏 = 开拓商店面板;离屏即清。同屏的余额、累计消费进度
    # 两个字段是跨帧存续的事实,不入映射)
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


# ---- 画面上下文域常量(R1 §3.1.4/§3.4;观察汇聚漏斗的画面标识映射面)----
# (弹窗分支守卫族/弹窗族清单/位面过渡分支触发面/专属画面类型直定映射四组
#  常量已停用,沿革走 git 历史。)

#: 干净备战帧画面标识(画面建档 screen_name;漏斗 prep_clean/全量路径的
#: 上下文对画面标识,亦是备战锚定写端 ``observe_node_anchor`` 的
#: trigger_screen)。
SCREEN_PREP_FRAME: str = '货币战争-备战'

#: 商店面板块画面标识(节点类型「未定型」零直定——商店对任意节点类型
#: 都开,类型来源 = observe_screen_context 商店分支「查现行链」
#: (:func:`chain_node_type`))。
SCREEN_SHOP_PANEL: str = '货币战争-备战-开商店'

#: 战斗/结算段内相位 token(观察阶段键 battle_or_transit 的上下文对标识;
#: 段内多物理屏,观察阶段键无法细分到建档名,按分支级记录)。
BATTLE_WAIT_CONTEXT: str = '货币战争-战斗等待'

#: BOSS 简报画面标识(BOSS 类型直定的 trigger_screen;类型直定写端 =
#: ``kernel/cw_screen_report/boss_briefing.py``,目标 = 现 hist——去证据门
#: 后上报先于下一节点任何画面渲染恒成立,简报 op 被分派 ⇒ hist 已被
#: settle_confirm 推进至 boss 节点,用户裁定 2026-09-21)。
SCREEN_BOSS_BRIEFING: str = '货币战争-BOSS简报'

#: 结算屏画面标识(动作后果声明 ``next_screen`` 值;档名权威 =
#: currency_war_settlement.yml,与 sim 后端呈现屏同档名,声明化迭代
#: 对照表 #3/#4)。kernel 侧消费 = 出战/遭遇上报的声明构造。
SCREEN_SETTLE: str = '货币战争-结算'


#: 帧观察完整度三档(关键结构 2)。
FrameObsLevel = Literal['full', 'view', 'none']

#: 来源五分类字面量(observation/logic = 两态制本态,logic_rand =
#: 逻辑随机态扩展,carried/prior = obs 族来源子模)。
FieldSource = Literal['observation', 'logic', 'logic_rand', 'carried', 'prior']

#: sim 合成口统一 evidence 标记(sim 侧真值合成恒带)。
SIM_SYNTHESIZED: str = 'sim:synthesized'


# ============================================================ 渠道签名(R1 统一写入口)

#: 渠道族封闭集(设计 §3.2.1;裁定 1 的三写入源,集外值 = 红):
#: obs = 画面 op 观察 / logic_action = 动作 op 逻辑计算 / logic_hook = 流程
#: hook 驱动的逻辑计算(含节点推进派生规则)。carried/prior/synthesized 不是
#: 第四源,是 obs 族内的来源子模(由 mode 承载)。
CHANNEL_FAMILIES: tuple[str, ...] = ('obs', 'logic_action', 'logic_hook')

#: obs 族子模词表(mode):真读 / 失读沿用 / 开局先验 / sim 真值合成。
OBS_MODES: tuple[str, ...] = ('read', 'carried', 'prior', 'synthesized')

#: obs_event 事件词表封闭集(行型 2:arbitrate=拒读/仲裁拒绝留存证据 /
#: miss=失读留存证据 / popup=弹窗类流程异常留存证据 / chain_diff=链基线
#: vs 现行差异证据行,零状态变更)。集外值 = 红(硬约束 2 同纪律:
#: 事件面漂移要在登记点暴露,禁自由串)。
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
    """显式签名的写入口校验(硬约束 2):渠道族须匹配该 API 的合法族;
    违反显式炸错(禁静默收下——渠道面漂移要在写点暴露)。actor 仅作遥测/
    台账行的动作身份标注,不设白名单闸:上报方是一方代码,写错身份 = 错账,
    由观察对账兜住(账实不符 → 失配告警 → 根因调查)。"""
    if sig.family not in allowed_families:
        raise ValueError(
            f'渠道族 {sig.family!r} 不属本写入口合法族 {allowed_families}'
            f'(§3.2.4 硬约束 2 渠道封闭集)')


@dataclass(frozen=True)
class ChannelSig:
    """渠道签名:每次写入携带的「谁写的、从哪写的、质量如何」
    结构化标注,随状态流水行落盘。

    - family = 渠道族(:data:`CHANNEL_FAMILIES` 封闭集,构造期校验);
    - actor = 写入者身份标注(op 类名/模块名,随行落台账供对账过滤;
      不设白名单闸);
    - screen = 画面标识(obs = 画面建档 screen_name;logic_hook = 关联画面;
      logic_action = None);
    - mode = 渠道族子模(obs 族 :data:`OBS_MODES` / logic 两族恒 compute,
      构造期校验);
    - quality = 字段级质量元数据(字段名 → 标记,承接现役 *_readable 语义:
      真读/兜底可分;词表起步面见设计 §3.2.1,扩面逐字段登记申报);
    - group_id = 一次逻辑计算打包的组标识(②= 'act:<op类名>@<seq>' /
      ③= 'hook:<写入者登记名>@<seq>';组内行同 group)。

    frozen = 行内 sig 不被事后改写(自足行即真相);quality dict 请勿就地
    变更(冻结只保引用位,纪律面约束)。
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

        ``actor`` 是行写出的那一刻取的来源名:MCP 这条路写的行带 ``@mcp`` 后缀
        (:func:`_actor_with_source_mark`),签名对象自己的 ``actor`` 字段不变;
        ``group_id`` 里的名字不加后缀(它已经用 ``@`` 隔开序号)。
        """
        return {
            'family': self.family,
            'actor': _actor_with_source_mark(self.actor,
                                              _row_on_mcp_write_path()),
            'screen': self.screen,
            'mode': self.mode, 'quality': dict(self.quality),
            'group_id': self.group_id,
        }

#: 字段值类型参数(Field 泛型;值域由各字段注解承载,运行期不做 isinstance
#: 门——观察值类型由写入端调用点保证)。
_T = TypeVar('_T')


# ============================================================ 字段状态容器


@dataclass(frozen=True)
class Field(Generic[_T]):
    """一个字段:值 + 来源 + 可选源注记。只存正式值——来源两态 + 随机扩展
    (observation/logic;logic_rand = 逻辑随机态,carried/prior =
    obs 族来源子模,见 §2.1)。

    - observation = 亲眼看到的(识别结果/sim 真值合成,evidence 恒带标记);
    - logic = 决策动作按游戏规则推算的预期效果,经
      :meth:`GameState.write_logic` 直接写入(策略器立即可读),**保持
      logic 不翻 observation**,直到下一次观察覆盖(失配 = 推算
      bug,缺陷台账留存证据,修推算代码);
    - logic_rand = 逻辑随机态:效果随机动作的**采样链**写入口径(值 =
      可能局面快照:采样值/未变标记/确定外壳),经
      :meth:`GameState.write_logic_rand` 写入;观察覆盖差异 = 预期内
      (随机效果落地),不进失配三分流;策略消费前必须重观察;
    - carried = 沿用上次好值,evidence 必带 ``carried:<来源帧>``
      (失读处置①);
    - prior = 历史遥测先验(开局 hp),evidence 必带 ``prior:<来源>``;
      仅限显式申报条目,禁扩散。

    frozen = 帧替换语义的结构保证:写入只能经 GameState API 以
    写时刻现引用为基底换新帧,禁原地改旧帧后跨耗时段写回。
    """

    value: Any | None = None
    source: FieldSource = 'observation'
    evidence: str | None = None


# ============================================================ 单位与槽位


@dataclass(frozen=True)
class Unit:
    """一个单位(前台/后台通用):角色带星级与装备。

    **阵营不存**:阵营是角色静态属性,由 char_id 查角色
    注册表(cw_chars)派生;唯一例外开拓者形态随排(前台=记忆/后台=欢愉),
    由 char_id+当前排推导。禁在 Unit 另存阵营(防注册表双源)。

    **槽位不存**(原 slot 信息位停用):位置 =
    所在子表下标纯派生(deployed = DeployedView.front_slots/back_slots
    下标;bench = BenchView.slots 下标),单位跨域流动时位置由动作载荷
    携带(DeployMove(to_row, to_slot) 等参数即此)。
    """

    char_id: str
    star: int                       # 星级 1..3(合成上限;观察期快照)
    equips: list[str] = field(default_factory=list)
    # 实例号;环境发放链(check_env_battle_grants 经 env_grant_uid_seq
    # 发号 + on_env_gained 赠卡锁分支发放刻同口)与策略链具名角色工厂
    # (cw_gain_effects._make_char_grant_effect 发放刻同计数器发号,T-368
    # 佩佩客串批扩)发放刻赋号,其余恒 None——商店购入/观察重建/
    # 合成产物未承继发号时天然 None(合成承继规则 =
    # cw_gain_chain._merge_inherit_uid,素材已发号 uid 最小值;素材全未
    # 发号产物 None)。锁匹配键(实例粒度上场锁),实例语义 =
    # env_grant_deploy_locks 字段注释(单一源在彼处)。
    uid: int | None = None


#: 后排物理格数上限(布局值域 {6..9} 的上界;用户口述 2026-09-11
#: 重申:平常 6,宝钻/召唤物最多 9。观察写端槽位合法性的硬边界——
#: 超此即读链漂移,丢弃留存证据)。
DEPLOYED_BACK_CAPACITY_MAX: int = 9


@dataclass(frozen=True)
class DeployedView:
    """上阵统一槽位视图(同族先例 = BenchView / ShopPayload.cards;
    状态容器合并:front_row/back_row 两紧凑行域合卷)。

    - front_slots[i] = 前排物理槽 i+1(定长 4,下标 = 前排物理槽-1);
    - back_slots[j] = 后排物理槽 j+1(动态容量 6-9,随布局扩容;容量变化
      = 整视图结构性写,先例 = BenchView.capacity 随效果改写);
    - 空槽 = None 显式:槽位直址 = (子表,下标),「紧凑下标 ≠ 物理槽位」
      家族病灶(席位第二账的存在理由)在本模型下结构性消失;
    - 一次写 = 一次完整语义变更(换排/替换/空槽上场 = 单字段整值替换,
      frozen 帧替换,先例 = wear_equip 的域整表重建写法)。
    """

    front_slots: list[Unit | None] = field(default_factory=list)
    back_slots: list[Unit | None] = field(default_factory=list)


def deployed_view_of_hits(front_hits: list, back_hits: list,
                          back_capacity: int | None = None) -> DeployedView:
    """观察读链命中 → 上阵视图(观察写端值构造单一源;读侧仍分排读屏)。

    - hits 元素 = ``(排内 1 基槽号, Unit)``(identify_slots 直产,槽位对
      携带——Unit 本体无槽位信息位,位置只在读链局部存在);
    - back_capacity = 后排读到的槽位数(布局选档产物);缺省按 6 基线
      (布局未知帧只读前排时保持 6 槽基线容量),合法命中(≤ 布局值域
      上界 9)可越给定提示扩容;
    - 槽位越界命中(>前排 4 / 后排 > 布局上界 9 或 <1)丢弃并 log 留存证据
      (读链漂移信号,与 _bench_view_of 同纪律:静默丢弃 = 身份静默丢失)。
    """
    front: list[Unit | None] = [None] * DEPLOYED_FRONT_CAPACITY_DEFAULT
    for s, u in (front_hits or []):
        if 1 <= int(s) <= DEPLOYED_FRONT_CAPACITY_DEFAULT:
            front[int(s) - 1] = u
        else:
            log.warning('[cw!][identity] 上阵读链前排槽位越界丢弃:'
                        'slot=%s char=%s(SIFT/星级读链漂移信号)',
                        s, getattr(u, 'char_id', ''))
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
    return DeployedView(front_slots=front, back_slots=back)


def deployed_view_sequential(front_units, back_units,
                             back_capacity: int | None = None) -> DeployedView:
    """紧缩单位序 → 上阵视图(顺延落位:第 k 个单位落槽 k)。

    测试种子与旧档迁移的落位语义承接(原紧凑行域列表的「顺序即占位」
    口径:紧凑序第 k 位 ↔ 物理槽 k)。前排恒 4 容量;后排容量 = 给定值
    或 max(单位数, 6)。"""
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
    """上阵视图 → 定长 10 下标工作表(合成仿真/满栏买计数的工作副本
    坐标系;3.2 裁定保留:消费方 = merge 级联族与 merge_buy_k 等工作
    副本构造,非 tracked 残留)。

    下标 0-3 = 前排槽 1-4 直取;4-9 = 后排槽 1-6(后排 7-9 扩展格超出
    动作坐标系表示域,截断丢弃——动作坐标系 10 槽硬上限为既有边界)。"""
    view = view if view is not None else DeployedView()
    back = list(view.back_slots or [])[:DEPLOYED_BACK_CAPACITY_DEFAULT]
    while len(back) < DEPLOYED_BACK_CAPACITY_DEFAULT:
        back.append(None)
    return list(view.front_slots or []) + back


def deployed_view_of_indexed(dep: list[Unit | None] | None,
                             orig: DeployedView | None = None,
                             ) -> DeployedView:
    """定长 10 下标工作表 → 上阵视图(``deployed_indexed_of_view`` 逆桥;
    合成/迁移工作副本落回状态容器的构造单一源)。

    后排容量继承 ``orig``(工作表不覆盖容量——容量变化 = 整视图结构性写,
    只经观察/布局改写);orig 缺席按 6。工作表触不到的后排 7-9 扩展格
    原样保留 orig 值。"""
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
    """备战席一槽:五种内容之一(统一槽位视图,占位真值一份)。

    占席真值 = :func:`slot_occupies`:unit/supply_box/tome/bookcard 占 1 槽、
    empty 不占(晶矿不占席——它是点击目标不是席位居民)。sim 合成
    帧「箱不占席」= sim 无箱实体的内部口径约定,**记录模型按实机真值**。
    bookcard = 书册卡细分(开卡动作的策略器发出分支按 kind 分派,用户裁定
    2026-09-19 开卡时机归策略实现管——原先统一降级 supply_box,策略器开箱
    分支会对着卡槽发 OpenBox 必败,由入口清场先于观察 masking)。成员 =
    专家邀请函 + 5费聘用书(2026-11-28 接入:点开即消耗弹必选弹窗,与
    「点开即离席」同族;聘用书弹窗选卡画面待开启 op 批次接入分发,策略器
    对其发开卡动作会停在弹窗画面响亮暴露,非静默)。
    """

    kind: Literal['unit', 'supply_box', 'tome', 'bookcard', 'empty'] = 'empty'
    unit: Unit | None = None        # kind='unit' 时有效
    # tome=星徽秘典:席位内容物之一,占席待实机证实(画面档案只有
    # 弹窗、无席位区域识别标志);按「席位内容物」建模即占席,证伪时改归不占席域。
    # 道具类 kind 必带:钉名道具名(授予名/识别钉名)。一致性权威 =
    # cw_investments.BENCH_ITEM_KINDS(授予通道道具类槽构造一律 item=<名>
    # 且 kind == BENCH_ITEM_KINDS[item](星徽秘典 tome = 授予通道成员,
    # 与其他占席道具同域);unit/empty
    # 恒 None;旧档回放/journal 历史槽值缺键 → None 容忍(零迁移),不做
    # ``__post_init__`` 校验(一致性防线 = 观察端互检;映射闭合 import
    # 校验已随 2026-10-28 校验治理移除,数据性质锁在测试仓,
    # dataclass 构造期零机器)。
    item: str | None = None


@dataclass(frozen=True)
class BenchView:
    """备战席统一槽位视图 = 槽位表 + 容量(实现注意:capacity 随效果
    改写,默认恒 9;唯一临时改写 = 节省工位时限效果)。

    槽位表按物理槽位 1..capacity 定位:slots[i] = 物理槽 i+1(0 基列表下标
    ↔ 1 基屏幕槽位,与现役 ``cw_state.bench`` 下标语义同构)。
    席空数/席满判定 = 派生计算(:func:`bench_free_slots`/:func:`bench_is_full`),
    不入 schema(字段准入③)。
    """

    slots: list[BenchSlot] = field(default_factory=list)
    capacity: int = BENCH_CAPACITY_DEFAULT


@dataclass(frozen=True)
class OreSight:
    """晶矿观察面:数量/颜色——交互机会信号,**不占席**。

    colors 为画面读取到的颜色标签元组(词表随识别线建线批定型,先以
    不透明字符串承载);count None = 未读到。
    """

    count: int | None = None
    colors: tuple[str, ...] = ()
    # [索引定义] points = 点击目标载荷(黑板帧停用
    # 阶段 3.4 扩充):每项 (color, x, y, r) 平铺元组——晶矿为自由位置识别物
    # 无槽号,像素坐标必须随识别进状态容器(总纲坐标契约;点击列由 kernel
    # ``ore_click_targets_of`` 还原消费)。取值时机 = 备战入口 heavy
    # 每帧实读覆盖(两态制,以实际观察为准;两帧持存防抖留观察链);写入端单一
    # 源 = CwScreenPrep 观察写端。CwActionCollectOreParam 逻辑态按载荷坐标精确摘除。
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

    升星预览不入存储——派生计算函数(bench/rows+注册表合成规则自算,
    merge_mechanics §2.7 口径);✦ 读取器读数仅核对信号(降级)。
    牌位点击坐标不入存储——坐标单一真相源 = screen_info「商店牌-N」区域
    (cw_obs_core.shop_card_click_points);入存储的是**槽号**(观察事实,
    见 slot 字段),执行侧按槽号从 screen_info 现取坐标。
    """

    name: str = ''
    faction: str = ''
    cost: int = 0
    star: int = 1
    # 信源位:**原值透传不折叠**(P2-4 审查证据分级禁丢)——
    # 词表 = ShopCard.cost_source 三值:badge=费用徽章直读 /
    # roster=注册表查表(sim/replay 构造缺省) / roster_fallback=徽章失读
    # 退查表。设计的两值口径(badge=徽章直读 vs registry=注册表查表)的
    # 归并消费归批次二,消费前必须保住 roster_fallback 的「徽章失读」分级。
    cost_source: str = 'badge'
    # [索引定义] 物理槽位 = 商店牌行 1-5(左→右;坐标系 = screen_info
    # 「商店牌-N」area 序号,1 基);取值时机 = 生成期快照(进店观察帧,
    # 写入端 = 读链 read_shop_cards);0 = 未知(sim/replay 构造缺省)。
    # 为什么必须入存储:payload 是紧凑列表(空槽跳过),而游戏买入后不压缩
    # 剩余卡位(牌行打洞)——紧凑下标 ≠ 物理槽位,执行点击按下标取固定槽
    # 坐标会落空槽框(实机局实证:「买牌点击不注册」根因;布局双源同族 =
    # bench 布局错位的商店牌行版)。
    slot: int = 0
    # 试用形态标记(与帧版 cw_vocab.ShopCard.trial 同语义,映射透传):
    # 牌面红「试用」标签命中 = True;写入端 = 读链 read_shop_cards。
    trial: bool = False
    # 卡类(与帧版 cw_vocab.ShopCard.card_type 同语义,映射透传):
    # 'character'=角色卡(缺省)/'aha_equip'=阿哈装备卡/'aha_special'=特殊
    # 效果卡;写入端 = 读链 read_shop_cards,转换边 = shop_card_to_container
    # / 快照恢复(漏斗 shop_payload_content_cards 按本字段滤非角色卡)。
    card_type: str = 'character'


@dataclass(frozen=True)
class ShopSlot:
    """商店一槽:三态之一(定长五槽的元素,用户三态裁定 2026-09-13)。

    kind='content' 时 card 有效;empty=识别确证无内容(占位带);
    unknown=应为内容但识别失败(必携缺陷台账,决策一律跳过)。
    物理槽位 = 数组下标 + 1(1 基,= screen_info「商店牌-N」序号);
    本类型无 slot 字段——定长数组下标即槽位,紧凑下标≠物理槽位的
    历史病灶类(同族)在本模型下结构性消失。
    与 BenchSlot(kind + unit|None)同构。
    """

    kind: Literal['content', 'empty', 'unknown'] = 'empty'
    card: ShopCard | None = None   # kind='content' 时有效


@dataclass(frozen=True)
class ShopPayload:
    """商店开态附加:五张牌与概率条。非当前画面 = None(例外)。"""

    #: 定长 5(下标 0-4 ↔ 物理槽 1-5,用户三态裁定 2026-09-13):
    #: 买光 = [empty×5](合法真值,≠ None 离屏);unknown 槽决策一律跳过。
    cards: list[ShopSlot] = field(default_factory=list)
    refresh_probs: dict[int, float] = field(default_factory=dict)  # 费用档→概率(契约)
    # [索引定义] card_points = 牌行点击坐标,坐标系 = 数组下标 + 1 = 物理槽
    # (1-5,与 ShopSlot 既有槽位坐标系同格;BuyCard 词表 slot(1 基)直接作
    # 键零换算);取值时机 = 进店观察期快照,动作执行期恒稳。写入端 = 入口
    # 观察上报(与 cards 同门一并写;op-layer.md §1.1 选择坐标观察上报);
    # 上报接入调用未落地前 = 未观察 None;上报后
    # 定长 5(与 cards 定长不变量对齐)。sim 无画面识别不建模,恒 None。
    card_points: tuple[tuple[int, int], ...] | None = None


def shop_payload_content_cards(payload: ShopPayload | None) -> list:
    """ShopPayload → 内容牌紧缩视图(消费点兼容读,三态裁定 2026-09-13)。

    返回 content 槽 card 的紧缩列表(序 = 槽序);empty/unknown 槽跳过——
    即帧时代紧缩读语义(旧列表从不含空位),消费点行为零漂移。坐标系:
    列表下标 = content 序(≠ 物理槽);物理槽直取 = 候选带槽号改造时切换
    (商店域消费点审计面)。
    **只含角色卡**:非角色卡(card_type≠'character':'aha_equip' 阿哈装备卡
    /'aha_special' 特殊效果卡)不入——策略域按角色建模(名字查 roster/EV),
    非角色买法未建模,入列会被当角色卡误决(读链已认出的读数走 MCP extras
    原样可见,决策学习跟上后再放开)。
    """
    if payload is None:
        return []
    return [s.card for s in payload.cards
            if s.kind == 'content' and s.card is not None
            and getattr(s.card, 'card_type', 'character') == 'character']


# —— 选项类宿主 = cw_events(反向 import 循环禁,TYPE_CHECKING 承载见文件头)——


@dataclass(frozen=True)
class EncounterPayload:
    """遭遇屏附加:分支选项。options 元素 = EncounterOption
    (形状升级:裸 tuple(int,str) → typed;迁移期 tuple 形态仍可赋值——dataclass 无运行时类型校验,零行为)。"""

    options: list[EncounterOption] = field(default_factory=list)


@dataclass(frozen=True)
class SupplyPayload:
    """补给屏附加:列数动态——通常4选1,效果改写3-5,勿写死
    (读链 = obs/cw_node_obs.read_supply_options,卡名行识别标志定列、列 = 选项)。
    options 元素 = SupplyOption(形状升级:裸 tuple(str,str,bool) →
    typed;extra_equips 附加装备元组 additive,kind/anchor_text 卡名行
    类型字段 additive,列 = 卡〔角色/武装箱/未知〕+装备组——卡类型
    三分类单一源 = cw_events.SupplyOption.kind docstring)。"""

    options: list[SupplyOption] = field(default_factory=list)


@dataclass(frozen=True)
class ExpertInvitePayload:
    """专家邀请函弹窗附加(契约扩员 12→15 新槽):选卡
    决策双输入载体(kernel ``choose_expert_index`` 的两参打包)。

    [索引定义] card_bonds = 四卡区羁绊解析,坐标系 = 画面「卡-1..卡-4」
    物理区序(0 基下标即判据返回的卡下标,恒稳);取值时机 = 弹窗帧
    OCR 解析期快照,写入端 = CwScreenExpertInvite。board = 弹窗帧时点的
    上阵阵容羁绊计数(与 :attr:`GameState.board` 同一个量,上报时点的
    一次快照——弹窗开着时上阵行不变,快照与现算值相等);空表 = 判据侧
    落现金为王兜底,语义复刻。"""
    card_bonds: list[str | None] = field(default_factory=list)
    board: dict[str, int] = field(default_factory=dict)
    # [索引定义] card_points = 四卡区点击坐标,坐标系 = 「卡-1..卡-4」区序
    # (0 基下标 = card_bonds 同一卡下标坐标系,与选卡词表 param.idx 同序
    # 零换算);取值时机 = 弹窗帧观察期快照(观察期 area 中心解析,动作执行
    # 期恒稳)。写入端 = 专家邀请函观察上报(与 card_bonds 同门一并写;
    # op-layer.md §1.1 选择坐标观察上报);cash_point =
    # 词表特形 idx=-1(现金为王)的独立坐标,不进列表防 -1 负下标歧义。
    # 二者 sim 无画面识别不建模恒 None;观察写端接入调用未落地前亦恒 None。
    card_points: list[tuple[int, int]] | None = None
    cash_point: tuple[int, int] | None = None


@dataclass(frozen=True)
class Settlement:
    """结算屏真值组:战斗后覆盖更新的数据源。

    伤害不入本结构(遥测面;字段准入注释修订——遭遇选档判据的结算观测消费走 GameState 平级新结构 settlement_ring/encounter_log 见下,本域仍只承载 hp/streak/killed/进度/金等级经验覆盖组,设计 §3.5.1 的准入边界不变);
    金仅胜局有值(败局结算屏无收入面板);等级/经验仅胜局结算页可读
    (cw_settlement_obs.py:118-135)。
    """

    hp_after: int | None = None
    streak_after: int | None = None                 # 带符号
    killed: bool | None = None
    progress_delta: int | None = None
    gold: int | None = None                         # 仅胜局
    level: int | None = None                        # 仅胜局结算页可读
    xp: int | None = None


# ============================================================ 局终域(runs 并入载体)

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

    best-effort 契约(同 telemetry/version_stamp.code_commit):非 git 环境/
    命令失败 = 返 '',不产错误值。仓库根按本模块位置向上定位(以 pyproject.toml
    为定位基准),不用 cwd——server/GUI 工作目录不可信。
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
    """递归规范化为可稳定 JSON 化的结构(指纹口径,与
    telemetry/version_stamp._normalize 逐位同语义——桶依赖矩阵禁
    kernel→telemetry import,就地复刻;等值性由局终交叉核对钉住):
    dataclass 转 dict(集合内成员 asdict 不递归,此处补)/dict 键 str 化并
    按键排序/set 先试原生排序、不可比退 JSON 串序(恒全序,default=repr
    兜住任意对象)/list·tuple 转 list。"""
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

    「这局实际跑的参数」口径:追注册表现值不追 git 历史,工作区未提交改动
    也反映在指纹里。终 dumps 挂 default=repr 兜底——未识别对象序列化为
    repr 而非 TypeError(调用点在局终写口,指纹炸 = 终局行整行丢失)。
    """
    payload = json.dumps(
        _normalize_stamp_value(dataclasses.asdict(DEFAULT_REGISTRY)),
        sort_keys=True, ensure_ascii=False, default=repr)
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()[:12]


#: 写入时点版本戳(权威版本 §3.6.1 runs 行「+ code_commit/registry_fingerprint
#: 版本戳,沿用 version_stamp」;runs 停用后 = 策略版本戳唯一在档载体,
#: 由 :meth:`write_match_final` 落账时填充)。模块级常量 = 进程导入时点
#: 解析一次,同进程跑的局戳一致;取值单一源语义 = telemetry/version_stamp,
#: 桶依赖矩阵禁 kernel→telemetry(分层纪律,归 review 与代码规范守卫),
#: 故同口径就地落常量,取值与 telemetry/version_stamp 单一源同源同值;
#: 落账面由 match_final 载荷版本戳断言承压。
_CODE_COMMIT: str = _resolve_code_commit()
_REGISTRY_FINGERPRINT: str = _resolve_registry_fingerprint()


@dataclass(frozen=True)
class MatchFinal:
    """局终域行载荷(一段一行;恢复局跨段 = 多行,game 级聚合取段序末行)。

    - ``final_type`` = :data:`MATCH_FINAL_TYPES` 封闭集;abnormal = 异常终局
      (哨兵叫停/进程死亡等无正常收束路径的形态,**段内补写**落行——哨兵
      收束兜底路径按段尾账面补写,``backfilled`` = True + 行注记
      ``recovered`` 暴露,判读按注记区分真伪,runs 行 G8 谓词;
      启动扫描的**历史段**补写不经本载荷的运行时写口,走专用装配通道,
      遥测权威版本 §3.2.2 规则 6②);
    - ``at_version`` = 本行自身版本 id(:meth:`write_match_final` 装配时点
      即将分配的 write_seq,与行头 ``v`` 恒等——终局时点的账面版本基准);
    - ``code_commit``/``registry_fingerprint`` = 写入时点版本戳(
      runs 行「沿用 version_stamp」:跑这局的代码版本 + 决策注册表内容
      指纹;模块级常量 :data:`_CODE_COMMIT`/:data:`_REGISTRY_FINGERPRINT`,
      进程内恒定)——runs 停用后策略版本戳的唯一在档载体;
    - 终局快照七读数(level/hp/gold/streak/plane/round_num/node_kind)= 写入
      时点各域现值直读入载荷;字段级来源注记**随快照行自带**(行内嵌完整
      state + 逐字段 prov,来源注记面),本结构不重复携带;
    - ``duration_s`` = 段级对局时长(状态容器创建 → 局终判定;恢复局跨段 = 各段
      各行,跨段总时长由判读侧按段序聚合,禁在行内猜)。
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
    # 策略行为观测计数局终聚合(键并入载体;键全集登记
    # 底稿 =  逐键审计 256 字面+16 闭族+9 开放族,全部=策略行为键,零
    # 效果域键;键封闭性防线原由测试仓封闭测试承载,该测试随 09-13 有损清理
    # 删除且裁定(源码扫描形态)不恢复,防漂移归 review 与代码
    # 规范)。取值 =
    # 调用方收束时点自策略 state 结构(mandate_v1 StrategyState.cw4_counters)
    # 现读;写口落载荷时浅拷贝一份(本结构不持有结构引用,后写不串)。
    # None = 无策略载体/历史段补写无源(诚实缺省,判读按「无计数载体」
    # 分型);空 dict = 局内真实零计数——两型可辨,沿旧流装配语义
    # (match_archive v7 顶层字段同一分型契约)。
    # 旧档案局终行缺本键 =  前数据,按缺键读。


# ============================================================ 缺陷台账插入位置

#: 缺陷行缓冲(进程内,供装配点取走/测试断言);容量截断防长局堆积。
_DEFECT_BUFFER: list[dict] = []
_DEFECT_BUFFER_CAP: int = 200
#: 逐行外送钩子(生产装配点接遥测;**缺省关** = 只缓冲不外送——测试纪律
#: 「缺省关+显式接通」,生产装配接入点挂迁移批次二装配面)。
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


#: 观察覆盖 logic 失配告警的抑制登记面(裁定 A/裁定 4 申报表
#: 的代码化):evidence 命中前缀的失配缺陷**不落 buffer 不告警**。
#: 语义:sim 链自身的对账差异归 sim 质量面,不进生产缺陷台账——
#: 'sim:engine' = sim 后端状态副本写入分支外部事件写(obs 族)覆盖动作逻辑态直写
#: 是 sim 建模的结构形态,事件注入(收入/结算/回声)对逻辑态的推进不是
#: 「推算 bug」,留存证据无判读价值;xp 即时结转(逻辑态直写)vs sim 轮末
#: 延迟结转(后端状态副本写入分支)= 申报差异(裁定 4 明点)。'sim:synthesized' = 合成口/
#: 喂入口真值合成的同性质差异(生产台账曾混入约 18.6 万行,并入抑制表分流)。生产实机链零 sim
#: 前缀写点,抑制面对实机失配零触达。
_MISMATCH_SUPPRESS_PREFIXES: tuple[str, ...] = ('sim:engine', SIM_SYNTHESIZED)


def _rows_unit_key(u: Any) -> tuple[str, int, tuple[str, ...]]:
    """行写端单位多重集键(纯重排吸收用;键 =
    (char_id, star,装备集排序元组)。槽位号/行内顺序**不在键内**——
    游戏侧行内重排只改 slot 信息位,键相等 = 同单位多重集;装备集入键 =
    穿戴变化(星徽/卡带贡献面)不算纯重排,返回主循环真失配分流。"""
    return (str(getattr(u, 'char_id', '') or ''),
            int(getattr(u, 'star', 1) or 1),
            tuple(sorted(str(e) for e in (getattr(u, 'equips', None) or []))))


def _route_logic_mismatch(*, field_name: str, expected: Any, actual: Any,
                          observed_evidence: str | None,
                          logic_evidence: str | None,
                          sig: ChannelSig) -> None:
    """观察覆盖 logic 失配三分流路由(observe() 失配比对处接入调用)。按序判定命中即停:

    1. 豁免命中(键 = 观察侧 sig.screen × 字段 × 逻辑写端 evidence 前缀,
       注册表 = cw_mismatch_policy.EXEMPT_REGISTRY)→ 落 ``exempt_mismatch``
       台账行(与真失配行同构仅 kind 不同),无告警无停机;
    2. sim 证据命中(:data:`_MISMATCH_SUPPRESS_PREFIXES` 前缀)→ 不落生产
       台账直接返回(现役抑制语义);
    3. 真失配 → 缺陷行 + ``[cw!]`` 告警 + 失配告警钩子(槽缺省关)。MCP 这条路上
       的真失配只告警不停机——判定在发出口 :func:`_emit_defect`,路由层不另判。

    覆盖照常(以实际观察为准),本函数只管留存证据与处置;处置序设计取舍见
    skill game-state.md §6「对账与失配处置」。"""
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


def _emit_defect(*, field_name: str, expected: Any, actual: Any,
                 evidence: str | None,
                 sig: ChannelSig,
                 logic_evidence: str | None = None,
                 kind: str = 'observe_vs_logic_mismatch') -> None:
    """缺陷台账留存证据(以实际观察为准):观察覆盖 logic 值失配 = 推算 bug,
    留存证据后修推算代码(不做运行时待办对账)。best-effort:
    外送钩子异常不阻塞观察主链。抑制登记面见
    :data:`_MISMATCH_SUPPRESS_PREFIXES`(路由层
    :func:`_route_logic_mismatch` 与本发出口双重消费——吸收族
    (纯重排/外部授予/边界金/备战环收入)不经路由层,
    发出口兜底保证 sim 证据行无论如何不入生产台账;豁免行除外,
    其落行处置序归路由层(豁免→抑制→真失配)。

    行形状(含 ts/sig 维度):
    ``kind / field / expected / actual / observed_evidence / ts /
    screen / actor / group_id / logic_evidence``——ts = journal 行同款
    秒级时刻;screen/actor/group_id = 观察侧渠道签名;logic_evidence =
    逻辑侧写端注记(豁免注册表第三维,归因回溯用)。
    真失配 kind 行落盘后同步触发失配告警钩子(:func:`fire_reconcile_andon`,
    行落盘先于钩子——证据在场不依赖钩子成败);豁免行无告警无停机。

    MCP 这条路上的真失配只告警、不停机:来源标记的判定式(:func:`_row_on_mcp_write_path`)
    为真时,真失配的 ``kind`` 改成 ``mcp_mismatch``,行照常进台账、照常落盘,另打一条
    ``[cw!][mcp]`` 告警,不调停机钩子。为什么:这条路上的调用方不一定按设想去观察、
    去调动作 op,失配在这条路上是常态而不是推算 bug,停机只会把手动局卡死;行与告警
    留着,以后查「哪些动作没记账」有线索。判定放在本发出口而不是路由层:不经路由层
    直接调本函数的写入点同样被盖住。豁免行、随机态行等其他 ``kind`` 不受影响。"""
    on_mcp_path = _row_on_mcp_write_path()
    if kind == 'observe_vs_logic_mismatch' and on_mcp_path:
        kind = 'mcp_mismatch'
    # 抑制登记面发出口兜底:吸收族落台账行不经 _route_logic_mismatch
    # 路由层,observed_evidence 命中抑制前缀的行(sim 链自身对账差异)
    # 归 sim 质量面,不落 buffer 不落 sink 不告警——生产实机链零 sim
    # 前缀写点,生产台账曾混入约 18.6 万行 sim 行才立此面(语义见
    # _MISMATCH_SUPPRESS_PREFIXES 注),发出口兜底防绕行。豁免行不覆盖:
    # sim 证据+豁免条目同击时路由层已裁定豁免先行落行(处置序 =
    # 豁免→抑制→真失配),发出口再抑制即翻转该裁定。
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
    if kind == 'mcp_mismatch':
        log.warning(f'[cw!][mcp] 观察覆盖 logic 失配:{field_name} '
                    f'预期[{expected}] 实读[{actual}](MCP 路径:只告警不停机)')
        return
    if kind != 'observe_vs_logic_mismatch':
        return   # 豁免等非真失配行:留存证据即止,无告警无停机
    log.warning(f'[cw!][gs] 观察覆盖 logic 失配:{field_name} '
                f'预期[{expected}] 实读[{actual}](§2.3 观察赢)')
    fire_reconcile_andon(dict(row))


# ============================================================ 状态流水 sink(R1 §3.2.3)

#: 状态流水外送钩子(进程内单槽;行落盘的在场门——journal 本体无条件常开
#:(/:无开关,生产装配接入点两处 = ``CurrencyWarApp.__init__`` 与手动局
#: 开局原语 ``CwMatchContextBegin``,都经 ``decision_assembly.install_match_
#: telemetry``;另加局状态容器单例建立点兜底,见 :func:`game_state_of`),本槽
#: 缺省 None 只表示「无落盘实例」(单元测试/工具环境),此时**写路径照常
#:(Field 写入与版本分配不受影响),仅行不外送**——记录被动,不分支行为。
#: 落盘实现与装配口 =
#: :mod:`sr_od.application.currency_war.kernel.cw_state_journal`)。
#: 槽契约:接收一行完整行 dict(自足快照行),自担序列化/缓冲/落盘。
_STATE_JOURNAL_SINK: Callable[[dict], None] | None = None

#: run 归属供给槽(依赖倒置:kernel 禁依 telemetry——桶依赖矩阵分层纪律,
#: 归 review 与代码规范守卫;行内 run_id 由装配点注入
#: 读取函数,生产装配接入点两处 = ``CurrencyWarApp.__init__`` 与手动局开局原语
#: ``CwMatchContextBegin``,都经 ``decision_assembly.install_match_telemetry``
#: 传 telemetry 现读口)。
_RUN_ID_PROVIDER: Callable[[], str] | None = None


def set_state_journal_sink(fn: Callable[[dict], None] | None) -> None:
    """接通/复位状态流水外送钩子(None = 无落盘实例,缺省态;同
    :func:`set_defect_sink` 注入槽模式)。生产装配接入点两处 =
    ``CurrencyWarApp.__init__`` 与手动局开局原语 ``CwMatchContextBegin``
    (都经 ``decision_assembly.install_match_telemetry``)+ GameState 初始化
    兜底(经 ``cw_state_journal.install_state_telemetry``,无条件常开)。
    本槽不是行为开关:sink 缺席 = 行不落,Field 写入与版本分配照常。"""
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
    """run 归属现读公开口(本槽唯一定义的跨模块读面)。

    消费方 = 状态流水装配链(kernel 侧 run 归属注入):run_id 单一来源 =
    本供给槽,禁第二读取实现。
    """
    return _current_run_id_safe()


# ============================================================ MCP 路径的来源标记

#: 「当前这段代码正走在 MCP 这条路上」的标记(上下文变量:同一线程内生效,
#: 出了范围自动复原;各线程各一份)。缺省 False。
#: 它回答的是「这一行是不是 MCP 这条路写的」——状态流水行与缺陷行的来源名带不带
#: ``@mcp`` 后缀,判定式 = :func:`in_mcp_write_path` or :func:`match_is_manual`,
#: 在行写出的那一刻现查。为什么用上下文变量而不是给写入口加参数:同一段观察 /
#: 建容器代码既被 bot 的画面 op 调,也被 MCP 入口调,「从哪条路来的」是调用上下文
#: 的属性,顺着调用链传参要逐层透传、漏一处就回到分不出来路。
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


#: 「现在的对局容器是不是手动局的」供给槽(依赖倒置:kernel 禁依对局容器类与
#: 上下文对象,读取函数由生产装配注入,写法同 :data:`_RUN_ID_PROVIDER`)。
#: 缺省 None = 恒假:没有生产装配的进程(测试 / sim / 工具)里不存在手动局
#: 容器,一切按 bot 局处理。
_MATCH_IS_MANUAL_PROVIDER: Callable[[], bool] | None = None


def set_match_is_manual_provider(fn: Callable[[], bool] | None) -> None:
    """注入「现在的对局容器是不是手动局的」读取函数(None = 关;缺省态 = 恒假)。"""
    global _MATCH_IS_MANUAL_PROVIDER
    _MATCH_IS_MANUAL_PROVIDER = fn


def match_is_manual() -> bool:
    """现在的对局容器是不是手动局的(经供给槽现读;槽缺席 / 读取失败 = 假)。

    每次调用都现读,调用方不许把结果缓存到一次 op 的开头:容器会在一次 op 执行
    中途被换掉——bot 主循环接管手动局时,在自己的 run 级初始化里弃置手动局
    容器、重建 bot 容器,在那之前它已经写过几行。读取失败当假,按 bot 局的行
    处理。
    """
    if _MATCH_IS_MANUAL_PROVIDER is None:
        return False
    try:
        return bool(_MATCH_IS_MANUAL_PROVIDER())
    except Exception:  # noqa: BLE001  读取失败 = 当假(按 bot 局处理)
        return False


#: MCP 这条路写出的行,来源名(``actor``)带的后缀。「@」前面是写入者本名——是哪段代码
#: 写的、从哪条路来的,两样信息都留着;按来源名整名比对的地方(监控脚本的重点写入者
#: 名单)天然把两种行分开。按写入者本名查登记表的地方(复盘渲染器的写入者登记表)
#: 查表前先剥掉这个后缀,两种行走同一套规则。
MCP_ACTOR_SUFFIX: str = '@mcp'


def _row_on_mcp_write_path() -> bool:
    """这一行是不是 MCP 这条路写的(来源标记的判定式,在行写出的那一刻现查)。

    两项取「或」:上下文变量盖住观察器与开局原语直接写的行;供给槽盖住动作 op 上报
    的行——动作 op 是 bot 和 MCP 共用的同一段代码,不设上下文变量,只看现在的容器
    是不是手动局的。容器会在一次 op 执行中途被换掉,所以每写一行都现查。
    """
    return in_mcp_write_path() or match_is_manual()


def _actor_with_source_mark(actor: str, on_mcp_path: bool) -> str:
    """行里的来源名:MCP 这条路写的加 :data:`MCP_ACTOR_SUFFIX` 后缀,否则原样。

    只加在行写出的时候,签名对象里的 ``actor`` 字段不改:有的签名是模块导入时就
    构造好的常量,构造那一刻不在任何范围里,在构造时加永远带不上后缀。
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
    """席满判定 = 同源派生(席空数==0,;含商店开态满栏买牌判定)。
    bench 未观察 → None(不确定);「备战席已满」警告 OCR 不做识别
    (玩家裁定 2026-09-09,现役 read_bench_full 通道停用挂批次二)。"""
    free = bench_free_slots(gs)
    return None if free is None else free == 0


@dataclass(frozen=True)
class _BoardValue:
    """羁绊计数的读口载体(:attr:`GameState.board` 的返回值,只带 ``value``)。

    故意不带 ``source`` / ``evidence``:羁绊计数不是状态容器的字段,没有
    自己的来源标记——它的可信度与上阵字段 ``deployed`` 相同,要用它做确定
    决策就查 ``deployed`` 的来源(:meth:`GameState.logic_rand_fields`)。
    没有这两个属性的后果:写入口 :meth:`GameState.carry` 与
    :meth:`GameState.write_logic` 先读来源属性,对它抛 ``AttributeError``
    (``write_logic_rand`` 不走那一步来源判定);其余写入口按字段名找不到它,
    抛 ``KeyError``。各入口报错的种类不同,写不进去这一点相同。
    """
    value: dict[str, int]


# ============================================================ 双 ShopCard 映射单一源(类型去重)
# 唯一状态容器类型 =
# :class:`ShopCard`(本模块);帧版(cw_vocab 侧同名类,带点击坐标 x)是
# 观测/执行域卡(OCR 产物带点击坐标,黑板帧链自持 x)
# ——两类型并存为长期形态,
# **转换只许在本节两个映射函数发生**(喂入面/消费视图
# 统一经此,禁散落内联转换——双源漂移温床)。本节 = kernel 内帧版类型的
# 唯一合法引用面(静态测试适用范围,测试 test_cw_w5_* 守)。

def shop_card_to_container(card) -> ShopCard:
    """旧状态容器牌 → 状态容器牌(喂入口的值构造单一源)。

    字段映射(name/faction/cost/star/cost_source)原值透传不折叠;
    x 是旧版独有的执行域字段,状态容器不入存储(坐标单一真相源 = screen_info);
    slot(物理槽号,观察事实)透传——执行点击按槽号取坐标的唯一依据。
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
    """状态容器牌列表 → 旧状态容器牌列表(消费视图边界的值构造单一源)。

    - 五记录字段(name/faction/cost/star/cost_source)自状态容器透传;
    - ``slot``(物理槽号)自状态容器透传(执行/点击域事实,click_pts 按
      槽号取坐标的依据);
    - ``x``(点击坐标)置 0 不消费:决策消费不用坐标,执行侧 buy 发出
      从 screen_info「商店牌-N」区域按 slot 现取(黑板帧链自持 x,不经
      本函数)。

    :param cards: 状态容器牌列表(:attr:`ShopPayload.cards`)。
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


# ============================================================ 动作回执域(R2 §3.1.1-4/§3.2.5)

#: 动作回执滚动窗容量(有界列表,先进先出;容量 8 = 单节点动作
#: 批的量级上界,失败可见性窗——回执蒸发窗下限,过窗历史归流水行行自足)。
RECEIPTS_WINDOW_CAP: int = 8


def game_state_from_ctx(ctx: object) -> GameState | None:
    """ctx → 局 GameState(cw_match.session 旁表现读;无局/解析失败 = None)。

    动作 op 写入点的统一供给口(R2):调用方零判空负担——无局(独立跑/
    测试桩)静默 None,写入点自行跳过。"""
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
    """把观察载体里的点击点整成选项坐标伴随域(``*_opts_xy`` 族)的值。

    整数对列表;None 或长度与名单对不上 → None——长度对不上 = 观察侧组装出错,宁可当
    没有坐标(动作 op 走「坐标未就绪」的失败),也不用一组错位的点。三个观察上报函数
    (补给、投资环境、投资策略)共用;写 None 的语义是把上一帧读到的旧坐标清掉。
    """
    if points is None or len(points) != expected_len:
        return None
    return [(int(x), int(y)) for x, y in points]


def clear_stale_payloads(gs: GameState, screen_name: str | None, *,
                         actor: str) -> None:
    """画面附加域离屏清点:把不属于当前画面的画面附加载荷清成 None。

    bot 主循环的路由点(``CwLoop._route_clear_stale_payloads``)和 MCP 的画面观察器
    (``CwScreenObserverBase.observe``)调的都是这一个函数。手动局不跑主循环:少了
    后一条路径,上一屏留下的旧名单、旧坐标会一直留着,动作 op「名单缺席 / 坐标域为
    None 就失败」这道门只拦得住「这一局没读过这个屏」,拦不住上一次路过同类屏留下的
    旧值——按旧坐标点卡、把入账写进对局状态。

    - ``screen_name`` = 当前认出的画面名;``None`` = 没识别出画面;
    - 属屏等于 ``screen_name`` 的槽是当前画面的载荷,留着;其余可清的槽都清——
      映射外的建档屏、没识别出画面时,可清的槽全部清;
    - ``_PAYLOAD_DOMAINS`` 里 ``route_clearable`` 为假的槽跳过(清点由它自己的显式口独占);
    - 已经是 None 的槽不写:不占 ``write_seq``、不落流水行;
    - ``actor`` = 清点行来源名(两条路径各用自己的名字,流水里分得出是谁清的)。
    """
    for slot_name, (own_screen, route_clearable) in _PAYLOAD_DOMAINS.items():
        if not route_clearable:
            continue
        if screen_name is not None and own_screen == screen_name:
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
    """动作执行回执写入(receipts 域**唯一写点**,渠道② logic_action;
    各动作 op 执行回执处的普通 ``write_logic`` 写入)。

    - **纯动作事实契约**:回执 = 动作 op 自报的机械事实簿记,本口零成败
      判定——禁读屏核验、禁落地推断(落地判定归观察侧 reconcile);
      受阻事实由 reason 码单通道承载(存量 journal 实证「受阻 ⟺ reason
      非空」,布尔双通道无增量信息);
    - **与 LogicOutcome 域的边界申报**:同名 ``applied`` 的另一概念 =
      上报函数族(``kernel/cw_action_report/``)出参 :class:`LogicOutcome`
      的 ``applied`` 字段(游戏拒绝/受阻语义载体,``applied=False +
      reason`` 零字段写)——**该域契约不在本口辖面**,与本回执零耦合;
      上报受理事实(含受理附注 reason 非空的合法形态)不进回执域,
      两域字段同名不同义,退役后回执域零 applied 键;
    - 回执记录 = ``{op, reason, detail?, screen?, **extra, dtag?}`` 普通字典:
      op = 动作 op 名(类型名,exec_events 动作族承接);reason =
      **动作事实码**('' = 动作已正常发出;非空 = 未发出/受阻码)。
      码词表(权威版本 = 本 docstring)。现役两个,都是守卫在分派动作 op
      之前把动作拦下时写出(经 ``prep_actions.py`` 的 ``note_blocked``;
      动作 op 自己不写受阻码——不截图找钮以后没有「找不到」这一步):
      * ``未执行:团队规模超限(规模占用>上限)``——出战前规模超限守卫
        拦截(prep_actions.guard_team_size_over_cap_for_battle;「X/Y」
        双帧确认 X > cap,发了必被游戏静默拒绝;extra 带
        blocked='team_size_over_cap' + team_size_used/deploy_cap/chosen_aura
        披露字段;解除归策略侧,重派);
      * ``未执行:下一节点是幕后茶歇``——分派出战前认出茶歇预告帧,不发
        出战(这一帧上点右下钮是进茶歇、不是出战)。
      已退役、存量档案里仍可见的码(复盘渲染器原样显示,不再有写入点):
      ``定位缺失(按钮-商店)`` ``定位缺失(按钮-收起)``
      ``定位缺失(按钮-确认)`` ``未执行:定位缺失(按钮-出战|按钮-跳过)``
      四个定位类码;``未执行:无简易武装箱|无秘密典籍|无书册卡``
      ``未执行:owned 网格未定位到<对象>`` 两条无供给旧码;更早的
      ``未生效:*`` 族、``槽解析失败``/``槽号越界``(参数违法类改 op 内
      守卫断言 AssertionError,
      skills/sr-od-dev-currency-war/references/flow/action-op.md §1 决策侧参数现算契约,不产回执)。
      「已开幂等」类目无现役供给点(零供给,再现先登记词表再使用);
      detail = 机械执行摘要(做了什么的人读面,恒透传);extra = 执行面
      结构化字段(plan_truncated/refresh_skipped/blocked 等,
      质量词表执行面);
      dtag? = 决策帧关联标记(键可省:本回执前置无策略决策帧时缺席,如
      局外工具链直调——shape 对存量消费者零新增键):写行时读 kernel
      决策上下文槽 take 读后清并入,值与同帧策略遥测信封 dtag 同值,
      一帧 dtag 至多进一条回执(重试链逐帧盖新各带各值,受阻行同带;
      适用域 = 全部执行型动作 op 的回执行(各 op 经
      ``operations/cw_op/cw_action_receipt.py::note_receipt`` 收尾,一条
      回执行读一次)与分派前守卫的受阻行);
    - **invariant**:动作发出并上报以后恰写一条(每个执行型动作 op 经
      ``note_receipt`` 收尾写自己那条);动作 op 内部的失败——对局状态
      没就绪的 ``round_fail``、参数守卫断言——不上报、不写回执;受阻行
      (reason 非空受阻码)只来自分派前的守卫,是 exec_events「正在蒸发
      的失败数据」教训的并入位;停机短路在调用点之前抛出 = 执行被拒
      不产行(停机非动作);
    - 滚动窗 = :data:`RECEIPTS_WINDOW_CAP` 条先进先出,整窗帧替换写入
      (普通 Field 域,非专用行机制,E3);窗序 = 写入序,同态同形;
    - 渠道签名:family=logic_action + actor(②类属 =
      执行动作的 op 类名)+ group_id = ``act:<actor>@<seq>``(②
      组标识格式);sig.screen 恒 None(逻辑计算无画面),画面桶由回执
      记录 screen 字段承接(exec_events 词表);
    - **常开化后的落盘语义**(影子闸折叠):回执写入无条件
      (journal 常开,记录被动不分支);行落盘另以 sink 在场与 run_id 在场
      为准(无落盘实例/局外 = 行不落而回执域照常入账)。best-effort:异常
      不阻塞动作链(记录层故障不毒化执行)。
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
    """桥·burst 形态(选卡一次性):登记时点把效果声明的免费刷新额度一次
    性累加进免费刷新剩余次数(burst 族:免费午餐 11/及时雨 4/固定
    理财即时段 2 等;载体 = payload.free_refresh_burst)。只在本插入位置累加
    一次——「一次性」语义由登记时点单次调用承载,其余插入位置不得重复调本
    函数。

    采样点 = 选卡登记插入位置(CwScreenInvestStrategy 确认落地,登记成功后
    紧随调用);记账 = 状态容器字段 ``gs.free_refresh_left`` write_logic 逻辑
    直写(2026-09-21 Field 化:免费次数升格状态容器字段,观察锚定/动作扣减/
    发放登记三写端同格;None 基 = 0 起算——开局无免费次数 = 机制真值,
    发放即首次落值)。额度 0 或 payload 无此字段 = no-op(零 Field 行)。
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
    """桥·位面开始形态·中途拿卡补发(登记时点单次,与 burst 桥同插入位置族):
    登记时点判「当前位面已开始」→ 把本条目声明的位面开始免费刷新额度
    **全额**补发进免费刷新剩余次数(非按比例;用户裁定 2026-11-01 人为定为
    ——「现在以及每个位面开始时」族中途拿卡时,当前已开始的位面其位面
    段照常发放,后续位面开始事件照常走位面开始桥
    :func:`apply_effect_plane_start_grant`,两桥互不重复)。

    为什么:位面开始桥只对登记后到达的 (plane,1) 推进边界发放,拿卡晚于
    位面开始时该位面段对持卡局系统性缺失;裁定 = 持卡即视同享有当位面
    位面段、拿卡拍补发。已开始判据 = 策略卡登记恒发生于节点窗内(策略选
    卡全日程非 round-1,开场 1-1 前弹的是投资环境——用户口述流程:第一次
    投资策略 overlay 在 1-3 节点完成后弹;direct grant 插入位置
    亦在窗内),进窗推进已在 (plane,1) 消费过位面开始边界 → ``gs.node``
    在场即已开始;node 缺席(局外/未观察形态)= 保守零补发(禁猜)。

    范围 = 仅本拍登记条目(spec):在场老卡该位面段已在位面开始桥发讫,
    全账本迭代会双发。载体 = payload.free_refresh_per_plane(与位面开始
    桥同字段);幂等 = 登记插入位置单次调用承载(burst 桥同形,本桥不设闸,
    其余插入位置不得重复调);额度 0 或 node 缺席 = no-op(零 Field 行)。
    XP 支不在本桥(XP = 状态副本真值,live 零写观察覆盖、sim 选卡拍补发条目
    apply_strategy_plane_refire_xp;kernel 不 import cw_sim,架构锁 =
    kernel 全目录零 sim import 模块边界,cw_gain_chain/cw_deploy_logic
    同源契约)。"""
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
    """桥·per_node + 条件判定形态(每节点发放):节点边界一次,把全部在场
    条目声明的每节点免费刷新额度累加进免费刷新剩余次数。
    载体两族:

    - **静态每节点**:EconomyEffect.free_refresh_per_node(加油站/搜打撤=1)
      + BattlefieldEffect.free_refresh_on_node_enter(双手狸开键盘!=2),
      payload 按鸭子属性读、缺省 0(两族并存条目求和);
    - **条件判定**(本金充裕/+,EconomyEffect 条件三元组,「结构化后
      经同一桥自动生效」):按 gs.gold 现值评估——金 > free_refresh_cond_gold_above
      时每额外 free_refresh_cond_gold_step 金 +1 次、至多 free_refresh_cond_cap;
      三字段齐备(>0)才激活,半配对保守 no-op。金未读(None)= 条件不可
      评估 → 该条目本拍零授予(禁猜;下一节点金可读时恢复评估,授予量
      随当拍现值,不补发历史拍);
    - **条件判定·花费位**(存款回报,free_refresh_cond_prev_node_unspent):
      上节点未花费(gs.prev_node_spent is False)才授予
      该值次数——True 不授予,未写(None,直构状态容器不跑种子)= 保守零授予
      (禁猜,金 None 同款口径);条件输入置位 = 四花费通道
      mark_gold_spent,滚位 = 本桥评估后 roll_prev_node_spent(调用侧
      advanced 闸时序保证:桥先读旧值评估,滚位其后执行)。

    采样点 = 节点 tick 插入位置(cw_loop 备战分支),**仅在 advance_node 返回
    advanced=True 时调用**(每节点恰一次,重复调用即双计;条件形态与静态
    形态同闸门——授予量随当拍金现值变化,触发时点恒为节点边界一次);
    记账 = 状态容器字段 ``gs.free_refresh_left`` write_logic 逻辑直写(2026-09-21
    Field 化:免费次数升格状态容器字段,观察锚定/动作扣减/发放登记三写端同格;
    None 基 = 0 起算,开局无免费次数 = 机制真值)。静态活载体 = 双手狸
    (2/节点);条件活载体 = 本金充裕/+(50/10/3)、存款回报(上节点未花费
    →2)。固定理财位面开始段(PLANE_START)不属本形态——周期发放独立
    形态,单一发放点 = :func:`apply_effect_plane_start_grant`(位面 1 号
    节点推进边界;中途拿卡补发 = apply_effect_plane_refire_grant 登记拍),
    本桥不另记。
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
        # 条件条目·上节点未花费(存款回报):True 不授予;未写(None,直构
        # 状态容器不跑种子)= 保守零授予(禁猜,本金充裕金 None 同款口径);
        # 此刻读的是上一节点花费位真值(本节点内花费已置 True,滚位在
        # 本桥返回后才执行——_tick_effect_boundary_impl advanced 闸时序)。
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
    """桥·位面开始形态(周期):位面 1 号节点推进边界一次,把全部在场条目
    声明的位面开始免费刷新额度累加进免费刷新剩余次数(位面周期族
    首例:固定理财 2;载体 = payload.free_refresh_per_plane)。XP 支不在
    本桥(XP = 状态副本真值,live 零写观察覆盖、sim 独占写端 = 位面首节点窗
    写入实现 cw_sim_backend;kernel 不 import cw_sim,架构锁 = kernel 全目录
    零 sim import 模块边界,cw_gain_chain/cw_deploy_logic 同源契约)。

    采样点 = 效果推进 tick(:func:`_tick_effect_boundary_impl`,advanced ∧
    位面 1 号节点;推进原语去重叠加效果账本 advance_node 去重,每
    (plane,1) 恰一次,不另设 done 一次性标志位——per-node 桥同形)。记账 = 状态容器
    字段 ``gs.free_refresh_left`` write_logic(「观察写入 + 动作扣减 +
    发放登记」三写入方同格;per-node 桥同形)。额度
    0 或 payload 无此字段(BattlefieldEffect 族)= no-op(零 Field 行)。
    中途拿卡时所在位面(已开始)的补发不归本桥(登记拍单次,补发桥
    :func:`apply_effect_plane_refire_grant`;用户裁定 2026-11-01 人为定为)。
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
    """金币花费事件置位(存款回报条件输入):现值已 True
    判等跳写(write_logic 无同值去重,库内省行惯例 = 调用方早退),否则
    write_logic 置 True——同节点多笔花费只落一行,判等后账面行数 = 花费
    状态变化数。逻辑写,无观察写端(审计行 AUDIT_PROCESS_ONLY 现值不变);
    唯一能写 True 的就是本函数(单调 True 直至滚位),滚位唯一写端 =
    roll_prev_node_spent。置位接入调用 = 四花费通道(买牌非免费帧/购经验
    cost>0/付费刷新非免费帧/dict 形买牌非免费帧,各上报函数内各一行;
    买牌两通道的免费帧豁免 = 免费购买零金变动不属花费事件,误置位会让
    存款回报条件输入失真)。守卫义务:伴生金
    通道 apply_gold_delta 与自动代买实现(auto_buy_owned,BattlefieldEffect
    已登记声明现值零消费点)若未来出现花费事件,须随其建模批补本函数接入调用,
    禁旁路直写本字段。"""
    if gs.prev_node_spent.value is True:
        return
    gs.write_logic(gs.prev_node_spent, True, produced_by=produced_by,
                   evidence='gold_spent_flag', sig=sig)


def roll_prev_node_spent(gs: GameState, *, frame: str = '') -> None:
    """节点边界滚位:把「上节点是否花费」滚动为 False
    (新节点起算)。滚位语义无条件(不依持卡——字段语义 = 节点滚动事实,
    持卡与否只影响发放桥是否授予,不影响滚位本身);现值已 False 判等跳写
    (write_logic 无同值去重,未花费节点边界零行,判等论证同
    mark_gold_spent);仅逻辑写。调用时序 = _tick_effect_boundary_impl
    advanced 闸内、发放桥之后(桥条件条目读上一节点花费位真值,评估毕滚位);
    与桥同闸同去重,无重复滚位面;补推跳档形态沿用 per-node 桥族既有近似
    (跳档只评估一次,不做逐节点补偿)。终局事件式(match_end)零 tick
    零滚位——局终无后继节点,滚位无意义。"""
    if gs.prev_node_spent.value is False:
        return
    gs.write_logic(gs.prev_node_spent, False, produced_by='NodeBoundaryRoll',
                   evidence=(f'prev_node_spent_roll@{frame}' if frame
                             else 'prev_node_spent_roll'),
                   sig=_bridge_sig(gs))


def grant_xp(gs: GameState, amount: int, *, sig: ChannelSig,
             evidence: str,
             produced_by: str = 'EffectLedgerBridge:成功经验') -> None:
    """白送经验发放原语(环境 XP 窗口通道首例;与购买经验上报同构的
    推进对直写,amount 非正零动作):
    推进算子 = xp_apply_amount(cw_economy 单一源,函数内 import——cw_economy
    模块头反向 import 本模块读口,模块级 import 成环,惰性纪律同文末诸桥);
    写端 = gs.xp 推进对 + gs.level 跨级直写(write_logic,produced_by 缺省
    'EffectLedgerBridge:成功经验',与 grant_effect_node_refresh_balance
    同 produced_by 词根;窗口外调用点经 produced_by 传来源署名,如刷新 XP
    分支按在场条目名拼接),满级门 = 算子自带(帽形参经 ``level_cap_of``
    随链——无卡 = MAX_PLAYER_LEVEL 既有语义,持等级帽卡时等级轴随注册表
    覆写收窄;level >= 帽零推进,语义与 xp_apply_clicks 封顶支等价;
    **算子返回零变化 → 跳写**,
    写端零行、level/xp 值不变——发放事件照跑留证,状态副本值域零扰动)。

    - level/xp 任一未观察(None)→ 零动作(与买经验上报同款 None 门:
      无基座不虚构推进对);
    - 不做 gold/streak 联动(「经验就是财富」改道未建模,披露键
      env_xp_window_xp_to_gold_pending;改道落地批的单点改道位 = 本函数);
    - 消费方 = 节点窗桥 grant_effect_node_xp + 刷新 XP 分支
      grant_effect_refresh_xp 两个调用点(原语不自带调用点);
    - 跨级连锁经 level 写尾回调自动生效(on_level_up_change,任意经验
      来源——本函数写 level 即触发,无需自带连锁面)。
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
    """桥·付费刷新 XP 形态(每次付费刷新事件一次;唯一调用点 = 刷新上报
    函数付费分支,免费扣减后、随机态分支前):
    把全部在场条目声明的每次刷新经验累加,经发放原语 ``grant_xp`` 写经验
    推进对(淘金客卡面「你每次消耗金币刷新商店,都会获得2经验值。」
    首例;载体 = payload.xp_per_refresh,鸭子类型读取(duck typing)缺省 0,
    零卡名硬编码——后继同字段卡自动覆盖,_record_lv8_window_start 同句式)。
    额度 0(无持卡条目)= no-op(零写行)。evidence = ``effect_refresh_xp``
    (常量,无 @frame 后缀——刷新动作窗无帧上下文,不虚构);
    produced_by = 'EffectLedgerBridge:' + 在场条目名拼接
    (grant_effect_node_refresh_balance 同款拼接惯语,现值 =
    'EffectLedgerBridge:淘金客')。sig = 上报函数动作窗组签名
    (logic_action 族,与同窗计数/扣费/发放各分支同 group;None 门/满级
    跳写/推进算子三面由 grant_xp 单一源继承)。插入位置在随机态分支前 =
    同帧跨级后本帧发牌采样即用升级后 level(店决策按 level 读数,刷新得
    XP 立即可见);免费帧零 XP——卡文「消耗金币」排免费刷,与计数分支
    refresh_paid 同付费域口径。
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
    """模拟器状态副本经验结算原语(grant_xp 的观察笔镜像;模拟器域 xp/level
    观察写唯一合法入口,直写 ``gs.observe`` = 连锁漏触发缺陷——九处
    窗口/结算观察写块 + 内核首购观察写的收敛体,单一来源与本函数):
    推进算子 = xp_apply_amount(升级结转 + 帽封顶单一源,函数内 import,
    惰性纪律同 grant_xp)→ observe level/xp 双笔 → 跨级则显式调
    on_level_up_change(升级连锁调度器)。契约论证:观察写零回调逐字
    保持为真——连锁不是挂在「观察写」上,是挂在「结算」上:模拟器
    结算不是重新确认(后端自己就是发生事实的那一方,后果还没人发),由
    结算代码调原语、原语调调度器,链条每一环都是显式调用,与 C-回调
    的自动化挂钩不同层、不冲突;实机(live)观察摄取链完全不经过本
    原语 = 零回调维持(「观察覆盖后重算状态副本后果」形态不合法,先例 =
    cw_opening_hp N1 改判)。

    - amount 非正零动作;level/xp 任一未观察(None)→ 零动作留待观察
      覆盖,禁猜(grant_xp None 门同款);
    - 满级门 = 算子自带(帽形参经 ``level_cap_of`` 随链)→ 零变化跳写:
      零观察行零连锁(level/xp 值不变,与 grant_xp 跳写同语义);
    - evidence 逐源透传(``xp:node``/``xp:first_buy:<费用>`` 等各自词面,
      禁合并)——遥测独立笔分账面零扰动;
    - sig = 观察写渠道签名(模拟器域现役组 = obs 族 ``sim:xp`` 组)。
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
    """升级窗口达成位记录(主插入位置 = 购买经验上报尾段,兜底 = 发放桥
    grant_effect_node_xp 每拍复检;本函数 = 两端共用的检测体)。表驱动
    遍历 payload 带 xp_after_level 的已登记条目,零卡名硬编码——与 refresh
    桥 payload 鸭子属性读同形,现值唯一命中 = 成功经验,后继同字段卡
    自动覆盖):
    条目达成位未记录(anchor_pos None)∧ level_of(gs) >= 阈值 ∧ 生效位
    已锚定 → 经 inventory 伴生记位方法记达成位 = 当前生效位;**当拍不
    发放**(「接下来 N 个节点」= 达成当拍的后继 N 节点,advance_node
    登记当节点不推进守卫同口径)。剩余不播种(单调计数器模型,剩余 =
    窗口节点数 − XP_GRANTED 计算侧导出)。主插入位置必要性 = 时序对齐:
    购买经验发生在节点 X 备战段,此处记 X → 窗口 = X+1/X+2/X+3 逐拍对齐
    (只靠节点边界兜底会系统性晚一拍);等级从 ≥8 再买经验的迟到达
    (漏记纠偏)同式补记,保守不早发。
    生效位未锚定(None,开局未锚定窗)→ 不记录(留兜底与后续上报重试,
    零写);等级未达 → 零动作;条目不在场(未选成功经验)→ 零动作。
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
    """桥·升级窗口发放形态(环境 XP 窗口通道;每节点边界一次,调用方
    已由 advanced 位闸保证每节点恰一次——与 refresh 桥同闸):
    对全部 payload 带 xp_after_level 的已登记条目:
    - 达成位未记录 → 先走达成检测(_record_lv8_window_start:等级达标
      即记达成位 = 当前生效位);**当拍不发放**(「接下来 N 个节点」=
      达成当拍的后继 N 节点,advance_node 登记当拍不推进守卫同口径 +
      躺平读法权威版本 = cw_investments 注册条目注释);
    - 有达成位 ∧ 当前生效位 > 达成位(元组字典序,位序单调下与剩余
      联合即完备)∧ 剩余 > 0 → grant_xp(每节点经验额)×1,已发放计数
      经 inventory bump 单调 +1(键 CounterKey.XP_GRANTED;剩余 = 窗口
      节点数(payload.xp_after_level[1])− 已发放,计算侧导出——
      单调计数器模型,state 不存『剩余』);窗口耗尽条目**留置
      不删**(环境 = 选定后整局在场,账本条目 = 环境在场登记,窗口耗尽
      ≠ 环境离场,禁删——与 N_NODES 到期移除语义分域)。
    生效位未锚定(None)→ 本拍零动作(tick 入口已有同款闸,本桥内再查
    一道防御)。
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


#: 环境 XP 窗口通道披露键族(成功经验落地批;单一源
#: = 本表,sim 披露集 _BASE_DISCLOSURES 合并消费,值 = 申报短语):
#: - late_detect: live 观察路径晚一拍(观察吸收序/未建模源发现序两路径
#:   留白申报,模拟器侧连锁经结算函数 = 结算时点即记、主路径买经验精确
#:   对齐;窗口跨局终时末笔不发生);
#: - level_truth: 状态副本这一侧按 level_of 真值判定,不继承估值「升 8 必然发生」
#:   假设(两域语义分立);
#: - takeover_lost: 效果账本不落快照,接管局条目与窗口状态双缺 → 零驱动
#:   (全体 portal 条目既有分辨率);
#: - live_cover: live 发放 = 记账性质,同节点结算页观察覆盖赢,零动作面;
#: - xp_to_gold_pending: 「经验就是财富」改道未建模,改道位 = grant_xp
#:   单点(时点 = 其状态副本这一侧建模批);
#: - level_cap: 满级窗口照耗、XP 零推进(发放事件与实机状态副本结果一致);
#: - k_reading: 「接下来3个节点」计数读法 = 达成当拍不计、后继 3 节点各计
#:   (该口径待实采已定案,证伪改守卫即单点);
#: - channel_mix: 发放 write_logic 通道与 sim 基础经验 observe 通道同域
#:   并存(level/xp 域现役双通道先例),tick 段先于基础经验入账。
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
    """活跃备战席容量单一源:账本已登记容量声明取 min(叠加收紧向),零声明 =
    默认 9。容量逻辑态直写桥(project_effect_capacity)与观察构造器
    (obs/cw_identity_obs._bench_view_of 调用点)共用本口,禁第二份
    min/defaults 推导(两源分叉 = 观察/logic 混合态复发)。"""
    limits = [int(getattr(e.spec.payload, 'capacity_limit', 0) or 0)
              for e in gs.effects.entries]
    limits = [n for n in limits if n > 0]
    return min(limits) if limits else BENCH_CAPACITY_DEFAULT


def project_effect_capacity(gs: GameState) -> None:
    """桥·容量逻辑态直写:按账本已登记容量时限声明回写备战席容量——
    激活期 capacity=N、条目到期移除后自动回默认 9。

    声明契约:容量条目的 payload 携带 ``capacity_limit: int``(激活期容量;
    首个携带条目 = 节省工位 101901,STRATEGY_EFFECTS)。多声明取 min(叠加
    收紧向),limits 推导单一源 = :func:`active_capacity_limit`(观察构造器
    同源)。零携带 → 直写恒等于默认 9(幂等 no-op,行为与接入调用前逐位一致)。

    采样点 = 节点边界 tick 尾段(_tick_effect_boundary_impl,每次有效节点
    推进后重新确认):观察链直产视图按活跃容量建(观察构造器容量感知,同批
    义务已落),桥逐拍回写;bench 从未观察(值 None)= 无状态容器可写,跳过
    (容量随 bench 首帧进入记录)。

    槽表归一(容量条目入册同批义务):目标容量 < 槽表长度时——容量之外
    全为空槽 → 尾空截断到容量长(无损);容量之外存在占席槽 → **不截断**
    (禁丢真值)+ log 缺陷级留证(进窗占席 >3 行为未建模,披露键
    bench_capacity_shrink_overflow_unmodeled),容量字段照写。归一后槽表
    长度 ≡ 容量:bench_place 按表长找空槽天然拒落容量外席,flow 驱动器
    「全槽占用」裸判自动获得容量语义。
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
#
# 语义声明:本域无换形层——观察读链(obs/cw_identity_obs.read_bench_view /
# read_deployed_rows)直接产状态容器形状,观察写门直写;占位件 kind 细分
# 权威源在读链识别期定(_bench_item_kind_by_slot)。历史换形值构造器
# 与紧缩表适配族随角色形中间载体停用删除。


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


# ============================================================ 合成升星逻辑直写构造源(窟窿一,修法 a)

def detect_merge_upgrade(cur: Any, proj: Any) -> bool:
    """CwActionBuyCardParam 逻辑态直写是否发生 3 合 1 升星(修法 a 触发判定;纯函数)。

    判据 = 同名角色直写后最高星级 > 直写前同名最高星——3 份合成是该
    签名的主流来源(星级只经合成与购买翻星条目上升;买新卡不抬同名最高
    星的唯一例外 = 购买触发翻星,STRATEGY_BUY_STAR_FLIP_GRANTS 买牌上报
    链落位即翻星:首买零同名则该名不在 before 名集本判定为假零重写,
    同名低星在场时翻转购买构成本判定真值,升星分支幂等整表重写一次,
    写同一工作副本视图零语义差)。合成域 =
    全场(bench+deployed,``cw_state._merge_bench`` 同口径)。级联合并
    (3×1★→2★→…)只看「有抬升」真值,层级数不影响本判定。

    条目身份读协议 = ``cw_merge_simulate._entry_identity``(状态容器单形状:
    bench 侧 BenchSlot / deployed 侧 Unit;非状态容器形状 = None fail-closed)。"""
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
    """结算屏真值覆盖(接入调用点 = cw_screen_battle_wait 结算块,
    迁移批次二任务书件 8)。

    本屏同时是这些字段的覆盖写端:hp/streak 带方向真值
    (备战幅度读数无方向,带方向值只有本写端与逻辑推进)/
    金币仅胜局(败局结算屏无收入面板)/等级/经验仅胜局结算页
    可读(cw_settlement_obs.py:118-135)。伤害不入本结构(遥测面,
    字段准入①)。全部 observation 写入(真值覆盖)。

    - note = settlement 域行注记透传(行注记 = 结算事实的判读面;
      承载旧 battle_done 外生行的「出节点」语义——接入调用点传
      ``battle_done:<node_type>``;hp/gold 等逐字段行不带注记);
    - 渠道签名(①类属 = 画面 op 类名):写端 = CwScreenBattleWait,
      签名必填;
    - **hp_after 写入序定案**(现场证据 = 本写端 + reconcile_hp 现役形态):
      本口 = hp 的战局唯一结算真值入口,无条件观察覆盖(以实际观察为准,仅调用方
      置信度门)。「读不到保旧沿用 last_hp_real」三层已停用,读侧
      reconcile_hp 简化为「真值直传/开局先验/None 诚实未知」
      ——不存在沿用旧观察标记遮蔽结算真值的先后序问题。唯一能与本覆盖失配的 =
      逻辑态推算写端(宝物加血,write_logic(gs.hp)),该失配按两态制
      = 推算 bug 暴露,非「保旧」。窗内消费(battle_wait killed
      hp 对比兜底)先行于本写端,读到的是上一结算真值,即正确序。
    """
    _sig = ChannelSig(family='obs', actor='CwScreenBattleWait', mode='read')
    if hp_after is not None:
        gs.observe(gs.hp, int(hp_after), sig=_sig)
    if streak_after is not None:
        gs.observe(gs.streak, int(streak_after), sig=_sig)
    if gold is not None:
        # 金币不走 observe 失配链:节点收入由游戏侧结算前入账,账本与
        # 真值的差 = 预期边界收入(非推算 bug),经 settle_truth 无条件
        # 收束 + 差值台账留存证据(机理见 settle_truth docstring)。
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
# (登记面设计件 = 商店黑板状态容器化方案 §2.1-2)

#: 逻辑态公式语义源锁的登记面(设计件 §4-M5:直写域集/None 跳写清单/
#: executed 回执字段集/支持动作集随本锁登记;未登记写点 = 缺陷,禁扩静默):
#: - **域集封闭**(gold / bench / shop payload / xp 四域;CwActionCloseShopParam 的
#:   leave_screen 为同域通道形态);
#: - **支持动作集** = CwActionBuyCardParam / CwActionSellBenchParam / CwActionLevelUpParam /
#:   CwActionRefreshShopParam / CwActionCloseShopParam(商店单动作循环在产动作面;
#:   CwActionSellDeployedParam/CwActionDeployMoveParam 不写逻辑态——等观察
#:   覆盖,申报 = 商店 visit 在产动作集外);
#: - **None 跳写清单**(域级独立跳写,禁缺省值参与计算):gold /
#:   xp+level(升级推进对,同进退——任一未读则推进对整体跳写);
#: - **executed 回执字段集** = bought_count(CwActionBuyCardParam 实购张数,满栏多买
#:   k 执行期确定)/ levelup_clicks(CwActionLevelUpParam 实际击数);
#:   回执缺字段 = 该动作本轮不写逻辑态(刷新上报不消费 executed——
#:   刷新费金账扣费费用单一源 = gs.shop_refresh_cost 状态容器直读,
#:   cw_action_report/refresh_shop 金账扣费分支)。
#: **扩面申报表**(扩面须逐批显式登记于本表,
#: 原「禁扩静默」条款由本表承接):
#: - 支持动作集扩:v2 动作族 CwActionSellDeployedParam / CwActionSwapDeployParam
#:   (语义源 = simulate 对应分支逐分支平移,由 test_gain_chain 直接校验
#:   卖/换上报 v2 族契约节钉住);
#:   CwActionDeployMoveParam 不入(围栏部署 = 结算期代理,obs 通道申报对齐);
#: - 域集扩:deployed(原 front_row/back_row 两紧凑行域合并为单字段完整槽位表;v2 分支与合成连锁全场域写回;
#:   羁绊计数 board 是 deployed 的读时派生量,不是独立写入域,见
#:   :attr:`GameState.board`)、equips(卖出回收分支);
#: - 域集扩(2026-09-18):level(买经验上报升档直写;语义源 = prep 分支
#:   买经验上报(report_action_level_up_param)同款,推进单一源 =
#:   ``cw_economy.xp_apply_clicks`` 跨级连跳含内)。依据 = 等级滞留使
#:   下一击按旧级重算(花金零等级推进),而等级 = 席位 cap 解锁地板
#:   (``max_units_of`` 经读口跟随,消费位零改动)。域级跳写对 =
#:   (level, xp) 同进退:任一未读则推进对整体跳写,禁缺省 1 参与
#:   推进计算。
#: - 扩面依据:动作逻辑态直写单一源 = 上报函数族(裁定 A:
#:   logic_action 族,与 live 同函数同渠道),域覆盖须对齐其字段转移
#:   全集。


@dataclass(frozen=True)
class LogicOutcome:
    """动作状态应用的显式结果出参(转移函数单源化;正本 =
    sim/sim-design.md §6.3 声明契约)。

    拒绝判定由该分支既有判定填充(stale_proposal / 满栏非合成拒买 /
    同名拒上),
    拒绝 = applied=False + reason + **零字段写**;拒绝结论唯一出口 =
    本出参(transition 事件广播通道已停用),
    调用侧禁自判拒绝(单一源红线)。live 调用点忽略本出参
    (返回值不接 = 行为零变化)。

    - bought_count = CwActionBuyCardParam 实际应用张数的权威回声(两路径恒填充:
      executed 回执给定 or 函数自算;k 与金账扣减、payload 移除同源)。
    - income = CwActionSellDeployedParam 卖出回金;fill_cost 字段保留为出参契约位
      (现役恒 None)。
    """

    applied: bool
    reason: str = ''
    income: int | None = None
    fill_cost: int | None = None
    bought_count: int | None = None
    #: 动作后果声明(转移类动作 ``applied=True`` 出口必构造;拒绝/未发出
    #: = None,对齐现行「applied=False 零广播」语义;schema 与消费面 =
    #: kernel/cw_world_decl.py,构造义务契约正本 = sim/sim-design.md §6.3
    #: 喂入契约)。缺省 None = 既有全量构造点零改动兼容。
    world_decl: WorldDecl | None = None


@dataclass(frozen=True)
class ShopActionExecuted:
    """商店动作执行落地门回执(上报函数族 executed 形参)。

    执行期决定量以落地门回执为准,禁按动作对象预估(设计件 §2.1-2):
    CwActionBuyCardParam 满栏多买 k 张(CwActionLevelUpParam 满栏例外一击多张)与
    实际击数(循环点击至 level+1)均由执行侧回执;缺字段(None)= 该
    动作本轮不写逻辑态,等观察覆盖。

    **Optional 语义**:executed 整体可缺省
    (None = 理想执行)——live 与 sim 同一段动作 op 代码传执行回执
    (bought_count 由动作 op 现算喂入;参数化不变);None = 自算执行期
    决定量(CwActionBuyCardParam k 自算,满栏合成买 k 从
    :func:`_apply_full_bench_merge_buy` 应用面出)。executed 只覆盖 k 等
    决定量**来源**,不覆盖应用面位置——合成连锁/满栏合成买的应用两路径
    同在转移函数内(单源本义)。executed 与自算值的关系核对归调用方
    守卫面(本函数不判)。

    (``refresh_paid`` 字段已退役:刷新费用单一源 = 状态容器
    ``gs.shop_refresh_cost`` 直读——刷新上报函数扣费分支,喂参第二来源
    已废,见 cw_action_report/refresh_shop 金账扣费分支。)
    """

    #: CwActionBuyCardParam 实购张数(满栏多买 k;单一源 = 执行侧 merge_buy_k 计数)
    bought_count: int | None = None
    #: CwActionLevelUpParam 实际击数(单动作形态恒 1;腾席链多击以回执为准)
    levelup_clicks: int | None = None


# (旧席位同步聚合口的惰性转发已停用:词表侧同步
#  聚合同批停用,买牌上报升星检测改用自身主工作副本的 before/after
#  交叉核对。)


def bench_view_of_working(slots: list, capacity_view=None) -> BenchView:
    """工作槽表(list[BenchSlot | None],merge/落位计算的工作副本,可能含
    None 洞)→ BenchView 记录形状:None → ``kind='empty'`` 归一 +
    右侧 pad 到容量。字段写侧构造单一源(P1;占位件 kind 原样透传——
    工作表元素即状态容器 BenchSlot,零中间形)。``capacity_view`` = BenchView
    (随原观察容量)或 int 容量;缺省 = 默认容量 9。"""
    cap = (capacity_view.capacity
           if hasattr(capacity_view, 'capacity')
           else (capacity_view if isinstance(capacity_view, int) else None))
    cap = cap or BENCH_CAPACITY_DEFAULT
    out: list[BenchSlot] = [
        s if s is not None else BenchSlot(kind='empty') for s in slots]
    while len(out) < cap:
        out.append(BenchSlot(kind='empty'))
    return BenchView(slots=out, capacity=cap)


# ============================================================ 局终行写口(runs 并入)

#: 局终行落盘事件监听槽(复盘触发器插入位置;缺省 None = 关,与缺陷/流水 sink
#: 同构的「缺省关 + 启动点显式接通」纪律)。消费契约:接收一行事件 dict
#: (run_id/final_type/plane/round_num/version/backfilled),自担节流与
#: 落盘;**触发语义 = 写口受理成功即触发**(行落盘另以 sink 武装与 run_id
#: 在场为准——未武装/局外 = 行不落而事件照发,事件 run_id='' 形态,消费方
#: 自滤;详 :meth:`write_match_final` docstring)。复盘流程本体不挂本批
#: (终局行 = 复盘入口:运行时 summary 兜底与 Δ 池再生触发挂本行落盘事件)。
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
    """局终收束写口(局终域 **唯一写点**,渠道③ logic_hook 家族、
    actor=MatchClose;runs 并入载体,表 3-3 局终域③格)

    - **同版本原子**:终局类型 + 时点版本 id + 版本戳(code_commit/
      registry_fingerprint,模块级常量) + 终局快照 + 段级时长一次逻辑
      写入装配成单笔 :class:`MatchFinal` 载荷,经一次 ``_swap`` 落一行
      (行内全量 state = 终局快照,字段来源注记随快照行自带);
    - ``cw4_counters`` = 策略行为观测计数局终聚合(键并入载体,
     ;载体语义/None 与空 dict 分型见 :class:`MatchFinal` 字段
      注)。快照副本由调用方在收束时点现读传入,本写口不触策略侧状态结构;
    - **写前查重 = 段内幂等**(终局防重读门 G12 并入,运行时控制面
      读口豁免类,载体 = 内存字段现读):本段已有终局行 → no-op 返 False;
    - **异常终局 = 补写形态**(G8):``backfilled=True`` 时版本 id 照常分配
      (写入口正常路径),行载荷 final_type='abnormal' + backfilled 位 +
      行注记缺省 'recovered' 暴露(判读可辨真伪)。**适用范围 = 段内补写**
      (哨兵收束兜底/在线路径异常形态,行挂当前段);启动扫描的**历史段**
      补写禁走本口——本口 run_id 取供给槽现读,历史段行必被挂到现读段键
      (错归属),须走专用装配通道(读流→构造→按显式 run_id 落行,遥测
      权威版本 §3.2.2 规则 6②;先例 = recover_dangling_run_summaries,挂接入调用
      批批首);
    - duration_s 缺省 = 段级时长自算(状态容器创建 → 本调用,段级;恢复局跨段
      = 各段各行,聚合归判读侧);
    - 落盘语义:行落盘受 sink 在场/run_id 在场覆盖(缺实例/局外 = 版本照耗、
      Field 照写、行不外送——与全部写入口一致);**监听器 = 写口受理成功
      (过封闭集与段内幂等门)即触发**,行落盘与否另以 sink/run_id 在场为准
      (缺实例/局外 = 行不落而事件照发,事件 run_id='' 形态)——消费方按此
      自滤;监听 best-effort,异常不毒化终局流转。

    返回 True = 本调用落了终局行;False = 本段已收束(幂等跳过)。
    """
    if final_type not in MATCH_FINAL_TYPES:
        raise ValueError(
            f'终局类型 {final_type!r} 集外(封闭集 = {MATCH_FINAL_TYPES};'
            f'局终域行载荷词表)')
    if gs.match_final.value is not None:
        return False   # 段内幂等(G12 写前查重):同段恰一行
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
#: 桩面兜底第二级:属性不可写对象(__slots__ 族)的 id() 键 dict
#: (旁表自身既有结构;挂对象属性优先)。
_GS_BY_SESSION_ID: dict[int, GameState] = {}
_GS_ATTR = '_cw_game_state'


def _establish_singleton_journal(
        run_id_provider: Callable[[], str] | None) -> None:
    """局状态容器单例建立点的遥测装配触发(正主单例建立路径专属)。

    用户裁定 2026-09-15(精化令):装配触发只钉本建立点——GameState
    构造器零装配逻辑,画面解析草稿状态容器的直构路径(planner/invest_strategy
    防御视图/env_economy 导入期探针)结构性不可能触发遥测。provider =
    建立调用方(生产注入漏斗 = establish_new_match 状态容器建立点)显式注入
    的 run 归属读取函数(kernel 禁依 telemetry,依赖倒置);None = 不装配
    (sim/测试/一次性视图口径)。幂等已装配零成本直过——「未初始化状态容器
    首写前装配已发生」的行为等价依据;装配失败不阻塞状态容器建立,与行落盘同
    best-effort 纪律。
    """
    if run_id_provider is None:
        return
    try:
        ensure_journal_assembly(run_id_provider)
    except Exception as e:  # noqa: BLE001  装配失败不阻塞状态容器建立
        log.warning('[cw!][gs] journal 装配失败(不阻塞): %s', e)


def gs_of_ctx(ctx: object, session: object) -> GameState:
    """状态容器取口(ops 桶):优先 ``ctx.cw_match.gs`` 持有
    引用;kernel fallback(:func:`game_state_of`,桶 3)**暂留至 3.5 注入化
    时统一删除**。值同一实例(持有引用与旁表单例同对象),行为零变化。
    ctx 无 match / match 无 gs(桩面)→ fallback 兜底,调用方零改。
    """
    _m = getattr(ctx, 'cw_match', None)
    if _m is not None and getattr(_m, 'gs', None) is not None:
        return _m.gs
    return game_state_of(session)


def bind_session_container(session: object, gs: GameState) -> None:
    """显式绑定局状态容器单例(装配口;sim 统一迭代 3.4 运行器缝)。

    sim 后端(SimBackend)组合持有状态副本,流程侧两条取口——
    :func:`gs_of_ctx`(优先 ``ctx.cw_match.gs`` 持有引用)与
    :func:`game_state_from_ctx` → :func:`game_state_of`(session 旁表)
    ——必须同一实例,否则动作上报写进旁表懒建的「第二状态容器」而策略器
    读后端状态容器,状态副本分裂。本口把后端状态容器注册为该 session 的单例真值,
    两条取口同源。生产实机路径不经本口(establish_new_match 漏斗建支
    即注册);装配方(运行器/测试)负责 session 生命周期同弃。

    重复绑定不同状态容器 = 装配错误,响亮(绑定后单例取口不再懒建,静默
    覆盖会把已运行的状态副本换掉)。
    """
    existing = _GS_BY_SESSION.get(session)
    if existing is not None and existing is not gs:
        raise RuntimeError(
            '局状态容器单例重复绑定且实例不同(装配错误;禁静默换状态副本)')
    _GS_BY_SESSION[session] = gs


def game_state_of(session: object, *,
                  run_id_provider: Callable[[], str] | None = None) -> GameState:
    """GameState 单例访问口(session 旁表;弱引用表 + 桩面兜底)。

    - session = 局身份:新 session 对象 = 新局 = 新 GameState(每局新建);
    - None → 一次性空载体(不缓存——None 的 id 恒定,缓存即跨调用串染);
    - 裸 session(测试/sim 桩)→ 惰性建并挂对象自身属性(生命周期随对象);
    - run_id_provider = 局状态容器单例建立时点的遥测装配注入(用户裁定
      2026-09-15:装配 = game state 职责,触发只钉本建立点;经
      :func:`_establish_singleton_journal`,GameState 构造器零装配逻辑),
      仅覆盖**新建**时点(已存在直读不触装配——幂等兜底对已装配进程本就
      零成本);session=None 一次性空载体(局外,不缓存)不装配——装配是
      进程级副作用,不属一次性视图。缺省 None = 不装配(sim/测试/局外
      防御视图构造口径;生产注入漏斗 = establish_new_match)。
    - 局状态容器单例每局全新创建即含开局初始值(:func:`seed_opening_state`,A 类
      字段随机态通道;None 一次性支与直构状态容器不种)。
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

#: 种子写入者身份(journal/台账过滤键单一源;判读与测试按本 actor 过滤
#: 种子行)。
_SEED_ACTOR: str = 'GsOpeningSeed'
#: 种子写入 evidence 注记单一源。
_SEED_EVIDENCE: str = 'seed:opening'
#: 种子写入渠道签名单一构造(logic_action 族恒 compute)。
_SEED_SIG: ChannelSig = ChannelSig(family='logic_action', actor=_SEED_ACTOR,
                                   screen='', mode='compute')


def seed_opening_state(gs: GameState) -> None:
    """每局全新创建局状态容器开局初始值(唯一调用点 = :func:`game_state_of` 两个缓存
    单例建支;session=None 一次性支与直构 :class:`GameState` 不种——测试/
    sim 直构域依赖未写形态)。

    A 类字段(阵容/经济/溢出/环境/刷新计数)每局全新创建即设开局初值,经
    :meth:`GameState.write_logic_rand` 落「随机态」通道——确定值外壳、未经
    观察验证:后续首观察直接覆盖,差异只落 ``logic_rand_outcome`` 台账行
    (不进失配三分流);决策可信位消费不认(先例 = hp 可信位只认
    observation/carried)。种子值 = 状态容器建立时点的开局真值或基线,逐字段
    语义见各字段注释「开局初始值」;B/C 类字段(None 为设计语义或无
    观察源)一个不种。羁绊计数 board 不落字段(读时按上阵行现算,见
    :attr:`GameState.board`),种子面不产 board 行。
    """
    # 常量引用单一源(函数级懒 import 防模块环,同本模块惯例)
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
    # —— 阵容/装备/晶矿(空初始值为建立时点真值;补给在 1-1 进入时点送达,
    # 内容待实机观察,合并效应归观察覆盖)——
    _seed(gs.bench, BenchView(
        slots=[BenchSlot(kind='empty')] * BENCH_CAPACITY_DEFAULT,
        capacity=BENCH_CAPACITY_DEFAULT))
    _seed(gs.equips, [])
    _seed(gs.occupied_equips, {})
    _seed(gs.spheres, OreSight())
    # 晶矿附着奖励与声明通道三域(空初始值;沿 pending_item_grants 种子族
    # 先例——域值恒非 None,幂等守卫 membership 判定与挂接入口合并写零
    # None 防御)。
    _seed(gs.ore_rewards, {})
    _seed(gs.ore_declared_pending, ())
    _seed(gs.ore_declared_done, ())
    # 环境条件发放已发标记(空初始值,同上种子族先例;开局未发任何条件
    # 发放,「本局首次」守卫的初始真值 = 空集)
    _seed(gs.env_grants_done, ())
    # 环境发放上场锁 + 实例号发号计数器(空/零初始值,同 env_grants_done
    # 种子族先例——域值恒非 None,守卫 membership 判定零 None 防御)
    _seed(gs.env_grant_deploy_locks, ())
    _seed(gs.env_grant_uid_seq, 0)
    # 环境倒计时件开盒队列(空初始值,同 env_grants_done
    # 种子族先例——域值恒非 None,到点弹除比较判定零 None 防御)
    _seed(gs.pending_item_opens, ())
    # 惊喜盒板件 ⏳N 读数观察域(空初始值,同 pending_item_opens 种子族
    # 先例——域值恒非 None,整条替换写零 None 防御;A 类随机态通道落地,
    # 首次观察覆盖差异落 logic_rand_outcome 台账行,预期内噪声)
    _seed(gs.giftbox_sight, ())
    # (node_seq_by_plane 不种:B/C 类字段契约——None = 未注册态是设计
    # 语义,设计「Field 缺省 None」,Field 声明缺省即开局真值,
    # seed_opening_state「B/C 类字段一个不种」同规。)
    # —— 经济与成长(gold=3 对齐 sim 开局模型 M01 的 OPENING_GOLD;
    # level=3 与升级表键一致,deploy_cap=level+财富宝钻数、开局宝钻 0;
    # xp 需求查升级表单一源;hp 取遥测实证基线常量)——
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
    # 策略延时 offer 倒计时队列(空初始值,同 pending_item_grants 种子族
    # 先例——域值恒非 None,递减/到点判定零 None 防御)
    _seed(gs.pending_strategy_offers, ())
    # 策略延时发放倒计时队列(空初始值,同 pending_strategy_offers 种子族
    # 先例——域值恒非 None,递减/到点判定零 None 防御)
    _seed(gs.pending_strategy_grants, ())
    # 策略卡条件发放已发标记(空初始值,同 env_grants_done 种子族先例
    # ——域值恒非 None,检查实现跳过判定 membership 零 None 防御)
    _seed(gs.strategy_conditional_done, ())
    # 绑定型随机角色授予名字绑定域(空初始值,同 pending_item_grants 种子
    # 族先例——域值恒非 None,复制发放实现键查判定零 None 防御;空 dict =
    # 未持绑定卡的正常态)
    _seed(gs.strategy_char_grant_bindings, {})
    # 分期金剩余发放条数状态容器(空初始值,同 strategy_char_grant_bindings 种子
    # 族先例——域值恒非 None,节点窗写入实现键查判定零 None 防御;空 dict =
    # 未持分期卡的正常态)
    _seed(gs.strategy_gold_next_nodes_left, {})
    # 策略卡羁绊档位条件发放已发档位一次性标志位(空初始值,同 strategy_conditional_
    # done 种子族先例——域值恒非 None,检查实现 membership 判定零 None
    # 防御;空 tuple = 无档已发的正常态)
    _seed(gs.strategy_bond_tier_fired, ())
    # 策略卡赠礼条件双条目已发标记(空初始值,同 strategy_conditional_done
    # 种子族先例——域值恒非 None,检查实现 membership 判定零 None 防御;
    # 空 tuple = 无条目已发的正常态)
    _seed(gs.strategy_grants_done, ())
    # 佩佩客串离场倒计时队列(空初始值,同 pending_strategy_grants 种子族
    # 先例——域值恒非 None,tick 递减/弹除判定零 None 防御)
    _seed(gs.pending_kechuan_leaves, ())
    # 损血档位触发累积器(零初始值,同 env_grant_uid_seq 计数器种子族
    # 先例——域值恒非 None,触发函数累加取模零 None 防御;0 = 无累积
    # 语义中性,种 0 不伪装已触发,gs-opening-seed A/B/C 判据 A 类)
    _seed(gs.strategy_hp_loss_accum, 0)
    _seed(gs.enemy_affixes, [])
    _seed(gs.shop_refresh_cost, REFRESH_COST_BASE)
    _seed(gs.prev_node_spent, False)
    _seed(gs.strategy_refresh_left, {})


def prep_anchored_of(session: object) -> bool:
    """锚定标志读口(经 :func:`game_state_of` 解析,缺省 False;局外一次性
    状态容器每调新建恒 False)。生产唯一置位写点 = reconcile_tracking 的
    tracked_account_observed=True 写回成功点(两标志同点置位);测试/直构域
    置标志专口 = 直接赋值 ``gs.prep_anchored = True``(声明为测试/直构域
    专用,生产禁走)。"""
    return bool(game_state_of(session).prep_anchored)


#: 信号代次戳的未观察防御形态(生产不可达:置位前必有节点观察——经验
#: 源全部发生在节点窗内;取序列全序最小值 = 首个节点边界即按过期代次清,
#: 保守沿「无代次即旧牌面」的旧语义)。测试直构域盖真戳,禁依赖本形态。
_SHOP_SIGNAL_GEN_UNOBSERVED: NodePos = (0, 0)


def shop_randomized_pending_of(target: object) -> bool:
    """商店随机态重开信号读口(缺省 False;读端 = 备战第 1 步随机态
    重开位,策略只读;槽语义与写端/清位纪律见 GameState 槽注)。
    经 :func:`game_state_of` 解析(局外一次性状态容器每调新建恒 False)。"""
    return game_state_of(target).shop_randomized_pending is not None


def mark_shop_randomized_pending(gs: GameState) -> None:
    """商店随机态重开信号置位(写端唯一 = 升级值变更回调 spy 分支,源 =
    任意经验来源升级,经调度器 cw_levelup_callbacks.on_level_up_change;
    置位同时盖来源代次戳 = 置位时点生效节点序位(:func:`effective_node_pos`,
    未观察防御形态 = :data:`_SHOP_SIGNAL_GEN_UNOBSERVED`)——节点边界清扫
    据此只清过期代次,节点推进时点源(经 T-432 advance 尾排空置位)的新
    信号不被当旧牌面清掉;清位纪律 = 重开位消费后 + 节点边界清扫两出口,
    槽注申报)。"""
    stamp = effective_node_pos(gs)
    gs.shop_randomized_pending = (stamp if stamp is not None
                                  else _SHOP_SIGNAL_GEN_UNOBSERVED)


def clear_shop_randomized_pending(gs: GameState) -> None:
    """商店随机态重开信号清位(重开位消费后;代次戳随信号一并归 None;
    清位纪律 = 重开位消费后 + 节点边界清扫两出口,槽注申报;写端唯一 =
    升级值变更回调,经调度器 spy 分支)。"""
    gs.shop_randomized_pending = None


def refresh_shop_randomized_pending_stamp(gs: GameState) -> None:
    """商店随机态重开信号代次戳刷新(信号已登记才动作;唯一调用点 = 模拟器
    间谍商店分支执行尾,sim/cw_sim_backend._apply_spy_shop_refresh——
    分支执行 = 信号所指牌面的最终写,戳刷新为该牌面所属节点窗的生效
    序位,使「戳 = 信号所指牌面所属窗」对全部经验源路径恒成立)。

    为什么置位盖戳之外还要刷新(免战跳过路径):``_skip_battle`` 的经验
    入账发生在模拟器**本地**推进序位之前(被离开节点序位已登记,advance
    内随后直进下一节点窗)——置位盖到被离开节点戳,仅靠置位盖戳会把该
    新源信号在下一备战帧当过期代次清掉(守恒式重开实现再破);分支执行
    时点状态副本已进最终节点窗,刷新后戳 = 牌面所属窗。live 零调用(实机
    无模拟器分支,置位戳即牌面所属窗:买经验在节点内置位、环境窗口发放
    在内核序位推进后 tick)。"""
    if gs.shop_randomized_pending is None:
        return
    stamp = effective_node_pos(gs)
    gs.shop_randomized_pending = (stamp if stamp is not None
                                  else _SHOP_SIGNAL_GEN_UNOBSERVED)


def enqueue_levelup_world_decl(gs: GameState, decl: WorldDecl) -> None:
    """升级连锁状态副本声明入簿记队列(写端唯一 = 调度器 spy 分支,且只在
    模拟器装配时写入——live 不构造,live 端口未装配 = no-op,杜绝 live
    队列陈积被后续上报误读出的脏声明)。消费面双处取走即清:买经验
    上报尾读头部(动作执行点当拍喂入)+ 模拟器 advance 尾统一排空;
    槽语义与不变式见 GameState 槽注 pending_levelup_world_decls。"""
    gs.pending_levelup_world_decls.append(decl)


def anchor_aware_write(gs: GameState, rand: bool) -> Callable[..., None]:
    """锚定感知写通道择道口(通道规则「未锚定 → 随机态」的公开单一选择
    口;获得链与效果账本桥等状态容器逻辑写端同源消费,禁散写
    ``write_logic_rand if rand`` 形态;住本模块防 kernel 内循环 import)。

    语义:形参 ``rand=True``(采样语义)或状态容器未锚定(:func:`prep_anchored_of`
    为 False,即开局初始值窗口)→ ``write_logic_rand``——未锚定期的
    逻辑落账是「未验证推算」,走随机态让首观察静默覆盖(差异只落
    ``logic_rand_outcome`` 台账行,不进失配三分流);锚定后按形参
    (rand=False → ``write_logic`` 确定面,失配网原样生效)。入参 gs 直接
    可用(:func:`game_state_of` 对 GameState 本体直通);直构状态容器视同
    未锚定。
    """
    if rand or not prep_anchored_of(gs):
        return gs.write_logic_rand
    return gs.write_logic


def tracked_unobserved(session: object) -> bool:
    """tracked 主账是否处于未观察态(判定单一源;策略商店门与执行侧
    跳过留痕/熔断消费)。

    判据 = 状态容器字段 :attr:`GameState.tracked_account_observed` 显式 False
    (接管/重置/账失效写);None(从未写,缺省可信)与 True(已锚定)均
    为已观察。session 经状态容器读口解析,字段从未写(缺省)不视为未观察。
    """
    return game_state_of(session).tracked_account_observed.value is False


# ============================================================ GameState 单例


# (席位主账簿记组已停用删除:主域
#  bench/deployed 席位视图成为唯一账(3.1 合卷提供完整槽位表,槽位
#  直址 = 子表下标),第二账存在理由消失;原消费面去向 = 动作随动同步
#  分支全删 / 对账基线改主域派生 / 商店守卫 expected 侧读主域。)


class NodeBooks:
    """节点序列探针簿记组(状态容器内独立宿主组;非 Field,不进快照流水;
    写读经本组单一源)。

    [索引定义] plane_node_table = 开局帧实读槽序表(list[str],当前位面
    槽序,位面内恒定);plane_node_table_plane = 表归属位面号(1-based,
    每位面首帧重写时更新);plane_lengths_seen = 已揭晓位面长度序列
    (下标 i = 第 i+1 位面,进表即自适应)。取值时机 = 备战观察链
    每位面首帧采集写入(cw_screen_prep_observer.store_plane_table,唯一写端);读端 =
    kernel/cw_plane_table(经 game_state_of 桥)+ predicates.py
    (mandate_v1 前窗谓词直读)+ cw_screen_battle_wait.py(L681
    前置读者)。局级生命周期(新局新状态容器 = 天然清零)。
    """

    plane_node_table: list[str] | None = None
    plane_node_table_plane: int | None = None
    plane_lengths_seen: list[int] | None = None


@dataclass(frozen=True)
class TokenCell:
    """链观察单格读数(逐格元数据随读数落载体)。

    token = 类型 token(封闭集 battle/supply/encounter/reward/boss + 仅标签
    通道 elite/megastar/invest;None = 本帧未辨)。channel = 产出通道封闭集
    {icon, label, sift, none, dim}:icon = 节点图标匹配 / label = 节点名标签 /
    sift = boss 命中 / none = 未辨 / dim = 已过暗格(不认类型)。
    icon_dist = 图标匹配距离:icon 格记 1 − 图标匹配分(0 到 1,越小越像;备战顶部、
    位面过渡两处同一记法)。boss_good = 首领头像比对的好匹配数:sift 格记。
    其余通道两栏都是 None。
    """

    token: str | None
    channel: str
    icon_dist: float | None = None
    boss_good: int | None = None


@dataclass(frozen=True)
class NodeChain:
    """链值载体:本位面节点类型链,值自带位面防位面切换窗读陈旧链。

    [索引定义] ``seq`` 下标 i(0-based)= 该位面第 i+1 轮的读数单元,与
    判读侧台账 ``PlaneNodeLedger.seq_by_plane`` 同下标语义;取值时机 =
    生成期帧快照(现行链 = 最新权威读数**整帧覆盖**,不按位合并;基线链 =
    开局写定一次,此后整局不被覆写);写入端 = 备战帧入口 heavy 链读
    (prep_row)/ 位面过渡屏整行读数(transition_row,金色圆盘那个位面的
    全部节点,位面号取自画面);
    双源写入语义见 :attr:`GameState.node_path` 字段注释。
    """

    plane: int
    seq: list[TokenCell] = field(default_factory=list)


@dataclass
class PlaneNodeLedger:
    """本局 per-plane 节点序列台账 + 逐帧校验的去重/豁免状态。

    宿主:``GameState.plane_node_sequences``(本模块;非 Field 簿记——
    整行快照语义、逐位合并写、低频重写,Field 化收益低;经
    :func:`sr_od.application.currency_war.kernel.cw_exec_state.get_node_ledger`
    惰性解析。状态容器每局新建 = 天然清零,无跨局污染)。
    """

    #: 键 = 位面号(1-based);值 = 节点类型序列,**下标 i(0-based)= 该位面第 i+1 轮**
    #: 的类型 token(battle/supply/encounter/reward/boss,与
    #: ``cw_node_reader.NodeSlot.node_type`` 同词汇表;
    #: None = 该位次未识别占位,合并时被后续非 None 读数覆盖)。
    #: 取值时机:写入端每次整行重读时快照(见各写入端);读端 = 备战帧查
    #: ``seq[round_num - 1]``。
    #: 写入端:①位面详情采集(CwScreenPlaneIntel 详情条源,boss 位按
    #: 「首领 = 位面最后节点」位置先验回填);
    #: ②投资环境选择完成后重读备战节点行(CwScreenInvestEnv,变异窗后的权威刷新)。
    seq_by_plane: dict[int, list[str | None]] = field(default_factory=dict)

    #: 每序列的写入来源('plane_detail' = 位面详情采集 / 'prep_row' = 备战节点行 /
    #: 'transition_row' = 位面过渡屏底部节点行),
    #: 判读侧区分表值的采集通道用(位面详情=彩色渲染态全量,备战行=含 past 遮挡)。
    seq_source: dict[int, str] = field(default_factory=dict)

    #: 位面 → 位面详情底部明文「敌人难度 N」参考值。**只存参考**——生产难度
    #: 主源 = 备战画面敌方难度读数两级管线,本字段供离线交叉核对/缺口排查。
    difficulty_ref: dict[int, int] = field(default_factory=dict)

    #: 投资环境变异窗豁免截止(time.monotonic 时刻;0.0 = 无窗)。窗内查表与
    #: 逐帧校验的不一致**不落**缺陷台账——环境选择到节点行重读之间节点行
    #: 正在合法变异(用户口述:投资环境是唯一变异源),不一致是预期而非识别错误。
    #: 写入端:CwScreenInvestEnv 确认前开窗、重读刷新台账后关窗(置 0)。
    env_grace_until: float = 0.0

    #: 已落过缺陷的 (plane, round) 键集(逐帧校验每帧都会跑,同一不一致只落一行)。
    defect_seen: set[str] = field(default_factory=set)


@dataclass
class GameState:
    """局内记录:当前局内状态的唯一一份快照(单例,只描述此刻)。

    写入纪律:op 层一律经 observe/carry/write_prior/write_logic
    API 写入,不直接摸字段;写点以写时刻的单例现引用为基底构造新帧
    (frozen 帧替换——旧 Field 引用保持旧值,持旧引用的读者不被污染)。

    字段集 =目标 dataclass +缺口域(迁移批次一补齐):
    开局初值域/十事件屏 chosen_*/商店刷新计数组/
    节点屏刷新计数组/持久账本组/
    level_up_cost/back_layout/spheres/分类子态
    /对局类型/节点序列台账/hp 保底事件位。
    """

    schema_version: int              # 行级版本,无默认值(新局必显式申报)

    # —— 节点 ——
    node: Field[NodeKey] = field(default_factory=Field)          # 当前节点
    # [索引定义] node_path.seq 下标 = 该位面第 i+1 轮(0-based,与
    # PlaneNodeLedger.seq_by_plane 同下标语义);取值时机 = 生成期帧快照
    # (整帧覆盖,不按位合并)。跨度 = 本位面(按位面建模是链观察与 diff
    # 的最小自洽单元)。
    # 现行链(node_path):最新权威读数整帧覆盖——投资策略/环境效果会中途
    # 改写后续节点类型,链是动态的,最新观察才是真相;已通过段不由本帧
    # 负责,由 journal 流水行补齐(行行自足,任一行可读「位面 p 第 i 轮
    # 当时的链」)。写入端 = 备战帧链读(evidence=prep_row,轮位对齐门
    # 才写,见 build_prep_node_chain)/ 位面过渡屏整行读数(evidence=
    # transition_row,金色圆盘那个位面的全部节点,位面号取自画面——刚换位面时
    # 它比状态容器里的当前位面领先一位面,chain_node_type 按位面号过滤)。
    # 基线链(node_path_baseline):开局写定一次、此后整局不覆写(两写端
    # 幂等门「已有值不覆写」,以最先落档者为准)——开局过渡屏
    # (transition_row,位面 1 且没有走过的格子)优先,过渡屏缺席/未读时
    # 备战首帧回填(prep_row_first)。
    # 防双源边界:本字段组存帧事实,判读侧台账 PlaneNodeLedger
    # (plane_node_sequences)存按位合并视图——语义分格,禁互相代读
    # (链查询零回落不读台账,见 chain_node_type;台账合并不读链)。
    node_path: Field[NodeChain | None] = field(default_factory=Field)          # 现行链(最新权威读数整帧覆盖)
    node_path_baseline: Field[NodeChain | None] = field(default_factory=Field)  # 基线链(开局写定一次,整局不覆写)

    # —— 单位域(含星级与装备)——
    # [索引定义] deployed = 上阵统一槽位视图(合卷):front_slots[i] = 前排物理槽 i+1(定长 4)/ back_slots[j] = 后排
    # 物理槽 j+1(动态容量 6-9 随布局扩容);空槽 = None 显式;一次写 =
    # 一次完整语义变更(换排/替换/空槽上场均单写);开局初始值每局全新创建即
    # 4+6 全空槽视图,首观察覆盖。
    deployed: Field[DeployedView] = field(default_factory=Field)
    bench: Field[BenchView] = field(default_factory=Field)       # 备战席统一槽位视图(capacity 随效果改写;开局初始值每局全新创建即 9 空槽空视图——建立时点确无手牌,开局补给观察覆盖)
    back_layout: Field[int] = field(default_factory=Field)       # 后台格数(值域 6-9:平常 6,宝钻/召唤物扩展,上限 9;6/7/8/9 四档均已交互建档——9 档凭据=cw_back_layout._LAYOUT_PREFIX 与 screen_info 后排9槽-1..9;>9 域外按 8 格超集运行+evidence superset 标记,;开局初始值=6 平常基线)
    # [索引定义] tracked_account_observed = 主域席位账(bench+deployed 两
    # 面,同帧锚定)的观察确认状态(用户裁定「观察状态落 game state 字段,
    # 策略消费只走 game state」;三态语义:None = 从未写 = 缺省可信——正常
    # 新局 0 件即屏幕真值,且不经失效事件的 sim/离线入口不受误伤;False =
    # 显式失效(接管/重置/账失效)后未锚定,值不可消费;True = 备战环
    # heavy 观察(observe_prep_screen → reconcile_tracking)屏幕真值对账成功 =
    # 已锚定)。取值时机 = 事件驱动(非逐帧)。写入端:False = 接管检测
    # 两确认点分流(战斗帧 = cw_loop._invalidate_tracked_on_takeover;
    # 备战帧 = CwScreenPrep 探针分支进入即写——接管局必经,含 1-1 接管
    # (挂点与触达面申报 = cw_screen_prep._invalidate_tracked_on_takeover
    # docstring),actor=CwScreenPrep 同款 write_logic 调用;重置/账失效
    # 类事件同口写);
    # True = kernel reconcile_tracking 的 bench 侧对账成功点
    #(唯一锚定写端;bench 读失败/双空读守卫均不写 = 保持
    # 未观察)。消费面:策略商店门(flow.decide_shop_action,未观察 →
    # CwActionCloseShopParam 返回主循环走备战重新确认定;判定单一源 = 本模块
    # tracked_unobserved)。锚定语义重定义(tracked
    # 第二账停用)——锚定 = 主域(bench/deployed 席位视图)已按屏幕真值
    # 对账;观察边界对账唯一发生点不变、两态制不变(prep.md §3/§6)。
    tracked_account_observed: Field[bool] = field(default_factory=Field)

    # —— 经济与成长 ——
    gold: Field[int] = field(default_factory=Field)              # None=不可读(开局初始值=开局基线值,种子后恒有值,该 None 档生产死化)
    level: Field[int] = field(default_factory=Field)             # 等级(启发式兜底值禁入——非真读走 carried;开局初始值=开局基线级)
    xp: Field[tuple[int, int]] = field(default_factory=Field)    # (当前级已攒,升下一级所需)(同文本两分量成对存;开局初始值=(0,当前级升级所需))
    streak: Field[int] = field(default_factory=Field)            # 带符号:正=连胜/负=连败(开局初始值=0)
    # [索引定义] pending_loss = 败态待清项(上一败掉的战斗类节点引用,单项待清)。
    # 坐标系 = LostNodeRef(plane 1 基位面, round_num 位面内 1 基轮, node_type
    # 节点词表);取值时机 = 战斗结算失败分支写入、轮首收入败补支(U04 口径)
    # 消费后清回 None——非 supply/reward 节点消费,败态跨轮保留至下一战斗轮
    # (kernel round_start_income 分支序)。None = 无待办。写端(sim 状态副本侧) =
    # sim/cw_sim_backend 结算失败分支;实机可观察(结算屏败局)影响玩法(败补金),
    # 按状态容器字段判据入状态容器。
    pending_loss: Field[LostNodeRef | None] = field(default_factory=Field)
    hp: Field[int] = field(default_factory=Field)                # 写入闸 §3.2.13:非真读帧不经 observe(假值防线;开局初始值=实证基线值,三写端时序 种子→先验→真读;词缀域写尾回调先验重算 = 第④写端,敌后破坏/退化两删除分支经 cw_opening_hp.on_enemy_affixes_logic_write 走 write_prior,与②先验同通道——mid-run〔节点窗在动〕跳写守卫住回调,开局先验通道 mid-run 停用)
    level_up_cost: Field[int] = field(default_factory=Field)     # 单击买经验价(None=未读到禁兜底)
    # [索引定义] deploy_cap = 部署容量识别真值(= level + 财富宝钻数,可叠加)。
    # 坐标系 = 「X/Y」指示的 Y 人数口径;取值时机 = 备战帧观察期快照(
    # 双帧一致采信门输出,写端 = cw_observation.read_game_state spec 门
    # 'deploy_cap' 键,防抖核 = cw_observation._debounce_cap 单一源)。
    # 定案入状态容器(W5-透传域建模方案 §2.3;设计权威版本 §3.2.7「现场实时
    # 读值豁免」已登记前提已被推翻,权威版本更新义务见方案稿 §2.3):与 back_layout 双存
    # 属 §8.8 已登记例外形态(识别口径 vs 推导口径各有消费面,先例 =
    # level_up_cost)——cap=识别源(采信门输出),back_layout=三信号裁决结果
    # (cw_back_layout);理论关系 back_layout ≈ 6+(cap−level) 仅域内成立,
    # 域外态(>9)back_layout 是 8 格超集,反推会把近似当真值,故不派生改双存。
    # 两域冲突走缺陷台账,不互改。
    deploy_cap: Field[int] = field(default_factory=Field)        # 开局初始值=与 level 种子一致(= level + 财富宝钻数,开局宝钻 0);识别真值观察覆盖
    # [索引定义] team_size_used = 团队规模占用数观察值(舞台上方「X/Y」指示的 X)。
    # 坐标系 = 各单位占用之和的人数口径(常规 = 上阵单位数;带「占用 2」主角光环
    # 且持有者在上场 = 单位数 + 1),非「单位数」;取值时机 = 备战帧观察期快照,
    # 与 deploy_cap 同一次 paddle 读(cap/X 两路径统一走 resolve_paddle_pair);
    # 写端 = cw_observation.read_game_state spec 门 'deployed_count' 键(X 过
    # 超限双帧确认门才写;None = 拒信 / 失读 / 超限未确认 → carry 沿用,同
    # deploy_cap 纪律)。开局初值 None(未观察);sim 无画面识别恒 None。
    # 与派生读口 team_size_used_of(状态容器推算:单位数 + 持有者额外占用)并存
    # = 观察真值 vs 推算两口径,先例 = deploy_cap(识别源)/ back_layout(裁决)
    # 双存;接管局 chosen_aura 未知时派生值退回单位数,本观察值仍是游戏计数器
    # 真值——出战前规模超限守卫不依赖本字段(现读),本字段供策略 / 判读消费。
    team_size_used: Field[int | None] = field(default_factory=Field)

    # —— 局级事实 ——
    selected_difficulty: Field[str] = field(default_factory=Field)   # 职级,开局写定恒稳
    game_mode: Field[str] = field(default_factory=Field)             # 对局类型:标准/超频博弈(两屏无建档,接入调用前补档)
    enemy_difficulty: Field[int] = field(default_factory=Field)      # 非单调

    # —— 遭遇选档观测面(E-2 平级新结构;非 Settlement 域字段,准入注释见该域)——
    # 结算观测环:产结算屏节点的 RoundOutcome 消费子集,深度 10,同场去重合并,
    # 生命周期 = 局(开局清空;relaunch 残留行由写入端 residual 排除)。判据与
    # 经验层读源单一源(遭遇选档迭代设计 §8)。
    settlement_ring: SettlementRing = field(default_factory=SettlementRing)
    # 遭遇经验表:本局全量遭遇行(其五/六 Δ 无源档的经验正证据通道;跨局
    # 持久化待办另行立项)。
    encounter_log: EncounterLog = field(default_factory=EncounterLog)
    plane_bosses: Field[list[str | None]] = field(default_factory=Field)  # 三位面 boss 名,保位 3 槽;None = 这个位面的首领名还没读到(简报上没读出来,并且位面详情画面上也还没亲眼看到那个位面;画面 op 接管补采是整张名单一起写,不留 None)
    active_env: Field[str | None] = field(default_factory=Field)     # 已选投资环境(开局初始值=''=未选择)
    enemy_affixes: Field[list[str]] = field(default_factory=Field)   # 当前词缀名单(≠投资环境;开局初始值=[],简报/接管位面详情覆写/获得链删除分支〔敌后破坏失效删除 + 退化策略条目取尾删除,均经 _select_write 择道随机态,读链 center.x 升序排序基准保位置域序;写端申报 = cw_projection_audit 同名行〕)
    active_strategies: Field[list[str]] = field(default_factory=Field)   # 持有投资策略名单(品质定序挂建模批;开局初始值=[]未持卡)
    unlocked_experts: Field[tuple[str, ...]] = field(default_factory=Field)  # 本局已解锁入池专家顾问规范名(economy.md §1:专家初始不参与普通商店招募,经投资环境/投资策略/专家邀请函等通道解锁后本局加入商店;池派生消费 = cw_pool 按名并入 EXPERT_COPIES_ASSUMED 副本)。开局初始值=()未解锁;只增不减(现役解锁通道无回收语义)。写入端 = 获得链 advisor 道(cw_gain_chain.on_env_gained/on_strategy_gained)+ 装备通道(on_equipment_gained 分身墨镜族)+ 条件形态触发判据(cw_gain_chain.expert_conditional_trigger 三渠道);成员闭集闸 = cw_chars.assert_expert_names。条件形态条目(现役首例 = 特邀专家:银狼)的写入时点 = 触发事件(首次获得银狼LV.999,含环境获得时点在场判定插入位置),非环境获得时点的即时名单
    # [索引定义] pending_item_grants = 已登记、未到点发放的定时道具队列(环境
    # 定时发放通道,正本 = kernel/cw_gain_chain.py::discharge_due_item_grants)。entry 形 =
    # {'env': 登记来源环境名, 'plane': 位面(1 基), 'round_num': 位面内轮
    # (1 基,与 node 域 plane/round_num 同坐标系), 'item': 道具名};
    # plane/round_num = 入队期从登记节点键 '位-轮' 解析好的目标节点,取值时机 =
    # 入队期快照(解析失败形态由登记表 import 校验拒收,状态容器内恒合法)。
    # 写端声明:唯一逻辑写端 = 获得链(on_env_gained 登记入队 /
    # discharge_due_item_grants 到点消费回写),无观察写端——队列是卡文推算
    # 知识,游戏 UI 无「待发放列表」可读;实机局不消费(队列登记后保持原样,
    # 备战真值归观察覆盖)。开局初始值 = [](A 类)。
    pending_item_grants: Field[list[dict]] = field(default_factory=Field)
    # [索引定义] pending_item_opens = 已获得、待倒计时归零开盒的战利品区
    # 倒计时件队列(状态副本发放域延迟开盒通道〔环境 ∪ 策略〕,环境首例 =
    # 命运礼物、策略首例 = 偶像经济火花礼盒;设计正本 =
    # kernel/cw_gain_chain.py 倒计时开盒通道)。元素 = (item 件名,
    # unlock NodePos 解锁位);unlock 坐标系 = NodePos(位面,轮次)字典序、
    # 1 基(cw_node_schedule.NodePos 同式);取值时机 = 卡获得刻写(获得
    # 刻生效序位沿日程表步进 open_delay_nodes 步,deploy_lock 锁分支同式,步进按
    # 当时日程定格);到期判定 = 当前生效序位 ≥ 解锁位(字典序,到了及
    # 以后都算,错过不悬空),命中即弹除(discharge_due_item_opens 原语)。
    # 写入端 = 唯一逻辑写端 = on_env_gained(环境道)/ on_strategy_gained
    # (策略道)登记入队 / discharge_due_item_opens 到点弹除 / 完胜回退
    # 分支(check_env_item_open_perfect)解锁位回退;无观察写端(队列 =
    # 卡文推算知识;战利品区板件显示另建观察域 giftbox_sight——旁路读数
    # 留证,本队列三写端与语义不受其影响,写入端申报见
    # cw_projection_audit.py 同名行);实机局不接开盒原语
    #(不对称申报,pending_item_grants 同款;完胜回退分支实机和模拟器两边跑)。开局
    # 种子初值 = ()(A 类)。
    pending_item_opens: Field[tuple[tuple[str, tuple[int, int]], ...]] = field(
        default_factory=Field)
    # [索引定义] pending_strategy_offers = 已登记、未到点呈现的策略延时
    # offer 队列(策略卡「N个节点后一次定品质不可刷新三选一」通道,
    # 黄金期货首例)。元素 = (strategy 触发卡规范名, remaining 剩余节拍,
    # 自然数计数非索引):递减挂 kernel 节点边界 tick(_tick_effect_boundary_
    # impl 内并列新条目,与效果账本 advance_node 同一 advanced 位闸——
    # 同节点重放零递减);到点判定 = remaining <= 0(到了及以后都算,
    # 错过不悬空)。写入端 = 唯一逻辑写端 = 获得链登记分支入队(queue_
    # delayed_invest_offer)/ 节点边界 tick 递减 / sim 呈现条目弹除回写,
    # 无观察写端——队列 = 卡文推算知识,游戏 UI 无「待呈现列表」可读;
    # 实机局不接呈现条目(不对称申报,pending_item_grants 同款:队列登记
    # 后恒悬置,实机 offer 由游戏自己呈现,屏幕驱动天然覆盖,零停机
    # 风险)。开局初始值 = ()(A 类)。
    pending_strategy_offers: Field[tuple[tuple[str, int], ...]] = field(
        default_factory=Field)
    # [索引定义] pending_strategy_grants = 已登记、未到点的策略延时发放
    # 队列(策略卡「N个节点后获得发放物」通道,人才激励首例;与
    # pending_strategy_offers 并列独立域——offer 族到点产出 = 选卡屏
    # 事件,本族到点产出 = 状态副本发放写入,消费原语不同不合并)。元素 =
    # (strategy 触发卡规范名, remaining 剩余节拍,自然数计数非索引):
    # 递减挂 kernel 节点边界 tick(_tick_effect_boundary_impl 内并列
    # 新条目,与效果账本 advance_node 同一 advanced 位闸——同节点重放
    # 零递减);到点判定 = remaining <= 0(到了及以后都算,错过不悬空)。
    # 写入端 = 唯一逻辑写端 = 获得链登记分支入队(queue_delayed_strategy_
    # grant)/ 节点边界 tick 递减 / sim 发放条目弹除回写,无观察写端——
    # 队列 = 卡文推算知识,游戏 UI 无「待发放列表」可读;实机局不接
    # 发放条目(不对称申报,pending_strategy_offers 同款:队列登记后随
    # tick 递减至 0 悬置,实机发放由游戏自己执行,装备入栏 = equips
    # 观察首见,零停机风险)。开局初始值 = ()(A 类)。
    pending_strategy_grants: Field[tuple[tuple[str, int], ...]] = field(
        default_factory=Field)
    # [索引定义] pending_kechuan_leaves = 佩佩客串离场倒计时队列(策略卡
    # 周期离场通道,佩佩客串 id 331001 首例;登记表单一源 =
    # cw_investments.STRATEGY_KECHUAN_LEAVE_GRANTS)。元素 = (单位 uid,
    # remaining 剩余节拍自然数):uid = 发放刻发号实例号(env_grant_uid_seq
    # 计数器,具名角色工厂发放刻同口——个体身份键,合成产物承继后仍可
    # 命中),remaining 语义与 pending_strategy_grants 同构(递减挂节点
    # 边界 tick advanced 闸,到点判定 = remaining <= 0)。计数口径 =
    # 后继 N(拿卡节点不计入:登记发生在拿卡节点窗内,首个递减 = 拿卡后
    # 第 1 个节点推进边界,remaining==0 于第 N 后继节点边界达成,窗收尾
    # 弹除执行)。写入端 = 唯一逻辑写端 = 发放刻入队(cw_gain_effects
    # 具名角色工厂)/ 节点边界 tick 递减 / sim 窗收尾弹除回写,无观察
    # 写端——队列 = 卡文推算知识,游戏 UI 无「待离场列表」可读;实机局
    # 不接弹除条目(不对称申报:实机离场由游戏自己执行,后台空间变化 =
    # bench 观察覆盖吸收,零停机风险)。开局初始值 = ()(A 类)。
    pending_kechuan_leaves: Field[tuple[tuple[int, int], ...]] = field(
        default_factory=Field)
    # [索引定义] strategy_conditional_done = 已完成发放的策略卡条件条目
    # 键集合(策略卡条件发放通道,规模效应 id 101301 首例)。元素 =
    # 规范卡名或复合键:卡名形 = 条件发放/到级条目注册表键同源(单一源 =
    # cw_investments.STRATEGY_CONDITIONAL_GRANTS 等家族表);复合键 =
    # ``first_buy_xp#<费用>`` 形(首购经验条目费用粒度一次性标志位,一卡五费用桶各
    # 一发——纯卡名键会让同卡第二费用桶被误短路,孪生素数 id 200201
    # 首例,对「元素 = 规范卡名」条款的显式扩展);写入时机 = 各检查实现
    # 发放/发放决定成立后单点追加。写端 = cw_gain_chain.check_strategy_
    # conditional_grants(tick 位;拒落域不落一次性标志位——池现值维持达标时后续
    # tick 重试自愈,placed 才封账)+ sim 到级金条目接入调用段(advance 双点 +
    # _skip_battle 记账段镜像共三点)+ check_strategy_level_equip_grants
    # + check_strategy_take_all_supply(选卡事件消耗)
    # + check_strategy_first_buy_xp_grants(买牌上报尾段,先落一次性标志位后状态副本写
    # at-most-once)+ 策略卡购买翻星消耗一次性标志位(check_strategy_buy_star_flip
    # 挂买牌上报 applied 后尾段,纯卡名键)+ 策略卡节点序列改写一次性标志位
    #(sim 节点窗开插入位置,纯卡名键,evidence 'node_seq:strategy',条件
    # 全过才一次性标志位)+ check_strategy_boss_completion_grants(结算位链尾,
    # 首领完成固定集一次性标志位,「下个首领」恰一次)+ check_strategy_equip_expiry
    #(节点窗收尾,装备到期消失一次性标志位,fired 非空即封)+ check_strategy_boss_
    # clear_gold(结算位链尾,首领通关价值金一次性标志位,「下一个首领」恰一次,
    # evidence sim:engine:strategy:boss_clear_value:p<r>)
    # + check_strategy_perfect_rescue(结算位 settle_confirm 分支,完胜判定
    # 改写配额一次性标志位,计数形键 perfect_rescue#<卡名>#<已耗序>,前缀计数 <
    # 配额放行——布尔形会配额>1 部分耗尽误判耗尽,全都要族同禁)——
    # 写端清单单一源 = cw_projection_audit 审计行;
    # 消费 = 各检查实现跳过判定 + 快照恢复。取值时机 = 恒稳(局内单调追加,
    # 无删除;「首次」语义——卖出/合成使同名计数回落不回滚已发放,
    # 递减/重置不存在)。恢复局随快照存续 = 中断恢复对局不重发(rebuild
    # tuple 化登记,env_grants_done 先例)。开局初始值 = ()(A 类)。
    strategy_conditional_done: Field[tuple[str, ...]] = field(
        default_factory=Field)
    # [索引定义] strategy_char_grant_bindings = 绑定型随机角色授予的名字
    # 绑定域(获得效果体采样条目伴生,价值投资·金首例:「获得1个随机的
    # 2星1费角色。每次进入新节点时,获得1星的该角色,补给后额外获得2个」
    # ——「该角色」= 名字身份绑定,出售/再合成原单位不影响复制发放,
    # desc 无「在场」条件)。键 = 注册表卡规范名,值 = 获得时点采样掷得
    # 的绑定角色规范名;缺键 = 未绑定。写端声明:唯一逻辑写端 = 获得效果
    # 体采样后 sim 门控写(cw_gain_effects._make_bound_char_grant_effect
    # ——绑定即状态副本真值才可落账),无观察写端——绑定是掷骰结果非画面
    # 可读面;live 局零写(掷骰是猜测,假绑定静默存续不可接受——本域
    # 为复制发放实现唯一发放判据且无观察纠偏通道),复制发放实现
    # (cw_gain_chain.check_strategy_node_char_grants)live 结构性零触发
    # 域恒空 = live 正常态。与 strategy_conditional_done 分域:本域为
    # 持续型值(逐节点发放判据,局内存续),非「首次」布尔一次性标志位。开局种子
    # 基础 = {}(A 类,同 pending_item_grants 种子族先例);双持姊妹卡
    # 各键并存,零判重闸(持卡按名去重,键天然唯一)。
    strategy_char_grant_bindings: Field[dict[str, str]] = field(
        default_factory=Field)
    # [索引定义] strategy_gold_next_nodes_left = 分期金剩余发放条数状态容器
    # (策略卡「现在及接下来 count 次进入新节点时,每次获得 amount 金」
    # 的递减状态,长期主义 id 201301 首例;「现在」条目拿卡当场金无状态副本
    # 写端 = T-112 族级待办维持不建,本域只承载「接下来」段的计数)。
    # 键 = 注册表卡规范名,值 = 该卡剩余发金条目数自然数;每卡独立条目
    # 非聚合槽(双持姊妹卡各键并存各窗各付各额,零判重闸,同
    # strategy_char_grant_bindings 形;聚合 payload amount 求和/count
    # 取 max = 策略侧估值口径,对分期双持 = 畸形,禁作状态副本支付源);
    # 缺键 = 未持该卡/未初始化,耗尽条目留置 0 不清除。写端声明:唯一
    # 逻辑写端两处 = sim 拿卡落地拍初始化(cw_sim_backend.
    # _on_invest_picked 分期金初始化条目,值 = 注册值 gold_next_nodes_
    # count 直接赋值——同卡重拿 = excluded_invest 排除闸下不可达,
    # 直接赋值即重置语义,防御性默认)与节点窗收入段递减(cw_sim_
    # backend._begin_node_window 分期金条目,发金与递减同拍),均 sim
    # 门控写,live 零写——live 分期发放由游戏自算自显,金整字段观察
    # 覆盖收尾(hp 字段同款结构;金有真读)。无观察写端(剩余
    # 条数 = 卡文推算知识,游戏 UI 无「剩余期数」读面)。计数语义:
    # 「counter 单调从 0 起,节点入口 +1,到 3 耗尽」的向上计数口径与
    # 本状态容器的向下递减两态等价(剩余 = count − 已进节点数)。取值
    # 时机 = sim 状态副本执行期现值,跨节点存续随快照。开局初始值 =
    # {}(A 类,同 strategy_char_grant_bindings 种子族先例)。
    strategy_gold_next_nodes_left: Field[dict[str, int]] = field(
        default_factory=Field)
    # [索引定义] strategy_bond_battle_armed = 策略卡羁绊条件战后发放的
    # 武装标记(触发-发放两拍制状态载体;不要小看我们的羁绊 id 200901
    # 首例:「激活8个羁绊并完成一场战斗后,进入节点时获得5个随机星徽」
    # ——desc「进入节点时获得」= 发放时点在下一节点窗开,结算拍只评估
    # 条件不发放)。三态语义:None = 未观察(开局/未武装同义)/True =
    # 武装(条件达成的战斗已结算,待下一节点窗交付)/False = 已消费
    # (窗拍交付完成)。写入端 = 唯一逻辑写端两处 = 结算拍武装
    # (cw_gain_chain.check_strategy_bond_battle_grants,True)与节点窗
    # 拍消费(cw_gain_chain.discharge_strategy_bond_battle_grants,
    # False),无观察写端——条件评估真值(板面激活数)sim 状态副本内部判定,
    # live 无独立观察通道(装备入栏 = equips 观察覆盖,不对称申报同族
    # 先例);取值时机 = sim 状态副本执行期现值(结算拍置 True → 下一窗拍
    # 消费置 False,局内两态交替恒稳,跨节点存续随快照)。None 系设计
    # 语义:discharge 侧「非 True 短路」判据下未观察与未武装同义,
    # 开局不种种子初值(node_seq_by_plane 同款 B/C 类不种规);bool
    # 保型直通免 rebuild 登记(env_grant_uid_seq 先例)。单成员表形态:
    # 武装态现役单 bool(表 = STRATEGY_BOND_BATTLE_GRANTS 单行),第二
    # 张同族卡入表双持时须改 per-card 武装态(触发函数扩卡前瞻申报)。
    # 开局初始值 = None(不种,A/B 判据 B 类——None 即设计语义)。
    strategy_bond_battle_armed: Field[bool | None] = field(
        default_factory=Field)
    # [索引定义] strategy_bond_tier_fired = 策略卡羁绊档位条件发放已发
    # 档位一次性标志位(逐档「首次」簿记;梦境大舞台 id 252301 首例:「盛会之星
    # 羁绊激活时,战斗中首次激活3/7/10个不同的非独立羁绊后,获得【盛会
    # 之星星徽】」——3/7/10 各档首达各发一件,元素 = '<卡名>#<档位>'
    # 复合键,first_buy_xp#<费用> 费用粒度一次性标志位同款复合键形)。[坐标系]
    # 元素两段:卡名段 = 条件发放注册表键同源(单一源 =
    # cw_investments.STRATEGY_BOND_TIER_GRANTS);档位段 = 该卡注册行
    # tiers 成员(升序登记,追加分档位升序 = 发放语序)。[取值时机] =
    # 恒稳(局内单调追加无删除,降档再回不弹 = 降档不回滚已发放,祈愿
    # 首达档簿记先例;恢复局随快照存续 = 中断恢复不重发)。[写入端] =
    # 唯一逻辑写端 = cw_gain_chain.check_strategy_bond_tier_grants
    #(发放落位刻逐档追加,拒落域不落一次性标志位重试自愈),无观察写端——条件评估
    # 真值(板面激活数)sim 状态副本内部判定 live 无独立观察通道(星徽入栏
    # = equips 观察覆盖,不对称申报同族先例)。消费 = 检查实现跳过判定 +
    # 快照恢复(tuple-str 重建,env_grants_done 先例)。开局初始值 =
    # ()(A 类,同 strategy_conditional_done 种子族先例)。
    strategy_bond_tier_fired: Field[tuple[str, ...]] = field(
        default_factory=Field)
    # [索引定义] strategy_grants_done = 策略卡条件发放条目已发标记(「首次」
    # 簿记;迷之旅人 id 253601 首例:「激活4【巡海游侠】时…获得…2星【黄泉】
    # (携【星间旅人星徽】)/进入下一个奖励节点时，获得【波提欧】」——两条效果条目
    # 各自落一次性标志位,元素 = '<卡名>#<条目键>' 复合键,strategy_bond_tier_fired 逐档
    # 一次性标志位同款复合键形)。[坐标系] 元素两段:卡名段 = 条件发放注册表键同源
    # (单一源 = cw_investments.STRATEGY_FACTION_COUNT_GRANTS /
    # STRATEGY_REWARD_NODE_GRANTS / STRATEGY_REWARD_ORE_GRANTS /
    # STRATEGY_PLANE_BOSS_GRANTS);条目键段 = 触发函数模块常量封闭集
    # ('faction_count'/'next_reward_node'/'reward_ore'/'p2_boss',随表扩展
    # 新条目新常量)。[取值时机]
    # = 恒稳(局内单调追加无删除——卖出/换阵使羁绊计数回落不回滚已发放;
    # 恢复局随快照存续 = 中断恢复不重发)。[写入端] = 逻辑写端 =
    # cw_gain_chain 各条件触发函数(check_strategy_gift_grants /
    # check_strategy_reward_ore_grants / check_strategy_plane_boss_grants,
    # 发放刻逐条目追加),无观察写端——条件评估真值(各触发函数谓词)sim 状态副本
    # 内部判定 live 无独立观察通道(角色落席/装备入栏 = bench/equips 观察
    # 覆盖,不对称申报同族先例)。消费 = 检查实现跳过判定 + 快照恢复
    # (tuple-str 重建,env_grants_done 先例)。与 strategy_conditional_done
    # 分域:本域键含条目键段(一卡多条效果条目各自落一次性标志位),彼域键 = 纯卡名/费用桶形,
    # 域语义不同不混用。开局初始值 = ()(A 类,同
    # strategy_conditional_done 种子族先例)。
    strategy_grants_done: Field[tuple[str, ...]] = field(
        default_factory=Field)
    # [索引定义] giftbox_sight = 惊喜盒板件 ⏳N 读数(观察域,纯旁路证据;
    # 模型状态副本真值 = pending_item_opens 队列,本域不参与任何行为分支)。
    # 元素 = 最近一次上报帧的可读读数集(每件为 ⏳ 后数字,int);元素序 =
    # 命中坐标 (x,y) 排序(检测内部惯例,非游戏语义序)。取值时机 = 备战
    # 观察 heavy 段现读(与 spheres 写同段,同帧序位一致);写入端 = 唯一
    # 观察写端 = 备战观察挂接入口(沿 report_spheres_observed 单一写径
    # 先例,evidence 进快照 prov)。上报语义(用户裁定 2026-10-19):
    # OCR 读到数字 → 整条上报(一次 write 替换现值,多件全报);读不到
    # (未检出/OCR 失败/检测异常)→ 不上报(零写——本域原值与逻辑态均
    # 保持,无「空读」形态)。逻辑态更新链 = 战斗结算(完胜回退)/节点
    # 推进等模型事件,与观察完全解耦;本域永不纠偏 pending_item_opens,
    # 与队列不一致 = 留证不纠偏(离线校准对账,校准批已定案)。开局种子
    # 基础 = ()(A 类)。
    giftbox_sight: Field[tuple[int, ...]] = field(default_factory=Field)
    shop_refresh_cost: Field[int] = field(default_factory=Field)     # 刷新费,动态(现场 OCR;免费帧不写,None≠0;开局初始值=刷新基价)
    # [字段定义] shop_locked = 整店锁(锁定后节点切换不自动全刷)。取值时机 =
    # 恒稳局级事实;sim 写端 = 恒 False(裁定:动作词表无锁通道,首版恒
    # 解锁,字段先行占位;None 视读 = 未锁)。实机写端待实机补档(锁图标观察)。
    shop_locked: Field[bool] = field(default_factory=Field)
    # [字段定义] diamond_count = 宝钻计数(UI 可见局内货币;补给带钻选项等
    # 通道获取)。取值时机 = 获取事件后累计;None = 未观察。sim 写端 =
    # sim/cw_sim_backend 补给带钻分支;实机写端待实机补档。
    diamond_count: Field[int] = field(default_factory=Field)

    # (商店刷新计数组口径(2026-09-21 Field 化):免费刷新剩余次数升格状态容器
    # 字段 free_refresh_left(声明见下方 §1.4 家族块);付费/全量两计数留
    #  效果账本 ActiveEffectInventory 累计。。)
    prev_node_spent: Field[bool] = field(default_factory=Field)      # 上节点是否花费(存款回报条件输入,观察需求;开局初始值=False 开局无花费)

    # —— 节点屏刷新计数组(渠道② logic_action,写入=仅逻辑)——
    # 写端现状:**全域 = 剩余语义**(用户裁定 2026-09-21:game
    # state 就记录画面可观察的剩余次数——屏上数字即真值,观察写端逐访问
    # 覆盖,刷新后下帧观察直接给新真值,零动作侧记账):观察写端 = 各屏观察
    # report 摄入 OCR 读数(读缺跳写,值留观察覆盖)。
    encounter_refresh_left: Field[int] = field(default_factory=Field)     # 遭遇刷新剩余次数(屏上「剩余次数：N」观察真值,None=未观察;观察写端 = report_screen_encounter_obs 摄入,读缺跳写、逐访问覆盖,无开局种子;sim 无遭遇刷新执行面 = 无 sim 写端;原「已用」计数与 per-visit 位随剩余语义化停用,闸消费与写端全迁本字段)
    supply_refresh_left: Field[int] = field(default_factory=Field)       # 补给刷新剩余次数(屏上「剩余次数：N」观察真值,None=未观察;观察写端 = report_screen_supply_node_obs 摄入,读缺跳写、逐访问覆盖,无开局种子;sim 写端 = cw_sim_backend 补给节点入口初始 left 与刷新递减;原「已用」计数字段随剩余语义化停用,闸消费与写端全迁本字段)
    env_refresh_left: Field[int] = field(default_factory=Field)          # 投资环境刷新剩余次数(屏上「剩余次数：N」观察真值;观察写端 = report_screen_invest_env_obs 摄入,读缺跳写;原 env_refresh_used「已用」字段随剩余语义化改名停用——零写端已登记,改名零消费断链)
    strategy_refresh_left: Field[dict[str, int]] = field(default_factory=Field)  # 投资策略逐卡刷新剩余次数(键 = 注册表规范卡名 normalize_invest_name 归一后——效果注册表 STRATEGY_EFFECTS 以规范名为键〔声明条目申报键 '#后缀' 例外,首例 '全都要·银#supply_delta',约定权威版本 = 该表全都要·银条目注释;本字段键空间恒为规范卡名〕,观察写端 OCR 名经同一归一函数入键,免双坐标系换算;观察写端 = report_screen_invest_strategy_obs 摄入「刷新次数N」读数,读缺键跳写、已观察键覆盖)。原 strategy_refresh_used「已用」随剩余语义化改名停用(其注释自declared「on_outcome 发出型钩子」写端与全仓零写端现状矛盾,改名时一并清除;闸消费口径 = 剩余 ≤0 = 尽;开局初始值={} 无持卡,与键粒度增量写端协同)

    # (商店免费刷新剩余次数 = op-layer §1.4 ``*_refresh_left`` 剩余语义
    #  家族的商店域接入(用户裁定 2026-09-21 Field 化:免费刷新次数是画面
    #  可观察的剩余次数,自效果账本 int 升格状态容器字段——「观察锚定 + 动作
    #  扣减 + 发放登记」三写端同格)。三写端:①观察锚定 = 入口观察漏斗
    #  商店开态段刷新钮三态(免费态读得次数/付费域读得 0/整帧判不出跳写,
    #  obs/cw_observation);②动作扣减 = 刷新上报函数
    #  report_action_refresh_shop_param(未观察 None = 保守按付费不扣减
    #  ——次数是记账面非决策闸);③发放登记 = burst 桥
    #  apply_effect_burst_grant / 节点桥
    #  grant_effect_node_refresh_balance / 合成事件条目
    #  apply_on_merge_refresh_grant(宿主 = cw_effect_inventory,穿戴
    #  applied 出口;None 基 = 0 起算,开局无免费次数 = 机制真值)。失配
    #  对账 = Field 机制白送(observe 覆盖 logic 失配走既有
    #  cw_mismatch_policy 失配告警,零手写台账)。)
    free_refresh_left: Field[int] = field(default_factory=Field)         # 商店免费刷新剩余次数(屏上「免费刷新 N」观察真值,None=未观察保守按付费)

    # —— 轮内新鲜度账(「本轮已买」半边;渠道② logic_action,写入=仅逻辑)——
    # [索引定义] 值形状 = {'phase': (plane, round_num) | None,
    # 'names': list[str]}:names = 动作发出点买入时逐名写入的轮内新鲜买入名集
    # (dict 内集合已按状态容器 JSON 序列化安全形存 list,record_fresh_buy 内部
    # 转形,读端成员判断在个位数量级无性能面);phase 失配 = 跨轮整体作废
    #(读取零销账,无逐名生命周期面);None = 本局未登记。写端 = shop.
    # _emit_buy 全部 CwActionBuyCardParam 动作发出点,经
    # cw_deploy_logic.record_fresh_buy 唯一入口(渠道②动作上报,actor =
    # 'CwDeployLogic');读端 =
    # cw_deploy_logic.fresh_buys_of(换出守卫)+ fresh_buys_sell_face
    #(L1 卖侧标志,fail-closed;写读唯一入口不变)。
    round_fresh_buys: Field[dict | None] = field(default_factory=Field)

    # —— 持久账本组(跨画面保留)——
    # ⚠️ 免战牌不在本组(载体归一,迁移批次二):激活态+剩余次数
    # 权威版本 = effect_inventory.remaining_uses(ActiveEffect.remaining_
    # uses「次数类余量(免战牌×2 等)」,同型躺平/节省工位;批次一骨架的
    # skip_battle_active/remaining 两 Field 已按权威版本归一移除,消费走
    # gs.effects 查询)。
    equips: Field[list[str]] = field(default_factory=Field)          # 装备库存(开局初始值=[] 开局真值;观察写端 = 备战入口 heavy 装配点 + MCP 直调刷新原语 CwEquipInventoryRefresh〔同通道 obs,直调会话专用〕;获得链/动作上报写端清单 = cw_gain_effects/cw_action_report 各效果条目就地申报)
    # [索引定义] occupied_equips:已穿装备位置(装备域姊妹面,纯观察
    # 记录面——决策面零消费)。键坐标系 =
    # 'front:1'/'back:2' 形态字符串(row ∈ front|back,slot = 画面物理槽位
    # 1-based,前排 1-4/后排 1-选档 N,与机械动作参数同域——坐标系权威版本 =
    # cw_prep_actions.PrepObservation.occupied_equips 声明;tuple 键 JSON
    # 序列化不安全故字符串化);值 = 件名列表。取值时机 = 备战 heavy 观察
    # 每入口帧实读覆盖(两态制,以实际观察为准);写入端单一源 = CwScreenPrep 观察
    # 写端(与 equips 同点同环);未观察(None) = 识别域未就绪,无决策面
    # 后果——M7 装备分配容量不读本域,已穿槽位自 deployed 视图 unit.equips
    # 逻辑推导(键坐标系/空槽不入表与本观察面逐位同形,与 kernel 穿戴上限
    # 同基,自旋结构性消灭),本域保留为观察审计载体(observation_only)。
    occupied_equips: Field[dict[str, list[str]]] = field(default_factory=Field)  # 开局初始值={} 开局真值(无穿戴),观察覆盖
    owned_equip_xy: Field[dict[str, list[tuple[int, int]]]] = field(default_factory=Field)
    # [字段定义] owned_equip_xy = 装备库存坐标伴随域:
    # 名 → 格心坐标列表(1080p;同名多条 = 列表多元素)。观察域字段:观察
    # 写入方三处(整表覆盖,实读坐标)= ①备战入口 heavy 观察装配点 +
    # ②sim 后端占位同步(环境快照通道,机械段不消费;先例 = sim 侧对
    # diamond_count/back_layout 的环境快照写通道)+ ③MCP 直调刷新原语
    # CwEquipInventoryRefresh(operations/tools/cw_equip_inventory_refresh.py,
    # 与装配点同一次 read_equips 派生〔共享读函数单一源〕,直调会话专用,
    # 框架决策环禁消费);禁策略/动作逻辑写端
    # ——环内获得件坐标缺席 = 发出面跳过自愈,禁回填猜值(规范 screen-op
    #同款)。⚠️ 与 occupied_equips(审计面,决策零消费)的语义差:本
    # 字段 = 决策消费面(发出面坐标源 + 记账面反查键,消费方 = 穿装与
    # 工具原子两类(工具 = 源键 + equip 目标键)——记账路径总契约 =
    # 动作 op 上报坐标,kernel 按坐标伴随域反查内容记账,名称字段零消费,
    # 契约正文 = action-op.md「记账路径总契约」条款)——陈旧有行为后果
    # (拖错格/错账),新鲜度由策略侧「穿戴/重观察交替」承载(反查时序
    # 不变式:上报反查消费拖前快照,重观察刷新晚于上报;记账后 → 重观察
    # 前的陈旧条目窗口禁消费;同一快照内坐标↔条目一一对应),消费方禁跨
    # 重观察帧复用快照坐标。语义档:None = 观察域未就绪(反查面按 None →
    # 反查不到拒单);{} = 真读到空。不承诺与 gs.equips 名单同序/同长
    # (对齐键 = 名 + 出现序游标消费,同名件可互换配对无语义差)。
    # ⚠️ consumables = 死字段:现役零读端零写端(工具件实住 equips,
    # 工具上报记账载体 = equips 合并写,不入本字段)——字段级修复
    # (停用/修正)待裁,本模块仅不消费。
    consumables: Field[list[str]] = field(default_factory=Field)     # 消耗品库存

    # —— 晶矿(不占席)——
    # 域名 spheres = 晶矿域既定名(本义即晶矿球,非旧名残留;2026-09-20
    # ore 改名收束裁定不覆盖状态容器域名——改名即 schema/遥测断档,零收益)。
    spheres: Field[OreSight] = field(default_factory=Field)      # 开局初始值=空读面(晶矿补给在 1-1 进入时点送达,观察覆盖)
    # —— 晶矿附着奖励与声明通道(正本 =
    #    flow/projection_contract.md §2。附着值不进 OreSight.points——
    #    spheres 本体是画面真值留观察通道,附着值是随机态猜测,混进同域
    #    会让消费门(logic_rand_fields)对它失灵,故独立成域)——
    # [索引定义] ore_rewards 键 'x,y' = 矿身份**最新一次观察**的
    # (int(x), int(y)) 拼接字符串(JSON 安全,先例 = occupied_equips 键
    # 'front:1');身份连续性由挂接入口容差配对轨迹继承判定(键随轨迹
    # 重挂,精确键会被检测抖动换键)。取值时机 = 矿身份首现生成刻,
    # 存续至开成摘除/消失清理;值类型 = OreReward(kernel/cw_ore_reward,
    # 唯一)。写入端 = kernel/cw_ore_channel.report_spheres_observed 单一
    # 写径(rekey/生成/清理三写,全部 write_logic_rand)+ 点击上报摘除
    # (collect_ore,3.2 覆盖)。策略层禁读(随机态域天然落消费门不可信侧)。
    ore_rewards: Field[dict[str, OreReward]] = field(default_factory=Field)
    # [索引定义] ore_declared_pending = 声明待兑现队列(逻辑态):元素 =
    # (env 投资环境规范名, plane 1 基位面号(与 NodeKey.plane 同坐标系),
    # gold 该位面声明金额卡面直读)。取值时机 = 入队电平检查刻追加
    # (check_ore_declared_level),生成刻移除(消费);「已发/未发」不可从
    # ore_rewards 现值推导(键随点击/清理/重挂消失),队列是唯一账。
    # 写入端 = cw_ore_channel(入队/消费/过期),无观察写端(声明是登记
    # 事实非观察投影)。开局初始值 = ()(A 类)。
    ore_declared_pending: Field[tuple[tuple[str, int, int], ...]] = field(
        default_factory=Field)
    # [索引定义] ore_declared_done = 声明已消费标记(逻辑态):元素 =
    # (env, plane)(坐标系同 pending);幂等守卫第二分支——跨备战环重查不
    # 重发(op 每环重建无可失忆,守卫状态住 GameState)。取值时机 = 生成
    # 消费刻与 pending 移除同一逻辑步追加;位面过渡随 pending 同清理。
    # 恢复局随快照存续 = 离线回放不重发声明。开局初始值 = ()(A 类)。
    ore_declared_done: Field[tuple[tuple[str, int], ...]] = field(
        default_factory=Field)

    # [索引定义] env_grants_done = 环境条件发放已发标记(逻辑态):
    # 元素 = (env 投资环境规范名,条件键)。条件键取值清单 =
    # 'first_streak'(本局首次连胜达成)/'refresh_threshold'(刷新次数
    # 阈值触发器)/'interest_threshold'(利息累计阈值触发器,T-27 公司
    # 契约)/'dot_confirm'(持续伤害契约条件分支证实,T-28)/
    # 'battle_co_presence'(同战共现触发器,星核猎手契约,T-30;每环境
    # 至多一个,(env, 本键) 天然唯一)五纯具名键 +
    # 'star_grant#<装备名>'/'boss#<位面>-<轮>'(劳务派遣合同:# 后载荷 =
    # 键值扩展形态,前者为随机星徽授予的绑定键〔分支2 解析唯一源〕、后者为
    # 首领节点周期幂等键)+ 'dot_anchor#<位面>-<轮>'(持续伤害契约键,
    # 纯登记件非门控,节点窗开才写,开局三选一获取形态可缺)/
    # 'dot_battle#<k>'(持续伤害契约 sim 进度键,k 从 1 起 append-only,
    # 证实计数单一源)/ 'ore_open#<阈值>'(战技点契约晶矿开启阈值触发器,
    # T-29:重复型通道每阈值一键,阈值嵌键)/ 'bond_tier_<档位>'(击破
    # 档位触发器,特邀专家:加拉赫 id 142;每档一键,一次性封账降档再回
    # 不重发)——本清单即键形态登记面,新增键形在此登记。
    # 取值时机 = 发放刻追加(check_env_streak_grants /
    # check_env_refresh_grants / check_env_interest_grants /
    # check_env_boss_grants / check_env_dot_grants /
    # check_env_ore_open_grants / check_env_battle_grants /
    # check_env_bond_tier_grants(grant_env_bond_tier 写分支)各自写分支 /
    # on_env_gained 随机装备绑定分支〔placed 守卫下〕与持续伤害契约键分支
    # 〔节点窗开〕),
    # **局内恒存无过期清理**——「本局首次」整局有效,连胜无周期
    # 语义(与晶矿 done 的位面过渡过期清理不同;boss# 键的周期性 = 不同
    # 节点不同键,登记本身仍局内恒存)。幂等守卫:跨结算/跨观察重查不
    # 重发(结算低频天然幂等友好,电平 + done 直写,边沿/op 成员记忆已
    # 否定,取舍见详设「关键取舍」)。写入端 = 逻辑两模块:cw_env_grants
    # 写端族(发放/证实刻追加;streak/refresh/interest/boss/dot/
    # ore_open/battle/bond_tier〔grant_env_bond_tier〕各函数)
    # + cw_gain_chain.on_env_gained(随机装备绑定分支 + 持续伤害契约键分支),
    # 无观察写端(发放登记事实非观察投影;直写先例 = cw_exec_state 金收入分支
    # / cw_effect_inventory 退款分支)。恢复局随快照存续 = 中断恢复对局
    # 不重发。开局初始值 = ()(A 类)。
    env_grants_done: Field[tuple[tuple[str, str], ...]] = field(
        default_factory=Field)

    # [索引定义] env_grant_deploy_locks = 环境发放角色上场锁(逻辑态;
    # **实例粒度**,用户裁定 2026-10-17):元素 = (char_id, uid, 解锁序位)。
    # - char_id = 发放角色规范名(披露/排障可读;守卫匹配不消费,匹配键
    #   = uid);
    # - uid = Unit 实例号(int;仅环境发放链发放刻赋号,发号器 =
    #   env_grant_uid_seq 计数器;商店购入/观察重建/策略预测单位恒 None
    #   → 永不匹配锁记录);
    # - 解锁序位 = NodePos = (位面,轮) 元组(cw_node_schedule.NodePos,1 基,
    #   字典序 = 节点序列全序)。取值时机 = 发放刻计算:发放刻生效序位
    #   (effective_node_pos,settle_confirm 分支内 = 战斗节点 X 的后继
    #   第一节点 X+1)沿节点日程表步进 deploy_lock_nodes 步(K=2 → X+K+1
    #   = X+3;锁 X+1..X+K 共 K 个备战期,第 K+1 节点起可上场)
    #   (sequence_next,修饰域
    #   gs.node_seq_by_plane 现值传入,缺省回退默认表;步进遇 None =
    #   局终方向无后继,停留最后合法值——锁已无消费面)。守卫比对 =
    #   effective_node_pos(gs) < 解锁序位(元组字典序)→ 拒(单一源 =
    #   cw_env_grants.deploy_lock_block_reason,消费 =
    #   deploy_move/swap_deploy 两上报入口)。
    # **无 tick 无主动清理**——到期 = 生效序位 ≥ 解锁序位比对自愈,记录
    # 滞留至局终(上限 ≈ 一次性发放数);卖牌/合成消耗被锁张不清理
    # 锁记录(uid 孤悬永不匹配 = 同款自愈)。写入端 = cw_env_grants
    # (check_env_battle_grants 触发发放 + check_env_deploy_lock_perfect
    # 完胜改写)+ cw_gain_chain(环境获得链赠卡分支)三个登记入口(发放/改写登记
    # 事实非观察投影,env_grants_done 同款)。消费端 =
    # deploy_move/swap_deploy 上报入口锁守卫。恢复局随快照存续(rebuild 表
    # tuple 化登记,env_grants_done 先例;NodePos 元组重建先例 =
    # node_pos 行)。开局初始值 = ()(A 类)。
    env_grant_deploy_locks: Field[tuple[tuple[str, int, tuple[int, int]], ...]] = field(
        default_factory=Field)

    # [索引定义] env_grant_uid_seq = 环境发放实例号发号计数器(逻辑态;
    # 已发号单调上界,发号 = 现值+1 后写回)。写入端 = check_env_battle_grants
    # 发放刻 + cw_gain_chain.on_env_gained 赠卡锁分支发放刻双口。
    # 恢复局随快照存续(int 保型直通免 rebuild 登记——登记制
    # 辖 _json_safe 无类型标形状 dict/list/tuple,int 无漂移;恢复后从存续
    # 值续号,不与恢复的锁记录 uid 撞号)。开局初始值 = 0。
    env_grant_uid_seq: Field[int] = field(default_factory=Field)

    # [索引定义] strategy_hp_loss_accum = 损血档位触发累积器(逻辑态;
    # 保险 id 130501 首例,损血触发族首例——「每损失20点小队生命值」
    # 按当前局全程累计读法,发放刻取模、余数跨战结转,周期型触发器
    # 无 done 一次性标志位;登记表 = cw_investments.STRATEGY_HP_LOSS_GRANTS)。
    # 坐标系 = 当前局全程累计「实际损血」(战斗结算 hp 写值差,保底截断
    # 后真值,非结算 outcome 面值);取值时机 = 战斗结算刻追加、发放刻
    # 取模回写,恒稳跨节点。写入端 = 唯一逻辑写端 =
    # cw_gain_chain.check_strategy_hp_loss_grants(累积/取模两笔 write_
    # logic,sim 结算写入实现单调用点;live 零写观察覆盖)。恢复局随快照存续
    # (int 保型直通免 rebuild 登记,env_grant_uid_seq 同款——_json_safe
    # 对 int 无漂移)。None = 未初始化(直构/测试域;函数侧按 0 防御,
    # 计数通道 value or 0 先例,不伪装已积累)。单成员机制域 int 形——
    # 第二张损血触发卡入表时升级 per-card 键形,随其批裁。开局初始值
    # = 0(A 类;0 = 无累积语义中性)。
    strategy_hp_loss_accum: Field[int] = field(default_factory=Field)

    # [索引定义] forge_privilege_charges_left = 刃锻特权化剩余生效次数
    # (锻冶专家:刃次数账权威版本,卡面「合成进阶装备变为特权装备,该效果
    # 可生效1次;每获得10件任意装备,额外可生效一次」。策略卡次数账
    # GameState 域 in-code 首例:「耗尽后可充能」与免战牌
    # effect_inventory.remaining_uses「用尽即效果离场」契约分野,不骑
    # 效果账本载体)。坐标系 = 本局剩余特权化生效次数自然数;取值时机 =
    # 穿报刃锻特权化支消耗(每变换 1 件 −1)与获得链计数钩子达扩次阈值
    # 充能(+1),局内恒存,恢复局随快照存续(int 保型直通免 rebuild
    # 登记,env_grant_uid_seq 先例)。写入端 = 穿报刃锻支扣减笔
    # (cw_action_report.wear_equip,evidence forge_privilege_consume)+
    # cw_effect_inventory.record_forge_privilege_gain 充能笔(evidence
    # forge_privilege_recharge);无观察写端(次数 = 卡文推算知识,游戏
    # UI 无读面,实机消费归穿报与获得链门序)。开局初始值 = Field 缺省
    # 承载 1(声明即真值,零置位写状态分支——直构与 seed_opening_state 两域
    # 同值,无卡局门序不消费零行为差)。
    forge_privilege_charges_left: Field[int] = field(
        default_factory=lambda: Field(1))
    # [索引定义] forge_privilege_gained_count = 刃锻特权化装备获得计数器
    # (锻冶专家:刃扩次账计数载体,达 cw_effect_inventory
    # .FORGE_PRIVILEGE_GAINS_PER_CHARGE 整倍数触发充能)。坐标系 = 本局
    # 经获得原语 gain_equipment 净新增入栏件数累计;取值时机 = 获得事件
    # 刻 +1(计数写通道随获得写通道——获得为猜测写时计数同语义),局内
    # 恒存随快照存续(int 保型直通免 rebuild 登记)。写入端 = 唯一逻辑
    # 写端 = 获得链原语尾段(cw_effect_inventory
    # .record_forge_privilege_gain,evidence forge_privilege_gain;刃
    # 在场门控 = 计数时点 deployed∪bench 现值判定,离场期获得不计数不
    # 补计;合成产物/变异产物/特权化替换件不经原语天然不计;好运令牌
    # 回执桥 grant_equip_item 直写不经原语 = 漏计差集申报制);无观察
    # 写端(计数过程量)。开局初始值 = Field 缺省承载 0(声明即真值,
    # 零置位写状态分支)。
    forge_privilege_gained_count: Field[int] = field(
        default_factory=lambda: Field(0))

    # [索引定义] node_seq_by_plane = 逐位面节点序列场字段(逻辑态;
    # 节点改写环境建模(统一注册表 = cw_node_schedule.ENV_NODE_REWRITE_
    # RULES;语义 = 本注释与 research/invest_effects.md)):
    # 键 = 位面 1 基(与 NodeKey.plane 同
    # 坐标系,恒只含键 {1,2,3}),值 = 节点类型序
    # (元素 ∈ cw_node_schedule.NODE_KINDS,与 PLANE_NODE_TABLES 同词表)。
    # 取值时机 = 环境注册刻一次性落全量(修饰表或默认表,无半态)+ 策略
    # 卡条件改写刻一局至多一次整表覆盖(窗开触发,纯卡名一次性标志位防重,双写
    # 见下),局内
    # 恒存;**None = 未注册态**(P1 前段),消费方回退默认表(P1 内两制
    # 同值,回退无窗)。写入端 = **双写端**(均逻辑写,无观察写端):
    # ① env 注册刻 = cw_gain_chain.gain_invest_env 尾段
    # (evidence='node_seq:env');② 策略卡触发刻 = sim 节点窗开插入位置
    # (evidence='node_seq:strategy',载体 = cw_sim_backend._enter_node_
    # window,登记表 = cw_investments.STRATEGY_NODE_REWRITE_TRIGGERS,
    # 一局至多一次;两个写端都发生时**后写赢**——先策略改写后选改写
    # 环境 = env 注册值覆盖策略值,双改写叠加零特判)——观察对账面 = 备战帧
    # 节点行动态槽数 CV 读(cw_node_reader)→ live 台账 seq_by_plane
    # (cw_exec_state),台账与本字段可逐位对照,失配留存证据不自动改写。
    # 消费面 = 节点序列正反解/next_screen 推导/观察锚定/round 值域上限
    # (node_round_cap)全部经本字段,坐标系从固定 9 制改按局修饰变长制。
    # 开局初始值 = None(A 类
    # 未注册口径)。恢复局随快照存续 = 修饰局接管坐标系不断。
    node_seq_by_plane: Field[dict[int, tuple[str, ...]] | None] = field(
        default_factory=Field)

    # —— 交互状态 ——
    prep_substate: Field[str] = field(default_factory=Field)     # 分类子态四档(恢复锁定=会话推断档,零现役写入方——锁定承载在对局流程态 Match.locked_resume)
    event_overlay: Field[str | None] = field(default_factory=Field)  # 'none'=确认无浮层;None=没读到(双义禁令)
    # 合成确认浮层(备战画面的子态:把一件装备拖到另一件装备上弹出的确认条)读数。
    # 值分三档,沿用 event_overlay 的双义约定:
    # - dict = 浮层在场 = {'ok_xy': (x, y), 'cancel_xy': (x, y),
    #       'panel_rect': [x1, y1, x2, y2],
    #       'inputs': [{'name', 'conf', 'cx', 'cy'}, …恰 2 项],
    #       'product': {'name', 'conf', 'cx', 'cy'}};
    # - 'none' = 本帧确认无浮层;
    # - None = 未观察(从未读过)。**不以 None 表示「无浮层」**:observe 拒绝 None
    #   (写了也写不进去),且分支判定会把「没读到」误当「有浮层」或反过来。
    # 坐标系 = 1080p 游戏空间、观察帧上的像素:ok_xy / cancel_xy = ✓ / ✕ 按钮
    # 中心(动作 op 的点击坐标);cx / cy = 装备格中心。name = 装备图标模板名,
    # None = 未识别——只是参考读数,流程不依赖它;conf = 模板匹配最高分。
    # 取值时机 = 观察帧现读(obs/cw_synthesis_overlay_obs;备战画面 op 的观察
    # 节点和给 agent 看的读数同源)。判「值是读数结构」一律 isinstance(value, dict)。
    # 写入端 = **只有观察上报一个**(kernel/cw_screen_report/prep.py 的
    # report_screen_prep_obs);动作上报不写该字段——点击后浮层收没收起由下一帧
    # 观察写成读数结构或 'none'(点击没生效时仍是读数结构)。
    # 歧义态(两对及以上)、有按钮候选但配不成对、商店开着的帧上不写该字段,
    # 留着的是上一帧的旧值——运行时读方(处置函数)只认本次访问的识别结果,
    # 不在这些帧上读它。不进 DEFAULT_GS_SCHEMA 域版本表,同 event_overlay 先例。
    synthesis_overlay: Field[dict | str | None] = field(default_factory=Field)

    # —— 备战席溢出(§3.2.20;2026-09-15 实机建档 prep.md 告警/溢出节)——
    # [索引定义] overflow_warning:告警横幅「备战席已满」在场 = 存在未安置
    # 溢出件(角色或占席道具,2026-09-24 用户确认道具同款溢出语义;此刻
    # 出战点击被游戏忽略——launch_dead 三连停机实证;策略消费门 = mandate
    # 溢出门,先卖腾位再出战)。取值时机 = 备战 heavy
    # 观察每入口帧实读覆盖(两态制,以实际观察为准);写入端 = **双写端**(观察
    # heavy 写端 CwScreenPrep 渠道① + 获得链逻辑写端 cw_gain_chain 席满
    # 溢出落位直写 True;第二逻辑写端先例 = CwActionSellBenchParam 溢出
    # 分支)。CwActionSellBenchParam 溢出分支(卖出自上报)落地
    # 后 logic 直写 False(推算消亡,下帧实读覆盖);落地同帧状态容器 bench
    # 回占入位件 + 执行侧 tracked 主账对称吸收(session 在场;
    # 缺吸收 = 守卫播种期双账分叉实机停机)。
    overflow_warning: Field[bool] = field(default_factory=Field)     # 开局初始值=False 无溢出(真值观察覆盖)
    # [索引定义] overflow_card:溢出位(固定停车位,建档 area「区域-溢出角色」,
    # 1080p rect 1352,710-1465,805)上的溢出件身份,两分 = 角色 char_id /
    # 占席道具名(判据 = cw_investments.BENCH_ITEM_NAMES)。'' = 溢出位无卡
    # 或身份未识别(与 overflow_warning 配对解读:True ∧ '' = 有件未识别);
    # 值语义 = CwActionSellBenchParam 溢出分支的入位对象身份(角色星级缺读按 1 兜底,下帧
    # heavy 实读覆盖修正)。写入端 = **双写端**(观察 heavy 写端同上 +
    # 获得链逻辑写端 cw_gain_chain 席满溢出落位直写身份;第二逻辑写端
    # 先例 = 溢出分支);溢出分支落地后
    # logic 直写 ''(入位消费)。
    overflow_card: Field[str] = field(default_factory=Field)     # 开局初始值='' 无溢出(真值观察覆盖)

    # —— 奇兽花园横幅(奇美拉玩法决策面板;obs/cw_chimera_banner_obs 读数)——
    # [索引定义] chimera_garden:左上角奇兽花园横幅的整份读数字典
    # {present, layout, capacity, slots, energy, bar, overflow}(形状单一源 = obs/
    # cw_chimera_banner_obs.merge_chimera_garden 的返回;消费口径 = 备战家族
    # PREP_EXTRAS_DOC['chimera_garden'])。取值时机 = 备战 heavy 观察每入口帧
    # 实读覆盖;横幅不在场的帧报 present=False 的字典(不是 None——横幅在场性
    # 是读数的一部分);写入端 = **观察写端唯一**(observe_prep_screen 直接
    # observe,先例 = overflow_warning;零逻辑写端,招聘动作不在此记账)。
    # 商店开着不读(值 None 不写,保上一帧现值,宁缺勿造);开局不播种
    # (首帧前应为 None)。不进 DEFAULT_GS_SCHEMA 域版本表,同
    # synthesis_overlay / event_overlay 先例(单画面观察读数,不参与跨域对账)。
    chimera_garden: Field[dict | None] = field(default_factory=Field)

    # —— (tracked 第二账簿记宿主已停用删除:
    #     3.1 状态容器合并后主域 bench/deployed 席位视图即唯一账,第二账
    #     无可同步;观察确认语义由 tracked_account_observed 字段独立承载。)——
    # —— overlay 登记簿记宿主(非 Field;契约
    #     C-登记/C-簿记:pending 队列 + 触发簿记,值载体与三访问口
    #     单一源 = kernel/cw_overlay_register.py)——
    screen_changes: ScreenChanges = field(default_factory=ScreenChanges)
    # —— 节点序列探针簿记宿主(非 Field;宿主,
    # 成员与访问纪律见 :class:`NodeBooks` 类注)——
    node_books: NodeBooks = field(default_factory=NodeBooks)
    # (备战黑板帧宿主 prep_obs 已停用:名单/装备/占用/晶矿全部
    #  状态容器域承载,策略器唯读状态容器契约归位,勿复活。)

    # —— 帧触发代次双槽(非 Field 簿记;session
    # prep_frame_class/shop_frame_class 停用迁此,两槽互不相干禁合并——
    # 标注对象分别为「最近一次备战域/商店域状态容器观察写点」)。
    # [值域] 'full' | 'view' | 'none',缺省 'none'。消费协议 = 读后即清
    # 'none'(读协议半部,防同帧重复刷新);写端 = 备战/商店域观察装配点。
    # 非 Field 理由 = 纯过程信号(无以实际观察为准仲裁、无 journal 面秒级生命周期),
    # 状态容器每局新建 = 天然清零。
    frame_class_prep: str = 'none'
    frame_class_shop: str = 'none'
    # —— 锚定标志(非 Field 簿记;工程结构组单列申报)——
    # 本局是否已完成首次成功的备战 heavy 锚定(屏幕真值写回成功)。过程信号
    # 无以实际观察为准仲裁,同 frame_class 先例不入 Field(无 journal 面语义;状态容器
    # 每局新建 = 天然清零,粘性位无复位)。生产唯一置位写点 = kernel
    # reconcile_tracking 写 tracked_account_observed=True 的同点(两标志同一
    # 成功条件,写失败同不置位);测试/直构域专用置标志口 = 直接赋值 True。
    # 读口 = prep_anchored_of(session),缺省 False。
    prep_anchored: bool = False

    # —— 商店随机态重开信号(非 Field 簿记;工程结构组单列申报)——
    # None = 无信号(缺省);非 None = 商店有未处理的随机态新牌面(商业间谍
    # 升级连锁刷新商店并偷取最贵 3 张后,剩余牌面 = 下次开店应呈现的牌面
    # ——重开读真牌面而非重新发牌),值 = 来源代次戳(置位时点的生效节点
    # 序位,:func:`effective_node_pos`;未观察防御形态 =
    # :data:`_SHOP_SIGNAL_GEN_UNOBSERVED`,生产不可达)。代次语义(为什么):
    # 节点推进 = 旧节点商店牌面语义死亡,但节点推进时点源(经 T-432 advance
    # 尾排空置位)的信号恰在进入新节点的同一次 advance 内置位——按「节点号
    # 变化即清」一刀切的边界清扫会把该新源当旧牌面清掉(守恒式
    # spy_deals == reopens 破,seed 20261012 实测,T-432 验收偏差 A);盖戳
    # 后清扫只清真旧源(戳 ≠ 当前生效序位)。值写端唯一 = 升级值变更回调
    # (源 = 任意经验来源升级,经调度器 spy 分支 cw_levelup_callbacks,宿主
    # 挂 _write_logic_frame level 分支尾,经
    # :func:`mark_shop_randomized_pending` 盖戳);代次戳刷新写端唯一 =
    # 模拟器间谍分支执行尾(:func:`refresh_shop_randomized_pending_stamp`,
    # 免战跳过路径置位序位滞后于牌面所属窗,见该函数注);读端 = 备战
    # 第 1 步随机态重开位(entry,
    # 策略只读,经 :func:`shop_randomized_pending_of`);清位 = 重开位
    # 消费后(:func:`clear_shop_randomized_pending`,戳随信号一并归
    # None)+ 节点边界清扫(session_scope.handle_node_boundary,只清过期
    # 代次)。宿主选型 = kernel 可写、策略可读(策略层状态键依赖方向不可
    # 达);非 Field 理由 = 纯过程信号(回调直写、决策读,无
    # 以实际观察为准仲裁、无 journal 面语义),同 frame_class/prep_anchored
    # 先例;状态容器每局新建 = 天然清零。禁用商店状态容器 unknown 形态承载随机态
    # (unknown = 识别失败必携缺陷记录且触发停机闸,语义与守卫均不兼容)。
    shop_randomized_pending: NodePos | None = None

    # —— 升级连锁状态副本声明簿记队列(非 Field 簿记;工程结构组单列申报)——
    # 值 = 商业间谍 spy_shop_refresh 状态副本写入分支声明(WorldDecl)的待消费
    # 队列,由升级值变更回调的 spy 分支写入。写端唯一 = 调度器 spy 分支
    # (cw_levelup_callbacks.on_level_up_change,经
    # :func:`enqueue_levelup_world_decl`),且只在模拟器装配时写入
    #(live 不构造:live 端口未装配 = no-op,杜绝 live 队列陈积被后续
    # 上报误读出的脏声明)。消费点双处、取走即清:①买经验上报尾读头部
    #(kernel/cw_action_report/level_up.py,经
    # cw_levelup_callbacks.take_levelup_world_decl,动作执行点当拍喂入
    # declare_world);②模拟器 advance 尾统一排空段(覆盖节点经验/
    # 窗口分支/选卡/首购等全部非买经验源,逐项直调间谍商店分支)。队列
    # 形态(非单值槽)的结构依据 = 同一推进栈内双跨级(先 kernel tick
    # 环境窗口发放、后模拟器节点经验)各产一笔声明,单值槽覆盖丢笔;
    # 不变式 = 动作间隙队列恒空(每次 advance 尾排空保证动作上报发生时
    # 队列至多含本动作自己刚写入的声明)。非 Field 理由 = 纯过程簿记
    #(回调直写、模拟器读,无观察仲裁语义),同 shop_randomized_pending
    # 先例;状态容器每局新建 = 天然清零。
    pending_levelup_world_decls: list[WorldDecl] = field(default_factory=list)

    # —— 局级节点序列台账(非 Field 簿记,非域字段,工程结构组单列申报)——
    # [索引定义] 值 = :class:`PlaneNodeLedger`(本模块;seq_by_plane 键为
    # 1-based 位面号,序列下标 0-based = 该位面第 i+1 轮,取值时机 = 写入端
    # 整行重读快照,定义详注在类头)。非 Field 理由 = 整行快照语义、逐位
    # 合并写、低频重写,Field 化收益低;
    # 状态容器每局新建 = 天然清零。**访问单一源 = cw_exec_state 三访问函数**
    # (get_node_ledger / ledger_node_type / ledger_update_plane),读写禁
    # 直摸本字段——消费面(画面 op 三写入端 + kernel 判据/遥测读端)零改动
    # 由此闭合。
    plane_node_sequences: PlaneNodeLedger = field(
        default_factory=PlaneNodeLedger)

    # —— 画面附加域(当前画面的 payload,非当前画面=None,例外)——
    shop: Field[ShopPayload | None] = field(default_factory=Field)
    encounter: Field[EncounterPayload | None] = field(default_factory=Field)
    supply: Field[SupplyPayload | None] = field(default_factory=Field)
    # —— 选择族动作化 payload 槽(八新槽,纯增量
    #    零消费——写端接入调用归 3.4/3.5,现役无写无读)——
    invest_strategy_opts: Field[list[str] | None] = field(default_factory=Field)
    invest_env_opts: Field[list[str] | None] = field(default_factory=Field)
    # —— 补给、投资环境、投资策略三屏的选项坐标伴随域 ——
    # [索引定义] 值 = list[tuple[int, int]] | None,下标 = 0 基画面卡位序(左→右),
    # 与各自的名字域(supply.options / invest_env_opts / invest_strategy_opts)同长同序,
    # 动作 op 取第 slot 个(slot 1 基,先减 1);取值时机 = 本帧观察快照。
    # 为什么要进状态:这三屏的候选点击位置没有在画面档里建档,坐标只能随观察上报
    # (画面档里建了档的候选——秘典选卡、武装箱选卡、遭遇、银狼策划——由动作 op 按
    # 画面档换算,不在这一族);模拟局不读画面,恒 None。
    # 写端 = 各屏观察上报函数,与名字域同一次调用一并写(同长同序由写端保证);
    # 读端 = 各屏的动作 op(坐标域为 None = 对局状态没就绪,带原因失败);离屏清场
    # 经 _PAYLOAD_DOMAINS 与名字域同格。
    supply_opts_xy: Field[list[tuple[int, int]] | None] = field(default_factory=Field)
    invest_env_opts_xy: Field[list[tuple[int, int]] | None] = field(default_factory=Field)
    invest_strategy_opts_xy: Field[list[tuple[int, int]] | None] = field(default_factory=Field)
    # —— 奇兽花园选择面板四槽(观察写端唯一 = kernel/cw_screen_report/chimera_select.py;
    #    零逻辑写端;三态 = None(未观察/离屏,离屏清场经 _PAYLOAD_DOMAINS 登记)/ 读缺不写
    #    (候选空 = 不写 opts,决策入口拿到 None = 观察层失约显式报错)/ 已观察整表覆盖)——
    # [索引定义] chimera_opts 元素自带 1 基物理卡位 slot(左→右画面物理序,对应
    #   chimera_opts[slot - 1],与策略器输出、动作词表 param.slot 同一坐标系);
    #   取值时机 = 本帧观察快照;值 = ChimeraOption
    #   (名字原文 + 效果原文 + 点击坐标 xy,坐标单一真相源 = 观察上报)。
    chimera_opts: Field[list[ChimeraOption] | None] = field(default_factory=Field)
    chimera_panel_kind: Field[str | None] = field(default_factory=Field)   # 'recruit' | 'item'
    chimera_refresh_left: Field[int | None] = field(default_factory=Field)  # None = 画面无刷新区
    chimera_selected: Field[bool | None] = field(default_factory=Field)     # 是否已有选中卡
    # —— 梦境交织共舞弹窗三槽(观察写端唯一 = kernel/cw_screen_report/dream_dance.py;
    #    零逻辑写端;三态 = None(未观察/离屏,离屏清场经 _PAYLOAD_DOMAINS 登记)/ 读缺不写
    #    (候选空 = 不写 opts 与 selected_slots,决策入口拿到 None = 观察层失约显式报错;ready 只要
    #    帧到就写)/ 已观察整表覆盖)——
    # [索引定义] dream_dance_opts 元素自带 1 基物理卡位 slot(左→右画面物理序 = 观察顺序,
    #   对应 dream_dance_opts[slot - 1],与策略器输出、动作词表 param.slots 同一坐标系);
    #   取值时机 = 本帧观察快照;值 = DreamDanceOption
    #   (名字原文 + 点击坐标 xy + 选中标记,坐标单一真相源 = 观察上报)。
    #   dream_dance_selected_slots = 带「已选择」标记的候选 1 基槽位集(升序,与 opts 内
    #   selected 项一致,观察层两处同帧同源;选择事实零逻辑写端——下一帧重读标记,不自己攒账)。
    dream_dance_opts: Field[list[DreamDanceOption] | None] = field(default_factory=Field)
    dream_dance_selected_slots: Field[tuple[int, ...] | None] = field(default_factory=Field)
    dream_dance_ready: Field[bool | None] = field(default_factory=Field)    # 确认钮可点(红提示条不在场)
    # —— 机心巧匠改装弹窗三槽(观察写端唯一 = kernel/cw_screen_report/machinist_module.py;
    #    零逻辑写端;三态 = None(未观察/离屏,离屏清场经 _PAYLOAD_DOMAINS 登记)/ 读缺不写
    #    (候选空 = 不写 opts 与 selected_slot,决策入口拿到 None = 观察层失约显式报错;ready 只要
    #    帧到就写)/ 已观察整表覆盖)——
    # [索引定义] machinist_module_opts 元素自带 1 基物理卡位 slot(左→右画面物理序 = 观察顺序,
    #   对应 machinist_module_opts[slot - 1],与策略器输出、动作词表 param.slot、
    #   machinist_module_selected_slot 同一坐标系);取值时机 = 本帧观察快照;
    #   值 = MachinistModuleOption(名字原文 + 效果原文 + 价格角标 + 点击坐标 xy,
    #   坐标单一真相源 = 观察上报)。machinist_module_selected_slot = 已选候选 1 基槽位号
    #   (卡底白描边几何判定;None = 没选或描边漏检,红条在场时以红条为准;
    #   选择事实零逻辑写端——下一帧重读描边,不自己攒账)。
    machinist_module_opts: Field[list[MachinistModuleOption] | None] = field(default_factory=Field)
    machinist_module_selected_slot: Field[int | None] = field(default_factory=Field)
    machinist_module_ready: Field[bool | None] = field(default_factory=Field)  # 确认钮可点(红提示条不在场)
    planner_opts: Field[list[PlannerOption] | None] = field(default_factory=Field)
    star_tome_opts: Field[list[str] | None] = field(default_factory=Field)
    box_card_names: Field[list[str] | None] = field(default_factory=Field)
    # —— 选项坐标伴随域两槽(op-layer.md §1.1 选择坐标观察上报;
    #    骨架先行落定义,写端接入调用随各屏坐标收敛逐批落地)——
    # [索引定义] 两域同构,各伴随同名去 _xy 的名字域(star_tome_opts /
    # box_card_names):
    # 键 = 名字域列表下标 idx(0 起,左→右画面物理序,与策略器输出下标、
    #   动作词表 param.idx 同一坐标系,零换算);
    # 取值时机 = 观察期快照(进访问入口观察帧的识别产物,与名字域同一次
    #   观察同帧同源;动作执行期恒稳,禁执行期现读现算);
    # 值 = tuple[int, int](x, y,1080p 游戏空间;平铺元组 = 遥测 JSON 序列化
    #   安全形);
    # 写入端 = 观察 report 同门(与名字域同一次 report_screen_*_obs 调用、
    #   同一写门一并写,坐标单一真相源 = 观察上报;同序等长由写端构造守卫
    #   保证,读端不做长度调和;接入调用未落地前 = 恒未观察 None);
    # 读端唯一 = 各域动作 op(按 idx 取点执行,缺席/越界 = 守卫断言);
    # 失读/离屏语义与名字域同格(离屏清场经 _PAYLOAD_DOMAINS 已登记);
    # sim 无画面识别不建模,恒 None。
    star_tome_opts_xy: Field[list[tuple[int, int]] | None] = field(default_factory=Field)
    box_card_names_xy: Field[list[tuple[int, int]] | None] = field(default_factory=Field)
    # —— 专家邀请函槽(写端 = 画面 handler 写槽,消费 = flow 零参入口
    #    expert_invite)——
    expert_invite: Field[ExpertInvitePayload | None] = field(default_factory=Field)
    # —— 开拓商店三字段(写端唯一 = 观察上报 kernel/cw_screen_report/train_shop.py;
    #    零逻辑写端:买商品、刷新两个动作 op 上报零写,真值归下一帧观察覆盖——
    #    买完补位是随机的,用确定推算写「待补位」会在下一帧观察制造假失配)——
    # train_shop_balance = 开拓力余额;train_shop_spent = 本局累计消费进度(帕姆王
    # 进度「N/500」的 N)。两个都是跨帧存续的事实,不入 _PAYLOAD_DOMAINS(同 gold);
    # None = 这一局还没读到过,某一帧读不到就不写(沿用旧值)。
    # [索引定义] train_shop_cards = 商品池,定长 4,下标 = 0 基画面物理槽序(左→右),
    # 元素自带 1 基 slot = 画面档「商品卡-N」的 N(动作 op 按它换算点击点);
    # 取值时机 = 本帧观察快照。元素 {slot, kind, card}:kind = content 商品 /
    # refresh「全部刷新」/ unknown 认不出;card = {name, faction, cost, star, trial,
    # item_type} 或 None——与给 agent 看的读数 shop_cards 同形(两面键集对得上)。
    # 不存坐标:四个商品槽是画面档固定矩形,点击点由动作 op 按画面档直算,存坐标
    # 等于开第二坐标源。面板是展示卡形态、或认不出形态时写 None(画面上没有
    # 商品池,经 leave_screen);离屏清场经 _PAYLOAD_DOMAINS 登记。
    train_shop_balance: Field[int | None] = field(default_factory=Field)
    train_shop_cards: Field[list[dict] | None] = field(default_factory=Field)
    train_shop_spent: Field[int | None] = field(default_factory=Field)

    # —— 三新画面观察域(幕后茶歇/茶歇对话/主角光环选择;选择族
    #    *_opts/*_opts_xy 伴随域家族先例,设计 =
    #    迭代 2026-11-20-cw-p0-chain design §2.8)——
    # [索引定义] 各 xy/preview 域与同名去 _xy 的名字域同构同序:
    # 键 = 名字域列表下标 idx(0 基,左→右/行主序 = 画面物理序,零换算)。
    # 取值时机 = 观察期快照(进访问入口观察帧识别产物,名字域与坐标域
    #   同门同帧同序等长——写端构造守卫保证,读端不做长度调和;动作
    #   执行期恒稳,禁执行期现读现算);
    # 值 = tuple[int, int](x, y,1080p 游戏空间;平铺元组 = 遥测 JSON
    #   序列化安全形);
    # 写入端 = 观察 report 同门(report_screen_*_obs 同一次调用一并写,
    #   坐标单一真相源 = 观察上报;op 内零副本,白话禁令裁定);
    # 读端 = 各画面 op 按 idx 零参读(缺席/越界/缺坐标 = 守卫断言
    #   AssertionError 显式报错,禁控制流分支禁回退;aura_select_opts/
    #   adventure_partner_name 现役无消费位 = 策略升级批潜在读端);
    # 三态 = None(未观察,开局初值;sim 无画面识别恒 None)/ 读缺跳写
    #   (report 读到空集或读失败不写,保持 None——「读到空」与「未读到」
    #   同判,不设空列表态)/ 已观察(整表覆盖写,同 visit 重入 = 入口
    #   重建重写);离屏清场经 _PAYLOAD_DOMAINS 登记(route_clearable=True,
    #   三屏均一次性访问瞬态画面)。
    # 幕后茶歇/茶歇对话选项文本随局随机无标准注册表 = 不适用观察
    # 标准化门(沿 star_tome_opts str 先例);aura_select_opts 适用观察
    # 标准化门(光环域注册表 = data/cw_spot_lights.py,转换失败 =
    # 观察失败交外环,标准化门语义住 op4 设计稿)。
    tea_break_opts: Field[list[str] | None] = field(default_factory=Field)
    tea_break_opts_xy: Field[list[tuple[int, int]] | None] = field(default_factory=Field)
    adventure_partner_name: Field[str | None] = field(default_factory=Field)
    adventure_card_opts: Field[list[str] | None] = field(default_factory=Field)
    adventure_card_opts_xy: Field[list[tuple[int, int]] | None] = field(default_factory=Field)
    aura_select_opts: Field[list[str] | None] = field(default_factory=Field)
    # [索引定义] aura_protagonist = 中央主角槽里显示的角色规范名(本轮选定的主角)。
    # 值 = 角色规范名(与 deployed/bench 的 Unit.char_id 同一注册表口径);
    # 取值时机 = 观察期快照(主角光环选择画面每帧现读:拖角色入槽即变、换人即变,
    #   确认前就可读;与 chosen_aura/aura_slot〔确认点击发出后动作上报写〕是两个阶段:
    #   本字段 = 「槽里现在是谁」,那两个 = 「最终定了谁」);
    # 写入端 = 观察上报 report_screen_aura_select_obs(识别单一实现 =
    #   obs/cw_aura_select_obs.read_center_slot);None = 空槽 / 没认出,读缺不写;
    # 离屏清场(_PAYLOAD_DOMAINS 登记):离开主角光环选择画面即清。
    aura_protagonist: Field[str | None] = field(default_factory=Field)
    # [索引定义] aura_selected_slot = 被选中的光环卡位,1 基画面物理序(1 = 左卡;
    # 右卡这一版读不出,读区已建档、阈值没有实证);取值时机 = 观察期快照(主角光环
    #   选择画面每帧现读光束读区),动作 op 点卡前读;
    # 写入端唯一 = 观察上报 report_screen_aura_select_obs,每帧整写(None 也写——
    #   上一帧选中的卡这一帧可能已被换掉);读端 = 选主角光环动作 op(防反选:
    #   目标卡就是已选中那张时不再点卡);
    # 三态 = None(没有卡被选中 / 右卡被选中 / 读区没建档 / 离屏清场)/ 1(左卡被选中);
    # 离屏清场(_PAYLOAD_DOMAINS 登记):离开主角光环选择画面即清。
    aura_selected_slot: Field[int | None] = field(default_factory=Field)

    # —— 主角光环归属标记(备战前排蓝色光标;用户设计裁定:左上角
    #    奇遇/光环角落太小不建档识别,光环在谁头上 = 备战光标观察 +
    #    选择记账双写端取数走状态)——
    # [索引定义] aura_slot:
    # 值 = 前排物理槽号,1 基(坐标系 = DeployedView.front_slots 下标 + 1 =
    #   建档「货币战争-备战.前排-N」同序,布局恒稳零换算);
    # 取值时机 = 观察期快照(备战 heavy 观察帧顺带读);None = 未观察
    #   (开局初值)/失读(读不到不写,沿用旧值纪律同全库);
    # 写入端 = ①观察:CwScreenPrep heavy 观察顺带读(识别单一实现 =
    #   obs/cw_aura_cursor,给 agent 看的读数同源消费);②选主角光环动作上报
    #   kernel/cw_action_report/pick_aura.report_action_pick_aura_param(确认点击
    #   发出后写;光环给后排角色时这一笔不写本字段——后排槽号越本域值域,观察
    #   也读不到后排的持有者);③取消替换的回滚 rollback_pick_aura(替换确认弹窗
    #   点「取消」后按动作 op 回传的旧值写回);
    # 识别域边界(登记后续口):识别面 = 前排四槽头顶带(用户裁定取舍;
    #   主角落后排形态未采样——识别不到保旧值,可能携带跨位面陈值);
    #   接管局真值补采 = 点开左上角奇遇/光环角落详情面板识别(面板形态
    #   候实机探索,登记为后续任务口,本注释即挂账载体);
    # 值域守卫 = 动作上报函数校验 1..前排容量,域外显式报错禁静默;
    # sim 无画面识别不建模,恒 None。
    aura_slot: Field[int | None] = field(default_factory=Field)
    # [索引定义] chosen_aura = 选中的主角光环标准名(aura_select_opts 同一注册表
    # 名单:data/cw_spot_lights.py 标准名,观察标准化门产物)。
    # 取值时机 = 选择落地事件驱动(非逐帧);None = 未选 / 未记(开局初值;
    # sim 无光环选择呈现面恒 None;接管局 / 恢复局恒 None——备战屏无可识别的
    # 光环名,左上角角落不建档系既有用户裁定,不建观察写端)。
    # 写入端 = 选主角光环动作上报 report_action_pick_aura_param(确认点击发出后
    # 写,光环给前排角色时与 aura_slot 同拍;名字由 aura_select_opts 按卡位单一源
    # 提供,上报层零名字转换)+ 取消替换的回滚 rollback_pick_aura(写回旧值);
    # 位面重选覆盖写。光环被其他效果改主 / 重选
    # (替罪羊 / 领猎人 / 意志传承)无写端 = 已知边界,值可能陈旧。
    # 消费面 = 上阵规模占用派生 team_size_used_of(持有者额外占用按光环代价
    # 计,knowledge/cw_aura_facts)+ 出战前规模超限守卫披露行。
    chosen_aura: Field[str | None] = field(default_factory=Field)

    # —— 十事件屏选择结果(事件选择:chosen_* 由选择 handler 单次逻辑写入)——
    # (遭遇例外,遭遇扩围批:chosen_encounter 写端 = 动作侧即时上报
    #  kernel/cw_action_report/pick_encounter.py,发出即写;兑现后清,单次消费。)
    chosen_encounter: Field[tuple[int, str] | None] = field(default_factory=Field)   # (难度档,奖励文本)
    # 遭遇奖励兑现记录(遭遇扩围批;语义账面:最近一次伤害达标兑现的遭遇
    # 所选值,单槽逐遭遇覆盖;写端 = 结算兑现回调 claim_encounter_reward
    # (双证判遭遇 + progress_delta>0 单判),兑现即清 chosen_encounter;
    # 无开局种子 None = 本局未兑现过,局终随状态容器销毁;sim 无遭遇结算回调
    # 面 = 无 sim 写端;遥测 schema 接入调用候批,现役消费 = 状态容器读端 +
    # 审计投影;数值不直写防双源——金币真值 = settle_truth 结算读数、
    # 随机4费 = bench 观察)
    encounter_reward_claimed: Field[tuple[int, str] | None] = field(default_factory=Field)
    chosen_supply: Field[tuple[str, tuple[str, ...]] | None] = field(default_factory=Field)  # (角色,装备名列表;y 序;带钻与否自列表派生)
    # 补给未选列快照(打捞人才库族「每次进入补给阶段后获得上一阶段未选列」
    # 的发源域):最近一次补给阶段选定时刻的未选列 = 终屏列 − 选定列
    # ( SupplyOption 实例序 = 画面物理列序)。None = 无未选定案(未记录/
    # 已消费/兜底点卡轮/兜底读缺轮)。
    # [索引定义] 元素 = SupplyOption(状态容器 supply payload 同型),列表序
    #   = 画面物理列序(左→右)0 基,取值时机 = 执行期快照(选定确认动作
    #   的终屏在屏列,阶段内刷新重掷以选定时刻终屏为准);
    # 写入端 = 补给画面 op 决策体真选分支确认窗(与 chosen_supply 同 sig
    #   同窗,机械执行态限定写——sim 局不种本域,sim 补给 char 面未建模
    #   为同一上游缺口族,未选集发放域 fail-closed);按列身份计数不按
    #   内容去重(重复列形下内容消账有歧义,chosen_supply 不携带列身份);
    # 消费即清 = 双消费端(先到即清):选卡时点 check_strategy_take_all_
    #   supply(全都要·银 R-choice,补给选定上报三 applied 出口前)+ 进入
    #   下一补给阶段时 check_strategy_supply_salvage 发放被掷列后写回 None
    #   (打捞人才库族 R-entry;本卡选卡即清先到 → 打捞条目后到早退零写;
    #   重入幂等:同阶段观察上报多次第 2 次起已清零发);
    # 无观察读端(bot 自有事实面),无开局种子(None 声明缺省即开局真值,
    # B/C 类字段一个不种同规)。
    unchosen_supply: Field[tuple[SupplyOption, ...] | None] = field(default_factory=Field)
    chosen_hack: Field[str | None] = field(default_factory=Field)       # 骇入策划(暂无画面建档)
    chosen_expert: Field[str | None] = field(default_factory=Field)     # 专家邀请函
    chosen_tome: Field[str | None] = field(default_factory=Field)       # 星徽秘典弹窗卡名
    chosen_equip: Field[str | None] = field(default_factory=Field)      # 装备三选一(暂无画面建档)

    # —— 特殊规则演化状态(纯逻辑态:无观察写端;写端 = 动作报告)——
    # 银狼LV.999 当前费用档,值域 {3,4,5};写端 = pick_planner 升费分支 /
    # deploy_move 上阵变费分支(仅此两个动作报告);读口唯一 =
    # cw_economy.effective_cost;未观察(None)= 未触发任何变换,语义档 =
    # 起始 3 费。同名即同档——全场同档,无 per-unit 维度。
    lv999_cost_tier: Field[int] = field(default_factory=Field)

    # 飞光·映月策略赋予型景元当前费用档(卡文「【镜流】2星时,【景元】变为
    # 3费;【镜流】3星时,【景元】变为你认识的5费【景元】」),值域 {1,3,5};
    # 纯逻辑态:无观察写端;写端 = 策略卡效果体拿卡拍初始写 1(同上组
    # 特殊规则演化状态域)+ cw_env_grants.check_env_merge_grants 合并升星
    # 入口升星拍(镜流 2★→3 / 3★→5,只升不降);读口唯一 =
    # cw_economy.effective_cost;未观察(None)= 未拿卡,景元语义档 =
    # 注册表起始 5 费。同名即同档——全场同档(含商店在架卡),无 per-unit
    # 维度。与 lv999_cost_tier 双字段分野:角色互斥(景元 vs 银狼LV.999)、
    # 值域 {1,3,5} vs {3,4,5}、写端族不同(策略卡效果体/合并升星入口 vs
    # 动作报告升费/上阵分支),后继读档点禁误并两字段。
    yingyue_cost_tier: Field[int] = field(default_factory=Field)

    # —— 结算(战斗后真值覆盖的数据源)——
    settlement: Field[Settlement | None] = field(default_factory=Field)
    hp_floor_triggered: Field[bool] = field(default_factory=Field)   # hp 保底触发事件位(纯观察登记,无判据载体)
    # 死亡救援一次性标志位(藏一手;坐标系 = 当前局全程,取值时机 = 救援发放刻
    # 由 kernel take_strategy_death_save 置位,恒稳跨节点;写点唯一 =
    # take_strategy_death_save;None = 未判定(开局不种,gs-opening-seed
    # B 类判据同 hp_floor_triggered 先例:种子 False 会把「未判定」伪装成
    # 「已判定未触发」);消费读端 = take_strategy_death_save 门,None/False
    # 两值均放行、True 拒绝;live 恒 None(一次性标志位 live 零写零消费,
    # 实机和模拟器两边不对称申报:sim 标志位真值/live 标志位盲,live 无
    # 消费读端 = 零行为风险)
    strategy_death_save_used: Field[bool] = field(default_factory=Field)
    # [索引定义] settlement_perfect_rescue = 完胜判定改写瞬时位(策略卡
    # 「视为完美通关」改写面首例,都是这家伙的错!;载荷单一源 =
    # cw_investments.STRATEGY_PERFECT_RESCUE_GRANTS)。坐标系 = 当前场
    # 战斗结算;写频 = 每次 settle_confirm 分支内判定执行各重写一次;
    # 三态:True = 本场救援改写生效(「胜利∧损血∧徽携带∧配额>0」判据
    # 成立,判据机器 = 完胜判定权威版本 combat.md §3 同构读法 A),False =
    # 判定不成立/不判定(真完胜/败局/环不足两行/字段缺/徽不携带/配额尽),
    # None = 本局尚无判定执行(开局不种,gs-opening-seed B 类判据同
    # strategy_death_save_used 先例——种子 False 会把「未判定」伪装成
    # 「已判定不成立」);写点唯一 = kernel check_strategy_perfect_rescue
    # (挂 settle_confirm 分支 check_env_battle_grants 调用邻位,先于两
    # 完胜判据函数——改写先于消费);消费读端 = check_env_deploy_lock_
    # perfect 与 check_env_item_open_perfect 两完胜判据行的 hp 持平判定
    # 旁路(True 时损血局亦判完胜 = 模型与游戏「视为完美通关」对齐,live
    # 主收益;None/False 两值均维持旧判)。live 和模拟器两边写:live 判据输入 = 观察面
    # (结算环 killed/hp_after 结算读链 + deployed unit.equips 备战观察
    # 填充),判定/配额一次性标志位/瞬时位写实机和模拟器两边同链;sim 结构性休眠(部署单位
    # unit.equips 恒空 → 徽携带恒假;双重休眠第二独立理由 = sim 结算帧
    # 胜利不掉血 →「胜利∧损血」分支结构性不可达)→ sim 恒 False,env
    # 检查行为零变化。非持久:不落快照(schema/rebuild 零登记——跨节点
    # 无语义,每次结算重写;恢复局首结算前 None = 旧判同 None 语义)。
    # 零 rng(判定与出售对象选择全确定,无采样面)。
    settlement_perfect_rescue: Field[bool] = field(default_factory=Field)

    # —— 逻辑态派生域与画面上下文域(R1 §3.1.4;gs_schema 域 'derivation')——
    # 写点准入:上下文对与顶栏原文唯一写点 = ①观察汇聚
    # (observe_screen_context,观察层);node_pos 写点 = 两态生命周期
    # (锚定态 observe_node_anchor 直写 observation / 推进态
    # report_node_advance 经 advance_node_effective 写 logic——「禁 observe
    # 直写序键」旧裁决已停用)——
    # 其余渠道写入 = 越格。
    prev_screen: Field[str] = field(default_factory=Field)       # 上一次分派观察的画面标识(开局前 '')
    current_screen: Field[str] = field(default_factory=Field)    # 最近一次分派观察的画面标识(派生规则输入面)
    # [索引定义] top_bar_raw = 备战帧顶栏原始文本(如「备战阶段 1-3」OCR
    # 原文)。**观察层字段**(唯一 observe() 写点 = 观察汇聚,source=
    # observation):只落画面原始读数,禁写派生值(序键走两态生命周期,
    # 原文才是观察层)。原文缺读 = 不写(禁猜);
    # 取值时机 = 备战帧观察期快照。生产透传(读链暴露原文)候漏斗接入调用批。
    top_bar_raw: Field[str] = field(default_factory=Field)
    # [索引定义] node_pos = 节点序位 (位面,轮) 二元素整数元组,1 基
    # (:data:`cw_node_schedule.NodePos`,节点身份唯一表示;字典序 = 序列
    # 全序)。**两态序键**:观察锚定态(source=observation,写端 =
    # observe_node_anchor 直写,「禁 observe 直写序键」旧裁决已推翻)解锁
    # 下一次终结动作上报;推进未确认态(source=logic,写端 =
    # report_node_advance 经 advance_node_effective)等观察锚定翻态。
    # 生效序读口 = :func:`effective_node_pos`(派生计算,非存储字段);
    # None = 未定(开局/恢复局首锚定前,观察态门 value 守卫据此挡首次上报)。
    # 取值时机 = 写入期快照。
    node_pos: Field[tuple[int, int]] = field(default_factory=Field)

    # —— 动作回执域(R2 §3.1.1-4/§3.2.5;gs_schema 域 'receipts')——
    # [索引定义] receipts 值 = 动作执行回执的滚动窗:list 下标 i = 第 i 条
    # 存活回执(窗序 = 写入序,先进先出,容量 = :data:`RECEIPTS_WINDOW_CAP`);
    # 取值时机 = 写入期快照(帧替换,禁就地改窗内条目)。唯一写点 =
    # :func:`note_action_receipt`(渠道② logic_action);受阻行只来自分派
    # 动作 op 之前的守卫(reason 非空受阻码,词表见该函数 docstring)
    # ——exec_events「失败可见性」并入载体。
    receipts: Field[list[dict]] = field(default_factory=Field)

    # —— 局终域(runs 并入载体;gs_schema 域 'match_final')——
    # [索引定义] match_final 值 = :class:`MatchFinal` 终局行载荷(一段一行,
    # 恢复局跨段 = 多行;game 级聚合取段序末行)。取值时机 = 局终判定成立
    # 的当前 swap(单版本原子);None = 本段未收束。唯一写点 =
    # :func:`write_match_final`(渠道③ actor=MatchClose);写前查重即本
    # 字段现读(段内幂等,G12 并入)。
    match_final: Field[MatchFinal | None] = field(default_factory=Field)

    # ---- 持续型效果账本:不走 Field 封装 ----
    # 存储形态 = ActiveEffect 记录列表(现役 cw_effect_inventory 同构)。
    # session 级可变账本,不参与 frozen 帧替换(帧替换管观察/逻辑字段)。
    effects: ActiveEffectInventory = field(default_factory=ActiveEffectInventory)

    # ---- 工程结构(非 Field,关键结构 + 心跳观察者)----
    # 域粒度版本映射(缺域键 = 该域未建模)。
    gs_schema: dict[str, int] = field(
        default_factory=lambda: dict(DEFAULT_GS_SCHEMA))
    # 帧观察完整度标注(full/view/none)——消费即清,不当停更哨兵。
    frame_obs: FrameObsLevel = 'none'
    # 心跳载体:写点序号,只增不减(停更检测哨兵)。
    write_seq: int = 0
    # [索引定义] node_hist_pos = 本 run 已见最大生效节点序位(生效序位 =
    # :func:`effective_node_pos` 读口现值,(位面,轮) 元组键,与效果账本
    # advance_node 同键);派生规则推进去重键 (run_id,生效序位) 的 run 内
    # 载体(设计 v3.1-N2)——同序位恰一次推进,先到分支越 hist 即推进,后到
    # 分支同序零推进。取值时机 = 派生写入期单调推进(元组字典序);None =
    # 本 run 尚无派生推进。写端 = 派生规则。
    node_hist_pos: tuple[int, int] | None = None
    # [索引定义] node_path_diff_pending = 链 diff 两帧确认门的待确认候选
    # (链观察落地批):上一 clean 备战帧相对基线的差异链快照,下一 clean
    # 帧读数与其一致才落 chain_diff 行(单帧翻转不产行);
    # None = 无待确认候选。写端 = :func:`maybe_emit_chain_diff`(备战帧
    # 链写端);离场快照与变异窗豁免路径会清候选。
    node_path_diff_pending: NodeChain | None = None
    # 段级时长基准(局终域 duration_s 自算源):状态容器创建时刻的 monotonic 读数
    #(每局新建 = 天然段起点;恢复局跨段 = 各段各有起点,聚合归判读侧)。
    created_monotonic: float = 0.0
    def __post_init__(self) -> None:
        """构造守卫(任务书件 5):schema_version 正整数 + Field
        冻结不变式断言(帧替换语义的结构前提,破即构造炸错不静默)。
        零装配逻辑(精化令 2026-09-15:装配触发只钉正主单例建立路径
        = :func:`game_state_of` 局状态容器建立点;画面解析草稿状态容器的直构路径
        ——planner/invest_strategy 防御视图/env_economy 导入期探针——结构性
        不可能触发遥测)。"""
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
        """上阵羁绊计数(羁绊名 → 人数),**读时按上阵行现算,不落字段**。

        - 算法单一源 = ``cw_bond_equips._recount_board``;输入 = 前排单位 +
          后排单位的全子表(:func:`deployed_rows_of_view`,后排第 7–9 格在内);
        - 没有写者:本属性没有 setter,也不是数据类字段,写入口按字段名找
          不到它。可算出来的不存储——存一份副本就得有写者去维护;
        - 上阵字段没写过时返回 ``{}``;
        - 取值时机 = 每次读都重算,没有缓存。board 自己没有来源标记,要用它
          做确定决策先查 ``deployed`` 的来源。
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
        """帧替换写点 + 版本 id 分配 + 状态流水行装配(R1 §3.2.2 规则 1:
        单点分配——分配与状态变更同临界区,先变更后落行,同一函数内)。

        - sig = 显式渠道签名(必填;影子期「缺位合成」过渡语义已废,
          行 actor 非空,调用方已过 :func:`_validate_sig` 渠道面校验);
        - note = 可选行注记(权威纠偏记录/battle_done 等结算事实语义)。
        """
        old = getattr(self, name)
        same_value = old.value == new_field.value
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
        """观察事件行(行型 2;**零状态变更**的观察证据)。

        - 同流、**占版本**、内嵌当时 state(v3.1-N1:obs_event 与写入行同流
          同序,「run 段内行序 = 版本序」不变量覆盖全部行型);不触任何
          Field(行行自足,查询不分行型);
        - event 词表 = :data:`OBS_EVENT_EVENTS` 封闭集(arbitrate|miss|popup|chain_diff),
          集外显式炸错;
        - 产生面 = 登记清单(非全量;obs_conflict 汇点并入已接——);
        - sig = 渠道①签名(观察证据属 obs 族;必填,缺位合成路径
          已停用)。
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
        """策略侧版本读口(规则 5:读不写、不占版本)= 已分配的最大
        版本号(write_seq 升格值,心跳哨兵载体语义不变)。"""
        return self.write_seq

    def full_state_snapshot(self) -> dict:
        """写入后完整 state 快照(自足行的行内 state;JSON 安全化 +
        序列化规范化——effects 按 spec id 排序,同态同形)。含 values(非 None
        字段值;另有现算键 ``board`` = 按同一快照里上阵行算出的羁绊计数,
        上阵字段有值时才带)/ prov(非默认来源注记;不含 board,它没有
        来源标记,来源看 ``deployed``)/ effects(就地可变域整窗)/ 工程结构。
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
            # 羁绊计数不是字段,快照里带一份现算值:行行自足(读这一行的人
            # 不用自己重算),读快照的通用口照 values[名字] 取。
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
            # 装备效果进度侧栏快照捕获(接入调用批追加;effects 逐条序列化不含
            # 侧栏,遥测/重放面缺口由本行收束)。键 =
            # 侧栏键 (装备名,装备者) 序列化为「装备名|装备者」串(JSON
            # 安全);空侧栏 = 空 dict,行形状稳定。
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

        - value=None 拒绝(硬边界:失读不是观察值,走 :meth:`carry`
          或画面附加域 :meth:`leave_screen`;字段一旦有过正式值任何失读
          不得清成 None);
        - 覆盖 logic 来源值且失配 → 三分流处置(以实际观察为准;失配 =
          逻辑态被实读证伪 = bug,豁免/抑制/失配告警三分流——
          :func:`_route_logic_mismatch`;失配默认失配告警停机,修推算代码;
          MCP 这条路上只告警不停机,见 :func:`_emit_defect`);
        - 覆盖 logic_rand 来源值且差异 → **预期内**(随机效果落地,非
          bug):只落 ``logic_rand_outcome`` 台账行留存证据(无告警无停机,
          随机模型校准遥测面;sim 证据行由 :func:`_emit_defect` 发出口
          抑制面兜底),覆盖照常 = 随机结果采新;
        - sig = 渠道①签名(必填;缺位合成路径已停用);
        - note = 可选行注记(结算事实等语义,battle_done 并入)。
        """
        if value is None:
            raise ValueError('observe 不接受 None(§2.2:失读走 carry/'
                             'leave_screen,禁清正式值)')
        _validate_sig(sig, ('obs',))
        name = self._field_name(target)
        if target.source == 'logic_rand' and target.value is not None \
                and target.value != value:
            # 逻辑随机态被观察覆盖:差异 = 随机效果落地,预期内非 bug
            # ——不进三分流,只落台账行留存证据(等值 = 零新信息不产行,
            # settle_truth 同纪律;发出口抑制面兜底 sim 证据行)。
            _emit_defect(field_name=name, expected=target.value,
                         actual=value, evidence=evidence, sig=sig,
                         logic_evidence=target.evidence,
                         kind='logic_rand_outcome')
        elif target.source == 'logic' and target.value is not None \
                and target.value != value:
            if self._absorb_slot_reorder(name, target, value,
                                         evidence, sig):
                pass   # 行内纯重排吸收已落台账行,覆盖照常 = 采新
            else:
                _route_logic_mismatch(field_name=name, expected=target.value,
                                      actual=value, observed_evidence=evidence,
                                      logic_evidence=target.evidence, sig=sig)
        self._swap(name, Field(value=value, source='observation',
                               evidence=evidence),
                   sig=sig, note=note)

    def _absorb_slot_reorder(self, field_name: str, target: Field,
                             value: Any, observed_evidence: str | None,
                             sig: ChannelSig) -> bool:
        """行槽位纯重排吸收(失配分支前置;deployed 域专属;吸收束径
        = 详设「观察与吸收」节)。游戏侧会在**子表内自行
        重排**已上阵单位(排序规则游戏私有,非 bot 动作,无逻辑写端)——
        同子表内单元级多重集相同、排列不同 = 读数抖动,是机制性结构差异,
        不是推算 bug。命中条件全列(缺一不可):字段 = deployed;新旧值均
        为 DeployedView;两子表各自单元多重集相等(键 =
        :func:`_rows_unit_key`,槽位不在键内,装备集在键内——穿戴变化
        不算重排)。**换排(跨子表移动)多重集必不等 → 不吸收**,照真
        失配三分流(换排是我们发起的逻辑写,观察侧换排差异 = 推算与实读
        分歧的合法信号)。同口径天然覆盖「容量变化」读数(投资改槽后
        扩容帧:单元多重集不变仅尾空槽增减 = 吸收;容量变更无逻辑写端,
        属游戏侧行为)。命中 → ``deploy_slot_reorder`` 台账行(无告警无
        停机,豁免 ≠ 消失同纪律)后覆盖照常 = 采新(游戏侧排序为画面
        事实),与对账纠漂(tracked 主账采新)两面同向;形状不符(缺员/
        多员/星级差/装备差/换排)返回 False 返回主循环三分流照真失配停,真投影
        bug 不被吞。返回 True = 已吸收(调用方跳过失配分流)。"""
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

    def settle_truth(self, target: Field, value: Any, sig: ChannelSig) -> None:
        """结算屏真值收束(金币专用;无条件以实际观察为准,不走失配三分流)。

        为什么不经 observe():节点收入由游戏侧在结算屏展示前入账,bot 无
        逻辑写端,账本与结算真值的差 = **预期边界收入**而非推算 bug,
        三分流(失配告警停机)不覆盖——经 observe 失配链则每场战斗必停局
        (2026-09-18 全夜停局病态);收入分量(基础奖励/利息/连胜)由
        结算屏「获得金币总览」面板公示,利息分量已随 T-27 公司契约条件
        分支接入读链(obs/cw_settlement_obs 息行面板读数,来源 A 计数刻),
        基础/连胜分量仍为留证对账面不入账。
        收束语义:差值落 ``boundary_income_credited`` 台账行留存证据(金额
        可审计,豁免 ≠ 消失同纪律),覆盖照常 = 真值入账;等值观察零
        新信息不产行。
        边界:仅限结算屏覆盖写端(:func:`apply_settlement_cover`)调用;
        其余画面/字段的失配仍走 observe 三分流照真失配停。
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
        """失读处置①:沿用上次好值,evidence = carried:<来源帧>。
        字段从未读过(处置②机制性 None)→ 保持 None 不写(不换帧不产行
        不占版本,规则 4)。现值来源为 logic_rand(逻辑随机态:开局
        种子初值/采样值)→ 同样不沿用——随机态值不是「上次好值」,失读时
        宁保持未验证态,禁被失读分支换帧洗成可信 carried(假值防线)。
        sig 必填()。"""
        if target.value is None or target.source == 'logic_rand':
            return
        _validate_sig(sig, ('obs',))
        name = self._field_name(target)
        self._swap(name, Field(value=target.value, source='carried',
                               evidence=f'carried:{frame}'),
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
        """逻辑直写(两态制标准写通道):决策动作按游戏规则推算
        的预期效果**直接写入字段**(source=logic),策略器立即可读——
        「在观察态到来之前供决策使用」是逻辑态的全部职能。
        随机效果口径走 :meth:`write_logic_rand`(逻辑随机态,失配预期内),
        确定面仍走本口。落到现值来源为 logic_rand 的字段时本口**升格
        随机态落帧**(污染继承,语义与出处见 :meth:`_write_logic_frame`
        「污染继承」节)——确定面推算建立在未验证采样基座上时,产出仍是
        可能局面,随机态保持到观察收尾。

        - 历史「仅限显式申报豁免写端」的限制随 expect/confirm 两步机制
          废除一并解除:凡逻辑推算写入统一走本口,不再有
          「记待核实预期→核对转正」的第二步;
        - 非免检通道:字段值之后仍受观察覆盖(以实际观察为准),推算与
          实读失配 = 推算代码 bug,缺陷台账留存证据后修推算代码——运行时
          不待办、不对账兜底;
        - produced_by = 产生者标识(op/handler 名,留存证据用);
        - evidence = 可选来源注记(如刷新执行的轮键 refresh_exec@p1-r2);
        - sig = 渠道②③签名(必填;派生规则与流程 hook 系统的 ③ 写入走
          本同一口,family=logic_hook——写入口不感知触发机制,零接口预留;
           legacy 合成已停用);
        - note = 可选行注记(权威纠偏记录等)。
        """
        _validate_sig(sig, ('logic_action', 'logic_hook'))
        self._write_logic_frame(target, value, source='logic',
                                produced_by=produced_by, evidence=evidence,
                                sig=sig, note=note)

    def write_logic_rand(self, target: Field, value: Any, *,
                         produced_by: str, evidence: str | None = None,
                         sig: ChannelSig,
                         note: str = '') -> None:
        """逻辑随机直写(逻辑随机态标准写通道):**效果随机的动作采样链**
        写入字段(source=logic_rand),策略器立即可读。

        值语义 = **一个可能局面的快照**,三形态(不承诺真值):

        - 采样值:上报函数真掷随机后按采样结果走完整确定性链(如晶矿
          掉落角色 → 落位 → 3合1连锁)——实机上采样是猜测,sim 里采样
          即状态副本真值(同一上报函数两副面孔);
        - 未变标记:未抽中类型的域值原样、仅翻来源——实机不知道真奖励
          是哪种,凡可能被本动作随机效果改动的域都要标;
        - 确定外壳:确定部分照算、随机细节兜底的形态。

        与 :meth:`write_logic` 的两条语义分界:

        - 观察覆盖差异 = 随机效果落地,**预期内非 bug**——只落
          ``logic_rand_outcome`` 台账行留存证据(无告警无停机),不进失配
          三分流(差异出 :meth:`observe`);
        - 策略器消费前必须重观察(查询口 = :meth:`logic_rand_fields`;
          消费门先例 = hp 可信位 ``cw_hp_policy.hp_readable`` 只认
          observation/carried,logic_rand 自然落入不可信侧)。

        污染传递:采样链上全部写入标随机态(含终值受随机分支影响的
        联动写,如晶矿摘除);跨动作继承在写入口自动生效
        (:meth:`write_logic` 落到 logic_rand 现值字段时升格随机态,
        见 :meth:`_write_logic_frame`「污染继承」节;上位机经
        :meth:`any_logic_rand` 查询输入域污染作分支判据仍合法,但继承
        不再依赖逐写端接线)。边界:gold 结算屏真值收束
        (:meth:`settle_truth`)不经随机面,logic_rand gold 与结算真值的
        差不落 boundary_income 行。其余契约(produced_by/evidence/sig/
        note、域级跳写)与 write_logic 同一条。
        """
        _validate_sig(sig, ('logic_action', 'logic_hook'))
        self._write_logic_frame(target, value, source='logic_rand',
                                produced_by=produced_by, evidence=evidence,
                                sig=sig, note=note)

    def _write_logic_frame(self, target: Field, value: Any, *,
                           source: FieldSource, produced_by: str,
                           evidence: str | None,
                           sig: ChannelSig, note: str) -> None:
        """逻辑族落帧共用体(write_logic/write_logic_rand 单一实现;
        source 由调用方定,family 校验已在其各自入口完成)。

        - 行域写旧值快照必须在换帧前取(禁就地改);
        - deployed 逻辑写尾挂值域回调级联(契约 C-回调:
          按名分解 diff → 事件/资格集/星级回调;观察写不经本方法 =
          零回调。logic/logic_rand 两通道同经,获得链递归每步语义完整);
        - enemy_affixes 逻辑写尾挂 HP 先验跟随回调(T-45 敌后破坏删除分支,
          单一源 = cw_opening_hp.on_enemy_affixes_logic_write;同款契约:
          观察写零回调,logic/logic_rand 两通道同经——「观察覆盖词缀后
          HP 重算」是被对抗改判否决的形态,勿接回);
        - level 逻辑写尾挂升级连锁回调(契约同款:观察写零回调;
          logic/logic_rand 两通道同经;调度器单一源 =
          cw_levelup_callbacks.on_level_up_change——升级三块连锁对任意
          经验来源的跨级生效,不只买经验动作;观察写经验的连锁归
          settle_xp_observe 结算函数显式调,不经本宿主)。xp 字段分支 =
          预留扩展位:现役零回调(已登记的连锁效果全部是「升级」的后果,
          无「经验增加但不升级也要做事」的效果);后继经验非升级类效果
          登记时再建,形态 = 同分支尾同构回调,零结构改动。

        **污染继承(写入口根)**:确定面写(source=logic)落到现值来源为
        logic_rand 的字段 → 升格 logic_rand 落帧。语义依据 = 采样链下游
        推导值同为可能局面(:meth:`write_logic_rand` 值三形态之「采样值」
        形态天然含确定外壳),随机态保持到观察收尾;不升格则确定性写会把
        基座里的未验证采样洗成确定性账(logic_rand provenance 被覆盖),
        观察修正采样差异时走失配三分流 → 预期内随机落地被判真失配停机
        (run_20261121_152706 实证:晶矿奖励角色采样落位后买牌投影重写
        席位,观察修正时 9 槽席位对 8 槽实读判 observe_vs_logic_mismatch
        停机)。写入口根实现而非各上报函数自判(:meth:`any_logic_rand`
        跨动作判定契约从未接线,委托逐写端申报 = 漏接线即复发),且逐字段
        判定比逐动作粗粒度(「本动作全部产出标随机态」)暴露面更小。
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
            # kernel 反向模块级零 import 契约:回调宿主模块级依赖本模块
            # (ChannelSig),函数内惰性取(on_deployed_logic_write 同款)。
            from sr_od.application.currency_war.kernel.cw_opening_hp import (
                on_enemy_affixes_logic_write,
            )
            on_enemy_affixes_logic_write(self, old_affixes, value,
                                         source=produced_by)
        elif name == 'level':
            # kernel 反向模块级零 import 契约:回调宿主模块级依赖本模块
            # (ChannelSig),函数内惰性取(enemy_affixes 分支同款注释)。
            from sr_od.application.currency_war.kernel.cw_levelup_callbacks import (
                on_level_up_change,
            )
            on_level_up_change(self, old_level, value, produced_by)

    def relay(self, target: Field, value: Any,
              sig: ChannelSig) -> bool:
        """载体中继(**不设专用中继来源类**——中继复用 logic 来源)。

        接管/初始化把会话已知事实补写进**从未写过的字段**:
        - source = logic + evidence = 'session_carrier'(中继是已核实事实
          的搬运,非本帧观察,禁标 observation);
        - **已有正式值的字段一律跳过**(返回 False)——禁把 handler 已写的
          logic 翻成 observation,真写端(write_logic/观察覆盖)优先;
        - **会话侧值已确立闸**(空值=未知态禁中继):字符串非空、
          列表/元组非空才中继——会话载体的默认空值(''/[])是「未知」不是
          「已知事实」,中继空值会把未知固化成正式值(遮蔽帧值、拦截后到
          真值、持卡名单 [] 为假事实);恢复局新 session 的镜像字段停在
          空默认,靠本闸拒写,真值后到时字段仍未写过、可正常落;
        - sig = 渠道③签名(relay 契约 family=logic_hook;必填,
           legacy 合成已停用——)。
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
        """任一名字段现来源为 logic_rand(**跨动作污染查询口**):动作
        上报入口可查「本次要读的输入域中是否有随机态」作分支判据
        (早退/拒单/跳写等);污染的随机态继承本身在写入口自动生效
        (:meth:`_write_logic_frame`「污染继承」节),不依赖本查询接线。
        field_names = 状态容器 Field 字段名子集;
        未登记名字跳过(容错,不炸)。"""
        for n in field_names:
            f = getattr(self, n, None)
            if isinstance(f, Field) and f.source == 'logic_rand':
                return True
        return False

    def observe_screen_context(self, screen_name: str, *,
                               top_raw: str | None = None,
                               sig: ChannelSig | None = None) -> None:
        """画面上下域写入(观察汇聚模块唯一写点,生产接入调用 = read_game_state
        漏斗,随分派观察调用)。

        - 上下文对(渠道①):旧 ``current_screen`` 转 ``prev_screen`` 后写
          新值,成对变更同 group;
        - 顶栏原文观察层:top_raw 非 空 ∧ 干净备战帧 → ``observe(top_bar_raw)``
          落画面**原始读数**(观察层唯一落点);
        - 类型派生·商店分支:商店面板(非专属,「未定型」零直定)→ 查现行链
          (:func:`chain_node_type`)直定,链缺/位越界/未辨 = 零写(禁猜,
          零内建回落)。

        **适用范围**:本口已退出**推进域**(``node_pos``/
        ``node_hist_pos`` 写入与效果推进尾段随四推断分支停用)——节点推进唯一
        落账入口 = :func:`advance_node_effective`(动作上报/观察锚定);
        ``gs.node`` 观察镜像写端保留在漏斗(决策层坐标供给端,与 gold/hp
        同类的观察域写入,零派生零推进)。

        - top_raw = 本帧顶栏原始文本(如「备战阶段 1-3」;观察层落点,缺读
          = None 不写禁猜);
        - 写入无条件(journal 常开,影子闸折叠——;
          行落盘另以 sink 在场/run_id 在场为准,记录被动不分支写路径)。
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
        # —— 类型派生(商店查现行链;链观察落地批)——
        # 商店对任意节点类型都开(非专属)→ 类型查现行链——链在位 = 直定写,
        # 链缺/位越界/未辨 = 零写(禁猜,零内建回落)。目标节点 =
        # 生效序与观察镜像的最新者(店开帧可在推进分支未计数的新节点上,镜像
        # 已由读链写新序键——目标只取 hist 会把类型回写上一节点,
        # run_20260918_074040 第 11 例病理)。
        if screen_name == SCREEN_SHOP_PANEL:
            _shop_target = _shop_panel_type_target(self)
            if _shop_target is not None:
                # 目标即键(键表示唯一;目标反解码半已停用)
                # ——链查询直取目标序位,零坐标换算。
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


# ============================================================ 坐标伴随域反查(记账路径总契约公共口)

def resolve_item_by_xy(gs: GameState, src_cx: int, src_cy: int) -> str | None:
    """坐标伴随域反查装备名((cx,cy) → 名;记账路径总契约适用)。

    消费方 = 穿装(wear_equip)与工具原子(tool_use)两类记账路径——
    反查函数第二消费者出现时从 wear_equip 模块私有上移 kernel 单一源,
    禁各上报文件私留副本。唯一性前提 = 同一快照内坐标↔名一一对应(单格
    单件,观察路径由逐格分类器保证、sim 占位路径由唯一化哨兵保证);反查
    不到(坐标不在表/伴随域未就绪 None) = None → 调用侧拒单零写
    (穿装 wear_item_xy_unresolved / 工具 tool_xy_unresolved 系)→ 跳过
    自愈通道(下帧观察重派)。条目量级 ≤28 格线性遍历,无性能面。"""
    xy_map = gs.owned_equip_xy.value or {}
    for name, cands in xy_map.items():
        if (int(src_cx), int(src_cy)) in [(int(a), int(b)) for a, b in cands]:
            return name
    return None


# ============================================================ 节点类型派生与生效序读口(渠道③)

def _derive_write(gs: GameState, target: Field, value: int | NodeKey, *,
                  actor: str, trigger_screen: str, seq: int,
                  note: str = '') -> None:
    """派生写入(逻辑层统一形态):签名 family=logic_hook、
    actor=规则登记名、screen=关联画面、组 id = 'hook:<登记名>@<seq>'。
    value = 节点键(NodeKey,类型派生经节点域写 node.kind,节点域
    ③格;节点序推进已不走本口——序号前进唯一入口 = advance_node_effective)。"""
    sig = ChannelSig(family='logic_hook', actor=actor, screen=trigger_screen,
                     mode='compute', group_id=f'hook:{actor}@{seq}')
    gs.write_logic(target, value, produced_by=actor, sig=sig, note=note)


def effective_node_pos(gs: GameState) -> NodePos | None:
    """生效序读口(派生计算,非存储字段;判定基准读口,非决策消费切换目标
    ——「node 逻辑态改读派生域」M4 工作项已作废:决策面现读状态容器 gs.node 镜像
    合规,无切换义务,/权威版本消费面申报)
    = max(node_pos 字段现值, node_hist_pos)——单字段双值结构(
    节 2):字段现值 = 最近一次写入(锚定直写 observation / 推进 write_logic
    两态),hist =
    run 内已见最大序位(跃迁去重键 ``(run_id, 生效序位)`` 载体);两者之
    差仅存在于纠偏写序中间态,取 max 即生效语义,None 安全(双空 = 未定);
    max = 元组字典序(= 序列全序,键表示下零序列依赖);消费面恒逻辑层,
    观察层(top_bar_raw)不参与序比较。**消费纪律**:一切序比较/节点判定
    一律经本读口取值——不消费 top_bar_raw 原文,不按 node_pos 来源分叉
    判先后(读取入口取 max 已吸收两态差,消费侧无需再判来源)。"""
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
    (双源全空 = 目标不可知,禁猜零写;max = 元组字典序)。

    为什么不单取 hist:店开帧读链可把镜像写到推进分支尚未计数的新序位
    (备战帧未过,弹窗分支/备战分支都未触发),目标只取 hist 会把类型直定
    回写上一节点——后续备战帧真读新节点与被回写的 logic 值类型失配,
    统一观察对账失配告警照停(run_20260918_074040 未投影族第 11 例病理)。
    取 max = 「当前节点」语义;弹窗分支先推进的形态下 max 仍取推进值,
    行为与旧 hist 单源一致。"""
    poss = [v for v in (effective_node_pos(gs), _obs_node_pos(gs))
            if v is not None]
    return max(poss) if poss else None


def tick_effect_boundary(gs: GameState) -> None:
    """效果推进段(现接入调用位 = :func:`advance_node_effective` 尾段,
    本函数独立可调供直测/sim)。

    - 推进闸:effective None → 整段跳过(「未观察不当真进节点」守卫,禁虚耗
      余期/虚累余额);
    - 账本推进(内置去重兜底同序幂等)→ 到期留存证据 → 刷新/位面开始/
      升级窗口发放(advanced 位闸,grant_effect_node_refresh_balance +
      apply_effect_plane_start_grant[位面 1 号节点] + grant_effect_node_xp)
      → 容量按观察重新确认;
    - 经济参数 = 状态容器直读 active_strategies(空/None → 聚合缺省);
    - 异常边界:吞 Exception 记 warning 不上抛(不毒化派生链)。

    历史:prep_frame 形参(「金结算仅备战帧触发」闸)随
    ``settle_node_boundary_gold`` 生产调用点归零停用,本迭代删除形参。
    """
    try:
        _tick_effect_boundary_impl(gs)
    except Exception as e:   # noqa: BLE001  best-effort 不毒化派生链
        log.warning(f'[cw][effect] 效果推进段失败(不阻塞): {e}')


def _tick_pending_strategy_offers(gs: GameState) -> None:
    """策略延时 offer 倒计时递减(节点边界 tick 内联条目;调用点 =
    _tick_effect_boundary_impl 的 advanced 闸内,与效果账本 advance_node
    同闸——同节点重放零递减,补推跨节点跳进一次 tick 只减 1,效果账本
    同款既有语义):remaining > 0 才递减,0 悬置待呈现不越减为负;
    批内一次 write_logic 回写,队列空/无变化判等跳写(write_logic 无
    同值去重,库内省行惯例 = 调用方早退)。仅逻辑写,无观察写端。"""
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
    """策略延时发放倒计时递减(节点边界 tick 内联条目;调用点 =
    _tick_effect_boundary_impl 的 advanced 闸内,与效果账本 advance_node
    同闸——同节点重放零递减,补推跨节点跳进一次 tick 只减 1,效果账本
    同款既有语义):remaining > 0 才递减,0 悬置待发放不越减为负;
    批内一次 write_logic 回写,队列空/无变化判等跳写(write_logic 无
    同值去重,库内省行惯例 = 调用方早退)。仅逻辑写,无观察写端。"""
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
    """佩佩客串离场倒计时递减(节点边界 tick 内联条目;调用点 =
    _tick_effect_boundary_impl 的 advanced 闸内,与 pending_strategy_grants
    同闸同形——同节点重放零递减,补推跨节点跳进一次 tick 只减 1):
    remaining > 0 才递减,0 悬置待弹除不越减为负;批内一次 write_logic
    回写,队列空/无变化判等跳写(库内省行惯例 = 调用方早退)。仅逻辑写,
    无观察写端。"""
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
    """策略卡条件发放检查实现(节点边界 tick 内联条目;调用点 =
    _tick_effect_boundary_impl 的 advanced 闸内,与效果账本 advance_node
    同闸——同节点重放零重复检查,现役四个检查实现同闸并列、实现间各自幂等)。
    kernel 反向模块级零 import 契约:cw_gain_chain 模块级依赖本模块,
    反向模块级即环——函数内惰性取(gain_character 合并触发分支同款
    先例)。本体(条件判定/发放/落一次性标志位)住 cw_gain_chain.check_strategy_
    conditional_grants,与发放原语内聚。"""
    from sr_od.application.currency_war.kernel.cw_gain_chain import (
        check_strategy_conditional_grants,
    )
    check_strategy_conditional_grants(gs)


def _tick_effect_boundary_impl(gs: GameState) -> None:
    effective = effective_node_pos(gs)
    if effective is None:
        return
    # frame 只进 evidence/效果刷新余额账,语义 = 节点身份标识,随键直拼
    # (「位面-轮」统一标识,用户裁定 2026-10-12;键表示下序位恒合法,
    # 旧「超序列表总长 frame 缺位」分支随越界序位不存在而停用)。
    frame = f'{effective[0]}-{effective[1]}'
    advanced, expired = gs.effects.advance_node(effective)
    for _eff in expired:
        log.warning('[cw!][effect] 效果到期移除:%s(尾款触发面;金面走观察覆盖兜底)',
                    _eff.spec.name)
    if expired:
        # 到期发放条目(策略源 N_NODES 到期面首个消费客户端):金面禁此处直写
        # 防双计的裁定不辖装备——装备无金面双计风险;一次性由构造保证
        # (到期即移除,无重入面不设一次性标志位),body 见 apply_effect_expiry_grants。
        apply_effect_expiry_grants(gs, expired, frame=frame)
    if advanced:
        _tick_pending_strategy_offers(gs)
        grant_effect_node_refresh_balance(gs, frame=frame)
        if effective[1] == 1:
            # 位面 1 号节点 = 位面开始(「第 N 位面开始时」类发放落该位面
            # 1 号节点推进边界,sim _apply_env_plane_start 同窗同判;刷新支
            # = 位面开始桥,XP 支 = sim 窗写入实现双插入位置分工)
            apply_effect_plane_start_grant(gs, plane=effective[0],
                                           frame=frame)
        # 开源节流条件息顶满捕获(存款回报条件输入族第二消费卡):
        # 调用位必须在滚位行之前——捕获读「上节点是否花费」的滚位前真值,
        # 置载体交 sim 节点窗消费;放滚位后会读恒 False 使顶满恒发。
        # kernel 反向模块级零 import 契约 → 函数内惰性取
        # (_tick_strategy_conditional_grants 同款)。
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
#: supply_finish = 补给节点出战完成(2026-10-29 流程模型对齐:补给选完
#: 回备战,出战即完成节点进下一回合,无战斗无结算屏;supply_confirm 已随
#: 「确认即推节点」旧语义废止删除)。
NODE_ADVANCE_TRIGGERS: frozenset[str] = frozenset({'settle_confirm', 'supply_finish'})

#: trigger → journal 行 actor(留存证据归因;现役 _validate_sig 只校 family,actor 为自由归因标识,攻击 R2)。
_NODE_ADVANCE_ACTORS: dict[str, str] = {
    'settle_confirm': 'CwOpSettleConfirm',
    'supply_finish': 'CwActionStartBattleParam',
}

#: node_advance 声明的推进分派类别(正本 = skills/sr-od-dev-currency-war/references/flow/action-op.md §4 声明终值表 #1/#2;
#: 值零新词沿用归并过程名,封闭集单一源 = sim 后端 advance 分派表键集)。
_NODE_ADVANCE_DECL_TRIGGER: str = 'node_advance'

#: 位面切换优先的下一画面(推导规则第三步;档名权威 = screen_info 建档,
#: 与 sim 后端呈现屏同档名)。
_NODE_PLANE_TRANSITION_SCREEN: str = '货币战争-位面过渡'

# (节点类型 → 下一画面档名映射表已删:2026-10-29 流程模型对齐后,节点
#  稳态屏恒备战档(:func:`node_screen_now` 直返),类型化映射失去消费方;
#  sim 侧同型映射 = ``_screen_for_node`` 保留——语义已改为进窗锚定的
#  节点关联屏,非稳态屏。)


def window_stable_screen_now(gs: GameState) -> str:
    """当前生效节点窗的**稳态落点屏**预测(2026-10-29 流程模型对齐)。

    消费方 = 「动作处理完后状态副本落到节点窗稳态」的声明推导(投资策略
    选完等);与 :func:`node_screen_now` 的区别:彼 = 「返回底层」类
    动作(关店/开卡)的落点(恒备战/位面过渡),此 = 含自动弹店与节点
    弹窗形态的**顶层**稳态——reconcile 断言对象 = 顶层屏。

    预测规则(流程模型单一源 =
    ``skills/sr-od-currency-war/references/01-玩法基础.md`` §2.4「每个
    节点都按同一套顺序走」):位面首节点窗起点 = 位面过渡屏(点空白后
    才进窗)→ 弹窗型
    节点(补给/遭遇/BOSS 简报)窗稳态 = 备战底层上的节点弹窗模态(等
    处理)→ battle/reward 回备战即自动弹店(用户口述)稳态 = 开商店,唯 1-1
    例外不弹 = 备战档。恒非空串(降级形态回备战档,同
    :func:`node_screen_now` 口径)。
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


def _node_advance_next_screen(gs: GameState) -> str:
    """node_advance 声明的 ``next_screen`` 推导(详设 world-decl.md §2
    推导规则;构造时点 = 推进落账**后**,``node_pos`` 已是新节点序位)。

    规则序:输入即键(键表示唯一,``total`` 求和与反解两段已停用)→
    序位位面无序列表
    = 局终('';对齐旧 eff 超总长优雅局终,现役表键 P1+P2+P3 全在,
    此臂 = 表外位面防御/OCR 位面误读形态,照常返回主循环,外循环走
    结束链)→ 位面内轮次超序列长 = 局终(modeled 位面内损坏坐标防御)
    → 位面切换优先 → 备战档。推导权威源 = kernel 节点日程真值表
    (:mod:`cw_node_schedule`)+ :func:`effective_node_pos`;**禁读状态容器
    ``gs.node`` 作推导口**——它是观察镜像,写端(观察漏斗/类型派生/
    sim backend)都在本构造点之后,此处读到的恒是旧节点。

    2026-10-29 流程模型对齐:稳态落点段委托
    :func:`window_stable_screen_now`(新节点窗形态预测:弹窗型节点 =
    节点弹窗屏、battle/reward = 商店档、1-1 = 备战、位面首 = 位面
    过渡);本函数保留局终判定臂(表外位面/超长 = '')。旧映射表随
    呈现改造废止,预测推导单一源 = :func:`window_stable_screen_now`。
    """
    pos = effective_node_pos(gs)
    if pos is None:
        return ''   # 不可达(构造点保证 eff 在场;防御性诚实缺省)
    # 序列权威源 = 场字段现值(None = 未注册回退默认表,原行为):位面在表
    # 判定/长度守卫两处同源;禁直查 node_sequence_of 抛错——先判位面在表
    # 性再取长(表外位面 = 优雅局终非停机)。
    seqs = gs.node_seq_by_plane.value
    tables = seqs if seqs is not None else PLANE_NODE_TABLES
    seq = tables.get(pos[0])
    if seq is None:
        return ''
    if pos[1] > len(seq):
        return ''
    return window_stable_screen_now(gs)


def node_screen_now(gs: GameState) -> str:
    """当前生效节点的呈现屏档名(「返回节点屏」类动作声明的
    ``next_screen`` 权威源;推导规则 = :func:`_node_advance_next_screen`
    的位面切换/类型映射两步,输入 = 生效序位现值而非推进落账——
    节点窗内压住的节点屏可能是遭遇/补给/boss 档,历史硬编码备战仅对
    battle/reward 槽成立,改节点序列环境(战争边疆 P3 遭遇槽)使其
    失真,推导单一源收尾)。

    恒非空串:生效序位缺位/表外位面/槽越界(降级形态,正常对局不可达)
    回退备战档(历史口径)——声明面禁空串(空串 = 局终语义,误用会被
    对账判局终漂移)。

    2026-10-29 流程模型对齐:节点弹窗(补给/遭遇/BOSS 简报)都是备战
    底层画面上的模态,「返回节点屏」类动作(关店/选卡/开卡)的稳态落点
    恒备战档——类型化节点屏旧映射(补给/遭遇/简报)随呈现改造废止;
    位面首节点例外保留(窗起点 = 位面过渡屏,非模态)。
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
    """推进生效原语:序位前进的唯一落账入口(candidate =
    (位面,轮) 元组键,比较 = 元组字典序即序列全序)。

    序位前进的任何合法写点(动作上报/观察补推)都必须经本原语——账本
    ``advance_node`` 去重是序位相等判,序位前进不经效果尾段即永久漏该
    节点每节点发放(攻击 F2①)。

    - 去重守卫:candidate <= 生效序位 → 零推进返回 False(同序位幂等);
      生效序位 None = 本 run 首建,任何 candidate 放行(处置表 v=None
      首锚定行);
    - 写 node_pos:**source 由调用方定**——动作上报路径 = logic(推进未
      确认态,观察态门语义的前提);锚定补推路径 = observation(观察采新即
      确认态,否则补推后源态落 logic 会把下一次终结动作误挡一拍)。锚定
      直写不经通用 observe()(R>v 与 logic 现值失配会误入观察覆盖失配
      失配告警三分流;节点域专用口先例 = :meth:`settle_truth`);
    - hist 占位(单调水位,元组字典序)+ 效果推进尾段同临界区。
    返回 True = 实际落账推进。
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
    """终结动作上报推进(动作路径唯一入口)。

    - 观察态门(**双条件**):node_pos value 在场 ∧ source ==
      observation 才放行——只有已被观察确认的节点值可被动作推进,重复
      上报/重试在结构上不可能。**value 守卫不可省(攻击 R1)**:Field 缺省
      source='observation',新状态容器 = (None, 'observation'),只查 source 会在
      开局/恢复局误放行且 candidate 在生效序位 None 时无定义;
    - 门挡 → obs_event arbitrate 留存证据零推进;
    - candidate = :func:`cw_node_schedule.sequence_next`(生效序位,场字段
      现值;终结动作语义:上一节点结束进下一节点,位面切换在后继原语内
      发生)→ 经推进生效原语落账(source=logic,推进未确认态,等观察
      锚定);
    - **终局事件式**(candidate = None:P2 末终局确认,或 live P3 锚定后的
      上报)→ 零写入(无后继序位可写)零效果 tick(无节点进入),返回
      ``applied=True, reason='match_end'`` + 声明
      ``WorldDecl(next_screen='', trigger='node_advance')``——终结动作
      落地事实即 applied(**applied 语义扩展申报**:在库「applied = 实际
      推进落账位」单点扩展为「终结动作落地事实(落地但无后继可写)」,
      applied 契约;终局后重复上报恒
      过观察态门重复发出 match_end,零状态破坏,判读按同 run 同一终局
      事件);
    - sig 缺省 = logic_action 族按 trigger actor 构造;显式传入须同族。

    返回 :class:`LogicOutcome`(``applied`` = 实际推进落账位/终局终结
    事实;构造义务正本 = sim/sim-design.md §6.3 喂入契约):落账出口
    随附 ``world_decl``(trigger = ``node_advance``,``next_screen`` 按
    :func:`_node_advance_next_screen` 推导);门挡/零推进出口 =
    ``applied=False`` 且声明 ``None``(对齐「applied=False 零声明」)。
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
        # 同战共现条件发放(星核猎手契约):黑天鹅直登相邻同口——
        # 触发检查在 advance_node_effective 真推进之后执行(上方 deduped
        # 即 return),重复上报结构性不重查;本分支内 effective_node_pos
        # = 战斗节点的后继第一节点(解锁序位计算基准)。惰性 import:
        # cw_env_grants 模块级 import cw_game_state,反向模块级即环
        # (分支内惰性 import)。返回值仅日志面,无行为分支。
        from sr_od.application.currency_war.kernel.cw_env_grants import (
            check_env_battle_grants,
        )
        check_env_battle_grants(gs, sig)
        # 完胜判定改写检查(策略侧首例,都是这家伙的错!):同分支 check_env_
        # battle_grants 调用邻位——改写先于消费(下方两完胜判据函数 consult
        # 瞬时位 settlement_perfect_rescue,域规格见该字段注释);判定/配额
        # 一次性标志位/瞬时位写实机和模拟器两边同链(判据输入 = 观察面),出售写状态分支 sim 门内 live 零写
        # (游戏自执行出售,部署视图刷新/金读数观察承接)。惰性 import 同款;
        # 返回值仅日志面。
        from sr_od.application.currency_war.kernel.cw_env_grants import (
            check_strategy_perfect_rescue,
        )
        check_strategy_perfect_rescue(gs, sig)
        # 完胜提前检查(英雄登场):同分支 check_env_battle_grants
        # 调用邻位——完胜属战斗域只挂 settle_confirm 成员(统一节点推进
        # 入口,触发封闭集 = NODE_ADVANCE_TRIGGERS);判据消费结算环帧
        # (环写端在宿主结算读点位、先于本 op 派发)。返回值仅日志面。
        from sr_od.application.currency_war.kernel.cw_env_grants import (
            check_env_deploy_lock_perfect,
        )
        check_env_deploy_lock_perfect(gs, sig)
        # 完胜回退检查(命运礼物):同分支 check_env_deploy_lock_
        # perfect 调用邻位——判据同族(结算环帧),改写域 = pending_item_
        # opens(倒计时件队列解锁位回退,纯模型知识修正,实机和模拟器两边跑与开盒
        # 原语 live 不接无矛盾)。惰性 import 同款;返回值仅日志面。
        from sr_od.application.currency_war.kernel.cw_env_grants import (
            check_env_item_open_perfect,
        )
        check_env_item_open_perfect(gs, sig)
    return LogicOutcome(
        applied=True, reason=f'node_pos→{candidate[0]}-{candidate[1]}',
        world_decl=WorldDecl(next_screen=_node_advance_next_screen(gs),
                             trigger=_NODE_ADVANCE_DECL_TRIGGER))


def clear_pending_loss(gs: GameState, *, sig: ChannelSig) -> None:
    """败态待清项消费清账(pending_loss 域专用写口)。

    轮首收入败补支(U04 口径)消费后待清项清回 None——None 写 = 待办
    结构性清空(消费事实)非失读,不经通用 observe/write_logic 的
    None 闸(「禁清正式值」覆盖的是失读形态);域专用直写口先例 =
    节点域 :func:`observe_node_anchor` 的 _swap 直写。消费判据
    (非 supply/reward 节点才消费)归调用方,本口只做清账。"""
    gs._swap('pending_loss',
             Field(value=None, source='logic', evidence='loss:consumed'),
             sig=sig)


def observe_node_anchor(gs: GameState, pos: NodePos, *,
                        trigger_screen: str, actor: str,
                        sig: ChannelSig | None = None) -> str:
    """观察锚定 helper(备战帧顶栏/补给屏节点条两写端共用;
    入参 = (位面,轮) 元组键,调用方零坐标换算义务;旧正解穿参通道
    已停用)。

    **位面在表守卫(前置)**:pos 位面 ∉ 序列表键集(场字段现值,缺省
    默认表)→ 不写任何水位 + obs_event arbitrate 留存证据,返回
    ``out_of_domain_dropped``——读数 = OCR 位面误读形态(如 1↔3),越域
    键写入会毒化单调水位并伪造终局(原先由 kernel 正解抛错承担的
    隐式白名单,键表示下显式化;与 prep 侧 suppress 零写入/supply 侧响亮
    抛错语义等价)。

    处置规则(R = 本帧读数,v = node_pos 现值;比较全元组字典序,跨位面
    形态 (1,10) < (2,1) 自然严格):

    - v = None → **first_anchor**:任何 R 经推进生效原语落账(observation
      确认态;E4 开局建 1/恢复局重建);
    - R > v → **advance**:采新经原语(observation;补推 = 漏上报自愈,
      序位前进同帧拿到效果尾段);
    - R == v → **reanchor**:直写同值(observation;logic 态此分支 = 动作
      推进被观察确认翻锚定态,下一终结动作由此解锁);
    - R < v → **stale_dropped**:倒退免疫,不写 + obs_event arbitrate 留存证据
      (读数误读或幻影推进残余;键表示无累积误差,偏差有界一个观察
      周期)。

    写端不经通用 observe():R>v 与 logic 现值失配会误入观察覆盖失配告警
    三分流;本 helper 直写 Field(source='observation')(节点域专用口,先例
    = :meth:`settle_truth`)。sig 缺省 = obs 族按宿主 op 登记名构造。
    返回处置 token(first_anchor/advance/reanchor/stale_dropped/
    out_of_domain_dropped)。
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
    """类型派生写入(类型派生;经节点域③格写 gs.node):
    专属画面直定该节点类型,NodeKey 由目标序位直建(键表示唯一;
    反解构造已停用)。

    - 倒退免疫(R3 规则三同簇,20260918-reconcile 第 11 例收束):镜像
      现值序位 > 目标序位(元组字典序)= 镜像比派生目标鲜活(读链已在
      店开帧写新节点),直定旧节点会把新节点回写旧键 → 丢弃留存证据不写
      (obs_event arbitrate),类型由镜像源(读链 votes/后继帧)承接;
    - 冲突纪律(G10 同簇):镜像现值已在目标节点且类型不一致 → obs_event
      留存证据(event='arbitrate',禁静默覆盖)+ 最新直定值落位(最新观察 =
      真相);直定证据 = 画面现身识别标志,属观察级事实,sig 走 obs 族
      (note_obs_event 契约),actor = 触发规则登记名保留归因;
    - 已知边界(申报):直定屏重入/缓存滞后形态下目标 = hist,若历史
      推进与屏所属节点错位,倒退免疫丢弃留存证据(不落错键);目标序位 ≥ 镜像
      序位的错位形态类型照落,后续备战帧真读类型经
      观察覆盖核对(以实际观察为准)——真失配才走三分流;
    - 商店面板块不专属 → 零直定(observe_screen_context 商店分支查现行链),
      类型「未定型」零写;查现行链接口 = :func:`chain_node_type`。现役专属
      画面直定写端 = BOSS 简报屏(kernel/cw_screen_report/boss_briefing)
      与商店查链两处,actor = 宿主登记名保留归因。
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


# ============================================================ 现行链查询接口(件 B 设计 v1.1 §3.4 语义预留,R1.2)

@dataclass(frozen=True)
class ChainQuery:
    """现行链单点查询返回值(件 B 设计 v1.1 §3.4 接口语义;R1.2 只落形态,
    查链接入调用归件 B 实施):

    - token = 现行链该位**原值,零内建回落**——None = 「现行链不知道」
      (链缺/位越界/本帧未辨/past 位),语义是不知道,不是「该位不存在」;
      调用方按自身仲裁序兜底(回落序归消费方规则本体);
    - icon_dist = 现行链该格的图标匹配距离(置信参考);本查询口不取这个值,恒 None。
    """

    token: str | None = None
    icon_dist: float | None = None


def chain_node_type(gs: GameState, plane: int, round_num: int) -> ChainQuery:
    """现行链节点类型查询(只读,零读屏零 OCR,查询面 = ``node_path``
    现行链帧事实字段)。

    - 载体 = :class:`NodeChain`(list[str] 旧形
      为 journal 只读历史档,读面不认)——链未写/位面不匹配/位越界/该格
      token None → None(诚实缺位;**零内建回落**禁把基线/台账当兜底);
    - 链在位时位寻址 = seq[i] 第 i+1 轮(round 基 1);位越界/链跨位面错配
      = None。基线/改写位两接口(chain_baseline/chain_rewritten)未实现、
      归后续批,本口不预纳;其设计意图:chain_baseline 基线仅作入口参照、
      禁当真值兜底(基线可能已被改写),chain_rewritten 返回已证伪改写位
      集(位 ∈ 该集 ⇒ 基线值禁用作类型兜底)——基线不入兜底序、两禁令
      均由消费侧执行;
    - 消费方 = 节点域类型派生规则四②「商店查现行链」(商店面板块未定型
      时的类型来源;消费侧执行兜底序与改写位禁令)。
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


#: 仅标签通道 token 集(通道受限差判定:基线通道 icon、现行通道 label 且
#: 现行 token ∈ 本集 = 两写端识别能力集不同,非环境改写)。
_LABEL_ONLY_TOKENS: frozenset[str] = frozenset({'elite', 'megastar', 'invest'})


@dataclass(frozen=True)
class ChainDiff:
    """基线链 vs 现行链的结构差异(数学单一源,实机与 sim 共用)。

    rewrites = 改写位集(双 token 非 None 且不等,且差非通道受限);
    channel_limited = 通道受限差位集(基线 icon、现行 label 且现行 token ∈
    仅标签集——识别能力集差异,非改写);length_changed = 链长差(环境/
    策略增删节点);first_diff_pos = 首个 token 差异位(0 基;无 = None);
    baseline_coverage = 基线 None 洞位集(基线首写帧未辨位,保「基线 =
    入口快照」时间语义)。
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
    """链 diff 触发面:基线在场 ∧ 和现行链是同一个位面 ∧ 差异非空才评估(基线/现行任一缺 =
    diff 通道关闭,诚实缺失不伪造)。

    位面门:基线记的是它落定时那个位面的节点排列,现行链跟着当前位面走;两条链不是同一个位面的
    时候逐格比长度和类型没有意义(位面 1 九格对位面 2 七格,必然「有差异」)→ 不比、清候选。
    触发纪律:备战帧触发须连续两个 clean 帧读数一致才落行(待确认候选 =
    ``node_path_diff_pending``,单帧翻转不产行);离场快照豁免两帧门
    (单帧即终审);变异窗内豁免并清候选(窗关后按两帧确认补比对)。
    行载荷(行型 2,零状态变更、占版本、内嵌当时 state)= baseline/
    current 两链逐格序列(token/channel/icon_dist/boss_good)+ rewrites/channel_limited/
    length_changed/first_diff_pos/baseline_coverage + snapshot 标记
    (离场快照 = True);verdict 留空——改写身份归因 = 消费侧 join
    active_env/active_strategies 同帧快照,观察层不猜;改写源对账口径 =
    本行与改写源登记(:data:`cw_node_schedule.ENV_NODE_REWRITE_RULES`)
    对照。journal sink 缺省关 = 零副作用。返回是否落行。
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
    """Unit 快照 dict 重建单一源(restore 各重建点共用;宽容读:
    缺席字段走值缺省)。uid 宽容读 = 旧档快照 Unit dict 无 uid 键缺省
    None(域版本 bump 3 兼容面,实例号随快照存续归锁域恢复正确性)。"""
    return Unit(char_id=str(d.get('char_id') or ''),
                star=int(d.get('star') or 1),
                equips=list(d.get('equips') or []),
                uid=int(d['uid']) if d.get('uid') is not None else None)


def _restore_deployed_view(d: dict) -> DeployedView:
    """快照 deployed 域重建(值形状 = DeployedView 序列化 dict;
    元素 Unit dict 缺席/畸形 → None 空槽,宽容读契约;旧档迁移分支
    传入的是已构建的 DeployedView 实例 → 直通透传)。"""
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
    """旧档迁移函数单一实现(schema 1 紧凑行域两列表 → DeployedView;
    快照兼容:restore 兼容面 = 本函数一处,接管恢复
    行为等价)。

    旧档 Unit dict 自带 slot 信息位(1 基排内画面槽号)——按槽位落位;
    缺席(0)/越界按占用序顺延兜底(与旧 ``deployed_rows_to_indexed``
    兼容口径同向)。第二账簿记(tracked 第二账)已停用,非 Field 本就不入快照流水,无迁移面。"""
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
    """行内 state 快照 → 状态容器域恢复(回放/Δ池 journal 的
    离线判读面;序列化 = :meth:`GameState.full_state_snapshot`)。

    - 直 setattr 重建 Field(绕 _swap:零流水行、零版本分配——恢复是
      离线读面非生产写路径);values 键缺位 = 域保持 None(快照只存
      非 None 值的口径往返一致);
    - 复杂域按字段名重建(node/deployed/bench/shop/ore_rewards/
      ore_declared_pending/ore_declared_done/env_grants_done/
      node_seq_by_plane/node_pos;
      _json_safe 无类型标,恢复表 = 字段名单一源),其余域直透
      (标量/list/dict 形态值);
    - **旧档迁移**(schema 1 → 2):values 携 front_row/back_row 两键而
      无 deployed 键 = 旧紧凑行域档 → 经 :func:`_migrate_rows_snapshot_
      to_deployed` 单次转换落 deployed(槽位语义等价;快照兼容面收束
      于迁移函数一处);新档两键均不现;
    - **旧编号键忽略(零迁移)**:编号表示存档的 ``node_ord`` 值键与
      ``node_hist_ord`` 顶层键不在现状态容器字段面(getattr 落空/顶层不读)
      自然忽略——历史语料不迁移(离线判读面裁定),零迁移函数;
    - source/evidence 取 prov 面(缺 = observation/None 缺省);
    - write_seq/工程结构不恢复(判读面不需要版本续接)。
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
                # 身份轴回放恢复(full_state_snapshot 走 asdict 全字段落盘,
                # 新档含 item;旧档槽值无 item 键 → .get 容忍 None,零迁移)
                item=sd.get('item')))
        return BenchView(slots=slots,
                         capacity=int(d.get('capacity')
                                      or BENCH_CAPACITY_DEFAULT))

    def _shop_payload(d: dict) -> ShopPayload:
        # 三态定长(用户三态裁定 2026-09-13):cards 元素 = {kind, card}
        # 槽字典;旧扁平卡字典兼容读(过渡期快照)按 content 顺延。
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
        # 晶矿附着奖励与声明通道三域(正本 = flow/projection_contract.md §2):
        # _json_safe 无类型标(dataclass→dict/tuple→list),不登记则恢复面
        # 拿 dict-of-dicts/list-of-lists 静默类型漂移。done 随快照存续 =
        # 恢复局(离线回放)不重发声明。
        'ore_rewards': lambda d: {str(k): OreReward(**v)
                                  for k, v in d.items()},
        'ore_declared_pending': lambda d: tuple(
            (str(e[0]), int(e[1]), int(e[2])) for e in d),
        'ore_declared_done': lambda d: tuple(
            (str(e[0]), int(e[1])) for e in d),
        # 环境条件发放已发标记:
        # tuple 化重建(_json_safe 落快照为 list-of-lists),done 随快照
        # 存续 = 恢复局不重发(触发函数守卫天然闭合)。
        'env_grants_done': lambda d: tuple(
            (str(e[0]), str(e[1])) for e in d),
        # 环境发放上场锁:tuple 化重建(_json_safe 落快照为
        # list-of-lists;元素 = (char_id, uid, (位面,轮)),解锁序位嵌套
        # 元组重建);随快照存续 = 接管局锁不丢。env_grant_uid_seq 为 int
        # 保型直通,免登记(_json_safe 对 int 无漂移)。
        'env_grant_deploy_locks': lambda d: tuple(
            (str(e[0]), int(e[1]), (int(e[2][0]), int(e[2][1]))) for e in d),
        # 环境倒计时件开盒队列:tuple 化重建(_json_safe
        # 落快照为 list-of-lists;元素 = (件名, (位面,轮)),解锁序位嵌套
        # 元组重建);随快照存续 = 接管局队列不丢。
        'pending_item_opens': lambda d: tuple(
            (str(e[0]), (int(e[1][0]), int(e[1][1]))) for e in d),
        # 策略延时 offer 倒计时队列:tuple 化重建(_json_safe 落快照为
        # list-of-lists,元素 = (卡名, 剩余节拍));随快照存续 = 恢复局
        # 倒计时不丢(sim 全程局呈现面恢复;live 恢复局队列悬置 = 模型
        # 推算知识存续,不对称申报)。
        'pending_strategy_offers': lambda d: tuple(
            (str(x[0]), int(x[1])) for x in d),
        # 策略延时发放倒计时队列:tuple 化重建(_json_safe 落快照为
        # list-of-lists,元素 = (卡名, 剩余节拍));随快照存续 = 恢复局
        # 倒计时不丢(live 恢复局队列悬置 = 模型推算知识存续,不对称
        # 申报)。
        'pending_strategy_grants': lambda d: tuple(
            (str(x[0]), int(x[1])) for x in d),
        # 佩佩客串离场倒计时队列:tuple 化重建(_json_safe 落快照为
        # list-of-lists,元素 = (uid, 剩余节拍) int 对);随快照存续 =
        # 恢复局倒计时不丢(uid 单位身份在 bench/deployed 快照同存续,
        # 弹除判定可命中)。
        'pending_kechuan_leaves': lambda d: tuple(
            (int(x[0]), int(x[1])) for x in d),
        # 策略卡条件发放已发标记:tuple 化重建(_json_safe 落快照为
        # list-of-str,元素 = 规范卡名);随快照存续 = 恢复局不重发
        # (检查实现跳过判定天然闭合)。
        'strategy_conditional_done': lambda d: tuple(str(x) for x in d),
        # 策略卡羁绊档位条件发放已发档位一次性标志位:tuple 化重建(_json_safe 落
        # 快照为 list-of-str,元素 = '<卡名>#<档位>' 复合键);随快照存续
        # = 恢复局不重发(检查实现跳过判定天然闭合)。
        'strategy_bond_tier_fired': lambda d: tuple(str(x) for x in d),
        # 策略卡赠礼条件双条目已发标记:tuple 化重建(_json_safe 落快照为
        # list-of-str,元素 = '<卡名>#<条目键>' 复合键);随快照存续 = 恢复
        # 局不重发(检查实现跳过判定天然闭合)。
        'strategy_grants_done': lambda d: tuple(str(x) for x in d),
        # 绑定型随机角色授予名字绑定域:str→str 键值双显式化重建
        # (dict 值形 _json_safe 本就直透,显式化 = 重建面单一声明点,
        # 防快照路径键/值类型漂移静默半态);随快照存续 = 恢复局复制
        # 发放条目判据不丢。
        'strategy_char_grant_bindings': lambda d: {
            str(k): str(v) for k, v in d.items()},
        # 分期金剩余发放条数状态容器:str→int 键值双显式化重建(同
        # strategy_char_grant_bindings 形:dict 值形 _json_safe 本就
        # 直透,显式化 = 重建面单一声明点,防快照路径键/值类型漂移静默
        # 半态);随快照存续 = 恢复局剩余发放条数不丢(节点窗写入实现判据存续)。
        'strategy_gold_next_nodes_left': lambda d: {
            str(k): int(v) for k, v in d.items()},
        # 惊喜盒板件 ⏳N 读数观察域(纯旁路证据域):
        # tuple 化重建(_json_safe 落快照为 list,int 保型);随快照存续
        # = 恢复局最近上报帧读数不丢(滞留语义不变)。
        'giftbox_sight': lambda d: tuple(int(n) for n in d),
        # 逐位面节点序列场字段():键 int 化 + 值 tuple 化重建
        # (_json_safe 落快照为 str 键 dict-of-list);随快照存续 = 修饰局
        # 恢复坐标系不断。None 值域不在快照(只存非 None,往返一致)。
        'node_seq_by_plane': lambda d: {
            int(k): tuple(str(x) for x in v) for k, v in d.items()},
        # 节点序位两件套(键表示切换批:_json_safe 落快照为 [p, r] list,
        # tuple 化重建;NodePos = (位面,轮) 元组键)。
        'node_pos': lambda d: (int(d[0]), int(d[1])),
        # 本局已解锁入池专家(获得链 advisor 道):tuple 化重建(_json_safe
        # 落快照为 list-of-str,直透 = 静默 list/tuple 类型漂移);随快照
        # 存续 = 恢复局解锁状态不丢(重复解锁幂等,不重写)。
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
# (kernel 决策簇签名切 GameState 后的值读单一源。
#  未观察字段在状态容器侧是 None,读口负责返回旧决策簇契约的缺省值,
#  禁各消费点自写兜底造成第二源。)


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
    """金读口(未观察缺省 0;可读保真位另经 :attr:`Field.source` 判,
    读口只供值)。"""
    v = gs.gold.value
    return int(v) if v is not None else 0


def level_of(gs: GameState) -> int:
    """等级读口(未观察缺省 1)。"""
    v = gs.level.value
    return int(v) if v is not None else 1


def deployed_rows_of(gs: GameState) -> tuple[list[Unit], list[Unit]]:
    """上阵席位行域读口(状态容器原生,benchchar-retirement §2.1 计算形状):
    ``deployed`` 视图 → 紧缩单位行(前排在前,空槽跳过;子表序 = 物理
    槽序),行内元素即状态容器 ``Unit``;视图未观察(None)按空行计(缺行 =
    空行缺省)。紧缩序不含位置信息——需要物理槽位的消费面(装备分配
    occupied 键/落位计划)改读 ``gs.deployed.value`` 视图按下标直址,
    禁从本口输出反推槽位。"""
    return deployed_rows_of_view(getattr(gs.deployed, 'value', None))


def bench_units_of(gs: GameState) -> list[Unit]:
    """备战席单位读口(状态容器原生):BenchView 槽序中 ``kind='unit'`` 槽的
    内嵌 ``Unit``(frozen 本体,顺序 = 物理槽序);bench 未观察 = []。
    单位域读口——占位件(kind ∈ tome/bookcard/supply_box)与空槽不计,
    占位件消费面走 ``gs.bench.value.slots`` kind 面。"""
    view = gs.bench.value
    if view is None:
        return []
    return [s.unit for s in view.slots
            if s is not None and s.kind == 'unit' and s.unit is not None]


def bench_leftmost_unit_of(gs: GameState) -> Unit | None:
    """备战席最左侧单位读口(槽序头第一单位;占位件/空槽跳过,
    复用 :func:`bench_units_of` 槽序保序读口,禁第二份槽序遍历)。
    采购专员族后继复用单一源;bench 未观察/无单位 = None(cost=0
    系统单位照常返回,零发放门在消费端 xp>0)。"""
    units = bench_units_of(gs)
    return units[0] if units else None


def bench_entries_of(gs: GameState) -> list[BenchSlot]:
    """备战席占席条目读口(状态容器原生,紧缩序):BenchView 槽序中占席槽
    (``kind != 'empty'``,单位与占位件都在内)的 ``BenchSlot``,顺序 =
    物理槽序;bench 未观察 = []。判定/资格循环输入域(占位件恒在域内,
    由消费端按 kind 分流);只要单位身份的读数走 :func:`bench_units_of`。"""
    view = gs.bench.value
    if view is None:
        return []
    return [s for s in view.slots if s is not None and slot_occupies(s.kind)]


def bench_view_slots_of(gs: GameState) -> list[BenchSlot | None]:
    """备战席槽位表读口(状态容器原生,全槽含空):BenchView.slots 原序
    (slots[i] = 物理槽 i+1;空槽与占位件都在域内);bench 未观察 = []。
    守卫/对位类消费(按状态容器下标取槽、断言槽身份);身份读数经
    ``cw_exec_state.bench_slot_unit`` 解包。"""
    view = gs.bench.value
    return list(view.slots) if view is not None else []


def back_capacity_of(gs: GameState) -> int:
    """后排格数读口:
    back_layout 真值(值域 6-9,平常 6/宝钻扩展 7/8/9,>9 域外 8 格超集);
    未观察帧退机制基线 6。

    ⚠️ 语义修正申报(调研草案 §4/风险 7):静态 6 基线
    与实局 7/8 不符,本读口起消费面拿到动态真值——cap 封顶与
    后排容量门输出随之修正,行为差由 cap 域测试(test_cw_cap_domain/
    test_cap_override_link)重推语义覆盖。单一源:``max_units_of`` 封顶
    域与本读口同式,禁消费面内联第二份。"""
    back = gs.back_layout.value
    return int(back) if back is not None else 6


def observed_back_slot_count(gs: GameState) -> int | None:
    """后排格数的观察读口:字段来源是观察且值非空才返回,否则 None。

    没传 ``back_slot_count`` 的动作 op(拖角色、穿装备、用工具、卖场上角色)用它取
    点击档位。开局预填的 6 来源是 ``logic_rand``、不是读到的画面;没预填过的容器
    来源缺省是观察但值为空——两种都说明还没读过屏,调用方按「对局状态没就绪」带
    原因失败。与 :func:`back_capacity_of`(未观察退基线 6)分工:那个给策略算容量,
    这个给动作 op 取档位,不许拿基线顶上。
    """
    layout = gs.back_layout
    if layout.source == 'observation' and layout.value is not None:
        return int(layout.value)
    return None


def deployed_count_of(gs: GameState) -> int:
    """上阵**单位数**读口(状态容器原生;两行现值单位计数,deployed_rows_of
    缺行 = 空行缺省)。团队规模占用数口径见 :func:`team_size_used_of`
    (单位数 + 主角光环持有者额外占用)——席位 / 板满判定应用后者。"""
    front, back = deployed_rows_of(gs)
    return len(front) + len(back)


def team_size_used_of(gs: GameState) -> int:
    """上阵**规模占用数**读口(占用之和口径;「可算出来的不存储」派生值):

    Σ 各单位占用 = 上阵单位数 + 主角光环持有者的额外占用。额外占用只在
    「持有者在场上 ∧ 所选光环代价 > 1」时计入(``chosen_aura`` × ``aura_slot``
    指向的前排槽非空)——对应官方原文「**上阵**该角色占用 N 团队规模」的触发
    条件;持有者不在场 / 归属槽未知 / 无光环 / 代价 1 → 与 :func:`deployed_count_of`
    逐位相同。光环代价事实单一源 = :func:`knowledge.cw_aura_facts.aura_team_size_cost`
    (注册表效果原文派生)。sim 无光环选择呈现面,恒等于单位数。
    板满 / 空位判定消费本读口(``max_units_of`` 为上限):占用 > 上限即超限态
    (游戏红字告警、出战被静默拒绝),常规口径「上限 − 单位数」识别不出它。"""
    from sr_od.application.currency_war.knowledge.cw_aura_facts import (
        DEFAULT_TEAM_SIZE_PER_UNIT,
        aura_team_size_cost,
    )
    size = deployed_count_of(gs)
    cost = aura_team_size_cost(gs.chosen_aura.value)
    if cost <= DEFAULT_TEAM_SIZE_PER_UNIT:
        return size
    slot = gs.aura_slot.value
    view = gs.deployed.value
    if slot is None or view is None:
        return size
    front = view.front_slots or []
    if not (1 <= int(slot) <= len(front)) or front[int(slot) - 1] is None:
        return size
    return size + cost - DEFAULT_TEAM_SIZE_PER_UNIT


def team_size_over_cap_of(gs: GameState) -> bool:
    """团队规模超限判定(派生):占用之和 > 可上阵上限(``max_units_of``)。"""
    return team_size_used_of(gs) > max_units_of(gs)


def max_units_of(gs: GameState) -> int:
    """可上阵数状态容器版派生(公共读口单一源):deploy_cap 真值(≥level
    才采信,防抖漏网兜底
    level)封顶 = 前排恒 4 + back_layout 动态真值(缺省 6 = 机制基线,
    值域 6-9;封顶域单一源 =
    :func:`back_capacity_of`)。"""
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
    """无 session 标量投影结构(一次性视图)。

    服务「只有标量、无 session/无现成状态容器」的调用面。现役唯一消费 =
    ``cw_economy.get_node_goal`` 全参支。语义契约:

    - **结构性豁免不扩修**:投影判据链以 session=None 求值 →
      利息帽 resolved 链恒 base 口径、节点日程走缺表回退先验——契约不变,
      扩修挂该调用面的 session 通道批;
    - **字段契约自覆盖于本 docstring**:
      node = NodeKey(plane, round_num, kind='')(帧未
      识别的忠实镜像,禁写词表值冒充真值);gold/level 观察直写;
      back_layout = 机制基线 6(旧帧 back_max 缺省);bench = 全空视图
      (旧帧 pad 缺省);shop/encounter/supply = 离屏;shop_refresh_cost =
      刷新基价(旧帧字段缺省,单一源 = cw_economy.REFRESH_COST_BASE);
      active_strategies 非空才写;xp/streak/deploy_cap/plane_bosses/
      enemy_affixes/active_env/equips/level_up_cost/selected_difficulty =
      不写(保持 None);
    - 一次性视图禁向状态流水落行(行 = 改了什么的局内账,投影非局内
      事实;与桥同款:单线程写路径,沉挂全局 sink 后还原);
    - actor = 本函数登记名(写入者身份;evidence 沿 sim 合成证据串,
      投影行为语义与 sim 真值同族)。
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


