"""货币战争动作上报:银狼策划「我来当策划」选择(report_action_pick_planner_param)。

**即时单相上报**(行为权威版本 = `skills/sr-od-dev-currency-war/references/flow/action-op.md` §5 PickPlanner 行;
用户裁定 2026-09-21 = skills/sr-od-dev-currency-war/references/flow/action-op.md §1 增补 2:动作 op
点完就立即上报,按成功把结果写进 game state):``CwActionPickPlannerOp``
确认点击后一口写完整效果逻辑态,无发出/落地两相、无证据标志。写序:

- **条件分支 rider**(:func:`_grant_joy_conditional`)先于分支类型分派执行——
  弹窗出现即触发,与选择哪条分支无关(授予失败不阻塞分支类型分派);
- **equip**:件名命中 → 装备入栏(write_logic)+ 获得后果链
  (apply_equip_acquire_consequence);未解析 → 禁猜,equips 值不变翻
  来源 + 留存证据行;
- **upgrade**:变换窗三态 + 档行(见 :func:`_apply_upgrade_transform`);
- **unknown**:零记账 + 留存证据行(含弱化词且装备识别标志未命中的卡文落此——
  弱化兜底档已按原文二分法停用,静默零记账变响亮申报)。

其余未路由分支类型 = 终态兜底零写(reason = ``unrouted_leg_zero_write``)。

确认未生效重派 → 效果分支重复应用的风险按增补 2 禁止清单第 4 条接受,
不设防(升费分支二次上报走「零枚 → 留存证据零写」,档行不会 +1 两次)。
效果分支的写语义单点 = 本函数(确认后无第二写边)。

**后果声明**(动作后果声明化详设 world-decl.md §2 表 #11):applied 出口
构造 ``WorldDecl``(trigger = ``pick_planner``;``next_screen`` = 当前
节点屏,推导 = :func:`node_screen_now`——planner 弹在节点窗底层屏上,
选完结束本次访问),转移事件广播随本动作单轨切换
摘除;applied=False 出口(升费前置硬校验拒)= 声明 None。

动作上报函数族拆分件(每动作一文件;族规约 = 包 ``cw_action_report.
__init__`` docstring)。本包 → 状态容器单向依赖。
"""
from __future__ import annotations

import random
from dataclasses import replace
from typing import Any

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_economy import effective_cost
from sr_od.application.currency_war.kernel.cw_effect_inventory import (
    apply_equip_acquire_consequence,
    merge_cascade_write,
)
from sr_od.application.currency_war.kernel.cw_events import (
    PLANNER_BRANCH_EQUIP,
    PLANNER_LEG_UNKNOWN,
    PLANNER_LEG_UPGRADE,
    classify_planner_branch,
)
from sr_od.application.currency_war.kernel.cw_gain_chain import gain_character
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    LogicOutcome,
    _emit_defect,
    _validate_sig,
    node_screen_now,
)
from sr_od.application.currency_war.kernel.cw_investments import (
    ENV_GIFTS,
    normalize_invest_name,
)
from sr_od.application.currency_war.kernel.cw_world_decl import WorldDecl

_PLANNER_PRODUCER: str = 'CwActionPickPlannerParam'
_LV999_ID: str = '银狼LV.999'   # 变换窗/级联/档行身份名(cw_chars 规范名)

def _decl(gs: GameState) -> WorldDecl:
    """银狼策划声明构造(正本 = skills/sr-od-dev-currency-war/references/flow/action-op.md §4 声明终值表 #11;next_screen = 当前节点屏,
    推导单一源 = ``node_screen_now``;trigger 封闭集单一源 = sim 后端
    advance 分派表键集,值零新词沿用现役动作名)。"""
    return WorldDecl(next_screen=node_screen_now(gs),
                     trigger='pick_planner')


def _with_decl(gs: GameState, outcome: LogicOutcome) -> LogicOutcome:
    """applied 出口附声明(构造义务 = 总纲 design.md §2.2 契约 2;
    applied=False 出口保持 None——对齐「applied=False 零声明」语义)。"""
    return replace(outcome, world_decl=_decl(gs)) if outcome.applied \
        else outcome


