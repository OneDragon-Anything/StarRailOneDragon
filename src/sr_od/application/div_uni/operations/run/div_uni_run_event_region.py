from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils import str_utils
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.operations.run.div_uni_approach_door import (
    DivUniApproachDoor,
)
from sr_od.application.div_uni.operations.run.div_uni_approach_event_frame import (
    DivUniApproachEventFrame,
)
from sr_od.application.div_uni.operations.run.div_uni_choose_curio import (
    DivUniChooseCurio,
)
from sr_od.application.div_uni.operations.run.div_uni_do_event_page import (
    AREA_CURIO_TITLE,
    CURIO_SCREEN,
    DivUniDoEventPage,
)
from sr_od.application.div_uni.operations.run.div_uni_enter_door import (
    DivUniEnterDoor,
    DivUniEnterDoorAfter,
)
from sr_od.application.div_uni.operations.run.div_uni_notice_popup import (
    NoticePopupState,
    close_notice_popup,
    find_notice_screen,
)
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    EXPLORE_SCREEN,
    DivUniRegionResult,
    is_in_explore,
    read_area_text,
    read_region_type,
    which_event_page,
)
from sr_od.context.sr_context import SrContext
from sr_od.context.sr_pc_controller import SrPcController
from sr_od.operations.sr_operation import SrOperation

#: 对局探索右下角的交互提示(键帽模板 + 提示对象文字,都是画面档现成区域)
AREA_INTERACT_KEY: str = '提示-交互键'
AREA_INTERACT_TEXT: str = '文本-交互对象'


