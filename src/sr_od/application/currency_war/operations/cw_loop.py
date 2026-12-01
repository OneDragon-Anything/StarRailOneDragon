import contextlib
import time
from collections.abc import Callable
from typing import Any, ClassVar

from one_dragon.base.operation.operation_base import OperationResult as _OperationResult
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import (
    OperationRoundResult,
    OperationRoundResultEnum,
)

# after_operation_done 的 result 注解在类定义期求值,OperationResult
# 必须**运行期可导入**(TYPE_CHECKING 块对此场景不够——本模块无
# `from __future__ import annotations`;用 _ 别名避与参数名冲突)。
from one_dragon.base.screen.screen_utils import (
    get_match_screen_name,
    is_target_screen,
)
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.currency_war_config import CurrencyWarConfig
from sr_od.application.currency_war.cw_screen_state import (
    is_exit_safe_prep_frame,
)
from sr_od.application.currency_war.kernel import cw_dispatch_tables
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    game_state_of,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    BLACK_MARKET_SCREEN_NAME,
    PIONEER_SHOP_SCREEN_NAME,
    PREP_INTRO_OVERLAY_SCREENS,
    SUPPLY_LOCK_RETURN_AREA,
    SUPPLY_LOCK_SCREEN_NAME,
)
from sr_od.application.currency_war.kernel.cw_overlay_register import (
    clear_screen_changes,
)
from sr_od.application.currency_war.kernel.cw_run_allocator import MatchOutcome
from sr_od.application.currency_war.kernel.cw_strategy_session import strategy_state_of
from sr_od.application.currency_war.obs.cw_observation import (
    read_game_state,
    reset_phase_round_cache,
    supply_divert_needed,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen.cw_screen_adventure_dialog import (
    CwScreenAdventureDialog,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_aha_equip_pick import (
    CwScreenAhaEquipPick,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_armory_box import (
    CwScreenArmoryBox,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_aura_select import (
    CwScreenAuraSelect,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_battle_wait import (
    CwScreenBattleWait,
    SettlementState,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_black_market_close import (
    CwScreenBlackMarketClose,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_bookcard import (
    CwScreenBookcard,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_boss_briefing import (
    CwScreenBossBriefing,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_box_pick import (
    CwScreenBoxPick,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_briefing import (
    CwScreenBriefing,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_chimera_select import (
    CwScreenChimeraSelect,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_consumable_overlay import (
    CwScreenConsumableOverlay,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_deploy_not_full import (
    CwScreenDeployNotFull,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_dream_dance_select import (
    CwScreenDreamInterweaveSelect,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_emblem_detail_popup import (
    CwScreenEmblemDetailPopup,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_encounter import (
    CwScreenEncounter,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_enemy_info import (
    CwScreenEnemyInfo,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_expert_invite import (
    CwScreenExpertInvite,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_interrupt_dialog import (
    CwScreenInterruptDialog,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_invest_strategy import (
    CwScreenInvestStrategy,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_item_detail_popup import (
    CwScreenItemDetailPopup,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_machinist_module_select import (
    CwScreenMachinistModuleSelect,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_next_button import (
    CwScreenNextButton,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_no_front_hint import (
    CwScreenNoFrontHint,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_pioneer_shop_close import (
    CwScreenPioneerShopClose,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_plane_detail import (
    CwScreenPlaneDetail,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_plane_transition import (
    CwScreenPlaneTransition,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_prep import (
    CwScreenPrep,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_prep_locked_return import (
    CwScreenPrepLockedReturn,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_refresh_odds_popup import (
    CwScreenRefreshOddsPopup,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_role_detail_overlay import (
    CwScreenRoleDetailOverlay,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_shop_card_detail import (
    CwScreenShopCardDetailPopup,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_supply_node import (
    CwScreenSupplyNode,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_tea_break import (
    CwScreenTeaBreak,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_tea_break_reward import (
    CwScreenTeaBreakReward,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_wait_one_one import (
    CwScreenWaitOneOne,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_yinlang import (
    CwScreenYinLang,
)
from sr_od.application.currency_war.operations.decision_frame_hooks import (
    save_decision_frame,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.application.currency_war.strategies.impl.cw_strategy import StrategySession
from sr_od.application.currency_war.telemetry import state
from sr_od.context.sr_context import SrContext

# loop 结束出口文本常量(loop 出口与 app 交接判定共用单一源,禁裸串散写)。
# 消费方:CwLoop 大厅收尾出口(_lobby_return_collect)与 CurrencyWarApp
# 退出收尾节点的交接形态判定。
#: 大厅完成形态:终局结算回大厅、收尾簿记完成的出口文本。
STATUS_LOBBY_DONE: str = '对局结束,回大厅'
#: 异常交接出口文本前缀(完整文本 = 前缀 + 触发计数键;带动态后缀不能走
#: 节点边的文本全等匹配,判定方按 startswith 消费)。产出点 = CwLoop
#: 防线段耗尽出口的 app 主路径(cleanup_delegate=False)与停点非 debug
#: 出口(后缀 = ``停点重开:max_rounds=N``);消费方 =
#: CurrencyWarApp 退出收尾节点、投资环境链链首透传判定(双条件之一)
#: 及各自测试。
STATUS_HANDOFF_PREFIX: str = '异常退出交接:'

#: 备战锁定族「屏名 → 返回按钮识别标志」对照表。锁定返回一份 op 类
#: (CwScreenPrepLockedReturn)服务多个画面档,分发处传命中的那对(带参构造),
#: 屏名只在此列举一处。新增锁定族画面档时在此追加一行,分发分支不改。
_LOCK_RETURN_AREAS: dict[str, str] = {
    '货币战争-备战-策略锁定': '按钮-返回投资策略选择',
    '货币战争-备战-遭遇锁定': '按钮-返回遭遇选择',
    '货币战争-备战-主角锁定': '按钮-返回主角选择',
    '货币战争-备战-茶歇锁定': '按钮-返回幕后茶歇',
}


def _dispatch_pos(ctx: Any) -> tuple[int, int]:
    """[cw-op] 行位置键:状态容器节点读口现读(缺省镜像 kernel 读口 1 形态;
    ctx 无对局/session(局外/测试桩)退 (0, 0))。

    (原 telemetry.op_journal._op_journal_pos_of 随其模块停用,判定体
    迁此消依赖;dispatch 包装与仲裁段两类日志行共用。)
    """
    sess = getattr(getattr(ctx, 'cw_match', None), 'session', None)
    if sess is None:
        return (0, 0)
    from sr_od.application.currency_war.kernel.cw_game_state import (
        game_state_of,
        plane_of,
        round_num_of,
    )
    _gs = game_state_of(sess)
    return (int(plane_of(_gs) or 0), int(round_num_of(_gs) or 0))


def _log_cw_op(op_name: str, pos: tuple[int, int], dur_s: float,
               outcome: str, detail: str = '') -> None:
    """落一行主日志 [cw-op] 行(只落 exit 行;op 调用流的日志载体)。

    dur = 分派进入→出口的单调钟差(enter 行不落——「当前正在执行哪个
    op」的实时现态由画面巡检 + state 流尾行 sig.actor 承接);op 序列/
    时长画像/三载体商店访问计数的消费协议 = skill runtime-ops「效率剖析
    与巡检阈值回填」与 match-review「op 边界重建规则」。
    """
    msg = (f'[cw-op] op={op_name} plane={pos[0]} round={pos[1]} '
           f'dur={dur_s:.2f}s outcome={outcome}')
    if detail:
        msg += f' detail={detail}'
    log.info(msg)


def op_fail_redispatch_tick(prev_key: str | None, prev_n: int,
                            key: str, ok: bool,
                            ok_clears: bool = True) -> tuple[str | None, int]:
    """外环 op 连续 fail 计数纯函数(计数语义 = 同值累加/异值归一,
    先例:计数语义纯函数化供测试,包装内只做状态落位)。

    计数键 = ``chain_key or journal_name``(调用方传入:单发分支缺省 =
    journal_name 分发身份单一源;链形分支传同一链级键归组);计数窗口 =
    「连续 fail 运行」:
    - **推进型** op 的 ok = 屏幕证实推进(本轮分发链把画面往前推了一步,
      同一粘滞画面的前提已破)→ 整窗归零——fail 间歇重置语义,同时消
      「上情节残留计数毒化新情节」的假阳性面(跨情节必有其他 op 的 ok
      穿插,如 overlay 自愈后经备战/战斗环再回,计数不带病累加);
    - **清理型** op 的 ok(``ok_clears=False``)= 画面恢复到无浮层状态,
      零资源变化、不解除粘滞根因(fail 的阻断仍在)→ 窗口原样保留
      (prev_key/prev_n 不动)——活锁根治面:清理型成功与同键 fail 交替
      (备战环情报采集 fail ↔ 位面详情关闭 ok)不再把计数窗反复清零,
      同一阻断的计数能累到 ``OP_FAIL_REDISPATCH_LIMIT`` 响亮出口
      (登记单一源 = ``cw_dispatch_tables.FAIL_STREAK_NON_CLEARING_
      JOURNALS``);
    - 同键 fail 累加;异键 fail = 粘滞对象已换,新情节从 1 起算
      (原位面过渡误分发专用计数器「仅本分支语义」的推广)。

    已知边界(如实申报):链形分支(一个分支体内多次 dispatch)必须传同一
    ``chain_key`` 归组计数,并由链首调用方按双条件透传防线出口(FAIL
    枚举或交接前缀 success,见 ``_dispatch_screen_op`` 防线出口契约),
    未按契约接线 = 绕过防线(链内交替 fail 异键归一失效的历史形态——链内两 op
    各按 journal 名计数,交替 fail 两键各自恒 1 不达限);跨分支交替 fail
    (不同分发分支键互异)不属本网「同一粘滞对象」语义,各自从 1 起算
    = 既有语义边界,兜底 = 未知兜底(``UNKNOWN_FAIL_THRESHOLD``)+ 系统级
    哨兵(NODE-DWELL)。
    """
    if ok:
        return (None, 0) if ok_clears else (prev_key, prev_n)
    return key, (prev_n + 1 if key == prev_key else 1)


class _FnResult:
    """零参可调用步骤的结果轻壳(的 0n 适配形,二选一之「轻壳」)。

    ``CwScreenPrep.visit_open_shop`` 返回 ``(ok, detail)`` 元组,与画面 op
    ``execute()`` 的 OperationResult(.success/.status)契约不同;本壳统一读面
    供 ``_dispatch_screen_op`` 判定 outcome。硬边界:visit_open_shop 本体一字
    不动(它同时是显式开店通道的汇合点,改签名会波及 cw_screen_prep)。
    """

    def __init__(self, success: bool, status: str) -> None:
        self.success: bool = success
        self.status: str = status


class CwLoop(CwOperation):
    """货币战争 对局内主循环:反复「备战单轮 + 轮间过渡」直到对局结束 / 超时。
    起点:货币战争-备战画面(对局已开始);终点:对局结束(结算完成回大厅/大厅入口)。

    每轮分发(两阶段形态,as-built =
    skills/sr-od-dev-currency-war/references/flow/loop.md §2):
    阶段一 画面身份分发(get_match_screen_name 清单形态,判据 = 各画面
    建档 id_mark 组合)→ _dispatch_identity_screen 精确键派发;
    阶段三 特殊规则(无独立画面档/身份不可表达:道具详情/消耗品浮层/
    阿哈装备/BOSS 误读兜底/位面过渡误读兜底;互斥,顺序不影响结论);
    阶段二 备战分支(框架认画面:备战家族四画面加压在备战上的奇遇介绍浮层;
    横幅中间态守卫)→ CwScreenPrep
    备战单轮(观察→对账→决策→期望态→执行)→ 战斗窗(标志+帧识别标志)→
    「下一步」→ 未知兜底。
    """

    # 未知画面常驻兜底(框架化,用户裁定):连续 N 轮未识别画面 →
    # round_fail 交框架失败(运行 FAILED 收尾)——不再 stop_running/flag/截图,
    # 失败即诚实信号。常驻安全网——兜一切未知态,不是点名某态的临时捕获;
    # 移除条件 = 该类未知态全部建档,实际不可达(实现见 _handle_unknown_fallback;
    # 处置流程知识归 flow/guards.md §2)。过渡帧 1-2 轮内被上面分支接走,不累计。
    UNKNOWN_FAIL_THRESHOLD: ClassVar[int] = 15
    #: 未知帧重试等待(秒),恒定(旧 2s 翻倍退避随停机钩子一并停用)。
    UNKNOWN_RETRY_WAIT_S: ClassVar[float] = 1.0
    #: 外环 op 连续 fail 重派上限:同一分发 op 连续 fail 达本值
    #: → 显式停机交上层(出口按 ``cleanup_delegate`` 分流,双出口契约见
    #: ``_dispatch_screen_op`` docstring),取代「fail → round_wait 零预算重派」
    #: 的无界空转(已实测确认形态 = 同一画面 op 连续失败 15 次,由 NODE-DWELL 900s 系统
    #: 哨兵兜住才停的事故)。本网是全部分发分支(overlay/
    #: 事件族/on_fail_retry 族)的唯一连续 fail 预算——原位面过渡误分发守卫
    #: 误分发守卫(=3)与 prep streak 守卫(=5)已停用并入本网(阈值
    #: 同值平手,行为无差);链形透传分支(3c)不经本网(各有自身预算)。
    #: on_fail_retry 族原退路是消耗 400 节点重试池 ≈ 13min 同 op 空转。
    #: 清零语义(活锁根治,2026-11 活锁实证批):归零只由**推进型**成功触发;
    #: 清理型 op(点关闭/确认/返回的画面恢复族,登记单一源 =
    #: ``cw_dispatch_tables.FAIL_STREAK_NON_CLEARING_JOURNALS``)的成功
    #: 保留计数窗——旧「任一 ok 即归零」让「备战 fail ↔ 位面详情关闭 ok」
    #: 交替形态(画面留位面详情的故障伴生弹窗,供给无限)的计数永达不到
    #: 本限,同一阻断反复重派无出口(第三跑 16 周期被停机守卫拦截的实证)。
    OP_FAIL_REDISPATCH_LIMIT: ClassVar[int] = 5
    #: 战斗窗口 watch 宽限:出战后合法静止上限。实测战斗 4-5.5min
    #: (P1r9 boss 4min20s/P2r1 遭遇 5min20s),600s 覆盖余量后仍可哨兵真挂死。
    BATTLE_WATCH_GRACE_S: ClassVar[float] = 600.0
    # 结算真值现役归宿 = GameState settlement 域 apply_settlement_cover。
    # 结算链常量族(SETTLE_* 族)现役单一源 = CwScreenBattleWait(05-battle §1)。
    # 备战稳定门防护替身(§2.6/03-prep §1):①逐动作回流程层确认画面
    # (overlay 弹出当步即见,转入 overlay op)②触发计算式追加等待
    # (03-prep §3 部署动作行,载体已切 CwActionMoveUnitParam)③director 环入口清场+自动开店预收探针。

    #: 主循环全部分支判定识别标志 ``画面名.area名``(分发预检枚举源)。
    #: 运行时画面加载只读 _od_merged.yml;分文件改名后 merged 漏再生时,分支
    #: 阶段一身份分发画面清单(get_match_screen_name 过滤器;遍历序 = loader
    #: 序,非优先级——各画面身份经语料两向验证互不共命中,顺序不影响结论)。
    #: 清单不含:备战家族四画面与压在备战上的奇遇介绍浮层(阶段二按框架认画面
    #: 认领,见 loop 阶段二注释)、补给锁定(阶段二按「要不要回补给画面」分两路:要回 →
    #: 锁定分支点返回钮;不回 → 当备战认领)、道具详情弹窗/
    #: 消耗品浮层/阿哈装备(无固定身份,阶段三特殊规则);策略/遭遇/主角/茶歇
    #: 锁定同属锁定族,已入清单,经 ``_LOCK_RETURN_AREAS`` 同一分支带参消费。
    #: 单一源 = kernel/cw_dispatch_tables(常量本体与内容维护口径申报住彼;
    #: 现役唯一代码消费方 = 本 loop 的分发 + 预检 + 候选过滤——出战发出链
    #: 浮层闸门已退役,退役裁定持久指针 = prep_actions.py:8-15 模块头)。
    CW_DISPATCH_SCREENS: ClassVar[tuple[str, ...]] = \
        cw_dispatch_tables.CW_DISPATCH_SCREENS

    def _dispatch_anchor_precheck(self) -> None:
        """iter1 分发画面预检(防建档/merged 漂移):分发清单内任一画面不存在
        或无 id_mark 识别标志 → log.error 逐条点名。不中止运行(缺画面退化为「该
        画面不识别」,其余分支照常推进;中止会造成无对局可跑)。异常吞掉不
        阻塞(预检失败不能比事故本身更贵)。"""
        try:
            problems: list[str] = []
            for _screen_name in self.CW_DISPATCH_SCREENS:
                _si = self.ctx.screen_loader.get_screen(_screen_name)
                if _si is None:
                    problems.append(f'{_screen_name}: 画面档不存在')
                elif not any(_a.id_mark for _a in _si.area_list):
                    problems.append(f'{_screen_name}: 无 id_mark 识别标志')
            if problems:
                log.error('[cw!][loop] 分发画面预检:%d 个画面异常 → 对应画面'
                          '每帧静默跳过(历史事故形态):%s',
                          len(problems), '; '.join(problems))
        except Exception as e:   # noqa: BLE001  预检失败不阻塞对局
            log.debug('[cw-loop] 分发画面预检失败(不阻塞): %s', e)

    def _resolve_frame_identity(self, screen) -> tuple[str | None, list]:
        """阶段一身份解析(模态 → 两段式 → 全扫描 → 对账行)。

        - **模态趟**(三段第一段,模态集 = ``CW_MODAL_FIRST_SCREENS``):
          decision overlay 各为全屏顶层弹窗(注册表语义声明),同帧与底屏家族
          (开商店/备战)共命中时模态必然在上层——先判模态与物理层序一致;
          排在 pending 预测之前是同一物理事实:pending 预测的底屏(如确认购买
          后预测开商店)与弹窗可能同帧,模态该胜。sim 侧零行为变化:整趟走
          ``sim_or_live_identity`` 包装,包装只在档名 ∈ 清单时返回。
        - **两段式**(实机专属,sim 身份 = 状态机呈现即预测同源):
          pending 非空 → 按序逐屏 ``is_target_screen`` 试,命中即返
          (pending 长度通常 ≤2,弹窗动作落地即弹的确定性预测);未中 →
          全扫描(反应式兜底不变)。机制依据:get_match_screen_name 按
          loader 序遍历、传入清单只作过滤集**不承序**——提速必须
          两段式,重排清单无效。
        - **候选过滤**:仅考虑 ``screen_name ∈ CW_DISPATCH_SCREENS`` 的
          pending 条目——aha 类条目的 screen_name = 备战底屏(识别标志挂备战档,
          无独立分发屏),命中备战名会落入无备战分支的身份分发死循环;
          此类条目不参与两段式,实机走反应式兜底(阶段三 aha 识别标志特殊
          规则)+ 兜底清收尾(overlay 生命周期契约aha 消费
          口径 = 实机兜底清空)。
        - **对账行**:pending 预测 vs 实扫不一致 → note_obs_event
          arbitrate 行(判据假阳/延迟呈现漂移警报;条目存活至备战底屏
          兜底清,反应式兜底不受影响;best-effort 不阻塞主链)。模态趟命中
          同样触发对账行 = 预测落空留证(模态该胜的帧上预测未兑现)。

        返回 ``(识别名, 参与两段式的 pending 预测子集)``。
        """
        match_name: str | None = None
        pending_pred: list = []
        if match_name is None:
            modal_names = tuple(sorted(cw_dispatch_tables.CW_MODAL_FIRST_SCREENS))
            match_name = cw_sim_ports.sim_or_live_identity(
                modal_names,
                lambda: get_match_screen_name(
                    self.ctx, screen,
                    screen_name_list=modal_names))
        if cw_sim_ports.mechanical_io_allowed():
            with contextlib.suppress(Exception):
                pending_pred = [
                    p for p in game_state_of(
                        self.ctx.cw_match.session).screen_changes.pending
                    if p.screen_name in self.CW_DISPATCH_SCREENS]
            for _pe in pending_pred:
                if match_name is not None:
                    break
                if is_target_screen(self.ctx, screen,
                                    screen_name=_pe.screen_name):
                    match_name = _pe.screen_name
                    break
        if match_name is None:
            match_name = cw_sim_ports.sim_or_live_identity(
                self.CW_DISPATCH_SCREENS,
                lambda: get_match_screen_name(
                    self.ctx, screen,
                    screen_name_list=self.CW_DISPATCH_SCREENS))
        if pending_pred and match_name is not None \
                and match_name not in {p.screen_name for p in pending_pred}:
            with contextlib.suppress(Exception):
                _gs_pa = game_state_of(self.ctx.cw_match.session)
                _gs_pa.note_obs_event(
                    'arbitrate', 'screen_changes',
                    {'predicted': [(p.kind, p.screen_name)
                                   for p in pending_pred],
                     'observed': match_name},
                    sig=ChannelSig(family='obs', actor='CwLoop',
                                   mode='read',
                                   group_id=f'gate:CwLoop@'
                                            f'{_gs_pa.write_seq + 1}'),
                    verdict='pending 预测未中(判据假阳或延迟呈现;兜底清收尾)')
        return match_name, pending_pred

    def _fallback_clear_pending(self) -> None:
        """备战底屏兜底清空(overlay 生命周期契约②)。

        认出备战家族画面(含压着奇遇介绍浮层的备战;阶段二认领)= 本轮分发(两段式 + 全扫描)未接住任何
        pending 条目 → 整列清,判据假阳条目最多活到下一轮分发。识别到
        弹窗屏不清——多弹窗条目逐个存活,在补给/遭遇屏期间一直活着
        直到进备战弹出被接住;弹窗真出现时阶段一全扫描照常命中
        (反应式兜底不变,清掉的只是预测优先权)。sim 不走本清(呈现即
        消费,由后端呈现检查收尾)。pending 空 = 直跳零开销;best-effort:
        无局/状态容器缺席不阻塞备战分发。
        """
        if not cw_sim_ports.mechanical_io_allowed():
            return
        try:
            _gs = game_state_of(self.ctx.cw_match.session)
        except Exception:   # noqa: BLE001  无局/状态容器缺席 = 无可清
            return
        if _gs.screen_changes.pending:
            clear_screen_changes(_gs)

    def __init__(self, ctx: SrContext, max_rounds: int | None = None,
                 stop_at_prep: bool = False, cleanup_delegate: bool = False):
        CwOperation.__init__(self, ctx, op_name='货币战争-对局循环')
        self._iter: int = 0
        # run 收尾:中止/卡死/停机局不走 3c 回大厅,收尾由
        # ``after_operation_done`` 钩子补置(成功/失败/停止全路径必达,
        # 检查未收尾 → 补收尾)。收尾 = close_run(零落盘,置跨局 run_id 重铸位)。
        self._summary_written: bool = False
        # 可控轮数(单/多轮验证 + 采样本):跑完 max_rounds 轮后停点,停点出口
        # 按 ``env_config.is_debug`` 分模式(debug 停备战屏采样;非 debug 交接
        # 弃局回大厅,重开由下一次 app 运行承载,见停点段注释)。
        # 轮次计数点 = 分支3「挑战成功」结算(每打赢 1 轮 +1);停点 = 分支1 备战 gate(rounds_done≥max → 停)。
        # None = 现行跑到对局结束/超时(向后兼容)。app 从 config.max_rounds 透传;run_operation 可直传。
        self._max_rounds: int | None = max_rounds
        # 退出调度专用(,CwEntryExit 路由⑤复用本 loop 的画面
        # 处理能力):True = 识别屏名 ∈ A 类名单(cw_screen_state.
        # PREP_DIRECT_EXIT_SCREENS,判定单一源)即 round_success 返回,
        # 不执行备战策略。退出侧「可交还备战态」判定引用同一常量——两侧
        # 判定同源是防「loop 停↔退出重派」互踢死循环的硬前提。
        self._stop_at_prep: bool = stop_at_prep
        # 耗尽出口模式开关(loop→exit 交接迭代 design.md §2.3/§2.4):
        # False = app 主路径(默认)——外环 fail-streak 耗尽出口为交接
        # success(status 以 STATUS_HANDOFF_PREFIX 开头),由 CurrencyWarApp
        # 退出收尾节点调 exit 清场退局(异常退出 = 预期内处置,非故障);
        # True = route⑤ 委托清理模式(唯一传参点 = cw_entry_exit
        # .delegate_loop)——委托实例失败计数从零重算,耗尽维持 round_fail
        # 现状语义,由 exit 节点重试承接;若也出口交接 success,exit 会误判
        # 清理完成 → 残局遗留且账面成功(静默失败)。
        self._cleanup_delegate: bool = cleanup_delegate
        # (轮计数 _rounds_done 已随结算链并入 CwScreenBattleWait → SettlementState
        # .rounds_done(05-battle §1);本类经 self._settle.rounds_done 读)
        # r119 停滞 watchdog 状态:画面指纹采样(OCR 关键词 frozenset 哈希)。
        # 战斗窗口宽限计时起点(monotonic;出战/战斗帧双入口赋值)。中断恢复的对局首帧
        # 可直接落战斗窗口(先于任何出战),必须在此初始化——否则 1213 行
        # ``self._settle.battle_ts = self._battle_ts`` 直接访问未初始化属性
        # (第八局接管实证:stop 间隙游戏自走进战斗,再起局即崩循环)。
        self._battle_ts: float | None = None
        # B4:跨局分配器实例(进程级单例——后验跨局累积;失败安全:任何异常静默禁用)
        self._allocator = _get_or_init_allocator(self.ctx)
        # 本局遥测 run_id(现役消费 = journal 行归属)。
        # 铸造单点 = establish_new_match 段1(入口链/兜底/商店防御漏斗内,
        # 先于状态容器第一行)——此处与入口链三分支 ensure 均为「认领」:
        # 同 session 的 open run 已在,不重铸(一段一 id;ensure 的 owner
        # 经 match.session 归一,与本处预铸 / 漏斗正铸比对恒等);
        # 中断恢复的对局/run_operation/恢复路径上 run 已收尾(_RUN_CLOSED)
        # → 按 gate 重铸,等价旧「每次 loop 执行新 run_id」语义。重整后
        # 入口链容器经 establish 漏斗自带 created_run_id,本处认领恒等。
        # difficulty:认领路径不消费该实参,铸造已在 establish 漏斗内携带
        # 难度(吸收段取 ctx 前捕获);此处传值仅为签名兼容。
        _diff_for_telemetry = self.ctx.cw_selected_difficulty or ''
        state.ensure_run_started(owner=self.ctx.cw_match,
                                 difficulty=_diff_for_telemetry)
        # match 建立/重建块 + 每局缓存清空 + 流程态字段,在 handle_init——
        # 框架语义:execute() 每次开头 _init_before_execute 调 handle_init,
        # __init__ 不随 execute 重入重跑。handle_init 含「每次运行重建」
        # 判据(容器记 created_run_id 比对当前 run,判据 = 2026-11-19-
        # resume-rebuild design §2.4),本处 ensure 先铸/认领的段即其
        # 「当前 run」基准。

    def handle_init(self) -> None:
        """run 级状态初始化(框架钩子:每次 execute() 开头由
        ``_init_before_execute`` 调用;见类注 R4-1 迁移说明)。"""
        # run 启动时刻/接管局标记在下方注入;首见结算屏标记
        # (relaunch 残留结算判据)现役宿主 = CwScreenBattleWait(SettlementState,
        # 05-battle §1)。
        # 每局清空 plane/round last-known-good(防跨局复用上局值;task#24)
        reset_phase_round_cache()
        # SrOperation 还没 last_screenshot(截图由 node runner 进 @operation_node 时给)→ 不能 read_game_state;
        # 新局初值经 create_session 唯一的每局全新创建入口承载(见 _iter==1 分支)。跨步状态进 strategy_state_of(session).target_comp
        # (替代旧 BuyShopCards._target_comp class-attr hack,语义等价:每局新建已是现行为)。
        # 每次运行重建(判据 = 2026-11-19-resume-rebuild design §2.4):容器
        # 是 run 级生命周期——上一运行未收尾残留的容器(假局提前 return/
        # 入口链 fail/停点重跑/直撞重跑)在本 run 首个 execute 判「旧 run」
        # 即弃旧重建(接管语义);手动逐轮(max_rounds=1 反复 run_operation)
        # 因此每轮重建容器 → 策略 target 每轮重选 + 探针每轮一次(已接受的
        # 工作流变更,裁定③);停 app / 手停 / 重启 server 后 cw_match 清
        # (None)→ 兜底建(takeover)。
        was_new: bool = self.ctx.cw_match is None
        # 战斗窗口驻留标志:出战成功置位 → 后续帧委托 CwScreenBattleWait 直到其
        # 完成(白名单/终局/bail);帧识别标志激活(中断恢复的对局/残留屏)为第二入口。
        self._battle_wait_active: bool = False
        self._cw_config: CurrencyWarConfig = CurrencyWarConfig(self.ctx.current_instance_idx)
        # 惰性 import 在分支前统一落位(兜底建与重建两分支共用;函数内第二处
        # import 会把名字绑定为局部,未走首分支时 UnboundLocalError)。
        from sr_od.application.currency_war.strategies.impl.cw_strategy import (
            discard_stale_match_container,
        )
        from sr_od.application.currency_war.strategies.impl.cw_strategy_manager import (
            establish_new_match,
        )
        if was_new:
            # match 建立(兜底分支):正常路径已由 CwEntryStart 在
            # 进对局时经 establish_new_match 前移建立(CwScreenBriefing
            # 直写 session 的时序前提);此处覆盖「绕过入口链直跑 loop」
            # 的场景(如 run_operation 单跑/继续进度直达备战,未经新局链
            # 专属画面),同一 helper 无逻辑分叉。兜底建 = 接管开局方式。
            establish_new_match(self.ctx, self._cw_config, 'takeover')
        # 每次运行重建判据(自足式):容器存在,且〔created_run_id 非 None ∧ != 当前
        # run(上次运行残留),或容器是手动局的〕→ 先 discard(establish 幂等直过
        # 不弃旧,显式前置)再 establish(takeover)。created_run_id None = 外部装配
        # 直构(sim/测试裸构造)→ 短路保留;本 run 内已建立/入口链新建
        # (created_run_id == 当前 run)且不是手动局的 → 保留。
        # 手动局的容器即使运行记录号与当前一致也弃置重建:它的账是 agent 经 MCP
        # 逐步调 op 逐次攒下的,没记全;沿用它,bot 会接着一份没记全的账打。
        match = self.ctx.cw_match
        if match is not None and (
                (match.created_run_id is not None
                 and match.created_run_id != state.current_run_id())
                or match.manual):
            reason = ('手动局的容器(bot 接管时弃置重建,不沿用)'
                      if match.manual else '跨 run 残留容器(每次运行重建)')
            discard_stale_match_container(self.ctx, reason)
            establish_new_match(self.ctx, self._cw_config, 'takeover')
            match = self.ctx.cw_match
        # 恢复局(locked-resume)检测状态:宿主 = CurrencyWarMatch 流程态字段
        # (字段定义注释见其声明处)。opened_via/created_run_id/probed 为
        # 建立时定值(重建即换新容器),不在此重置;per-run 重置面仅剩
        # 锁定两字段。
        match.locked_resume = False            # 锁定确认(探针零响应)→ 直接出战;per-run 重置
        match.locked_round = 0                 # 锁定确认时的轮次(遥测/日志对照用);per-run 重置
        # locked_sync_done 不在此重置(配对不变量):置 False 与锁定确认同帧
        # 配对、置 True 与发出核发出后写同帧配对;出战段仅经 locked_resume=True
        # 可达,未经锁定确认的 Match 依赖字段初值 True。
        # 战斗/结算链状态机 + CwScreenBattleWait 实例(05-battle §1 并入):
        # 结算读点/点继续/败局链/终局分叉的状态随 op 迁移,本 loop 只持引用
        # (3c 收尾/summary 读真值)。op 实例跨场复用(状态机生命周期 = 局级;
        # 每 execute 重handle_init → run 启动时刻/接管局标记随之刷新,与原
        # _run_start_ts/_first_settlement_seen 的 run 级语义一致)。
        # is_new_match 注入 = 开局方式判定(等价映射:旧 is_new_match=True
        # [兜底新建] ≙ opened_via=='takeover';方向判据 = design §2.6)。
        self._settle = SettlementState(
            run_start_ts=time.monotonic(),
            is_new_match=match.opened_via == 'takeover')
        self._battle_wait = CwScreenBattleWait(self.ctx, self._settle, self._cw_config)
        # 入口链 ctx 中转吸收(P3b 收缩:仅剩职级难度——难度确认屏读存
        # ctx.cw_selected_difficulty,非简报信箱域)。establish 漏斗已就地
        # 吸收并取走清空,本段仅覆盖不经漏斗的残留形态(幂等空转)。
        # 简报词缀/boss/敌人难度
        # 的 ctx 信箱已停用(「消灭 ctx 信箱」P3 批口径):唯一写点 =
        # CwScreenBriefing 直写 session,本段不再吸收。
        self._absorb_selected_difficulty(self.ctx.cw_match.session)

    def _absorb_selected_difficulty(self, session: StrategySession) -> None:
        """入口链职级难度 ctx 中转 → 状态容器(GameState)(终态契约:直写 gs.selected_difficulty)。
        """
        # 本局职级(CwEntryStart 难度确认屏读存 ctx.cw_selected_difficulty)
        # → gs.selected_difficulty 状态容器字段写入(3.5.1 接入调用;观察事实,遥测/对账消费)。
        if self.ctx.cw_selected_difficulty:
            from sr_od.application.currency_war.kernel.cw_game_state import (
                ChannelSig,
                gs_of_ctx,
            )
            gs_of_ctx(getattr(self, "ctx", None), session).write_logic(
                gs_of_ctx(getattr(self, "ctx", None), session).selected_difficulty,
                self.ctx.cw_selected_difficulty,
                produced_by='CwLoop',
                sig=ChannelSig(family='logic_action', actor='CwLoop',
                               screen='', mode='compute'))
            self.ctx.cw_selected_difficulty = None  # 取走清空(防跨局复用)

    def _cw4_counters_snapshot(self, session: Any) -> dict[str, int] | None:
        """策略行为观测计数局终聚合快照(R5  键并入载体,r5-migration-plan.md §2)。

        局终级全键聚合现归宿 = 局终域行载荷 ``MatchFinal.cw4_counters``
        (两收尾路径在 ``write_match_final`` 调用点现读传入)。取值 = 策略 state
        存储(``strategy_state_of(session).cw4_counters``)的**浅拷贝**
        (快照语义,防收尾后策略侧续写串账);session 缺/存储未初始化
        (策略未进 mandate_v1)→ None = 诚实缺省,与「零计数空 dict」
        可辨。
        """
        if session is None:
            return None
        counters = getattr(strategy_state_of(session), 'cw4_counters', None)
        return dict(counters) if isinstance(counters, dict) else None

    def _invalidate_tracked_on_takeover(self) -> None:
        """接管检测确认点 → 状态容器(GameState)观察态失效(tracked_account_observed=False)。

        写点 = 战斗帧恢复检测确认点(本类唯一现役写点;接管检测两确认点的
        备战帧确认点已迁 CwScreenPrep 特殊流程段,actor=CwScreenPrep、
        write_logic 调用形态同款——两确认点分流登记见 kernel/cw_game_state.py
        tracked_account_observed 字段注,迭代 2026-11-18-prep-special-flow)。
        历史同口第二写端 = 恢复局旗标 resumed_match,已随零消费
        停用(迭代-node-advance-action-report)——恢复检测
        本体(战斗帧恢复门/relaunch 残留处理)不受影响。
        best-effort 不阻塞分派;session 缺(局外/桩)静默跳过。
        """
        try:
            match = getattr(self.ctx, 'cw_match', None)
            session = getattr(match, 'session', None) if match is not None \
                else None
            if session is None:
                return
            from sr_od.application.currency_war.kernel.cw_game_state import (
                ChannelSig,
                gs_of_ctx,
            )
            _gs = gs_of_ctx(getattr(self, "ctx", None), session)
            #  观察态失效(接管):状态容器观察态字段写 False——tracked 主
            # 账值自本事件起不可消费,商店策略门(flow.decide_shop_action,
            # 判定单一源 = kernel tracked_unobserved)据此关店返回主循环,
            # 备战环 heavy 观察(reconcile_tracking 屏幕真值写回)置 True
            # 完成锚定后再进店;店内零原地重建。重置/账失效类事件出现时
            # 同口写 False(语义登记 = game state 字段注)。
            _gs.write_logic(
                _gs.tracked_account_observed, False,
                produced_by='CwLoop', evidence='takeover_invalidation',
                sig=ChannelSig(family='logic_action', actor='CwLoop',
                               mode='compute'))
        except Exception as e:  # noqa: BLE001  失效写入不阻塞分派
            log.debug(f'[cw-loop] 接管观察态失效写入跳过: {e}')

    def _dispatch_screen_op(
        self,
        op: Any,
        *,
        journal_name: str,
        frame_tag: str | None,
        wait: float,
        on_fail_retry: bool = False,
        on_result: Callable[[bool, Any], OperationRoundResult | None] | None = None,
        chain_key: str | None = None,
    ) -> OperationRoundResult:
        """画面分支统一 dispatch 包装(外循环唯一新增结构)。

        统一面 = 留存证据帧 + [cw-op] 主日志行 + 结果映射;分支特有守卫钩子
        走 ``on_result`` 调用点邻接闭包,**禁塞进本包装本体**(包装知晓分支
        语义 = 分工倒退)。判定识别标志/排他/序位/守卫域仍全部在外循环分支体。

        :param op: 画面 op 实例(有 ``execute()``)或零参可调用——可调用返回
            ``(ok, detail)`` 元组时经 ``_FnResult`` 适配(0n 的 visit_open_shop
            形),返回 OperationRoundResult 时链形透传(3c 恢复链/收尾链,
            轮次结果即分支出口,outcome = 非 FAIL/RETRY 即 ok)。
        :param journal_name: [cw-op] 日志行的 op 名(复盘「分发了谁」直读键)
        :param frame_tag: 决策帧 tag;None = 跳过落帧(留存证据面零扩的可退选项)
        :param wait: 默认映射的 round_wait 等待秒数
        :param on_fail_retry: True = op 失败映射 loop 级 round_retry(与既有
            分支内联 round_retry 消费同一 retry 池);False = 失败也 round_wait
        :param on_result: 守卫钩子回调 ``(ok, res) -> round | None``;返回
            None = 走默认映射,返回 round 对象 = 覆盖默认返回(如外环 fail 预算超限
            round_fail)。调用点 = execute 之后、[cw-op] 行落点之前。
        :param chain_key: 链形分支的**链级计数键**——一个分支体内多次 dispatch
            的链形分支必须传同一值,使链内各 op 的 fail 计入同一计数窗(同键
            累加,消除按各自 journal 名交替计数的异键归一);缺省 None = 计数键
            仍 = ``journal_name``,单发分支逐位不变。只进防线计数,不上
            [cw-op] 日志行(journal 行消费面不变)。
        :return: 分支的轮次结果

        环级 fail 重派防线:推进型 op 的 ok → 连续 fail 计数窗归零
        (``op_fail_redispatch_tick``);清理型 op(登记单一源 =
        ``cw_dispatch_tables.FAIL_STREAK_NON_CLEARING_JOURNALS``)的 ok
        保留计数窗(画面恢复不解除粘滞根因,活锁根治面);fail 连续达
        ``OP_FAIL_REDISPATCH_LIMIT`` → 显式停机交上层(出口按
        ``cleanup_delegate`` 分流,见防线出口契约),取代「fail → round_wait
        零预算重派」的无界空转。
        分型按 ``journal_name`` 查表(op 身份属性;链形分支的 chain_key 只
        归组计数不改分型,现役链形两 op 均为推进型)。
        计数/判定位于 hook 早退之后 → hook 仍可以自身轮次结果短路
        (结构性先于本网);链形透传分支(3c)不经本网(各有自身预算)。

        防线出口契约(双出口;消费方 = 链形分支链首判定与 app 交接判定):
        对画面 op(经 ``execute()`` 收敛为 ``OperationResult``)op 自身失败
        被吸收映射 wait/retry,FAIL 枚举与交接前缀 success 都只从防线段
        产生,按 ``cleanup_delegate`` 分流——
        - False(app 主路径默认):``round_success`` 且 status 以
          ``STATUS_HANDOFF_PREFIX`` 开头(交接出口,后缀 = 触发计数键;
          异常退出 = 预期内处置,app 退出收尾节点按前缀判定后调 exit
          清场退局);
        - True(route⑤ 委托清理):``round_fail``(现状文案)——委托实例
          失败计数从零重算,出口交接 success 会让 exit 误判清理完成。
        链形分支的链首调用方按**双条件**判定「防线已触发」并透传早退:
        ``result == FAIL``(接委托模式 fail 出口)**或** status 带交接
        前缀(接主路径 success 出口)。``on_result`` 钩子覆盖返回 FAIL
        时语义 = 链首显式失败应停,FAIL 条件同样接住;两种模式链尾都
        不空跑。

        LIMIT 的链形预算语义:链形分支下 ``OP_FAIL_REDISPATCH_LIMIT`` 计的
        是「连续 fail **分发次数**」——粘滞形态每个分发轮链首+链尾各 fail
        一次、烧 2 次 fail 事件,达限 ≈ LIMIT/2 向上取整个分发轮
        (LIMIT=5 ≈ 3 轮),与单发分支「LIMIT = 5 个循环轮」的标定口径不同。
        仍显式有界停机、方向无害,但链形分支的轮数不可按单发口径推算,
        以本申报为准。

        异常安全:``op`` 体或 ``on_result`` 抛异常时,补落
        outcome='error' 的 [cw-op] 行后原样上抛——异常语义归节点级重试链
        不变;结果映射(round_wait/retry)在日志行之后,映射段异常不产生
        双行。
        """
        if frame_tag is not None:
            save_decision_frame(self, frame_tag, self.last_screenshot)
        _op_t0 = time.monotonic()
        _op_pos = _dispatch_pos(getattr(self, 'ctx', None))
        try:
            if hasattr(op, 'execute'):
                res = op.execute()
            else:
                raw = op()
                res = (_FnResult(bool(raw[0]), str(raw[1] if len(raw) > 1 else ''))
                       if isinstance(raw, tuple) else raw)
            # ok 判定(原 telemetry.op_journal.resolve_dispatch_ok 判定体
            # 随其模块停用就地内联回迁,判定逐位不变)——round-result 型
            # 返回只有 result 枚举,非 round-result 型走 OperationResult
            # .success;禁合并成单一 getattr(res, 'success') 形态,那会让
            # 成功恒记 fail(r1 验收缺陷 1 实证)。
            if isinstance(res, OperationRoundResult):
                ok = res.result not in (OperationRoundResultEnum.FAIL,
                                        OperationRoundResultEnum.RETRY)
            else:
                ok = res is not None and getattr(res, 'success', False)
            if ok:
                # 推进型 ok = 屏幕证实推进 → 连续 fail 窗归零(fail 间歇重置;
                # 含 hook 覆盖返回的 ok 路径)。清理型 ok(登记表成员)保留窗口:
                # 画面恢复不解除粘滞根因,活锁形态(fail↔清理 ok 交替)的计数
                # 能累到上限响亮出口(分型查表单一源 = cw_dispatch_tables)。
                (self._op_fail_streak_key,
                 self._op_fail_streak_n) = op_fail_redispatch_tick(
                    getattr(self, '_op_fail_streak_key', None),
                    getattr(self, '_op_fail_streak_n', 0),
                    chain_key or journal_name, True,
                    ok_clears=(journal_name not in
                               cw_dispatch_tables.
                               FAIL_STREAK_NON_CLEARING_JOURNALS))
            hook_ret = on_result(ok, res) if on_result is not None else None
            _log_cw_op(journal_name, _op_pos, time.monotonic() - _op_t0,
                       'ok' if ok else 'fail')
        except Exception as e:   # noqa: BLE001  出口行补发后原样上抛(异常
        # 处理归节点级重试链,包装保 [cw-op] 行闭合)。
            _log_cw_op(journal_name, _op_pos, time.monotonic() - _op_t0,
                       'error', str(e)[:120])
            raise
        if isinstance(res, OperationRoundResult):
            return res if hook_ret is None else hook_ret
        if hook_ret is not None:
            return hook_ret
        #  外环 op-fail 重派防线(位次契约:hook 早退/链形透传之后
        # → 专用守卫结构性先于本网,见 OP_FAIL_REDISPATCH_LIMIT 注):
        # 无判读 fail 的空转在环级转显式停,fail 语义判读仍归 op 层。
        if not ok:
            (self._op_fail_streak_key,
             self._op_fail_streak_n) = op_fail_redispatch_tick(
                getattr(self, '_op_fail_streak_key', None),
                getattr(self, '_op_fail_streak_n', 0),
                chain_key or journal_name, False)
            if self._op_fail_streak_n >= self.OP_FAIL_REDISPATCH_LIMIT:
                try:
                    _cap_shot = self.save_screenshot(prefix='op_fail_cap')
                except Exception:   # noqa: BLE001  留存证据失败不阻塞停机
                    _cap_shot = ''
                if self._cleanup_delegate:
                    # 委托清理模式:耗尽维持 fail(现状文案),exit 节点重试
                    # 承接(交接 success 会让 exit 误判清理完成 → 残局遗留)。
                    log.error('[cw!][loop] %s 连续 %d 次 fail(末次 status=%s)'
                              '→ round_fail 交上层处置(外环无界重派防线,'
                              'shot=%s)', journal_name, self._op_fail_streak_n,
                              getattr(res, 'status', ''), _cap_shot)
                    return self.round_fail(
                        status=f'{journal_name} 连续 fail 超上限(交上层处置)')
                # app 主路径:耗尽出口 = 交接 success(异常退出 = 预期内处置),
                # 后缀 = 触发计数键,app 退出收尾节点按前缀判定后调 exit 清场。
                _handoff_key = chain_key or journal_name
                log.error('[cw!][loop] %s 连续 %d 次 fail(末次 status=%s)'
                          '→ 交接上层处置(exit 清场退局;外环无界重派防线,'
                          'shot=%s)', _handoff_key, self._op_fail_streak_n,
                          getattr(res, 'status', ''), _cap_shot)
                return self.round_success(
                    status=f'{STATUS_HANDOFF_PREFIX}{_handoff_key}')
        if on_fail_retry and not ok:
            return self.round_retry(wait=wait)
        return self.round_wait(wait=wait)


    def _last_true_hp(self, fallback_hp: int | None) -> int | None:
        """收尾 final_hp 真值源(r3 live 修):结算链内存轨迹的末条真 hp。

        hp 轨迹由 CwScreenBattleWait 结算链维持
        (SettlementState.last_outcome_hp, 05-battle §1 并入);
        死局回大厅 fallback 兜底常为 100(hp_readable=False 污染读面的
        旧码行;状态容器 hp 由结算覆盖/观察漏斗质量门写入,兜底面不复现)。
        """
        hp = self._settle.last_outcome_hp
        return hp if hp is not None else fallback_hp

    def after_operation_done(self, result: '_OperationResult') -> None:
        """局终 runs summary 收尾(收尾挂本钩子而非 loop 顶:``operation.execute()``
        每轮前(operation.py:408)先查 ``is_context_stop``,stop 到达后 ``loop()``
        不再被调——loop 顶检查不可达)。
        本钩子在 ``execute()`` 全路径收尾(after_operation_done 对成功/失败/停止
        必达,operation.py:492):未写 summary 的对局在此补写,hp/plane/round
        取最后已知值(session 状态容器单例;hp 走 ``_last_true_hp`` 防兜底值毒化),
        result='stopped'(停止) / 'abandoned'(超时/异常退出)。
        """
        super().after_operation_done(result)
        self._write_terminal_summary_if_needed()

    # (局终归档现役归宿 = 已落位(gs_prov=快照来源注记/局终速查=
    #  match_final 行);存量数据文件归档只读
    # (不删不写,裸读考古,r5-migration-plan §4-6))

    def _write_terminal_summary_if_needed(self) -> None:
        """局终/中止收尾(幂等:_summary_written 守卫)。

        正常终局(3c 回大厅)已收尾 → 跳过。停止/超时/异常 → 取最后已知值补收尾。
        P4R4 假局守卫语义修正(run_20260903_004418 超时 fail / run_20260903_
        204908 stop 两实例 runs 缺行定位):旧守卫「零 outcome = 假局不写」
        把**部署死循环等零结算阶段的真局**也吞了(2 小时 400 轮循环、备战
        观察全程活动,却因无战斗/补给结算行被当成开局失败)。
        新判定:**「从未观察到对局态」才算假局**(状态容器节点未观察 ∧ 零
        outcome = 开局即失败,镜像 3c 守卫;last_state 缺失判定随链停用
        换源 = ``gs.node.value is None``,观察漏斗每帧刷新节点);只要
        观察过对局态或有过任一结算行,就是真局,必走收尾。

        本收尾现役面 = match_final 收尾行(含计数聚合)+ run 收尾位
        (跨局 run_id 重铸承接口)+ 档案装配。
        """
        if self._summary_written:
            return
        _m = self.ctx.cw_match
        _sess = getattr(_m, 'session', None) if _m is not None else None
        from sr_od.application.currency_war.kernel.cw_game_state import (
            gs_of_ctx,
            plane_of,
            round_num_of,
            write_match_final,
        )
        _gs = gs_of_ctx(getattr(self, "ctx", None), _sess) if _sess is not None else None
        _observed = _gs is not None and _gs.node.value is not None
        _has_outcome = not (self._settle.last_outcome_hp is None
                            and self._settle.rounds_done == 0)
        if not _observed and not _has_outcome:
            return   # 真假局:从未观察到对局态也无结算痕迹(开局即失败)
        try:
            _stopped = bool(getattr(self.ctx.run_context, 'is_context_stop', False))
            _gs_hp = (_gs.hp.value if _gs is not None else None)
            _final_hp = self._last_true_hp(_gs_hp if _gs_hp is not None else 0)
            # match_final 局终收尾行(在线接入调用,非正常终局形态;判定序
            # 停止>败局>plane==3>abnormal 与 close_run result 同源;写口
            # 段内幂等 G12,best-effort;先于 close_run 落局时间窗)。
            try:
                from sr_od.application.currency_war.obs.cw_observation import (
                    resolve_final_type,
                )
                _mf_type = resolve_final_type(
                    stop_requested=_stopped,
                    saw_defeat=self._settle.saw_defeat_settlement,
                    plane_reached=(plane_of(_gs) if _observed else 1),
                    rounds_played=_has_outcome)
                if _gs is not None and _mf_type is not None:
                    write_match_final(
                        _gs, final_type=_mf_type,
                        plane=(plane_of(_gs) if _observed else 1),
                        round_num=(round_num_of(_gs) if _observed else 1),
                        hp=(int(_final_hp) if _final_hp else None),
                        gold=(_gs.gold.value if _observed else None),
                        streak=(_gs.streak.value if _observed else None),
                        backfilled=(_mf_type == 'abnormal'),
                        # 策略行为观测计数局终聚合(R5  键并入载体;
                        # 收尾时点现读快照,先于 close_run,聚合随时点真值)。
                        cw4_counters=self._cw4_counters_snapshot(_sess),
                        note=('online:w75_stopped' if _stopped
                              else 'online:w75_abandoned'))
            except Exception as e:   # noqa: BLE001  观测旁路,不阻塞收尾
                log.warning('[cw][loop] match_final 收尾行写入失败(不阻塞): %s', e)
            state.close_run(
                result='stopped' if _stopped else 'abandoned',
                plane_reached=plane_of(_gs) if _observed else 1,
                rounds_survived=round_num_of(_gs) if _observed else 1,
                final_hp=int(_final_hp or 0),
                notes=('stopped:operation 收尾(W75)' if _stopped
                       else 'abandoned:operation 异常收尾(W75)'))
            self._summary_written = True
            log.info('[cw][loop] 局终 summary 收尾:%s p%s-r%s hp=%s',
                     'stopped' if _stopped else 'abandoned',
                     plane_of(_gs) if _observed else 1,
                     round_num_of(_gs) if _observed else 1, _final_hp)
            # 按局存档装配随补写收尾(P4R4:非正常终局此前只在 3c 装配,
            # 补写的 runs 行没有装配机会 → 对局档案缺该局;失败不阻塞)。
            try:
                from sr_od.application.currency_war.telemetry import match_archive
                match_archive.assemble_pending(
                    state.get_recorder().replay_dir)
            except Exception as e:   # noqa: BLE001  观测旁路,best-effort
                log.warning('[cw][loop] 局终装配失败(不阻塞): %s', e)
        except Exception as e:   # noqa: BLE001  遥测 best-effort,不阻塞退出
            log.warning('[cw][loop] 局终 summary 收尾失败(不阻塞): %s', e)


    # 补给节点完成事实的现役归宿 = 快照行自带域(journal)。

    def _route_clear_stale_payloads(self, match_name: str | None) -> None:
        """路由点陈旧清点(策略器终态契约,契约形状 = flow/session.md):画面附加域离屏是
        结构事实非失读(显式例外),插入位置钉在「识别产出后、身份分发前」,
        复用当轮识别结果零二次识别。

        语义三定义(design §2.3):命中映射内屏 = 只清属屏 ≠ 它的槽;
        映射外建档屏 / 非身份分支 / 未识别 = 清全部十槽(该语境无任何 decide
        消费,清点只影响审计面);`shop` route_clearable=False 此插入位置跳过
        (清点源 = CwActionCloseShopParam 分支 + prep 相位 miss 分支两处显式口独占)。
        已 None 跳过(不占 write_seq 不落 journal)。早退轮(stop_at_prep)
        发生在识别前,本插入位置不执行、顺延下次路由周期——陈旧窗口内无 decide
        消费(早退屏非映射属屏)。

        sig: family/mode 同既有 CwActionCloseShopParam 分支清点行常量源(family='obs',
        mode='read'),actor 单列 'cw_loop_route_clear' 供 journal 行过滤。
        状态容器未建立(loop 兜底直跑早期)
        静默跳过(best-effort;无状态容器 = 无可陈旧面)。
        """
        from sr_od.application.currency_war.kernel.cw_game_state import (
            _PAYLOAD_DOMAINS,
            ChannelSig,
        )
        _match = getattr(self.ctx, 'cw_match', None)
        _gs = getattr(_match, 'gs', None)
        if _gs is None:
            return
        for slot_name, (own_screen, route_clearable) in _PAYLOAD_DOMAINS.items():
            if not route_clearable:
                continue
            if match_name is not None and own_screen == match_name:
                continue   # 属屏在屏:本槽是当前画面 payload,保活
            slot = getattr(_gs, slot_name)
            if slot.value is None:
                continue   # 已 None 跳过:不占 write_seq 不落 journal
            _gs.leave_screen(slot, sig=ChannelSig(
                family='obs', actor='cw_loop_route_clear',
                screen=match_name or '', mode='read'))

    def _dispatch_identity_screen(self, name: str, screen) -> OperationRoundResult:
        """阶段一身份命中的画面处理器(键 = 建档屏名,判据 = 各画面 id_mark 组合)。

        各分支 = 对应画面的处理逻辑(派发参数/journal 名/frame_tag/on_result
        与画面一一对应);本方法只做「屏名 → 处理」的精确匹配,
        分支间无顺序语义(键互斥)。新增画面 = 建档(语料两向验证)+ 本方法加分支
        + CW_DISPATCH_SCREENS 登记,三处缺一不可。
        """
        if name == '货币战争-银狼升星':
            # 失败 round_retry(消费 retry 池,原选择装备重试分支同语义)
            return self._dispatch_screen_op(
                CwScreenYinLang(self.ctx), journal_name='策划事件',
                frame_tag='overlay_planner', wait=2,
                on_fail_retry=True)

        if name == '货币战争-位面详情':
            # 验消失迁入 op(单尝试);关不掉 → on_fail_retry 映射 round_retry
            return self._dispatch_screen_op(
                CwScreenPlaneDetail(self.ctx), journal_name='位面详情',
                frame_tag='overlay_plane_detail', wait=1.0,
                on_fail_retry=True)

        if name == '货币战争-备战-奇兽花园选择':
            # 选卡 = 推进型(成功改变对局内容),不进 FAIL_STREAK_NON_CLEARING_JOURNALS。
            return self._dispatch_screen_op(
                CwScreenChimeraSelect(self.ctx), journal_name='奇兽花园选择',
                frame_tag='overlay_chimera_select', wait=2)

        if name == '货币战争-备战-梦境交织共舞':
            # 确认 = 推进型(选满舞伴即推进),不进 FAIL_STREAK_NON_CLEARING_JOURNALS。
            return self._dispatch_screen_op(
                CwScreenDreamInterweaveSelect(self.ctx), journal_name='梦境交织共舞',
                frame_tag='overlay_dream_dance', wait=2)

        if name == '货币战争-备战-机心巧匠改装':
            # 确认 = 推进型(选定模组即推进),不进 FAIL_STREAK_NON_CLEARING_JOURNALS。
            return self._dispatch_screen_op(
                CwScreenMachinistModuleSelect(self.ctx), journal_name='机心巧匠改装',
                frame_tag='overlay_machinist_module', wait=2)

        if name == '货币战争-遭遇节点':
            return self._dispatch_screen_op(
                CwScreenEncounter(self.ctx), journal_name='遭遇节点',
                frame_tag='overlay_encounter', wait=2)

        if name == '货币战争-敌人信息浮层':
            # 情报查看浮层关闭(零恢复动作;关不掉 → on_fail_retry 映射
            # round_retry。退出链 route⑤ 内联特判的清偿承接点:该链委托本
            # loop 处理浮层,同走本分支)
            return self._dispatch_screen_op(
                CwScreenEnemyInfo(self.ctx), journal_name='敌人信息浮层',
                frame_tag='overlay_enemy_info', wait=1.0,
                on_fail_retry=True)

        if name == '货币战争-未达上限警告':
            return self._dispatch_screen_op(
                CwScreenDeployNotFull(self.ctx), journal_name='未达上限确认',
                frame_tag='overlay_deploy_not_full', wait=3)

        if name == '货币战争-投资策略':
            # 横幅中间态(展开动画)帧身份天然 miss,不会进入本分支——该态
            # 不处理,由阶段二守卫等待(用户裁定:横幅中间态不处理)。
            return self._dispatch_screen_op(
                CwScreenInvestStrategy(self.ctx), journal_name='投资策略',
                frame_tag='overlay_invest_strategy', wait=2)

        if name == '货币战争-补给':
            return self._dispatch_screen_op(
                CwScreenSupplyNode(self.ctx), journal_name='补给节点',
                frame_tag='overlay_supply', wait=2)

        if name == '货币战争-武装箱弹窗':
            return self._dispatch_screen_op(
                CwScreenArmoryBox(self.ctx), journal_name='武装箱',
                frame_tag='overlay_armory_box', wait=2)

        if name == '货币战争-备战-武装箱选择':
            return self._dispatch_screen_op(
                CwScreenBoxPick(self.ctx), journal_name='武装箱选择',
                frame_tag='overlay_box_pick', wait=1.5)

        if name == '货币战争-商店刷新概率表':

            def _on_refresh_odds(ok: bool, _res: Any) -> None:
                log.info('[cw-loop] 概率表弹窗 → 点× 关闭(ok=%s)', ok)

            return self._dispatch_screen_op(
                CwScreenRefreshOddsPopup(self.ctx), journal_name='商店刷新概率表',
                frame_tag='overlay_refresh_odds', wait=1.5,
                on_result=_on_refresh_odds)

        if name == '货币战争-星徽秘典弹窗':
            return self._dispatch_screen_op(
                CwScreenBookcard(self.ctx), journal_name='星徽秘典',
                frame_tag='overlay_bookcard', wait=2)

        if name == '货币战争-备战-专家邀请函':
            return self._dispatch_screen_op(
                CwScreenExpertInvite(self.ctx), journal_name='专家邀请函',
                frame_tag='overlay_expert_invite', wait=2)

        if name == '货币战争-商店卡牌详情':

            def _on_shop_card_detail(ok: bool, _res: Any) -> None:
                log.info('[cw-loop] 商店卡牌详情弹窗 → 点X关闭(ok=%s)', ok)

            # 关不掉 → on_fail_retry 映射 round_retry(落地判定 = op 内落地复查
            # 与观察侧对账,非动作层验效——零验证批(用户裁定:动作层不做效果验证,判效归下一帧观察))
            return self._dispatch_screen_op(
                CwScreenShopCardDetailPopup(self.ctx), journal_name='商店卡牌详情',
                frame_tag='overlay_shop_card_detail', wait=1.5,
                on_result=_on_shop_card_detail, on_fail_retry=True)

        if name in _LOCK_RETURN_AREAS:
            _lock_screen = name
            _lock_area = _LOCK_RETURN_AREAS[name]

            def _on_prep_locked(ok: bool, _res: Any,
                                _ls: str = _lock_screen) -> None:
                log.info('[cw-loop] 暗色锁定态(%s)→ 点返回按钮(success=%s)',
                         _ls, ok)

            # 多画面档一份 op 类,分发处传命中的那对(带参构造);对照表 =
            # _LOCK_RETURN_AREAS
            return self._dispatch_screen_op(
                CwScreenPrepLockedReturn(self.ctx, _lock_screen, _lock_area),
                journal_name='备战暗色锁定', frame_tag='overlay_lock',
                wait=1.5, on_result=_on_prep_locked)

        if name == '货币战争-备战-开商店':
            # 转交商店访问路径:策略器逐动作决策 → CwActionCloseShopParam 终结收店。
            # 深度防御保留:达标分支浮层扫描与 CwScreenPrep 环入口守卫降级为单点兜底。
            _so_counters = getattr(strategy_state_of(
                self.ctx.cw_match.session), 'cw4_counters', None)
            if isinstance(_so_counters, dict):
                _so_counters['branch_shop_open_hit'] = \
                    _so_counters.get('branch_shop_open_hit', 0) + 1
            _prep = CwScreenPrep(self.ctx)

            def _on_shop_visit(ok: bool, res: Any) -> OperationRoundResult | None:
                if isinstance(_so_counters, dict):
                    _k = 'branch_shop_open_visit_ok' if ok \
                        else 'branch_shop_open_visit_fail'
                    _so_counters[_k] = _so_counters.get(_k, 0) + 1
                log.info('[cw-loop] 开商店态(备战子态族)→ 商店访问路径'
                         '(策略器决策+关店终结)(ok=%s detail=%s)',
                         ok, getattr(res, 'status', ''))
                return None   # 默认映射 round_wait(1.5)

            # visit_open_shop 返回 (ok, detail) 元组 → 包装可调用形经 _FnResult 适配
            return self._dispatch_screen_op(
                _prep.visit_open_shop, journal_name='商店访问',
                frame_tag='overlay_shop_open', wait=1.5, on_result=_on_shop_visit)

        if name == PIONEER_SHOP_SCREEN_NAME:
            # 压在备战上的商店面板:遮罩吃点击、锁住出战钮,备战 op 在它上面跑不了 →
            # 点左缘徽记收回,下一帧回备战分支。首开空池锁住态收不回 → op 显式失败,
            # 连续失败达上限停局(bot 不使用开拓商店、不代买解锁)。
            return self._dispatch_screen_op(
                CwScreenPioneerShopClose(self.ctx), journal_name='开拓商店收起',
                frame_tag='overlay_pioneer_shop', wait=1.5, on_fail_retry=True)

        if name == BLACK_MARKET_SCREEN_NAME:
            # 翡翠在场上时每进一个新节点自动弹出,盖住棋盘上半部 → 点面板外空白收回,
            # 下一帧回备战分支(关闭无损失,想看时从徽记随时再开)。
            return self._dispatch_screen_op(
                CwScreenBlackMarketClose(self.ctx), journal_name='黑市商店关闭',
                frame_tag='overlay_black_market', wait=1.5, on_fail_retry=True)

        if name == '货币战争-提示-前台无角色':
            # 零恢复动作语义(op 内同申报):确认关弹窗即结束本次访问,不重部署
            # 不补发出;「前台无角色」根因处置归部署面决策,弹窗分支不自愈。
            # 弹窗残留 = 本分支再入派发,天然幂等。
            return self._dispatch_screen_op(
                CwScreenNoFrontHint(self.ctx), journal_name='前台无角色确认',
                frame_tag='overlay_frontless', wait=1.0)

        if name == '货币战争-BOSS简报':

            def _on_boss_briefing(ok: bool, res: Any) -> None:
                log.info('[cw-loop] BOSS 简报 → CwScreenBossBriefing → %s',
                         getattr(res, 'status', ''))

            return self._dispatch_screen_op(
                CwScreenBossBriefing(self.ctx), journal_name='BOSS简报',
                frame_tag='flow_boss_briefing', wait=1.0,
                on_result=_on_boss_briefing)

        if name == '货币战争-位面过渡':
            # boss 排他(判别单一源消费;第五局 1-9 形态的纵深):boss 帧标题
            # 「强敌来袭」被 OCR 误读击穿时,其底图位面节点识别标志若可读,阶段一
            # 身份会命中本分支 → 误派过渡 op 空 fail。命中 boss 判别片段即
            # 接管派发 boss op 正面推进(两屏共享的「点击空白处继续」位置
            # 不同,不作判据)。
            from sr_od.application.currency_war.operations.cw_screen.cw_screen_boss_briefing import (
                is_boss_briefing_texts as _boss_frame,
            )
            from sr_od.application.currency_war.operations.cw_screen.cw_screen_boss_briefing import (
                read_ocr_texts as _frame_texts,
            )
            if _boss_frame(_frame_texts(self.ctx, screen)):
                log.info('[cw-loop] 位面过渡身份帧含 boss 判别片段 → 接管派发'
                          ' BOSS 简报(标题误读/位面识别标志可读的 boss 帧)')

                def _on_boss_takeover(ok: bool, res: Any) -> None:
                    log.info('[cw-loop] BOSS 简报(位面过渡身份排他接管) → %s',
                             getattr(res, 'status', ''))

                return self._dispatch_screen_op(
                    CwScreenBossBriefing(self.ctx), journal_name='BOSS简报',
                    frame_tag='flow_boss_briefing', wait=1.0,
                    on_result=_on_boss_takeover)

            def _on_plane_transition_identity(ok: bool, res: Any) -> None:
                log.info('[cw-loop] 位面过渡 → CwScreenPlaneTransition → %s',
                         getattr(res, 'status', ''))

            return self._dispatch_screen_op(
                CwScreenPlaneTransition(self.ctx), journal_name='位面过渡',
                frame_tag='flow_plane_transition', wait=1.0,
                on_result=_on_plane_transition_identity)

        if name == '货币战争-简报':

            def _on_briefing(ok: bool, res: Any) -> None:
                log.info('[cw-loop] 位面简报 → CwScreenBriefing → %s',
                         getattr(res, 'status', ''))

            return self._dispatch_screen_op(
                CwScreenBriefing(self.ctx), journal_name='位面简报',
                frame_tag='flow_briefing', wait=1.0, on_result=_on_briefing)

        if name == '货币战争-投资环境':
            from sr_od.application.currency_war.operations.cw_screen.cw_screen_invest_env import (
                CwScreenInvestEnv,
            )

            def _on_invest_env(ok: bool, res: Any) -> None:
                log.info('[cw-loop] 投资环境 → CwScreenInvestEnv → %s',
                         getattr(res, 'status', ''))

            def _on_wait_one_one(ok: bool, res: Any) -> None:
                log.info('[cw-loop] 等待1-1 → CwScreenWaitOneOne → %s',
                         getattr(res, 'status', ''))

            # 链序保留(用户裁定特殊等待):环境 op → 等 1-1 备战画面 op;
            # 两 op 两对 journal 行(投资环境补行)。链形分支契约接线:两 dispatch
            # 传同一 chain_key 归组计数(链内交替 fail 不再异键归一);链首出口
            # 按**双条件**判定防线已触发并透传早退,不空跑链尾(达限后继续等
            # 1-1 超时无意义):FAIL 枚举 = 委托清理模式防线 fail 或钩子覆盖
            # 显式失败,status 带交接前缀 = app 主路径防线交接 success
            # (双出口契约见包装 docstring)。
            _first = self._dispatch_screen_op(
                CwScreenInvestEnv(self.ctx), journal_name='投资环境',
                frame_tag='flow_invest_env', wait=0,
                on_result=_on_invest_env, chain_key='投资环境链')
            if (_first.result == OperationRoundResultEnum.FAIL
                    or (_first.status or '').startswith(STATUS_HANDOFF_PREFIX)):
                return _first   # 防线触发出口透传(委托模式停交上层 / 主路径交接)
            return self._dispatch_screen_op(
                CwScreenWaitOneOne(self.ctx), journal_name='等待1-1',
                frame_tag='flow_wait_one_one', wait=1.0,
                on_result=_on_wait_one_one, chain_key='投资环境链')

        if name == '货币战争-备战-角色详情':
            # 右侧面板识别标志区与大面板帧独占(与商店卡牌详情两识别标志同帧命中天然互斥);空白关+验效迁 op。
            return self._dispatch_screen_op(
                CwScreenRoleDetailOverlay(self.ctx), journal_name='详情弹窗',
                frame_tag='overlay_role_detail', wait=1.5,
                on_fail_retry=True)

        if name == '货币战争-星徽详情':
            # 两识别标志同帧命中判定已由建档组合承载;点X 关迁入 op(「不用 ESC」理由随迁 op)
            return self._dispatch_screen_op(
                CwScreenEmblemDetailPopup(self.ctx), journal_name='星徽详情',
                frame_tag='overlay_emblem_detail', wait=1.5)

        if name == '货币战争-中断挑战弹窗':
            # 真 modal:绝不点「放弃并结算」(语义红线随迁 CwScreenInterruptDialog)
            return self._dispatch_screen_op(
                CwScreenInterruptDialog(self.ctx), journal_name='中断挑战弹窗',
                frame_tag='overlay_interrupt_dialog', wait=1.5)

        if name == '货币战争-幕后茶歇':
            # 茶歇交互页(首页双卡态/分支选项态两态,态判别与处置在 op 内;
            # 完成后画面切茶歇奖励页 → 下帧分发派奖励 op)。
            return self._dispatch_screen_op(
                CwScreenTeaBreak(self.ctx), journal_name='幕后茶歇',
                frame_tag='flow_tea_break', wait=2)

        if name == '货币战争-茶歇奖励':
            # 茶歇奖励页(点「开启」= 节点完成触发器;落地复查后交回)。
            return self._dispatch_screen_op(
                CwScreenTeaBreakReward(self.ctx), journal_name='茶歇奖励',
                frame_tag='flow_tea_break_reward', wait=2)

        if name == '货币战争-茶歇对话':
            # 茶歇对话(幕后茶歇节点里「聊一聊」那一支:推进循环 + 选项卡两段式;
            # 对话完成触发茶歇时链路由主循环分发自然衔接——op 交回 → 下帧
            # 命中茶歇页派茶歇 op)。
            return self._dispatch_screen_op(
                CwScreenAdventureDialog(self.ctx), journal_name='茶歇对话',
                frame_tag='flow_adventure_dialog', wait=2)

        if name == '货币战争-主角光环选择':
            # 位面末 BOSS 战前强制主角选择(选光环+拖主角+微距确认,
            # 判效回备战;从光环屏点「返回备战界面」后的锁定帧走上方
            # 暗色锁定扩员分支点「返回主角选择」回本屏,链路闭合)。
            return self._dispatch_screen_op(
                CwScreenAuraSelect(self.ctx), journal_name='主角光环',
                frame_tag='flow_aura_select', wait=2.0)

        if name == '货币战争-大厅':
            return self._lobby_return_collect(screen)

        # 已登记画面暂无处理器(建档先于接入调用的过渡态)→ 等待,不落备战默认
        log.warning('[cw-loop] 身份命中但无处理器(建档/接入调用过渡态): %s → 等待', name)
        return self.round_wait(wait=1.0)

    def _lobby_return_collect(self, screen) -> OperationRoundResult:
        """3c. 回到大厅(对局结束)→ 对局收尾(telemetry 红线:runs summary/
        分配器/存档写端保留在本 loop,不随分发形态迁移)。"""
        def _lobby_return_step() -> OperationRoundResult:
            # r10 假局守卫:本 loop 从未记过 round_outcome(未打过任何一回合)却见大厅
            # = 开局失败/中断(第四局实证)。不记 summary、不喂分配器,仅清理 match。
            if self._settle.last_outcome_hp is None and self._settle.rounds_done == 0:
                log.warning('[cw][loop] 开局阶段即回大厅(无任何 round_outcome)→ 判开局失败,不记假 summary')
                self.ctx.cw_match = None
                return self.round_success('开局失败/中断(未产生对局数据,不记 summary)')
            if self.ctx.cw_match is not None:
                from sr_od.application.currency_war.kernel.cw_game_state import (
                    game_state_of,
                    plane_of,
                    round_num_of,
                    write_match_final,
                )
                _gs = game_state_of(self.ctx.cw_match.session)
                _observed = _gs.node.value is not None
                # ⚠️ 假 win 守卫( M70 事故):要求 plane==3 精确值
                # (值域守卫已在上游拒 8,此处双保险);死局不判 win。
                _died_this_run = self._settle.saw_defeat_settlement
                _final_plane = plane_of(_gs) if _observed else 1
                _final_round = round_num_of(_gs) if _observed else 1
                _gs_hp = _gs.hp.value
                _outcome = MatchOutcome(
                    won=(_final_plane == 3 and not _died_this_run),
                    final_plane=_final_plane,
                    final_round=_final_round,
                    final_hp=(_gs_hp if _gs_hp is not None else 0),
                )
                self._allocator_update(_outcome)
                try:
                    from sr_od.application.currency_war.obs.cw_observation import (
                        resolve_final_type,
                    )
                    _mf_type = resolve_final_type(
                        stop_requested=bool(getattr(
                            self.ctx.run_context, 'is_context_stop',
                            False)),
                        saw_defeat=_died_this_run,
                        plane_reached=_outcome.final_plane,
                        rounds_played=True)
                    if _mf_type is not None:
                        write_match_final(
                            _gs, final_type=_mf_type,
                            plane=_outcome.final_plane,
                            round_num=_outcome.final_round,
                            hp=(_outcome.final_hp
                                if _outcome.final_hp else None),
                            gold=(_gs.gold.value if _observed else None),
                            streak=(_gs.streak.value if _observed else None),
                            cw4_counters=self._cw4_counters_snapshot(
                                self.ctx.cw_match.session),
                            note='online:lobby_return')
                except Exception as e:   # noqa: BLE001  观测旁路
                    log.warning('[cw][loop] match_final 收尾行写入失败'
                                '(不阻塞): %s', e)
                state.close_run(
                    result='win' if _outcome.won else 'loss',
                    plane_reached=_outcome.final_plane,
                    rounds_survived=_outcome.final_round,
                    final_hp=self._last_true_hp(_outcome.final_hp),
                    notes='auto')
                self._summary_written = True
                try:
                    from sr_od.application.currency_war.telemetry import (
                        match_archive,
                    )
                    match_archive.assemble_pending(
                        state.get_recorder().replay_dir)
                except Exception as e:   # noqa: BLE001  观测旁路,best-effort
                    log.warning('[cw][archive] 局终装配失败(不阻塞): %s', e)
                self.ctx.cw_match = None
            return self.round_success(STATUS_LOBBY_DONE)

        # C2:收尾面非推进画面,写端不随 op 化迁移;包装补
        # op='回大厅收尾' 行,链体零改(链形透传,轮次结果即分支出口)。
        return self._dispatch_screen_op(
            _lobby_return_step, journal_name='回大厅收尾',
            frame_tag='flow_lobby_return', wait=1.0)


    @operation_node(name='对局循环', is_start_node=True, node_max_retry_times=400)
    def loop(self) -> OperationRoundResult:
        self._iter += 1
        # stop 路径 runs summary 收尾不挂 loop 顶:operation.execute() 每轮前
        # (operation.py:408)先查 stop,stop 到达后 loop() 不再被调——
        # loop 顶检查不可达;收尾钩子 after_operation_done 对全路径必达
        # (operation.py:492),见类注。
        screen = self.last_screenshot

        # 退出调度停机位(stop_at_prep;判据
        # cw-exit-dispatch 统一):CwEntryExit 路由⑤把「非退出流程的对局中
        # 画面」整段委托给本 loop,处理到可交还退出 op 的备战态即返回。
        # 判定 = cw_screen_state.is_exit_safe_prep_frame(识别屏名 ∈ A 类名单
        # PREP_DIRECT_EXIT_SCREENS,且合成确认浮层不在场;框架建档判定非手写
        # 识别标志),与退出路由③是同一个函数——两侧判定
        # 同源是防「loop 停↔退出重派」互踢死循环的硬前提。语义 = 可点门形
        # 退出的备战态(成员以常量 PREP_DIRECT_EXIT_SCREENS 为准,不在此枚举)。
        # 下面的状态文本与 flow/loop.md §6 出口表互引(那一格在本文本后附了判定
        # 说明),改其中一个要同步另一个。已知边界:B 类浮层(武装箱选择等)在场时
        # 全集识别返回其专属屏名 ∉ A 类 → 本停机位判否,交下方分发分支
        # 处理浮层,处理完屏名回 A 类才交还(互踢推演成立);开商店等已
        # 独立建档的备战子态同理由屏名区分。合成确认浮层在场时备战的识别
        # 标志照样全中、屏名仍在 A 类,所以另加「浮层不在场」这一条:浮层帧
        # 停机位判否,交下方分发派备战画面 op 处置,处置完的下一帧才交还。
        # 本停机位与阶段二备战认领是两种语义:停机位只认「可以安全点门形退出」的
        # 干净备战态(屏名 ∈ A 类且合成确认浮层不在场);阶段二认领的是「这帧是备战
        # 家族画面,或压着奇遇介绍浮层的备战」,浮层由备战 op 的入口清场处置
        # (语义分界 = exit_chain §3)。
        if self._stop_at_prep and is_exit_safe_prep_frame(self.ctx, screen):
            return self.round_success('已到可交还退出调度的备战态(含免战)')

        # iter1 分发识别标志可解析预检:配置缺失第一轮炸到日志面,
        # 不等卡死 8 分钟后再排障。
        if self._iter == 1:
            self._dispatch_anchor_precheck()


        # 窗口焦点防线(loop 级,失焦僵尸根治):每 10 迭代主动验窗口焦点,失焦即激活。
        # 实证依据:窗口后台化时输入静默丢/截图正常 → 环僵尸;click/drag 点位守卫
        # 只护单操作,本防线兜全类(未覆盖操作/未来新动作)。best-effort。
        if self._iter % 10 == 0:
            with contextlib.suppress(Exception):
                _gw = self.ctx.controller.game_win
                if not _gw.is_win_active:
                    log.warning('[cw!][loop] 窗口失焦(输入静默丢风险)→ 主动激活')
                    _gw.active()

        # 尽力而为 read_game_state(默认实现不读);**不做 hp 覆盖** —— hp 覆盖归观察终饰/策略器内化刷新。
        # 恢复检测门 = 开局方式判定(等价映射:旧 is_new_match=True [兜底新建]
        # ≙ opened_via=='takeover',方向判据 = design §2.6;重建扩容申报:
        # 重建容器对本局面无知,门开走接管失效写 → 关店 → heavy 重锚,方向正确)。
        if self._iter == 1 and self.ctx.cw_match.opened_via == 'takeover':
            # 消费面只有 plane/round(恢复对局检测)。
            # on_match_start 的每局全新创建与
            # live 初值(v3_phase='FORM')由 create_session 唯一的每局全新创建入口承载
            #(establish_new_match 进对局前移点/防御路径/回放三处同源)。
            # → battle/过渡帧最小读(仅位面轮次,其余字段该帧无备战可读)。
            _st0 = read_game_state(self.ctx, screen, phase='battle_or_transit')
            # r25 恢复对局标记(telemetry):bot 侧接管容器但游戏已在中局(首读 round>1
            # = 上局残局;第十/十一局三次数据归属混乱实证)。只标不改行为。
            # (迁移:回执携带本帧 phase_round 原始读数,与旧帧字段
            # 同源同值——经状态容器读口会吃 kind 继承写,不用。)
            if _st0.round_num > 1 or _st0.plane > 1:
                # A18:数据归属标记,只标不改行为 → [cw] 非 [cw!]
                log.warning('[cw][loop] 恢复对局检测:接管容器但游戏在 P%s-r%s(上局残局,'
                            '本 run_id 数据含残局段)', _st0.plane, _st0.round_num)
                self._invalidate_tracked_on_takeover()   # D2:接管置观察态失效
                # (恢复局形态现役证据 = journal 派生行段界;状态容器旗标已停用。)
            # 中断恢复的对局补采(boss+词缀)插入位置 = 干净备战观察(CwScreenPrep
            # 环入口 gate 后稳定帧执行;稳定门停用后由备战观察承担)。

        # [停机钩子纪律] 钩子停机的前提是该屏**偶发**出现;建档完成后立即删除,
        # 别留到「下次遇到」(实证:曾致每局必停、误判外部会话拦截,排查一整晚)。

        # ===== 阶段一:画面身份分发 =====
        # 判据单一源 = 各画面建档 id_mark 组合(框架 get_match_screen_name 清单
        # 形态)。清单 = 过滤器非优先级:遍历序 = loader 序,各画面身份经语料
        # 两向验证(本画面 fixture 全 True + 堆叠底图/兄弟帧 False)后顺序不影响结论。
        # 横幅中间态/动画帧身份天然 miss → 落阶段二/兜底等待
        #(用户裁定:展开动画不处理,等展开完成)。
        # 清单不含:备战家族四画面(出战 / 跳过 / 选择主角 / 茶歇预告)与压在备战上的
        # 奇遇介绍浮层(归阶段二按框架认画面认领,见阶段二注释)、补给锁定(阶段二按
        # 「要不要回补给画面」分两路,见阶段二注释)、
        # 道具详情弹窗(道具名可变无固定身份)/消耗品浮层/阿哈装备(无独立
        # 画面档)→ 三者走阶段三特殊规则。
        # 画面身份读点改道(sim 统一 3.4 接入调用):sim 装配后身份 = 后端
        # 状态机唯一答口 ``screen_identity()``(哨兵帧无识别面,实机
        # get_match_screen_name 在 sim 不可用);未装配 = 原识别链零行为
        # 变化(flow-seam 附录 A.2「sim 画面身份归 screen_identity」)。
        #
        _match_name, _pending_pred = self._resolve_frame_identity(screen)
        # 路由点陈旧清点(终态契约,契约形状 = flow/session.md):识别产出后、身份分发前,
        # 复用当轮识别结果;语义三定义见 _route_clear_stale_payloads。
        self._route_clear_stale_payloads(_match_name)
        if _match_name is not None:
            return self._dispatch_identity_screen(_match_name, screen)

        # ===== 阶段三:特殊规则(无独立画面档/身份不可表达;互相锚定互斥,顺序不影响结论) =====

        # 0e3. 道具详情弹窗(聘用书类;live  首遇):获得 3费聘用书 等道具后
        #      自动弹介绍 modal,道具名可变无固定身份 → 阶段一身份 miss。点 × 关;道具使用属 P4 工具域。
        if self.round_by_ocr(screen, '聘用书', lcs_percent=0.8).is_success:

            def _on_item_detail(ok: bool, _res: Any) -> None:
                log.info('[cw-loop] 道具详情弹窗(聘用书)→ 点× 关闭(ok=%s)', ok)

            return self._dispatch_screen_op(
                CwScreenItemDetailPopup(self.ctx), journal_name='道具详情弹窗',
                frame_tag='overlay_item_detail', wait=1.5,
                on_result=_on_item_detail)

        # 0f'. 消耗品详情浮层 → 点同族「道具详情弹窗/按钮-关闭」× 关(「不用 ESC」理由随 op)。获消耗品奖励后游戏自动弹介绍 modal,遮挡底层屏。
        #      签名「消耗品」(类型 label) AND 「拖动到」(拖动使用说明——只出现在消耗品
        #      详情 modal,备战底部消耗品栏无)→ 双条件精确不误匹配。
        if (self.round_by_ocr(screen, '消耗品', lcs_percent=0.9).is_success
                and self.round_by_ocr(screen, '拖动到', lcs_percent=0.9).is_success):
            return self._dispatch_screen_op(
                CwScreenConsumableOverlay(self.ctx), journal_name='消耗品浮层',
                frame_tag='overlay_consumable', wait=1.5)

        # 0g. 投资策略「阿哈大悦」装备选择 overlay(为阿哈选1件简易装备;无独立画面档,
        #     识别标志挂备战档「标识-简易装备」)→ 点首件自动关回(固定策略申报见 op)。
        if self.round_by_find_area(screen, '货币战争-备战', '标识-简易装备', crop_first=False).is_success:
            return self._dispatch_screen_op(
                CwScreenAhaEquipPick(self.ctx), journal_name='阿哈装备选择',
                frame_tag='overlay_aha_equip', wait=1.5)

        # (原 BOSS简报/位面过渡两处误读兜底已停用 裁定:未建档实证的故障形态
        #  不作兜底理由——身份 miss 的真实帧走未知兜底停机留存证据,证据入库后
        #  再议加固;boss 帧排他保留在阶段一位面过渡身份分支。)

        # ===== 阶段二:备战分支(框架认画面) =====
        # 认领判据 = 当前帧被框架认成备战家族画面之一(kernel/cw_obs_core.PREP_FAMILY_SCREENS:
        # 备战 / 免战 / 选择主角 / 茶歇预告,四个画面档同布局、只在右下主按钮的文字上不同),
        # 或压在备战上的奇遇介绍浮层(kernel/cw_obs_core.PREP_INTRO_OVERLAY_SCREENS:浮层出现
        # = 备战界面已经在底下,画面档的识别标志含备战底屏的「备战阶段」;关闭归 CwScreenPrep
        # 的入口清场)。判定走 CwOperation.current_prep_screen(各画面档的识别标志全中才算;
        # sim 走后端画面身份),与开局面、等待 1-1、各画面 op 回备战的判法是同一个函数。
        # 不按「某个区域的文字在不在」判:满级时左下角「购买经验」变成「满级」,拿这块当证据
        # 会把满级备战帧判成非备战。
        # 压在备战上的商店面板(金币商店 / 开拓商店 / 黑市商店)不算备战:面板在时点击落不到
        # 备战界面上,由阶段一按画面身份先收回(kernel/cw_dispatch_tables.CW_DISPATCH_SCREENS)。
        # 补给锁定(右上角是「返回补给阶段」钮的备战形态)按「要不要回补给画面」分两路,判据单一源 =
        # cw_observation.supply_divert_needed(钮在 ∧ 当前节点是补给 ∧ 补给没选过才算要回):要回 →
        # 这里不认领,由下面的锁定分支点返回钮回补给画面;不回 → 当备战认领,照常规出战。
        # 锁定态不会被认成备战:备战画面档的识别标志含右上角两个图标,锁定态上它们被返回钮盖掉。
        # 横幅中间态守卫(用户裁定):横幅文案在场 =
        # 选卡页展开中,零可交互元素,不处理等展开(OCR 走全图缓存零额外成本)。
        if self.round_by_ocr(screen, '请选择投资策略', lcs_percent=0.8).is_success:
            return self.round_wait(wait=1.0)

        _supply_locked = self.at_screen(screen, SUPPLY_LOCK_SCREEN_NAME)
        _prep_extra = PREP_INTRO_OVERLAY_SCREENS
        if _supply_locked and not supply_divert_needed(self.ctx, screen):
            _prep_extra = (*PREP_INTRO_OVERLAY_SCREENS, SUPPLY_LOCK_SCREEN_NAME)

        # 1. 备战阶段 → 备战单轮 op(CwScreenPrep 单轮五段:观察→对账→决策→
        #    期望态→执行,结束本次访问本循环; P3b 返工定稿:内环已拆,外循环是
        #    唯一循环)。注:遭遇/武装箱选择 等 event overlay 已在阶段一身份分发处理。
        # 茶歇预告形态(下一节点是幕后茶歇,右下钮是「幕后茶歇」)同样是备战布局,照常认领;
        # 出战动作只认「出战 / 跳过」两钮,这种帧上出战会显式失败交回本循环。
        if self.current_prep_screen(screen, extra_screens=_prep_extra) is not None:
            self._fallback_clear_pending()
            # (原 PREP_SETTLE_S 子态稳定门 + _post_settle_auto_shop 自动开店判稳
            # 标志位已停用,:半开帧防护替身 = 单轮 op 清场 +
            # 自动开店收起探针;稳定性由外循环每轮重识别保证。)
            # 备战交互三段链(上游选择屏返回按钮 / 恢复局候选探针+锁定直出战 /
            # 补给分流)已迁 CwScreenPrep 特殊流程段(观察 node 段1 子态识别
            # 五查 + 选择主角处置 node(状态词条件边)+ 决策动作 node 段3 三
            # 处置;迭代 2026-11-18-prep-special-flow 与 2026-11-20-cw-p0-
            # chain):本分支坍缩 = 识别(框架认画面)→ 兜底清 → 停点 → 派发。
            # 停点新语义(迭代设计 §2.2-4 申报):停点先于派发,三类子态不再
            # 处置(候选挂起、锁定不确认、返回按钮不点,直接停屏)。
            # 中断恢复的对局补采(boss+词缀)已迁 CwScreenPrep(§2.1/01-opening §2.1:
            # 稳定门停用后插入位置 = 干净备战观察;见 cw_screen_prep.CwScreenPrep.observe)。
            # 策略失活防线现役 = 哨兵 journal 面断流探测(skills 侧 cw_sentinel)。
            # 过渡门说明:阶段一身份分发与阶段三特殊规则分支(上方)先于本分支检查同截图同三元组(id_mark
            # 位置判),OCR 按 id(image) 缓存 → 到达此处时 overlay 检查必全 False;
            # 稳定防线 = 上方子态稳定门(连续 3s,非同帧检查)。
            # 可控轮数:已跑完 max_rounds 轮 → 停点分模式(裁定:debug 停屏诊断、
            # 非 debug 弃局回大厅,重开由下一次 app 运行承载;is_debug 读取点
            # 单点 = 此处)。出口文本决定 app 交接节点三形态:debug 出口文本
            # 落「其余」分支 → 跳过 exit(留局采样);非 debug 出口以
            # STATUS_HANDOFF_PREFIX 前缀交出 → 异常交接形态 → exit 清场
            # 退局回大厅。
            if self._max_rounds is not None and self._settle.rounds_done >= self._max_rounds:
                if self.ctx.env_config.is_debug:
                    log.info('[cw-loop] max_rounds=%s 已跑 %s 轮 → 停备战屏(单/多轮验证)',
                             self._max_rounds, self._settle.rounds_done)
                    return self.round_success(
                        f'已跑 {self._settle.rounds_done} 轮停备战(达 max_rounds={self._max_rounds})')
                log.info('[cw-loop] max_rounds=%s 已跑 %s 轮 → 非调试停点,交接弃局回大厅',
                         self._max_rounds, self._settle.rounds_done)
                return self.round_success(
                    f'{STATUS_HANDOFF_PREFIX}停点重开:max_rounds={self._max_rounds}')
            #  V-2 并入→再迁移:备战分支派发前的书册卡清场识别+点击
            # 曾迁 CwScreenPrep 环入口清场段(``_clear_prep_cards``),
            # 用户裁定 开卡时机归策略实现管后该段撤销——识别
            # kind('bookcard')进状态容器 bench 字段,开卡动作由策略器 entry ① 卡片分支
            # 发出(终结动作,结束本次访问语义不变);外循环只保留画面识别分派
            #(书册卡开出的专家邀请函弹窗选卡 = 阶段一身份行「货币战争-备战-专家邀请函」分发
# CwScreenExpertInvite,分发判定单一源 = skills/sr-od-dev-currency-war/references/flow/loop.md §2)。
            # (「试用角色揭示卡」= 动画帧误判的幻影机制 定案撤销,
            # 已证伪标记见 cw_identity_obs;勿再为它接入调用。)
            def _on_prep_round(ok: bool, res: Any) -> None:
                if ok:   # success 才是判据(OperationResult 无 __bool__,
                    # 裸 bool(fail) 为 True(实证过的坑))
                    # 备战环经出战出口 → 战斗窗口开(watch 宽限计时起点)
                    self._battle_ts = time.monotonic()
                    # 环出口含出战 → 战斗窗口驻留标志置位(下轮委托 CwScreenBattleWait;
                    # 环入口分诊结束本次访问/bail 的返回由下轮重判自然分流——非出战返回帧
                    # 仍是备战画面,委托入口的帧识别标志不命中,标志却会错误置位?否:
                    # 标志只表达「出战已发出」,CwScreenBattleWait 对非战斗帧走宽限等待,
                    # 完成判据(框架认出已回到备战系画面,含战后自动展开的商店面板)命中即 success 结束本次访问,零风险)。
                    self._battle_wait_active = True
                # 环让位重入契约(实机 P1-r6 bail ping-pong 修复):
                # director 返回(含环入口分诊结束本次访问/事件 overlay bail)后**必经本
                # return → 下轮 loop 顶全分支重判**(阶段一/阶段三 overlay 分支先于阶段二备战认领判定),
                # 不在同一迭代内直接回备战分支/环。日志留痕 = 重入可观测
                #(此前 bail↔重派静默,排障无从分辨「没重判」vs「判了没接住」)。
                log.info('[cw-loop] 备战环返回(success=%s status=%s)→ 交回顶层分发'
                         '(下轮全分支重判)', ok, getattr(res, 'status', '') or '')
                return None   # 默认映射 round_wait(1.0) = 下轮重新识别分发

            return self._dispatch_screen_op(
                CwScreenPrep(self.ctx), journal_name='备战',
                frame_tag='flow_prep_entry', wait=1.0, on_result=_on_prep_round)

        # 补给锁定、要回补给画面(当前节点是补给 ∧ 补给没选过)→ 点「返回补给阶段」回补给画面
        # (下轮阶段一分发补给屏)。不用回的带钮帧上面已当备战认领,走不到这里。
        if _supply_locked:
            def _on_supply_locked(ok: bool, _res: Any) -> None:
                log.info('[cw-loop] 补给锁定(补给未确认)→ 点返回补给阶段(success=%s)', ok)

            return self._dispatch_screen_op(
                CwScreenPrepLockedReturn(self.ctx, SUPPLY_LOCK_SCREEN_NAME,
                                         SUPPLY_LOCK_RETURN_AREA),
                journal_name='备战暗色锁定', frame_tag='overlay_lock', wait=1.5,
                on_result=_on_supply_locked)

        # 战斗/结算窗口 → CwScreenBattleWait(05-battle §1:原 1f/2/3/3b/5/6
        # 内联分支并入;三段式 = 等结算画面 / 结算处理(遥测读点 + 点继续挑战)
        # / 完成判据白名单;团灭终局分叉(多页 → 返回货币战争 → 大厅)结束本次访问本
        # 循环 3c 收尾——runs summary/分配器/存档写端不随 op 化迁移,遥测
        # 连续性红线)。双入口:①出战驻留标志(出战成功置位);②帧识别标志(中断恢复的对局/
        # relaunch 残留结算屏,等价旧「战斗中帧直接落 1f/2/3 分支」语义)。
        # op 返回后必经本 return → 下轮 loop 顶全分支重判(环让位重入契约)。
        if (self._battle_wait_active
                or self._frame_in_battle_window(screen)):
            self._settle.battle_ts = self._battle_ts

            def _on_battle_wait(ok: bool, res: Any) -> None:
                # :op 内已见结算屏 → 战斗窗口关(watch 恢复)。
                # 出口归一:白名单命中/终局/bail 都清标志(窗口单元结束);bail 帧
                # 交未知画面兜底链(超时兜底语义,裁决权留外循环)。
                # 时序申报:标志清除原在 journal exit 之后,现随
                # 回调提前到 exit 前——journal exit 行不含标志状态、标志清除只影响
                # 下轮分发,该时序微差无观察面,收敛等价。
                if self._settle.saw_settlement:
                    self._battle_ts = None
                self._battle_wait_active = False
                log.info('[cw-loop] 战斗等待返回(success=%s status=%s)→ 交回顶层分发'
                         '(下轮全分支重判)', ok,
                         getattr(res, 'status', '') or '')

            # settle 注入/窗口关/标志清除 = 战斗宽限守卫域,留外循环回调
            return self._dispatch_screen_op(
                self._battle_wait, journal_name='战斗等待',
                frame_tag='flow_battle_wait', wait=1.0, on_result=_on_battle_wait)
        # 5. 前进按钮(简报等):OCR 判定留外循环,点击迁入 op(无验效)。
        # 本分支居序尾(身份/战斗窗/备战全 miss 才轮到)= 未知帧末位兜底:
        # lcs 0.8 收紧为「确为下一步」语义,防任何含同词形的未知/过渡帧触发
        # 命中位盲点击——与 _frame_in_battle_window「简报下一步不列标志集」
        # 同款宁缺勿造(flow/loop.md 兜底 OCR 判定须收紧 lcs 条款)。
        if self.round_by_ocr(screen, '下一步', lcs_percent=0.8).is_success:
            return self._dispatch_screen_op(
                CwScreenNextButton(self.ctx), journal_name='前进按钮',
                frame_tag='flow_next_button', wait=1.5)

        # 兜底(M43-resume 修复):所有分支不命中 → 停机钩子(streak 累计/保画面停机)。
        # 此前钩子代码被 _allocator_update 插错位置卷进方法体(从未执行)→ loop 隐式返 None。
        return self._handle_unknown_fallback()

    # ===== B4:终局喂分配器(影子期:只记后验不改选分支;分级奖励+adherence) =====
    def _allocator_update(self, outcome: MatchOutcome) -> None:
        """终局 update:分支 = 终局 target_comp 名(adherence 近似 1;开局分支双列待 v1)。"""
        if self._allocator is None or self.ctx.cw_match is None:
            return
        try:
            arm_obj = getattr(strategy_state_of(self.ctx.cw_match.session), 'target_comp', None)
            comp_name = getattr(arm_obj, 'name', '') if arm_obj is not None else ''
            # 57-A1 修(分支命名空间):分支表键 = plaza carry 角色名,update 侧是阵容名
            # → 恒 no-op(62 局零累积实证)。阵容→arm 键换算单一源 =
            # cw_run_allocator.arm_key_of(初始化/更新两侧共用读口)。
            arm_id = ''
            if comp_name:
                from sr_od.application.currency_war.kernel.cw_comps import get_comp
                from sr_od.application.currency_war.kernel.cw_run_allocator import (
                    arm_key_of,
                )
                _c = get_comp(comp_name)
                arm_id = arm_key_of(_c) if _c is not None else ''
            if not arm_id or arm_id not in self._allocator.arms:
                return
            reward = self._allocator.reward_graded(
                outcome.won, outcome.final_plane, rounds=outcome.final_round)
            self._allocator.update(arm_id, reward, adherence=1.0)
            log.info('[cw-alloc] 终局 update: arm=%s won=%s plane=%s reward=%.2f → mean=%.3f',
                     arm_id, outcome.won, outcome.final_plane, reward,
                     self._allocator.arms[arm_id].mean)
        except Exception as e:   # noqa: BLE001  影子期失败安全
            log.info(f'[cw-alloc] update 失败(跳过): {e}')

    def _frame_in_battle_window(self, screen) -> bool:
        """帧识别标志:当前帧是否战斗/结算窗口画面(CwScreenBattleWait 第二入口)。

        覆盖中断恢复的对局/relaunch 残留结算屏场景(标志未置位但画面已在战斗/结算窗
        口,等价旧「战斗中帧直接落 1f/2/3 分支」语义)。识别标志集 = 战斗/结算
        独有信号:继续挑战按钮/败局页模板/数据统计识别标志/点击空白加速/总伤害/
        前往结算·返回货币战争(终局链按钮,lcs 0.9 防「返回备战界面」子序列
        误匹配——同 3b 旧判据理由,lcs 收紧由位置唯一性兜底)。简报「下一步」
        不列(与终局链共享词形,误激活代价 = 白跑一窗口,宁缺勿造)。
        """
        return (
            self.round_by_find_area(screen, '货币战争-结算', '按钮-继续挑战',
                                    crop_first=False).is_success
            or self.round_by_find_area(screen, '货币战争-结算-失败', '标识-挑战结束',
                                       crop_first=False).is_success
            or self.round_by_find_area(screen, '货币战争-结算', '标识-数据统计',
                                       crop_first=False).is_success
            # 点击空白加速:lcs 0.8 拒「点击空白处继续」互串(4/6≈0.67 过
            # 默认阈值),容忍 1 字误读(5/6≈0.83)
            or self.round_by_ocr(screen, '点击空白加速',
                                 lcs_percent=0.8).is_success
            # 总伤害:3 字词 lcs 0.8 全等语义,拒他屏「伤害」词形误命中
            # (误入代价 = 白点空白/白跑一窗)
            or self.round_by_ocr(screen, '总伤害', lcs_percent=0.8).is_success
            or self.round_by_ocr(screen, '前往结算', lcs_percent=0.9).is_success
            or self.round_by_ocr(screen, '返回货币战争', lcs_percent=0.9).is_success
        )

    def _handle_unknown_fallback(self) -> OperationRoundResult:
        """[常驻兜底] loop 尾未知画面安全网(hook审计 S5/r351 分类修正:
        触发条件=「loop 尾所有分支不命中」= 兜一切未知的常驻安全网,
        **不是临时随机态钩子**——按临时写有误删风险;移除条件=该类
        未知态全部建档,实际不可达,长期保留)。方案 D,M43-resume 修复
       :战斗特效帧 OCR 乱码/新未建档画面 → streak 累计。
        框架化(用户裁定):不再 stop_running/flag/截图——
        每轮 1s 重试,连续 ``UNKNOWN_FAIL_THRESHOLD`` 轮耗尽 → round_fail
        交框架失败(运行 FAILED 收尾)。
        """
        if getattr(self, '_unknown_last_iter', -1) == self._iter - 1:
            self._unknown_streak = getattr(self, '_unknown_streak', 0) + 1
        else:
            self._unknown_streak = 1
        self._unknown_last_iter = self._iter
        if self._unknown_streak >= CwLoop.UNKNOWN_FAIL_THRESHOLD:
            log.warning('[cw!] [loop] 连续%d帧未识别画面(1s 重试耗尽)→ '
                        'round_fail 交框架失败待建档 iter=%s',
                        self._unknown_streak, self._iter)
            return self.round_fail(
                status=f'连续{self._unknown_streak}帧未识别画面,重试耗尽待建档')
        # 画面被任何分支接走 → 本方法不再被调,streak 计数自然复位。
        return self.round_retry(wait=CwLoop.UNKNOWN_RETRY_WAIT_S)


# ===== B4:跨局分配器进程级单例 + 终局 update =====
_ALLOCATOR = None          # 进程级(后验跨局累积;server 不重启跨局延续)


def _get_or_init_allocator(ctx: SrContext):
    """惰性建分配器(失败安全:建不出来 → None,update no-op)。plaza 份额先验。"""
    global _ALLOCATOR
    if _ALLOCATOR is not None:
        return _ALLOCATOR
    try:
        from sr_od.application.currency_war.data.cw_plaza_comps import (
            PLAZA_CARRY_CLUSTERS,
        )
        from sr_od.application.currency_war.kernel.cw_run_allocator import (
            ThompsonAllocator,
        )
        total = sum(max(c.n_posts, 0) for c in PLAZA_CARRY_CLUSTERS) or 1
        share = {c.carry: c.n_posts / total for c in PLAZA_CARRY_CLUSTERS if c.n_posts >= 15}
        _ALLOCATOR = ThompsonAllocator.from_plaza(share)
    except Exception as e:   # noqa: BLE001  影子期失败安全
        log.info(f'[cw-alloc] 分配器初始化失败(禁用): {e}')
        _ALLOCATOR = None
    return _ALLOCATOR

