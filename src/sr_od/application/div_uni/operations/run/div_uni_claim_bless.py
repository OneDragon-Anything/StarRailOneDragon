from typing import ClassVar

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.operations.run.div_uni_choose_curio import (
    DivUniChooseCurio,
)
from sr_od.application.div_uni.operations.run.div_uni_notice_popup import (
    NoticePopupState,
    close_notice_popup,
)
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    BLESS_SCREEN,
    find_bless_cards,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniClaimBless(SrOperation):
    """把战后连续弹出的「选择祝福」各页选完:每页现找卡、选左起第 N 张、
    点确认,一直处理到回到对局探索画面;连续多页自动继续。
    卡的张数和排法会变(常见 3 张等宽;奇物「降维骰子」生效时一页只有 2 张、
    整组居中),点卡前按卡带亮色列投影现找每张卡的横向范围,不按固定卡位点;
    日志写出一页找到几张、各张位置。页上的卡少于 slot 时失败,状态写明
    「这一页只有 N 张卡」;一张都找不到时同样失败。
    确认祝福页以后,游戏可能弹出「点击空白处关闭」的说明弹窗(方程展开、
    获得祝福、站点卡升级这类),本 op 会逐个点空白关掉,直到回到对局探索。
    精英战的祝福领完以后,游戏还会弹「选择奇物」页,
    本 op 认出它就调 DivUniChooseCurio 选掉,然后结束。
    起点:差分宇宙-选择祝福;终点:差分宇宙-探索。
    副作用:祝福、奇物选定即生效,不可逆(不消耗资源)。
    初版不挑卡,按位置固定选第 N 张;选哪张的策略以后再做。
    耗时:一页约 5 秒,常见 4 页约 20 秒,出选择奇物再加约 5 秒——经 MCP 跑
    要用不等待结果的方式发起(block=false),再用 get_run_status 取结果;
    等结果的方式客户端 30 秒就超时。

    :param slot: 每页选现找出的卡片里左起第几张,取值 1~3;页上没这么多张时
        失败。其它值构造时抛 ValueError。
    :param curio_slot: 弹出「选择奇物」页时选左起第几张,1~3,原样交给
        DivUniChooseCurio;其它值构造时抛 ValueError。没弹这一页时用不到。
    """

    STATUS_SELECTED: ClassVar[str] = '已选卡'
    STATUS_CONFIRMED: ClassVar[str] = '已确认'
    STATUS_NEXT_PAGE: ClassVar[str] = '下一页'
    STATUS_POPUP: ClassVar[str] = '有说明弹窗'
    STATUS_POPUP_CLOSED: ClassVar[str] = '弹窗已关'
    STATUS_BACK_EXPLORE: ClassVar[str] = '已回对局探索'
    #: 成功收场状态:祝福领完、奇物选完、已回对局探索
    STATUS_BLESS_CURIO_DONE: ClassVar[str] = '祝福领完、奇物选完、已回对局探索'

    #: 最多处理的祝福页数:实测一场战斗最多 4 页,封顶防「确认」点了没生效来回空转
    MAX_PAGES: ClassVar[int] = 12
    #: 选卡节点连等封顶(轮):点卡后「确认」由灰变亮通常 1 秒内
    MAX_SELECT_WAITS: ClassVar[int] = 10
    #: 确认节点连等封顶(轮):点确认后换页动画通常 1~2 秒
    MAX_CONFIRM_WAITS: ClassVar[int] = 15
    #: 关说明弹窗连点封顶(次):实机见过连弹 3 层,留余量
    MAX_POPUP_CLOSES: ClassVar[int] = 10

    def __init__(self, ctx: SrContext, slot: int = 1, curio_slot: int = 1):
        """
        :param ctx: 上下文
        :param slot: 每页选左起第几张祝福卡,1~3
        :param curio_slot: 选择奇物页选左起第几张,1~3
        """
        if slot not in (1, 2, 3):
            raise ValueError(f'slot 只支持 1~3,收到 {slot}')
        if curio_slot not in (1, 2, 3):
            raise ValueError(f'curio_slot 只支持 1~3,收到 {curio_slot}')
        SrOperation.__init__(self, ctx, op_name='差分宇宙 选择祝福')
        self.slot: int = slot  # 每页选左起第几张卡(1 起)
        self.curio_slot: int = curio_slot  # 选择奇物页选左起第几张(1 起)
        # 以下计数器都在确认有进展时归零(下一页标题出现 / 回到对局探索)
        self._pages_done: int = 0  # 已确认完的祝福页数
        self._select_waits: int = 0  # 选卡节点为等「确认」变亮的连续轮数
        self._confirm_waits: int = 0  # 确认节点为等页面切换的连续轮数
        self._card_clicked: bool = False  # 本页已点过卡(此后只等「确认」变亮,不重复点)
        self._popup_state: NoticePopupState = NoticePopupState(
            max_clicks=DivUniClaimBless.MAX_POPUP_CLOSES)

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=[BLESS_SCREEN])
        if screen_name == BLESS_SCREEN:
            return self.round_success(status='在选择祝福')
        return self.round_fail(status='起点不对,应在选择祝福画面')

    @node_from(from_name='起点判定')
    @node_from(from_name='判断去向', status=STATUS_NEXT_PAGE)
    @operation_node(name='选卡', node_max_retry_times=10)
    def choose_card(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 「已选中再点卡」会不会取消选择没验过,所以先判亮色确认:
        # 这页已选过卡就不点,直接去确认
        if self.round_by_find_area(screen, BLESS_SCREEN, '按钮-确认-可点').is_success:
            self._select_waits = 0
            return self.round_success(status=DivUniClaimBless.STATUS_SELECTED)
        if self._card_clicked:
            # 已点过卡:只验证「确认」变亮,不重复点(再点已选中的卡会不会
            # 取消选中没验过,能不点就不点);连等封顶兜底
            self._select_waits += 1
            if self._select_waits > DivUniClaimBless.MAX_SELECT_WAITS:
                return self.round_fail(
                    status=f'点卡后「确认」未变亮,连续等待 {self._select_waits - 1} 轮')
            return self.round_wait(status='已点祝福卡,等「确认」变亮', wait=1)
        # 现找各张卡:卡的张数和排法都会变(3 张等宽 / 2 张居中),按卡带
        # 亮色列投影分段,段中心是点击位置
        cards = find_bless_cards(self.ctx, screen)
        log.info('%s 现找祝福卡:共 %d 张 %s', self.display_name, len(cards), cards)
        if len(cards) < self.slot:
            return self.round_fail(
                status=f'这一页只有 {len(cards)} 张卡,没有第 {self.slot} 张')
        card = cards[self.slot - 1]
        # 卡的点击位置是现找的,不在画面档里;点卡自己的中心
        self.ctx.controller.click(Point(card.click_x, card.click_y))
        self._card_clicked = True
        return self.round_wait(
            status=f'已点第 {self.slot} 张祝福卡({card})', wait=1.5)

    @node_from(from_name='选卡', status=STATUS_SELECTED)
    @operation_node(name='确认', node_max_retry_times=10)
    def confirm_page(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # until_not(亮确认消失)在换页动画期间恒不满足,round_wait 无界,连等封顶兜底
        self._confirm_waits += 1
        if self._confirm_waits > DivUniClaimBless.MAX_CONFIRM_WAITS:
            return self.round_fail(
                status=f'点确认后页面未切换,连续等待 {self._confirm_waits} 轮')
        result = self.round_by_find_and_click_area(
            screen, '差分宇宙-选择祝福', '按钮-确认',
            until_not_find_all=[('差分宇宙-选择祝福', '按钮-确认-可点')],
            pre_delay=0.3, success_wait=1, retry_wait=1)
        if result.is_success:
            self._confirm_waits = 0
            return self.round_success(status=DivUniClaimBless.STATUS_CONFIRMED)
        return result

    @node_from(from_name='判断去向', status=STATUS_POPUP)
    @operation_node(name='关说明弹窗', node_max_retry_times=10)
    def close_popup(self) -> OperationRoundResult:
        screen = self.last_screenshot
        return close_notice_popup(self, screen, self._popup_state,
                                  success_status=DivUniClaimBless.STATUS_POPUP_CLOSED)

    @node_from(from_name='确认', status=STATUS_CONFIRMED)
    @node_from(from_name='关说明弹窗', status=STATUS_POPUP_CLOSED)
    @operation_node(name='判断去向', node_max_retry_times=10)
    def check_where(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 说明弹窗最先判:弹窗可能盖在「选择祝福」页上,标题仍认得出;
        # 先判标题会带着弹窗去选卡,点击被弹窗挡住
        if self.round_by_find_area(
                screen, '差分宇宙-说明弹窗', '文本-点击空白处关闭').is_success:
            return self.round_success(status=DivUniClaimBless.STATUS_POPUP)
        # 精英战祝福领完弹「选择奇物」:交给子 op 选掉,
        # 它做完已回对局探索(它的终点即本 op 的终点)
        if self.round_by_find_area(
                screen, '差分宇宙-选择奇物', '标题-选择奇物').is_success:
            sub_op = DivUniChooseCurio(self.ctx, slot=self.curio_slot)
            op_result = sub_op.execute()
            if op_result.success:
                return self.round_success(
                    status=DivUniClaimBless.STATUS_BLESS_CURIO_DONE)
            return self.round_fail(status=op_result.status)
        # 对局探索的标志先于标题判:两张画面同帧都可能出现时,回探索是终态优先
        if self.round_by_find_area(screen, '差分宇宙-探索', '楼层类型').is_success:
            self._popup_state.reset()
            return self.round_success(status=DivUniClaimBless.STATUS_BACK_EXPLORE)
        if self.round_by_find_area(screen, BLESS_SCREEN, '标题-选择祝福').is_success:
            # 确认已生效(上一页吃掉了)= 有进展:连等计数归零,新页重新点卡
            self._select_waits = 0
            self._confirm_waits = 0
            self._popup_state.reset()
            self._card_clicked = False
            self._pages_done += 1
            if self._pages_done >= DivUniClaimBless.MAX_PAGES:
                return self.round_fail(
                    status=f'已连续处理 {self._pages_done} 页祝福仍未回对局探索')
            return self.round_success(status=DivUniClaimBless.STATUS_NEXT_PAGE)
        # 三种去向都没认出 = 换页动画中:走重试预算(节点上限兜底),非无界等待
        return self.round_retry(status='换页动画中,画面未定', wait=1)
