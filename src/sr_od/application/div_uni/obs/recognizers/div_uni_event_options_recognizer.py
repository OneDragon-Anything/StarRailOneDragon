"""差分宇宙-事件选项画面额外识别器(per-screen recognizer):``analyze_screen``
精准命中「差分宇宙-事件选项」后按 ``screen_name`` 查表调用,把本页事件读数
(左下角的事件名 + 各选项的序号、标题行、能不能选、点击点、事件表对上的
条目)塞进 ``extras``。

读一页复用 run_utils 的 ``read_event_page``(星标现找、标题行带检测识别、
事件名整行读,操作单元调的是同一个函数)。档位与尝试顺序不在读数里:
那是策略函数拿用户配置算出来的,归操作单元。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from one_dragon.base.screen.screen_recognizer import ScreenRecognizer
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    EVENT_OPTION_CLICK_OFFSET_X,
    OPTIONS_SCREEN,
    read_event_page,
)
from sr_od.application.div_uni.operations.run.div_uni_strategy import (
    OPTION_TITLE_SIMILARITY,
    normalize_text,
    similar_both_way,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.screen.screen_info import ScreenInfo
    from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
        EventPageRead,
    )
    from sr_od.context.sr_context import SrContext

SCREEN_NAME: str = OPTIONS_SCREEN


def _match_option_entry(ctx: SrContext, event_name: str | None,
                        title: str | None) -> dict | None:
    """画面的事件名和标题行在事件表里对上的选项条目,取紧凑的三样
    (id、idx、desc);事件名或标题行没读出、事件表里没有这个事件或这个
    选项是 None。

    事件名精确对(normalize_text 后相等,不做模糊兜底:事件名短的只有
    三个字,模糊匹配容易配到别的事件上);标题行在这个事件的选项里从
    前往后找,统一写法后相等或两个方向的相似比例都不低于
    ``OPTION_TITLE_SIMILARITY`` 就算对上,交回第一个。
    """
    if not event_name or not title:
        return None
    event = next((e for e in ctx.div_uni_service.events
                  if normalize_text(e['name']) == normalize_text(event_name)),
                 None)
    if event is None:
        return None
    for option in event.get('options', []):
        option_title = option.get('title')
        if (option_title is not None
                and (normalize_text(option_title) == normalize_text(title)
                     or similar_both_way(option_title, title,
                                         OPTION_TITLE_SIMILARITY))):
            return {'id': event['id'], 'idx': option['idx'],
                    'desc': option.get('desc')}
    return None


def build_options_extras(ctx: SrContext, page: EventPageRead,
                         click_offset_x: int = EVENT_OPTION_CLICK_OFFSET_X) -> dict:
    """把一页事件读数拼成 ``extras`` 字典(事件选项页、事件对话选项页两个
    识别器共用):事件名加各选项的序号、标题行、能不能选、点击点、事件表
    对上的条目;字段含义见各识别器的 ``extras_doc``。

    :param ctx: 上下文(查事件表)
    :param page: 一页读数(选项页/对话选项页的读页函数交出的同一数据类)
    :param click_offset_x: 点击横坐标 = 定位点横坐标加它;选项页的定位点是
        星标中心(默认),对话选项页传行前箭头图标的中心偏移
    :return: extras 字典
    """
    options: list[dict] = []
    for option in page.options:
        entry = (_match_option_entry(ctx, page.event_name, option.title)
                 if option.title is not None else None)
        options.append({
            'slot': option.slot,
            'title': option.title,
            'selectable': option.selectable,
            'click': ({'x': option.star.x + click_offset_x,
                       'y': option.star.y}
                      if option.star is not None else None),
            'entry': entry,
        })
    return {'event_name': page.event_name, 'options': options}


class DivUniEventOptionsRecognizer(ScreenRecognizer):
    """差分宇宙-事件选项画面额外识别器。"""

    screen_name: str = SCREEN_NAME

    extras_doc: dict[str, str] = {
        'event_name': '左下角的事件名(整行读);没读出是 None',
        'options': '本页各个选项,按从上到下;一颗星标都没找到是 None 不是空列表。每项有:',
        'options[].slot': '从上往下第几个选项,从 1 起;标题行读不出的选项照列、序号不错位',
        'options[].title': '选项的标题行(星标右边那一行,带检测的文字识别);没读出是 None',
        'options[].selectable': '能不能选:标题行里暖色像素不到 20 个(整框发灰的不可选)是 False,其余 True',
        'options[].click': '点这个选项的点:{x, y},1920×1080 画面坐标,星标中心往右 60 像素的标题文字上;没认出星标是 None',
        'options[].entry': '画面的事件名和标题行在事件表里对上的选项条目;事件名或标题行没读出、事件表里没有这个事件或这个选项是 None。有:',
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
        page = read_event_page(ctx, image)
        if page is None:
            return {'event_name': None, 'options': None}
        return build_options_extras(ctx, page)
