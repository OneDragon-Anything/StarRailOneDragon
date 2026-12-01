
from dataclasses import dataclass
from typing import ClassVar

from cv2.typing import MatLike

from one_dragon.base.operation.operation import Operation
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.base.screen.screen_utils import get_match_screen_name

# 迁移审计遥测缺口②同源:裸模块 logger 无 handler(框架日志走 'OneDragon',
# propagate=False),本文件日志从未落地 → 改挂框架 logger。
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

    识别契约与画面档精准匹配同判据:identify 全部识别标志同帧命中 = is_precise 同义,
    守卫不发明第二套识别语义。动作只用该弹窗自己建档的控件,
    零画面坐标进代码(坐标单一真相源在 screen_info)。循环语义统一 round_retry
    (具名状态),禁 round_wait——框架对 WAIT 不计 retry 且归零计数(
    实证),会无界空转。

    两段动作(领后关闭):积分奖励类弹窗的处置 = 先点领取区、领后取新帧再点
    关闭钮,单守卫轮内完成;照单动作形态迁入会死循环重试「一键领取」(领完
    按钮消失、点击落空)。缺省 None = 单动作形态(既有三条不变)。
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


# 列车补给每日弹窗(建档 assets/game_data/screen_info/currency_war_train_supply.yml):
# 领取类动作,无 X 关闭钮。点击目标 = 底部「文本-领取提示」——中央徽章区点击
# 会命中徽章内下缘的星琼图标,「只开详情不领取」(S1 两次活体复现,S2 实证点
# 提示区 (960,910) 一次领取成功且不开详情)。中央徽章 rect 以
# 「区域-中央徽章危险区」留档,仅供测试负向断言取坐标,生产代码永不点击。
# 单识别标志 4 字 @0.75 强识别标志,天然满足识别标志强度分层。
_TRAIN_SUPPLY_GUARD = EntryPopupGuardSpec(
    screen_name='货币战争-列车补给弹窗',
    identify_area_names=('标识-列车补给',),
    action_area_name='文本-领取提示',
    retry_status='列车补给领取中',
    wait_seconds=3,
)

# 星琼(稀有货币)详情弹窗(建档 assets/game_data/screen_info/currency_war_stellar_jade_detail.yml;
# 实机卡死事故):模态压暗+模糊背景下入口链全部背景识别标志失明。
# 两个识别标志同帧命中 AND:「星琼」@0.5 管召回(2 字 @0.5 = 含任一字符即命中,全家族最弱配置,
# 不可单识别标志触发)+「稀有货币」@0.75 管精度(4 字容 1 字形变);识别标志避开动态值
# (「当前持有」数字变动不入识别标志)。关闭 = 弹窗右上角 X;禁键令,点空白关闭未
# 采样不作默认手段。
_JADE_DETAIL_GUARD = EntryPopupGuardSpec(
    screen_name='货币战争-星琼详情',
    identify_area_names=('标识-星琼标题', '标识-稀有货币'),
    action_area_name='按钮-关闭X',
    retry_status='星琼详情弹窗关闭中',
    wait_seconds=1.5,
)

# 星徽详情弹窗(建档 assets/game_data/screen_info/currency_war_star_badge_detail.yml):
# 全屏遮罩层,关闭 X 在屏幕右上角(非弹窗卡角——与星琼的布局差异 = 同族泛化
# 必须逐弹窗从画面档取坐标的实证)。id_mark 组合 = 「套组标题 ∧ 合成公式」
# (两处面板结构家具,恒稳;原类别行识别标志「流派星徽」随徽记类别可变已降为普通
# area):标题识别标志实测对徽记名前缀变长稳健(「燃血星徽套组」@0.9 命中),
# 合成公式识别标志位置绑定(角色详情装备子态的同名文本在 (1100,815) 异位,
# 语料反向验证不击穿)。星徽详情已知触发场景全在对局内,入口链无已知触发
# 路径,本守卫本质是防御面;对局内分发(阶段一身份)同组合,与本入口同向;
# OR 接管面 = op 内 entry_ok(两识别标志其一)。
# 原与「对局内 OR」的有意分叉声明已随分发并入建档组合 AND 失效
# (历史读法以本注为准)。
_STAR_BADGE_GUARD = EntryPopupGuardSpec(
    screen_name='货币战争-星徽详情',
    identify_area_names=('标识-套组标题', '标识-合成公式'),
    action_area_name='按钮-关闭',
    retry_status='星徽详情弹窗关闭中',
    wait_seconds=1.5,
)

