import time
from typing import ClassVar

from cv2.typing import MatLike

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.base.screen.screen_utils import FindAreaResultEnum, find_area
from one_dragon.utils import str_utils
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.operations.run.div_uni_approach_door import (
    DivUniApproachDoor,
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
)
from sr_od.context.sr_context import SrContext
from sr_od.context.sr_pc_controller import SrPcController
from sr_od.operations.sr_operation import SrOperation

#: 挑战结束页(标题 + 关闭文字两锚做画面级判定;点空白关掉)
CHALLENGE_END_SCREEN: str = '差分宇宙-挑战结束'
AREA_END_TITLE: str = '标题-挑战结束'
AREA_END_CLOSE_MARK: str = '文本-点击空白处关闭'
AREA_END_CLOSE_CLICK: str = '区域-点击空白处关闭'
#: 对局探索右下角的交互提示(键帽模板 + 提示对象文字,都是现成区域)
AREA_INTERACT_KEY: str = '提示-交互键'
AREA_INTERACT_TEXT: str = '文本-交互对象'
AREA_FLOOR_TYPE: str = '楼层类型'
#: 挑战进行中的倒计时文字
AREA_REMAINING_TIME: str = '文本-剩余时间'
#: 按轮次走的挑战进行中顶部的「第N轮」文字,和「剩余时间」二选一
AREA_CHALLENGE_ROUND: str = '文本-挑战轮次'
#: 倒计时数字读数区(只写日志和失败状态用)
AREA_REMAINING_READOUT: str = '读数-剩余时间'


def is_challenge_running(ctx: SrContext, screen: MatLike) -> bool:
    """认「挑战进行中」:顶上的「剩余时间」(倒计时制)或「第N轮」(轮次制)任一在。

    :param ctx: 上下文(读画面档区域)
    :param screen: 当前截图,RGB 口径
    :return: 任一标志文字认出返回 True
    """
    return (find_area(ctx=ctx, screen=screen, screen_name=EXPLORE_SCREEN,
                      area_name=AREA_REMAINING_TIME) == FindAreaResultEnum.TRUE
            or find_area(ctx=ctx, screen=screen, screen_name=EXPLORE_SCREEN,
                         area_name=AREA_CHALLENGE_ROUND) == FindAreaResultEnum.TRUE)


