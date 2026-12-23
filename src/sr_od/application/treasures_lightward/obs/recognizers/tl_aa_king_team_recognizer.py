"""异相仲裁-王棋编队画面额外识别器(per-screen recognizer)。

``analyze_screen`` 精准命中「异相仲裁-王棋编队」后按 ``screen_name`` 查表调用本识别器,
把王棋编队画面的结构化领域事实(关卡名 / 等级 / 建议属性 / 敌人特性 / 星级目标 / 队伍成员)
塞进 ``extras``。弱点与成员从同一次 ``read_team_nodes`` 来(一行队伍);
其余文字按建档读区 OCR。读数口径:读不出给 None,不给空列表
(2026-12-06-cw-empty-vs-unread 定的统一做法)。
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from one_dragon.base.screen.screen_recognizer import ScreenRecognizer
from sr_od.application.treasures_lightward.obs.tl_team_common import (
    MemberGuess,
    get_area_rect,
    ocr_lines,
)
from sr_od.application.treasures_lightward.obs.tl_weakness_obs import read_team_nodes

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.screen.screen_info import ScreenInfo
    from sr_od.context.sr_context import SrContext

SCREEN_NAME: str = '异相仲裁-王棋编队'


class TlAaKingTeamRecognizer(ScreenRecognizer):
    """异相仲裁-王棋编队画面额外识别器。"""

    screen_name: str = SCREEN_NAME

    extras_doc: dict[str, str] = {
        'stage_name': '「关卡名文本」里读到的第一行文字;读不出 None',
        'level': '「等级文本」里读到的数字;读不出 None',
        'weaknesses': '建议属性,按图标颜色识别,雷和量子可能互相认错;锚行没读到,'
                      '或者读到了但一个图标也没检测出来,都是 None',
        'traits': '「区域-敌人特性」里读到的几行文字,一行一个特性;一行都没读到是 None',
        'star_targets': '「区域-星级目标」里读到的几行文字;一行都没读到是 None',
        'members': '当前队伍的四个人,按槽位顺序(每个元素 {char,confident,candidates,empty},'
                   'candidates 是 (角色名, 分值) 数组);锚行没读到是 None,不是空列表',
    }

    def recognize(
        self,
        ctx: SrContext,
        image: MatLike,
        screen_info: ScreenInfo,   # noqa: ARG002  本识别器经 screen_loader 读 area,未直接用入参
    ) -> dict | None:
        """读王棋编队画面结构化事实 → dict;字段含义见 ``extras_doc``。"""
        nodes = read_team_nodes(ctx, image, screen_name=SCREEN_NAME, weakness_layout='inline')
        first = nodes[0] if nodes else None
        return {
            'stage_name': _first_line(_read_area_lines(ctx, image, '关卡名文本')),
            'level': _read_level(ctx, image),
            'weaknesses': None if first is None else (list(first.weaknesses) or None),
            'traits': _read_area_lines(ctx, image, '区域-敌人特性') or None,
            'star_targets': _read_area_lines(ctx, image, '区域-星级目标') or None,
            'members': None if first is None or not first.members else [
                _member_dict(guess) for guess in first.members],
        }


def _read_area_lines(ctx: SrContext, image: MatLike, area_name: str) -> list[str]:
    """建档读区的 OCR 各行文本;区域没建档或没读到 = 空列表。"""
    rect = get_area_rect(ctx, area_name, SCREEN_NAME)
    if rect is None:
        return []
    return ocr_lines(ctx, image, rect)


def _first_line(lines: list[str]) -> str | None:
    """第一行文本;没有行 = None。"""
    return lines[0] if lines else None


def _read_level(ctx: SrContext, image: MatLike) -> int | None:
    """「等级文本」读区里的数字;区域没建档或没读到数字 = None。"""
    rect = get_area_rect(ctx, '等级文本', SCREEN_NAME)
    if rect is None:
        return None
    text = ''.join(ocr_lines(ctx, image, rect))
    matched = re.search(r'\d+', text)
    return int(matched.group()) if matched else None


def _member_dict(guess: MemberGuess) -> dict:
    """MemberGuess → JSON 友好的 dict(candidates 元组转数组)。"""
    return {
        'char': guess.char,
        'confident': guess.confident,
        'candidates': [[name, score] for name, score in guess.candidates],
        'empty': guess.empty,
    }
