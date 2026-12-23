from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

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
    EMBED_CHOICE_TITLE,
    EMBED_OPTIONS_SCREEN,
    EMBED_ROW_CLICK_OFFSET_X,
    EVENT_OPTION_CLICK_OFFSET_X,
    EXPLORE_SCREEN,
    OPTIONS_SCREEN,
    find_event_options,
    find_text_center,
    is_embed_options_page,
    is_event_options_page,
    is_in_battle,
    read_embed_options,
    read_event_page,
)
from sr_od.application.div_uni.operations.run.div_uni_strategy import (
    OPTION_TITLE_SIMILARITY,
    plan_event_options,
    similar_both_way,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation

if TYPE_CHECKING:
    from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
        EventOptionRead,
        EventPageRead,
    )
    from sr_od.application.div_uni.operations.run.div_uni_strategy import (
        DivUniStrategy,
        PlannedOption,
    )

#: 战斗失败页(它的「点击空白区域继续」与说明弹窗的关闭文字在同一位置,
#: 判断去向要先认它)
BATTLE_FAIL_SCREEN: str = '大世界-战斗失败'
AREA_BATTLE_FAIL_TITLE: str = '标题-战斗失败'
AREA_BATTLE_FAIL_CONTINUE: str = '点击空白区域继续'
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
    开始,翻对话 → 点「选择」→ 选选项 → 点「确定」→ 结果逐个派出去
    (说明弹窗点掉、弹的选择祝福/选择方程/选择奇物选掉、进战斗就打完),
    直到回到对局探索。事件站、奖励站、异常站的事件页同一套;判定类多轮
    选择的事件(对话 → 选择 → 选项 → 确定 → 对话 → 再选)外层自动转,
    做到底。对话翻到底有的事件不出「选择」按钮,选项直接列在对话框下方
    (差分宇宙-事件对话选项),每行点了立刻生效;照样按清单顺序逐行试,
    每行最多点 3 次,行没了交回判断去向。只有一行「选择」的那一帧是进
    选项页的按钮,走点「选择」那一步。
    选项按优先级挑。认出选项页时读一页:左下角的事件名、每个选项的标题行、
    是不是灰色不可选。再拿当前策略配置里的事件选项优先级清单排成尝试
    顺序:清单里优先选的、能选的排最前(同一份清单里靠前的先);没列到的、
    能选的按画面从上到下;清单里不要选的、能选的排在其后;灰色不可选的
    排最后。然后按这个顺序一个一个试:点一个选项,「确定」出现在它那一行
    就是选中了,去点「确定」;没出现就换下一个。能选的点 3 次,灰色的点
    1 次;全试完都没选中才失败。拿不到策略配置时两份清单当空的,排出来
    就是「画面从上到下、灰色的最后」。每一轮都重新读页、重新排,多轮
    选择的事件每一轮各排各的。
    「确定」按钮(浅底深字)现认现点。不传 option_slot 时,「确定」已经停在
    某一行的选项上时(上一次运行留下的,或这一页刚选中的)不再点别的选项,
    直接去点「确定」——已选中的不会被换成清单里更想要的那个。传了
    option_slot 时只认第 M 行:「确定」停在别的行不算选中,照点第 M 个。
    起点:差分宇宙-事件对话(继续箭头在)、差分宇宙-事件对话选项(「选择」
    按钮在,或选项嵌在对话框下方)或差分宇宙-事件选项;商店站的交易页
    (左下角写「交易」,选项嵌在对话框里)版式不同,不是起点,在它上面发起
    会起点判定失败、不点任何东西;终点:差分宇宙-探索(这个事件整个做完
    回了站里)。
    副作用:不可逆。选了什么效果就是什么效果——可能花宇宙碎片(实机
    见过一个选项 25、50、100),可能拿到负面奇物,可能进一场战斗;事件里
    的战斗照打,祝福、奇物按规则挑,方程按位置选,technique_first 开着时
    可能用掉秘技点。一个画框调一次,第二个画框再调一次。
    失败时人停在哪:「按顺序试过都没选中」时什么都没选,人还在选项页,
    状态文字里按试的先后列了每个选项点了几次;「按顺序试过都没生效」时
    人还在对话选项页;「反复出现又消失」时也在选项页;「这场战斗打输了」
    时在战斗失败页;选祝福/选方程/选奇物/打完战斗失败时停在对应子 op 的
    失败现场。
    耗时:不进战斗的事件约 20~40 秒;全试完都不中多花约 12 秒(最多 12 轮:4 个
    选项各点 3 次,每轮等 0.8 秒加读页);进战斗约 1.5 分钟;等战斗封顶约
    4~5 分钟。经项目服务跑要用不等待结果的方式发起(block=false),
    再用 get_run_status 取结果。

    :param option_slot: 只试选项页从上往下第几个选项,整数 1~4;不传(默认)
        按排好的顺序逐个试,单独发起时不用传。它不管对话选项页:那一页一律
        按清单顺序逐个试。传了就只试那一行:「确定」
        停在别的行时不算已选中,照点第 M 个,点到「确定」落到第 M 行才算
        选中;灰色的也只点 1 次,没选中就失败,不换别的;页上没有这么多
        选项也失败。别的值构造时抛 ValueError。
    :param equation_slot: 「选择方程」每页选左起第几张,1~3,原样交给
        DivUniChooseEquation;别的值构造时抛 ValueError。默认 1。
    :param technique_first: 事件里进的战斗开战前试不试秘技,原样交给
        DivUniEnterFight;默认不用(秘技点优先花在普通战斗区域的小怪上,
        事件的战斗不算)。
    """

    #: 起点判定的成功状态
    STATUS_START_OK: ClassVar[str] = '在事件页上'
    #: 判断去向的十一个出口(先认先走,顺序见 check_where;「已回对局探索」
    #: 无边,是本 op 的成功收场状态)
    STATUS_NOTICE_POPUP: ClassVar[str] = '有说明弹窗'
    STATUS_BACK_EXPLORE: ClassVar[str] = '已回对局探索'
    STATUS_AT_BLESS: ClassVar[str] = '在选择祝福页'
    STATUS_AT_EQUATION: ClassVar[str] = '在选择方程页'
    STATUS_AT_CURIO: ClassVar[str] = '在选择奇物页'
    STATUS_IN_BATTLE: ClassVar[str] = '在战斗里'
    STATUS_AT_OPTIONS: ClassVar[str] = '在事件选项页'
    #: 对话选项页里不是「选择」行时的出口(内嵌选项,逐行点)
    STATUS_AT_EMBED_OPTIONS: ClassVar[str] = '在事件对话选项页'
    STATUS_CHOICE_BTN: ClassVar[str] = '对话页出了「选择」按钮'
    STATUS_DIALOG_ARROW: ClassVar[str] = '对话页还有继续箭头'
    #: 其余节点的出口状态
    STATUS_PAGE_TURNED: ClassVar[str] = '对话页翻过去了'
    STATUS_OPTION_PICKED: ClassVar[str] = '选项已选中'
    STATUS_POPUP_CLOSED: ClassVar[str] = '说明弹窗已关完'
    #: 「选选项」发现页面已不是选项页时交回判断去向的状态
    STATUS_OPTIONS_GONE: ClassVar[str] = '已离开事件选项页,交回判断去向'
    #: 「点内嵌选项」发现行没了(点的那行生效、页面切走)时交回判断去向的
    #: 状态(另起一个,不复用选项页那条:状态文字里的页面名要如实)
    STATUS_EMBED_OPTIONS_GONE: ClassVar[str] = '已离开事件对话选项页,交回判断去向'
    #: 判断去向认出战斗失败页时的失败状态
    STATUS_BATTLE_LOST: ClassVar[str] = '这场战斗打输了'

    #: 起点判定连等封顶(轮)
    START_MAX_WAITS: ClassVar[int] = 3
    #: 判断去向连等封顶(轮):进战斗的开场动画要好几秒画面才稳定,留够
    UNKNOWN_MAX_WAITS: ClassVar[int] = 15
    #: 翻段封顶(次):实机见过选择前最多 5 段、选择后最多 4 段;对话若有
    #: 逐字出现的动画,点一下可能只是把字补全、要再点一下才翻段,段数会
    #: 翻倍,留到 20
    MAX_TURN_CLICKS: ClassVar[int] = 20
    #: 翻段点一下箭头以后的等待(秒)
    TURN_CLICK_WAIT: ClassVar[float] = 0.8
    #: 点选择的连等封顶(轮)
    MAX_CHOICE_ROUNDS: ClassVar[int] = 5
    #: 选选项点一个能选的选项的封顶(次)
    MAX_PICK_CLICKS: ClassVar[int] = 3
    #: 灰色不可选的选项最多点几次:点了灰色选项游戏没有反应(实机证据:
    #: 点前点后截图文字一个像素没变、「确定」不出现,只多鼠标悬停白框),
    #: 点一次确认「确定」没出来就够
    GREY_PICK_CLICKS: ClassVar[int] = 1
    #: 选选项点完等「确定」出现的等待(秒)
    PICK_CHECK_WAIT: ClassVar[float] = 0.8
    #: 选项页上一颗星标都没找到时,连着几轮没找到就交回判断去向(第 3 轮交回):
    #: 进这个节点时画面刚被认成选项页,星标时有时无只是画面切换中的一瞬
    NO_STAR_MAX_WAITS: ClassVar[int] = 2
    #: 点内嵌选项一行都没找到时,连着几轮没有就交回判断去向(第 3 轮交回):
    #: 同 NO_STAR_MAX_WAITS 的道理,进节点时画面刚被认出,行时有时无只是切换中的一瞬
    EMBED_NO_ROW_MAX_WAITS: ClassVar[int] = 2
    #: 「选选项」连续交回「判断去向」又认出选项页,最多来回几次再失败;
    #: 「判断去向」认出别的页面时计数清零
    OPTIONS_GONE_MAX_RETURNS: ClassVar[int] = 2
    #: 点确定的连等封顶(轮)
    MAX_CONFIRM_ROUNDS: ClassVar[int] = 5
    #: 关说明弹窗连点封顶(次,公共函数参数):事件里说明弹窗可能连弹数层
    MAX_POPUP_CLICKS: ClassVar[int] = 10
    #: 「选祝福」「选奇物」两节点共用:子 op 连续报起点不对的封顶(次)——
    #: 单次是调用方派早了(画面还在切换),连续超顶是画面档漂移之类的病态
    WRONG_START_MAX_ROUNDS: ClassVar[int] = 3

    def __init__(self, ctx: SrContext, option_slot: int | None = None,
                 equation_slot: int = 1, technique_first: bool = False):
        """
        :param ctx: 上下文
        :param option_slot: 只试选项页从上往下第几个选项,1~4;不传按排好的
            顺序逐个试
        :param equation_slot: 选择方程每页选左起第几张,1~3
        :param technique_first: 事件里的战斗先试秘技开战
        """
        if option_slot is not None and option_slot not in (1, 2, 3, 4):
            raise ValueError(
                f'option_slot 只支持 1~4(选项从上往下数)或不传,收到 {option_slot}')
        if equation_slot not in (1, 2, 3):
            raise ValueError(f'equation_slot 只支持 1~3,收到 {equation_slot}')
        SrOperation.__init__(self, ctx, op_name='差分宇宙 做完一个事件页')
        self.option_slot: int | None = option_slot  # 只试选项页从上往下第几个选项(1 起);None 按排好的顺序逐个试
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
        # 本页各选项已点几次;键 = 从上往下第几个(1 起),插入的先后就是试的先后
        self._pick_clicks: dict[int, int] = {}
        self._no_star_waits: int = 0  # 选选项连着几轮没找到星标
        # 本组内嵌选项各行已点几次;键 = 从上往下第几行(1 起),插入的先后就是试的先后
        self._embed_clicks: dict[int, int] = {}
        # 上一轮各内嵌选项行的纵坐标(读页时现定);和本轮不一样 = 换了另一组行,点击记录清零
        self._embed_row_ys: list[int] = []
        self._embed_no_row_waits: int = 0  # 点内嵌选项连着几轮一行都没找到
        self._options_gone_returns: int = 0  # 选选项连续交回判断去向的次数;判断去向认出别的页面时清零
        self._strategy: DivUniStrategy | None = None  # 本页排顺序用的策略数据;判断去向认出选项页/对话选项页时取一次
        self._confirm_rounds: int = 0  # 点确定已点过的轮数
        self._wrong_start_rounds: int = 0  # 「选祝福」「选奇物」两节点共用:子 op 连续没认出选择页的次数

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=[DIALOG_SCREEN, EMBED_OPTIONS_SCREEN, OPTIONS_SCREEN])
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
                f'起点不对,应在事件对话页、事件对话选项页或事件选项页'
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
    @node_from(from_name='选选项', status=STATUS_OPTIONS_GONE)
    @node_from(from_name='点内嵌选项', status=STATUS_EMBED_OPTIONS_GONE)
    @node_from(from_name='点内嵌选项')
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
            # 认出选项页以外的页面:连续交回计数清零
            self._options_gone_returns = 0
            return self.round_fail(status=DivUniDoEventPage.STATUS_BATTLE_LOST)
        if find_notice_screen(self, screen) is not None:
            self._mark_recognized()
            self._options_gone_returns = 0
            # 重进关弹窗循环前清零计数(公共函数的计数器跨弹窗串沿用)
            self._popup_state.reset()
            return self.round_success(status=DivUniDoEventPage.STATUS_NOTICE_POPUP)
        if self.round_by_find_area(screen, EXPLORE_SCREEN, AREA_FLOOR_TYPE).is_success:
            self._mark_recognized()
            self._options_gone_returns = 0
            self._popup_state.reset()
            return self.round_success(status=DivUniDoEventPage.STATUS_BACK_EXPLORE)
        if self.round_by_find_area(screen, CURIO_SCREEN, AREA_CURIO_TITLE).is_success:
            self._mark_recognized()
            self._options_gone_returns = 0
            return self.round_success(status=DivUniDoEventPage.STATUS_AT_CURIO)
        if self.round_by_find_area(screen, BLESS_SCREEN, AREA_BLESS_TITLE).is_success:
            self._mark_recognized()
            self._options_gone_returns = 0
            return self.round_success(status=DivUniDoEventPage.STATUS_AT_BLESS)
        if self.round_by_find_area(screen, EQUATION_SCREEN, AREA_EQUATION_TITLE).is_success:
            self._mark_recognized()
            self._options_gone_returns = 0
            return self.round_success(status=DivUniDoEventPage.STATUS_AT_EQUATION)
        if is_in_battle(self.ctx, screen):
            self._mark_recognized()
            self._options_gone_returns = 0
            return self.round_success(status=DivUniDoEventPage.STATUS_IN_BATTLE)
        if is_event_options_page(self.ctx, screen):
            # 这里不清零连续交回计数:要拿它判「反复出现又消失」的封顶
            self._mark_recognized()
            self._pick_clicks = {}
            self._no_star_waits = 0
            self._strategy = self._current_strategy()
            if self._options_gone_returns >= DivUniDoEventPage.OPTIONS_GONE_MAX_RETURNS:
                file_name = self.save_screenshot(prefix='选项页反复出现失败')
                log.info('%s 失败(选项页反复出现又消失,已交回 %d 次),存图 %s',
                         self.display_name, self._options_gone_returns, file_name)
                return self.round_fail(status=(
                    f'事件选项页反复出现又消失,已交回判断去向 {self._options_gone_returns} 次'))
            return self.round_success(status=DivUniDoEventPage.STATUS_AT_OPTIONS)
        if is_embed_options_page(self.ctx, screen):
            # 与选项页同款:这里不清零连续交回计数;清零本页的三样计数、取一次策略
            self._mark_recognized()
            self._embed_clicks = {}
            self._embed_no_row_waits = 0
            self._embed_row_ys = []
            self._strategy = self._current_strategy()
            page = read_embed_options(self.ctx, screen)
            # 恰好一行且标题就是「选择」(两个方向的相似比例都不低于 0.8):
            # 是原来「选择」按钮那一帧,去点「选择」进选项页;带着「选择」
            # 两个字的其他标题不过线,照内嵌选项走
            if (page is not None and len(page.options) == 1
                    and similar_both_way(page.options[0].title or '',
                                         EMBED_CHOICE_TITLE, OPTION_TITLE_SIMILARITY)):
                self._options_gone_returns = 0
                self._choice_rounds = 0
                return self.round_success(status=DivUniDoEventPage.STATUS_CHOICE_BTN)
            return self.round_success(status=DivUniDoEventPage.STATUS_AT_EMBED_OPTIONS)
        # 对话页先看「选择」再看箭头:出了「选择」就该去点它
        if self.round_by_find_area(
                screen, DIALOG_SCREEN, AREA_DIALOG_CHOICE_BTN).is_success:
            self._mark_recognized()
            self._options_gone_returns = 0
            self._choice_rounds = 0
            return self.round_success(status=DivUniDoEventPage.STATUS_CHOICE_BTN)
        if self.round_by_find_area(
                screen, DIALOG_SCREEN, AREA_DIALOG_ARROW_MARK).is_success:
            self._mark_recognized()
            self._options_gone_returns = 0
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
        # 第一查认对话选项页:箭头换成了选项行(可能只有一行「选择」),
        # 交回判断去向,由它分「选择」和内嵌选项;不能先查「按钮-选择」,
        # 那个文字区盖在第 1 行上,第 1 行标题带「选择」两个字会被误当成按钮
        if is_embed_options_page(self.ctx, screen):
            return self.round_success(status=DivUniDoEventPage.STATUS_PAGE_TURNED)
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
        stars = find_event_options(self.ctx, screen)
        if not stars:
            self._no_star_waits += 1
            if self._no_star_waits > DivUniDoEventPage.NO_STAR_MAX_WAITS:
                self._options_gone_returns += 1
                log.info('%s 选项页连着 %d 轮没找到星标,交回判断去向',
                         self.display_name, self._no_star_waits)
                return self.round_success(status=DivUniDoEventPage.STATUS_OPTIONS_GONE)
            return self.round_wait(status='选项页上一颗星标都没找到,再看一轮', wait=1)
        self._no_star_waits = 0
        confirm_center = find_text_center(self.ctx, screen, OPTIONS_SCREEN, AREA_CONFIRM_BTN)
        picked_row = (None if confirm_center is None
                      else self._confirm_row(confirm_center, stars))
        if picked_row is not None and (self.option_slot is None
                                       or picked_row == self.option_slot):
            # 不传 option_slot:「确定」落在哪一行都算已选中;传了只认第 M 行,
            # 停在别的行不算,照点第 M 个
            log.info('%s 「确定」已在第 %d 个选项那一行(%s),不再点选项',
                     self.display_name, picked_row, confirm_center)
            self._confirm_rounds = 0
            return self.round_success(status=DivUniDoEventPage.STATUS_OPTION_PICKED)
        page = read_event_page(self.ctx, screen)
        if page is None:
            return self.round_wait(status='读页时没找到星标,再看一轮', wait=1)
        plan = plan_event_options(page, self._strategy)
        if self.option_slot is not None:
            plan = [item for item in plan if item.slot == self.option_slot]
            if not plan:
                return self._fail_pick(page, plan, only_slot_missing=True,
                                       picked_row=picked_row)
        by_slot: dict[int, EventOptionRead] = {
            option.slot: option for option in page.options}
        for item in plan:
            option = by_slot[item.slot]
            limit = (DivUniDoEventPage.GREY_PICK_CLICKS if option.selectable is False
                     else DivUniDoEventPage.MAX_PICK_CLICKS)
            clicks = self._pick_clicks.get(item.slot, 0)
            if clicks >= limit:
                continue
            self.ctx.controller.click(Point(
                option.star.x + EVENT_OPTION_CLICK_OFFSET_X, option.star.y))
            self._pick_clicks[item.slot] = clicks + 1
            return self.round_wait(
                status=(f'共 {len(stars)} 个选项,第 {clicks + 1} 次点第 {item.slot} 个'
                        f'「{option.title or "标题行没读出"}」,等「确定」出现在它那一行'),
                wait=DivUniDoEventPage.PICK_CHECK_WAIT)
        return self._fail_pick(page, plan, picked_row=picked_row)

    @node_from(from_name='判断去向', status=STATUS_AT_EMBED_OPTIONS)
    @operation_node(name='点内嵌选项')
    def click_embed_option(self) -> OperationRoundResult:
        screen = self.last_screenshot
        page = read_embed_options(self.ctx, screen)
        if page is None:
            self._embed_no_row_waits += 1
            if self._embed_no_row_waits > DivUniDoEventPage.EMBED_NO_ROW_MAX_WAITS:
                log.info('%s 对话选项页连着 %d 轮没找到选项行,交回判断去向',
                         self.display_name, self._embed_no_row_waits)
                return self.round_success(
                    status=DivUniDoEventPage.STATUS_EMBED_OPTIONS_GONE)
            return self.round_wait(status='对话选项页一行选项都没找到,再看一轮', wait=1)
        self._embed_no_row_waits = 0
        row_ys = [option.star.y for option in page.options]
        if row_ys != self._embed_row_ys:
            # 换了另一组行(点的某行生效切页,或多轮内嵌选择翻轮):点击记录按新的一组重记
            self._embed_clicks = {}
            self._embed_row_ys = row_ys
        # 内嵌选项一律按清单顺序逐个试(option_slot 不管这一页),每行最多点
        # MAX_PICK_CLICKS 次;这一页判不出能不能选,每行都当能选的试
        plan = plan_event_options(page, self._strategy)
        by_slot: dict[int, EventOptionRead] = {
            option.slot: option for option in page.options}
        for item in plan:
            clicks = self._embed_clicks.get(item.slot, 0)
            if clicks >= DivUniDoEventPage.MAX_PICK_CLICKS:
                continue
            option = by_slot[item.slot]
            self.ctx.controller.click(Point(
                option.star.x + EMBED_ROW_CLICK_OFFSET_X, option.star.y))
            self._embed_clicks[item.slot] = clicks + 1
            return self.round_wait(
                status=(f'共 {len(page.options)} 行选项,第 {clicks + 1} 次点第 {item.slot} 行'
                        f'「{option.title or "标题行没读出"}」,等页面反应'),
                wait=DivUniDoEventPage.PICK_CHECK_WAIT)
        return self._fail_embed_pick(page)

    def _fail_embed_pick(self, page: EventPageRead) -> OperationRoundResult:
        """「点内嵌选项」失败的统一收尾(同 _fail_pick 的口径,前缀与状态文字
        不同):存图、记日志、round_fail(状态文字 + data)。"""
        event_name = page.event_name or '事件名没读出'
        options_by_slot: dict[int, EventOptionRead] = {
            option.slot: option for option in page.options}
        tried_slots: list[int] = list(self._embed_clicks.keys())
        parts: list[str] = []
        for slot in tried_slots:
            option = options_by_slot.get(slot)
            title = option.title if option is not None else None
            parts.append(f'第 {slot} 个「{title or "标题行没读出"}」'
                         f'(点了 {self._embed_clicks[slot]} 次)')
        tried_text = '、'.join(parts)
        status = (f'在事件「{event_name}」的对话选项行,共 {len(page.options)} 行,'
                  f'按顺序试过都没生效:{tried_text}')
        data = {
            'event_name': page.event_name,
            'options': [{'slot': slot,
                         'title': (options_by_slot[slot].title
                                   if slot in options_by_slot else None),
                         'selectable': (options_by_slot[slot].selectable
                                        if slot in options_by_slot else None)}
                        for slot in tried_slots],
            'tried': [{'slot': slot, 'clicks': self._embed_clicks[slot]}
                      for slot in tried_slots],
        }
        file_name = self.save_screenshot(prefix='点内嵌选项失败')
        log.info('%s 失败(%s),存图 %s', self.display_name, status, file_name)
        return self.round_fail(status=status, data=data)

    def _confirm_row(self, confirm_center: Point, stars: list[Point]) -> int | None:
        """「确定」的中心落在第几颗星标和下一颗星标之间(从 1 起;最后一个
        选项到「区域-选项列」的下沿),哪一行都不是交回 None。算不算选中由
        调用处判。"""
        column = self.ctx.screen_loader.get_area(OPTIONS_SCREEN, AREA_OPTION_COLUMN)
        if column is None:
            raise ValueError(
                f'画面档缺少区域 ({OPTIONS_SCREEN}, {AREA_OPTION_COLUMN}),无法判「确定」落行')
        for idx in range(len(stars)):
            row_top = stars[idx].y
            row_bottom = (stars[idx + 1].y if idx + 1 < len(stars)
                          else column.rect.y2)
            if row_top <= confirm_center.y < row_bottom:
                return idx + 1
        return None

    def _current_strategy(self) -> DivUniStrategy | None:
        """当前生效的策略数据(纯数据);配置拿不到(目录里一份配置都没有)
        交回 None,两份名单当空的。一页只取一次:判断去向认出选项页时取,
        本页各轮排顺序都用这一份(属性用时现查配置目录,每轮都取会反复读
        配置文件);多轮选择的事件翻到下一轮、再认出选项页时重新取。"""
        config = self.ctx.div_uni_strategy_config
        return None if config is None else config.to_strategy()

    def _fail_pick(self, page: EventPageRead, plan: list[PlannedOption],
                   only_slot_missing: bool = False,
                   picked_row: int | None = None) -> OperationRoundResult:
        """「选选项」四种失败的统一收尾:存图(前缀「选选项失败」)、记日志、
        round_fail(状态文字 + data)。状态文字与 data 的口径见类说明;tier 是
        按当前生效的配置认出来的档位,只出现在运行结果里。"""
        event_name = page.event_name or '事件名没读出'
        options_by_slot: dict[int, EventOptionRead] = {
            option.slot: option for option in page.options}
        tried_slots: list[int] = list(self._pick_clicks.keys())
        tier_by_slot: dict[int, str | None] = {
            item.slot: item.tier for item in plan_event_options(page, self._strategy)}
        parts: list[str] = []
        for slot in tried_slots:
            option = options_by_slot.get(slot)
            clicks = self._pick_clicks[slot]
            title = option.title if option is not None else None
            grey = option is not None and option.selectable is False
            suffix = (f'(灰色不可选,点了 {clicks} 次)' if grey
                      else f'(点了 {clicks} 次)')
            parts.append(f'第 {slot} 个「{title or "标题行没读出"}」{suffix}')
        tried_text = '、'.join(parts)
        if only_slot_missing:
            status = (f'在事件「{event_name}」的选项页,共 {len(page.options)} 个选项,'
                      f'没有第 {self.option_slot} 个')
        elif self.option_slot is None:
            status = (f'在事件「{event_name}」的选项页,共 {len(page.options)} 个选项,'
                      f'按顺序试过都没选中:{tried_text}')
        elif picked_row is not None and picked_row != self.option_slot:
            status = (f'在事件「{event_name}」的选项页,只试了指定的第 {self.option_slot} 个,'
                      f'没选中(页上原本选着第 {picked_row} 个):{tried_text}')
        else:
            status = (f'在事件「{event_name}」的选项页,只试了指定的第 {self.option_slot} 个,'
                      f'没选中:{tried_text}')
        data = {
            'event_name': page.event_name,
            'options': [{'slot': slot,
                         'title': (options_by_slot[slot].title
                                   if slot in options_by_slot else None),
                         'selectable': (options_by_slot[slot].selectable
                                        if slot in options_by_slot else None),
                         'tier': tier_by_slot.get(slot)}
                        for slot in tried_slots],
            'tried': [{'slot': slot, 'clicks': self._pick_clicks[slot]}
                      for slot in tried_slots],
        }
        file_name = self.save_screenshot(prefix='选选项失败')
        log.info('%s 失败(%s),存图 %s', self.display_name, status, file_name)
        return self.round_fail(status=status, data=data)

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
        # caller_saw_battle=True:判断去向已用 is_in_battle 认出战斗画面才到这,
        # 战斗操作单元不用再靠同一对图标认一遍(否则会被起点连等封顶误判失败)
        sub_op = DivUniEnterFight(self.ctx, technique_first=self.technique_first,
                                  equation_slot=self.equation_slot,
                                  caller_saw_battle=True)
        op_result = sub_op.execute()
        if op_result.success:
            return self.round_success(status=op_result.status)
        return self.round_fail(status=op_result.status)
