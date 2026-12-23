"""异相仲裁自动战斗并退出:入口分发 → 关简报 → 走近开战 → 等待战斗结束 →
胜利页退出 / 从失败页退回选关,另有超时收尾;七个节点十条边。
起点 = 骑士简报、两个节点画面、战斗中、胜利页、失败页任一屏(接续用);
终点 = 异相仲裁-选关。全程只用自动战斗,进战斗以后不按任何键、不点战斗里的按钮,
「再次挑战」「重新挑战」「继续挑战」一律不点;设计见 `docs/develop/sr_od/application/treasures_lightward/design.md` §10.4。"""
from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING, ClassVar

import numpy as np

from one_dragon.base.operation.operation import Operation
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.base.screen import screen_utils
from one_dragon.base.screen.screen_utils import FindAreaResultEnum
from one_dragon.utils import str_utils
from one_dragon.utils.log_utils import log
from sr_od.application.treasures_lightward.operations.anomaly_arbitration import (
    flow_probe,
)
from sr_od.operations.sr_operation import SrOperation

if TYPE_CHECKING:
    from one_dragon.base.operation.one_dragon_context import OneDragonContext
    from sr_od.context.sr_context import SrContext

_SELECT_SCREEN: str = '异相仲裁-选关'
_KNIGHT_READY_SCREEN: str = '异相仲裁-骑士挑战'
_BRIEF_SCREEN: str = '异相仲裁-骑士简报'
_NODE_SCENE_SCREEN: str = '异相仲裁-节点画面'
_KING_NODE_SCENE_SCREEN: str = '异相仲裁-王棋节点画面'
_VICTORY_SCREEN: str = '异相仲裁-战斗胜利'
_FAIL_SCREEN: str = '异相仲裁-战斗失败'

#: 入口分发的画面集合(两个节点画面都分到 AT_NODE);战斗中也精准认,
#: 认不出时再退回战斗证据(技能动画时两个标签都读不到,单帧不下结论)
_ENTRY_SCREENS: list[str] = [
    _BRIEF_SCREEN,
    _NODE_SCENE_SCREEN,
    _KING_NODE_SCENE_SCREEN,
    flow_probe.BATTLE_SCREEN,
    _VICTORY_SCREEN,
    _FAIL_SCREEN,
]

_STATUS_BY_SCREEN: dict[str, str] = {
    _BRIEF_SCREEN: 'AT_BRIEF',
    _NODE_SCENE_SCREEN: 'AT_NODE',
    _KING_NODE_SCENE_SCREEN: 'AT_NODE',
    flow_probe.BATTLE_SCREEN: 'AT_BATTLE',
    _VICTORY_SCREEN: 'AT_VICTORY',
    _FAIL_SCREEN: 'AT_FAIL',
}

#: 等待自动战斗的等待窗(节点的 timeout_seconds):实测最长一局约 455 秒,
#: 战斗有轮次上限、最坏估约 20 分钟,到点转超时收尾;接着等就重跑本操作单元
_WAIT_BATTLE_TIMEOUT_SECONDS: ClassVar[float] = 1800

#: 操作单元级超时 = 等待窗 + 300 秒,给入口、关简报、开战、退出和收尾留时间
_OP_TIMEOUT_SECONDS: ClassVar[float] = 2100

#: 关闭简报的连点上限
_BRIEF_CLICK_LIMIT: ClassVar[int] = 6

#: 走近开战的发起上限:一轮约 8 秒(前进 2 秒 + 等 5 秒),4 次空转约半分钟退出
_ATTACK_LIMIT: ClassVar[int] = 4

#: 退出结算页的点击上限(两个按钮共用,一次运行从不清零)
_EXIT_CLICK_LIMIT: ClassVar[int] = 6

#: 退出时「没点到」的连续轮数上限(按钮比标题晚出、点完有过渡帧)
_IDLE_ROUND_LIMIT: ClassVar[int] = 8

