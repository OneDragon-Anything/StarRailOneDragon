"""异相仲裁发起挑战:入口分发 → 切到目标骑士 → 点「前往挑战」,三个节点三条边。
起点 = 骑士是异相仲裁-骑士挑战屏、王棋是异相仲裁-王棋编队屏;终点 = 异相仲裁-骑士简报。
「前往挑战」每一下都可能消耗一次挑战次数(每关共 3 次),点前的切骑士与判定零消耗;
设计见 `docs/develop/sr_od/application/treasures_lightward/design.md` §10.3。"""
from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.treasures_lightward.operations.anomaly_arbitration import (
    flow_probe,
)
from sr_od.operations.sr_operation import SrOperation

if TYPE_CHECKING:
    from sr_od.context.sr_context import SrContext

_KNIGHT_READY_SCREEN: str = '异相仲裁-骑士挑战'
_KING_TEAM_SCREEN: str = '异相仲裁-王棋编队'
_BRIEF_SCREEN: str = '异相仲裁-骑士简报'

#: 合法关卡取值(构造校验用)
STAGE_OPTIONS: tuple[str, str, str, str] = ('knight_1', 'knight_2', 'knight_3', 'king')

#: 起点画面:骑士走骑士挑战屏,王棋走王棋编队屏
_STAGE_TO_START_SCREEN: dict[str, str] = {
    'knight_1': _KNIGHT_READY_SCREEN,
    'knight_2': _KNIGHT_READY_SCREEN,
    'knight_3': _KNIGHT_READY_SCREEN,
    'king': _KING_TEAM_SCREEN,
}

#: 切骑士的到达证据 = 标题里的序号(整行会被读成半角括号,数字按钮选中态会被场景骗)
_STAGE_TO_TITLE_AREA: dict[str, str] = {
    'knight_1': '标题-骑士一行',
    'knight_2': '标题-骑士二行',
    'knight_3': '标题-骑士三行',
}

_STAGE_TO_KNIGHT_BUTTON: dict[str, str] = {
    'knight_1': '按钮-骑士一',
    'knight_2': '按钮-骑士二',
    'knight_3': '按钮-骑士三',
}

#: 失败文案里给智能体看的关卡名
_STAGE_TO_DISPLAY: dict[str, str] = {
    'knight_1': '骑士（一）',
    'knight_2': '骑士（二）',
    'knight_3': '骑士（三）',
    'king': '王棋',
}

#: 「这一局已经发起过」的探测画面集合(战斗中不精准认,靠战斗证据)
_IN_FLOW_SCREENS: list[str] = [
    _BRIEF_SCREEN,
    '异相仲裁-节点画面',
    '异相仲裁-王棋节点画面',
    '异相仲裁-战斗胜利',
    '异相仲裁-战斗失败',
]


