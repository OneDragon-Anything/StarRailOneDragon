from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniChooseMask(SrOperation):
    """在欢愉假面页选一张开局面具、点确定,把之后连着弹出的说明弹窗都关掉
    (实测会连弹几个,如「获得面具」→「获得站点卡」→「站点卡升级」),
    停在选择方程页或愿力满盈页——两种都是正常结束,按开的面具而定:
    停在哪页由本 op 运行结果 status 区分(停在愿力满盈 / 停在选择方程),
    调用方看状态决定下一步调 DivUniChooseEquation 还是 DivUniChooseMiracle。
    起点:差分宇宙-欢愉假面;终点:差分宇宙-选择方程 或 差分宇宙-愿力满盈。
    副作用:不可逆——确定面具即开局,本页没有关闭按钮、按 ESC 也不退出,
    失败时无法自行脱困,留在画面上由上层兜底。
    面具列表只支持可见区第 1-3 行,不支持滚动。

    :param mask_slot: 面具列表可见区第几行,1-3(从上往下数,随滚动内容变)。
    """

    STATUS_AT_WILL_POWER: ClassVar[str] = '停在愿力满盈'
    STATUS_AT_EQUATION: ClassVar[str] = '停在选择方程'

    MASK_SLOT_LIST: ClassVar[list[int]] = [1, 2, 3]

    #: 选面具节点连等封顶(轮):点行后「确定」按钮出现通常 1 秒内
    MAX_SELECT_WAITS: ClassVar[int] = 5
    #: 关说明弹窗的连点封顶(次):实机见过 3 层连弹,留余量
    MAX_POPUP_CLICKS: ClassVar[int] = 6
    #: 连续这么多轮看不到关闭文字才算弹窗关完(防两层弹窗间的一帧空档)
    POPUP_MISS_ROUNDS_TO_DONE: ClassVar[int] = 2
    #: 判定落点节点连等封顶(轮):两页加载通常 2 秒内
    MAX_LANDING_WAITS: ClassVar[int] = 10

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
        self._popup_clicks: int = 0  # 关说明弹窗已连点空白的次数
        self._popup_miss_rounds: int = 0  # 关说明弹窗连续未见关闭文字的轮数
        self._landing_waits: int = 0  # 判定落点节点的连等轮数

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=['差分宇宙-欢愉假面'])
        if screen_name != '差分宇宙-欢愉假面':
            return self.round_fail(status='起点不对,需在差分宇宙-欢愉假面页')
        return self.round_success()

    @node_from(from_name='起点判定')
    @operation_node(name='选择面具', node_max_retry_times=5)
    def choose_mask(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 面具行是纯定位区,点击留在本屏;选中验证靠已选子态的「确定」按钮出现
        # (未选子态只有不生效的「选择一张面具」,设计书)。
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
    @operation_node(name='确定面具')
    def confirm_mask(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 点完就交给「关说明弹窗」节点,不带 until(设计书);success_wait 给足
        # 第一层弹窗出现的动画时间,避免弹窗循环在弹窗出现前误判「没有弹窗」
        return self.round_by_find_and_click_area(
            screen, '差分宇宙-欢愉假面', '按钮-确定',
            pre_delay=0.3, success_wait=3, retry_wait=1)

    @node_from(from_name='确定面具')
    @operation_node(name='关说明弹窗', node_max_retry_times=10)
    def close_notice_popup(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 弹窗盖着底下的页面时底页认不出,关闭文字是唯一锚;单独建了
        # 「差分宇宙-说明弹窗」画面(只有关闭文字,没设标志,设计书)
        result = self.round_by_find_and_click_area(
            screen, '差分宇宙-说明弹窗', '文本-点击空白处关闭',
            pre_delay=0.3, success_wait=0.5, retry_wait=0.5)
        if result.is_fail:  # 区域未配置等真失败原样上抛
            return result
        if result.is_success:
            # 点空白关掉一层;两层弹窗间可能有一帧看不到文字,不能一轮没见就算完
            self._popup_miss_rounds = 0
            self._popup_clicks += 1
            if self._popup_clicks > DivUniChooseMask.MAX_POPUP_CLICKS:
                return self.round_fail(
                    status=f'说明弹窗关不完,已连点 {self._popup_clicks - 1} 次空白')
            return self.round_wait(status='已点空白关闭一层说明弹窗', wait=0.5)
        # 本轮没看到弹窗
        self._popup_miss_rounds += 1
        if self._popup_miss_rounds >= DivUniChooseMask.POPUP_MISS_ROUNDS_TO_DONE:
            return self.round_success(status='说明弹窗已关完')
        return self.round_wait(status='未见说明弹窗,再确认一轮', wait=0.5)

    @node_from(from_name='关说明弹窗')
    @operation_node(name='判定落点', node_max_retry_times=10)
    def check_landing(self) -> OperationRoundResult:
        screen = self.last_screenshot
        if self.round_by_find_area(screen, '差分宇宙-愿力满盈', '标题-愿力满盈').is_success:
            return self.round_success(status=DivUniChooseMask.STATUS_AT_WILL_POWER)
        if self.round_by_find_area(screen, '差分宇宙-选择方程', '标题-选择方程').is_success:
            return self.round_success(status=DivUniChooseMask.STATUS_AT_EQUATION)
        # 两页都找不到 = 加载中:走节点重试预算,封顶后失败
        self._landing_waits += 1
        if self._landing_waits >= DivUniChooseMask.MAX_LANDING_WAITS:
            return self.round_fail(
                status=f'关完弹窗后既不在愿力满盈页也不在选择方程页,连续等待 {self._landing_waits} 轮')
        return self.round_retry(status='落点加载中', wait=1.5)