def report_action_pick_planner_param(gs: GameState, param: Any, sig: ChannelSig,
                                     *,
                                     rng: random.Random | None = None) -> LogicOutcome:
    """银狼策划选择上报(即时单相:确认点击后一口写完整效果逻辑态)。

    写序 = 模块头:按 1 基 ``param.slot`` 读 ``gs.planner_opts`` 调
    ``classify_planner_branch`` 得到分支类型与归一件名(名单缺席或槽位越界
    → AssertionError);条件分支 rider(:func:`_grant_joy_conditional`)先于
    分支类型分派;随后分支类型分派逐步应用,逐字段各落一行遥测(单次动作报告
    多次写遥测 = 预期行为):equip 入栏+后果链 / upgrade 变换窗三态+档行
    / unknown 零记账+留存证据 / 未路由分支类型终态兜底零写。applied 出口构造
    后果声明(:func:`_decl`;拒出口 None)。

    - ``rng`` = 条件分支采样注入点(缺省 None = 实机未播种猜测语义,与
      骇客改件采样同约定;sim 传流键 = 状态副本真值);
    - 出参 applied=True = 动作受理(拒分支走该分支的域守卫,不整批拒)。
    """
    _validate_sig(sig, ('logic_action',))
    opts = gs.planner_opts.value
    if not opts or not (1 <= param.slot <= len(opts)):
        raise AssertionError(
            f'[cw-pick-planner] 银狼策划候选名单缺席或槽位越界: '
            f'slot={param.slot}, 可用槽位=1..{len(opts) if opts else 0}, '
            f'planner_opts={opts!r}')
    branch_type, norm_item = classify_planner_branch(opts[param.slot - 1].text)
    #(精确消费):选卡动作消费同 kind 登记
    # (实机和模拟器两边同一行代码;overlay 生命周期契约「实机消费·生命周期」)。
    from sr_od.application.currency_war.kernel.cw_overlay_register import (
        consume_screen_change,
    )
    consume_screen_change(gs, 'planner')
    # 条件分支 rider(上报内、分支类型分派之前):弹窗出现即触发,与选择
    # 哪条分支无关;授予失败不阻塞分支类型分派(调用点级 best-effort)。
    _grant_joy_conditional(gs, sig, rng)
    if branch_type == PLANNER_BRANCH_EQUIP:
        return _with_decl(gs, _apply_equip_branch(gs, norm_item, sig))
    if branch_type == PLANNER_LEG_UPGRADE:
        return _with_decl(gs, _apply_upgrade_transform(gs, sig))
    if branch_type == PLANNER_LEG_UNKNOWN:
        _emit_defect(field_name='planner_opts', expected='planner_branch',
                     actual='unrecognized_text', evidence='planner_landing',
                     sig=sig, kind='planner_leg_unknown')
        return LogicOutcome(applied=True, reason='unknown_leg_evidenced',
                            world_decl=_decl(gs))
    return LogicOutcome(applied=True, reason='unrouted_leg_zero_write',
                        world_decl=_decl(gs))


def _grant_joy_conditional(gs: GameState, sig: ChannelSig,
                           rng: random.Random | None) -> None:
    """欢愉契约条件分支授予 rider(条件分支正式模型):planner 上报 = 头号玩家
    选项弹窗被处理的触发事件。``active_env`` 归一等于「欢愉契约」已登记 →
    候选集取 ``ENV_GIFTS['欢愉契约'].chars_conditional`` 名集(结构化
    已登记数据单一源)均匀采样一枚,``gain_character(1★, rand=True)`` 走
    获得链固定时序(落位 → 回调 → 单级合成,4 费单位正常参与 3 合 1;
    evidence = ``joy_conditional:<单位名>``)。

    rand 语义:授予体含采样(二选一)→ ``rand=True`` **全通道 logic_rand,
    锚定前后同通道**(rand 形参优先于锚定标志短路)——未锚定 = 未验证推算
    走随机态,首观察静默覆盖;锚定后 rand=True 仍 logic_rand(采样面)。
    校准面 = ``logic_rand_outcome`` 行(模型选中单位 vs 观察实见单位成对
    数据),无失配网覆盖;均匀二选一分布未实测,候校准。

    **调用点级 best-effort**:链原语零吞错纪律在本调用点的显式例外
    (登记分支 best-effort 同族先例)——授予与选项应用是两条独立因果,
    授予失败不拖垮分支类型分派:异常 log + 缺陷留存证据后照常继续;链内部照旧
    零吞错。
    """
    if normalize_invest_name(gs.active_env.value or '') != '欢愉契约':
        return
    candidates = [name for name, _text
                  in ENV_GIFTS['欢愉契约'].chars_conditional]
    from sr_od.application.currency_war.kernel.cw_action_report import (
        action_sampling_rng,
    )
    pick_rng = action_sampling_rng('pick_planner', rng)
    unit = pick_rng.choice(candidates)
    try:
        gain_character(gs, unit, 1, rand=True,
                       evidence=f'joy_conditional:{unit}',
                       producer=_PLANNER_PRODUCER, sig=sig)
    except Exception as e:  # noqa: BLE001  调用点级 best-effort(显式例外)
        log.warning(f'[cw-pick-planner] 条件分支授予失败(不阻塞):{unit} {e}')
        _emit_defect(field_name='bench', expected='条件分支授予成功',
                     actual=f'授予异常:{e}',
                     evidence=f'joy_conditional:{unit}',
                     sig=sig, kind='joy_conditional_grant_failed')