class TlAaLaunchChallenge(SrOperation):
    """发起异相仲裁一个关卡的挑战:切到要打的骑士(王棋不用切),点「前往挑战」,停在骑士简报页。
    起点:打骑士时是异相仲裁-骑士挑战屏,打王棋时是异相仲裁-王棋编队屏;终点:异相仲裁-骑士简报(王棋的简报也用这个画面档)。
    副作用:点「前往挑战」会用掉这个关卡的一次挑战次数,每个关卡只有 3 次。
    到这里还没开打,接着跑 TlAaBattle(从简报页起跑)。「前往挑战」最多点 2 下,两下之间至少隔 13 秒。
    失败了先看文案里停在哪一屏:文案说「这一局已经发起过了」就跑 TlAaBattle,不要再发起;还停在起点画面就处理掉原因重跑。

    :param ctx: 上下文
    :param stage: 打哪个关卡:'knight_1' / 'knight_2' / 'knight_3' 是骑士（一）（二）（三），'king' 是王棋
    """

    #: 切骑士的连点上限(特性说明浮层开着时点数字按钮第一下只收浮层,故放宽到 6)
    _SWITCH_CLICK_LIMIT: ClassVar[int] = 6

    #: 「前往挑战」连点上限(每一下都可能消耗一次挑战次数,严于通用的 6 次)
    _LAUNCH_CLICK_LIMIT: ClassVar[int] = 2

    #: 点完「前往挑战」后的观察轮数:5 轮 × 2 秒加点击轮等待,两次点击至少隔 13 秒
    _LAUNCH_OBSERVE_ROUNDS: ClassVar[int] = 5

    def __init__(self, ctx: SrContext, stage: str):
        SrOperation.__init__(self, ctx, op_name='异相仲裁 发起挑战')
        if stage not in STAGE_OPTIONS:
            raise ValueError(
                f"stage 须为 'knight_1' / 'knight_2' / 'knight_3' / 'king' 之一: {stage}")
        self._stage: str = stage
        self._switch_clicks: int = 0  #: 「按钮-骑士N」已点次数
        self._launch_clicks: int = 0  #: 「按钮-前往挑战」已点次数(一次运行从不清零)
        self._observe_rounds: int = 0  #: 点完前往挑战后的只看不点观察轮剩余数

    def handle_init(self) -> None:
        """每次 execute 前重置点击与观察计数(操作可重复使用)。"""
        self._switch_clicks = 0
        self._launch_clicks = 0
        self._observe_rounds = 0

    @property
    def _ready_status(self) -> str:
        return 'KING_READY' if self._stage == 'king' else 'KNIGHT_READY'

    def _fail_with_shot(self, node_name: str, message: str) -> OperationRoundResult:
        """失败前存一张当前画面,文件名写进日志(返回空串 = 没存上,不当存上了)。"""
        file_name = self.save_screenshot(prefix=node_name)
        log.info('%s 节点 %s 失败截图: %s', self.display_name, node_name, file_name)
        return self.round_fail(message)

    def _current_screen_display(self) -> str:
        """当前画面的名字(全量搜),认不出写「认不出画面名」;失败文案用。"""
        name = self.check_and_update_current_screen(self.last_screenshot)
        return name if name is not None else '认不出画面名'

    def _read_area_text(self, screen_name: str, area_name: str) -> str | None:
        """读建档区域内的文字(拼接近识别序的多条结果),读不到返回 None。"""
        area = self.ctx.screen_loader.get_area(screen_name, area_name)
        if area is None or self.last_screenshot is None:
            return None
        results = self.ctx.ocr_service.get_ocr_result_list(
            self.last_screenshot, rect=area.rect, crop_first=False)
        if len(results) == 0:
            return None
        return ''.join(result.data for result in results)

    @operation_node(name='入口分发', is_start_node=True, node_max_retry_times=0)
    def _entry_dispatch(self) -> OperationRoundResult:
        """认出起点画面就分发;认不出先连看三张分辨「这一局已经发起过」与「不在起点」,
        两种失败文案不同(前者绝不能教智能体回编队屏重新确认)。全程零点击。"""
        screen = self.last_screenshot
        start_screen = _STAGE_TO_START_SCREEN[self._stage]
        if self.check_and_update_current_screen(screen, screen_name_list=[start_screen]) == start_screen:
            return self.round_success(self._ready_status, wait=0.5)
        candidates = [start_screen] + _IN_FLOW_SCREENS
        matched, in_battle = flow_probe.probe_three_frames(
            self.ctx, self._take_frame,
            lambda frame: self.check_and_update_current_screen(frame, screen_name_list=candidates),
            screen, candidates)
        if matched == start_screen:
            return self.round_success(self._ready_status, wait=0.5)
        if matched is not None or in_battle:
            stop_name = matched if matched is not None else flow_probe.BATTLE_SCREEN
            return self._fail_with_shot(
                '入口分发',
                f'这一局已经发起过了，停在{stop_name}；跑 TlAaBattle 接着做，'
                f'不要再发起，也不要回编队屏重新点确认')
        if self._stage == 'king':
            message = (f'不在{_KING_TEAM_SCREEN}（打王棋先到这一屏：选关屏点「入口-王棋」）；'
                       f'实际在{self._current_screen_display()}')
        else:
            message = (f'不在{_KNIGHT_READY_SCREEN}（要打{_STAGE_TO_DISPLAY[self._stage]}先到这一屏：'
                       f'骑士编队屏核对 12 人以后点「按钮-确认」）；实际在{self._current_screen_display()}')
        return self._fail_with_shot('入口分发', message)

    def _take_frame(self):
        """给连看三张取新帧(框架每轮已截一张,这里只在第 2、3 张时再截)。"""
        return self.screenshot()

    @node_from(from_name='入口分发', status='KNIGHT_READY')
    @operation_node(name='切到目标骑士', node_max_retry_times=12)
    def _switch_to_knight(self) -> OperationRoundResult:
        """切到 stage 对应的骑士,到达证据是标题里的序号;没切过去绝不往下走。"""
        screen = self.last_screenshot
        button = _STAGE_TO_KNIGHT_BUTTON[self._stage]
        if self.check_and_update_current_screen(
                screen, screen_name_list=[_KNIGHT_READY_SCREEN]) != _KNIGHT_READY_SCREEN:
            return self._fail_with_shot(
                '切到目标骑士',
                f'切到{_STAGE_TO_DISPLAY[self._stage]}时离开了{_KNIGHT_READY_SCREEN}，'
                f'停在{self._current_screen_display()}')
        if self.round_by_find_area(
                screen, _KNIGHT_READY_SCREEN, _STAGE_TO_TITLE_AREA[self._stage]).is_success:
            return self.round_success(f'已停在{_STAGE_TO_DISPLAY[self._stage]}', wait=0.5)
        if self._switch_clicks >= self._SWITCH_CLICK_LIMIT:
            title_text = self._read_area_text(_KNIGHT_READY_SCREEN, '标题-骑士名') or '没读到'
            return self._fail_with_shot(
                '切到目标骑士',
                f'点了 {self._switch_clicks} 次 {button}，标题仍是{title_text}'
                f'（特性说明浮层开着时，点数字按钮第一下只收起浮层）')
        result = self.round_by_find_and_click_area(
            screen, _KNIGHT_READY_SCREEN, button, pre_delay=0.3, retry_wait=1.5)
        if result.is_success:
            self._switch_clicks += 1
            return self.round_wait(f'已点{button}({self._switch_clicks})', wait=1.5)
        return result

    @node_from(from_name='切到目标骑士')
    @node_from(from_name='入口分发', status='KING_READY')
    @operation_node(name='点前往挑战', node_max_retry_times=12)
    def _launch_challenge(self) -> OperationRoundResult:
        """点「前往挑战」(会花挑战次数):最多 2 下,第二下只在还精准停在起点画面时才点。
        第一下生效后简报整屏盖住起点画面、判定锚零命中,所以「还认得出起点画面」
        说明第一下没有发起,第二下不会造成连发两次。"""
        screen = self.last_screenshot
        if self.check_and_update_current_screen(
                screen, screen_name_list=[_BRIEF_SCREEN]) == _BRIEF_SCREEN:
            return self.round_success('已发起挑战', wait=0)
        if self._launch_clicks > 0 and self._observe_rounds > 0:
            self._observe_rounds -= 1
            return self.round_wait(
                f'等待骑士简报出现(观察轮剩{self._observe_rounds})，只看不点', wait=2)
        if self._launch_clicks >= self._LAUNCH_CLICK_LIMIT:
            return self._fail_with_shot(
                '点前往挑战',
                f'点了 {self._launch_clicks} 次 按钮-前往挑战，{_BRIEF_SCREEN} 没出现，'
                f'停在{self._current_screen_display()}。还停在起点画面、特性说明浮层开着'
                f'就先收起浮层再重跑；在别的画面先跑 TlAaBattle')
        start_screen = _STAGE_TO_START_SCREEN[self._stage]
        if self.check_and_update_current_screen(
                screen, screen_name_list=[start_screen]) == start_screen:
            result = self.round_by_find_and_click_area(
                screen, start_screen, '按钮-前往挑战', pre_delay=0.5, retry_wait=3)
            if result.is_success:
                self._launch_clicks += 1
                self._observe_rounds = self._LAUNCH_OBSERVE_ROUNDS
                return self.round_wait(
                    f'已点前往挑战({self._launch_clicks})，等简报出现', wait=3)
            return self._fail_with_shot(
                '点前往挑战',
                f'认出{start_screen}，但没找到 按钮-前往挑战；重跑一次，'
                f'还不行就按建档 skill 核对这块区域')
        return self._fail_with_shot(
            '点前往挑战',
            f'点了 {self._launch_clicks} 次 按钮-前往挑战 以后画面变成{self._current_screen_display()}，'
            f'不是{_BRIEF_SCREEN}；在骑士简报或更往后的画面跑 TlAaBattle，不要再点前往挑战')
