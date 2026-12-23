"""「指南-生存索引·角色列表浮层」的画面额外识别器(backend analyze 精准命中后自动调用)。

浮层的角色卡只印头像、命途小图标和底部「等级N / 未拥有」,没有名字。本识别器读出
可见每张卡的中心坐标与认出的角色名,放进 MCP ``analyze_screen`` 的 ``extras``,
供玩家按名字定位要点哪张卡(实机盲测证明卡上没名字时走不通)。只读、不点击;
浮层没开返回 None(不产出任何键)。
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from one_dragon.base.screen.screen_recognizer import ScreenRecognizer
from one_dragon.utils import cv2_utils, str_utils

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.screen.screen_info import ScreenInfo
    from sr_od.context.sr_context import SrContext
    from sr_od.services.character.character_templates import AvatarTemplate

# 浮层面板范围(探索建档标定):锚点文本中心落在面板内才算本浮层的卡
_OVERLAY_X1, _OVERLAY_Y1, _OVERLAY_X2, _OVERLAY_Y2 = 235, 172, 870, 965
# 固定列中心 x(归档帧锚点最小二乘拟合:330 起、列距 147.25,残差 <1px)
_COL_CENTERS: tuple[float, ...] = (330.0, 477.3, 624.5, 771.8)
# 列归属的最大偏差:半列距内才认(实测锚点中心偏离列中心 ≤2px)
_COL_SNAP_PX = 55
# 卡几何(相对锚点文本条带中心 ty,归档帧量得):条带顶 ty-13、卡顶 ty-131、
# 卡底 ty+16(卡 125×147);头像区 = 卡顶到条带顶
_AVATAR_X_HALF = 62
_AVATAR_TOP = 131
_AVATAR_BOTTOM = 13
# 卡中心相对条带中心的偏移(=(卡顶+卡底)/2 - ty)
_CARD_CENTER_DY = 57.5
# 同格去重阈值:同行带(行距 173)内同列出现两条锚点只认第一条
_DUP_ROW_PX = 80

# 脸库单卡识别阈值(与逐光捡金编队头像识别同标定口径;本画面 7 张离线帧:
# 真身置信 0.78-0.95 且次高模板全部 <0.70,门槛 0.70 / 歧义比 1.25 两侧都有余量)
_MIN_CONFIDENCE = 0.70
_AMBIGUITY_RATIO = 1.25

# 底部条带文本:每张完整可见的卡必有其一;分区标题「未拥有角色」带后缀不命中
_LEVEL_RE = re.compile(r'^等级(\d{1,3})$')


class CharacterGoalListRecognizer(ScreenRecognizer):
    """培养目标·角色列表浮层识别:OCR 条带锚点定卡位 + 脸库特征匹配认角色。

    读什么:画面「指南-生存索引」上区域「标题-角色列表浮层」命中(浮层开着)时,
    定位当前可见的每张完整角色卡,对卡上头像区与 ``character_avatar`` 脸库做
    SIFT 特征匹配认角色名。

    卡位怎么定:每张卡底部条带必有「等级N」或「未拥有」文字(实测两种都有,
    分区标题「未拥有角色」因带后缀不会误命中),OCR 命中即卡位锚点,滚动免疫;
    列按固定列中心(330 起列距 147.25,归档帧标定)归属,行随锚点 y 现读。
    底部被浮层边缘裁掉半截的卡没有条带文字,不产出(不是漏识别)。

    头像怎么认:裁「卡顶到条带顶」的头像区,对脸库全模板做比值测试 + RANSAC,
    置信 ≥0.70 为候选;次高候选置信比 <1.25(两模板难分)时认不出,返回 null。
    模板库里没有的角色(新角色未录入)同样返回 null——只报认得出的,不猜。

    产出(extras):``cards`` = 卡片清单,按自上而下、自左而右排序,每项:
    ``name`` 角色中文名,认不出为 null;``cx``/``cy`` 卡中心 1920×1080 坐标,
    认不出名字也照给;``owned`` 已拥有(有等级)= true / 未拥有 = false;
    ``level`` 等级数字(1-80),未拥有或读不出为 null。
    浮层开着但一张卡都没读出时 cards 为空列表。
    一次 recognize 全图 OCR 走 analyze 缓存零成本,匹配实测 0.1-0.6 秒。
    """

    screen_name = '指南-生存索引'

    extras_doc: dict[str, str] = {
        'cards': '角色列表浮层当前可见的卡清单(自上而下、自左而右),每项 '
                 '{name, cx, cy, owned, level};浮层没开时整个 extras 为 null',
    }

    def recognize(
        self,
        ctx: SrContext,
        image: MatLike,
        screen_info: ScreenInfo,
    ) -> dict | None:
        """浮层没开返回 None;开着返回 {'cards': [...]}。方法与阈值依据见类 docstring。"""
        all_rows = ctx.ocr_service.get_ocr_result_list(image=image, crop_first=False)
        title_area = ctx.screen_loader.get_area(self.screen_name, '标题-角色列表浮层')
        title_rect = title_area.rect
        overlay_open = any(
            title_rect.x1 <= r.x + r.w / 2 <= title_rect.x2
            and title_rect.y1 <= r.y + r.h / 2 <= title_rect.y2
            and str_utils.find_by_lcs('角色列表', str(r.data), percent=0.75)
            for r in all_rows)
        if not overlay_open:
            return None

        anchors: list[tuple[float, float, bool, int | None]] = []
        for r in all_rows:
            text = str(r.data).strip()
            cx = r.x + r.w / 2
            cy = r.y + r.h / 2
            if not (_OVERLAY_X1 <= cx <= _OVERLAY_X2 and _OVERLAY_Y1 <= cy <= _OVERLAY_Y2):
                continue
            m = _LEVEL_RE.match(text)
            if m is not None:
                anchors.append((cx, cy, True, int(m.group(1))))
            elif text == '未拥有':
                anchors.append((cx, cy, False, None))
        # 行带分组(行距 173,带内 ty 抖动 ≤2px)排序 = 自上而下、自左而右
        anchors.sort(key=lambda a: (round(a[1] / 80), a[0]))

        templates = ctx.character_service.avatar_templates
        cards: list[dict] = []
        seen: list[tuple[int, float]] = []
        for cx, ty, owned, level in anchors:
            col = min(range(len(_COL_CENTERS)), key=lambda i: abs(cx - _COL_CENTERS[i]))
            if abs(cx - _COL_CENTERS[col]) > _COL_SNAP_PX:
                continue
            if any(col == p_col and abs(ty - p_ty) < _DUP_ROW_PX for p_col, p_ty in seen):
                continue
            seen.append((col, ty))
            ccx = _COL_CENTERS[col]
            crop = image[int(ty) - _AVATAR_TOP:int(ty) - _AVATAR_BOTTOM,
                         int(ccx) - _AVATAR_X_HALF:int(ccx) + _AVATAR_X_HALF]
            cards.append({
                'name': _match_avatar(crop, templates),
                'cx': int(round(ccx)),
                'cy': int(round(ty - _CARD_CENTER_DY)),
                'owned': owned,
                'level': level,
            })
        return {'cards': cards}


def _match_avatar(crop: MatLike, templates: list[AvatarTemplate]) -> str | None:
    """头像裁片对脸库全模板特征匹配;无候选过置信门槛或前两名难分时返回 None(不猜)。"""
    if crop.size == 0:
        return None
    skp, sdesc = cv2_utils.feature_detect_and_compute(crop)
    hits: list[tuple[str, float]] = []
    for entry in templates:
        tkp, tdesc = entry.info.features
        mr = cv2_utils.feature_match_for_one(
            skp, sdesc, tkp, tdesc, entry.info.raw.shape[1], entry.info.raw.shape[0])
        if mr is not None and mr.confidence >= _MIN_CONFIDENCE:
            hits.append((entry.character.cn, float(mr.confidence)))
    if not hits:
        return None
    hits.sort(key=lambda h: -h[1])
    if len(hits) >= 2 and hits[0][1] / hits[1][1] < _AMBIGUITY_RATIO:
        return None
    return hits[0][0]
