"""差分宇宙-事件对话选项画面额外识别器(per-screen recognizer):``analyze_screen``
精准命中「差分宇宙-事件对话选项」后按 ``screen_name`` 查表调用,把本页事件
读数(左下角的事件名 + 各选项行的序号、标题行、点击点、事件表对上的条目)
塞进 ``extras``。

读一页复用 run_utils 的 ``read_embed_options``(行前箭头图标现找、标题行带
检测识别、事件名整行读,操作单元调的是同一个函数);拼 extras 走两个事件页
识别器共用的 ``build_options_extras``。这一页判不出能不能选,``selectable``
恒为 None。档位与尝试顺序不在读数里:那是策略函数拿用户配置算出来的,
归操作单元。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from one_dragon.base.screen.screen_recognizer import ScreenRecognizer
from sr_od.application.div_uni.obs.recognizers.div_uni_event_options_recognizer import (
    build_options_extras,
)
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    EMBED_OPTIONS_SCREEN,
    EMBED_ROW_CLICK_OFFSET_X,
    read_embed_options,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.screen.screen_info import ScreenInfo
    from sr_od.context.sr_context import SrContext

SCREEN_NAME: str = EMBED_OPTIONS_SCREEN


class DivUniEventDialogOptionsRecognizer(ScreenRecognizer):
    """差分宇宙-事件对话选项画面额外识别器。"""

    screen_name: str = SCREEN_NAME

    extras_doc: dict[str, str] = {
        'event_name': '左下角的事件名(整行读);没读出是 None',
        'options': '本页各个选项行,按从上到下;一处箭头都没找到是 None 不是空列表。每项有:',
        'options[].slot': '从上往下第几行,从 1 起;标题行读不出的行照列、序号不错位',
        'options[].title': '选项行的标题行(行前箭头图标右边那一行,带检测的文字识别);没读出是 None',
        'options[].selectable': '对话选项行判不出能不能选,恒为 None;行边框亮白推断是鼠标停在这一行上的高亮'
                            '(事件选项页点灰色选项时只多一个悬停白框,内嵌行没有「能选」的标记可依),'
                            '本读数不拿它判能不能选',
        'options[].click': '点这一行的点:{x, y},1920×1080 画面坐标,箭头图标中心往右 60 像素的标题文字上',
        'options[].entry': '画面的事件名和标题行在事件表里对上的选项条目;事件名或标题行没读出、'
                       '事件表里没有这个事件或这个选项是 None。有:',
        'options[].entry.id': '事件在事件表里的编号',
        'options[].entry.idx': '选项在事件表里的序号',
        'options[].entry.desc': '选项的说明原文',
    }

    def recognize(
        self,
        ctx: SrContext,
        image: MatLike,
        screen_info: ScreenInfo,   # noqa: ARG002  area 经 screen_loader 读,未直接用入参
    ) -> dict | None:
        """读本页事件读数 → dict;字段含义见 ``extras_doc``。"""
        page = read_embed_options(ctx, image)
        if page is None:
            return {'event_name': None, 'options': None}
        return build_options_extras(ctx, page, click_offset_x=EMBED_ROW_CLICK_OFFSET_X)
