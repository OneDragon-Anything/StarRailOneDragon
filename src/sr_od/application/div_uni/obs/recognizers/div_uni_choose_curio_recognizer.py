"""差分宇宙-选择奇物画面额外识别器(per-screen recognizer):``analyze_screen``
精准命中「差分宇宙-选择奇物」后按 ``screen_name`` 查表调用,把本页奇物选项
(每张卡的名字 + 数据表对上的条目)塞进 ``extras``。

找卡复用 run_utils 的固定卡位函数 ``find_curio_cards``(奇物卡面偏暗,卡带的
亮列投影现找判据不成立,离线 3 张样本核对)。卡名在「区域-卡名条」竖向条 ×
各卡横向范围里裁片 OCR。比对与读取的共用逻辑见
:mod:`sr_od.application.div_uni.obs.recognizers.div_uni_choose_common`。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from one_dragon.base.screen.screen_recognizer import ScreenRecognizer
from sr_od.application.div_uni.obs.recognizers.div_uni_choose_common import read_options
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    CURIO_SCREEN,
    find_curio_cards,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.screen.screen_info import ScreenInfo
    from sr_od.context.sr_context import SrContext

SCREEN_NAME: str = CURIO_SCREEN


class DivUniChooseCurioRecognizer(ScreenRecognizer):
    """差分宇宙-选择奇物画面额外识别器。"""

    screen_name: str = SCREEN_NAME

    extras_doc: dict[str, str] = {
        'options': '本页各奇物选项,按从左到右;一张卡都没找到是 None 不是空列表。每项有:',
        'options[].slot': '左起第几个奇物卡,从 1 起;名字读不出的卡照列、序号不错位',
        'options[].name': '卡名(名字条裁片 OCR);读不出是 None',
        'options[].curio': '名字在数据表里对上的奇物条目列表(跨期同名时多项;'
                           '名字读不出或对不上是 None 不是空列表)。每项有:',
        'options[].curio[].id': '奇物编号(数据表 id)',
        'options[].curio[].rarity': '星级;加权奇物没有星级是 None',
        'options[].curio[].category': '类别(普通 / 加权)',
        'options[].curio[].seasons': '所属期列表',
        'options[].curio[].desc': '效果描述原文',
    }

    def recognize(
        self,
        ctx: SrContext,
        image: MatLike,
        screen_info: ScreenInfo,   # noqa: ARG002  area 经 screen_loader 读,未直接用入参
    ) -> dict | None:
        """读本页奇物选项 → dict;字段含义见 ``extras_doc``。"""
        return read_options(
            ctx, image, SCREEN_NAME, find_curio_cards,
            entries=ctx.div_uni_service.curios,
            category_key='category', match_key='curio',
        )
