from typing import ClassVar

from cv2.typing import MatLike

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.obs.recognizers.div_uni_choose_common import (
    read_equation_cards,
)
from sr_od.application.div_uni.operations.run.div_uni_notice_popup import (
    NoticePopupState,
    close_notice_popup,
)
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    EQUATION_SCREEN,
    is_embed_options_page,
    is_event_dialog_page,
    is_event_options_page,
)
from sr_od.application.div_uni.operations.run.div_uni_strategy import (
    DivUniStrategy,
    cards_log_text,
    pick_equation,
    unknown_priority_names,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniChooseEquation(SrOperation):
    """在选择方程页选一张方程、点确认、关掉之后弹出的说明弹窗,按选完后的
    落点收尾。这页在两处出现:开局选完面具以后(选完进对局探索);打完位面
    首领以后(连出两页,第 1 页三星方程、第 2 页一星方程,选完接「选择祝福」)。
    三种终点,各对应一句状态文字:
    - 落点是对局探索 → 成功「已进对局探索」(开局的用法);
    - 又弹出一页选择方程 → 自动接着选,状态「又出一页选择方程」(中间状态,
      连出页数封顶 MAX_CONSECUTIVE_PAGES,超过失败并写明连续了几页);
    - 落点是选择祝福 → 成功「停在选择祝福页」:单独调用时接着调
      DivUniChooseBless 选一页祝福——它一次只选一页、选完就返回,不管之后
      去哪;连着的下一页、说明弹窗、奇物页由调用方认出画面后接着处理。
    差分宇宙事件里调用时(back_to_event=True),选完落回事件对话页、事件
    对话选项页或事件选项页也算成功收场,状态「方程选完、已回事件页」;
    默认(False)时终点仍是上面对局探索/下一页方程/选择祝福三种。
    选哪张:传了 equation_slot 就只选那一张(连出多页每页同序号);不传按
    当前生效的差分宇宙策略配置(ctx.div_uni_strategy_config,用时现查配置
    目录)里的「方程优先级」名单挑——读本页各卡名、对差分宇宙方程数据表,
    名单里的按名单先后排前面(名单写方程全名,和数据表 name 一致),名单里
    没有的(含卡名读不出、没对上数据表的)排在后面取左起第一张,不比星级
    (实机同页里星级一样);连出多页时每页各读各排。配置拿不到(目录里一份
    配置都没有)或名单是空的,选左起第 1 张;一张卡的卡名都读不出时按名单
    挑不起来,退回左起第 1 张并记日志;名单里有数据表对不上的名字记一条
    警告、那些条目不生效(一次运行每种名单最多记一条)。
    副作用:不可逆——方程选定即生效。
    「确认」按钮有灰、亮两态,亮态未建档,不做选中验证:点完方程卡直接点确认。

    :param equation_slot: 方程卡序号,1-3(从左往右数);不传(None)按
        「方程优先级」名单挑。
    :param back_to_event: 在差分宇宙事件里调用时置 True:选完落回事件对话页/
        事件对话选项页/事件选项页也算成功收场。默认 False。
    """

    EQUATION_SLOT_LIST: ClassVar[list[int]] = [1, 2, 3]

    STATUS_IN_EXPLORE: ClassVar[str] = '已进对局探索'
    STATUS_NEXT_PAGE: ClassVar[str] = '又出一页选择方程'
    STATUS_AT_BLESS: ClassVar[str] = '停在选择祝福页'
    #: 成功收场状态(back_to_event=True):方程选完、已回事件页
    STATUS_BACK_EVENT: ClassVar[str] = '方程选完、已回事件页'

    #: 关说明弹窗的连点封顶(次):选择面具那边实测连弹 3 层,这里留余量
    MAX_POPUP_CLICKS: ClassVar[int] = 6
    #: 连续这么多轮看不到关闭文字才算弹窗关完(防两层弹窗间的一帧空档)
    POPUP_MISS_ROUNDS_TO_DONE: ClassVar[int] = 2
    #: 判断去向节点重试预算内每轮等待;3D 场景加载 + 线上「位面」识别时好时坏,给足
    LANDING_RETRY_WAIT: ClassVar[float] = 2
    #: 连续处理的方程页数封顶:首领战实测连出 2 页,留余量防「确认」点了没生效来回空转
    MAX_CONSECUTIVE_PAGES: ClassVar[int] = 4

    def __init__(self, ctx: SrContext, equation_slot: int | None = None,
                 back_to_event: bool = False):
        """
        :param ctx: 上下文
        :param equation_slot: 方程卡序号,1-3;不传按「方程优先级」名单挑
        :param back_to_event: 事件里调用时置 True,落回事件页也算成功
        """
        if equation_slot is not None and equation_slot not in \
                DivUniChooseEquation.EQUATION_SLOT_LIST:
            raise ValueError(
                f'equation_slot 只支持 1-3(方程卡从左往右数)或不传'
                f'(按优先级名单挑),收到 {equation_slot}')
        if equation_slot is not None:
            op_name = f'选择差分宇宙方程 第{equation_slot}张'
        else:
            op_name = '选择差分宇宙方程 按优先级'
        SrOperation.__init__(self, ctx, op_name=op_name)
        self.equation_slot: int | None = equation_slot  # 方程卡序号,1-3,对应画面档 area「方程-{n}」;None=按名单挑
        self.back_to_event: bool = back_to_event  # 事件里调用时落回事件页也算成功
        self._popup_state: NoticePopupState = NoticePopupState(
            max_clicks=DivUniChooseEquation.MAX_POPUP_CLICKS,
            miss_rounds_to_done=DivUniChooseEquation.POPUP_MISS_ROUNDS_TO_DONE)
        # 已选的方程页数:起点页在起点判定计 1,每多出一页加 1
        self._pages_chosen: int = 0
        # 已记过「名单对不上数据表」警告的名单种类(一次运行每种名单最多一条)
        self._warned_priority_kinds: set[str] = set()

    def _current_strategy(self) -> DivUniStrategy | None:
        """当前生效的策略数据(纯数据);配置拿不到(目录里一份配置都没有)
        返回 None,选左起第 1 张。一次挑卡只读一次(属性现查配置目录)。"""
        config = self.ctx.div_uni_strategy_config
        return None if config is None else config.to_strategy()

    def _warn_unknown_priority_names(self, kind: str, priority: list[str],
                                     table_names: list[str]) -> None:
        """优先级名单里的名字在数据表里对不上时记一条警告(对不上的条目
        挑卡时不生效);一种名单一次运行最多记一条。"""
        if not priority or kind in self._warned_priority_kinds:
            return
        unknown = unknown_priority_names(priority, table_names)
        if unknown:
            self._warned_priority_kinds.add(kind)
            log.warning('%s %s里有数据表对不上的名字,这些条目挑卡不生效:%s',
                        self.display_name, kind, '、'.join(unknown))

    def _pick_slot_by_priority(self) -> int:
        """按「方程优先级」名单挑本页方程卡的序号,连出多页时每页各排一次。

        名单里的按名单先后挑;名单里没有的(卡名读不出、没对上数据表的)
        排后面取左起第一张;策略配置拿不到、名单是空的,或一张卡的卡名都
        读不出(按名单挑不起来),退回左起第 1 张并记日志。
        """
        strategy = self._current_strategy()
        priority = [] if strategy is None else strategy.equation_priority
        if not priority:
            return 1
        self._warn_unknown_priority_names(
            '方程优先级', priority,
            [entry['name'] for entry in self.ctx.div_uni_service.equations])
        reads = read_equation_cards(self.ctx, self.last_screenshot)
        if reads is None or all(read.name is None for read in reads):
            log.warning('%s 本页方程卡的卡名一张都读不出,按优先级挑不起来,'
                        '选左起第 1 张', self.display_name)
            return 1
        chosen = pick_equation(reads, strategy)
        log.info('%s 本页读到 %d 张卡:%s,按优先级挑第 %d 张', self.display_name,
                 len(reads), cards_log_text(reads), chosen.slot)
        return chosen.slot

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=[EQUATION_SCREEN])
        if screen_name != EQUATION_SCREEN:
            return self.round_fail(status='起点不对,需在差分宇宙-选择方程页')
        self._pages_chosen = 1
        return self.round_success()

    @node_from(from_name='起点判定')
    @node_from(from_name='判断去向', status=STATUS_NEXT_PAGE)
    @operation_node(name='选择方程')
    def choose_equation(self) -> OperationRoundResult:
        slot = self.equation_slot
        if slot is None:
            slot = self._pick_slot_by_priority()
        # 方程卡是纯定位区,点击留在本屏;「确认」的选中态(灰变亮)未建档,
        # 不做选中验证,点完卡直接进确认节点
        return self.round_by_click_area(
            EQUATION_SCREEN, f'方程-{slot}',
            pre_delay=0.3, success_wait=0.5, retry_wait=0)

    @node_from(from_name='选择方程')
    @operation_node(name='确认方程')
    def confirm_equation(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 点完就交给「关说明弹窗」节点,不带 until;success_wait 给足
        # 3D 场景加载 + 弹窗出现的动画时间,避免弹窗循环误判「没有弹窗」
        return self.round_by_find_and_click_area(
            screen, EQUATION_SCREEN, '按钮-确认',
            pre_delay=0.3, success_wait=5, retry_wait=1)

    @node_from(from_name='确认方程')
    @operation_node(name='关说明弹窗', node_max_retry_times=10)
    def close_notice(self) -> OperationRoundResult:
        screen = self.last_screenshot
        return close_notice_popup(self, screen, self._popup_state)

    @node_from(from_name='关说明弹窗')
    @operation_node(name='判断去向', node_max_retry_times=15)
    def check_landing(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 终点验证只用「楼层类型」,不拿「大世界-普通」当证据
        # (对局探索画面上大世界的标志也在)
        if self.round_by_find_area(screen, '差分宇宙-探索', '楼层类型').is_success:
            return self.round_success(status=DivUniChooseEquation.STATUS_IN_EXPLORE)
        # 打完首领后不回探索:又是选择方程(首领后连出两页)或落在选择祝福
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=[EQUATION_SCREEN, '差分宇宙-选择祝福'])
        if screen_name == EQUATION_SCREEN:
            self._pages_chosen += 1
            if self._pages_chosen > DivUniChooseEquation.MAX_CONSECUTIVE_PAGES:
                return self.round_fail(status=(
                    f'连续出现 {self._pages_chosen} 页选择方程,'
                    f'超过封顶 {DivUniChooseEquation.MAX_CONSECUTIVE_PAGES} 页'))
            self._popup_state.reset()
            return self.round_success(status=DivUniChooseEquation.STATUS_NEXT_PAGE)
        if screen_name == '差分宇宙-选择祝福':
            return self.round_success(status=DivUniChooseEquation.STATUS_AT_BLESS)
        # 事件里调用时,选完落回的是事件页:在最后的重试之前多认一次
        # (back_to_event 默认 False,这条不执行,判断顺序不变)
        if self.back_to_event and self._is_event_page(screen):
            return self.round_success(status=DivUniChooseEquation.STATUS_BACK_EVENT)
        # 3D 场景加载期三种落点都认不出:走节点重试预算,预算用完即失败
        return self.round_retry(
            status='画面未定,对局探索/下一页方程/选择祝福均未出现',
            wait=DivUniChooseEquation.LANDING_RETRY_WAIT)

    def _is_event_page(self, screen: MatLike) -> bool:
        """事件页:事件选项页(两个标志都在)、事件对话选项页(选项行的
        箭头图标在)或事件对话页(「选择」按钮或继续箭头)。"""
        return (is_event_options_page(self.ctx, screen)
                or is_embed_options_page(self.ctx, screen)
                or is_event_dialog_page(self.ctx, screen))
