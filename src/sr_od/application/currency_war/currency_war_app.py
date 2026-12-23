
from collections.abc import Callable
from typing import ClassVar

from cv2.typing import MatLike

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war import currency_war_const, cw_screen_state
from sr_od.application.currency_war.currency_war_config import CurrencyWarConfig
from sr_od.application.currency_war.currency_war_run_record import CurrencyWarRunRecord
from sr_od.application.currency_war.kernel.cw_mismatch_policy import (
    set_reconcile_andon_hook,
)
from sr_od.application.currency_war.operations.cw_entry.cw_entry_enter import (
    CwEntryEnter,
)
from sr_od.application.currency_war.operations.cw_entry.cw_entry_exit import (
    CwEntryExit,
)
from sr_od.application.currency_war.operations.cw_entry.cw_entry_start import (
    CwEntryStart,
    try_handle_entry_popups,
)
from sr_od.application.currency_war.operations.cw_loop import (
    STATUS_HANDOFF_PREFIX,
    STATUS_LOBBY_DONE,
    CwLoop,
)
from sr_od.application.sr_application import SrApplication
from sr_od.context.sr_context import SrContext

# 停机钩子:GameState.observe() 观察覆盖 logic 值失配且未命中豁免注册表时停机
# (stop_running 幂等 + was_live 截图门防重复,闭包无需自维护标志)。


def _build_reconcile_andon(ctx: SrContext) -> Callable[[dict], None]:
    """构造统一观察对账失配告警闭包(装配段专用;模块级函数便于离线单测)。
    收到失配行时调用 stop_running(save_screenshot=True) 停机,截图与日志由框架承担。
    """
    def _andon(row: dict) -> None:
        log.warning('[cw!][andon] 观察对账真失配: 字段=%s 逻辑=%s 实读=%s',
                    row.get('field'), row.get('expected'), row.get('actual'))
        ctx.run_context.stop_running(reason='hook:reconcile_mismatch',
                                     save_screenshot=True)
    return _andon