class DivUniRunAdventureRegion(SrOperation):
    """做完冒险站的一个限时挑战并进下一站:从出生点往前走找挑战起点线,
    右下角出「F 开始挑战」按交互键开始,等「挑战结束」页出来点空白关掉,
    走到随意门前按交互键,按过键以后「楼层类型」消失(进下一站的加载动画)
    收场。
    挑战进行中不打,目标达不成就达不成(实机 0/30 门也醒);挑战一开始就
    计时,只能等它结束。门旁的「普通战利品」箱默认不开。
    开头认出做到一半的画面报失败、不动(层操作单元规范 G37:那些画面归
    管它们的操作单元,不自己从那一步接着做):挑战已在倒计时(顶部「剩余
    时间」或「第N轮」)、「挑战结束」页开着、人已站在醒着的门前(右下角
    提示是「随意门」)三种,各报一条专属失败,一次按键、一步走动都没有。
    进站的说明弹窗不算做到一半:先关掉再开始(规范 G1 允许)。
    起点:差分宇宙-探索(人在冒险站出生点、进站的两层弹窗已关完;进站
    说明弹窗开着也算起点);终点:按过交互键以后「楼层类型」消失——还没
    按键时这一帧漏认不算到终点,照按键那一段按一次。之后的过门弹窗链由
    DivUniReachNextStationPage 接手(与 DivUniRunCombatRegion 的接法相同)。
    副作用:不可逆——挑战一开始就计时,只能等它结束;门按了就离开这一站。
    不花任何资源。
    成功和失败都交三样(规范 G36):运行结果的 data 里是 DivUniRegionResult
    (层的类型、做成了哪些、没做成的事);层的类型是起点节点用画面档读数
    区现读的,读不出为空串(从说明弹窗起步时左上角那一行可能被弹窗盖着,
    层类型读不出是空串)。
    找挑战起点线是自己写的「看站点状态 + 往前走」小循环:出生点先看一眼,
    然后每走一步(按住方向键 0.5 秒)看一次,走满 12 步还没出「F 开始挑战」
    失败;不转镜头(出生朝向正对门,起点线在这条直路上)。开始方式没摸清的
    挑战(火力倾泻)就在这一步失败,失败状态带一路看到的提示。
    失败状态写规范 G33 的三样:人停在哪一步、哪件事没做成、这一层做成了
    哪些——每条失败状态的后半句拼做成了的(有做成写「;这一层做成了:…」,
    各条用「、」连,与 data 里 done 一致;一件没做成写「;这一层还没做成
    别的事」),失败出口各存一张截图。失败状态(人停在哪):
    - 「冒险站做到一半停在挑战结束页,不从这一步接着做」:开始时「挑战
      结束」页还开着;
    - 「冒险站做到一半,挑战进行中」:开始时挑战已在倒计时;
    - 「冒险站做到一半,人已站在醒着的门前」:开始时人已站在醒着的门前;
    - 「起点画面不是冒险站的页面(认出的是「X」)」:开始时不在冒险站的页面;
    - 「冒险站做到一半停在不认识的画面(认出的是「X」)」:连等几轮都认不出
      已知画面;
    - 「右下角有交互提示,文字连续几轮没读到」:键帽认出但提示文字连几轮
      读不出;
    - 「说明弹窗关不完(…)」:说明弹窗没关掉,人在弹窗上;括号里是关弹窗那
      一步的失败状态;
    - 「没找到挑战起点线:往前走满 12 步也没出「F 开始挑战」(最后看到的
      提示:…)」:人在起点线和门之间的路上,门还睡着;可先人工走到起点线
      再重新发起;
    - 「按了 3 次交互键挑战没开始(「F 开始挑战」还在)」/「按了交互键以后
      等了 5 轮,既没有「剩余时间」或「第N轮」也没有「F 开始挑战」」:挑战
      可能已开始而标志文字没认出;此时重新发起会在开头认出「挑战进行中」
      报失败,由外层处置;
    - 「挑战没结束:等了 N 秒还没出「挑战结束」页(最后读到的剩余时间 T)」:
      挑战多半还在跑;
    - 「点了 5 轮空白,挑战结束页还在」:结束页版式可能变了;
    - 「挑战做完了但没走到随意门前:X」:人在门附近,可先手动调
      DivUniApproachDoor 或 DivUniEnterDoor;
    - 「按了 3 次随意门没反应」:门前提示在了但「楼层类型」一直不消失。
    耗时:33 秒的挑战约 1 分钟;等挑战封顶默认 180 秒,最坏约 4 分钟。经
    项目服务跑要用不等待结果的方式发起(block=false),再用 get_run_status
    取结果。

    :param max_challenge_seconds: 等挑战结束的封顶(秒),整数 10~1800,默认
        180;别的值构造时抛 ValueError。实机见过 33 秒;奇物「许愿星」让
        限制时间多 50%,波次类挑战可能更长。封顶小了会在挑战还在跑时误报
        失败,大了只是晚点报失败,拿不准取大。
    :param open_loot: 挑战结束以后门旁的「普通战利品」箱开不开,默认不开
        (按了以后出什么页面没有证据;不开箱门照样醒、照样能进门)。开着时
        找箱、开箱的路整条是推断,没实机核过。
    """

    #: 看站点状态的九个路由出口(先认先走,顺序见 check_station_state)
    STATUS_END_PAGE_OUT: ClassVar[str] = '挑战结束页出来了'
    STATUS_NOTICE_POPUP: ClassVar[str] = '有说明弹窗'
    STATUS_CHALLENGE_RUNNING: ClassVar[str] = '挑战进行中'
    STATUS_AT_START_LINE: ClassVar[str] = '已站在挑战起点线上'
    STATUS_AT_DOOR: ClassVar[str] = '已站在随意门正前方'
    STATUS_AT_LOOT: ClassVar[str] = '已站在普通战利品箱前'
    STATUS_GO_FIND_START_LINE: ClassVar[str] = '去找挑战起点线'
    STATUS_GO_FIND_LOOT: ClassVar[str] = '去找普通战利品箱'
    STATUS_GO_FIND_DOOR: ClassVar[str] = '去找随意门'
    #: 开头认出做到一半画面的三种专属失败(规范 G37:报失败、不动)
    STATUS_HALF_DONE_END_PAGE: ClassVar[str] = '冒险站做到一半停在挑战结束页,不从这一步接着做'
    STATUS_HALF_DONE_RUNNING: ClassVar[str] = '冒险站做到一半,挑战进行中'
    STATUS_HALF_DONE_AT_DOOR: ClassVar[str] = '冒险站做到一半,人已站在醒着的门前'
    #: 其余节点的出口状态
    STATUS_START_OK: ClassVar[str] = '在冒险站的页面上'
    STATUS_POPUP_CLOSED: ClassVar[str] = '说明弹窗已关完'
    STATUS_WALKED_STEP: ClassVar[str] = '已往前走一步'
    STATUS_CHALLENGE_STARTED: ClassVar[str] = '挑战已开始'
    STATUS_WALKED_TO_LOOT: ClassVar[str] = '已往箱子的方向走一步'
    STATUS_LOOT_OPENED: ClassVar[str] = '普通战利品箱已开'
    #: 已按一次交互键,自环再验「楼层类型」是否消失
    STATUS_REPRESS: ClassVar[str] = '已按交互键,再验一次'
    #: 成功收场状态:按了随意门、「楼层类型」已消失
    STATUS_ENTERED_NEXT: ClassVar[str] = '已进入下一站'

    #: 区域开始前连等封顶(轮)
    START_MAX_WAITS: ClassVar[int] = 3
    #: 看站点状态连等封顶(轮):认不出任何已知画面时
    UNKNOWN_MAX_WAITS: ClassVar[int] = 5
    #: 键帽认出、提示文字连续几轮读不到就失败的连等轮数封顶
    HINT_TEXT_MAX_WAITS: ClassVar[int] = 3
    #: 找起点线的步数封顶:每步 0.5 秒约 1~1.3 米,12 步约 13 米
    MAX_WALK_STEPS: ClassVar[int] = 12
    #: 往前走一步按住方向键的时长(秒)
    WALK_STEP_SECONDS: ClassVar[float] = 0.5
    #: 走完一步等画面稳定的时间(秒)
    WALK_SETTLE_WAIT: ClassVar[float] = 0.3
    #: 按交互键后等挑战开始的时间(秒)
    START_PRESS_WAIT: ClassVar[float] = 1.5
    #: 开始挑战的按键封顶(次)
    MAX_START_PRESSES: ClassVar[int] = 3
    #: 开始挑战提示没了、倒计时还没出的连等封顶(轮)
    START_BLANK_MAX_ROUNDS: ClassVar[int] = 5
    #: 等挑战结束每一轮的间隔(秒)
    CHALLENGE_POLL_WAIT: ClassVar[float] = 2.0
    #: 认出结束页后给页面淡入的等待(秒)
    END_PAGE_FADE_WAIT: ClassVar[float] = 1.0
    #: 关结束页的连点封顶(轮)
    MAX_CLOSE_END_ROUNDS: ClassVar[int] = 5
    #: 关说明弹窗连点封顶(次,公共函数参数)
    MAX_POPUP_CLICKS: ClassVar[int] = 6
    #: 找普通战利品箱的步数封顶:离门还留 2 米多,走到门前的 op 从这个距离
    #: 发起是实机验过的范围
    MAX_LOOT_WALK_STEPS: ClassVar[int] = 2
    #: 开战利品按完等提示变化的时长(秒)
    LOOT_PRESS_WAIT: ClassVar[float] = 1.5
    #: 开战利品的按键封顶(次)与连等封顶(轮)
    MAX_LOOT_PRESSES: ClassVar[int] = 3
    LOOT_MAX_WAIT_ROUNDS: ClassVar[int] = 5
    #: 进门按交互键后等「楼层类型」消失的时间(秒)
    ENTER_SETTLE_WAIT: ClassVar[float] = 1.0
    #: 进门的按键封顶(次)
    MAX_ENTER_PRESSES: ClassVar[int] = 3

    def __init__(self, ctx: SrContext, max_challenge_seconds: int = 180,
                 open_loot: bool = False):
        """
        :param ctx: 上下文
        :param max_challenge_seconds: 等挑战结束的封顶(秒),10~1800
        :param open_loot: 挑战结束后开不开门旁的「普通战利品」箱
        """
        if not 10 <= max_challenge_seconds <= 1800:
            raise ValueError(f'max_challenge_seconds 只支持 10~1800,收到 {max_challenge_seconds}')
        SrOperation.__init__(self, ctx, op_name='差分宇宙 做完冒险站的挑战')
        self.max_challenge_seconds: int = max_challenge_seconds  # 等挑战结束的墙钟封顶(秒)
        # 属性名避开 open_loot:节点方法 open_loot 与它同名会被实例属性遮蔽
        self.open_loot_enabled: bool = open_loot  # 挑战结束后开不开普通战利品箱
        # 循环节点的计数器在构造时初始化、节点里累加(框架每轮重跑整个节点函数)
        self._level_type: str = ''  # 本层类型(起点节点现读;读不出为空串)
        self._challenge_done: bool = False  # 挑战做完了吗(进关结束页时置上)
        self._loot_opened: bool = False  # 普通战利品箱开过吗
        self._reached_door: bool = False  # 走到随意门前了吗(站在门前或子 op 走到都算)
        self._door_pressed: bool = False  # 按过随意门吗(进门节点按过交互键就算)
        self._popup_state: NoticePopupState = NoticePopupState(
            max_clicks=DivUniRunAdventureRegion.MAX_POPUP_CLICKS)
        self._walk_steps: int = 0  # 找起点线已往前走的步数
        self._loot_walk_steps: int = 0  # 找普通战利品箱已往门的方向走的步数
        self._start_waits: int = 0  # 区域开始前连等未认出的轮数
        self._unknown_waits: int = 0  # 看站点状态连等未认出的轮数
        self._hint_miss_waits: int = 0  # 看站点状态键帽在但提示文字没读到的连等轮数
        self._start_press_count: int = 0  # 开始挑战已按交互键的次数
        self._start_blank_rounds: int = 0  # 开始挑战提示没了、倒计时还没出的连等轮数
        self._challenge_wait_start: float = 0.0  # 等挑战结束的起始时刻(秒时间戳;0 = 还没开始等)
        self._close_end_rounds: int = 0  # 关结束页已点空白的轮数
        self._loot_press_count: int = 0  # 开战利品已按交互键的次数
        self._loot_wait_rounds: int = 0  # 开战利品提示还没变化的连等轮数
        self._enter_press_count: int = 0  # 进门已按交互键的次数
        self._last_hint_text: str = ''  # 最后看到的交互提示文字(失败状态用)
        self._last_remaining_text: str = ''  # 最后读到的剩余时间(失败状态用)

    @operation_node(name='区域开始前', is_start_node=True)
    def before_region(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=[EXPLORE_SCREEN])
        if screen_name is not None:
            # 层的类型现读一次交进结果(读不出为空串,不挡这一层接着走)
            self._level_type = read_region_type(self.ctx, screen) or ''
            # 起点做到一半的两种(规范 G37):挑战已在倒计时、人已站在醒着的
            # 门前——报失败,一次按键、一步走动都没有
            if is_challenge_running(self.ctx, screen):
                return self._fail_with_evidence(
                    DivUniRunAdventureRegion.STATUS_HALF_DONE_RUNNING,
                    DivUniRunAdventureRegion.STATUS_HALF_DONE_RUNNING,
                    '区域开始前失败')
            text = read_area_text(self.ctx, screen, EXPLORE_SCREEN, AREA_INTERACT_TEXT)
            if str_utils.find_by_lcs(text, '随意门', percent=0.7):
                return self._fail_with_evidence(
                    DivUniRunAdventureRegion.STATUS_HALF_DONE_AT_DOOR,
                    DivUniRunAdventureRegion.STATUS_HALF_DONE_AT_DOOR,
                    '区域开始前失败')
            return self.round_success(status=DivUniRunAdventureRegion.STATUS_START_OK)
        # 「挑战结束」页先认(它的关闭文字与说明弹窗的上下只差二十来像素,
        # 先认弹窗会把它当弹窗关掉);起点在结束页报失败、不动(规范 G37)
        if self._is_challenge_end_page(screen):
            return self._fail_with_evidence(
                DivUniRunAdventureRegion.STATUS_HALF_DONE_END_PAGE,
                DivUniRunAdventureRegion.STATUS_HALF_DONE_END_PAGE,
                '区域开始前失败')
        # 说明类弹窗(进站的两层弹窗、面具升级)没有独有画面标志,按画面组
        # 逐张认「点击空白处关闭」文字;入口认出就先关掉,不用人先点
        if find_notice_screen(self, screen) is not None:
            # 层类型照对局探索那一支也读一次:弹窗不盖左上角时读得出,盖着
            # 读不出为空串,不挡这一层接着走
            self._level_type = read_region_type(self.ctx, screen) or ''
            return self.round_success(status=DivUniRunAdventureRegion.STATUS_START_OK)
        self._start_waits += 1
        if self._start_waits > DivUniRunAdventureRegion.START_MAX_WAITS:
            full_name = self.check_and_update_current_screen(screen)
            return self._fail_with_evidence(
                f'起点画面不是冒险站的页面(认出的是「{full_name if full_name else "未认出"}」)',
                '起点画面不是冒险站的页面', '区域开始前失败')
        return self.round_wait(status='起点画面不是冒险站的页面,再看一轮', wait=1)

    @node_from(from_name='区域开始前')
    @node_from(from_name='关说明弹窗', status=STATUS_POPUP_CLOSED)
    @node_from(from_name='关结束页')
    @node_from(from_name='往前走', status=STATUS_WALKED_STEP)
    @node_from(from_name='往箱走', status=STATUS_WALKED_TO_LOOT)
    @node_from(from_name='开战利品', status=STATUS_LOOT_OPENED)
    @operation_node(name='看站点状态')
    def check_station_state(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 只看不动的分发节点,按先后认,认出第一样就停。顺序不能调:结束页先认
        # (它的关闭文字与说明弹窗的上下只错开二十来像素);弹窗盖着对局探索时
        # 底下的标志还认得出,弹窗要先认
        if self._is_challenge_end_page(screen):
            self._mark_recognized()
            self._close_end_rounds = 0
            return self.round_success(status=DivUniRunAdventureRegion.STATUS_END_PAGE_OUT)
        if find_notice_screen(self, screen) is not None:
            self._mark_recognized()
            # 重进关弹窗循环前清零计数(公共函数的计数器跨弹窗串沿用)
            self._popup_state.reset()
            return self.round_success(status=DivUniRunAdventureRegion.STATUS_NOTICE_POPUP)
        if is_challenge_running(self.ctx, screen):
            self._mark_recognized()
            return self.round_success(status=DivUniRunAdventureRegion.STATUS_CHALLENGE_RUNNING)
        # 在不在门前两条任一:键帽模板命中;或「文本-交互对象」读出提示文字
        # ——键帽后面是深色景物时模板认不出(同 DivUniApproachDoor)
        hint_found = self.round_by_find_area(
            screen, EXPLORE_SCREEN, AREA_INTERACT_KEY).is_success
        text = read_area_text(self.ctx, screen, EXPLORE_SCREEN, AREA_INTERACT_TEXT)
        if text != '':
            self._last_hint_text = text
            self._hint_miss_waits = 0
        if str_utils.find_by_lcs(text, '随意门', percent=0.7):
            self._mark_recognized()
            self._reached_door = True
            return self.round_success(status=DivUniRunAdventureRegion.STATUS_AT_DOOR)
        # 「开始挑战」的提示在挑战做完以后不再理会,免得把挑战重新开起来
        if (not self._challenge_done
                and str_utils.find_by_lcs(text, '开始挑战', percent=0.7)):
            self._mark_recognized()
            return self.round_success(status=DivUniRunAdventureRegion.STATUS_AT_START_LINE)
        if (self._challenge_done and self.open_loot_enabled
                and str_utils.find_by_lcs(text, '普通战利品', percent=0.7)):
            self._mark_recognized()
            return self.round_success(status=DivUniRunAdventureRegion.STATUS_AT_LOOT)
        if hint_found and text == '':
            # 键帽在但文字没读到(识别偶发):自己数连看的轮数,超了统一失败收尾
            self._hint_miss_waits += 1
            if self._hint_miss_waits > DivUniRunAdventureRegion.HINT_TEXT_MAX_WAITS:
                return self._fail_with_evidence(
                    '右下角有交互提示,文字连续几轮没读到',
                    '交互提示的文字没读到', '看站点状态失败')
            return self.round_wait(status='交互键帽在但提示文字未读到', wait=0.5)
        if is_in_explore(self.ctx, screen):
            self._mark_recognized()
            if not self._challenge_done:
                return self.round_success(status=DivUniRunAdventureRegion.STATUS_GO_FIND_START_LINE)
            if (self.open_loot_enabled and not self._loot_opened
                    and self._loot_walk_steps < DivUniRunAdventureRegion.MAX_LOOT_WALK_STEPS):
                return self.round_success(status=DivUniRunAdventureRegion.STATUS_GO_FIND_LOOT)
            return self.round_success(status=DivUniRunAdventureRegion.STATUS_GO_FIND_DOOR)
        # 以上都不是:等一轮再看;连等到封顶失败
        self._unknown_waits += 1
        if self._unknown_waits > DivUniRunAdventureRegion.UNKNOWN_MAX_WAITS:
            full_name = self.check_and_update_current_screen(screen)
            return self._fail_with_evidence(
                f'冒险站做到一半停在不认识的画面(认出的是「{full_name if full_name else "未认出"}」)',
                '停在不认识的画面', '看站点状态失败')
        return self.round_wait(status='画面不是冒险站的已知页面,再看一轮', wait=1)

    def _mark_recognized(self) -> None:
        """认出已知画面 = 有进展:连等计数归零。"""
        self._unknown_waits = 0

    def _is_challenge_end_page(self, screen: MatLike) -> bool:
        """「挑战结束」页的画面级判定:标题和关闭文字都在(单锚会与别的
        画面同位形近互判)。"""
        return (self.round_by_find_area(
            screen, CHALLENGE_END_SCREEN, AREA_END_TITLE).is_success
            and self.round_by_find_area(
                screen, CHALLENGE_END_SCREEN, AREA_END_CLOSE_MARK).is_success)

    def _read_remaining_text(self) -> str:
        """读倒计时数字(只写日志和失败状态用)。"""
        return read_area_text(self.ctx, self.last_screenshot,
                              EXPLORE_SCREEN, AREA_REMAINING_READOUT)

    def _done_list(self) -> list[str]:
        """这一层做成了的各条(规范 G33 的第三样),data 与失败状态后半句共用。"""
        done: list[str] = []
        if self._challenge_done:
            done.append('挑战做完了')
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

    def _region_result(self, failed_text: str | None = None) -> DivUniRegionResult:
        """汇总这一层的三样结果(规范 G36):成功时没做成的事为空,失败时
        由调用方传入失败那一刻没做成的那个动作(failed 不带状态后半句)。"""
        return DivUniRegionResult(
            level_type=self._level_type,
            done=self._done_list(),
            failed=[failed_text] if failed_text else [],
        )

    def _fail_with_evidence(self, fail_status: str, failed_text: str,
                            prefix: str) -> OperationRoundResult:
        """失败出口的统一收尾(规范 G33):状态文字拼已做成后半句、存一张
        截图、文件名进日志、data 带三样(failed 不带后半句)。"""
        status = fail_status + self._done_suffix()
        file_name = self.save_screenshot(prefix=prefix)
        log.info('%s 失败(%s),存图 %s', self.display_name, status, file_name)
        return self.round_fail(status=status,
                               data=self._region_result(failed_text))

    @node_from(from_name='看站点状态', status=STATUS_END_PAGE_OUT)
    @node_from(from_name='等挑战结束', status=STATUS_END_PAGE_OUT)
    @operation_node(name='关结束页')
    def close_end_page(self) -> OperationRoundResult:
        # 进这个节点时记下「挑战做完了」:此后不再理会「开始挑战」提示,
        # 看站点状态改走门 / 战利品箱的路(幂等,重入重复置值无害)
        self._challenge_done = True
        self._close_end_rounds += 1
        if self._close_end_rounds > DivUniRunAdventureRegion.MAX_CLOSE_END_ROUNDS:
            return self._fail_with_evidence('点了 5 轮空白,挑战结束页还在',
                                            '挑战结束页没关掉', '关结束页失败')
        # 点空白(纯定位区恒点成功),直到「挑战结束」标题消失才算成功
        return self.round_by_find_and_click_area(
            self.last_screenshot, CHALLENGE_END_SCREEN, AREA_END_CLOSE_CLICK,
            pre_delay=0.3, success_wait=1, retry_wait=1,
            until_not_find_all=[(CHALLENGE_END_SCREEN, AREA_END_TITLE)])

    @node_from(from_name='看站点状态', status=STATUS_NOTICE_POPUP)
    @operation_node(name='关说明弹窗')
    def close_popup(self) -> OperationRoundResult:
        result = close_notice_popup(self, self.last_screenshot, self._popup_state)
        if result.is_fail:
            return self._fail_with_evidence(
                f'说明弹窗关不完({result.status})', '说明弹窗没关完', '关说明弹窗失败')
        return result

    @node_from(from_name='看站点状态', status=STATUS_CHALLENGE_RUNNING)
    @node_from(from_name='开始挑战', status=STATUS_CHALLENGE_STARTED)
    @operation_node(name='等挑战结束')
    def wait_challenge_end(self) -> OperationRoundResult:
        screen = self.last_screenshot
        if self._challenge_wait_start == 0.0:
            self._challenge_wait_start = time.time()
        if self._is_challenge_end_page(screen):
            self._close_end_rounds = 0
            return self.round_success(
                status=DivUniRunAdventureRegion.STATUS_END_PAGE_OUT,
                wait=DivUniRunAdventureRegion.END_PAGE_FADE_WAIT)
        self._last_remaining_text = self._read_remaining_text()
        elapsed = time.time() - self._challenge_wait_start
        if elapsed > self.max_challenge_seconds:
            readout = self._last_remaining_text if self._last_remaining_text else '没读到'
            return self._fail_with_evidence(
                f'挑战没结束:等了 {int(elapsed)} 秒还没出「挑战结束」页'
                f'(最后读到的剩余时间 {readout})',
                '挑战没等到结束', '等挑战失败')
        return self.round_wait(status='挑战还没结束,继续等', wait=2)

    @node_from(from_name='看站点状态', status=STATUS_AT_START_LINE)
    @operation_node(name='开始挑战')
    def start_challenge(self) -> OperationRoundResult:
        screen = self.last_screenshot
        if is_challenge_running(self.ctx, screen):
            log.info('%s 挑战开始的标志出现,挑战已开始', self.display_name)
            return self.round_success(status=DivUniRunAdventureRegion.STATUS_CHALLENGE_STARTED)
        text = read_area_text(self.ctx, screen, EXPLORE_SCREEN, AREA_INTERACT_TEXT)
        if text != '':
            self._last_hint_text = text
        if str_utils.find_by_lcs(text, '开始挑战', percent=0.7):
            self._start_press_count += 1
            if self._start_press_count > DivUniRunAdventureRegion.MAX_START_PRESSES:
                return self._fail_with_evidence(
                    f'按了 {DivUniRunAdventureRegion.MAX_START_PRESSES} 次交互键挑战没开始'
                    f'(「F 开始挑战」还在)',
                    '挑战没开始成', '开始挑战失败')
            # 起点线是 3D 场景里的一排星点,不是屏上的按钮,开始只有交互键
            # (同 DivUniEnterDoor 按交互键的先例)
            self.ctx.controller.interact(interact_type=SrPcController.MOVE_INTERACT_TYPE)
            return self.round_wait(status='已按交互键,等挑战开始', wait=1.5)
        # 提示没了、「剩余时间」或「第N轮」还没出:等一轮;连等到封顶失败
        self._start_blank_rounds += 1
        if self._start_blank_rounds >= DivUniRunAdventureRegion.START_BLANK_MAX_ROUNDS:
            return self._fail_with_evidence(
                '按了交互键以后等了 5 轮,既没有「剩余时间」或「第N轮」也没有「F 开始挑战」',
                '挑战没开始成', '开始挑战失败')
        return self.round_wait(status='提示没了,等「剩余时间」或「第N轮」出现,再看一轮', wait=1)

    @node_from(from_name='看站点状态', status=STATUS_GO_FIND_START_LINE)
    @operation_node(name='往前走')
    def walk_forward(self) -> OperationRoundResult:
        self._walk_steps += 1
        if self._walk_steps > DivUniRunAdventureRegion.MAX_WALK_STEPS:
            hint = (f'「{self._last_hint_text}」'
                    if self._last_hint_text else '一路没有提示')
            return self._fail_with_evidence(
                f'没找到挑战起点线:往前走满 {DivUniRunAdventureRegion.MAX_WALK_STEPS} 步'
                f'也没出「F 开始挑战」(最后看到的提示:{hint})',
                '没找到挑战起点线', '找起点线失败')
        # 3D 场景走路没有屏上控件,只能按住方向键(模拟宇宙楼层移动同一做法)
        self.ctx.controller.move('w', DivUniRunAdventureRegion.WALK_STEP_SECONDS)
        return self.round_success(status=DivUniRunAdventureRegion.STATUS_WALKED_STEP,
                                  wait=DivUniRunAdventureRegion.WALK_SETTLE_WAIT)

    @node_from(from_name='看站点状态', status=STATUS_GO_FIND_LOOT)
    @operation_node(name='往箱走')
    def walk_to_loot(self) -> OperationRoundResult:
        # 关掉结束页后人物面朝门,箱子在门左前方:朝门的方向走(同往前走)
        self.ctx.controller.move('w', DivUniRunAdventureRegion.WALK_STEP_SECONDS)
        self._loot_walk_steps += 1
        return self.round_success(status=DivUniRunAdventureRegion.STATUS_WALKED_TO_LOOT,
                                  wait=DivUniRunAdventureRegion.WALK_SETTLE_WAIT)

    @node_from(from_name='看站点状态', status=STATUS_AT_LOOT)
    @operation_node(name='开战利品')
    def open_loot(self) -> OperationRoundResult:
        screen = self.last_screenshot
        text = read_area_text(self.ctx, screen, EXPLORE_SCREEN, AREA_INTERACT_TEXT)
        if text != '':
            self._last_hint_text = text
        if not str_utils.find_by_lcs(text, '普通战利品', percent=0.7):
            self._loot_opened = True
            return self.round_success(status=DivUniRunAdventureRegion.STATUS_LOOT_OPENED)
        self._loot_wait_rounds += 1
        if self._loot_wait_rounds > DivUniRunAdventureRegion.LOOT_MAX_WAIT_ROUNDS:
            return self._fail_with_evidence('按了交互键以后等了 5 轮,提示还是没变',
                                            '普通战利品箱没开成', '开战利品失败')
        self._loot_press_count += 1
        if self._loot_press_count > DivUniRunAdventureRegion.MAX_LOOT_PRESSES:
            return self._fail_with_evidence('按了 3 次交互键普通战利品箱没开',
                                            '普通战利品箱没开成', '开战利品失败')
        # 箱子是 3D 场景里的东西,不是屏上的按钮,开箱只有交互键(同进门先例)
        self.ctx.controller.interact(interact_type=SrPcController.MOVE_INTERACT_TYPE)
        return self.round_wait(status='已按交互键,等提示变化', wait=1.5)

    @node_from(from_name='看站点状态', status=STATUS_GO_FIND_DOOR)
    @operation_node(name='走到门前')
    def approach_door(self) -> OperationRoundResult:
        sub_op = DivUniApproachDoor(self.ctx)
        op_result = sub_op.execute()
        if op_result.success:
            self._reached_door = True
            return self.round_success(status=op_result.status)
        return self._fail_with_evidence(
            f'挑战做完了但没走到随意门前:{op_result.status}',
            f'没走到随意门前({op_result.status})', '走到门前失败')

    @node_from(from_name='看站点状态', status=STATUS_AT_DOOR)
    @node_from(from_name='走到门前', status=STATUS_AT_DOOR)
    @node_from(from_name='进门', status=STATUS_REPRESS)
    @operation_node(name='进门')
    def enter_doorway(self) -> OperationRoundResult:
        screen = self.last_screenshot
        floor_gone = not self.round_by_find_area(
            screen, EXPLORE_SCREEN, AREA_FLOOR_TYPE).is_success
        if floor_gone and self._enter_press_count > 0:
            # 「楼层类型」消失 = 进入下一站的加载动画已开始,这一站完结;
            # 没按过交互键时这一帧漏认不算到终点,照按键那一段按一次
            return self.round_success(status=DivUniRunAdventureRegion.STATUS_ENTERED_NEXT,
                                      data=self._region_result())
        self._enter_press_count += 1
        if self._enter_press_count > DivUniRunAdventureRegion.MAX_ENTER_PRESSES:
            return self._fail_with_evidence(
                f'按了 {DivUniRunAdventureRegion.MAX_ENTER_PRESSES} 次随意门没反应',
                '随意门没按动', '进门失败')
        # 随意门立在 3D 场景里,不是屏上的按钮,入口只有交互键
        # (同 DivUniEnterDoor 按交互键的先例)
        self._door_pressed = True
        self.ctx.controller.interact(interact_type=SrPcController.MOVE_INTERACT_TYPE)
        return self.round_success(status=DivUniRunAdventureRegion.STATUS_REPRESS,
                                  wait=DivUniRunAdventureRegion.ENTER_SETTLE_WAIT)