#: 等待时连续读不到战斗证据的轮数上限(10 秒一轮,至少 2 分钟):
#: 技能动画成串但每串都短,连续 2 分钟什么都不是说明画面停在没料到的地方
_NO_EVIDENCE_ROUND_LIMIT: ClassVar[int] = 12

#: 等待自动战斗的巡看间隔(结算页出现最多晚 10 秒被发现,相对一局 5-8 分钟可忽略)
_WAIT_ROUND_SECONDS: ClassVar[float] = 10

#: 星数没读到时重读一轮的等待(实机 live-12 认出胜利页后约 0.6 秒读星数读空;
#: 星星入场的时长没有存档帧可估,取保守值)
_STAR_READ_WAIT_SECONDS: ClassVar[float] = 2

#: 星数读数的轮数上限(到上限还没读到不拦退出,状态文字提醒到选关屏或骑士挑战屏上看)
_STAR_READ_MAX_ROUNDS: ClassVar[int] = 3

#: 星级槽位的两个标准色(实测:金 RGB(203,146,53),灰 RGB(112,111,144)),
#: 读法 = 每槽取亮像素均值色,离哪个近算哪个;不按金色数色块(底半透明,光效会多数)
_STAR_GOLD_RGB: tuple[int, int, int] = (203, 146, 53)
_STAR_GRAY_RGB: tuple[int, int, int] = (112, 111, 144)
_STAR_BRIGHT_V: int = 120  #: 亮像素阈值(HSV 的 V,即 RGB 三通道最大值)
_STAR_MIN_BRIGHT_PIXELS: int = 30  #: 亮像素少于此算没读到(整槽被盖住)
_STAR_MAX_COLOR_DIST: float = 90.0  #: 离两个标准色都超过它算没读到(被光效盖住之类)


def _read_area_text(ctx: OneDragonContext, screen, screen_name: str, area_name: str) -> str | None:
    """读建档区域内的文字(拼接近识别序的多条结果),读不到返回 None。"""
    area = ctx.screen_loader.get_area(screen_name, area_name)
    if area is None or screen is None:
        return None
    results = ctx.ocr_service.get_ocr_result_list(screen, rect=area.rect, crop_first=False)
    if len(results) == 0:
        return None
    return ''.join(result.data for result in results)


def _normalize_wave_text(text: str) -> str | None:
    """把「现在/总数」结构的波次识别结果修正成规范形,修不出返回 None。

    按项目入口文件 §8 的规矩对结构已知的文本做规则修正,不针对单个串:
    ①斜杠两侧去前导零(实机把「1/1」读成「01/1」);
    ②「/」被读成「1」的还原:整条只剩数字、恰为「个位1个位」时把中间那个「1」
    当斜杠拆开(两侧都是 1-9 的个位;带斜杠的读法优先,还原不了不下猜)。"""
    found = re.search(r'(\d+)\s*/\s*(\d+)', text)
    if found is not None:
        return f'{int(found.group(1))}/{int(found.group(2))}'
    digits = re.sub(r'\D', '', text)
    found = re.fullmatch(r'([1-9])1([1-9])', digits)
    if found is not None:
        return f'{found.group(1)}/{found.group(2)}'
    return None


def _read_wave(ctx: OneDragonContext, screen) -> str | None:
    """读「区域-波次」,修正成「现在/总数」规范形(整条会左右挪,还会带着左边小图标读成别的)。"""
    text = _read_area_text(ctx, screen, flow_probe.BATTLE_SCREEN, '区域-波次')
    if text is None:
        return None
    return _normalize_wave_text(text)


def _read_rounds(ctx: OneDragonContext, screen) -> int | None:
    """读「区域-消耗轮次数」,取数字(0 是合法读数)。"""
    text = _read_area_text(ctx, screen, flow_probe.BATTLE_SCREEN, '区域-消耗轮次数')
    if text is None:
        return None
    return str_utils.get_positive_digits(text, err=None)


def _read_progress(ctx: OneDragonContext, screen) -> str | None:
    """读「区域-棋局进度值」,按「数字%」取。"""
    text = _read_area_text(ctx, screen, flow_probe.BATTLE_SCREEN, '区域-棋局进度值')
    if text is None:
        return None
    found = re.search(r'\d+\s*%', text.replace('％', '%'))
    return found.group(0).replace(' ', '') if found else None


