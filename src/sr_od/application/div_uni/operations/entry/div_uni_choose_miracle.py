from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniChooseMiracle(SrOperation):
    """在愿力满盈页选一张奇迹卡、点确认、关掉之后弹出的说明弹窗,往后走。
    起点:差分宇宙-愿力满盈;终点:差分宇宙-选择方程或差分宇宙-选择下一站
    (愿力满盈有两个出现时机:开局选完面具以后落到选择方程;
    对局里从站点出口走到,落到选择下一站)。
    落点不是这两页时本 op 失败,状态会写明。
    副作用:不可逆——奇迹选定就吃了。「重随」会换卡并消耗次数,本 op 永不点。

    :param slot: 奇迹卡序号,1-3(从左往右数);其它值构造时抛 ValueError。
    """

    STATUS_AT_EQUATION: ClassVar[str] = '停在选择方程'
    STATUS_AT_NEXT_STATION: ClassVar[str] = '停在选择下一站'

    MIRACLE_SLOT_LIST: ClassVar[list[int]] = [1, 2, 3]

    #: 选卡节点连等封顶(轮):点卡后「确认」变亮通常 1 秒内
    MAX_SELECT_WAITS: ClassVar[int] = 5
    #: 关说明弹窗的连点封顶(次):选择面具那边实测连弹 3 层,这里留余量
    MAX_POPUP_CLICKS: ClassVar[int] = 6
    #: 连续这么多轮看不到关闭文字才算弹窗关完(防两层弹窗间的一帧空档)
    POPUP_MISS_ROUNDS_TO_DONE: ClassVar[int] = 2
    #: 判定落点节点连等封顶(轮):加载留余量
    MAX_LANDING_WAITS: ClassVar[int] = 10

    def __init__(self, ctx: SrContext, slot: int):
        """
        :param ctx: 上下文
        :param slot: 奇迹卡序号,1-3
        """
        if slot not in DivUniChooseMiracle.MIRACLE_SLOT_LIST:
            raise ValueError(f'slot 只支持 1-3(奇迹卡从左往右数),收到 {slot}')
        SrOperation.__init__(self, ctx, op_name=f'选择差分宇宙奇迹 第{slot}张')
        self.slot: int = slot  # 奇迹卡序号,1-3,对应画面档 area「奇迹-{n}」
        self._select_waits: int = 0  # 选卡节点为等「确认」变亮的连等轮数
        self._popup_clicks: int = 0  # 关说明弹窗已连点空白的次数
        self._popup_miss_rounds: int = 0  # 关说明弹窗连续未见关闭文字的轮数
        self._landing_waits: int = 0  # 判定落点节点的连等轮数

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=['差分宇宙-愿力满盈'])
        if screen_name != '差分宇宙-愿力满盈':
            return self.round_fail(status='起点不对,需在差分宇宙-愿力满盈页')
        return self.round_success()

    @node_from(from_name='起点判定')
    @operation_node(name='选择奇迹', node_max_retry_times=5)
    def choose_miracle(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 选中验证靠颜色筛的「按钮-确认-可点」(画面档按颜色建,只认亮态);
        # 连等封顶:until 等待不计重试预算,锚一直等不到会无限点
        self._select_waits += 1
        if self._select_waits > DivUniChooseMiracle.MAX_SELECT_WAITS:
            return self.round_fail(
                status=f'点奇迹卡后「确认」未变亮,连续等待 {self._select_waits} 轮')
        result = self.round_by_find_and_click_area(
            screen, '差分宇宙-愿力满盈', f'奇迹-{self.slot}',
            until_find_all=[('差分宇宙-愿力满盈', '按钮-确认-可点')],
            pre_delay=0.3, success_wait=1.5, retry_wait=1)
        if result.is_success:
            self._select_waits = 0
        return result

    @node_from(from_name='选择奇迹')
    @operation_node(name='确认奇迹')
    def confirm_miracle(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 点完就交给「关说明弹窗」节点,不带 until(设计书);success_wait 给足
        # 弹窗出现的动画时间,避免弹窗循环误判「没有弹窗」
        return self.round_by_find_and_click_area(
            screen, '差分宇宙-愿力满盈', '按钮-确认',
            pre_delay=0.3, success_wait=3, retry_wait=1)

    @node_from(from_name='确认奇迹')
    @operation_node(name='关说明弹窗', node_max_retry_times=10)
    def close_notice_popup(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 弹窗盖着底下的页面时底页认不出,关闭文字是唯一锚;弹窗单独建了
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
            if self._popup_clicks > DivUniChooseMiracle.MAX_POPUP_CLICKS:
                return self.round_fail(
                    status=f'说明弹窗关不完,已连点 {self._popup_clicks - 1} 次空白')
            return self.round_wait(status='已点空白关闭一层说明弹窗', wait=0.5)
        # 本轮没看到弹窗
        self._popup_miss_rounds += 1
        if self._popup_miss_rounds >= DivUniChooseMiracle.POPUP_MISS_ROUNDS_TO_DONE:
            return self.round_success(status='说明弹窗已关完')
        return self.round_wait(status='未见说明弹窗,再确认一轮', wait=0.5)

    @node_from(from_name='关说明弹窗')
    @operation_node(name='判定落点', node_max_retry_times=10)
    def check_landing(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 愿力满盈有两个出现时机,落点随之不同:开局选完面具 → 选择方程;
        # 对局里从站点出口走到 → 选择下一站。两页任一到即成功
        if self.round_by_find_area(screen, '差分宇宙-选择方程', '标题-选择方程').is_success:
            return self.round_success(status=DivUniChooseMiracle.STATUS_AT_EQUATION)
        if self.round_by_find_area(
                screen, '差分宇宙-选择下一站', '标题-选择下一站').is_success:
            return self.round_success(status=DivUniChooseMiracle.STATUS_AT_NEXT_STATION)
        self._landing_waits += 1
        if self._landing_waits >= DivUniChooseMiracle.MAX_LANDING_WAITS:
            return self.round_fail(
                status=f'关完弹窗后选择方程/选择下一站两页都未出现,连续等待 {self._landing_waits} 轮')
        return self.round_retry(status='落点加载中', wait=1.5)
