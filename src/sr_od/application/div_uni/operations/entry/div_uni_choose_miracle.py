from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.div_uni.operations.run.div_uni_notice_popup import (
    AREA_CLOSE_TEXT,
    NoticePopupState,
    close_notice_popup,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniChooseMiracle(SrOperation):
    """在愿力满盈页选一张奇迹卡、点确认、关掉之后弹出的说明弹窗,往后走。
    起点:差分宇宙-愿力满盈;中途可能先停在过路页「站点卡升级」(点空白
    关掉接着判);落点三选一,随愿力满盈的出现时机和奇迹内容:
    开局选完面具以后 → 差分宇宙-选择方程;对局里从站点出口走到 →
    差分宇宙-选择下一站;奇迹选到「指定 1 个区域」这类时会落到
    差分宇宙-选择站点卡(选卡页,由 DivUniReachNextStationPage 的 card_slot 接着选)。
    点「确认」后画面还停在愿力满盈页时,回到选卡重做(「确认」还亮就
    不重选卡、直接再点确认),重做封顶 2 次;连续 3 次点确认仍停在本页
    才失败,失败状态「连续 3 次点确认都还停在愿力满盈页」。
    落点不是这三页时本 op 失败,状态会写明。
    副作用:不可逆——奇迹选定就吃了。「重随」会换卡并消耗次数,本 op 永不点。

    :param slot: 奇迹卡序号,1-3(从左往右数);其它值构造时抛 ValueError。
    """

    STATUS_AT_EQUATION: ClassVar[str] = '停在选择方程'
    STATUS_AT_NEXT_STATION: ClassVar[str] = '停在选择下一站'
    STATUS_AT_CARD_PAGE: ClassVar[str] = '停在选择站点卡'
    #: 确认未生效的重做路由状态:「判定落点」发现还在愿力满盈页时交出,
    #: 只在本 op 内部接边(判定落点 → 选择奇迹)用
    STATUS_CONFIRM_RETRY: ClassVar[str] = '确认后仍在愿力满盈页,回选卡重做'

    MIRACLE_SLOT_LIST: ClassVar[list[int]] = [1, 2, 3]

    #: 落点前的过路页:选完奇迹可能先停在这页,点空白关掉再判落点
    CARD_UPGRADE_SCREEN: ClassVar[str] = '差分宇宙-站点卡升级'

    #: 选卡节点连等封顶(轮):点卡后「确认」变亮通常 1 秒内
    MAX_SELECT_WAITS: ClassVar[int] = 5
    #: 关说明弹窗的连点封顶(次):选择面具那边实测连弹 3 层,这里留余量
    MAX_POPUP_CLICKS: ClassVar[int] = 6
    #: 连续这么多轮看不到关闭文字才算弹窗关完(防两层弹窗间的一帧空档)
    POPUP_MISS_ROUNDS_TO_DONE: ClassVar[int] = 2
    #: 判定落点节点连等封顶(轮):加载留余量
    MAX_LANDING_WAITS: ClassVar[int] = 10
    #: 确认未生效的重做封顶(次):加上第一次,最多一共点 3 次确认
    MAX_CONFIRM_RETRIES: ClassVar[int] = 2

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
        self._popup_state: NoticePopupState = NoticePopupState(
            max_clicks=DivUniChooseMiracle.MAX_POPUP_CLICKS,
            miss_rounds_to_done=DivUniChooseMiracle.POPUP_MISS_ROUNDS_TO_DONE)
        self._landing_waits: int = 0  # 判定落点节点的连等轮数
        self._confirm_redo_count: int = 0  # 确认未生效、已回选卡重做的次数

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=['差分宇宙-愿力满盈'])
        if screen_name != '差分宇宙-愿力满盈':
            return self.round_fail(status='起点不对,需在差分宇宙-愿力满盈页')
        return self.round_success()

    @node_from(from_name='起点判定')
    @node_from(from_name='判定落点', status=STATUS_CONFIRM_RETRY)
    @operation_node(name='选择奇迹', node_max_retry_times=5)
    def choose_miracle(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 重做进来时「确认」还亮着 = 卡还选着:不再点卡(再点可能把选择
        # 取消),直接去确认
        if (self._confirm_redo_count > 0
                and self.round_by_find_area(
                    screen, '差分宇宙-愿力满盈', '按钮-确认-可点').is_success):
            return self.round_success()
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
        # 点完就交给「关说明弹窗」节点,不带 until;success_wait 给足
        # 弹窗出现的动画时间,避免弹窗循环误判「没有弹窗」
        return self.round_by_find_and_click_area(
            screen, '差分宇宙-愿力满盈', '按钮-确认',
            pre_delay=0.3, success_wait=3, retry_wait=1)

    @node_from(from_name='确认奇迹')
    @operation_node(name='关说明弹窗', node_max_retry_times=10)
    def close_notice(self) -> OperationRoundResult:
        screen = self.last_screenshot
        return close_notice_popup(self, screen, self._popup_state)

    @node_from(from_name='关说明弹窗')
    @operation_node(name='判定落点', node_max_retry_times=10)
    def check_landing(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 落点随出现时机和奇迹内容不同(见类说明):三页任一到即成功
        if self.round_by_find_area(screen, '差分宇宙-选择方程', '标题-选择方程').is_success:
            return self.round_success(status=DivUniChooseMiracle.STATUS_AT_EQUATION)
        if self.round_by_find_area(
                screen, '差分宇宙-选择下一站', '标题-选择下一站').is_success:
            return self.round_success(status=DivUniChooseMiracle.STATUS_AT_NEXT_STATION)
        if self.round_by_find_area(
                screen, '差分宇宙-选择站点卡', '标题-选择站点卡').is_success:
            return self.round_success(status=DivUniChooseMiracle.STATUS_AT_CARD_PAGE)
        # 「站点卡升级」是落点前的过路页:点空白关掉,接着再判落点;
        # 关页同样计入落点连等上限,点完没关掉下一轮再点
        if self.round_by_find_area(
                screen, DivUniChooseMiracle.CARD_UPGRADE_SCREEN,
                AREA_CLOSE_TEXT).is_success:
            self.round_by_find_and_click_area(
                screen, DivUniChooseMiracle.CARD_UPGRADE_SCREEN, AREA_CLOSE_TEXT,
                pre_delay=0.3, success_wait=0, retry_wait=1)
        # 确认没被游戏接受(或误点空白取消了选卡):画面还停在愿力满盈页,
        # 回到选卡重做,封顶见 MAX_CONFIRM_RETRIES
        if self.round_by_find_area(
                screen, '差分宇宙-愿力满盈', '标题-愿力满盈').is_success:
            self._confirm_redo_count += 1
            if self._confirm_redo_count > DivUniChooseMiracle.MAX_CONFIRM_RETRIES:
                return self.round_fail(
                    status=f'连续 {self._confirm_redo_count} 次点确认都还停在愿力满盈页')
            return self.round_success(
                status=DivUniChooseMiracle.STATUS_CONFIRM_RETRY)
        self._landing_waits += 1
        if self._landing_waits >= DivUniChooseMiracle.MAX_LANDING_WAITS:
            return self.round_fail(
                status=f'关完弹窗后落点页都未出现,连续等待 {self._landing_waits} 轮')
        return self.round_retry(status='落点加载中', wait=1.5)
