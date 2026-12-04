
from dataclasses import dataclass
from typing import ClassVar

from cv2.typing import MatLike

from one_dragon.base.operation.operation import Operation
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.base.screen.screen_utils import get_match_screen_name

# 裸模块 logger 无 handler(框架日志走 'OneDragon',propagate=False),日志不会落地 → 挂框架 logger。
from one_dragon.utils.log_utils import log as _log
from sr_od.application.currency_war.currency_war_config import CurrencyWarConfig
from sr_od.application.currency_war.kernel.cw_entry_policy import (
    DifficultyEntryIntent,
    difficulty_entry_intent,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    CW_BLANK_CLICK_RECT,
    PREP_INTRO_OVERLAY_SCREENS,
    area_center,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen.cw_screen_briefing import (
    CwScreenBriefing,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_invest_env import (
    CwScreenInvestEnv,
)
from sr_od.application.currency_war.telemetry import state
from sr_od.context.sr_context import SrContext


@dataclass(frozen=True)
class EntryPopupGuardSpec:
    """入口链弹窗守卫参数行(一行 = 一个已建档弹窗的处置语义)。
    识别:identify 全部识别标志同帧命中才触发(与画面档精准匹配同判据);动作只用该弹窗自己建档的控件,零画面坐标进代码。
    循环语义统一 round_retry(具名状态),禁 round_wait——框架对 WAIT 不计 retry 且归零计数,会无界空转。
    两段动作(领后关闭):post_action_area_name 非 None 时,先点领取区、领后取新帧再点关闭钮,单守卫轮内完成;照单动作形态迁入会死循环重试「一键领取」(领完按钮消失、点击落空)。缺省 None = 单动作形态。
    """

    # 画面档 screen_name(单一真相源;字段序即数据表列序,值来自各建档 yml)
    screen_name: str
    # 识别标志 area 名全集,全命中才触发(AND;识别标志强度分层见各 spec 注释)
    identify_area_names: tuple[str, ...]
    # 点击目标 area 名(领取区或关闭钮,按弹窗动作语义选)
    action_area_name: str
    # 具名状态(失败出口的报警名,哨兵按「执行失败」消费)
    retry_status: str
    # 关闭/领取动画等待秒数
    wait_seconds: float
    # 两段动作(领后关闭)第二段的点击目标 area 名;None = 单动作形态
    post_action_area_name: str | None = None


# 列车补给每日弹窗:领取类动作,无 X 关闭钮。点中央徽章区会命中星琼图标,只开详情不领取,
# 必须点底部「文本-领取提示」;中央徽章 rect 以「区域-中央徽章危险区」留档,
# 仅供测试负向断言取坐标,生产代码永不点击。
_TRAIN_SUPPLY_GUARD = EntryPopupGuardSpec(
    screen_name='货币战争-列车补给弹窗',
    identify_area_names=('标识-列车补给',),
    action_area_name='文本-领取提示',
    retry_status='列车补给领取中',
    wait_seconds=3,
)

# 星琼详情弹窗:模态压暗+模糊背景下入口链背景识别标志全部失明,需此守卫接住。
# 两个识别标志须同帧 AND:「星琼」管召回、「稀有货币」管精度,不可单标志触发;
# 标志避开「当前持有」动态数字。关闭 = 弹窗右上角 X。
_JADE_DETAIL_GUARD = EntryPopupGuardSpec(
    screen_name='货币战争-星琼详情',
    identify_area_names=('标识-星琼标题', '标识-稀有货币'),
    action_area_name='按钮-关闭X',
    retry_status='星琼详情弹窗关闭中',
    wait_seconds=1.5,
)

# 星徽详情弹窗:全屏遮罩层,关闭 X 在屏幕右上角(非弹窗卡角,与星琼布局不同)。
# 识别标志 = 「套组标题 ∧ 合成公式」恒稳面板文本:标题对徽记名前缀变长稳健,
# 合成公式防角色详情装备子态的同名异位文本误命中。入口链无已知触发路径,本守卫是防御面。
_STAR_BADGE_GUARD = EntryPopupGuardSpec(
    screen_name='货币战争-星徽详情',
    identify_area_names=('标识-套组标题', '标识-合成公式'),
    action_area_name='按钮-关闭',
    retry_status='星徽详情弹窗关闭中',
    wait_seconds=1.5,
)

# 积分奖励页:局末积分达标自动弹。领后关闭两段动作:一键领取 → 领取动画 → 点 X 关;
# 领完弹窗可能自关或留 X,都靠守卫循环重识别收敛(第二段点击落空无害)。
# 局末自动弹会压住大厅识别,是 app 交接节点守卫段的主消费场景,不清则 exit 识别全落空。
_POINT_REWARD_GUARD = EntryPopupGuardSpec(
    screen_name='货币战争-积分奖励',
    identify_area_names=('标识-积分奖励',),
    action_area_name='按钮-一键领取',
    retry_status='积分奖励领取中',
    wait_seconds=2,
    post_action_area_name='按钮-关闭',
)

# 元组顺序 = 调用点执行序:supply 在 detail 族之前 = 领取优先;
# 积分奖励殿后(触发场景是局末自动弹,与入口链途中弹窗无同帧叠加路径,序位居后无冲突)。
ENTRY_POPUP_GUARDS: tuple[EntryPopupGuardSpec, ...] = (
    _TRAIN_SUPPLY_GUARD,
    _JADE_DETAIL_GUARD,
    _STAR_BADGE_GUARD,
    _POINT_REWARD_GUARD,
)


def _handle_entry_popup_spec(
        op: Operation, screen: MatLike,
        spec: EntryPopupGuardSpec) -> OperationRoundResult | None:
    """单条守卫:全部识别标志同帧命中才动作(识别不过就是不过,守卫没有盲点击)。点击后不原地断言成功,返回具名 round_retry 靠下一轮重观察裁决出口:下一轮标志不命中 = 关闭/领取落地,交下游既有分支;始终不落地 = 每圈耗 1 次节点预算,耗尽以 spec.retry_status 具名 FAIL。未命中返回 None;命中返回 round_retry(等关闭/领取动画回落)。
    两段动作语义见 EntryPopupGuardSpec;第二段点击不落地无害,下一轮守卫重识别再清。
    """
    if not all(op.round_by_find_area(
            screen, spec.screen_name, name,
            crop_first=False).is_success
            for name in spec.identify_area_names):
        return None
    _log.info('[cw-entry] 入口链弹窗 %s 命中 → 点 %s',
              spec.screen_name, spec.action_area_name)
    op.round_by_find_and_click_area(
        screen, spec.screen_name, spec.action_area_name,
        success_wait=2, crop_first=False)
    if spec.post_action_area_name is not None:
        op.round_by_find_and_click_area(
            op.screenshot(), spec.screen_name, spec.post_action_area_name,
            success_wait=2, crop_first=False)
    return op.round_retry(status=spec.retry_status, wait=spec.wait_seconds)


def try_handle_entry_popups(
        op: Operation, screen: MatLike) -> OperationRoundResult | None:
    """入口链弹窗守卫统一入口:按注册表序逐个识别,首个命中者执行动作;新弹窗 = 画面建档 + 注册表加一行,调用点零改动。
    模态弹窗盖场时背景识别标志全部失明,守卫须列于各节点一切既有分支之前。
    未命中返回 None(逐 spec 识别增量近零);命中返回具名 round_retry(计入节点预算)。
    """
    for spec in ENTRY_POPUP_GUARDS:
        result = _handle_entry_popup_spec(op, screen, spec)
        if result is not None:
            return result
    return None


def try_handle_train_supply_popup(
        op: Operation, screen: MatLike) -> OperationRoundResult | None:
    """列车补给每日弹窗守卫薄包装(委托注册表 supply 项,签名/语义原样)。
    仅为 CW 之外的真实消费方 ``back_to_normal_world_plus`` 保留;CW 入口链调用点一律走 ``try_handle_entry_popups``。
    """
    return _handle_entry_popup_spec(op, screen, _TRAIN_SUPPLY_GUARD)


class CwEntryStart(CwOperation):
    """从货币战争大厅开始/恢复一局,推进到「备战阶段」。
    起点:货币战争大厅;终点:货币战争-备战画面(对局已开始/恢复)。

    统一用「点前进按钮直到备战」循环,兼容四条路径的所有中间画面:
    - 有保存局:开始 → 继续进度 → (位面教程叠层)→ 备战。
    - 无保存局:开始 → 进入标准博弈 → 开始对局(职级难度确认)→ 简报 → 投资环境(3 选 1 + 确认)→ 备战。
    - 有挂起局:开始 → 模式选择-进行中 → 委托退出 op 结算挂起局回大厅 → 重开 → 正常新局链。挂起局一律放弃不续跑(语义见 CwEntryExit docstring)。
    - 残留大厅:上局结束「回大厅」的死按钮态 → 点「按钮-关闭」退出到朝露公馆大世界入口 → F 交互重进新鲜大厅 → 正常开始。

    前置:已在货币战争大厅(CwEntryEnter 之后)。到达备战(框架认画面,见 ``_at_prep``)后返回 STATUS_AT_PREP。

    注:备战阶段的「买牌 + 部署到前台 + 出战」循环由 ``CwScreenPrep 备战单轮`` 负责;装备识别经装备模板库 SIFT(非 OCR-only),deploy 需拖拽角色图标。
    """

    DIFFICULTY_SCREEN: ClassVar[str] = '货币战争-难度确认'
    LOBBY_SCREEN: ClassVar[str] = '货币战争-大厅'
    MODE_SELECT_SCREEN: ClassVar[str] = '货币战争-模式选择'
    BRIEFING_SCREEN: ClassVar[str] = '货币战争-简报'
    PREP_SCREEN: ClassVar[str] = '货币战争-备战'
    # 点开始后落在此两屏 = 服务端有未完成局,委托退出 op 处置(放弃不续跑)
    MODE_ONGOING_SCREEN: ClassVar[str] = '货币战争-模式选择-进行中'
    GIVEUP_CONFIRM_SCREEN: ClassVar[str] = '货币战争-模式选择-结束结算确认'

    STATUS_AT_PREP: ClassVar[str] = '到达备战阶段'

    # 推进步数上限(防死循环)
    MAX_ADVANCE_STEPS: ClassVar[int] = 60
    # 残留大厅判定所需的连续识别标志命中轮数(防点开始后的转场动画帧被误判残留态)
    LOBBY_RESIDUAL_CONFIRM_ROUNDS: ClassVar[int] = 2

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='开始货币战争对局')
        self._advance_steps: int = 0
        # 新局弃置判定去重闩(本入口链只判一次;见 _discard_stale_once docstring)
        self._stale_discarded: bool = False
        # 大厅识别标志(「标识-玩法名」)连续命中轮数(残留大厅判定计数,执行期现读)
        self._lobby_anchor_rounds: int = 0
        # 残留大厅逃逸进度:已点「按钮-关闭」露出大世界 / 已按 F 重进新鲜大厅
        self._residual_closed: bool = False
        self._residual_reentered: bool = False
        # 一次性旗标:区分「挂起局处置回的新鲜大厅」与「死按钮残留大厅」,前者直接点开始重开,
        # 不做旗标会把新鲜大厅误当残留态,走关X+F重进的逃逸弯路。
        self._disposed_pending_match: bool = False

    def _discard_stale_once(self, reason: str) -> None:
        """新局确凿信号处弃置上一局残留 match 状态容器(GameState);本链只判一次。
        难度确认/模式选择/简报三屏只在无保存局的新局路径出现(有保存局走「继续进度」直达,恢复的是同一物理对局——此时旧状态容器合法续用,不弃)。见 ``cw_strategy.discard_stale_match_container`` docstring。
        去重闩在首个信号处即置位,不取弃置函数的返回值:首个信号处无物可丢时闩若不置,下一个信号见到的 ``ctx.cw_match`` 正是本链几秒前自建的容器,会被当成「上一局残留」弃掉重建——难度确认屏读存、建容器时吸收进容器的职级随被弃容器丢失,同一物理局还会铸出两个 run。
        """
        if self._stale_discarded:
            return
        from sr_od.application.currency_war.strategies.impl.cw_strategy import (
            discard_stale_match_container,
        )
        discard_stale_match_container(self.ctx, reason)
        self._stale_discarded = True

    def _establish_match_once(self) -> None:
        """新局确凿信号处建立本局 match 状态容器(GameState)(match 生命周期前置)。
        与 ``_discard_stale_once`` 同址衔接(先弃置残留,再建立本局);已有状态容器(继续进度恢复)幂等直过。
        建在进对局时:简报观察先于 run loop 出现,session 不存在 = 观察无写目标。
        opened_via='new_game':新局确凿信号(三屏)只在无保存局的新局路径出现 = 开局方式事实。
        """
        from sr_od.application.currency_war.strategies.impl.cw_strategy_manager import (
            establish_new_match,
        )
        establish_new_match(
            self.ctx,
            CurrencyWarConfig(self.ctx.current_instance_idx),
            'new_game')

    def _at_prep(self, screen: MatLike) -> bool:
        """是否到达备战阶段:框架认画面(``current_prep_screen``)。

        画面清单 = 备战家族 + ``PREP_INTRO_OVERLAY_SCREENS``:压着「奇遇介绍」浮层的
        备战帧同样算到达——认出这个浮层 = 它压在备战上;关闭它归主循环备战 op 的
        入口清场(按浮层画面档里的关闭区),不在本 op 内关。"""
        return self.current_prep_screen(
            screen, extra_screens=PREP_INTRO_OVERLAY_SCREENS) is not None

    @operation_node(name='点开始', is_start_node=True)
    def click_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        if self._at_prep(screen):
            return self.round_success(CwEntryStart.STATUS_AT_PREP)
        # 模态弹窗盖住一切时开始按钮同样失明,守卫先于本节点既有分支。
        popup = try_handle_entry_popups(self, screen)
        if popup is not None:
            return popup
        # crop_first=False:小 area crop 易漏字,全屏 OCR 后按 area.rect 过滤更稳。
        return self.round_by_find_and_click_area(
            screen, CwEntryStart.LOBBY_SCREEN, '按钮-开始货币战争',
            retry_wait=1, success_wait=2, crop_first=False,
        )

    @node_from(from_name='点开始')
    @operation_node(name='推进到备战阶段', node_max_retry_times=60)
    def advance_to_prep(self) -> OperationRoundResult:
        screen = self.last_screenshot
        if self._at_prep(screen):
            return self.round_success(CwEntryStart.STATUS_AT_PREP)
        # 守卫先于一切状态分支:模态弹窗下大厅识别标志/前进按钮/教程提示全部失明,不接住则兜底空烧预算;
        # 守卫轮在弹窗分支返回,不落入 _advance_steps 自增,弹窗消化不烧 60 步推进预算。
        popup = try_handle_entry_popups(self, screen)
        if popup is not None:
            return popup

        # 残留大厅态:上局结束「回大厅」后大厅 UI 层残留,「开始」按钮不响应任何点击
        # (死按钮仍 OCR 可见,故判据用「标识-玩法名」而非按钮文字):点「按钮-关闭」退出到朝露公馆大世界入口,F 重进的大厅恢复可点。
        # 走到本节点仍见大厅识别标志 = 点开始未产生画面转移;连续多轮命中才判定(防转场动画帧误判)。
        if self.round_by_find_area(
                screen, CwEntryStart.LOBBY_SCREEN, '标识-玩法名',
                crop_first=False).is_success:
            self._lobby_anchor_rounds += 1
            if self._lobby_anchor_rounds < CwEntryStart.LOBBY_RESIDUAL_CONFIRM_ROUNDS:
                return self.round_retry(wait=1)
            # 处置回的新鲜大厅开始按钮可点,直接点开始重开;不走旗标会误当死按钮残留态去走关X+F逃逸。
            # 旗标一次性:点开始未落地(按钮渲染延迟)时下一轮已清,退化进既有残留逃逸逻辑,终点仍是重开,有界收敛。
            if self._disposed_pending_match:
                self._disposed_pending_match = False
                _log.info('[cw-entry] 挂起局处置回大厅 → 重新点「按钮-开始货币战争」')
                self.round_by_find_and_click_area(
                    screen, CwEntryStart.LOBBY_SCREEN, '按钮-开始货币战争',
                    success_wait=2, crop_first=False)
                return self.round_wait(wait=2)
            if not self._residual_closed:
                _log.info('[cw-entry] 大厅残留态(点开始无转移)→ 点「按钮-关闭」退出到世界入口')
                self._residual_closed = True
                self.round_by_find_and_click_area(
                    screen, CwEntryStart.LOBBY_SCREEN, '按钮-关闭',
                    success_wait=2, crop_first=False)
                return self.round_wait(wait=2)
            if not self._residual_reentered:
                # 关闭点击未落地 / 转场未完成(大厅层还在)→ 继续点关闭
                return self.round_by_find_and_click_area(
                    screen, CwEntryStart.LOBBY_SCREEN, '按钮-关闭',
                    retry_wait=1, crop_first=False)
            # 关闭 + F 重进后的大厅 = 新鲜大厅,开始按钮可点 → 重新点开始。
            # 本节点无 success 出边,必须 round_wait 自环续推(返回 helper 的 round_success 会让 op 在模式选择前假成功结束)。
            _log.info('[cw-entry] 残留逃逸后重回大厅 → 重新点「按钮-开始货币战争」')
            self.round_by_find_and_click_area(
                screen, CwEntryStart.LOBBY_SCREEN, '按钮-开始货币战争',
                success_wait=2, crop_first=False)
            return self.round_wait(wait=2)

        # 逃逸中途落在大世界朝露公馆入口(关闭后露出的场景):按 F 重进大厅。
        # lcs 0.7 防任务追踪文本「请前往…」与「前往参与」的子序列假阳性饿死本分支。
        if (self._residual_closed and not self._residual_reentered
                and self.round_by_ocr(screen, '货币战争', lcs_percent=0.7).is_success
                and not self.round_by_ocr(screen, '前往参与', lcs_percent=0.7).is_success):
            _log.info('[cw-entry] 残留逃逸:世界入口(朝露公馆)→ 按 F 重进货币战争大厅')
            self._residual_reentered = True
            self.ctx.controller.btn_tap(self.ctx.controller.game_config.key_interact)
            return self.round_wait(wait=2)

        self._advance_steps += 1
        if self._advance_steps > CwEntryStart.MAX_ADVANCE_STEPS:
            return self.round_fail(status='推进到备战阶段超时')

        # 点开始后落在此两屏 = 服务端有未完成局,委托退出 op 结算(放弃不续跑)回大厅,由上方旗标短路重开;
        # 委托中途失败残留的弹窗由下一轮重新委托收敛。
        # 惰性 import:退出 op 依赖对局循环一族,模块级 import 有环向风险。
        pending_screen = get_match_screen_name(
            self.ctx, screen,
            screen_name_list=[CwEntryStart.MODE_ONGOING_SCREEN,
                              CwEntryStart.GIVEUP_CONFIRM_SCREEN])
        if pending_screen is not None:
            from sr_od.application.currency_war.operations.cw_entry.cw_entry_exit import (
                CwEntryExit,
            )
            _log.info('[cw-entry] 挂起对局入口 %s → 委托退出 op 结算挂起局', pending_screen)
            exit_result = CwEntryExit(self.ctx).execute()
            if exit_result.success:
                self._disposed_pending_match = True
                return self.round_wait(wait=2)
            return self.round_retry('挂起局退出未完成,重试委托', wait=1)

        # 点卡触发的「可合成列表」详情弹窗 → 点面板外空白关:弹窗已自关时 ESC 会落备战误弹「中断挑战」,空白点在弹窗未开时是无害空点。
        # lcs 0.8:「可合成列表」5 字词容忍 1 字误读(4/5=0.8),拒子序列误匹配。
        if self.round_by_ocr(screen, '可合成列表',
                             lcs_percent=0.8).is_success:
            _blank = area_center(self.ctx, '区域-空白关闭', CwEntryStart.PREP_SCREEN)
            if _blank is not None:
                self.ctx.controller.click(_blank)
            return self.round_wait(wait=1.5)

        # 难度确认屏:选难度按 kernel/cw_entry_policy「恒选最高」缺省纯函数,本 op 只观察(按钮在场+职级读数)按意图机械点击:
        # 「返回最高职级」在场 = 未在最高职级,先切到玩家最高职级再「开始对局」。
        # 本屏 = 新局确凿信号:见屏即弃置旧局残留、建立本局容器(同链后续信号幂等)。
        if self.ctx.cw_selected_difficulty is None and self.round_by_find_area(
                screen, CwEntryStart.DIFFICULTY_SCREEN, '标识-当前职级难度效果',
                crop_first=False).is_success:
            from sr_od.application.currency_war.obs.cw_difficulty_confirm_obs import (
                read_selected_difficulty,
            )
            _diff = read_selected_difficulty(self.ctx, screen)
            if _diff:
                self.ctx.cw_selected_difficulty = _diff
                _log.info('[cw-entry] 本局职级: %s', _diff)
        if self.round_by_find_area(
                screen, CwEntryStart.DIFFICULTY_SCREEN, '标识-当前职级难度效果',
                crop_first=False).is_success:
            self._discard_stale_once('到达难度确认屏=新局开始')
            self._establish_match_once()
        _go_highest_seen = self.round_by_find_area(
            screen, CwEntryStart.DIFFICULTY_SCREEN, '按钮-返回最高职级',
            crop_first=False).is_success
        _start_seen = self.round_by_find_area(
            screen, CwEntryStart.DIFFICULTY_SCREEN, '按钮-开始对局',
            crop_first=False).is_success
        _intent = difficulty_entry_intent(
            _go_highest_seen, _start_seen, self.ctx.cw_selected_difficulty)
        if _intent is DifficultyEntryIntent.SWITCH_TO_HIGHEST:
            self.round_by_find_and_click_area(
                screen, CwEntryStart.DIFFICULTY_SCREEN, '按钮-返回最高职级',
                success_wait=2, crop_first=False)
            return self.round_wait(wait=2)
        if _intent is DifficultyEntryIntent.START_MATCH:
            self.round_by_find_and_click_area(
                screen, CwEntryStart.DIFFICULTY_SCREEN, '按钮-开始对局',
                success_wait=2, crop_first=False)
            return self.round_wait(wait=2)
        # 前进按钮 area 点击;「开始对局」已在上面难度确认段单独处理(要先判「返回最高职级」切最高难度)。
        if self.round_by_find_and_click_area(
                screen, CwEntryStart.MODE_SELECT_SCREEN, '按钮-进入标准博弈',
                success_wait=2, crop_first=False).is_success:
            return self.round_wait(wait=1)
        # 模式选择屏可见 = 新局确凿信号(点击未中也不丢信号)
        if self.round_by_find_area(
                screen, CwEntryStart.MODE_SELECT_SCREEN, '按钮-进入标准博弈',
                crop_first=False).is_success:
            self._discard_stale_once('到达模式选择屏=新局开始')
            self._establish_match_once()
        # 简报屏 → CwScreenBriefing(观察直写 session)。
        if self.round_by_find_area(
                screen, CwEntryStart.BRIEFING_SCREEN, '标识-本场对局首领',
                crop_first=False).is_success:
            self._discard_stale_once('到达简报屏=新局开始')
            self._establish_match_once()
            # 新局路径第一个遥测生产分支:run 通常已在 establish 建好,此处幂等直过;
            # 调用保留为兜底——重启后中途进局直达本屏、未经 establish 建容器时,简报行落盘前必有 run。
            state.ensure_run_started(self.ctx.cw_match,
                                     self.ctx.cw_selected_difficulty or '')
            _log.info('[cw-entry] 到达简报屏 → CwScreenBriefing(读词缀/boss 写 session + 下一步)')
            CwScreenBriefing(self.ctx).execute()
            return self.round_wait(wait=2)
        # 1b) 「继续进度」(恢复保存局弹窗,暂无 screen_info)→ ocr;4 字独有,LCS 风险低
        if self.round_by_ocr_and_click(screen, '继续进度', success_wait=2).is_success:
            return self.round_wait(wait=1)
        # 投资环境 3 选 1 → CwScreenInvestEnv:OCR 3 卡名 + 策略层打分 + 点最优卡底 + 确认,开局与主循环统一走此 handler。
        if self.round_by_find_area(screen, '货币战争-投资环境', '标识-投资环境').is_success:
            # 选卡前兜底:即使简报屏因转场被跳过,env 行落盘前必有归属本局的 open run(幂等)。
            state.ensure_run_started(self.ctx.cw_match,
                                     self.ctx.cw_selected_difficulty or '')
            _log.info('[cw-entry] 到达投资环境 → CwScreenInvestEnv(3 选 1 + 确认)')
            CwScreenInvestEnv(self.ctx).execute()
            return self.round_wait(wait=2)
        # 投资策略 3 选 1 → CwScreenInvestStrategy:打分(STRATEGY_BINDINGS)+确认。
        # 开局流程「简报→投资环境→投资策略→备战」,本屏会在推进窗口出现。
        if self.round_by_find_area(screen, '货币战争-投资策略', '标识-请选择投资策略').is_success:
            _log.info('[cw-entry] 到达投资策略屏 → CwScreenInvestStrategy(3 选 1 + 确认)')
            # 与 env 同款兜底:环境屏被跳过、策略屏直达时,落盘前保证有 open run(幂等)。
            state.ensure_run_started(self.ctx.cw_match,
                                     self.ctx.cw_selected_difficulty or '')
            from sr_od.application.currency_war.operations.cw_screen.cw_screen_invest_strategy import (
                CwScreenInvestStrategy,
            )
            CwScreenInvestStrategy(self.ctx).execute()
            return self.round_wait(wait=2)
        # 位面教程叠层 → 点空白;lcs 0.8:拒「点击空白处关闭」互串,容忍 1 字误读。
        if self.round_by_ocr(screen, '点击空白处继续',
                             lcs_percent=0.8).is_success:
            self.ctx.controller.click(CW_BLANK_CLICK_RECT.center)
            return self.round_wait(wait=1)

        return self.round_retry(wait=1)
