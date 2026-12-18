from typing import ClassVar

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.operations.entry.div_uni_choose_equation import (
    DivUniChooseEquation,
)
from sr_od.application.div_uni.operations.run.div_uni_choose_bless import (
    DivUniChooseBless,
)
from sr_od.application.div_uni.operations.run.div_uni_choose_curio import (
    DivUniChooseCurio,
)
from sr_od.application.div_uni.operations.run.div_uni_enter_fight import (
    DivUniEnterFight,
)
from sr_od.application.div_uni.operations.run.div_uni_notice_popup import (
    NoticePopupState,
    close_notice_popup,
    find_notice_screen,
)
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    AREA_CONFIRM_BTN,
    AREA_DIALOG_ARROW_MARK,
    AREA_DIALOG_CHOICE_BTN,
    AREA_OPTION_COLUMN,
    AREA_OPTIONS_MARK_BLESS,
    AREA_STAR_MARK,
    DIALOG_SCREEN,
    EXPLORE_SCREEN,
    OPTIONS_SCREEN,
    find_event_options,
    find_text_center,
    is_event_options_page,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation

#: 战斗失败页(它的「点击空白区域继续」与说明弹窗的关闭文字在同一位置,
#: 判断去向要先认它)
BATTLE_FAIL_SCREEN: str = '大世界-战斗失败'
AREA_BATTLE_FAIL_TITLE: str = '标题-战斗失败'
AREA_BATTLE_FAIL_CONTINUE: str = '点击空白区域继续'
#: 战斗页与它行动标识
BATTLE_SCREEN: str = '差分宇宙-战斗'
AREA_ENEMY_TURN: str = '标识-敌方行动中'
AREA_MY_TURN: str = '标识-我方行动中'
#: 对局探索与它的标志
AREA_FLOOR_TYPE: str = '楼层类型'
#: 事件选项的三个后续选择页(判断去向按 奇物 → 祝福 → 方程 认)
CURIO_SCREEN: str = '差分宇宙-选择奇物'
AREA_CURIO_TITLE: str = '标题-选择奇物'
BLESS_SCREEN: str = '差分宇宙-选择祝福'
AREA_BLESS_TITLE: str = '标题-选择祝福'
EQUATION_SCREEN: str = '差分宇宙-选择方程'
AREA_EQUATION_TITLE: str = '标题-选择方程'


