"""异相仲裁-编队画面额外识别器(per-screen recognizer)。

``analyze_screen`` 精准命中「异相仲裁-编队」后按 ``screen_name`` 查表调用本识别器,
把骑士编队画面的结构化领域事实(左侧页签 / 三行队伍的弱点与成员)塞进 ``extras``。
识别算法见 :mod:`sr_od.application.treasures_lightward.obs.tl_weakness_obs`(纯读,并发安全);
槽位/页签 area 按本屏独立建档。读数口径:读不出给 None,不给空列表
(空列表与「没读到」分不开,2026-12-06-cw-empty-vs-unread 定的统一做法)。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from one_dragon.base.screen.screen_recognizer import ScreenRecognizer
from sr_od.application.treasures_lightward.obs.tl_team_common import (
    MemberGuess,
    read_left_tab,
)
from sr_od.application.treasures_lightward.obs.tl_weakness_obs import read_team_nodes

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.screen.screen_info import ScreenInfo
    from sr_od.context.sr_context import SrContext

SCREEN_NAME: str = '异相仲裁-编队'


class TlAaTeamRecognizer(ScreenRecognizer):
    """异相仲裁-编队画面额外识别器。"""

    screen_name: str = SCREEN_NAME

    extras_doc: dict[str, str] = {
        'left_tab': '左侧当前选中的页签,「角色列表」或「预设编队」;两个标签都读不出是 None',
        'nodes': '三行队伍,按从上到下的顺序,每个元素有 node_idx、weaknesses、members;'
                 '「建议属性」锚行一行都没读到是 None,不是空列表',
        'nodes[].weaknesses': '该行建议属性,按图标颜色识别,雷和量子可能互相认错;'
                              '一个弱点图标都没读出来是 None,不是「没有弱点」',
        'nodes[].members': '这一行当前的四个人,按槽位顺序(每个元素 {char,confident,candidates,empty},'
                           'candidates 是 (角色名, 分值) 数组);这一行的槽位区域没建全时是 None',
    }

    def recognize(
        self,
        ctx: SrContext,
        image: MatLike,
        screen_info: ScreenInfo,   # noqa: ARG002  本识别器经 screen_loader 读 area,未直接用入参
    ) -> dict | None:
        """读骑士编队画面结构化事实 → dict;字段含义见 ``extras_doc``。"""
        nodes = read_team_nodes(ctx, image, screen_name=SCREEN_NAME, weakness_layout='inline')
        return {
            'left_tab': read_left_tab(ctx, image, screen_name=SCREEN_NAME),
            'nodes': None if not nodes else [
                {
                    'node_idx': node.node_idx,
                    'weaknesses': list(node.weaknesses) or None,
                    'members': None if not node.members else [
                        _member_dict(guess) for guess in node.members],
                }
                for node in nodes
            ],
        }


def _member_dict(guess: MemberGuess) -> dict:
    """MemberGuess → JSON 友好的 dict(candidates 元组转数组)。"""
    return {
        'char': guess.char,
        'confident': guess.confident,
        'candidates': [[name, score] for name, score in guess.candidates],
        'empty': guess.empty,
    }