class DivUniRunEventRegion(SrOperation):
    """做完差分宇宙事件站的每个事件并进下一站:从人物站在出生点开始,找站里
    没做完的事件画框,走到画框跟前按交互键,交给 DivUniDoEventPage 做完
    事件页;做完一个再找下一个,找过一轮没有了,走到随意门前按交互键,按过
    键以后「楼层类型」消失(进下一站的加载动画)收场。
    做法:「看站点状态 + 各动作各一个节点」的小循环(层操作单元规范 G39)。
    找画框调 DivUniApproachEventFrame:第一次找从出生点直走、每走一步看右下角,
    出「F 事件」就按;做完一个事件以后再找,近两段实机这时人已被游戏放到离门约 4 米处
    (原地不动的情形没有实机数据),操作单元后退一步、左右各横移试探。画框靠识别
    模型认,模型的事件画框类训出来以前
    找画框的操作单元只靠提示走(规范 §5.2)。路上踩到「战利品」箱先开掉再接着找
    (规范 G21)。找过一轮没有了才走到门前:门醒着就按门,门睡着 DivUniApproachDoor
    报「门还睡着」,本 op 跟着失败、不回头找(规范 G30),没做成的事里记「站里还有
    事件没做(门睡着)」。
    开头认出做到一半的画面报失败、不动(规范 G37):人已站在醒着的门前、画面停在
    三张事件页(事件对话、事件选项、事件对话选项)之一,各报一条失败,一次按键、
    一步走动都没有。进站的说明弹窗不算做到一半:先关掉再开始(规范 G1);连点
    6 次空白、或等满 30 秒还关不完,本 op 以失败收场。
    事件页做失败以后本 op 截一张图认画面:人回到了对局探索,这件记进没做成的事、
    接着做(规范 G35),这样的失败累计 2 次才以失败收场(画框没有身份,分不清同
    一件再试一次和下一件;计数跟着本 op 的对象走,暂离重进以后从 0 数起);人停在
    页面里(事件页、战斗失败页、选择页),本 op 以失败收场,一步不走、一个键不按。
    做完的事件超过 6 个(常量 MAX_EVENTS_DONE)还在出事件页时本 op 以失败收场:
    见过的事件站最多两个画框,做完的画框会消失,超了多半是做完的画框没消失、
    在打转。
    起点:差分宇宙-探索(人在事件站出生点、进站的两层弹窗已关完;进站说明弹窗
    开着也算起点);终点:按过交互键以后「楼层类型」消失——还没按键时这一帧漏认
    不算到终点,照 DivUniEnterDoor 按键那一段按一次。之后的过门弹窗链由
    DivUniReachNextStationPage 接手(与 DivUniRunPassThroughRegion 的接法相同)。
    副作用:不可逆——事件页里选了什么就是什么(可能花宇宙碎片、拿到负面奇物、
    进一场战斗,见 DivUniDoEventPage);路上踩到的战利品箱开了;门按了就离开
    这一站。
    成功和失败都交三样(规范 G36):运行结果的 data 里是 DivUniRegionResult
    (层的类型、做成了哪些、没做成的事);层的类型是起点节点用画面档读数区
    现读的,读不出为空串(从说明弹窗起步时左上角那一行可能被弹窗盖着)。
    失败状态写规范 G33 的三样:人停在哪一步、哪件事没做成、这一层做成了哪些
    ——每条失败状态的后半句拼做成了的(有做成写「;这一层做成了:…」,一件没做成
    写「;这一层还没做成别的事」);有没做成的事时再接「;没做成的事:…」(事件页
    没做成、门睡着时站里还有事件没做、做完的事件超过封顶、说明弹窗没关完)。
    失败出口各存一张截图。失败状态(人停在哪):
    - 「事件站做到一半，人已站在醒着的门前」:开始时人已站在醒着的门前;
    - 「事件站做到一半停在事件页(「X」)，不从这一步接着做」:开始时画面停在
      三张事件页之一;
    - 「起点画面不是事件站的页面(认出的是「X」)」:开始时不在事件站的页面;
    - 「事件站做到一半停在不认识的画面(认出的是「X」)」:连等几轮都认不出
      已知画面;
    - 「右下角有交互提示，文字连续 3 轮没读到」:键帽认出但提示文字连几轮
      读不出;
    - 「说明弹窗关不完(…)」:说明弹窗没关掉,人在弹窗上;括号里是关弹窗那
      一步的失败状态;
    - 「事件页做失败，人停在「X」(做完事件页的状态)」:人在 X 那一页,一步没走;
    - 「事件页没做成，人回到了对局探索，累计 2 次(最后一次:…)」:人在做完
      事件页失败时站的地方,站里的某个位置;
    - 「做完的事件超过封顶(做完了 N 个,封顶 6 个)」:人在站里,刚做完一个
      事件页回到对局探索;
    - 「找事件画框那一步失败(…)」:括号里是 DivUniApproachEventFrame 的失败
      状态,人在站里,镜头没转过;
    - 「按了 3 次交互键战利品箱没开(「X」还在)」「开战利品箱以后停在不认识的
      画面(认出的是「X」)」「开战利品箱时选奇物失败(…)」:开战利品箱那一步;
    - 「事件找过一轮没有了，但没走到随意门前(…)」:人在门附近;括号里是
      DivUniApproachDoor 的失败状态,门睡着时是「贴到门板上，往前走满 2 步也
      不出「随意门」提示:门还睡着，或站在门的背面」,这时没做成的事里记
      「站里还有事件没做(门睡着)」(括号里那条分不开门睡着和人站在门的背面);
    - 「按随意门那一步失败(…)」:门前提示在了但「楼层类型」一直不消失。
    耗时:一框站(一个事件、不进战斗)约 1~2 分钟(找画框约 15 秒、事件页
    20~40 秒、再找一轮约 25 秒、走到门前 5~26 秒、按门约 5 秒);两框站约
    2~3 分钟;事件里进了战斗每个再加约 1.5 分钟。经项目服务跑要用不等待
    结果的方式发起(block=false),再用 get_run_status 取结果。

    :param equation_slot: 事件页里战后弹「选择方程」时每页选左起第几张,1~3,
        原样交给 DivUniDoEventPage;别的值构造时抛 ValueError。默认 1。
    """

    #: 看站点状态的路由出口(先认先走,顺序见 check_station_state)
    STATUS_NOTICE_POPUP: ClassVar[str] = '有说明弹窗'
    STATUS_AT_EVENT_PAGE: ClassVar[str] = '人停在事件页上'
    STATUS_AT_LOOT: ClassVar[str] = '已站在战利品箱前'
    STATUS_AT_DOOR: ClassVar[str] = '已站在随意门正前方'
    #: 找画框交「右下角是「随意门」提示」:人已在门前,直接进门
    STATUS_DOOR_AWAKE: ClassVar[str] = '右下角是「随意门」提示'
    STATUS_GO_FIND_FRAME: ClassVar[str] = '去找事件画框'
    #: 开头认出做到一半画面的两种专属失败(规范 G37:报失败、不动)
    STATUS_HALF_DONE_AT_DOOR: ClassVar[str] = '事件站做到一半，人已站在醒着的门前'
    #: 其余节点的出口状态
    STATUS_START_OK: ClassVar[str] = '在事件站的页面上'
    STATUS_POPUP_CLOSED: ClassVar[str] = '说明弹窗已关完'
    #: 找画框按了交互键、事件页出来了(子 op 交回的状态带页面名,按前缀转成它)
    STATUS_FRAME_PRESSED: ClassVar[str] = '已按事件画框的交互键'
    STATUS_LOOT_OPENED: ClassVar[str] = '战利品箱已开'
    #: 「这排没有了」:两侧横移试探都没有「F 事件」,接着走到门前
    STATUS_NOTHING_LEFT: ClassVar[str] = '这排没有了'
    STATUS_EVENT_DONE: ClassVar[str] = '事件页做完了'
    #: 事件页失败、人回到了对局探索,回看站点状态接着做
    STATUS_EVENT_FAILED_BACK: ClassVar[str] = '事件页没做成,人回到了对局探索'
    #: 成功收场状态:按了随意门、「楼层类型」已消失
    STATUS_ENTERED_NEXT: ClassVar[str] = '已进入下一站'

    #: 区域开始前连等封顶(轮)
    START_MAX_WAITS: ClassVar[int] = 3
    #: 看站点状态连等封顶(轮):认不出任何已知画面时
    UNKNOWN_MAX_WAITS: ClassVar[int] = 5
    #: 键帽在、提示文字连续几轮读不到就失败的连等轮数封顶
    HINT_TEXT_MAX_WAITS: ClassVar[int] = 3
    #: 事件页失败、人回到对局探索,累计几次以失败收场(画框没有身份,过渡期按
    #: 「同一件再试一次」办:再找到的多半还是同一个画框)
    MAX_EVENT_PAGE_FAILS: ClassVar[int] = 2
    #: 做完的事件数封顶:做完的事件超过这个数以失败收场。见过的事件站最多两个
    #: 画框,留了余量;超了多半是做完的画框没消失、在打转
    MAX_EVENTS_DONE: ClassVar[int] = 6
    #: 开战利品按完交互键等页面(秒)
    LOOT_PRESS_WAIT: ClassVar[float] = 1.5
    #: 开战利品等到别的画面的连等封顶(轮)
    LOOT_MAX_WAIT_ROUNDS: ClassVar[int] = 5
    #: 开战利品的按键封顶(次)
    MAX_LOOT_PRESSES: ClassVar[int] = 3
    #: 关说明弹窗连点封顶(次,公共函数的参数)
    MAX_POPUP_CLICKS: ClassVar[int] = 6

    def __init__(self, ctx: SrContext, equation_slot: int = 1):
        """
        :param ctx: 上下文
        :param equation_slot: 事件页里战后弹「选择方程」时每页选左起第几张,1~3
        """
        if equation_slot not in (1, 2, 3):
            raise ValueError(f'equation_slot 只支持 1~3,收到 {equation_slot}')
        SrOperation.__init__(self, ctx, op_name='差分宇宙 做完事件站')
        self.equation_slot: int = equation_slot  # 选择方程页选左起第几张卡(1 起)
        # 循环节点的计数器在构造时初始化、节点里累加(框架每轮重跑整个节点函数)
        self._level_type: str = ''  # 本层类型(起点节点现读;读不出为空串)
        self._events_done: int = 0  # 做完的事件数(事件页子 op 成功返回一次记一个)
        self._event_page_fails: int = 0  # 事件页失败、人回到对局探索的累计次数
        self._loot_opened: bool = False  # 路上的战利品箱开过吗
        self._reached_door: bool = False  # 走到随意门前了吗(站在门前或子 op 走到都算)
        self._door_pressed: bool = False  # 按过随意门吗(进门子 op 成功返回才置真)
        # 找画框交「站到了战利品箱前」的那一次不算找过一轮(直走被打断,开完箱
        # 接着直走),造完找画框子 op 再置真、那一次回退
        self._first_search_done: bool = False
        self._popup_state: NoticePopupState = NoticePopupState(
            max_clicks=DivUniRunEventRegion.MAX_POPUP_CLICKS)
        self._start_waits: int = 0  # 区域开始前连等未认出的轮数
        self._unknown_waits: int = 0  # 看站点状态连等未认出的轮数
        self._hint_miss_waits: int = 0  # 看站点状态键帽在但提示文字连着几轮没读到(读到就清零)
        self._loot_press_count: int = 0  # 这一个战利品箱已按交互键的次数(开掉一个清零)
        self._loot_wait_rounds: int = 0  # 这一个战利品箱等到别的画面的连等轮数(开掉一个清零)
        self._failed_list: list[str] = []  # 没做成的事,按先后追加(规范 G36 的第三样)

    @operation_node(name='区域开始前', is_start_node=True)
    def before_region(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=[EXPLORE_SCREEN])
        if screen_name is not None:
            # 层的类型现读一次交进结果(读不出为空串,不挡这一层接着走)
            self._level_type = read_region_type(self.ctx, screen) or ''
            # 起点做到一半的一种(规范 G37):人已站在醒着的门前——报失败,不动
            text = read_area_text(self.ctx, screen, EXPLORE_SCREEN, AREA_INTERACT_TEXT)
            if str_utils.find_by_lcs(text, '随意门', percent=0.7):
                return self._fail_with_evidence(
                    DivUniRunEventRegion.STATUS_HALF_DONE_AT_DOOR,
                    '', '区域开始前失败')
            return self.round_success(
                status=DivUniRunEventRegion.STATUS_START_OK)
        # 三张事件页是 DivUniDoEventPage 的起点:在这里发起会重复做事件,
        # 报失败、不点任何东西(规范 G37)
        page = which_event_page(self.ctx, screen)
        if page is not None:
            return self._fail_with_evidence(
                f'事件站做到一半停在事件页(「{page}」)，不从这一步接着做',
                '', '区域开始前失败')
        # 进站的说明弹窗不算做到一半(规范 G1):先关掉再开始;弹窗不盖左上角时
        # 层类型照读,盖着读不出为空串
        if find_notice_screen(self, screen) is not None:
            self._level_type = read_region_type(self.ctx, screen) or ''
            return self.round_success(
                status=DivUniRunEventRegion.STATUS_START_OK)
        self._start_waits += 1
        if self._start_waits > DivUniRunEventRegion.START_MAX_WAITS:
            full_name = self.check_and_update_current_screen(screen)
            return self._fail_with_evidence(
                f'起点画面不是事件站的页面(认出的是「{full_name if full_name else "未认出"}」)',
                '', '区域开始前失败')
        return self.round_wait(status='起点画面不是事件站的页面,再看一轮', wait=1)

    @node_from(from_name='区域开始前', status=STATUS_START_OK)
    @node_from(from_name='关说明弹窗')
    @node_from(from_name='做事件页')
    @node_from(from_name='开战利品')
    @node_from(from_name='找画框', status=STATUS_FRAME_PRESSED)
    @operation_node(name='看站点状态')
    def check_station_state(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 只看不动的分发节点,按先后认,认出第一样就停。顺序不能调:弹窗盖着
        # 对局探索时底下的标志还认得出,弹窗要先认(同 DivUniRunAdventureRegion);
        # 事件页排在不在对局探索之前:事件页上没有「楼层类型」,后认会把它算成
        # 「不在对局探索」
        if find_notice_screen(self, screen) is not None:
            self._mark_recognized()
            # 重进关弹窗循环前清零计数(公共函数的计数器跨弹窗串沿用)
            self._popup_state.reset()
            return self.round_success(
                status=DivUniRunEventRegion.STATUS_NOTICE_POPUP)
        if which_event_page(self.ctx, screen) is not None:
            self._mark_recognized()
            return self.round_success(
                status=DivUniRunEventRegion.STATUS_AT_EVENT_PAGE)
        if not is_in_explore(self.ctx, screen):
            # 以上都不是、对局探索也认不出:等一轮再看;连等到封顶失败
            self._unknown_waits += 1
            if self._unknown_waits > DivUniRunEventRegion.UNKNOWN_MAX_WAITS:
                full_name = self.check_and_update_current_screen(screen)
                return self._fail_with_evidence(
                    f'事件站做到一半停在不认识的画面(认出的是「{full_name if full_name else "未认出"}」)',
                    '', '看站点状态失败')
            return self.round_wait(status='画面不是事件站的已知页面,再看一轮', wait=1)
        self._mark_recognized()
        # 在对局探索:读右下角提示,按先后分流(提示跟人物的面朝方向走)
        hint_found = self.round_by_find_area(
            screen, EXPLORE_SCREEN, AREA_INTERACT_KEY).is_success
        text = read_area_text(self.ctx, screen, EXPLORE_SCREEN, AREA_INTERACT_TEXT)
        if text != '':
            self._hint_miss_waits = 0
        if str_utils.find_by_lcs(text, '随意门', percent=0.7):
            self._reached_door = True
            return self.round_success(status=DivUniRunEventRegion.STATUS_AT_DOOR)
        if '战利品' in text:
            return self.round_success(status=DivUniRunEventRegion.STATUS_AT_LOOT)
        if hint_found and text == '':
            # 键帽在但文字没读到(识别偶发):自己数连看的轮数,超了统一失败收尾
            self._hint_miss_waits += 1
            if self._hint_miss_waits > DivUniRunEventRegion.HINT_TEXT_MAX_WAITS:
                return self._fail_with_evidence(
                    '右下角有交互提示，文字连续 '
                    f'{DivUniRunEventRegion.HINT_TEXT_MAX_WAITS} 轮没读到',
                    '', '看站点状态失败')
            return self.round_wait(status='交互键帽在但提示文字未读到', wait=0.5)
        # 没有提示,或名字是别的:去找画框(「事件」提示在也走这里,找画框的
        # 操作单元每轮第一件事就是读提示,「事件」在就按;别的名字它不按、照走,
        # 层操作单元规范 G24)
        return self.round_success(status=DivUniRunEventRegion.STATUS_GO_FIND_FRAME)

    def _mark_recognized(self) -> None:
        """认出已知画面 = 有进展:连等计数归零。"""
        self._unknown_waits = 0

    def _done_list(self) -> list[str]:
        """这一层做成了的各条(规范 G33 的第三样),data 与失败状态后半句共用。"""
        done: list[str] = []
        if self._events_done >= 1:
            done.append(f'做完了 {self._events_done} 个事件')
        if self._loot_opened:
            done.append('开了路上的战利品箱')
        if self._reached_door:
            done.append('走到了随意门前')
        if self._door_pressed:
            done.append('按了随意门')
        return done

    def _done_suffix(self) -> str:
        """失败状态的后半句(G33 三样的第三样):拼上做成了的各条;一件
        都没做成写还没做成别的事。"""
        done = self._done_list()
        if not done:
            return ';这一层还没做成别的事'
        return ';这一层做成了:' + '、'.join(done)

    def _region_result(self) -> DivUniRegionResult:
        """汇总这一层的三样结果(规范 G36):成功和失败都带,没做成的事是
        本 op 记下的清单(门睡着、事件页没做成这些,不只是失败原因)。"""
        return DivUniRegionResult(
            level_type=self._level_type,
            done=self._done_list(),
            failed=list(self._failed_list),
        )

    def _fail_with_evidence(self, fail_status: str, failed_text: str,
                            prefix: str) -> OperationRoundResult:
        """失败出口的统一收尾(规范 G33):failed_text 传了先追加进没做成的事
        (传空串不追加;已追加过的四类条目由调用点自己控制),状态文字拼已做成
        后半句、没做成的事清单,存一张截图、文件名进日志、data 带三样。"""
        if failed_text:
            self._failed_list.append(failed_text)
        status = fail_status + self._done_suffix()
        if self._failed_list:
            status += ';没做成的事:' + '、'.join(self._failed_list)
        file_name = self.save_screenshot(prefix=prefix)
        log.info('%s 失败(%s),存图 %s', self.display_name, status, file_name)
        return self.round_fail(status=status, data=self._region_result())

    def _success_status(self) -> str:
        """成功收场状态(规范 G30 门睡着那条的口径:没做成的事不为空时状态
        文字里也要列出)。"""
        status = DivUniRunEventRegion.STATUS_ENTERED_NEXT
        if self._failed_list:
            status += ';这一层没做成的事:' + '、'.join(self._failed_list)
        return status

    @node_from(from_name='看站点状态', status=STATUS_NOTICE_POPUP)
    @operation_node(name='关说明弹窗')
    def close_popup(self) -> OperationRoundResult:
        result = close_notice_popup(self, self.last_screenshot, self._popup_state)
        if result.is_fail:
            # 不照冒险站把公共函数的结果直接交回:那样失败状态带不了
            # 「;这一层做成了:…」,运行结果里没有三样,也不存图
            return self._fail_with_evidence(
                f'说明弹窗关不完({result.status})', '说明弹窗没关完', '关说明弹窗失败')
        return result

    @node_from(from_name='看站点状态', status=STATUS_AT_EVENT_PAGE)
    @operation_node(name='做事件页')
    def do_event_page(self) -> OperationRoundResult:
        sub_op = DivUniDoEventPage(self.ctx, equation_slot=self.equation_slot)
        op_result = sub_op.execute()
        if op_result.success:
            self._events_done += 1
            if self._events_done > DivUniRunEventRegion.MAX_EVENTS_DONE:
                # 超过封顶时不按交互键、不走动,就地失败:多半是做完的画框
                # 没消失,继续做会在同一个画框上打转
                return self._fail_with_evidence(
                    f'做完的事件超过封顶(做完了 {self._events_done} 个,'
                    f'封顶 {DivUniRunEventRegion.MAX_EVENTS_DONE} 个)',
                    f'做完了 {self._events_done} 个事件，'
                    f'超过封顶 {DivUniRunEventRegion.MAX_EVENTS_DONE} 个',
                    '做事件页失败')
            return self.round_success(status=DivUniRunEventRegion.STATUS_EVENT_DONE)
        # 失败以后立刻截一张图认画面,不从 op_result 的状态文字里猜人在哪
        screen = self.screenshot()
        if is_in_explore(self.ctx, screen):
            self._event_page_fails += 1
            if self._event_page_fails >= DivUniRunEventRegion.MAX_EVENT_PAGE_FAILS:
                return self._fail_with_evidence(
                    f'事件页没做成，人回到了对局探索，'
                    f'累计 {self._event_page_fails} 次(最后一次:{op_result.status})',
                    f'事件页没做成({op_result.status})', '做事件页失败')
            self._failed_list.append(f'事件页没做成({op_result.status})')
            return self.round_success(
                status=DivUniRunEventRegion.STATUS_EVENT_FAILED_BACK)
        page = which_event_page(self.ctx, screen)
        if page is None:
            full_name = self.check_and_update_current_screen(screen)
            page = full_name if full_name else '未认出'
        return self._fail_with_evidence(
            f'事件页做失败，人停在「{page}」({op_result.status})',
            '', '做事件页失败')

    @node_from(from_name='看站点状态', status=STATUS_GO_FIND_FRAME)
    @operation_node(name='找画框')
    def find_frame(self) -> OperationRoundResult:
        sub_op = DivUniApproachEventFrame(
            self.ctx, probe_only=self._first_search_done)
        # 造完操作单元就记「找过一轮」;交「站到了战利品箱前」的那一次在
        # 分支里回退(直走被打断,开完箱要从原地接着直走)
        self._first_search_done = True
        op_result = sub_op.execute()
        status = op_result.status or ''
        if op_result.success:
            if status.startswith(DivUniApproachEventFrame.STATUS_EVENT_PAGE_OUT):
                return self.round_success(
                    status=DivUniRunEventRegion.STATUS_FRAME_PRESSED)
            if status.startswith(DivUniApproachEventFrame.STATUS_AT_LOOT):
                self._first_search_done = False
                return self.round_success(status=DivUniRunEventRegion.STATUS_AT_LOOT)
            if status.startswith(DivUniApproachEventFrame.STATUS_DOOR_AWAKE):
                # 人已经在门前,不调走到门前的子操作单元,直接进门
                self._reached_door = True
                return self.round_success(status=DivUniRunEventRegion.STATUS_DOOR_AWAKE)
            if status.startswith(DivUniApproachEventFrame.STATUS_NOTHING_LEFT):
                # 直接连到走到门前,不回看站点状态:到了门前没有「随意门」提示
                # 就以失败收场,不回头找
                return self.round_success(
                    status=DivUniRunEventRegion.STATUS_NOTHING_LEFT)
            # 其他成功状态(不该有):按交互键那条回看站点状态重新认
            return self.round_success(
                status=DivUniRunEventRegion.STATUS_FRAME_PRESSED)
        return self._fail_with_evidence(
            f'找事件画框那一步失败({op_result.status})', '', '找画框失败')

    def _box_opened(self) -> OperationRoundResult:
        """箱子开掉了:记上一条,这一个箱子的按键和等待计数清零(下一个箱子从头数)。"""
        self._loot_opened = True
        self._loot_press_count = 0
        self._loot_wait_rounds = 0
        return self.round_success(status=DivUniRunEventRegion.STATUS_LOOT_OPENED)

    @node_from(from_name='看站点状态', status=STATUS_AT_LOOT)
    @node_from(from_name='找画框', status=STATUS_AT_LOOT)
    @operation_node(name='开战利品')
    def open_loot(self) -> OperationRoundResult:
        screen = self.last_screenshot
        if self.round_by_find_area(screen, CURIO_SCREEN, AREA_CURIO_TITLE).is_success:
            sub_op = DivUniChooseCurio(self.ctx)
            op_result = sub_op.execute()
            if not op_result.success:
                return self._fail_with_evidence(
                    f'开战利品箱时选奇物失败({op_result.status})', '', '开战利品失败')
            return self._box_opened()
        if is_in_explore(self.ctx, screen):
            text = read_area_text(self.ctx, screen, EXPLORE_SCREEN, AREA_INTERACT_TEXT)
            if '战利品' in text:
                self._loot_press_count += 1
                if self._loot_press_count > DivUniRunEventRegion.MAX_LOOT_PRESSES:
                    return self._fail_with_evidence(
                        f'按了 {DivUniRunEventRegion.MAX_LOOT_PRESSES} 次交互键'
                        f'战利品箱没开(「{text}」还在)', '', '开战利品失败')
                # 箱子立在 3D 场景里,不是屏上的按钮,开箱只有交互键(同进门先例)
                self.ctx.controller.interact(
                    interact_type=SrPcController.MOVE_INTERACT_TYPE)
                return self.round_wait(status='已按交互键,等宝箱打开',
                                       wait=DivUniRunEventRegion.LOOT_PRESS_WAIT)
            # 提示没了或换成了别的字:箱子开掉了,人站原地,接着找画框
            return self._box_opened()
        # 别的画面(说明弹窗之类没见过的中间页没有实机证据,不预先处理):
        # 等一轮;连等到封顶失败
        self._loot_wait_rounds += 1
        if self._loot_wait_rounds > DivUniRunEventRegion.LOOT_MAX_WAIT_ROUNDS:
            full_name = self.check_and_update_current_screen(screen)
            return self._fail_with_evidence(
                f'开战利品箱以后停在不认识的画面(认出的是「{full_name if full_name else "未认出"}」)',
                '', '开战利品失败')
        return self.round_wait(status='开战利品箱后的画面还没认出,再看一轮', wait=0.5)

    @node_from(from_name='找画框', status=STATUS_NOTHING_LEFT)
    @operation_node(name='走到门前')
    def approach_door(self) -> OperationRoundResult:
        sub_op = DivUniApproachDoor(self.ctx)
        op_result = sub_op.execute()
        if op_result.success:
            self._reached_door = True
            return self.round_success(status=DivUniRunEventRegion.STATUS_AT_DOOR)
        # 门睡着时子 op 的状态是拼出来的文字,没有状态常量,按文字认;它分不开
        # 「门睡着」和「人站在门的背面」,层操作单元也分不开,按门睡着记:找过
        # 一轮没有了才走到门前,画框全做完门就该醒,没醒就是还有没做成的(规范 G30)
        asleep = str_utils.find_by_lcs('门还睡着', op_result.status, percent=0.7)
        return self._fail_with_evidence(
            f'事件找过一轮没有了，但没走到随意门前({op_result.status})',
            '站里还有事件没做(门睡着)' if asleep else '', '走到门前失败')

    @node_from(from_name='看站点状态', status=STATUS_AT_DOOR)
    @node_from(from_name='找画框', status=STATUS_DOOR_AWAKE)
    @node_from(from_name='走到门前', status=STATUS_AT_DOOR)
    @operation_node(name='进门')
    def enter_doorway(self) -> OperationRoundResult:
        sub_op = DivUniEnterDoor(
            self.ctx, after_door=DivUniEnterDoorAfter.FLOOR_TYPE_GONE.value)
        op_result = sub_op.execute()
        if not op_result.success:
            return self._fail_with_evidence(
                f'按随意门那一步失败({op_result.status})', '', '进门失败')
        self._door_pressed = True
        return self.round_success(status=self._success_status(),
                                  data=self._region_result())
