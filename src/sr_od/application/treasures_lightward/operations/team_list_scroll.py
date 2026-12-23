"""逐光捡金编队屏左栏角色列表的公共回顶与页签名实现。

供忘却之庭(TlFhTeamFillOp)、末日幻影/异相仲裁(row_slot_fill 公共件)与
虚构叙事(TlPfTeamFillOp)共用,避免各写一份漂移。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from one_dragon.base.geometry.point import Point
from one_dragon.utils.log_utils import log
from sr_od.application.treasures_lightward.obs.tl_team_obs import (
    read_character_cells_by_level,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from cv2.typing import MatLike

    from sr_od.context.sr_context import SrContext
    from sr_od.operations.sr_operation import SrOperation

#: 探拖(一回连拖几下快拖,手指自上而下,单下 800px/0.3s)。
TOP_FROM: Point = Point(300, 200)
TOP_TO: Point = Point(300, 1000)
TOP_DURATION: float = 0.3
TOP_DRAG_COUNT: int = 3
#: 到顶要连续几回探拖都没带进新名字。取 2 回:单回探拖没被游戏受理(拖了没滚动)时还有一回能带出上面的内容。
TOP_QUIET_PROBES: int = 2
#: 探拖回数上限 = 到顶确认 TOP_QUIET_PROBES 回 + 赶路回数(账号列表约 20 行;一回探拖实际走多远没有量过,
#: 按最少 3 行留 8 回)。
TOP_MAX_ROUNDS: int = 10
#: 探拖后等顶缘回弹走一段再读。读早了下面几行被推出识别区(少读),少读不影响判据,等这一段只为少读到完整的页。
TOP_SETTLE_WAIT: float = 1.2


def page_names(cells: Sequence[Any]) -> list[str]:
    """每格用来认页的名字:置信名,没有就取候选第一名,都没有为空串。

    cells 元素为带 .guess 的识别单元(AnchorCell 鸭子兼容)。
    """
    return [
        c.guess.char or (c.guess.candidates[0][0] if c.guess.candidates else '')
        for c in cells
    ]


def page_sig(cells: Sequence[Any]) -> str:
    """当前页签名(可见格名字排序后拼接,用于向下翻页的到底判定)。"""
    return '|'.join(sorted(filter(None, page_names(cells))))


def names_from_sig(sig: str) -> frozenset[str]:
    """页签名拆回名字集合(空签名是空集)。"""
    return frozenset(name for name in sig.split('|') if name)


def scan_page_sig(ctx: SrContext, image: MatLike) -> str:
    """识别一帧左栏角色卡,返回页签名。"""
    return page_sig(read_character_cells_by_level(ctx, image))


@dataclass(frozen=True)
class TopCheckResult:
    """回顶判定的结果和过程摘要(进节点返回状态,实机排查用)。
    at_top: True = 连续 TOP_QUIET_PROBES 回探拖之后读到的名字都在之前见过的集合里;
        False = 到 TOP_MAX_ROUNDS 回上限仍没确认,调用方必须显式失败。
    probes: 实际探拖回数。
    name_counts: 每次读到的名字个数。下标 0 = 进函数的首读(先看,不拖);下标 i(i ≥ 1) = 第 i 回探拖之后的读。
    new_counts: 每次读带进的、这次回顶里之前没见过的名字个数,下标含义同 name_counts。
    """
    at_top: bool
    probes: int
    name_counts: tuple[int, ...]
    new_counts: tuple[int, ...]

    def summary(self) -> str:
        """写进返回状态的一行摘要。"""
        return (f'探拖{self.probes}回 '
                f'各次名字数{list(self.name_counts)} 新名字数{list(self.new_counts)}')


def return_to_top(op: SrOperation) -> TopCheckResult:
    """把左栏角色列表拖回顶部并判定到顶:先读一帧,再「探拖 → 等 → 读」逐回推进。

    连续 TOP_QUIET_PROBES 回探拖之后读到的名字都在之前见过的集合里才算到顶:往上滚时每一回都会从上面
    带进新名字,到顶以后再拖只会顶缘回弹,回弹把下面几行推出识别区只会让名字变少。
    整帧没读到卡(空读)不说明到没到顶,既不算证据也不清零。
    到 TOP_MAX_ROUNDS 回上限仍没确认时 at_top=False。
    """
    seen: set[str] = set()
    name_counts: list[int] = []
    new_counts: list[int] = []
    quiet = 0
    probes = 0
    while True:
        op.screenshot()
        names = names_from_sig(scan_page_sig(op.ctx, op.last_screenshot))
        new_names = names - seen
        seen |= names
        name_counts.append(len(names))
        new_counts.append(len(new_names))
        if probes == 0:
            log.info('回顶判定: 首读到名字%d个', len(names))
        else:
            log.info('回顶判定: 第%d回探拖后读到名字%d个,之前没见过的%s',
                     probes, len(names), sorted(new_names))
        if probes > 0 and names:
            quiet = 0 if new_names else quiet + 1
        if quiet >= TOP_QUIET_PROBES or probes >= TOP_MAX_ROUNDS:
            break
        probes += 1
        for _ in range(TOP_DRAG_COUNT):
            op.ctx.controller.drag_to(TOP_TO, start=TOP_FROM, duration=TOP_DURATION)
        # 走框架的可中断等待:停机能提前返回,测试的 fast_sleep 也只桩这一条路径
        op._after_round_wait(wait=TOP_SETTLE_WAIT)
    result = TopCheckResult(
        at_top=quiet >= TOP_QUIET_PROBES, probes=probes,
        name_counts=tuple(name_counts), new_counts=tuple(new_counts))
    return result