class DivUniDoEventPage(SrOperation):
    """做完差分宇宙的一个事件画框:从人已经站在画框旁按了交互键、事件页出来
    开始,翻对话 → 点「选择」→ 选第 N 个选项 → 点「确定」→ 结果逐个派出去
    (说明弹窗点掉、弹的选择祝福/选择方程/选择奇物选掉、进战斗就打完),
    直到回到对局探索。事件站、奖励站、异常站的事件页同一套;判定类多轮
    选择的事件(对话 → 选择 → 选项 → 确定 → 对话 → 再选)外层自动转,
    做到底。
    选项按位置现找:每个选项标题行前有一颗星形小图标,多处匹配现数本页有
    几个选项,选从上往下第 option_slot 个,点它的标题行;页上没有这么多时
    失败。「确定」按钮(浅底深字)现认现点,它出现在第 N 个选项那一行才算
    选上了;点满 3 次「确定」没到那一行判失败(多半那一条是灰色不可选),
    不替调用方换选项——选项的效果各不相同(花钱、负面奇物、进战斗),换
    哪个是调用方的策略,看清选项页后换一个 option_slot 重新发起即可(入口
    认得出选项页;「确定」已在第 N 行时不再点选项,已选中的不会被动取消)。
    起点:差分宇宙-事件对话(继续箭头在,或已换成「选择」按钮)或差分宇宙-
    事件选项;终点:差分宇宙-探索(这个事件整个做完回了站里)。
    副作用:不可逆。选项按位置选,选了什么效果就是什么效果——可能花宇宙
    碎片(实机见过一个选项 50、100),可能拿到负面奇物,可能进一场战斗;
    事件里的战斗照打,祝福、奇物按规则挑,方程按位置选,technique_first
    开着时可能用掉秘技点。一个画框调一次,第二个画框再调一次。
    失败时人停在哪:「第 X 个选项点了 3 次…灰色不可选」时什么都没选,人还
    在选项页;「点了 5 轮「确定」,事件选项页没消失」时选项多半已选中、
    页面卡住(「确定」按钮不在时直接交回判断去向,不再空点);「这场战斗
    打输了」时在战斗失败页;选祝福/选方程/选奇物/打完战斗失败时停在对应
    子 op 的失败现场。
    耗时:不进战斗的事件约 20~40 秒;进战斗约 1.5 分钟;等战斗封顶约 4~5
    分钟。经项目服务跑要用不等待结果的方式发起(block=false),再用
    get_run_status 取结果。

    :param option_slot: 选项页从上往下第几个选项,整数 1~4,默认 1;别的值
        构造时抛 ValueError。
    :param equation_slot: 「选择方程」每页选左起第几张,1~3,原样交给
        DivUniChooseEquation;别的值构造时抛 ValueError。默认 1。
    :param technique_first: 事件里进的战斗开战前试不试秘技,原样交给
        DivUniEnterFight;默认不用(秘技点优先花在普通战斗区域的小怪上,
        事件的战斗不算)。
    """

    #: 起点判定的成功状态
    STATUS_START_OK: ClassVar[str] = '在事件页上'
    #: 判断去向的九个出口(先认先走,顺序见 check_where;「已回对局探索」
    #: 无边,是本 op 的成功收场状态)
    STATUS_NOTICE_POPUP: ClassVar[str] = '有说明弹窗'
    STATUS_BACK_EXPLORE: ClassVar[str] = '已回对局探索'
    STATUS_AT_BLESS: ClassVar[str] = '在选择祝福页'
    STATUS_AT_EQUATION: ClassVar[str] = '在选择方程页'
    STATUS_AT_CURIO: ClassVar[str] = '在选择奇物页'
    STATUS_IN_BATTLE: ClassVar[str] = '在战斗里'
    STATUS_AT_OPTIONS: ClassVar[str] = '在事件选项页'
    STATUS_CHOICE_BTN: ClassVar[str] = '对话页出了「选择」按钮'
    STATUS_DIALOG_ARROW: ClassVar[str] = '对话页还有继续箭头'
    #: 其余节点的出口状态
    STATUS_PAGE_TURNED: ClassVar[str] = '对话页翻过去了'
    STATUS_OPTION_PICKED: ClassVar[str] = '选项已选中'
    STATUS_POPUP_CLOSED: ClassVar[str] = '说明弹窗已关完'
    #: 判断去向认出战斗失败页时的失败状态
    STATUS_BATTLE_LOST: ClassVar[str] = '这场战斗打输了'

    #: 起点判定连等封顶(轮)
    START_MAX_WAITS: ClassVar[int] = 3
    #: 判断去向连等封顶(轮):进战斗的开场动画要好几秒才出行动标识,留够
    UNKNOWN_MAX_WAITS: ClassVar[int] = 15
    #: 翻段封顶(次):实机见过选择前最多 5 段、选择后最多 4 段;对话若有
    #: 逐字出现的动画,点一下可能只是把字补全、要再点一下才翻段,段数会
    #: 翻倍,留到 20
    MAX_TURN_CLICKS: ClassVar[int] = 20
    #: 翻段点一下箭头以后的等待(秒)
    TURN_CLICK_WAIT: ClassVar[float] = 0.8
    #: 点选择的连等封顶(轮)
    MAX_CHOICE_ROUNDS: ClassVar[int] = 5
    #: 选选项点选项的封顶(次):第 N 条灰色不可选时点了没反应
    MAX_PICK_CLICKS: ClassVar[int] = 3
    #: 选选项点完等「确定」出现的等待(秒)
    PICK_CHECK_WAIT: ClassVar[float] = 0.8
    #: 点确定的连等封顶(轮)
    MAX_CONFIRM_ROUNDS: ClassVar[int] = 5
    #: 关说明弹窗连点封顶(次,公共函数参数):事件里说明弹窗可能连弹数层
    MAX_POPUP_CLICKS: ClassVar[int] = 10
    #: 点选项的横坐标偏移:点星标右边 60 像素的标题文字上
    OPTION_CLICK_OFFSET_X: ClassVar[int] = 60
    #: 「选祝福」「选奇物」两节点共用:子 op 连续报起点不对的封顶(次)——
    #: 单次是调用方派早了(画面还在切换),连续超顶是画面档漂移之类的病态
    WRONG_START_MAX_ROUNDS: ClassVar[int] = 3

    def __init__(self, ctx: SrContext, option_slot: int = 1,
                 equation_slot: int = 1, technique_first: bool = False):
        """
        :param ctx: 上下文
        :param option_slot: 选项页从上往下第几个选项,1~4
        :param equation_slot: 选择方程每页选左起第几张,1~3
        :param technique_first: 事件里的战斗先试秘技开战
        """
        if option_slot not in (1, 2, 3, 4):
            raise ValueError(f'option_slot 只支持 1~4(选项从上往下数),收到 {option_slot}')
        if equation_slot not in (1, 2, 3):
            raise ValueError(f'equation_slot 只支持 1~3,收到 {equation_slot}')
        SrOperation.__init__(self, ctx, op_name='差分宇宙 做完一个事件页')
        self.option_slot: int = option_slot  # 选项页从上往下第几个选项(1 起)
        self.equation_slot: int = equation_slot  # 选择方程页选左起第几张卡(1 起)
        self.technique_first: bool = technique_first  # 事件里的战斗先试秘技开战
        # 循环节点的计数器在构造时初始化、节点里累加(框架每轮重跑整个节点函数);
        # 由判断去向派发时按目标节点清零,多轮事件重进同一节点不串账
        self._popup_state: NoticePopupState = NoticePopupState(
            max_clicks=DivUniDoEventPage.MAX_POPUP_CLICKS)
        self._start_waits: int = 0  # 起点判定连等未认出的轮数
        self._unknown_waits: int = 0  # 判断去向连等未认出的轮数
        self._turn_clicks: int = 0  # 翻段已点继续箭头的次数
        self._choice_rounds: int = 0  # 点选择已点过的轮数
        self._pick_clicks: int = 0  # 选选项已点选项的次数
        self._confirm_rounds: int = 0  # 点确定已点过的轮数
        self._last_seen_options: int = 0  # 最后一次现找星标数出的选项个数(日志用)
        self._wrong_start_rounds: int = 0  # 「选祝福」「选奇物」两节点共用:子 op 连续没认出选择页的次数

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=[DIALOG_SCREEN, OPTIONS_SCREEN])
        if screen_name is not None:
            return self.round_success(status=DivUniDoEventPage.STATUS_START_OK)
        # 对话页出了「选择」按钮以后画面级判定认不出它(唯一的画面标志继续
        # 箭头已被换掉),「按钮-选择」在也算在对话页
        if self.round_by_find_area(
                screen, DIALOG_SCREEN, AREA_DIALOG_CHOICE_BTN).is_success:
            return self.round_success(status=DivUniDoEventPage.STATUS_START_OK)
        self._start_waits += 1
        if self._start_waits > DivUniDoEventPage.START_MAX_WAITS:
            full_name = self.check_and_update_current_screen(screen)
            return self.round_fail(status=(
                f'起点不对,应在事件对话页或事件选项页'
                f'(认出的是「{full_name if full_name else "未认出"}」)'))
        return self.round_wait(status='起点画面不是事件页,再看一轮', wait=1)

    @node_from(from_name='起点判定')
    @node_from(from_name='翻段', status=STATUS_PAGE_TURNED)
    @node_from(from_name='点选择')
    @node_from(from_name='点确定')
    @node_from(from_name='关说明弹窗', status=STATUS_POPUP_CLOSED)
    @node_from(from_name='选祝福')
    @node_from(from_name='选方程')
    @node_from(from_name='选奇物')
    @node_from(from_name='打完战斗')
    @operation_node(name='判断去向')
    def check_where(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 只看不动的分发节点,按先后认,认出第一样就停。顺序不能调:战斗失败页
        # 最先认(它的「点击空白区域继续」与说明弹窗的关闭文字在同一位置,后认
        # 会把它当弹窗去点)
        if (self.round_by_find_area(
                screen, BATTLE_FAIL_SCREEN, AREA_BATTLE_FAIL_TITLE).is_success
                and self.round_by_find_area(
                    screen, BATTLE_FAIL_SCREEN, AREA_BATTLE_FAIL_CONTINUE).is_success):
            return self.round_fail(status=DivUniDoEventPage.STATUS_BATTLE_LOST)
        if find_notice_screen(self, screen) is not None:
            self._mark_recognized()
            # 重进关弹窗循环前清零计数(公共函数的计数器跨弹窗串沿用)
            self._popup_state.reset()
            return self.round_success(status=DivUniDoEventPage.STATUS_NOTICE_POPUP)
        if self.round_by_find_area(screen, EXPLORE_SCREEN, AREA_FLOOR_TYPE).is_success:
            self._mark_recognized()
            self._popup_state.reset()
            return self.round_success(status=DivUniDoEventPage.STATUS_BACK_EXPLORE)
        if self.round_by_find_area(screen, CURIO_SCREEN, AREA_CURIO_TITLE).is_success:
            self._mark_recognized()
            return self.round_success(status=DivUniDoEventPage.STATUS_AT_CURIO)
        if self.round_by_find_area(screen, BLESS_SCREEN, AREA_BLESS_TITLE).is_success:
            self._mark_recognized()
            return self.round_success(status=DivUniDoEventPage.STATUS_AT_BLESS)
        if self.round_by_find_area(screen, EQUATION_SCREEN, AREA_EQUATION_TITLE).is_success:
            self._mark_recognized()
            return self.round_success(status=DivUniDoEventPage.STATUS_AT_EQUATION)
        if (self.round_by_find_area(screen, BATTLE_SCREEN, AREA_ENEMY_TURN).is_success
                or self.round_by_find_area(screen, BATTLE_SCREEN, AREA_MY_TURN).is_success):
            self._mark_recognized()
            return self.round_success(status=DivUniDoEventPage.STATUS_IN_BATTLE)
        if is_event_options_page(self.ctx, screen):
            self._mark_recognized()
            self._pick_clicks = 0
            return self.round_success(status=DivUniDoEventPage.STATUS_AT_OPTIONS)
        # 对话页先看「选择」再看箭头:出了「选择」就该去点它
        if self.round_by_find_area(
                screen, DIALOG_SCREEN, AREA_DIALOG_CHOICE_BTN).is_success:
            self._mark_recognized()
            self._choice_rounds = 0
            return self.round_success(status=DivUniDoEventPage.STATUS_CHOICE_BTN)
        if self.round_by_find_area(
                screen, DIALOG_SCREEN, AREA_DIALOG_ARROW_MARK).is_success:
            self._mark_recognized()
            self._turn_clicks = 0
            return self.round_success(status=DivUniDoEventPage.STATUS_DIALOG_ARROW)
        # 以上都不是:等一轮再看;连等到封顶失败(进战斗的开场动画留够)
        self._unknown_waits += 1
        if self._unknown_waits > DivUniDoEventPage.UNKNOWN_MAX_WAITS:
            full_name = self.check_and_update_current_screen(screen)
            file_name = self.save_screenshot(prefix='判断去向失败')
            log.info('%s 失败(连等 %d 轮认不出已知画面),存图 %s',
                     self.display_name, DivUniDoEventPage.UNKNOWN_MAX_WAITS, file_name)
            return self.round_fail(status=(
                f'事件做到一半停在不认识的画面(认出的是「{full_name if full_name else "未认出"}」)'))
        return self.round_wait(status='画面不是事件的已知页面,再看一轮', wait=1)

    def _mark_recognized(self) -> None:
        """认出已知画面 = 有进展:连等计数归零。"""
        self._unknown_waits = 0

    @node_from(from_name='判断去向', status=STATUS_DIALOG_ARROW)
    @operation_node(name='翻段')
    def turn_page(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 每轮先看「选择」在不在:出了它就该去点(箭头已被换掉,再点箭头无效)
        if self.round_by_find_area(
                screen, DIALOG_SCREEN, AREA_DIALOG_CHOICE_BTN).is_success:
            self._choice_rounds = 0
            return self.round_success(status=DivUniDoEventPage.STATUS_CHOICE_BTN)
        if not self.round_by_find_area(
                screen, DIALOG_SCREEN, AREA_DIALOG_ARROW_MARK).is_success:
            # 箭头和「选择」都不在了 = 页面离开了对话页(翻到底回了站里、
            # 弹了奖励页),把控制权交回判断去向,不算失败
            return self.round_success(status=DivUniDoEventPage.STATUS_PAGE_TURNED)
        self._turn_clicks += 1
        if self._turn_clicks > DivUniDoEventPage.MAX_TURN_CLICKS:
            file_name = self.save_screenshot(prefix='翻段失败')
            log.info('%s 失败(对话点了 %d 次还没出「选择」按钮),存图 %s',
                     self.display_name, DivUniDoEventPage.MAX_TURN_CLICKS, file_name)
            return self.round_fail(status=(
                f'对话点了 {DivUniDoEventPage.MAX_TURN_CLICKS} 次还没出「选择」按钮'))
        # 继续箭头是屏上的翻段按钮,点画面档「箭头-继续」(禁用键盘 ESC/空格)
        self.round_by_click_area(DIALOG_SCREEN, '箭头-继续',
                                 pre_delay=0, success_wait=0, retry_wait=0)
        return self.round_wait(status='已翻一段,等页面翻过去',
                               wait=DivUniDoEventPage.TURN_CLICK_WAIT)

    @node_from(from_name='判断去向', status=STATUS_CHOICE_BTN)
    @node_from(from_name='翻段', status=STATUS_CHOICE_BTN)
    @operation_node(name='点选择', node_max_retry_times=10)
    def click_choice(self) -> OperationRoundResult:
        self._choice_rounds += 1
        if self._choice_rounds > DivUniDoEventPage.MAX_CHOICE_ROUNDS:
            file_name = self.save_screenshot(prefix='点选择失败')
            log.info('%s 失败(点了 %d 轮「选择」,事件选项页没出来),存图 %s',
                     self.display_name, DivUniDoEventPage.MAX_CHOICE_ROUNDS, file_name)
            return self.round_fail(status=(
                f'点了 {DivUniDoEventPage.MAX_CHOICE_ROUNDS} 轮「选择」,事件选项页没出来'))
        return self.round_by_find_and_click_area(
            self.last_screenshot, DIALOG_SCREEN, AREA_DIALOG_CHOICE_BTN,
            pre_delay=0.3, success_wait=1, retry_wait=1,
            until_find_all=[(OPTIONS_SCREEN, AREA_OPTIONS_MARK_BLESS),
                            (OPTIONS_SCREEN, AREA_STAR_MARK)])

    @node_from(from_name='判断去向', status=STATUS_AT_OPTIONS)
    @operation_node(name='选选项')
    def pick_option(self) -> OperationRoundResult:
        screen = self.last_screenshot
        options = find_event_options(self.ctx, screen)
        self._last_seen_options = len(options)
        if len(options) < self.option_slot:
            return self.round_fail(status=(
                f'选项页只有 {len(options)} 个选项,没有第 {self.option_slot} 个'))
        # 先看「确定」是不是已经在第 N 行的范围里:在 = 上一次运行选的就是它,
        # 不再点选项(再点已选中的会不会取消没验过)
        confirm_center = find_text_center(self.ctx, screen, OPTIONS_SCREEN, AREA_CONFIRM_BTN)
        if confirm_center is not None and self._is_confirm_in_row(confirm_center, options):
            log.info('%s 「确定」已在第 %d 个选项那一行(%s),不再点选项',
                     self.display_name, self.option_slot, confirm_center)
            self._confirm_rounds = 0
            return self.round_success(status=DivUniDoEventPage.STATUS_OPTION_PICKED)
        log.info('%s 现找事件选项:共 %d 个 %s', self.display_name,
                 len(options), options)
        if self._pick_clicks >= DivUniDoEventPage.MAX_PICK_CLICKS:
            file_name = self.save_screenshot(prefix='选选项失败')
            log.info('%s 失败(第 %d 个选项点了 %d 次,「确定」没有出现在它那一行),存图 %s',
                     self.display_name, self.option_slot,
                     DivUniDoEventPage.MAX_PICK_CLICKS, file_name)
            return self.round_fail(status=(
                f'第 {self.option_slot} 个选项点了 {DivUniDoEventPage.MAX_PICK_CLICKS} 次,'
                f'「确定」没有出现在它那一行(多半是灰色不可选)'))
        target = options[self.option_slot - 1]
        self.ctx.controller.click(Point(
            target.x + DivUniDoEventPage.OPTION_CLICK_OFFSET_X, target.y))
        self._pick_clicks += 1
        return self.round_wait(
            status=(f'共 {len(options)} 个选项,第 {self._pick_clicks} 次点'
                    f'第 {self.option_slot} 个,等「确定」出现在它那一行'),
            wait=DivUniDoEventPage.PICK_CHECK_WAIT)

    def _is_confirm_in_row(self, confirm_center: Point, options: list[Point]) -> bool:
        """「确定」的中心是否落在第 N 个选项行里:纵坐标在第 N 颗星标和
        第 N+1 颗星标之间(最后一个选项到「区域-选项列」下沿)。"""
        column = self.ctx.screen_loader.get_area(OPTIONS_SCREEN, AREA_OPTION_COLUMN)
        if column is None:
            raise ValueError(
                f'画面档缺少区域 ({OPTIONS_SCREEN}, {AREA_OPTION_COLUMN}),无法判「确定」落行')
        row_top = options[self.option_slot - 1].y
        row_bottom = (options[self.option_slot].y if self.option_slot < len(options)
                      else column.rect.y2)
        return row_top <= confirm_center.y < row_bottom

    @node_from(from_name='选选项', status=STATUS_OPTION_PICKED)
    @operation_node(name='点确定', node_max_retry_times=10)
    def confirm_option(self) -> OperationRoundResult:
        screen = self.last_screenshot
        confirm_center = find_text_center(self.ctx, screen, OPTIONS_SCREEN, AREA_CONFIRM_BTN)
        if confirm_center is None:
            # 「确定」没了 = 页面已切走(对话页、「选择祝福」页、回了站里都有
            # 可能):交回判断去向认后面的页,不再空点
            log.info('%s 「确定」按钮已不在,交回判断去向', self.display_name)
            return self.round_success(status='「确定」按钮已不在,交回判断去向')
        self._confirm_rounds += 1
        if self._confirm_rounds > DivUniDoEventPage.MAX_CONFIRM_ROUNDS:
            file_name = self.save_screenshot(prefix='点确定失败')
            log.info('%s 失败(点了 %d 轮「确定」,事件选项页没消失),存图 %s',
                     self.display_name, DivUniDoEventPage.MAX_CONFIRM_ROUNDS, file_name)
            return self.round_fail(status=(
                f'点了 {DivUniDoEventPage.MAX_CONFIRM_ROUNDS} 轮「确定」,事件选项页没消失'))
        # 只看星标消没消:「标志-查看祝福与方程」在「选择祝福」页上还在,
        # 不能拿它判「离开了选项页」
        return self.round_by_find_and_click_area(
            screen, OPTIONS_SCREEN, AREA_CONFIRM_BTN,
            pre_delay=0.3, success_wait=1, retry_wait=1,
            until_not_find_all=[(OPTIONS_SCREEN, AREA_STAR_MARK)])

    @node_from(from_name='判断去向', status=STATUS_NOTICE_POPUP)
    @operation_node(name='关说明弹窗')
    def close_popup(self) -> OperationRoundResult:
        return close_notice_popup(self, self.last_screenshot, self._popup_state,
                                  success_status=DivUniDoEventPage.STATUS_POPUP_CLOSED)

    @node_from(from_name='判断去向', status=STATUS_AT_BLESS)
    @operation_node(name='选祝福')
    def choose_bless(self) -> OperationRoundResult:
        sub_op = DivUniChooseBless(self.ctx)
        op_result = sub_op.execute()
        if op_result.success:
            self._wrong_start_rounds = 0
            return self.round_success(status=op_result.status)
        if op_result.status == DivUniChooseBless.STATUS_WRONG_START:
            self._wrong_start_rounds += 1
            if self._wrong_start_rounds > DivUniDoEventPage.WRONG_START_MAX_ROUNDS:
                return self.round_fail(
                    status=f'选祝福时子 op 连续 {self._wrong_start_rounds} 次没认出选择页')
            # 节点体只调子 op,必须成功退出才回得了「判断去向」;单次起点
            # 不对是调用方派早了(画面还在切换),回去重新认画面
            return self.round_success(status='子 op 没认出选择页,重新判断去向', wait=1)
        return self.round_fail(status=op_result.status)

    @node_from(from_name='判断去向', status=STATUS_AT_EQUATION)
    @operation_node(name='选方程')
    def choose_equation(self) -> OperationRoundResult:
        sub_op = DivUniChooseEquation(self.ctx, equation_slot=self.equation_slot,
                                      back_to_event=True)
        op_result = sub_op.execute()
        if op_result.success:
            return self.round_success(status=op_result.status)
        return self.round_fail(status=op_result.status)

    @node_from(from_name='判断去向', status=STATUS_AT_CURIO)
    @operation_node(name='选奇物')
    def choose_curio(self) -> OperationRoundResult:
        sub_op = DivUniChooseCurio(self.ctx)
        op_result = sub_op.execute()
        if op_result.success:
            self._wrong_start_rounds = 0
            return self.round_success(status=op_result.status)
        if op_result.status == DivUniChooseCurio.STATUS_WRONG_START:
            self._wrong_start_rounds += 1
            if self._wrong_start_rounds > DivUniDoEventPage.WRONG_START_MAX_ROUNDS:
                return self.round_fail(
                    status=f'选奇物时子 op 连续 {self._wrong_start_rounds} 次没认出选择页')
            return self.round_success(status='子 op 没认出选择页,重新判断去向', wait=1)
        return self.round_fail(status=op_result.status)

    @node_from(from_name='判断去向', status=STATUS_IN_BATTLE)
    @operation_node(name='打完战斗')
    def finish_battle(self) -> OperationRoundResult:
        sub_op = DivUniEnterFight(self.ctx, technique_first=self.technique_first,
                                  equation_slot=self.equation_slot)
        op_result = sub_op.execute()
        if op_result.success:
            return self.round_success(status=op_result.status)
        return self.round_fail(status=op_result.status)