def _read_stars(ctx: OneDragonContext, screen) -> int | None:
    """读胜利页三颗星:每槽取亮像素(V>120)均值色,离金/灰哪个近算哪个;
    某槽亮像素太少或两个色都离得远(被光效盖住之类),整项当没读到,不硬凑。"""
    verdicts: list[bool] = []
    for slot_idx in (1, 2, 3):
        area = ctx.screen_loader.get_area(_VICTORY_SCREEN, f'区域-星级槽{slot_idx}')
        if area is None or screen is None:
            return None
        patch = screen[area.rect.y1:area.rect.y2, area.rect.x1:area.rect.x2].astype(float)
        bright = patch[patch.max(axis=2) > _STAR_BRIGHT_V]
        if len(bright) < _STAR_MIN_BRIGHT_PIXELS:
            return None
        mean = bright.mean(axis=0)
        gold_dist = float(np.abs(mean - np.array(_STAR_GOLD_RGB)).sum())
        gray_dist = float(np.abs(mean - np.array(_STAR_GRAY_RGB)).sum())
        if min(gold_dist, gray_dist) > _STAR_MAX_COLOR_DIST:
            return None
        verdicts.append(gold_dist < gray_dist)
    return sum(verdicts)


def _decide_victory_button(ctx: OneDragonContext, screen) -> str | None:
    """胜利页先认排法,再定点哪个按钮;返回区域名或 None(没点到)。

    「按钮-退出」在两键排法里整段落在「重新挑战」按钮里面、「按钮-返回异相仲裁」
    在三键排法里整段落在「继续挑战」按钮里面,所以两处判断都要整行读全
    (区域相似度 1.0,建档定);读到「返回异相仲裁」就只点它,读到「继续挑战」
    才找「退出」。永不返回重新挑战 / 继续挑战类区域。"""
    if ctx is None or screen is None:
        return None
    if _find_area(ctx, screen, _VICTORY_SCREEN, '按钮-返回异相仲裁'):
        return '按钮-返回异相仲裁'
    if _find_area(ctx, screen, _VICTORY_SCREEN, '按钮-继续挑战'):
        if _find_area(ctx, screen, _VICTORY_SCREEN, '按钮-退出'):
            return '按钮-退出'
        return None
    return None


def _find_area(ctx: OneDragonContext, screen, screen_name: str, area_name: str) -> bool:
    """按建档文字与相似度找区域(胜利页三个按钮都是相似度 1.0,读全了才算)。"""
    return screen_utils.find_area(ctx, screen, screen_name, area_name) == FindAreaResultEnum.TRUE


