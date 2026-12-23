from typing import ClassVar

from cv2.typing import MatLike

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils import str_utils
from sr_od.application.div_uni.operations.run.div_uni_notice_popup import (
    AREA_CLOSE_TEXT,
    NOTICE_SCREENS,
    NoticePopupState,
    close_notice_popup,
)
from sr_od.application.div_uni.operations.run.div_uni_run_utils import read_area_text
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniChooseMask(SrOperation):
    """在欢愉假面页选一张开局面具、核对选中的是哪一行、点确定,把之后连着
    弹出的说明弹窗都关掉,停在选择方程页或愿力满盈页——两种都是正常结束,
    按开的面具而定:停在哪页由本 op 运行结果 status 区分(停在愿力满盈 /
    停在选择方程),调用方看状态决定下一步调 DivUniChooseEquation 还是
    DivUniChooseMiracle。
    起点:差分宇宙-欢愉假面;终点:差分宇宙-选择方程 或 差分宇宙-愿力满盈。
    副作用:不可逆——确定面具即开局,本页没有关闭按钮、按 ESC 也不退出,
    失败时无法自行脱困,留在画面上由上层兜底。
    面具列表只支持可见区第 1-3 行,不支持滚动。
    每次开局面具页列出哪 3 张不固定,mask_slot 只按行位选、不依赖具体面具。
    点完确定后第一层说明弹窗可能 4 秒多才出来,有的面具开局会连弹 5 层;
    判定落点时会回看说明弹窗,晚出的层也能关掉。
    失败状态:点行后「确定」按钮一直不出现 / 核对选中连续多次没选中目标行 /
    说明弹窗关不完 / 弹窗反复弹、两页落点一直不出 / 关完弹窗后两页落点都不出现。

    :param mask_slot: 面具列表可见区第几行,1-3(从上往下数,随滚动内容变)。
    """

    STATUS_AT_WILL_POWER: ClassVar[str] = '停在愿力满盈'
    STATUS_AT_EQUATION: ClassVar[str] = '停在选择方程'
    #: 核对选中没选中目标行的出口状态,经精确边回「选择面具」再点
    STATUS_NOT_SELECTED: ClassVar[str] = '未选中目标行'
    #: 判定落点时发现说明弹窗又弹了的出口状态,经精确边回「关说明弹窗」
    STATUS_POPUP_AGAIN: ClassVar[str] = '落点页未出,发现说明弹窗'

    MASK_SLOT_LIST: ClassVar[list[int]] = [1, 2, 3]

    #: 选面具节点连等封顶(轮):点行后「确定」按钮出现通常 1 秒内
    MAX_SELECT_WAITS: ClassVar[int] = 5
    #: 核对选中回「选择面具」的封顶次数(次):每次回点后都会再核对一遍
    MAX_VERIFY_RETRIES: ClassVar[int] = 3
    #: 核对选中时行名与详情名的最低相似度:容错个别字的 OCR 误差,
    #: 又不会误命中同页其他面具名(任意两名公共字不超过 2)
    MASK_NAME_LCS_PERCENT: ClassVar[float] = 0.75
    #: 关说明弹窗的连点封顶(次):实机见过一层开局连弹 5 层,留余量
    MAX_POPUP_CLICKS: ClassVar[int] = 10
    #: 连续这么多轮看不到关闭文字才算弹窗关完(防两层弹窗间的一帧空档)
    POPUP_MISS_ROUNDS_TO_DONE: ClassVar[int] = 2
    #: 判定落点节点连等封顶(轮):两页加载通常 2 秒内
    MAX_LANDING_WAITS: ClassVar[int] = 10
    #: 判定落点发现说明弹窗又弹、回「关说明弹窗」的总次数封顶(次):回环每走
    #: 一遍会清零弹窗计数,总数在这里封顶;开局连弹最多见过 5 层
    MAX_POPUP_AGAIN: ClassVar[int] = 10

    def __init__(self, ctx: SrContext, mask_slot: int):
        """
        :param ctx: 上下文
        :param mask_slot: 面具列表可见区第几行,1-3
        """
        if mask_slot not in DivUniChooseMask.MASK_SLOT_LIST:
            raise ValueError(
                f'mask_slot 只支持 1-3(可见区行位),收到 {mask_slot};列表滚动未支持')
        SrOperation.__init__(self, ctx, op_name=f'选择差分宇宙面具 第{mask_slot}行')
        self.mask_slot: int = mask_slot  # 面具可见区行位,1-3,对应画面档 area「面具-{n}」
        self._select_waits: int = 0  # 选面具节点为等「确定」出现的连等轮数
        self._verify_retries: int = 0  # 核对选中节点判「未选中目标行」的累计次数
        self._popup_state: NoticePopupState = NoticePopupState(
            max_clicks=DivUniChooseMask.MAX_POPUP_CLICKS,
            miss_rounds_to_done=DivUniChooseMask.POPUP_MISS_ROUNDS_TO_DONE)
        self._landing_waits: int = 0  # 判定落点节点的连等轮数
        self._popup_again: int = 0  # 判定落点发现说明弹窗又弹、回弹窗循环的累计次数

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=['差分宇宙-欢愉假面'])
        if screen_name != '差分宇宙-欢愉假面':
            return self.round_fail(status='起点不对,需在差分宇宙-欢愉假面页')
        return self.round_success()

    @node_from(from_name='起点判定')
    @node_from(from_name='核对选中', status=STATUS_NOT_SELECTED)
    @operation_node(name='选择面具', node_max_retry_times=5)
    def choose_mask(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 面具行是纯定位区,点击留在本屏;「确定」出现只证明有选中,
        # 选中的是哪一行由「核对选中」节点按详情名比对。
        # 连等封顶:until 等待不计重试预算,锚一直等不到会无限点
        self._select_waits += 1
        if self._select_waits > DivUniChooseMask.MAX_SELECT_WAITS:
            return self.round_fail(
                status=f'点面具后「确定」按钮未出现,连续等待 {self._select_waits} 轮')
        result = self.round_by_find_and_click_area(
            screen, '差分宇宙-欢愉假面', f'面具-{self.mask_slot}',
            until_find_all=[('差分宇宙-欢愉假面', '按钮-确定')],
            pre_delay=0.3, success_wait=1, retry_wait=1)
        if result.is_success:
            self._select_waits = 0
        return result

    @node_from(from_name='选择面具')
    @operation_node(name='核对选中')
    def verify_selected(self) -> OperationRoundResult:
        screen = self.last_screenshot
        mask_name = read_area_text(self.ctx, screen, '差分宇宙-欢愉假面', '文本-面具名')
        if self._is_name_on_slot_row(mask_name, screen):
            return self.round_success(wait=0)
        self._verify_retries += 1
        if self._verify_retries > DivUniChooseMask.MAX_VERIFY_RETRIES:
            shown = mask_name if mask_name else '没读到'
            return self.round_fail(
                status=f'要第 {self.mask_slot} 行,右边显示的是「{shown}」')
        return self.round_success(status=DivUniChooseMask.STATUS_NOT_SELECTED, wait=1)

    def _is_name_on_slot_row(self, mask_name: str, screen: MatLike) -> bool:
        """详情区面具名是否出现在目标行的纵向范围内:选中行右滑后名字
        横向超出「面具-N」的右边界,只能比纵向;行名与详情名同名的只有
        选中的那一行。名字读不出视为没选中。"""
        if not mask_name:
            return False
        row_area = self.ctx.screen_loader.get_area(
            '差分宇宙-欢愉假面', f'面具-{self.mask_slot}')
        if row_area is None:
            raise ValueError(
                f'画面档缺少区域 (差分宇宙-欢愉假面, 面具-{self.mask_slot}),无法核对选中')
        ocr_result_list = self.ctx.ocr_service.get_ocr_result_list(
            screen, crop_first=False)
        for ocr_result in ocr_result_list:
            if not str_utils.find_by_lcs(
                    mask_name, ocr_result.data,
                    percent=DivUniChooseMask.MASK_NAME_LCS_PERCENT):
                continue
            center_y = ocr_result.y + ocr_result.h // 2
            if row_area.rect.y1 <= center_y <= row_area.rect.y2:
                return True
        return False

    @node_from(from_name='核对选中')
    @operation_node(name='确定面具')
    def confirm_mask(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 点完就交给「关说明弹窗」节点,不带 until;success_wait 给足
        # 第一层弹窗出现的动画时间,避免弹窗循环在弹窗出现前误判「没有弹窗」
        return self.round_by_find_and_click_area(
            screen, '差分宇宙-欢愉假面', '按钮-确定',
            pre_delay=0.3, success_wait=3, retry_wait=1)

    @node_from(from_name='确定面具')
    @node_from(from_name='判定落点', status=STATUS_POPUP_AGAIN)
    @operation_node(name='关说明弹窗', node_max_retry_times=10)
    def close_notice(self) -> OperationRoundResult:
        screen = self.last_screenshot
        return close_notice_popup(self, screen, self._popup_state)

    @node_from(from_name='关说明弹窗')
    @operation_node(name='判定落点', node_max_retry_times=10)
    def check_landing(self) -> OperationRoundResult:
        screen = self.last_screenshot
        if self.round_by_find_area(screen, '差分宇宙-愿力满盈', '标题-愿力满盈').is_success:
            return self.round_success(status=DivUniChooseMask.STATUS_AT_WILL_POWER)
        if self.round_by_find_area(screen, '差分宇宙-选择方程', '标题-选择方程').is_success:
            return self.round_success(status=DivUniChooseMask.STATUS_AT_EQUATION)
        # 两页都没有:先看说明弹窗是否晚出又盖上来了(第一层可 4 秒多才出),
        # 是就重进弹窗循环;重进前清计数,弹窗循环按新一轮从头算
        for screen_name in NOTICE_SCREENS:
            if self.round_by_find_area(screen, screen_name, AREA_CLOSE_TEXT).is_success:
                self._popup_again += 1
                if self._popup_again > DivUniChooseMask.MAX_POPUP_AGAIN:
                    return self.round_fail(
                        status=f'说明弹窗关了 {DivUniChooseMask.MAX_POPUP_AGAIN} 轮还在弹,'
                               f'落点页一直没出')
                self._landing_waits = 0
                self._popup_state.reset()
                return self.round_success(status=DivUniChooseMask.STATUS_POPUP_AGAIN, wait=1)
        # 真在加载中:走节点重试预算,封顶后失败
        self._landing_waits += 1
        if self._landing_waits >= DivUniChooseMask.MAX_LANDING_WAITS:
            return self.round_fail(
                status=f'关完弹窗后既不在愿力满盈页也不在选择方程页,连续等待 {self._landing_waits} 轮')
        return self.round_retry(status='落点加载中', wait=1.5)