def _apply_equip_branch(gs: GameState, norm_item: str,
                     sig: ChannelSig) -> LogicOutcome:
    """装备入账分支(确定性通道):入栏 + 获得后果链。"""
    if not norm_item:
        # 未解析:禁猜名,equips 值不变翻来源(collect_ore 步2 同款)+
        # 留存证据行——观察覆盖差异 = 预期内收束自愈。
        if gs.equips.value is not None:
            gs.write_logic_rand(gs.equips, gs.equips.value,
                                produced_by=_PLANNER_PRODUCER,
                                evidence='planner_equip_unresolved', sig=sig)
        _emit_defect(field_name='equips', expected='planner_equip_name',
                     actual='unresolved', evidence='planner_landing',
                     sig=sig, kind='planner_equip_name_unresolved')
        return LogicOutcome(applied=True, reason='equip_name_unresolved')
    inv = gs.equips.value
    if inv is not None:
        gs.write_logic(gs.equips, list(inv) + [norm_item],
                       produced_by=_PLANNER_PRODUCER,
                       evidence='planner_equip_gain', sig=sig)
    # 获得后果链(表外件零写零行为;入栏与后果同源 write_logic)。
    c = apply_equip_acquire_consequence(gs, norm_item, frame='planner',
                                        rand=False, sig=sig)
    return LogicOutcome(applied=True,
                        reason=f'equip_applied(consequence={c.granted or "none"},'
                               f'placed={c.performed})')