class CurrencyWarApp(SrApplication):
    """货币战争应用:纯代码自主打完整局(无 LLM)。

    大世界 → 货币战争大厅(`CwEntryEnter`)→ 开始对局到备战(`CwEntryStart`)
    → 对局循环到结束(`CwLoop`:备战 买/升等级/deploy/出战 + 多类事件 + 结算回大厅)
    → 退出收尾(交接节点:弹窗守卫 + `CwEntryExit` 退局/大厅确认;debug 停点
    留局与假局守卫形态跳过退出,非 debug 停点走交接退局回大厅)。

    中间态接手:各入口 op 先检测当前态,已在 CW(大厅/对局中)就跳过 enter/start、
    直接进 loop;bot crash/重启/手动接管后,从任何态(大世界/大厅/备战/事件/战斗/结算)
    重跑 app 都能 resume,不卡 entry。当前策略为 naive + 购买经验升等级,
    打赢更高难度需 Strategy 精修(羁绊/经济/deploy 智能化)。
    """

    STATUS_AT_LOBBY: ClassVar[str] = CwEntryEnter.STATUS_AT_LOBBY

    # 对局中态 OCR 识别标志(备战 / 事件 overlay / 战斗 / 结算)—— 命中任一 = 已在对局里,跳过 enter+start
    _IN_MATCH_KEYWORDS: ClassVar[tuple[str, ...]] = (
        '购买经验', '备战阶段', '投资策略', '投资环境', '补给阶段',
        '遭遇其一', '出战', '挑战结束', '挑战成功', '请选择投资',
        '总伤害', '敌方行动中', '我方行动中',  # 战斗屏(对局中,防 _in_match 漏判 → 重进大厅卡)
        '武装箱',  # 节点武装箱弹窗(盖底层屏,OCR 只见弹窗文字);族名关键词,简易/特权弹窗标题同命中
        '星徽秘典', '返回投资策略选择',  # 星徽秘典道具详情弹窗(盖投资策略/备战,OCR 只见弹窗文字);「返回投资策略选择」= 备战屏对局中独有右上按钮
        '挑战失败',  # 挑战失败终局结算屏(对局评价/下一步)
    )

    # 对局中态检测主判据 = screen_info 画面匹配(货币战争- 前缀 − 大厅态白名单,新画面建档即生效);
    # 关键词保留为 fallback(id_mark 未全中的半开/过渡帧)。

    # 上局中途停机后客户端可能停在「战斗暂停」面板(进度保留态),启动预检据此恢复;
    # 识别用「战斗暂停」独有文本:同屏的「关卡信息」与敌人信息浮层标识文本撞车,不能作判据。
    PAUSE_SCREEN: ClassVar[str] = '货币战争-战斗暂停'
    PAUSE_MARK: ClassVar[str] = '标识-战斗暂停'

    @classmethod
    def in_match_screen_names(cls, screen_info_list) -> list[str]:
        """对局中态屏名(货币战争- 前缀 − 大厅态白名单),判定逻辑在 ``cw_screen_state.in_match_screen_names``,
        本方法仅委托(既有测试经类方法调用)。
        """
        return cw_screen_state.in_match_screen_names(screen_info_list)

    def __init__(self, ctx: SrContext):
        # 幂等安装对局遥测(遥测出口钩子/obs 读口/状态流水/观察事件板),手动局开局原语共用同一函数。
        from sr_od.application.currency_war.decision_assembly import (
            install_match_telemetry,
        )
        install_match_telemetry(ctx)
        # 对账失配告警只在 bot 应用构造时装,不进 install_match_telemetry:
        # 手动局(MCP)开局原语也调那个函数,而手动局真失配永不停机。
        set_reconcile_andon_hook(_build_reconcile_andon(ctx))
        SrApplication.__init__(
            self, ctx, currency_war_const.APP_ID,
            op_name=gt('货币战争', 'game'),
            run_record=CurrencyWarRunRecord(ctx.current_instance_idx),
        )

    def _at_lobby(self, screen: MatLike) -> bool:
        """已在货币战争大厅(「货币战争」玩法名标题,赛季无关稳定锚,lobby screen_info area)。"""
        return self.round_by_find_area(screen, CwEntryEnter.LOBBY_SCREEN, '标识-玩法名').is_success

    def _in_match(self, screen) -> bool:
        """已在货币战争对局中(备战/事件/战斗/结算任一态)。
        判定序:①screen_info 画面匹配(新屏建档即生效)→ ①b 大厅态白名单精确命中判否短路
        → ②关键词 fallback(半开/过渡帧);精确建档命中优先于关键词启发式。
        """
        # 大厅先判否:关键词里有短词(如「出战」),lcs 0.5 下会误命中大厅文字(「货币战争」含「战」),误判已在对局。
        if self._at_lobby(screen):
            return False
        # ① 画面匹配层:已建档对局屏(备战系/事件系/战斗系/结算系/警告系/难度确认)。
        # 难度确认 = start 流已开对局(点开始后),归对局中。
        _in_match_screens = self.in_match_screen_names(self.ctx.screen_loader.screen_info_list)
        if _in_match_screens:
            try:
                from one_dragon.base.screen.screen_utils import get_match_screen_name
                if get_match_screen_name(self.ctx, screen, screen_name_list=_in_match_screens, crop_first=False) is not None:
                    return True
            except Exception:  # noqa: BLE001  画面匹配失败退关键词层,不阻塞启动
                pass
        # 白名单短路:大厅态屏不在①层名单里(①层名单 = 前缀 − 白名单),不短路会落到关键词层
        # 被误判(数据银行页带「投资策略图鉴」字样),对局循环会跑在图鉴页上。
        if cw_screen_state.get_lobby_state_screen_name(self.ctx, screen) is not None:
            return False
        # ② 关键词 fallback(历史行为保留):真在对局时这些识别标志 OCR 干净 4/4 命中。
        return any(self.round_by_ocr(screen, kw, lcs_percent=0.8).is_success for kw in self._IN_MATCH_KEYWORDS)

    def _recover_if_paused(self, screen) -> OperationRoundResult | None:
        """启动恢复态预检:命中「战斗暂停」面板 → 走退局链回大厅再正常起跑。
        恢复链委托 CwEntryExit(成功出口唯一 = 大厅识别标志命中,回大厅确认由它承担);
        未命中返回 None(零额外动作,正常启动只多一次小区域 OCR 查找)。
        """
        if not self.round_by_find_area(screen, self.PAUSE_SCREEN, self.PAUSE_MARK).is_success:
            return None
        log.info('[cw-app] 启动预检:命中战斗暂停面板(上局残留恢复态)→ 走退局链回大厅')
        op = CwEntryExit(self.ctx)
        return self.round_by_op_result(op.execute())

    @operation_node(name='进入货币战争大厅', is_start_node=True)
    def _enter_lobby(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 弹窗守卫最先接(序位见 cw_entry_start.ENTRY_POPUP_GUARDS):弹窗盖在大世界上,
        # 压暗+模糊背景下各预检/画面判定全部失明,不接住则 enter 链空烧预算。
        popup = try_handle_entry_popups(self, screen)
        if popup is not None:
            return popup
        # 预检必须在 _in_match 之前:战斗暂停屏带 货币战争- 前缀,会被 _in_match 判成已在对局
        # 跳过 enter/start 交 loop,而 loop 不识该面板。
        recover_result = self._recover_if_paused(screen)
        if recover_result is not None:
            return recover_result
        if self._at_lobby(screen) or self._in_match(screen):
            return self.round_success('已在 CW(大厅/对局中),跳过 enter')
        op = CwEntryEnter(self.ctx)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='进入货币战争大厅')
    @operation_node(name='开始对局到备战阶段')
    def _start_match(self) -> OperationRoundResult:
        # 起局前置码哈希闸:工作树与 HEAD 不一致不允许起局(不一致清单进日志);
        # config.code_hash_gate=False 时整段跳过。
        _cfg = CurrencyWarConfig(self.ctx.current_instance_idx)
        if _cfg.code_hash_gate:
            from sr_od.application.currency_war.kernel.cw_code_hash_gate import (
                check_workspace_matches_head,
            )
            _gate = check_workspace_matches_head()
            if not _gate.ok:
                log.error(f'[cw][code-hash-gate] 起局拒绝:{_gate.reason} '
                          f'不一致码面={_gate.mismatches}')
                return self.round_fail(
                    f'起局拒绝:代码哈希闸检出工作树与 HEAD 不一致 '
                    f'{len(_gate.mismatches)} 个文件(详见日志)')
        screen = self.last_screenshot
        # 防御性预检:_enter_lobby 截图后画面才落到暂停面板的边缘情形,未命中零开销。
        recover_result = self._recover_if_paused(screen)
        if recover_result is not None:
            if recover_result.is_success:
                # 不直落 success 边(下一节点是 loop,而此刻人在大厅):round_wait 重跑本节点,
                # 走大厅 → CwEntryStart 正常起跑链。
                return self.round_wait(status='恢复完成已回大厅,重走 start 链')
            return recover_result
        if self._in_match(screen):
            return self.round_success('已在对局中,跳过 start 交 loop')
        op = CwEntryStart(self.ctx)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='开始对局到备战阶段')
    @operation_node(name='对局循环到结束')
    def _run_loop(self) -> OperationRoundResult:
        _cfg = CurrencyWarConfig(self.ctx.current_instance_idx)
        op = CwLoop(self.ctx, max_rounds=_cfg.max_rounds)
        return self.round_by_op_result(op.execute())

    # 重试预算 16:守卫注册表最坏全叠约 8 轮再留 1 倍余量;预算只在守卫命中轮消耗(round_retry)。
    # 框架缺省 3 次不够多层弹窗叠加。
    EXIT_NODE_RETRY: ClassVar[int] = 16

    @node_from(from_name='对局循环到结束')
    @operation_node(name='退出收尾', node_max_retry_times=EXIT_NODE_RETRY)
    def _exit_cleanup(self) -> OperationRoundResult:
        """交接节点(loop→exit 交接):对局循环结束后把「该退出但还没退」的状态移交 CwEntryExit 处置。

        三形态判定,载体 = ``self._previous_round_result.status``(带动态后缀的结束文本不能走
        节点边文本全等,故读上一轮结果对象):
        - 大厅完成(STATUS_LOBBY_DONE):游戏已回大厅 → exit 大厅确认形态;
        - 异常交接(STATUS_HANDOFF_PREFIX 前缀):残局留在对局内 → exit 按当前画面路由清场退局,
          exit 不区分形态传参;
        - 其余(max_rounds 停备战留局采样,仅 is_debug=True / 假局守卫开局失败-中断)→ 跳过退出直接结束。
        loop fail 不经本节点:success 边才入,fail 无匹配出边 = app 失败收尾(残局下次启动预检兜底)。

        两段式:守卫段复用进局链弹窗守卫注册表 ENTRY_POPUP_GUARDS,清掉局末自动弹、会压住
        exit 识别的弹窗 → exit 调用段。两交接形态 exit 成功后置 ``ctx.cw_match = None``(幂等;
        同进程下一局 CwLoop 兜底建判据 ``ctx.cw_match is None`` 的前提)。exit 调用失败或
        守卫预算耗尽 → 本节点 FAIL → app 失败收尾(残局可见)。
        """
        prev = self._previous_round_result
        prev_status = prev.status if prev is not None else None
        is_handoff = (prev_status is not None
                      and prev_status.startswith(STATUS_HANDOFF_PREFIX))
        if prev_status != STATUS_LOBBY_DONE and not is_handoff:
            return self.round_success(f'非退出交接形态,跳过退出({prev_status})')
        screen = self.last_screenshot
        popup = try_handle_entry_popups(self, screen)
        if popup is not None:
            return popup
        op = CwEntryExit(self.ctx)
        result = self.round_by_op_result(op.execute())
        if result.is_success:
            self.ctx.cw_match = None
        return result
