from typing import ClassVar

from cv2.typing import MatLike

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils import str_utils
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    ALIGN_TOLERANCE_PX,
    EXPLORE_SCREEN,
    SCREEN_CENTER_X,
    EventFrame,
    find_event_frames,
    find_pink_door,
    is_against_door,
    is_in_explore,
    read_area_text,
    which_event_page,
)
from sr_od.context.sr_context import SrContext
from sr_od.context.sr_pc_controller import SrPcController
from sr_od.operations.sr_operation import SrOperation

#: 对局探索右下角的交互提示(键帽模板 + 提示对象文字,都是画面档现成区域)
AREA_INTERACT_KEY: str = '提示-交互键'
AREA_INTERACT_TEXT: str = '文本-交互对象'


class DivUniApproachEventFrame(SrOperation):
    """在差分宇宙事件站的对局探索里找一个没做完的事件画框,走到它跟前按
    交互键,直到事件页出来。一个画框调一次。
    做法:不转镜头(层操作单元规范 G4),每走一步(按方向键 0.3 秒)看一次右下角
    的交互提示,出「F 事件」就按交互键。找画框只认 find_event_frames
    (div_uni_run_utils):识别模型的事件画框类训出来以前它恒交空列表,这时
    走只靠提示的走法(规范 §5.2)——
    probe_only=False(人在出生点、第一次找):先按当前朝向直走;走到门旁(门板框
    占满搜索区高度,或走满 24 步)还没出提示,后退 3 步,再左右各横移试探 8 步;
    probe_only=True(做完一件事以后再找;实机做完事件以后人多半已被游戏放到
    离门约 4 米处,做完最后一个事件时也见过一次人站在原地):不直走,后退 1 步,
    再左右各横移试探 8 步。两侧都没有「F 事件」就是「这排没有了」。
    横移时人物会转过身面朝移动的方向:画框在那个方向上时提示自己会出来,所以
    横移途中每一步照样读提示。find_event_frames 交出位置框以后多走一条对齐
    的分支:横移到最左的那个画框落在画面正中(偏差不超过 60 像素),再往前走;
    连续横移 12 步还没对准就不再对齐,这次找画框里改走只靠提示的走法。
    起点:差分宇宙-探索(人在这一站里任意位置)。画面停在三张事件页上不是起点,
    在它上面发起会起点判定失败、不点任何东西。
    终点四种成功:「已按交互键,事件页出来了」(人在事件页上,接着调
    DivUniDoEventPage);「右下角是「随意门」提示,门已经醒了」(没有要做的
    画框,接着调 DivUniEnterDoor);「站到了战利品箱前」(没有按键,开箱归
    调用方);「这排没有了」(人停在门旁横移试探回到中线的地方,接着调
    DivUniApproachDoor)。
    副作用:按了交互键就进了事件页,事件页里选了什么不可逆(归 DivUniDoEventPage);
    右下角是「随意门」「战利品」或别的名字时一次键都不按。人物位置变了。
    失败时人停在哪:都停在对局探索里(起点在事件页上的那条停在事件页),镜头
    没转过。失败状态:
    - 「起点不对，人已经停在事件页上(「X」)…」:画面停在三张事件页之一;
    - 「起点不对，应在差分宇宙-探索(认出的是「X」)」:开始时不在对局探索;
    - 「找事件画框超时，共 75 轮(最后看到的提示:…)」:总轮数封顶;
    - 「右下角有交互提示，文字连续 3 轮没读到」:键帽认出、名字连几轮读不出;
    - 「找画框途中离开了对局探索(认出的是「X」)」:走的路上弹了别的画面;
    - 「对准了画框往前走满 24 步也没出「F 事件」」:只在 find_event_frames 交出
      位置框以后才会出现;
    - 「按了 3 次交互键事件页没出来(「F 事件」还在)」;
    - 「按了交互键以后停在不认识的画面(认出的是「X」)」「按了交互键以后
      「F 事件」提示没了，人还在对局探索」。
    耗时:一框站从出生点直走约 8~15 秒(第 7~12 步出提示,一步约 1 秒);
    probe_only=True 约 30~35 秒(33 步);直走走到门旁再两侧试到头约 60 秒。
    经项目服务跑要用不等待结果的方式发起(block=false),再用 get_run_status
    取结果。

    :param probe_only: 要不要跳过直走。False(默认)先按当前朝向直走,走到门旁
        再左右横移试探,人在出生点、第一次找画框时用;True 不直走,后退一步
        就左右横移试探,做完一件事以后再找时用(那时人已被游戏放到离门约
        4 米处,直走会走过头)。
    """

    #: 找画框循环的路由状态:右下角出了「F 事件」提示,转「按交互键」节点
    STATUS_AT_FRAME: ClassVar[str] = '右下角出了「F 事件」提示'
    #: 成功收场状态:已按交互键,事件页出来了(收场时状态文字带页面名)
    STATUS_EVENT_PAGE_OUT: ClassVar[str] = '已按交互键，事件页出来了'
    #: 成功收场状态:右下角是「随意门」提示,门已经醒了,没有要做的画框
    STATUS_DOOR_AWAKE: ClassVar[str] = '右下角是「随意门」提示，门已经醒了，没有要做的画框'
    #: 成功收场状态:站到了战利品箱前,没有按交互键(开箱归调用方)
    STATUS_AT_LOOT: ClassVar[str] = '站到了战利品箱前(「丰厚战利品」)，没有按交互键'
    #: 成功收场状态:这排没有了(收场时状态文字带怎么到的门旁和两侧试探结果)
    STATUS_NOTHING_LEFT: ClassVar[str] = '这排没有了'

    #: 直走阶段的标记值(实例属性 _phase 的取值)
    PHASE_WALK: ClassVar[str] = 'walk'
    #: 后退阶段的标记值(实例属性 _phase 的取值)
    PHASE_BACK: ClassVar[str] = 'back'
    #: 横移试探阶段的标记值(实例属性 _phase 的取值)
    PHASE_PROBE: ClassVar[str] = 'probe'

    #: 起点判定连等封顶(轮)。同 DivUniDoEventPage.START_MAX_WAITS
    START_MAX_WAITS: ClassVar[int] = 3
    #: 找画框的总轮数封顶。最多是 24 步直走 + 3 步后退 + 32 步横移 = 59 轮,
    #: 加上读不到提示、画面切换的等待,留 16 轮余量
    MAX_ROUNDS: ClassVar[int] = 75
    #: 往前走一步按住前进键多久(秒)。实机直走序列都是 0.3 秒一步;一步约
    #: 0.6~0.8 米,比提示出的范围(约 1.5~2 米)小,不会跨过去
    WALK_STEP_SECONDS: ClassVar[float] = 0.3
    #: 走完一步等画面稳定(秒)。同 DivUniApproachDoor 贴门往前走后的等待
    WALK_SETTLE_WAIT: ClassVar[float] = 0.3
    #: 直走步数封顶。一框站折成 0.3 秒一步在第 7~12 步出提示,门在画框后面,
    #: 留了一倍余量
    MAX_WALK_STEPS: ClassVar[int] = 24
    #: 后退一步按多久(秒)。层操作单元规范 G17 记下的现成值(按 0.3 秒退一步,
    #: 事件画框和醒着的门的提示就没了)
    BACK_STEP_SECONDS: ClassVar[float] = 0.6
    #: 直走到了门旁以后后退几步。初值:后退一步实际走多远、退 3 步停在哪
    #: 没有实机数据,实机标定
    BACK_STEPS_FROM_DOOR: ClassVar[int] = 3
    #: probe_only=True 时后退几步
    BACK_STEPS_PROBE: ClassVar[int] = 1
    #: 横移一步按多久(秒)。实机横移序列是 0.3 秒一步
    SIDE_STEP_SECONDS: ClassVar[float] = 0.3
    #: 每一侧横移几步。实机量到:左边的画框 1~2 步就到,右边的画框有一站正好
    #: 第 6 步才到、另一站 6 步够不着;横移一步门板在画面里挪 48~70 像素,取 8
    PROBE_STEPS_PER_SIDE: ClassVar[int] = 8
    #: 对齐横移一步按多久(秒)。实机量到按住时长 0.15/0.3/0.6 秒挪动的像素
    #: 约 1:2:4(目读粗值),对齐容差 60 像素,取最小的档
    ALIGN_STEP_SECONDS: ClassVar[float] = 0.15
    #: 连续对齐横移几步还没对准就不再对齐。用满以后不报失败,退回只靠提示
    #: 的走法;初值,要等识别模型的事件画框类才验得到
    MAX_ALIGN_STEPS: ClassVar[int] = 12
    #: 按交互键以后等事件页出来(秒)。同 DivUniEnterDoor.INTERACT_SETTLE_WAIT
    INTERACT_SETTLE_WAIT: ClassVar[float] = 1.5
    #: 交互键封顶(次)。同 DivUniEnterDoor.MAX_REPRESS
    MAX_INTERACT_PRESSES: ClassVar[int] = 3
    #: 键帽在、名字连着几轮读不到就失败(轮)。同
    #: DivUniRunAdventureRegion.HINT_TEXT_MAX_WAITS
    HINT_TEXT_MAX_WAITS: ClassVar[int] = 3
    #: 按了交互键以后等事件页的连等封顶(轮)
    PAGE_MAX_WAITS: ClassVar[int] = 5
    #: 连着几轮不在对局探索判离开(轮)。同 DivUniApproachDoor.LEFT_EXPLORE_ROUNDS
    LEFT_EXPLORE_ROUNDS: ClassVar[int] = 2

    def __init__(self, ctx: SrContext, probe_only: bool = False):
        """
        :param ctx: 上下文
        :param probe_only: 要不要跳过直走(类说明)
        """
        SrOperation.__init__(self, ctx, op_name='差分宇宙 走到事件画框跟前按交互键')
        self.probe_only: bool = probe_only  # 要不要跳过直走(类说明)
        # 循环节点的计数器在构造时初始化、节点里累加(框架每轮重跑整个节点函数)
        # 现在所处阶段:probe_only=True 从后退起步,否则从直走起步;对齐分支只在
        # 交出位置框的那几轮插进来,位置框没了回到原阶段接着走,阶段不动
        self._phase: str = (DivUniApproachEventFrame.PHASE_BACK if probe_only
                            else DivUniApproachEventFrame.PHASE_WALK)
        self._rounds: int = 0  # 找画框总轮数(找画框节点每轮加 1,超过 MAX_ROUNDS 失败)
        self._start_waits: int = 0  # 起点判定连等未认出的轮数(认出对局探索或事件页即不再用)
        self._left_explore_rounds: int = 0  # 连着几轮不在对局探索(回到对局探索清零)
        self._hint_miss_waits: int = 0  # 键帽在、提示文字连着几轮没读到(读到名字就清零)
        self._walk_steps: int = 0  # 已直走的步数(含对齐分支里往前走的;各分支按它收场)
        self._back_steps_left: int = 0  # 还要后退的步数(转入后退阶段时按模式置)
        self._probe_steps: int = 0  # 横移试探已走的步数(三段共 8+16+8=32 步,走完收场)
        self._align_steps: int = 0  # 连续对齐横移的步数(对准清零;用满置 _align_give_up)
        # 对齐已让过步:这次找画框里不再走对齐分支;一个画框调一次、每次现造,不用清
        self._align_give_up: bool = False
        self._interact_presses: int = 0  # 按交互键节点已按的次数(超过 MAX_INTERACT_PRESSES 失败)
        self._page_waits: int = 0  # 按了交互键以后等事件页的连等轮数(再按交互键时清零)
        self._last_hint_text: str = ''  # 最后读到的提示文字(失败状态「最后看到的提示」用)
        # 怎么走到「这排没有了」的记录(收场文字用):直走模式在后退阶段转入时
        # 记「直走 N 步到门旁」或「直走走满 24 步」,probe_only 模式构造时记
        self._how_arrived: str = (f'后退 {DivUniApproachEventFrame.BACK_STEPS_PROBE} 步'
                                  if probe_only else '')

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=[EXPLORE_SCREEN])
        if screen_name == EXPLORE_SCREEN:
            return self.round_success(status='在对局探索')
        # 画面停在三张事件页上是 DivUniDoEventPage 的起点:在这里发起会重复做
        # 事件,报失败、不点任何东西
        page = which_event_page(self.ctx, screen)
        if page is not None:
            return self._fail(
                f'起点不对，人已经停在事件页上(「{page}」)，本操作单元从对局探索发起')
        self._start_waits += 1
        if self._start_waits > DivUniApproachEventFrame.START_MAX_WAITS:
            full_name = self.check_and_update_current_screen(screen)
            return self._fail(
                f'起点不对，应在差分宇宙-探索(认出的是「{full_name if full_name else "未认出"}」)')
        return self.round_wait(status='起点画面不是对局探索,再看一轮', wait=1)

    @node_from(from_name='起点判定')
    @operation_node(name='找画框')
    def find_frame(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 第 0 件:数轮数(轮数自己数,不靠节点的重试预算报失败)
        self._rounds += 1
        if self._rounds > DivUniApproachEventFrame.MAX_ROUNDS:
            hint = self._last_hint_text if self._last_hint_text else '一路没有提示'
            return self._fail(
                f'找事件画框超时，共 {DivUniApproachEventFrame.MAX_ROUNDS} 轮(最后看到的提示:{hint})')
        # 第 1 件:人还在对局探索吗(画面切换中的一瞬连看一轮,连续不在才判离开)
        if not is_in_explore(self.ctx, screen):
            self._left_explore_rounds += 1
            if self._left_explore_rounds >= DivUniApproachEventFrame.LEFT_EXPLORE_ROUNDS:
                full_name = self.check_and_update_current_screen(screen)
                return self._fail(
                    f'找画框途中离开了对局探索(认出的是「{full_name if full_name else "未认出"}」)')
            return self.round_wait(status='画面离开对局探索,再确认一轮', wait=0.5)
        self._left_explore_rounds = 0
        # 第 2 件:读右下角的提示,按先后分流(提示跟人物的面朝方向走,横移途中
        # 照样读:画框在移动方向上时提示自己会出来)
        hint_found = self.round_by_find_area(
            screen, EXPLORE_SCREEN, AREA_INTERACT_KEY).is_success
        text = read_area_text(self.ctx, screen, EXPLORE_SCREEN, AREA_INTERACT_TEXT)
        if text != '':
            self._last_hint_text = text
            self._hint_miss_waits = 0
        if str_utils.find_by_lcs(text, '事件', percent=0.7):
            return self.round_success(status=DivUniApproachEventFrame.STATUS_AT_FRAME)
        if str_utils.find_by_lcs(text, '随意门', percent=0.7):
            return self.round_success(status=DivUniApproachEventFrame.STATUS_DOOR_AWAKE)
        if '战利品' in text:
            # 战利品不在这里按:开箱会弹「选择奇物」页,是另一件事,归调用方
            return self.round_success(status=DivUniApproachEventFrame.STATUS_AT_LOOT)
        if text == '':
            if hint_found:
                # 键帽在但文字没读到(识别偶发):连着几轮没读到就统一失败收尾
                self._hint_miss_waits += 1
                if self._hint_miss_waits >= DivUniApproachEventFrame.HINT_TEXT_MAX_WAITS:
                    return self._fail(
                        f'右下角有交互提示，文字连续 '
                        f'{DivUniApproachEventFrame.HINT_TEXT_MAX_WAITS} 轮没读到')
                return self.round_wait(status='交互键帽在但提示文字未读到,再看一轮', wait=0.5)
        else:
            # 别的名字不按:按了不认识的东西可能弹出没建档的页面(规范 G24)
            log.info('%s 提示是「%s」,不是要按的名字,不按,接着走',
                     self.display_name, text)
        # 第 3 件:走一步
        frames = find_event_frames(self.ctx, screen)
        if frames and not self._align_give_up:
            return self._align_step(frames)
        return self._phase_step(screen)

    @node_from(from_name='找画框', status=STATUS_AT_FRAME)
    @operation_node(name='按交互键')
    def press_interact(self) -> OperationRoundResult:
        screen = self.last_screenshot
        page = which_event_page(self.ctx, screen)
        if page is not None:
            return self.round_success(
                status=f'{DivUniApproachEventFrame.STATUS_EVENT_PAGE_OUT}(「{page}」)')
        if is_in_explore(self.ctx, screen):
            text = read_area_text(self.ctx, screen, EXPLORE_SCREEN, AREA_INTERACT_TEXT)
            if text != '':
                self._last_hint_text = text
            if str_utils.find_by_lcs(text, '事件', percent=0.7):
                self._page_waits = 0
                self._interact_presses += 1
                if self._interact_presses > DivUniApproachEventFrame.MAX_INTERACT_PRESSES:
                    return self._fail(
                        f'按了 {DivUniApproachEventFrame.MAX_INTERACT_PRESSES} 次交互键'
                        f'事件页没出来(「F 事件」还在)')
                # 画框立在 3D 场景里,不是屏上的按钮;层的场景是立体的,走路没有
                # 画面上的按钮,只能按交互键(层操作单元规范 G4;同 DivUniEnterDoor 先例)
                self.ctx.controller.interact(interact_type=SrPcController.MOVE_INTERACT_TYPE)
                return self.round_wait(status='已按交互键,等事件页出来',
                                       wait=DivUniApproachEventFrame.INTERACT_SETTLE_WAIT)
            # 提示没了或换成了别的字,人还在对局探索:等事件页出来;连等封顶失败
            self._page_waits += 1
            if self._page_waits > DivUniApproachEventFrame.PAGE_MAX_WAITS:
                return self._fail('按了交互键以后「F 事件」提示没了，人还在对局探索')
            return self.round_wait(status='「F 事件」提示没了,等事件页出来,再看一轮', wait=0.5)
        # 不在对局探索、也不是事件页:画面在切换,等一等;连等封顶失败
        self._page_waits += 1
        if self._page_waits > DivUniApproachEventFrame.PAGE_MAX_WAITS:
            full_name = self.check_and_update_current_screen(screen)
            return self._fail(
                f'按了交互键以后停在不认识的画面(认出的是「{full_name if full_name else "未认出"}」)')
        return self.round_wait(status='画面切换中,等事件页出来,再看一轮', wait=0.5)

    def _align_step(self, frames: list[EventFrame]) -> OperationRoundResult:
        """对齐分支(find_event_frames 交出位置框以后才走):横移到最左的画框
        落在画面正中,再往前走。只看位置框的中心,不看提示:提示跟人物的面朝
        方向走,横移途中人物面朝移动的方向,拿提示判对没对上会判错。连续对齐
        步数用满置 _align_give_up,本轮的横移照做,下一轮起改走只靠提示的
        走法,不报失败(退化走法是长期的兜底)。"""
        target = min(frames, key=lambda frame: frame.center_x)
        deviation = target.center_x - SCREEN_CENTER_X
        if abs(deviation) <= ALIGN_TOLERANCE_PX:
            self._align_steps = 0
            if self._walk_steps >= DivUniApproachEventFrame.MAX_WALK_STEPS:
                # 对齐了走到头还没有提示,这一件做不成(层操作单元规范 G15)
                return self._fail(
                    f'对准了画框往前走满 {DivUniApproachEventFrame.MAX_WALK_STEPS} 步'
                    f'也没出「F 事件」')
            self._walk_steps += 1
            # 层的场景是立体的,走路没有画面上的按钮,只能按方向键(层操作单元规范 G4)
            self.ctx.controller.move('w', DivUniApproachEventFrame.WALK_STEP_SECONDS)
            return self.round_wait(
                status=f'画框已对准(偏差 {deviation:+d} 像素),往前走第 {self._walk_steps} 步',
                wait=DivUniApproachEventFrame.WALK_SETTLE_WAIT)
        self._align_steps += 1
        if self._align_steps >= DivUniApproachEventFrame.MAX_ALIGN_STEPS:
            self._align_give_up = True
        direction = 'd' if deviation > 0 else 'a'
        # 层的场景是立体的,走路没有画面上的按钮,只能按方向键(层操作单元规范 G4)
        self.ctx.controller.move(direction, DivUniApproachEventFrame.ALIGN_STEP_SECONDS)
        give_up_note = (';对齐步数用满,下一轮起改走只靠提示的走法'
                        if self._align_give_up else '')
        log.info('%s 最左画框 %s 偏差 %+d 像素,横移对齐第 %d 步%s',
                 self.display_name, target, deviation, self._align_steps, give_up_note)
        return self.round_wait(
            status=f'画框偏差 {deviation:+d} 像素,横移对齐第 {self._align_steps} 步{give_up_note}',
            wait=DivUniApproachEventFrame.WALK_SETTLE_WAIT)

    def _phase_step(self, screen: MatLike) -> OperationRoundResult:
        """没有位置框(或对齐已让过步)时按所处阶段走一步。"""
        if self._phase == DivUniApproachEventFrame.PHASE_WALK:
            return self._walk_step(screen)
        if self._phase == DivUniApproachEventFrame.PHASE_BACK:
            return self._back_step()
        return self._probe_step()

    def _walk_step(self, screen: MatLike) -> OperationRoundResult:
        """直走阶段:贴到门板(门挡人,正对着门走会停在门板上)或走满步数
        (门板可能被挡着、或这张图的光照下颜色认不出)就转后退阶段;否则
        按前进键一步。只有直走阶段认门板:门板的颜色判据不设防,横移试探
        所站的位置上有现成的误认(远处的红色感叹号投影等)。"""
        door = find_pink_door(self.ctx, screen)
        if door is not None and is_against_door(self.ctx, door):
            self._how_arrived = f'直走 {self._walk_steps} 步到门旁'
            self._phase = DivUniApproachEventFrame.PHASE_BACK
            self._back_steps_left = DivUniApproachEventFrame.BACK_STEPS_FROM_DOOR
            log.info('%s %s,后退让开再左右横移试探', self.display_name, self._how_arrived)
            return self.round_wait(status=f'{self._how_arrived},转后退让开',
                                   wait=DivUniApproachEventFrame.WALK_SETTLE_WAIT)
        if self._walk_steps >= DivUniApproachEventFrame.MAX_WALK_STEPS:
            self._how_arrived = f'直走走满 {DivUniApproachEventFrame.MAX_WALK_STEPS} 步'
            self._phase = DivUniApproachEventFrame.PHASE_BACK
            self._back_steps_left = DivUniApproachEventFrame.BACK_STEPS_FROM_DOOR
            log.info('%s %s,后退让开再左右横移试探', self.display_name, self._how_arrived)
            return self.round_wait(status=f'{self._how_arrived},转后退让开',
                                   wait=DivUniApproachEventFrame.WALK_SETTLE_WAIT)
        self._walk_steps += 1
        # 层的场景是立体的,走路没有画面上的按钮,只能按方向键(层操作单元规范 G4)
        self.ctx.controller.move('w', DivUniApproachEventFrame.WALK_STEP_SECONDS)
        return self.round_wait(status=f'直走第 {self._walk_steps} 步',
                               wait=DivUniApproachEventFrame.WALK_SETTLE_WAIT)

    def _back_step(self) -> OperationRoundResult:
        """后退阶段:按后退键一步让开(后退键 0.6 秒是层操作单元规范 G17
        记下的现成值),退够转横移试探阶段。"""
        self._back_steps_left -= 1
        # 层的场景是立体的,走路没有画面上的按钮,只能按方向键(层操作单元规范 G4)
        self.ctx.controller.move('s', DivUniApproachEventFrame.BACK_STEP_SECONDS)
        if self._back_steps_left <= 0:
            self._phase = DivUniApproachEventFrame.PHASE_PROBE
            log.info('%s 后退完成,开始左右横移试探', self.display_name)
            return self.round_wait(status='后退完成,转左右横移试探',
                                   wait=DivUniApproachEventFrame.WALK_SETTLE_WAIT)
        return self.round_wait(status=f'后退让开,还要退 {self._back_steps_left} 步',
                               wait=DivUniApproachEventFrame.WALK_SETTLE_WAIT)

    def _probe_step(self) -> OperationRoundResult:
        """横移试探阶段:先往左 8 步,掉头往右 16 步(走过中线),再回中线
        8 步(步数随常量 PROBE_STEPS_PER_SIDE);三段走完以「这排没有了」收场。
        先往左是一排之内从左开始
        (层操作单元规范 G8);回中线是为了让走到门前的操作单元从门正前方发起。
        横移途中人物转身面朝移动的方向,画框在那个方向上时提示自己会出来,
        每一步照样读提示(找画框节点第 2 件)。"""
        total_steps = DivUniApproachEventFrame.PROBE_STEPS_PER_SIDE * 4  # 8 + 16 + 8
        if self._probe_steps >= total_steps:
            return self.round_success(status=self._nothing_left_status())
        if self._probe_steps < DivUniApproachEventFrame.PROBE_STEPS_PER_SIDE:
            direction = 'a'
        elif self._probe_steps < DivUniApproachEventFrame.PROBE_STEPS_PER_SIDE * 3:
            direction = 'd'
        else:
            direction = 'a'
        self._probe_steps += 1
        # 层的场景是立体的,走路没有画面上的按钮,只能按方向键(层操作单元规范 G4)
        self.ctx.controller.move(direction, DivUniApproachEventFrame.SIDE_STEP_SECONDS)
        return self.round_wait(
            status=f'横移试探第 {self._probe_steps} 步({direction})',
            wait=DivUniApproachEventFrame.WALK_SETTLE_WAIT)

    def _nothing_left_status(self) -> str:
        """「这排没有了」的收场文字:怎么到的门旁 + 两侧各试探几步都没出
        「F 事件」。"""
        return (f'{DivUniApproachEventFrame.STATUS_NOTHING_LEFT}：{self._how_arrived}，'
                f'往左 {DivUniApproachEventFrame.PROBE_STEPS_PER_SIDE} 步、'
                f'再往右 {DivUniApproachEventFrame.PROBE_STEPS_PER_SIDE} 步，'
                f'都没出「F 事件」')

    def _fail(self, status: str) -> OperationRoundResult:
        """失败出口:存图写日志,以传入的状态收场失败;都不按键、不转镜头。"""
        file_name = self.save_screenshot(prefix='找画框失败')
        log.info('%s 失败(%s),存图 %s', self.display_name, status, file_name)
        return self.round_fail(status=status)