def _apply_upgrade_transform(gs: GameState,
                             sig: ChannelSig) -> LogicOutcome:
    """升费分支 = 变换窗三态 + 档行:前置硬校验对上报
    时状态容器观察态(bench ∪ deployed 多重集)的 (银狼LV.999, 2★)
    计数(单相时序等价论证:确认点击到本调用之间状态容器零
    写入,观察态与原落地补写机制(已废除)时点等值):

    - **现档 ≥ 5**(误走本分支:5 费升 2 星两选项皆装备,upgrade 不应出现;
      出现 = 识别或机制异常)→ 不写变换不写档,留存证据行
      (kind=``planner_upgrade_tier_ceiling``);
    - **恰一枚** → 工作副本变换(−2★ +1★,槽位无关,落点不建模观察为
      真值)→ **档行**(变换落行后、级联前;现档 = :func:`effective_cost`,
      档 +1 = 牌库改变的状态容器表达——升费后池桶归属迁到新费用档)→ 级联
      (merge_cascade_write 正常推演——费用档不同时存在[口述·权威
      2026-09-18],分组键无跨档歧义)→ 受影响域各落一行(write_logic);
    - **多枚**(二次升费现实可发)→ 触发单位不可辨(禁猜)→ 受影响域
      值不变翻来源 + 留存证据行(kind=planner_upgrade_ambiguous),档不动;
    - **零枚/未观察** → 不写 + 留存证据行(真异常,照真失配响停,fail-closed
      禁猜),档不动。

    费用档不建模于单位(档 = 状态容器 match 级字段 lv999_cost_tier,本分支即其
    写端);「新费档银狼刷进商店」连带分支 = 档行兼任(池桶归属随档迁移),
    不另造申报行。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import (
        bench_view_of_working,
        deployed_indexed_of_view,
        deployed_view_of_indexed,
    )

    view = gs.bench.value
    dep_view = gs.deployed.value
    if view is None and dep_view is None:
        _emit_defect(field_name='bench',
                     expected=f'({_LV999_ID},2)×1',
                     actual='containers_unobserved', evidence='planner_landing',
                     sig=sig, kind='planner_upgrade_source_missing')
        return LogicOutcome(applied=False,
                            reason='upgrade_source_unobserved')
    # 现档封顶闸:5 费档 upgrade 分支不期出现,出现即留存证据零写。
    tier = effective_cost(gs, _LV999_ID)
    if tier >= 5:
        _emit_defect(field_name='lv999_cost_tier',
                     expected='现档 < 5(升费分支仅 3/4 档触发)',
                     actual=f'现档={tier}', evidence='planner_landing',
                     sig=sig, kind='planner_upgrade_tier_ceiling')
        return LogicOutcome(applied=False, reason='upgrade_tier_ceiling')
    # P1 状态容器原生工作副本:bench = BenchView 槽序、deployed = 定长 10
    # 下标表(3.1 窗口期桥,视图同源派生);元素 frozen,浅拷贝列表即快照
    #(变换 = replace 新构造,零别名)。
    work_bench = list(view.slots) if view is not None else []
    work_dep = deployed_indexed_of_view(dep_view)
    hits = [i for i, b in enumerate(work_bench)
            if b is not None and b.kind == 'unit' and b.unit is not None
            and b.unit.char_id == _LV999_ID and b.unit.star == 2]
    hits_dep = [i for i, d in enumerate(work_dep)
                if d is not None and d.char_id == _LV999_ID and d.star == 2]
    count = len(hits) + len(hits_dep)
    if count == 0:
        _emit_defect(field_name='bench',
                     expected=f'({_LV999_ID},2)×1', actual='count=0',
                     evidence='planner_landing', sig=sig,
                     kind='planner_upgrade_source_missing')
        return LogicOutcome(applied=False, reason='upgrade_source_missing')
    if count > 1:
        # 多枚:值不变翻来源(受影响域全集,未观察域跳写)+ 留存证据行自愈。
        for fld in (gs.bench, gs.deployed):
            if fld.value is None:
                continue
            gs.write_logic_rand(fld, fld.value,
                                produced_by=_PLANNER_PRODUCER,
                                evidence='planner_upgrade_ambiguous_mark',
                                sig=sig)
        _emit_defect(field_name='bench',
                     expected=f'({_LV999_ID},2)×1', actual=f'count={count}',
                     evidence='planner_landing', sig=sig,
                     kind='planner_upgrade_ambiguous')
        return LogicOutcome(applied=True, reason='upgrade_ambiguous_flipped')
    # 恰一枚:工作副本变换(槽位无关)→ 档行(变换落行后、级联前)→
    # 受影响域落行 → 级联。
    if hits:
        _s = work_bench[hits[0]]
        work_bench[hits[0]] = replace(_s, unit=replace(_s.unit, star=1))
        gs.write_logic(gs.bench, bench_view_of_working(work_bench, view),
                       produced_by=_PLANNER_PRODUCER,
                       evidence='planner_upgrade_transform', sig=sig)
    else:
        work_dep[hits_dep[0]] = replace(work_dep[hits_dep[0]], star=1)
        gs.write_logic(gs.deployed,
                       deployed_view_of_indexed(work_dep, dep_view),
                       produced_by=_PLANNER_PRODUCER,
                       evidence='planner_upgrade_transform', sig=sig)
    gs.write_logic(gs.lv999_cost_tier, tier + 1,
                   produced_by=_PLANNER_PRODUCER,
                   evidence='planner_upgrade_tier', sig=sig)
    merge_cascade_write(gs, work_bench, work_dep, rand=False,
                        evidence='planner_upgrade_merge',
                        producer=_PLANNER_PRODUCER, sig=sig,
                        orig_view=view)
    return LogicOutcome(applied=True, reason='upgrade_transformed')
