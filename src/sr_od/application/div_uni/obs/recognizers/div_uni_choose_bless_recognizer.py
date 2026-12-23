"""差分宇宙-选择祝福画面额外识别器(per-screen recognizer):``analyze_screen``
精准命中「差分宇宙-选择祝福」后按 ``screen_name`` 查表调用,把本页祝福选项
(每张卡的名字 + 数据表对上的条目)塞进 ``extras``。

找卡复用祝福页 op 的现找逻辑 ``find_bless_cards``(卡带亮列投影,3 卡 / 2 卡
排法都能分对);卡名在「区域-卡名条」竖向条 × 各卡横向范围里裁片 OCR。
比对与读取的共用逻辑见 :mod:`sr_od.application.div_uni.obs.recognizers.div_uni_choose_common`。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from one_dragon.base.screen.screen_recognizer import ScreenRecognizer
from sr_od.application.div_uni.obs.recognizers.div_uni_choose_common import read_options
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    BLESS_SCREEN,
    find_bless_cards,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.screen.screen_info import ScreenInfo
    from sr_od.context.sr_context import SrContext

SCREEN_NAME: str = BLESS_SCREEN


class DivUniChooseBlessRecognizer(ScreenRecognizer):
    """差分宇宙-选择祝福画面额外识别器。"""

    screen_name: str = SCREEN_NAME

    extras_doc: dict[str, str] = {
        'options': '本页各祝福选项,按从左到右;一张卡都没找到是 None 不是空列表。每项有:',
        'options[].slot': '左起第几个祝福卡,从 1 起;名字读不出的卡照列、序号不错位',
        'options[].name': '卡名(名字条裁片 OCR,「•」被认成「·」「*」已修正);读不出是 None',
        'options[].blessing': '名字在数据表里对上的祝福条目列表(跨期同名时多项;'
                              '名字读不出或对不上是 None 不是空列表)。每项有:',
        'options[].blessing[].id': '祝福编号(数据表 id)',
        'options[].blessing[].rarity': '星级',
        'options[].blessing[].path': '命途',
        'options[].blessing[].seasons': '所属期列表',
        'options[].blessing[].desc': '效果描述原文',
    }

    def recognize(
        self,
        ctx: SrContext,
        image: MatLike,
        screen_info: ScreenInfo,   # noqa: ARG002  area 经 screen_loader 读,未直接用入参
    ) -> dict | None:
        """读本页祝福选项 → dict;字段含义见 ``extras_doc``。"""
        return read_options(
            ctx, image, SCREEN_NAME, find_bless_cards,
            entries=ctx.div_uni_service.blessings,
            category_key='path', match_key='blessing',
        )
