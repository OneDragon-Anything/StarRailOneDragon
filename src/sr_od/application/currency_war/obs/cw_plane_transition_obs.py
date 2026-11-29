"""货币战争 位面过渡画面的读法:节点行读数(构造链值的原料)+ 点空白推进的坐标,和链值构造。

入口是 :func:`read_plane_transition_frame`(认一遍):节点行读一次(备战画面顶部节点条的读法
``read_node_sequence``),推进点从画面档取。链值构造 :func:`build_transition_chain` 把节点行读数
按状态容器里的位面归属拼成 ``NodeChain``——它要看状态容器,由底层函数在认一遍之后调。
全项目只有 ``observe_plane_transition_screen``
(operations/cw_screen/cw_screen_plane_transition_observer.py)调它们:画面 op 和画面观察器调的都是
那一个函数,识别只有这一段。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_game_state import (
    NodeChain,
    TokenCell,
)
from sr_od.application.currency_war.kernel.cw_obs_core import _area_rect
from sr_od.application.currency_war.obs.cw_node_reader import HU_DIST_UNRECOGNIZED
from sr_od.application.currency_war.obs.cw_observation import read_node_sequence

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.application.currency_war.kernel.cw_game_state import GameState
    from sr_od.context.sr_context import SrContext

#: 位面过渡画面名(assets/game_data/screen_info/currency_war_plane_transition.yml)。
PLANE_TRANSITION_SCREEN: str = '货币战争-位面过渡'
#: 「点击空白处继续」提示的文字区域(画面 op 的入口门用它)。
A_PROMPT: str = '提示-点击空白继续'
#: 点一下就能推进的空白区域。
A_BLANK: str = '区域-空白点击'


@dataclass
class PlaneTransitionFrameReading:
    """位面过渡一帧的读数(认一遍的产物)。坐标是 1920×1080 画面上的像素。

    Attributes:
        node_slots: 节点行读数(``read_node_sequence`` 的返回,各格的状态 / 类型 / 匹配距离);
            读不到 = None。
        continue_point: 「区域-空白点击」的中心 (x, y);区域没建档 = None。
    """

    node_slots: list | None = None
    continue_point: tuple[int, int] | None = None


def read_plane_transition_frame(ctx: SrContext, screen: MatLike) -> PlaneTransitionFrameReading:
    """认一遍:从一张位面过渡截图读出节点行和推进点。

    不点击、不截图、不写状态——写状态在 ``observe_plane_transition_screen``。

    节点行读的是备战画面顶部节点条那个区域(``read_node_sequence`` 的区域单一源)。过渡画面的
    节点行画在画面底部,不在这个区域里:归档帧(sr-od-test/screens/货币战争-位面过渡)上这一读
    都读不到,返回 None——链值随之缺位,这一屏不写。
    """
    rect = _area_rect(ctx, A_BLANK, PLANE_TRANSITION_SCREEN)
    return PlaneTransitionFrameReading(
        node_slots=read_node_sequence(ctx, screen),
        continue_point=None if rect is None else (rect.center.x, rect.center.y))


def build_transition_chain(gs: GameState | None, slots: list | None) -> NodeChain | None:
    """过渡屏链构造(读半部;写半部 = ``report_screen_plane_transition_obs``)。

    行归属位面:开局判别 = 状态容器的节点镜像与历史序位双缺 = 位面 1 入口;非开局 = 节点镜像的位面
    (镜像在位面切换窗的滞后语义与「刚离开位面」同向)。镜像缺失返回 None——行归属不可知,不猜
    (report 内同门兜底)。``gs`` 为空 / 节点行读缺同样返回 None。

    逐格:未来格 → 模板匹配出的类型,匹配距离超过 :data:`HU_DIST_UNRECOGNIZED` → none;末格按首领处理,
    首领头像特征匹配命中 → sift,不中 → none(首领格的模板距离系统性不可靠,见 ``cw_node_reader``,
    不回落它);其余格 → none。
    """
    if gs is None or not slots:
        return None
    mirror = gs.node.value
    opening = mirror is None and gs.node_hist_pos is None
    if not opening and mirror is None:
        return None   # 非开局且镜像缺:行归属位面不可知,禁猜
    plane = 1 if opening else int(mirror.plane)
    ordered = sorted(slots, key=lambda s: s.idx)
    last_idx = ordered[-1].idx
    cells: list[TokenCell] = []
    for s in ordered:
        if s.idx == last_idx:
            cells.append(TokenCell('boss', 'sift', s.hu_dist)
                         if s.boss else TokenCell(None, 'none'))
        elif s.node_type and s.hu_dist is not None \
                and s.hu_dist <= HU_DIST_UNRECOGNIZED:
            cells.append(TokenCell(s.node_type, 'hu', s.hu_dist))
        else:
            cells.append(TokenCell(None, 'none'))
    return NodeChain(plane=plane, seq=cells)