# 积分奖励页(建档 assets/game_data/screen_info/currency_war_score_rewards.yml;
# M58 停机建档:局末积分达标自动弹,bot 不认识此屏 → 干等超时 196s)。
# 领后关闭两段动作(原进局链推进循环的内联分支,已迁入注册表):一键领取(有
# 达标奖励)→ 领取动画(主动作 success_wait 覆盖)→ 点 X 关回原画面;领完弹窗
# 自关或留 X 两种形态都由守卫循环重识别收敛(第二段点击落空无害,识别标志
# 持续命中期间逐轮重清)。识别标志 = 「标识-积分奖励」4 字单识别标志,与
# supply 同强度分层。本守卫是 app 交接节点守卫段的主消费场景(局末自动弹
# 恰好压住大厅识别 → 不清则 exit 识别全落空)。
_POINT_REWARD_GUARD = EntryPopupGuardSpec(
    screen_name='货币战争-积分奖励',
    identify_area_names=('标识-积分奖励',),
    action_area_name='按钮-一键领取',
    retry_status='积分奖励领取中',
    wait_seconds=2,
    post_action_area_name='按钮-关闭',
)

# 注册表元组顺序 = 调用点执行序:supply 在 detail 族之前(领取优先,
# 调用点约定;叠层语义:supply 弹窗被 detail 盖住时其背景识别标志 OCR 不命中,
# 自然让位给 detail,序位无害)。积分奖励殿后:领取类动作与 supply 同族,
# 但触发场景是局末自动弹(压大厅),与入口链途中弹窗无同帧叠加路径,
# 序位居后无冲突。序位知识只住这一处数据。升级依据:
# 预约「第三个同族弹窗出现时升级为注册表」,由星徽落位触发。
ENTRY_POPUP_GUARDS: tuple[EntryPopupGuardSpec, ...] = (
    _TRAIN_SUPPLY_GUARD,
    _JADE_DETAIL_GUARD,
    _STAR_BADGE_GUARD,
    _POINT_REWARD_GUARD,
)