class TlAaBattle(SrOperation):
    """异相仲裁自动战斗并退出:关掉简报、走近首领开打、等自动战斗打完、从结算页退回选关。全程只用自动战斗,进战斗以后不按任何键。
    起点:异相仲裁-骑士简报、骑士或王棋的节点画面、战斗中、战斗胜利页、战斗失败页,在这几屏的哪一屏都能起跑;终点:异相仲裁-选关。骑士和王棋通用。
    打赢返回成功,状态写成「挑战成功:N 星;战斗中最后读到的消耗轮次 n」;星数没读到时是「挑战成功:没读到 星;…」,这时到选关屏或骑士挑战屏上看星数。打输返回失败,状态第一眼是「战斗失败」,画面同样已经退回选关。打输是挑战结果,不是操作出错,不要自动重新发起挑战。
    不要传 block=True:调用 30 秒就超时、拿不到返回数据,运行照常跑完。用不阻塞的方式发起,再用 get_run_status 等它结束,成绩在状态文字里。
    全程不点「再次挑战」「重新挑战」「继续挑战」。战斗超过 30 分钟没结束就失败退出,不动战斗里的任何东西;还在打就重跑本操作单元接着等。
    跑着的时候看进度只用 get_run_status。不要调实时截图的 analyze_screen:它截图以前会挪鼠标,节点画面里挪鼠标会转视角。一定要看画面,给 analyze_screen 传 move_mouse=False。
    失败了看文案里停在哪一屏:简报、节点画面、战斗中、结算页都能重跑本操作单元接着做。整屏是插画或光效、右上角没有字,多半是战斗里的技能动画,等十几秒重跑,不要建档。

    :param ctx: 上下文
    """

    def __init__(self, ctx: SrContext):
        SrOperation.__init__(self, ctx, op_name='异相仲裁 自动战斗',
                             timeout_seconds=_OP_TIMEOUT_SECONDS)
        self._brief_clicks: int = 0  #: 「区域-空白关闭点」已点次数
        self._attack_times: int = 0  #: 已发起攻击的次数(前进 + 开战各算一次的一轮)
        self._exit_clicks: int = 0  #: 退出结算页的点击数(两个按钮共用,一次运行从不清零)
        self._idle_rounds: int = 0  #: 退出时连续「没点到」的轮数(点成一次清零)
        self._no_evidence_rounds: int = 0  #: 等待时连续既无结算页也无战斗证据的轮数
        self._stars_rounds: int = 0  #: 胜利页星数读数已跑的轮数(读到即停,到上限不拦退出)
        self._stars: int | None = None  #: 这一局的星数(打输、没读到是 None)
        self._last_wave: str | None = None  #: 战斗中最后一次读到的波次,如 '1/2'
        self._last_rounds: int | None = None  #: 战斗中最后一次读到的消耗轮次
        self._last_progress: str | None = None  #: 战斗中最后一次读到的棋局进度,如 '84%'
        self._last_exit_button: str = '按钮-返回异相仲裁'  #: 最近一次点过的退出按钮(失败文案用)
        self._wait_start_time: float | None = None  #: 等待节点第一轮的开始时刻(超时文案用)

    def handle_init(self) -> None:
        """每次 execute 前重置全部计数与读数(操作可重复使用)。"""
        self._brief_clicks = 0
        self._attack_times = 0
        self._exit_clicks = 0
        self._idle_rounds = 0
        self._no_evidence_rounds = 0
        self._stars_rounds = 0
        self._stars = None
        self._last_wave = None
        self._last_rounds = None
        self._last_progress = None
        self._last_exit_button = '按钮-返回异相仲裁'
        self._wait_start_time = None

    def _fail_with_shot(self, node_name: str, message: str) -> OperationRoundResult:
        """失败前存一张当前画面,文件名写进日志(返回空串 = 没存上,不当存上了)。"""
        file_name = self.save_screenshot(prefix=node_name)
        log.info('%s 节点 %s 失败截图: %s', self.display_name, node_name, file_name)
        return self.round_fail(message)

    def _current_screen_display(self) -> str:
        """当前画面的名字(全量搜),认不出写「认不出画面名」;失败文案用。"""
        name = self.check_and_update_current_screen(self.last_screenshot)
        return name if name is not None else '认不出画面名'

    def _take_frame(self):
        """给连看三张取新帧(框架每轮已截一张,这里只在第 2、3 张时再截)。"""
        return self.screenshot()

    def _result_data(self) -> dict:
        """返回数据(键固定四个,读不到给 None 不给空字符串)。"""
        return {
            'stars': self._stars,
            'rounds': self._last_rounds,
            'last_wave': self._last_wave,
            'last_progress': self._last_progress,
        }

    def _win_status_text(self) -> str:
        rounds = self._last_rounds if self._last_rounds is not None else '没读到'
        if self._stars is None:
            return (f'挑战成功：没读到 星，星数到{_SELECT_SCREEN}或'
                    f'{_KNIGHT_READY_SCREEN}屏上看；战斗中最后读到的消耗轮次 {rounds}')
        return f'挑战成功：{self._stars} 星；战斗中最后读到的消耗轮次 {rounds}'

    def _lose_status_text(self) -> str:
        wave = self._last_wave if self._last_wave is not None else '没读到'
        rounds = self._last_rounds if self._last_rounds is not None else '没读到'
        progress = self._last_progress if self._last_progress is not None else '没读到'
        return (f'战斗失败：这是挑战结果，不是操作出错；画面已经退回{_SELECT_SCREEN}；'
                f'不要自动重新发起挑战。战斗中最后读数：波次 {wave}、消耗轮次 {rounds}、'
                f'棋局进度 {progress}')

    def _idle_not_clickable(self, node_name: str, settlement_message: str) -> OperationRoundResult:
        """结算页上这一轮没点到按钮:连续 8 轮转失败。"""
        self._idle_rounds += 1
        if self._idle_rounds >= _IDLE_ROUND_LIMIT:
            return self._fail_with_shot(node_name, settlement_message)
        return self.round_wait(
            f'结算页上没有点到按钮({self._idle_rounds}/{_IDLE_ROUND_LIMIT})', wait=1.5)

    def _idle_off_settlement(self, node_name: str) -> OperationRoundResult:
        """这一轮既不是选关屏也不是结算页:零点击干等,连续 8 轮转失败。"""
        self._idle_rounds += 1
        if self._idle_rounds >= _IDLE_ROUND_LIMIT:
            return self._fail_with_shot(
                node_name,
                f'点了 {self._exit_clicks} 次 {self._last_exit_button}，'
                f'画面停在{self._current_screen_display()}，既不是{_SELECT_SCREEN}也不是结算页；'
                f'认出画面以后，在骑士简报、节点画面、战斗中、结算页就重跑本操作单元')
        return self.round_wait(
            f'不在选关屏也不在结算页({self._idle_rounds}/{_IDLE_ROUND_LIMIT})，零点击等待',
            wait=1.5)

    @operation_node(name='入口分发', is_start_node=True, node_max_retry_times=0)
    def _entry_dispatch(self) -> OperationRoundResult:
        """先做画面级判定认六个起点画面;认不出连看三张(间隔约 3 秒)再下结论,
        有一张读到战斗证据就算在战斗里。全程零点击。"""
        screen = self.last_screenshot
        current = self.check_and_update_current_screen(screen, screen_name_list=_ENTRY_SCREENS)
        if current is None:
            matched, in_battle = flow_probe.probe_three_frames(
                self.ctx, self._take_frame,
                lambda frame: self.check_and_update_current_screen(frame, screen_name_list=_ENTRY_SCREENS),
                screen, _ENTRY_SCREENS)
            if matched is not None:
                current = matched
            elif in_battle:
                return self.round_success('AT_BATTLE', wait=0.5)
            else:
                return self._fail_with_shot(
                    '入口分发',
                    f'连看三张都认不出画面：不在异相仲裁的战斗流程里（骑士简报、节点画面、'
                    f'战斗中、结算页），停在{self._current_screen_display()}。整屏是插画或光效、'
                    f'右上角没有字，多半是战斗里的技能动画：等十几秒重跑 TlAaBattle，不要建档，'
                    f'也不要跑发起挑战。画面上既没有战斗也没有结算页、一局还没发起过，'
                    f'才跑 TlAaLaunchChallenge；它会花挑战次数，打不打由调用方定')
        return self.round_success(_STATUS_BY_SCREEN[current], wait=0.5)

    @node_from(from_name='入口分发', status='AT_BRIEF')
    @operation_node(name='关闭简报', node_max_retry_times=12)
    def _close_briefing(self) -> OperationRoundResult:
        """简报整屏盖住节点画面,点空白关掉;到达证据是节点画面的「面板-查看详情」
        (简报上这块没有它),骑士和王棋的节点画面统一按这一块判。"""
        screen = self.last_screenshot
        if self.round_by_find_area(screen, _NODE_SCENE_SCREEN, '面板-查看详情').is_success:
            return self.round_success('简报已关', wait=1)
        if self._brief_clicks >= _BRIEF_CLICK_LIMIT:
            return self._fail_with_shot(
                '关闭简报',
                f'点了 {self._brief_clicks} 次 区域-空白关闭点，{_NODE_SCENE_SCREEN} 的 '
                f'面板-查看详情 没出现，停在{self._current_screen_display()}')
        result = self.round_by_find_and_click_area(
            screen, _BRIEF_SCREEN, '区域-空白关闭点', pre_delay=0.3, retry_wait=2)
        if result.is_success:
            self._brief_clicks += 1
            return self.round_wait(f'已点空白关闭点({self._brief_clicks})', wait=2)
        return result

    @node_from(from_name='关闭简报')
    @node_from(from_name='入口分发', status='AT_NODE')
    @operation_node(name='走近开战', node_max_retry_times=12)
    def _approach_and_attack(self) -> OperationRoundResult:
        """每轮按住前进键两秒走近、再不带 Alt 点画面中心开战,最多 4 轮;
        「面板-查看详情」消失(左栏被战斗界面替换)才算开起来了。"""
        screen = self.last_screenshot
        if not self.round_by_find_area(screen, _NODE_SCENE_SCREEN, '面板-查看详情').is_success:
            return self.round_success('已离开节点画面', wait=1)
        if self._attack_times >= _ATTACK_LIMIT:
            return self._fail_with_shot(
                '走近开战',
                f'发起了 {_ATTACK_LIMIT} 次攻击都没进战斗，停在节点画面（面板-查看详情 仍在）。'
                f'队伍已经向前走了约 {_ATTACK_LIMIT * 2} 秒，可能走过头。重跑只会继续向前。'
                f'先看画面，首领不在正前方就手动退回去再重跑')
        # 移动键 w:队伍进节点画面时离首领有一段距离,不走近打不着;画面上没有
        # 可点的「前进」控件,走近只能用移动键(手机模拟器对应虚拟摇杆,先走键盘)
        self.ctx.controller.move('w', press_time=2)
        self.ctx.controller.initiate_attack()
        self._attack_times += 1
        return self.round_wait(
            f'已走近并发起攻击({self._attack_times}/{_ATTACK_LIMIT})', wait=5)

    @node_from(from_name='走近开战')
    @node_from(from_name='入口分发', status='AT_BATTLE')
    # 节点超时到点框架返回「执行超时」,沿专门的边转超时收尾认画面写真因
    @operation_node(name='等待战斗结束', node_max_retry_times=12,
                    timeout_seconds=_WAIT_BATTLE_TIMEOUT_SECONDS)
    def _wait_battle_end(self) -> OperationRoundResult:
        """10 秒一轮等自动战斗打完:结算页靠两个判定锚认;战斗中靠战斗证据,
        顺手把波次/轮次/进度记成「最后一次读数」带回去。"""
        screen = self.last_screenshot
        if self._wait_start_time is None:
            self._wait_start_time = time.time()
        current = self.check_and_update_current_screen(
            screen, screen_name_list=[_VICTORY_SCREEN, _FAIL_SCREEN])
        if current == _VICTORY_SCREEN:
            return self.round_success('BATTLE_WON', wait=0.5)
        if current == _FAIL_SCREEN:
            return self.round_success('BATTLE_LOST', wait=0.5)
        if flow_probe.has_battle_evidence(self.ctx, screen):
            self._no_evidence_rounds = 0
            prev = (self._last_wave, self._last_rounds, self._last_progress)
            wave = _read_wave(self.ctx, screen)
            rounds = _read_rounds(self.ctx, screen)
            progress = _read_progress(self.ctx, screen)
            if wave is not None:
                self._last_wave = wave
            if rounds is not None:
                self._last_rounds = rounds
            if progress is not None:
                self._last_progress = progress
            if (wave, rounds, progress) != prev:
                log.info('%s 战斗读数: 波次 %s、消耗轮次 %s、棋局进度 %s',
                         self.display_name, self._last_wave, self._last_rounds,
                         self._last_progress)
            return self.round_wait('战斗进行中', wait=_WAIT_ROUND_SECONDS)
        if self._no_evidence_rounds >= _NO_EVIDENCE_ROUND_LIMIT:
            return self._fail_with_shot(
                '等待战斗结束',
                f'进战斗以后至少 2 分钟既没有结算页、也读不到战斗界面的文字，'
                f'停在{self._current_screen_display()}')
        self._no_evidence_rounds += 1
        return self.round_wait(
            f'既没有结算页也读不到战斗证据({self._no_evidence_rounds}/{_NO_EVIDENCE_ROUND_LIMIT})',
            wait=_WAIT_ROUND_SECONDS)

    @node_from(from_name='等待战斗结束', success=False, status=Operation.STATUS_TIMEOUT)
    @operation_node(name='超时收尾', node_max_retry_times=0)
    def _timeout_wrap_up(self) -> OperationRoundResult:
        """等待窗到点的收尾:连看三张认画面(有一张读到战斗证据就算还在打),
        零点击,按停在哪一屏写真因。"""
        screen = self.last_screenshot
        elapsed = int(time.time() - self._wait_start_time) \
            if self._wait_start_time is not None else int(_WAIT_BATTLE_TIMEOUT_SECONDS)
        readings = (f'波次 {self._last_wave or "没读到"}、'
                    f'消耗轮次 {self._last_rounds if self._last_rounds is not None else "没读到"}、'
                    f'棋局进度 {self._last_progress or "没读到"}')
        matched, in_battle = flow_probe.probe_three_frames(
            self.ctx, self._take_frame,
            lambda frame: self.check_and_update_current_screen(frame, screen_name_list=_ENTRY_SCREENS),
            screen, _ENTRY_SCREENS)
        if in_battle or matched == flow_probe.BATTLE_SCREEN:
            return self.round_fail(
                f'等了 {elapsed} 秒战斗没结束，停在战斗画面；最后读数：{readings}。'
                f'战斗还在打就重跑本操作单元接着等')
        if matched in (_VICTORY_SCREEN, _FAIL_SCREEN):
            file_name = self.save_screenshot(prefix='超时收尾')
            log.info('%s 超时收尾截图: %s', self.display_name, file_name)
            suffix = f'；截图存在{file_name}' if file_name else ''
            return self.round_fail(
                f'等了 {elapsed} 秒才出现结算页，现在在{matched}；重跑本操作单元即可退出{suffix}')
        # 六个流程画面都没认出:全量搜一次把实际画面写进文案,搜不到就是动画/插画帧
        actual = self.check_and_update_current_screen(self._take_frame())
        if actual is not None:
            file_name = self.save_screenshot(prefix='超时收尾')
            log.info('%s 超时收尾截图: %s', self.display_name, file_name)
            suffix = f'；截图存在{file_name}' if file_name else ''
            return self.round_fail(f'等了 {elapsed} 秒没等到结算页，停在{actual}{suffix}')
        file_name = self.save_screenshot(prefix='超时收尾')
        log.info('%s 超时收尾截图: %s', self.display_name, file_name)
        shot_part = f'，截图存在{file_name}' if file_name else ''
        return self.round_fail(
            f'等了 {elapsed} 秒没等到结算页，停在认不出画面名的画面{shot_part}。'
            f'整屏是插画或光效的话，多半是战斗里的技能动画：重跑本操作单元接着等，'
            f'不要建档，也不要跑发起挑战')

    @node_from(from_name='等待战斗结束', status='BATTLE_WON')
    @node_from(from_name='入口分发', status='AT_VICTORY')
    @operation_node(name='胜利页退出', node_max_retry_times=12)
    def _exit_from_victory(self) -> OperationRoundResult:
        """先认排法再点按钮(两键=返回异相仲裁,三键=退出),到选关屏算退出;
        读星数在点退出以前做:没读到按轮重读(实机首帧读空过,星星入场晚于认页),
        到上限还没读到不拦退出。"""
        screen = self.last_screenshot
        current = self.check_and_update_current_screen(
            screen, screen_name_list=[_SELECT_SCREEN, _VICTORY_SCREEN])
        if current == _SELECT_SCREEN:
            return self.round_success(self._win_status_text(), data=self._result_data(), wait=0)
        if current != _VICTORY_SCREEN:
            return self._idle_off_settlement('胜利页退出')
        if self._stars is None and self._stars_rounds < _STAR_READ_MAX_ROUNDS:
            self._stars_rounds += 1
            self._stars = _read_stars(self.ctx, screen)
            log.info('%s 胜利页星数读数(第 %s 轮): %s', self.display_name,
                     self._stars_rounds, self._stars if self._stars is not None else '没读到')
            if self._stars is None and self._stars_rounds < _STAR_READ_MAX_ROUNDS:
                return self.round_wait(
                    f'星数没读到，等 {_STAR_READ_WAIT_SECONDS:g} 秒重读'
                    f'({self._stars_rounds}/{_STAR_READ_MAX_ROUNDS})',
                    wait=_STAR_READ_WAIT_SECONDS)
        if self._exit_clicks >= _EXIT_CLICK_LIMIT:
            return self._fail_with_shot(
                '胜利页退出',
                f'点了 {self._exit_clicks} 次 {self._last_exit_button}，{_SELECT_SCREEN} 没出现，'
                f'停在{_VICTORY_SCREEN}')
        button = _decide_victory_button(self.ctx, screen)
        if button is None:
            stars = self._stars if self._stars is not None else '没读到'
            return self._idle_not_clickable(
                '胜利页退出',
                f'打赢了（{stars} 星），但结算页上没找到可点的 按钮-退出 或 按钮-返回异相仲裁，'
                f'停在这一页；没有点重新挑战和继续挑战')
        result = self.round_by_find_and_click_area(
            screen, _VICTORY_SCREEN, button, pre_delay=0.5, retry_wait=2)
        if not result.is_success:
            return self._idle_not_clickable(
                '胜利页退出',
                f'打赢了（{self._stars if self._stars is not None else "没读到"} 星），'
                f'但结算页上没找到可点的 按钮-退出 或 按钮-返回异相仲裁，停在这一页；'
                f'没有点重新挑战和继续挑战')
        self._exit_clicks += 1
        self._last_exit_button = button
        self._idle_rounds = 0
        return self.round_wait(f'已点{button}({self._exit_clicks})', wait=2)

    @node_from(from_name='等待战斗结束', status='BATTLE_LOST')
    @node_from(from_name='入口分发', status='AT_FAIL')
    @operation_node(name='从失败页退回选关', node_max_retry_times=12)
    def _return_from_fail(self) -> OperationRoundResult:
        """只点「按钮-返回异相仲裁」(「按钮-再次挑战」在它右边 200 多像素,
        按区域名点碰不到),到选关屏后以失败结束——打输是挑战结果,不是操作出错。"""
        screen = self.last_screenshot
        current = self.check_and_update_current_screen(
            screen, screen_name_list=[_SELECT_SCREEN, _FAIL_SCREEN])
        if current == _SELECT_SCREEN:
            return self.round_fail(self._lose_status_text(), data=self._result_data(), wait=0)
        if current != _FAIL_SCREEN:
            return self._idle_off_settlement('从失败页退回选关')
        if self._exit_clicks >= _EXIT_CLICK_LIMIT:
            return self._fail_with_shot(
                '从失败页退回选关',
                f'点了 {self._exit_clicks} 次 按钮-返回异相仲裁，{_SELECT_SCREEN} 没出现，'
                f'停在{_FAIL_SCREEN}')
        result = self.round_by_find_and_click_area(
            screen, _FAIL_SCREEN, '按钮-返回异相仲裁', pre_delay=0.5, retry_wait=2)
        if not result.is_success:
            return self._idle_not_clickable(
                '从失败页退回选关',
                f'在{_FAIL_SCREEN} 上没找到 按钮-返回异相仲裁；没有点再次挑战')
        self._exit_clicks += 1
        self._last_exit_button = '按钮-返回异相仲裁'
        self._idle_rounds = 0
        return self.round_wait(f'已点按钮-返回异相仲裁({self._exit_clicks})', wait=2)
