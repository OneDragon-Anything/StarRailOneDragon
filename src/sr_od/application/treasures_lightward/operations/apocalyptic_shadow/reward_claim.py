"""逐光捡金各玩法的期次累计奖励领取:选关屏的奖励入口 → 馈赠弹窗两个页签各领一次 → 关闭返回选关。
末日幻影的交互模型见 docs/game/screens/末日幻影-祭礼奖励.md:领取形态 = 一键全领,
点任一「领取」按钮即发放该页签全部可领档位;领取后弹「获得物品」覆盖页,点空白处关闭。
其余玩法的馈赠弹窗与它同位同构,只有页签名不同,按 mode 取一份配置走同一套流程。
末日幻影选关屏的「奇珍琳琅」袋子入口打开的是兑换商店,与本 op 无关,勿混淆。

异相仲裁的可领行可能排在第一屏以下(如骑士关卡星级奖励):配置了页签红叹号角标
(`tab_alert_areas`)的玩法,可见部分没有「领取」但角标在时向下翻页再读,
领完翻回顶部复核;未配置的玩法行为不变(无可领即收口)。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.operations.sr_operation import SrOperation

if TYPE_CHECKING:

    from sr_od.context.sr_context import SrContext


@dataclass(frozen=True)
class ClaimModeConfig:
    """一个玩法的领奖配置。select_screen: 选关屏画面名;select_anchors: 选关屏的两个身份锚,
    都对上才算在选关屏;entry_area: 选关屏上打开馈赠弹窗的入口区域名;gift_screen: 馈赠弹窗
    画面名;tab_areas: 弹窗两个页签的区域名,左页签在前;tab2_evidence: 切到右页签的到达证据
    (画面名, 区域名);tab_alert_areas: 两个页签的红叹号角标区域名(与 tab_areas 同序),
    None = 该玩法无此角标,无可领即收口不翻页。
    """

    select_screen: str
    select_anchors: tuple[str, str]
    entry_area: str
    gift_screen: str
    tab_areas: tuple[str, str]
    tab2_evidence: tuple[str, str]
    tab_alert_areas: tuple[str, str] | None = None


_MODE_CONFIGS: dict[str, ClaimModeConfig] = {
    'apocalyptic_shadow': ClaimModeConfig(
        select_screen='末日幻影-选关',
        select_anchors=('标题-末日幻影行', '难度-01'),
        entry_area='入口-祭礼奖励',
        gift_screen='末日幻影-祭礼奖励',
        tab_areas=('tab-永劫祭礼', 'tab-终局祭礼'),
        tab2_evidence=('末日幻影-祭礼奖励', '列表-终局难度行'),
    ),
    'forgotten_hall': ClaimModeConfig(
        select_screen='逐光捡金',
        select_anchors=('FH_TITLE', '标题-混沌回忆行'),
        entry_area='按钮-星芒礼包',
        gift_screen='忘却之庭-星芒礼包',
        tab_areas=('tab-印记馈赠', 'tab-回忆馈赠'),
        tab2_evidence=('忘却之庭-星芒礼包', 'tab-回忆馈赠-选中'),
    ),
    'pure_fiction': ClaimModeConfig(
        select_screen='虚构叙事-选关',
        select_anchors=('标题-虚构叙事行', '入口-奇珍琳琅'),
        entry_area='入口-故事馈赠',
        gift_screen='虚构叙事-故事馈赠',
        tab_areas=('tab-故事馈赠', 'tab-虚言馈赠'),
        tab2_evidence=('虚构叙事-故事馈赠', 'tab-虚言馈赠-选中'),
    ),
    'anomaly_arbitration': ClaimModeConfig(
        select_screen='异相仲裁-选关',
        select_anchors=('标题-异相仲裁行', '按钮-战绩回顾'),
        entry_area='入口-天秤馈赠',
        gift_screen='异相仲裁-天秤馈赠',
        tab_areas=('tab-天秤馈赠', 'tab-衡镜馈赠'),
        tab2_evidence=('异相仲裁-天秤馈赠', 'tab-衡镜馈赠-选中'),
        tab_alert_areas=('角标-红叹号-天秤馈赠', '角标-红叹号-衡镜馈赠'),
    ),
}

#: 「领取」点击预算(整个 op 共享):一键全领语义下两页签各只需 1 次点击,
#: 上限 6 仅防「领取按钮反复出现但获得物品页一直不出现」的异常重试死循环。
_CLAIM_CLICK_LIMIT: int = 6

#: 带到达验证的点击连点上限(防 round_wait 清零节点重试计数导致死循环)。
_WAIT_CLICK_LIMIT: int = 6

#: 单页签向下翻页次数上限:红叹号在而「领取」一直读不到时到此即失败,不无限翻。
_SCROLL_LIMIT: int = 4

#: 向下翻页拖拽行程标定(2026-12-09 实机):(1430,790)→(1430,540) 拖 1 秒,列表走约 250 像素。
_SCROLL_PAGE_START_Y: int = 790
_SCROLL_PAGE_END_Y: int = 540
_SCROLL_PAGE_DURATION: float = 1.0

#: 翻页后回顶:短时长大行程拖拽(终点在前=手指下滑,列表回卷露出顶部),固定两次,
#: 已在顶部时多余拖拽被回弹吞掉,无害。
_BACK_TOP_DRAGS: int = 2
_BACK_TOP_START_Y: int = 350
_BACK_TOP_END_Y: int = 850
_BACK_TOP_DURATION: float = 0.3


def _tab_label(tab_area: str) -> str:
    """页签区域名 → 页签的文字标签(去掉前缀 tab- 和后缀 -选中)。"""
    return tab_area.removeprefix('tab-').removesuffix('-选中')


class TlRewardClaimOp(SrOperation):
    """领取逐光捡金某个玩法的期次累计奖励(馈赠弹窗两个页签各领一次)。
    起点:该玩法的选关屏,或馈赠弹窗已经打开;终点:选关屏(奖励已领,或本来就没有可领的)。
    不在选关屏也不在弹窗时显式失败,不自行导航。

    :param ctx: 上下文
    :param mode: 玩法,取 'apocalyptic_shadow'(末日幻影,默认) / 'forgotten_hall'(忘却之庭) /
        'pure_fiction'(虚构叙事) / 'anomaly_arbitration'(异相仲裁)
    """

    def __init__(self, ctx: SrContext, mode: str = 'apocalyptic_shadow'):
        if mode not in _MODE_CONFIGS:
            raise ValueError(
                f"未知的玩法 mode: {mode!r}(可用: {' / '.join(_MODE_CONFIGS)})")
        SrOperation.__init__(self, ctx, op_name='逐光捡金 领取奖励')
        self._mode: str = mode
        self._cfg: ClaimModeConfig = _MODE_CONFIGS[mode]
        self._claim_clicks: int = 0  #: 「领取」成功点击计数(预算守卫,见 _CLAIM_CLICK_LIMIT)
        self._entry_clicks: int = 0
        self._tab2_clicks: int = 0
        self._close_obtained_clicks: int = 0
        self._exit_clicks: int = 0
        self._scrolled: int = 0  #: 当前页签已向下翻页次数(预算守卫,见 _SCROLL_LIMIT)

    @operation_node(name='进入馈赠弹窗', is_start_node=True, node_max_retry_times=6)
    def _enter_gift(self) -> OperationRoundResult:
        """入口分派:已在弹窗直接接续 / 在选关屏点奖励入口并等左页签出现。"""
        screen = self.last_screenshot
        cfg = self._cfg
        if (self.round_by_find_area(screen, cfg.gift_screen, cfg.tab_areas[0]).is_success
                or self.round_by_find_area(screen, cfg.gift_screen, cfg.tab_areas[1]).is_success):
            return self.round_success('已在馈赠弹窗', wait=1)
        anchor1, anchor2 = cfg.select_anchors
        if not (self.round_by_find_area(screen, cfg.select_screen, anchor1).is_success
                and self.round_by_find_area(screen, cfg.select_screen, anchor2).is_success):
            return self.round_fail(
                f'不在 {self._mode} 的选关屏,也不在它的馈赠弹窗(前置:先到该玩法的选关屏)')
        if self._entry_clicks >= _WAIT_CLICK_LIMIT:
            return self.round_fail(
                f'点了 {_WAIT_CLICK_LIMIT} 次 {cfg.entry_area}，{cfg.gift_screen} 弹窗未打开')
        result = self.round_by_find_and_click_area(
            screen, cfg.select_screen, cfg.entry_area,
            pre_delay=0.5, success_wait=0, retry_wait=1.5,
        )
        if result.is_success:
            self._entry_clicks += 1
            return self.round_wait(f'已点 {cfg.entry_area}({self._entry_clicks})', wait=1.5)
        return result

    @node_from(from_name='进入馈赠弹窗')
    @operation_node(name='领取第一页签', node_max_retry_times=16)
    def _claim_tab1(self) -> OperationRoundResult:
        """左页签(弹窗默认页签)领取循环:关获得物品页 → 点领取 → 无可领推进。"""
        return self._claim_round(0)

    @node_from(from_name='领取第一页签')
    @operation_node(name='切换第二页签', node_max_retry_times=6)
    def _switch_tab2(self) -> OperationRoundResult:
        """切到右页签,转移验证 = 配置里的到达证据。
        末日幻影用列表里的「难度」行当证据(两页签文字同屏恒在,OCR 分不出选中态);
        其余玩法用右页签的选中态(只认近白色像素)。"""
        screen = self.last_screenshot
        evidence_screen, evidence_area = self._cfg.tab2_evidence
        if self.round_by_find_area(screen, evidence_screen, evidence_area).is_success:
            self._scrolled = 0  # 翻页预算按页签清零
            return self.round_success('已在右页签', wait=1)
        if self._tab2_clicks >= _WAIT_CLICK_LIMIT:
            return self.round_fail(
                f'点了 {_WAIT_CLICK_LIMIT} 次 {self._cfg.tab_areas[1]}，'
                f'到达证据 {evidence_area} 未出现')
        result = self.round_by_find_and_click_area(
            screen, self._cfg.gift_screen, self._cfg.tab_areas[1],
            pre_delay=0.5, success_wait=0, retry_wait=1,
        )
        if result.is_success:
            self._tab2_clicks += 1
            return self.round_wait(
                f'已点 {self._cfg.tab_areas[1]}({self._tab2_clicks})', wait=1)
        return result

    @node_from(from_name='切换第二页签')
    @operation_node(name='领取第二页签', node_max_retry_times=16)
    def _claim_tab2(self) -> OperationRoundResult:
        """右页签领取循环,逻辑同左页签(列表内容不同,领取/关闭交互一致)。"""
        return self._claim_round(1)

    @node_from(from_name='领取第二页签')
    @operation_node(name='关闭返回选关', node_max_retry_times=6)
    def _exit_back(self) -> OperationRoundResult:
        """点关闭X 回选关屏,先验选关双锚再点(点了 ≠ 关了)。"""
        screen = self.last_screenshot
        cfg = self._cfg
        anchor1, anchor2 = cfg.select_anchors
        if (self.round_by_find_area(screen, cfg.select_screen, anchor1).is_success
                and self.round_by_find_area(screen, cfg.select_screen, anchor2).is_success):
            return self.round_success('已返回选关屏', wait=1)
        if self._exit_clicks >= _WAIT_CLICK_LIMIT:
            return self.round_fail(
                f'点了 {_WAIT_CLICK_LIMIT} 次按钮-关闭X，选关屏 {cfg.select_screen} 未返回')
        result = self.round_by_find_and_click_area(
            screen, cfg.gift_screen, '按钮-关闭X',
            pre_delay=0.5, success_wait=0, retry_wait=1.5,
        )
        if result.is_success:
            self._exit_clicks += 1
            return self.round_wait(f'已点按钮-关闭X({self._exit_clicks})', wait=1.5)
        return result

    def _claim_round(self, tab_idx: int) -> OperationRoundResult:
        """单页签领取循环的一轮:覆盖页 → 领取 → 无可领收口。
        三分支是同一弹窗的三种状态(获得物品覆盖页/可领列表/无可领),不是三个画面;
        每轮只推进一小步,由 round_wait 重入收敛。"""
        tab_label = _tab_label(self._cfg.tab_areas[tab_idx])
        screen = self.last_screenshot
        gift_screen = self._cfg.gift_screen
        # 获得物品覆盖页判定必须在「领取」之前:覆盖页盖住列表,若 OCR 仍从
        # 暗化背景误读出「领取」,先关覆盖页再领取,避免点在覆盖页上
        if self.round_by_find_area(screen, gift_screen, '按钮-点击空白处关闭').is_success:
            if self._close_obtained_clicks >= _WAIT_CLICK_LIMIT:
                return self.round_fail(
                    f'点了 {_WAIT_CLICK_LIMIT} 次按钮-点击空白处关闭，获得物品页未消失')
            result = self.round_by_find_and_click_area(
                screen, gift_screen, '按钮-点击空白处关闭',
                pre_delay=0.5, success_wait=0, retry_wait=1,
            )
            if result.is_success:
                self._close_obtained_clicks += 1
                return self.round_wait(
                    f'{tab_label} 关闭获得物品页({self._close_obtained_clicks})', wait=1)
            return result
        self._close_obtained_clicks = 0
        # 领取按钮 y 位置随可领行漂移(列表自动定位到第一个可领行),
        # OCR 在按钮列 rect 内找「领取」并点命中位置,不锁单行坐标
        claim_area = self.ctx.screen_loader.get_area(gift_screen, '按钮-领取')
        result = self.round_by_ocr_and_click(
            screen, '领取', area=claim_area, lcs_percent=0.7,
            pre_delay=0.5, success_wait=2,
        )
        if result.is_success:
            self._claim_clicks += 1
            if self._claim_clicks > _CLAIM_CLICK_LIMIT:
                return self.round_fail(
                    f'领取点击超过预算 {_CLAIM_CLICK_LIMIT} 次(获得物品页未出现?)')
            # 一键全领:一次点击发放全部可领档;重入本节点处理获得物品页
            # 并复查是否有新可领(正常应无),不直接 success(点了 ≠ 领到了)
            return self.round_wait(f'{tab_label} 已点领取({self._claim_clicks})', wait=2)
        # ocr_and_click 的失败分两种,语义不同不可合并:「找不到 领取」 = 可见部分
        # 没有可领行,转无可领判定(可能要翻页);「点击 领取 失败」 = 找到了但
        # 点击没生效,重试
        if '找不到' in (result.status or ''):
            return self._handle_claim_not_visible(tab_idx, tab_label)
        return result

    def _handle_claim_not_visible(self, tab_idx: int, tab_label: str) -> OperationRoundResult:
        """可见部分没有「领取」的收口判定:有页签红叹号(本页签还有可领行,只是排在
        第一屏以下)则向下翻页再读,直到读到「领取」或翻页预算用尽;无红叹号 = 真无可领,
        翻过页时先回顶部再复核一遍(领完的新状态从头确认)才收口。
        未配置红叹号角标的玩法(奖励都在第一屏)直接收口,与无翻页逻辑时行为一致。"""
        cfg = self._cfg
        if cfg.tab_alert_areas is None:
            return self.round_success(f'{tab_label} 无可领项', wait=1)
        alert_area = cfg.tab_alert_areas[tab_idx]
        screen = self.last_screenshot
        if self.round_by_find_area(screen, cfg.gift_screen, alert_area).is_success:
            if self._scrolled >= _SCROLL_LIMIT:
                return self.round_fail(
                    f'{tab_label} 翻页 {_SCROLL_LIMIT} 次仍未读到「领取」(页签红叹号还在)')
            self._scroll_list(toward_top=False)
            self._scrolled += 1
            return self.round_wait(f'{tab_label} 页签有红叹号,已向下翻页({self._scrolled})', wait=1)
        if self._scrolled > 0:
            self._scroll_list(toward_top=True)
            self._scrolled = 0
            return self.round_wait(f'{tab_label} 翻回列表顶部复核', wait=1)
        return self.round_success(f'{tab_label} 无可领项', wait=1)

    def _scroll_list(self, toward_top: bool) -> None:
        """馈赠列表滚动拖拽(drag_to 参数序为 (end, start)):向下翻页 = 手指上滑,
        回顶 = 手指下滑。按下点锚在「按钮-领取」按钮列内(实机验证该列可拖)。"""
        claim_area = self.ctx.screen_loader.get_area(self._cfg.gift_screen, '按钮-领取')
        anchor_x = claim_area.rect.center.x
        if toward_top:
            for _ in range(_BACK_TOP_DRAGS):
                self.ctx.controller.drag_to(
                    Point(anchor_x, _BACK_TOP_END_Y),
                    Point(anchor_x, _BACK_TOP_START_Y),
                    duration=_BACK_TOP_DURATION)
        else:
            self.ctx.controller.drag_to(
                Point(anchor_x, _SCROLL_PAGE_END_Y),
                Point(anchor_x, _SCROLL_PAGE_START_Y),
                duration=_SCROLL_PAGE_DURATION)
