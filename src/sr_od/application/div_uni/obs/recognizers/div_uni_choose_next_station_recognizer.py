"""差分宇宙-选择下一站画面额外识别器(per-screen recognizer):``analyze_screen``
精准命中「差分宇宙-选择下一站」后按 ``screen_name`` 查表调用,把本页各张
站点卡的卡面读数(区域类型 / 基础等级 / 加成等级 / 是否选中 / 是否带信标)
塞进 ``extras``。

找卡复用 run_utils 的现找逻辑 ``find_station_cards``(卡带白底列投影);
逐卡读卡面的裁片定位与比对逻辑见
:mod:`sr_od.application.div_uni.obs.recognizers.div_uni_station_card_read`。
点卡后放大的过渡帧、翻卡动画帧不在本识别器里挡:读不出的字段给 None、
一张卡都找不到给 ``options: None``,调用方(操作单元)要自己等画面稳定。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from one_dragon.base.screen.screen_recognizer import ScreenRecognizer
from sr_od.application.div_uni.obs.recognizers.div_uni_station_card_read import (
    load_station_card_areas,
    read_station_card,
)
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    NEXT_STATION_SCREEN,
    find_station_cards,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.screen.screen_info import ScreenInfo
    from sr_od.context.sr_context import SrContext

SCREEN_NAME: str = NEXT_STATION_SCREEN


class DivUniChooseNextStationRecognizer(ScreenRecognizer):
    """差分宇宙-选择下一站画面额外识别器。"""

    screen_name: str = SCREEN_NAME

    extras_doc: dict[str, str] = {
        'options': '本页各站点卡,按从左到右;一张卡都没找到是 None 不是空列表'
                   '(页面还在动画里、或被弹窗挡住时会这样)。每项有:',
        'options[].slot': '左起第几张站点卡,从 1 起;读不出内容的卡照列、序号不错位',
        'options[].type': '区域类型(卡面右下角的类型名):战斗 / 精英 / 首领 / 事件 / 奖励 / 异常 / 财富 / 商店 / '
                          '冒险 / 铸造 / 休整 / 空白 / 储蓄间;和这份名单对不上是 None',
        'options[].level': '卡面的基础等级(「等级」后面的深色大数字),整数;读不出是 None',
        'options[].level_bonus': '卡面等级写成「1+2」时加号后面的数字(蓝色小字),整数;'
                                 '等级没带加号是 None,带了加号但数字读不出也是 None',
        'options[].selected': '这张卡是不是已经选中(点卡后它放大、外圈出现亮黄绿色描边);'
                              '选卡动画进行中的帧可能判错',
        'options[].has_beacon': '这张卡带不带信标(卡顶左上角第一个粉色方块被信标图标替换);只说有没有,不说是哪种信标',
    }

    def recognize(
        self,
        ctx: SrContext,
        image: MatLike,
        screen_info: ScreenInfo,   # noqa: ARG002  行范围经 screen_loader 读,未直接用入参
    ) -> dict | None:
        """读本页各站点卡的卡面读数 → dict;字段含义见 ``extras_doc``。"""
        cards = find_station_cards(ctx, image)
        if not cards:
            return {'options': None}
        areas = load_station_card_areas(ctx)
        return {'options': [
            read_station_card(ctx, image, slot, card, areas)
            for slot, card in enumerate(cards, start=1)
        ]}