def _handle_entry_popup_spec(
        op: Operation, screen: MatLike,
        spec: EntryPopupGuardSpec) -> OperationRoundResult | None:
    """单条守卫语义:全部识别标志同帧命中才动作(识别不过就是不过,守卫没有盲点击)。

    点击后不原地断言成功——返回具名 round_retry,靠下一轮重观察裁决出口
    (「点了≠成了」在循环层兑现):下一轮弹窗识别标志不命中 = 关闭/领取落地,交下游
    既有分支;点击始终不落地 = 每圈耗 1 次节点预算,预算耗尽以 spec.retry_status
    具名 FAIL(改形)。

    两段动作(spec.post_action_area_name 非 None):主动作(领取)点击的
    success_wait 覆盖领取结算动画,随后取新帧点第二段(关闭)——关闭前重截
    是领后画面已变的实测语义(旧内联分支同款);第二段点击不落地无害,下一
    轮守卫重识别再清(识别标志在弹窗未被关闭期间持续命中)。

    op:Operation 基类(SrOperation/SrApplication 共同祖先,round_by_* 同源)。
    未命中返回 None;命中返回 round_retry(等关闭/领取动画回落)。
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
    """入口链弹窗守卫统一入口:按注册表序逐个识别,首个命中者执行动作。

    四个调用点(app ``_enter_lobby`` 首节点 / ``cw_entry_enter.wait_lobby`` 纵深 /
    ``cw_entry_start.click_start`` / ``advance_to_prep`` 一切状态分支之前)收敛为
    对本函数的单行调用;新成员 = 画面建档 + 注册表加一行,调用点零改动(
    升级依据 = 预约的第三个同族弹窗)。模态弹窗盖场时背景识别标志全部
    失明,守卫列于各节点一切既有分支之前(调用点契约)。

    op:Operation 基类(SrOperation/SrApplication 共同祖先,round_by_* 同源)。
    未命中返回 None(同帧 OCR 缓存下逐 spec 近零增量);命中返回具名 round_retry
    (计入节点预算)。
    """
    for spec in ENTRY_POPUP_GUARDS:
        result = _handle_entry_popup_spec(op, screen, spec)
        if result is not None:
            return result
    return None


def try_handle_train_supply_popup(
        op: Operation, screen: MatLike) -> OperationRoundResult | None:
    """列车补给每日弹窗守卫薄包装(委托注册表 supply 项,签名/语义原样)。

    唯一保留理由 = CW 之外的真实消费方 ``back_to_normal_world_plus``(通用
    「返回大世界」op 只管 supply;要不要也接 detail 族弹窗是独立决策,不入守卫
    注册表批,非目标)。CW 入口链调用点一律走 ``try_handle_entry_popups``;
    jade/badge 无 CW 外消费方,不设薄包装(零调用死代码兼第二测试面,会遮蔽
    序位/收敛行为)。
    """
    return _handle_entry_popup_spec(op, screen, _TRAIN_SUPPLY_GUARD)


class CwEntryStart(CwOperation):
    """从货币战争大厅开始/恢复一局,推进到「备战阶段」。
    起点:货币战争大厅;终点:货币战争-备战画面(对局已开始/恢复)。

    统一用「点前进按钮直到备战」循环,兼容三条路径的所有中间画面:
    - 有保存局:开始 → 继续进度 → (位面教程叠层)→ 备战。
    - 无保存局:开始 → 进入标准博弈 → 开始对局(职级难度确认)→ 简报(下一步)
      → 投资环境(3 选 1 + 确认)→ 备战。
    - 有挂起局:开始 → 模式选择-进行中 → (委托退出 op 结算挂起局回大厅)
      → 重开 → 正常新局链。挂起局一律放弃不续跑(语义见 CwEntryExit docstring)。
    - 残留大厅:上局结束「回大厅」的死按钮态 → 点「按钮-关闭」退出到朝露公馆
      大世界入口 → F 交互重进新鲜大厅 → 正常开始。

    前置:已在货币战争大厅(CwEntryEnter 之后)。到达备战(框架认画面,见 ``_at_prep``)
    后返回 STATUS_AT_PREP。

    注:备战阶段的「买牌 + 部署到前台 + 出战」循环由 ``CwScreenPrep 备战单轮`` 负责;装备识别经
    装备模板库 SIFT(D-27/D-28,非 OCR-only —— 旧「视觉大模型 看不到图标位置」判断已破,
    装备模板库 SIFT 识别装备区 owned icon)。deploy 需拖拽角色图标(装备拖拽机制 D-18,待 live 验证)。
    """

    # 点空白关闭「点击空白处继续」教程叠层:区域 = kernel 共享常量 CW_BLANK_CLICK_RECT
    #(跨屏消费,不建档理由见该常量注释)
    # 入口链路 screen_info 画面名;按钮经 round_by_find_and_click_area / area_center 读(替代全屏 ocr)
    DIFFICULTY_SCREEN: ClassVar[str] = '货币战争-难度确认'
    LOBBY_SCREEN: ClassVar[str] = '货币战争-大厅'
    MODE_SELECT_SCREEN: ClassVar[str] = '货币战争-模式选择'
    BRIEFING_SCREEN: ClassVar[str] = '货币战争-简报'
    PREP_SCREEN: ClassVar[str] = '货币战争-备战'
    # 挂起对局入口两屏(白名单屏):点开始后落在此处 = 服务端有未完成局,
    # 委托退出 op 处置(屏级全 id_mark AND 点名判定,与退出链路由同防线)
    MODE_ONGOING_SCREEN: ClassVar[str] = '货币战争-模式选择-进行中'
    GIVEUP_CONFIRM_SCREEN: ClassVar[str] = '货币战争-模式选择-结束结算确认'
    # 弹窗守卫族的画面名已收拢进模块级 ENTRY_POPUP_GUARDS 注册表(单一数据源,
    # 本类不再重复持名)。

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
        # 挂起局处置回大厅的重入旗标(一次性):区分「处置成功回的新鲜大厅」
        # (开始按钮可点)与「点开始无转移的死按钮残留大厅」——后者走关X+F
        # 重进的逃逸弯路,前者直接点开始重开;不做旗标会误走逃逸弯路。
        self._disposed_pending_match: bool = False

    def _discard_stale_once(self, reason: str) -> None:
        """新局确凿信号处弃置上一局残留 match 状态容器(GameState);本链只判一次。

        难度确认/模式选择/简报三屏只在**无保存局的新局路径**出现(有保存局走
        「继续进度」直达,恢复的是同一物理对局 —— 此时旧状态容器合法续用,不弃)。
        见 ``cw_strategy.discard_stale_match_container`` docstring。

        去重闩 = 「本入口链已做过一次新局弃置判定」即置位,**不取弃置函数的
        返回值**:三屏是同一条新局路径上的三个备选信号,要丢的只有进链前就在
        的上一局残留——它在首个信号处一次判尽。首个信号处无物可丢(返回
        False)时闩若不置,下一个信号见到的 ``ctx.cw_match`` 正是本链几秒前
        自建的容器,会被当成「上一局残留」弃掉重建:难度确认屏读存、建容器时
        吸收进容器的职级随被弃容器丢失,同一物理局还会铸出两个 run(被弃那段
        只带开局种子行与职级行、零画面观察)。闩置位后,后续信号的
        ``_establish_match_once`` 对已在容器幂等直过。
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

        与 ``_discard_stale_once`` 同址衔接(先弃置残留,再建立本局):
        session 建立时机从 run 首帧 handle_init 前移到进对局——简报观察
        (P3 起 CwScreenBriefing 直写 session)先于 run loop 出现,session 不存在
        = 观察无写目标。已有状态容器(继续进度恢复)幂等直过。
        opened_via='new_game':新局确凿信号(三屏)只在无保存局的新局路径
        出现 = 开局方式事实(判据 = 2026-11-19-resume-rebuild design §2.2)。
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
        # 入口链弹窗守卫(注册表统一入口,supply→jade→badge 序位见
        # ENTRY_POPUP_GUARDS;/):模态弹窗盖住一切时
        # 开始按钮同样失明,守卫先于本节点既有分支。
        popup = try_handle_entry_popups(self, screen)
        if popup is not None:
            return popup
        # lobby screen_info area(按钮-开始货币战争)替代全屏 ocr(根治 LCS 误匹配)。
        # crop_first=False:全屏 OCR 后按 area.rect 过滤(小 area crop 易漏字,全屏 OCR 稳)。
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
        # 入口链弹窗守卫(注册表统一入口)先于一切状态分支:模态压暗+
        # 模糊背景下大厅识别标志/前进按钮/教程提示全部失明,不接住则走兜底空烧预算。
        # 守卫轮在弹窗分支返回,不落入下方 _advance_steps 自增(弹窗消化不烧
        # 60 步推进预算,序位约定)。
        popup = try_handle_entry_popups(self, screen)
        if popup is not None:
            return popup

        # 残留大厅态(实机事故:上局结束「回大厅」后大厅 UI 层残留,
        # app 层 _enter_lobby 见大厅识别标志即跳过 enter op → 死按钮态直达本 op)。
        # 该态「开始」按钮不响应任何点击(死按钮仍 OCR 可见,故判据用大厅识别标志
        # 「标识-玩法名」而非开始按钮文字),右上角「按钮-关闭」才是真退出:
        # 关闭后露出朝露公馆大世界入口,F 交互重进的大厅恢复可点。走到本节点仍见
        # 大厅识别标志 = 「点开始」未产生画面转移 → 残留态;连续多轮识别标志命中才判定
        # (防转场动画帧误判)。若 BackToNormalWorldPlus 已处理残留,本分支不触发。
        if self.round_by_find_area(
                screen, CwEntryStart.LOBBY_SCREEN, '标识-玩法名',
                crop_first=False).is_success:
            self._lobby_anchor_rounds += 1
            if self._lobby_anchor_rounds < CwEntryStart.LOBBY_RESIDUAL_CONFIRM_ROUNDS:
                return self.round_retry(wait=1)
            # 挂起局处置回大厅的重入旗标(短路,优先于残留逃逸):刚委托退出
            # op 结算完挂起局回的大厅是「新鲜大厅」(开始按钮可点),直接点开始
            # 重开新局链;不走旗标会把它当死按钮残留态误走去关X+F重进的
            # 逃逸弯路。动作与既有残留逃逸尾步同款,前提不同。旗标一次性:
            # 点开始未落地(按钮渲染延迟)时下一轮旗标已清,退化进既有残留
            # 逻辑(2 轮计数后关X+F重进),终点仍是新鲜大厅重开,有界收敛。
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
            # 本节点无 success 出边,必须 round_wait 自环续推(返回 helper 的
            # round_success 会让 op 在模式选择前假成功结束)。
            _log.info('[cw-entry] 残留逃逸后重回大厅 → 重新点「按钮-开始货币战争」')
            self.round_by_find_and_click_area(
                screen, CwEntryStart.LOBBY_SCREEN, '按钮-开始货币战争',
                success_wait=2, crop_first=False)
            return self.round_wait(wait=2)

        # 逃逸中途落在大世界朝露公馆入口(关闭后露出的场景):按 F 重进大厅
        # (与 CwEntryEnter.wait_lobby 的 F 分支同手势;带 lcs 0.7 防任务
        # 追踪文本「请前往…」与「前往参与」的子序列假阳性饿死本分支)。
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

        # 挂起对局入口两屏(白名单屏,不在对局中名单内)屏级点名:点开始后
        # 落在「模式选择-进行中/结束结算确认」= 服务端有未完成局,委托退出
        # op 结算(放弃不续跑)回大厅,由上方旗标短路重开。判定 = get_match_
        # screen_name 单屏点名(全 id_mark AND:双锚「进行中」∧「结束并结算」,
        # 同族模拟宇宙-世界详情页凑不齐组合)。委托中途失败残留的弹窗由下一
        # 轮重新委托收敛(含确认弹窗的防御面)。节点内惰性 import:退出 op
        # 依赖对局循环一族,模块级 import 有环向风险。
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

        # 0) 详情弹窗(点卡触发的"可合成列表")→ 点面板外空白关(与外循环角色详情弹窗分支同款,
        #    CwScreenRoleDetailOverlay 同弹窗同修;旧按 ESC:浮窗已自关时 ESC 落
        #    备战会误弹「中断挑战」bug#2,空白点在弹窗未开时是无害空点)。
        #    ⚠️ 待实机核:该 overlay 帧上「区域-空白关闭」坐标未实机复点
        #    (关闭机制经建档 live 验,见 CwScreenRoleDetailOverlay 模块头)。
        # 「可合成列表」5 字词 lcs 0.8:容忍 1 字误读(4/5=0.8),拒子序列
        # 误匹配面;序位保护仍在(本分支在弹窗守卫/残留大厅分支之后的推进段尾)
        # 独占消费(flow/loop.md 兜底 OCR 判定须收紧 lcs 条款)。
        if self.round_by_ocr(screen, '可合成列表',
                             lcs_percent=0.8).is_success:
            _blank = area_center(self.ctx, '区域-空白关闭', CwEntryStart.PREP_SCREEN)
            if _blank is not None:
                self.ctx.controller.click(_blank)
            return self.round_wait(wait=1.5)

        # 1) 前进按钮(恢复/新局两路的明确推进)
        # 难度确认屏:选难度判据单一源 = kernel/cw_entry_policy「恒选最高」缺省纯函数
        # (行为保持契约 = 同输入同动作):「按钮-返回最高职级」在场 = 未在
        # 最高职级 → 先点它切到玩家最高职级(本号 = A8 财富造物主,即目标最高难度),
        # 再「开始对局」;本 op 只做观察(按钮在场 + 职级读数)→ 按意图机械点击。
        # (入口画面建档发现:此前 op 直接点"开始对局" → 一直打 A5 而非目标的最高难度。)
        # 难度确认:用 screen_info area 检测+点击(round_by_find_and_click_area),替代全屏 round_by_ocr。
        # crop_first=False:全屏 OCR 后按 area.rect 过滤(小 area crop 易漏字,全屏 OCR 稳)。
        # 读本局职级(难度确认屏「标识-当前难度职级」→ ctx.cw_selected_difficulty 中转;切最高后 = A8)
        # → loop __init__ copy session → 策略层填 state(3.5.1 接入调用)。
        # 难度确认屏 = 新局确凿信号(不受 cw_selected_difficulty 门限),
        # 见屏即做本链的新局弃置判定 + 建本局容器(run 在容器首行前铸好);
        # 同链后续新局信号(模式选择/简报)幂等,不再弃置重建。
        # 难度读取段挪到 establish 之前(同节点相邻段,重整配套 = design
        # §2.4):establish 内 ensure 的 difficulty 实参取「难度确认屏读存的
        # 值」,旧铸段时点语义保持;难度读数参与下方入口意图判定,挪序后
        # 本帧内先读后意图,判定输入不变。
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
        # 1a) 有 screen_info 的前进按钮 → area 点击(替代全屏 ocr,根治 LCS 误匹配)。
        #     「开始对局」已在上面难度确认段单独处理(因要先判「返回最高职级」切最高难度)。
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
        # 简报屏 → CwScreenBriefing( P3b:观察直写 session,HandleBriefing 已停用;
        # 一屏一 op 调度不变)。
        if self.round_by_find_area(
                screen, CwEntryStart.BRIEFING_SCREEN, '标识-本场对局首领',
                crop_first=False).is_success:
            self._discard_stale_once('到达简报屏=新局开始')
            self._establish_match_once()
            # 简报识别标志 = 新局路径上第一个遥测生产分支。此处 ensure =
            # 纯认领(本局 run 已在 establish 漏斗段1 铸好,先于开局种子行;
            # 同 session 幂等直过);调用保留 = 容器不经漏斗的形态(重启后
            # 中途进局直达本屏)下,简报行落盘前的兜底铸造。难度已在前序
            # 难度确认回合读存。
            state.ensure_run_started(self.ctx.cw_match,
                                     self.ctx.cw_selected_difficulty or '')
            _log.info('[cw-entry] 到达简报屏 → CwScreenBriefing(读词缀/boss 写 session + 下一步)')
            CwScreenBriefing(self.ctx).execute()
            return self.round_wait(wait=2)
        # 1b) 「继续进度」(恢复保存局弹窗,暂无 screen_info)→ ocr;4 字独有,LCS 风险低
        if self.round_by_ocr_and_click(screen, '继续进度', success_wait=2).is_success:
            return self.round_wait(wait=1)
        # 2) 投资环境 3 选 1 → CwScreenInvestEnv(OCR 3 卡名 + 策略层投资环境策略器打分 + 点最优卡底
        #    + 确认)。统一开局与主循环的投资环境处理(处理逻辑在 handler)。
        #    handler 内有 round_by_ocr('投资环境') 入口日志。
        if self.round_by_find_area(screen, '货币战争-投资环境', '标识-投资环境').is_success:
            # :「选卡前铸造」硬保证——即使简报屏因转场被跳过,env 行
            # 落盘前必有归属本局的 open run(幂等,重复调用零成本)。
            state.ensure_run_started(self.ctx.cw_match,
                                     self.ctx.cw_selected_difficulty or '')
            _log.info('[cw-entry] 到达投资环境 → CwScreenInvestEnv(3 选 1 + 确认)')
            CwScreenInvestEnv(self.ctx).execute()
            return self.round_wait(wait=2)
        # 2b) 投资策略 3 选 1 → CwScreenInvestStrategy(M41 实机修复:开局流程
        #     「简报→投资环境→投资策略→备战」,本屏在推进窗口出现但无分支 → 干等超时 196s
        #     [日志已实测确认:OCR 反复读到「请选择投资策略」+三卡名,advance 无命中]。handler
        #     内含打分(STRATEGY_BINDINGS)+确认;此前只在 prep 主循环内被调度。
        if self.round_by_find_area(screen, '货币战争-投资策略', '标识-请选择投资策略').is_success:
            _log.info('[cw-entry] 到达投资策略屏 → CwScreenInvestStrategy(3 选 1 + 确认)')
            # 策略 kind 与 env 同一写端漏斗同一时序缺陷,环境屏被
            # 跳过而策略屏直达时的兜底铸造(幂等)。
            state.ensure_run_started(self.ctx.cw_match,
                                     self.ctx.cw_selected_difficulty or '')
            from sr_od.application.currency_war.operations.cw_screen.cw_screen_invest_strategy import (
                CwScreenInvestStrategy,
            )
            CwScreenInvestStrategy(self.ctx).execute()
            return self.round_wait(wait=2)
        # 3) 位面教程叠层 → 点空白;lcs 0.8 拒「点击空白处关闭」互串
        # (5/7≈0.71 过默认,同 wait_lobby 分支对称面),容忍 1 字误读(6/7≈0.86)
        if self.round_by_ocr(screen, '点击空白处继续',
                             lcs_percent=0.8).is_success:
            self.ctx.controller.click(CW_BLANK_CLICK_RECT.center)
            return self.round_wait(wait=1)
        # 积分奖励页原为内联分支(3b,一键领取→关闭),已迁入模块级守卫注册表
        # (_POINT_REWARD_GUARD,领后关闭两段动作):本节点顶部守卫先于一切
        # 状态分支,内联分支不可达,删除(单一处置语义,禁两处各写一份)。

        return self.round_retry(wait=1)
