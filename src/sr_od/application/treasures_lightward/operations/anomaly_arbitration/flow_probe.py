"""异相仲裁发起挑战与自动战斗两个操作单元共用的小件:战斗证据读取与「连看三张」。

战斗证据 = 「异相仲裁-战斗中」右上角「消耗轮次」「棋局进度」两个标签至少一个
文字识别读得到,说明这一帧还在战斗里;技能动画放的时候整个界面被盖住,两个都
读不到(details/anomaly-arbitration-flow.md §0、§4.4)。所以单帧读不到不下结论:
入口分发和超时收尾都连看三张(每张先认画面、再读战斗证据,间隔约 3 秒),
有一张读到就算在战斗里。
"""
from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from cv2.typing import MatLike

from one_dragon.base.operation import operation as framework_operation
from one_dragon.base.screen import screen_utils
from one_dragon.base.screen.screen_utils import FindAreaResultEnum

if TYPE_CHECKING:
    from one_dragon.base.operation.one_dragon_context import OneDragonContext

BATTLE_SCREEN: str = '异相仲裁-战斗中'

#: 战斗证据的两个标签区域(异相仲裁-战斗中,均为判定锚)
_EVIDENCE_AREA_NAMES: tuple[str, str] = ('文本-消耗轮次标签', '文本-棋局进度')

#: 连看三张之间各等约 3 秒:三张总时长不到 10 秒,而一次技能动画成串但每串都短,
#: 不会连占三张(details/anomaly-arbitration-flow.md §4.4)
_PROBE_INTERVAL_SECONDS: float = 3


def has_battle_evidence(ctx: OneDragonContext, screen: MatLike) -> bool:
    """这一帧是否读到战斗证据:两个标签区域至少一个命中(按建档文字与相似度)。"""
    for area_name in _EVIDENCE_AREA_NAMES:
        if screen_utils.find_area(ctx, screen, BATTLE_SCREEN, area_name) == FindAreaResultEnum.TRUE:
            return True
    return False


def probe_three_frames(
        ctx: OneDragonContext,
        take_frame: Callable[[], MatLike],
        match_screen: Callable[[MatLike], str | None],
        first_frame: MatLike,
        screen_name_list: list[str],
) -> tuple[str | None, bool]:
    """连看三张:第一张用传入帧,第 2、3 张各等约 3 秒再截(经 take_frame)。

    每张先在 screen_name_list 里认画面(match_screen 由调用方给,通常是
    check_and_update_current_screen 限定候选),认不出再读战斗证据;哪一张有了
    结论立即返回 (画面名, False) 或 (None, True)。三张都没有结论返回 (None, False)。

    睡眠经框架 operation 模块的 time 引用:流程测试的 fast_sleep 替换该引用后
    加速,生产仍真实等待。
    """
    frame = first_frame
    for idx in range(3):
        if idx > 0:
            framework_operation.time.sleep(_PROBE_INTERVAL_SECONDS)
            frame = take_frame()
        matched = match_screen(frame)
        if matched is not None:
            return matched, False
        if has_battle_evidence(ctx, frame):
            return None, True
    return None, False
