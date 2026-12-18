"""货币战争 结算画面的读法:战后生命值、胜负、连胜连败、挑战进度、等级经验、伤害。

结算画面四个:「货币战争-结算」「货币战争-结算-终局」「货币战争-挑战失败」「货币战争-结算-演出」;
前三个(按钮页)读法是同一套,演出页(按钮还没出来的开场动画页)另有自己的读数
:func:`read_settle_anim_progress_delta`。
按钮页的入口是 :func:`read_settlement_frame`(认一遍):整图文字识别一次,下面的 ``parse_*`` 纯函数都从这一次识别的结果里解析;
等级与经验另有六边形定点读(:func:`read_settle_level_xp`)优先,整图解析作兜底。
位面和阵容标签由调用方传入(结算画面上没有阵容);节点类型和位面轮次优先取画面头部的词;共享常量(HP_MIN/HP_MAX)在 ``cw_obs_core``。
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import cv2
import numpy as np
from cv2.typing import MatLike

from one_dragon.base.geometry.rectangle import Rect
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_economy import (
    aggregate_economy,
    interest,
    interest_cap_resolved,
)
from sr_od.application.currency_war.kernel.cw_node_schedule import (
    node_round_cap,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    GOLD_MAX,
    GOLD_MIN,
    HP_MAX,
    HP_MIN,
    LEVEL_MAX,
    LEVEL_MIN,
    _area_rect,
    _first_int,
)
from sr_od.application.currency_war.obs.cw_observation import (
    _parse_xp_pair,
    _reread_frame,
)
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import (
        GameState,
    )
    from sr_od.application.currency_war.kernel.cw_performance import RoundOutcome

#: 结算四个画面名(currency_war_settlement.yml / currency_war_settlement_final.yml 等的 screen_name)。
SETTLEMENT_SCREEN: str = '货币战争-结算'
SETTLEMENT_FINAL_SCREEN: str = '货币战争-结算-终局'
CHALLENGE_FAILED_SCREEN: str = '货币战争-挑战失败'
SETTLEMENT_ANIM_SCREEN: str = '货币战争-结算-演出'


def parse_settlement_node_type(ocr_texts: list[str]) -> str | None:
    """结算屏节点类型(纯函数)→ 中文标准词或 None。
    权威源 = 结算屏头部:「挑战成功/挑战结束」后 1-4 个 token 内出现的类型词(奖励/战斗/遭遇/补给/首领)。
    精确 token 匹配(非包含):'基础奖励'≠'奖励' 不会误中;读时点 = record outcome 那一刻的同一张屏。
    """
    _TYPES = {'战斗': '普通战斗', '奖励': '奖励', '遭遇': '遭遇',
              '补给': '补给', '首领': 'boss', '巨星': '巨星'}
    _hdr = next((i for i, t in enumerate(ocr_texts)
                 if '挑战成功' in t or '挑战结束' in t), None)
    if _hdr is None:
        return None
    # 窗口扩到 hdr 自身(OCR 把头部与类型词粘成 '挑战成功战斗' 的形态)+ 带前缀形态匹配(emoji/词缀 '👩首领')。
    # 用前缀白名单不用长度门:'基础奖励' 4 字也过长度门,实测误中。允许 = 头部词本身(粘着)与 ≤1 个装饰字符(emoji/点号);
    # 修饰词前缀('基础''火热'等)不在白名单 → 拒。
    _ALLOWED_PREFIX = ('挑战成功', '挑战结束', '👩', '●', '★')
    # 轮次标识粘着形态「1-8奖励」:文字识别把同一行相邻的轮次和类型词合成一个结果时出现,前缀恰是「位面-轮次」才算
    # (「基础奖励」这类修饰词前缀仍然拒)。
    _GLUED_ROUND = re.compile(r'[1-3]\s*-\s*\d{1,2}')
    _TYPES = {'战斗': '普通战斗', '奖励': '奖励', '遭遇': '遭遇',
              '补给': '补给', '首领': 'boss', '巨星': '巨星'}

    def _match(t: str) -> str | None:
        if t in _TYPES:
            return _TYPES[t]
        for k in _TYPES:
            if t.endswith(k):
                _pre = t[:-len(k)]
                if (_pre in ('',) or _GLUED_ROUND.fullmatch(_pre)
                        or any(_pre.startswith(p) for p in _ALLOWED_PREFIX)):
                    return _TYPES[k]
        return None
    for t in ([ocr_texts[_hdr]] + ocr_texts[_hdr + 1:_hdr + 5]):
        _m = _match(t)
        if _m is not None:
            return _m
    return None


def parse_settlement_round(
        ocr_texts: list[str],
        round_caps: dict[int, tuple[str, ...]] | None = None,
) -> tuple[int, int] | None:
    """结算屏头部「X-Y」→ (plane, round)(纯函数)。run 重启残留结算屏时 loop 的轮次缓存已重置,会被兜底错记成 (1,1)——头部自身带「X-Y」,从这里恢复真值。
    守卫:只在头部(挑战成功/挑战结束)后 5 token 窗口内找;plane∈1-3、round ≤ node_round_cap;前后不得紧邻数字(防「11-6」粘连噪声的子串误取)。
    解析不出 → None(调用方保留 last-known 兜底值)。
    """
    _hdr = next((i for i, t in enumerate(ocr_texts)
                 if '挑战成功' in t or '挑战结束' in t), None)
    if _hdr is None:
        return None
    for t in ocr_texts[_hdr:_hdr + 5]:
        m = re.search(r'(?<!\d)([1-3])\s*-\s*(\d{1,2})(?!\d)', t)
        if m:
            plane, rnd = int(m.group(1)), int(m.group(2))
            if 1 <= rnd <= node_round_cap(plane, round_caps):
                return plane, rnd
    return None


def parse_settlement_hp(ocr_texts: list[str]) -> int | None:
    """结算屏「小队生命值<N>」→ hp_after(纯函数,可单测)。
    取含「生命值」的文本,解析其紧邻后方的数字——防「每损失20点小队生命值获得5」(投资策略描述,偶同屏)误取 20/5。
    越界(HP_MIN..HP_MAX)→ 丢弃。
    """
    for t in ocr_texts:
        # OCR 偶 garble「生命值」→「命值」(missing 生);两形态都匹配(实跑 on_round_end hp=0 根因)。
        for kw in ('生命值', '命值'):
            if kw in t:
                m = re.search(kw + r'\s*(\d+)', t)
                if m:
                    v = int(m.group(1))
                    if HP_MIN <= v <= HP_MAX:
                        return v
    return None


# 「数据统计」面板伤害列区(结算屏右侧):「数据统计」标题下方右列,每角色一行伤害值(「396.3万」形),
# 实测 token x∈[1196,1280]、行 y 随上阵数下探,区放宽留边。1080p 坐标(截图像素与游戏空间 1:1)。
_STAT_COL_RECT = (1130, 580, 1310, 860)


def parse_settlement_assets(ocr_texts: list[str]) -> dict[str, int | None]:
    """结算屏金币存量/等级/经验读数 → {'gold','level','xp_cur','xp_next'}(纯函数,可单测)。
    结算页有「金币总览 <获得>」与「存量 <当前>」两组金币数——存量才是当前金币(总览 = 本节点获得量);等级形「Lv.5」,经验形「4/20」。
    经验分数独立解析,不要求等级先读到(整帧识别漏「Lv.N」时不再连坐丢掉已读到的分数)。
    失败结算页无等级/经验 → 对应键 None;全部 best-effort,读不到 = None(宁缺勿造,不冒认)。
    """
    out: dict[str, int | None] = {'gold': None, 'level': None,
                                  'xp_cur': None, 'xp_next': None}
    for t in ocr_texts:
        if out['gold'] is None:
            m = re.search(r'存量\s*[:：]?\s*(\d+)', t)
            if m:
                out['gold'] = int(m.group(1))
        if out['level'] is None:
            m = re.search(r'Lv\.?\s*(\d{1,2})', t)
            if m:
                out['level'] = int(m.group(1))
        if out['xp_cur'] is None:
            m = re.search(r'(\d{1,3})\s*/\s*(\d{1,3})', t)
            if m:
                out['xp_cur'] = int(m.group(1))
                out['xp_next'] = int(m.group(2))
    return out


#: 结算屏等级/经验六边形 area(screen「货币战争-结算」):框住「Lv.N」与经验分数的小窗。
#: 六边形帧间位置固定(多帧量测一致);挑战失败页和终局页没有六边形,同矩形裁出无文字、自然得空值。
A_SETTLE_LEVEL_XP: str = '结算-等级经验六边形'

#: 六边形读数放大倍率:「Lv」小字与大号数字混排在深色底上,整帧识别系统性漏检;
#: 裁剪放大 2x 会把「2/4」读成「214」,3x 起两个分量干净可读。
_SETTLE_LEVEL_XP_SCALE: int = 3


def _read_settle_level_xp_once(
        ctx: SrContext, screen: MatLike) -> tuple[int | None, tuple[int, int] | None]:
    """六边形定点读(等级, 经验对),单帧:裁 area + 放大 + OCR;入参画面是 RGB。
    等级 = Lv 正则加 ``LEVEL_MIN..LEVEL_MAX`` 值域门;经验 = ``_parse_xp_pair``
    (斜杠被识成 1 的修复 + 经验表校验),等级作先验。
    area 缺失/裁空 → (None, None),写法同 ``_read_settle_gold_once`` 的容错。
    """
    rect = _area_rect(ctx, A_SETTLE_LEVEL_XP, SETTLEMENT_SCREEN)
    if rect is None:
        return None, None
    crop = screen[rect.y1:rect.y2, rect.x1:rect.x2]
    if crop.size == 0:
        return None, None
    up = cv2.resize(crop, (crop.shape[1] * _SETTLE_LEVEL_XP_SCALE,
                           crop.shape[0] * _SETTLE_LEVEL_XP_SCALE),
                    interpolation=cv2.INTER_CUBIC)
    texts = [r.data for r in ctx.ocr_service.get_ocr_result_list(image=up)]
    level = None
    for t in texts:
        m = re.search(r'Lv\.?\s*(\d{1,2})', t)
        if m:
            v = int(m.group(1))
            if LEVEL_MIN <= v <= LEVEL_MAX:
                level = v
                break
    xp = None
    for t in texts:
        xp = _parse_xp_pair(t, expected_level=level)
        if xp is not None:
            break
    return level, xp


def read_settle_level_xp(
        ctx: SrContext, screen: MatLike) -> tuple[int | None, tuple[int, int] | None]:
    """六边形等级/经验定点读(best-effort 壳):入参画面是 RGB;读不到/异常 → (None, None),不阻塞调用方。"""
    try:
        return _read_settle_level_xp_once(ctx, screen)
    except Exception:   # noqa: BLE001  观测面 best-effort(帧哨兵/识别链异常)
        return None, None


#: 结算屏右上角金币存量 area(screen「货币战争-结算」),只框数字区、排除左邻的金币图标(与备战 read_gold 同一收紧做法)。
A_SETTLE_GOLD: str = '结算-右上金币存量'

#: 金存量稳定门补采:入账计数器单调向上,单帧可能拿到入账前旧值,两帧一致才采信 / 取末帧(含义与量级出处 = cw_observation.read_gold_settled)。
#: 结算屏停留短,补采上限比备战侧少一帧。
SETTLE_GOLD_MAX_POLLS: int = 2
SETTLE_GOLD_INTERVAL_S: float = 0.5


def _read_settle_gold_once(ctx: SrContext, screen: MatLike) -> int | None:
    """右上角金币存量单帧读(裁 area + 3x 放大;area 缺失/裁空/越界 → None)。"""
    rect = _area_rect(ctx, A_SETTLE_GOLD, SETTLEMENT_SCREEN)
    if rect is None:
        return None
    crop = screen[rect.y1:rect.y2, rect.x1:rect.x2]
    if crop.size == 0:
        return None
    up = cv2.resize(crop, (crop.shape[1] * 3, crop.shape[0] * 3),
                    interpolation=cv2.INTER_CUBIC)
    v = _first_int([r.data for r in ctx.ocr_service.get_ocr_result_list(image=up)])
    if v is None or not (GOLD_MIN <= v <= GOLD_MAX):
        return None
    return v


def read_settle_gold(ctx: SrContext, screen: MatLike) -> int | None:
    """右上角金币数,读一次,不带稳定门(读不到是 ``None``);画面观察器读一帧要快,走这一个。
    结算页刚出现时右上角的数还会跳(入账在滚);bot 拿这个数入账,用带稳定门的 :func:`read_settle_gold_opt`。
    """
    try:
        return _read_settle_gold_once(ctx, screen)
    except Exception:   # noqa: BLE001  观测面 best-effort(帧哨兵/识别链异常)
        return None


def read_settle_gold_opt(ctx: SrContext, screen: MatLike) -> int | None:
    """结算屏右上角金币存量(稳定门版;None = 读不到)。全图解析的「存量 <N>」识别标志属旧版结算布局,当前版本读不到,战后金真值挂在右上角货币计数,本函数定点读它。
    稳定门:结算展示期计数仍在入账滚动,单帧可能拿旧值——首读失败补采一帧(渲染未就绪形态),帧间不一致取末帧;离线/单测无控制器退单帧读,行为与无门一致。
    边界:area 缺失/裁空/越界(GOLD_MIN..GOLD_MAX)或任何异常 → None,不猜,不毒化结算覆盖链。
    """
    try:
        return _read_settle_gold_gated(ctx, screen)
    except Exception:   # noqa: BLE001  观测面 best-effort(帧哨兵/识别链异常)
        return None


def _read_settle_gold_gated(ctx: SrContext, screen: MatLike) -> int | None:
    """``read_settle_gold_opt`` 主体(读数 + 稳定门;异常上抛由壳兜)。"""
    v = _read_settle_gold_once(ctx, screen)
    if v is None:
        # 渲染未就绪形态(时序批 h_001 空读后 h_003 起稳定):补采一帧再判。
        controller = getattr(ctx, 'controller', None)
        if controller is None or not hasattr(controller, 'screenshot'):
            return None
        try:
            time.sleep(SETTLE_GOLD_INTERVAL_S)
            frame = _reread_frame(ctx)
            v = None if frame is None else _read_settle_gold_once(ctx, frame)
        except Exception:   # noqa: BLE001  读链异常按补采不可得处理(截图异常已由 _reread_frame 归 None)
            return None
        if v is None:
            return None
    controller = getattr(ctx, 'controller', None)
    if controller is None or not hasattr(controller, 'screenshot'):
        return v   # 离线/单测:无真控制器,单帧读即全部能力
    last = v
    final = v
    disagreed = False
    for _ in range(SETTLE_GOLD_MAX_POLLS):
        try:
            time.sleep(SETTLE_GOLD_INTERVAL_S)
            screen2 = _reread_frame(ctx)
            nxt = None if screen2 is None else _read_settle_gold_once(ctx, screen2)
        except Exception:   # noqa: BLE001  读链异常按补采不可得处理(截图异常已由 _reread_frame 归 None)
            break
        if nxt is None:
            break
        final = nxt
        if nxt == last:
            break
        last = nxt
        disagreed = True
    if not disagreed:
        return final
    log.warning('[cw!] 结算金稳定门:首帧=%s 末帧=%s(帧间在动,采末帧=入账后真值)',
                v, final)
    return final


# ===== 「获得金币总览」面板息行读数 =====
# 面板行序(有息实拍帧定标):获得金币总览 / 基础奖励 / 利息 / 连胜 / 分隔线 / 掉落晶矿——息行在连胜之上(文档「基础收入+连胜奖励+利息」是枚举语序非空间行序);
# 息 = 0 时息行整行缺席、基础与连胜相邻(缺席 = 零值形态,不是失读)。

#: 「获得金币总览」面板读数带 area(screen「货币战争-结算」)。
#: 读数走本带裁剪 + 放大 OCR:整帧文字识别对金币列的小数值系统性漏检,裁剪放大后识别标志 / 息值 / 三分量全可读。
A_SETTLE_COIN_PANEL: str = '结算-金币总览面板带'

#: 息行基准带 area(息行在场时的行位定标)。无息形态该带被上移的连胜行占据:息行判别靠标签内容(「利息」)不靠行位,本带不作运行时候选过滤。
A_SETTLE_INTEREST_ROW: str = '结算-利息行'

#: 面板读数放大倍率:裁剪后放大再 OCR,面板整体 2x 已可读全分量,倍率再高无益。
_SETTLE_COIN_PANEL_SCALE: int = 2


def read_settle_interest_panel(ctx: SrContext, screen: MatLike | None) -> list:
    """「获得金币总览」面板区域裁剪 + 放大 OCR,禁全屏重扫。
    返回 items 坐标相对面板原点(裁剪坐标系),解析函数只用面板内相对几何。
    失败/无帧/area 缺失 → [](空列表 = 面板不在);异常也归 [],best-effort。"""
    if screen is None:
        return []
    try:
        rect = _area_rect(ctx, A_SETTLE_COIN_PANEL, SETTLEMENT_SCREEN)
        if rect is None:
            return []
        crop = screen[rect.y1:rect.y2, rect.x1:rect.x2]
        if crop.size == 0:
            return []
        up = cv2.resize(crop, (crop.shape[1] * _SETTLE_COIN_PANEL_SCALE,
                               crop.shape[0] * _SETTLE_COIN_PANEL_SCALE),
                        interpolation=cv2.INTER_CUBIC)
        return ctx.ocr_service.get_ocr_result_list(image=up, rect=None,
                                                   color_range=None,
                                                   crop_first=False)
    except Exception:   # noqa: BLE001  观测读数失败不阻塞调用方
        return []


def _panel_row_value(items: list, label: str,
                     allow_glued: bool) -> tuple[bool, int | None]:
    """面板 token 流指定标签行 → (标签在场?, 数值或 None;纯函数)。数值两形态:
    ①标签 token 粘连数值(「利息5」形;allow_glued 仅息行开放——连胜行带「×N」修饰,粘连式会把修饰数误当金额);
    ②同行(y 中心差 ≤30px)标签右侧最近的纯 1-2 位数字 token(息/分量金值域远小于 100,越界形 = OCR 噪声)。"""
    lab = next((it for it in items
                if label in (getattr(it, 'data', '') or '')), None)
    if lab is None:
        return False, None
    lab_txt = (getattr(lab, 'data', '') or '').strip()
    if allow_glued:
        m = re.search(re.escape(label) + r'[^0-9]{0,3}([0-9]{1,2})$',
                      lab_txt)
        if m:
            return True, int(m.group(1))
    lcy = lab.y + lab.h / 2
    lrx = lab.x + lab.w
    cands: list[tuple[float, int]] = []
    for it in items:
        t = (getattr(it, 'data', '') or '').strip()
        if not re.fullmatch(r'[0-9]{1,2}', t):
            continue
        cy = it.y + it.h / 2
        cx = it.x + it.w / 2
        if abs(cy - lcy) <= 30 and cx > lrx:
            cands.append((cx - lrx, int(t)))
    if cands:
        return True, min(cands)[1]
    return True, None


def parse_settle_interest(items: list) -> int | None:
    """「获得金币总览」面板息行读数(纯函数;输入 = :func:`read_settle_interest_panel` 产物)。三态:
    ``None`` = 面板识别标志不在 ∨ 息行在而数值失读(不计数,不冒认;0 是合法读数,失读非零值);
    ``0`` = 面板在而息行整行缺席(息 0 零值形态);``N > 0`` = 息行读数。
    """
    anchor = any('金币总览' in (getattr(it, 'data', '') or '')
                 for it in items)
    if not anchor:
        return None
    found, value = _panel_row_value(items, '利息', allow_glued=True)
    if not found:
        return 0
    return value


def parse_settle_coin_overview(items: list) -> dict[str, int | None]:
    """面板分量读数(纯函数):{'overview' 总览行, 'base' 基础奖励行, 'streak' 连胜行},各键 = 该行金额数值,行缺席/数值失读 = None。
    三读数齐才用于闭合校验对账;对账是留证面非计数门。"""
    out: dict[str, int | None] = {'overview': None, 'base': None,
                                  'streak': None}
    for key, label in (('overview', '获得金币总览'),
                       ('base', '基础奖励'), ('streak', '连胜')):
        _found, value = _panel_row_value(items, label, allow_glued=False)
        out[key] = value
    return out


def estimate_node_interest(gs: GameState, base_gold: int | None) -> int | None:
    """败局/补给轮息推算(纯读 kernel 公式,零状态写):息 = interest(基座金, resolved cap) + interest_flat,与 kernel round_start_income 的息分量同式。
    cap/flat 聚合自 gs.active_strategies(cap None 经 interest_cap_resolved 归一,0 = 有效覆写不折叠);base_gold = 推算基座金(备战帧金观察,战斗期间金库不变)。
    base_gold = None(基座从未观察/形态门关)→ 返回 None,该刻不计数;返回值恒 ≥ 0。
    """
    if base_gold is None:
        return None
    eff = aggregate_economy(list(gs.active_strategies.value or []))
    cap = interest_cap_resolved(eff.interest_cap_override)
    return interest(int(base_gold), cap) + int(eff.interest_flat_per_node)


def parse_streak(ocr_texts: list[str]) -> int | None:
    """结算屏「连胜×N」/「连败×N」→ 带符号 streak(连胜 + / 连败 −;纯函数可单测)。
    前缀连胜/连败 = 方向(备战 read_streak 只读大小无方向);前缀与尾随数字在同一 token,OCR 偶把 × 读成 x/X/*。
    失读(全帧无连胜/连败 token)→ None:与『连胜×0』的真 0 分写,消费链按 None 跳过。
    只认同一个识别框的形态;词和数字被拆成两个识别框时读不到,带识别框的读法在 parse_streak_items。
    """
    for t in ocr_texts:
        if '连胜' in t or '连败' in t:
            m = re.search(r'(\d+)', t)
            if m:
                n = int(m.group(1))
                return n if '连胜' in t else -n
    return None


#: 跨框兜底判「同一行」用的数:两个识别框的竖直中心相差不超过这么多像素,和 _panel_row_value 的同行判定是同一个数。
#: 依据:结算画面 37 对「词框 + ×框」实测相差 0..2 像素;面板相邻两行相隔约 50 像素。
_STREAK_SAME_ROW_DY: int = 30
#: 跨框兜底往右找「×N」的范围:词框右缘到数字框左缘不超过这么多像素。
#: 依据:头部横幅(词和数字中间隔着火焰图标)实测 +24..+28,面板行两个框叠着实测 -13..-1;窗口里没有别的「×」形识别框。
_STREAK_RIGHT_REACH: int = 150
#: 「×N」形识别框的字:乘号有时被读成 x、X、*,数字最多两位(通关首屏见过「×10」)。
_STREAK_COUNT_RE: re.Pattern[str] = re.compile(r'[×xX*]\s*(\d{1,2})')


def parse_streak_items(items: list) -> int | None:
    """结算画面「连胜×N」/「连败×N」→ 带符号 streak(连胜 + / 连败 −;纯函数,输入 = 整帧文字识别的全部识别框)。
    两道:① 词和数字在同一个识别框(「连胜×8」)→ parse_streak;② 没取到 → 含「连胜/连败」的词框同行右侧 _STREAK_RIGHT_REACH 像素内最近的「×N」形识别框取数,符号随词,排在前的词框先得。
    都没取到 → None(这一页没有这一行,或数字框没认出来):和『连胜×0』的真 0 分写,消费链按 None 跳过。
    """
    n = parse_streak([(getattr(it, 'data', '') or '') for it in items])
    if n is not None:
        return n
    for a in items:
        at = getattr(a, 'data', '') or ''
        if '连胜' not in at and '连败' not in at:
            continue
        acy, acx, arx = a.y + a.h / 2, a.x + a.w / 2, a.x + a.w
        best: tuple[float, int] | None = None
        for c in items:
            if c is a:
                continue
            m = _STREAK_COUNT_RE.fullmatch((getattr(c, 'data', '') or '').strip())
            if m is None:
                continue
            ccy, ccx = c.y + c.h / 2, c.x + c.w / 2
            if (abs(ccy - acy) <= _STREAK_SAME_ROW_DY and ccx > acx
                    and c.x - arx <= _STREAK_RIGHT_REACH
                    and (best is None or (ccx - acx) < best[0])):
                best = (ccx - acx, int(m.group(1)))
        if best is not None:
            return best[1] if '连胜' in at else -best[1]
    return None


def parse_settlement_progress(ocr_texts: list[str]) -> int | None:
    """结算屏「挑战进度 ±N」→ 带符号进度增量(纯函数):赢 = 正进度,输 = 负进度(战败屏数字前置形态 '-22' '挑战进度')。
    OCR 三形态:① 同 token 粘连('挑战进度+2');② 后随分离 token;③ 前置分离 token。
    注意「挑战成功」屏另有无符号累计值形态('挑战进度' '46')——裸数字无号 = 累计进度非增量,不取(防 -22 被记成 +46)。未读到 → None。
    """
    for i, t in enumerate(ocr_texts):
        if '挑战进度' not in t:
            continue
        # 形态①:同 token 粘连(挑战进度+2 / 挑战进度-22)
        m = re.search(r'挑战进度\s*([+-]\d+)', t)
        if m:
            return int(m.group(1))
        # 带符号数的独立 token:数字后面可以粘着一个带圈数字(战败屏读到「-22①」,
        # 圈号是数字旁边的标记,不属于进度值)
        _signed = r'^\s*([+-]\d+)\s*[\u2460-\u2473]?$'
        # 形态②:后随分离 token —— 仅带符号数(裸数字=累计值不取)
        if i + 1 < len(ocr_texts):
            m2 = re.search(_signed, ocr_texts[i + 1])
            if m2:
                return int(m2.group(1))
        # 形态③:前置分离 token('-22' '挑战进度',战败屏;同样要求独立带符号 token)
        if i > 0:
            m3 = re.search(_signed, ocr_texts[i - 1])
            if m3:
                return int(m3.group(1))
    return None


#: 结算屏胜负标识三态(``parse_settlement_verdict`` 返回值;analyze_screen extras ``verdict`` 键同值)。
#: 「挑战结束」三种画面都有:普通结算页(对局未终,仍有「继续挑战」)、终局页(没杀光的通关首屏或败局页,不说明输赢);团灭终局只在「挑战失败」页。
SETTLE_VERDICT_WIN: str = 'win'
SETTLE_VERDICT_ENDED: str = 'ended'
SETTLE_VERDICT_FAILED: str = 'failed'


def parse_settlement_verdict(ocr_texts: list[str]) -> str | None:
    """结算屏标题词 → 胜负标识三态(纯函数):「挑战成功」→ win;「挑战失败」→ failed(团灭);「挑战结束」→ ended(普通结算页的对局未终;终局页是没杀光的通关首屏或败局页,不单独说明输赢);三者皆无 → None(不冒认)。
    标题词判定只用子串包含、不走相似匹配:三个词共享 2 字前缀「挑战」,相似匹配在默认阈值下会放行兄弟词。
    判序 win → failed → ended;三词屏上互斥,序不影响结果。
    """
    if any('挑战成功' in (t or '') for t in ocr_texts):
        return SETTLE_VERDICT_WIN
    if any('挑战失败' in (t or '') for t in ocr_texts):
        return SETTLE_VERDICT_FAILED
    if any('挑战结束' in (t or '') for t in ocr_texts):
        return SETTLE_VERDICT_ENDED
    return None


def parse_settlement_won(ocr_texts: list[str]) -> bool | None:
    """结算屏胜负真值(纯函数):「挑战成功」→ 赢;「挑战进度」正 → 赢 / 负 → 输;其余(无法判定)→ None。
    输轮结算屏形态 = 「挑战结束」+ 前往结算(无「挑战成功」);「挑战结束」含平局式结束,不在此处判输,落 None 交进度符号分支。
    """
    verdict = parse_settlement_verdict(ocr_texts)
    if verdict == SETTLE_VERDICT_WIN:
        return True
    if verdict == SETTLE_VERDICT_FAILED:
        return False   # 团灭终局
    if parse_settlement_progress(ocr_texts) is not None:
        return parse_settlement_progress(ocr_texts) > 0
    return None


def parse_settlement_damage(items: list) -> int | None:
    """结算屏「数据统计」面板己方伤害求和 → damage_dealt(纯函数)。结算屏无敌方血量通道,己方角色伤害明细是与敌方剩余血量最接近的语义代理。
    判据:token = 「<数字>万」形(396.3万 → 3963000,金币明细裸数字无「万」天然区分),且检测框中心落在右列区 ``_STAT_COL_RECT``(排除左侧金币列同形噪声)。
    无命中 → None(面板不可见/OCR 未读,不冒认 0)。
    """
    x1, y1, x2, y2 = _STAT_COL_RECT
    total = 0
    hit = False
    for it in items:
        t = (getattr(it, 'data', '') or '').strip()
        m = re.fullmatch(r'(\d+(?:\.\d+)?)万', t)
        if not m:
            continue
        cx = it.x + (getattr(it, 'width', 0) or 0) / 2
        cy = it.y + (getattr(it, 'height', 0) or 0) / 2
        if x1 <= cx <= x2 and y1 <= cy <= y2:
            total += int(round(float(m.group(1)) * 10000))
            hit = True
    return total if hit else None



# ===== 结算屏三项遥测读数器(挑战进度填充率 / 基础伤害 / 未完成进度伤害) =====
# 设计出处:docs/develop/currency_war/strategy/05_observation.md §3.1。
# 读不到 = None:读数缺失显式可辨,不造假值。

#: 掉血说明 tooltip「小队生命值结算说明」整体区域(1080p;帧实测见 fixtures/settle_ocr/end_boss_win_with_breakdown_panel.png)。
#: tooltip 是进页瞬态子件(进页 2s 后即读不到),读点必须在进页窗口内(页 1 即读 / 钩子帧即读),miss 记 None 不阻塞。
_SETTLE_DMG_PANEL_RECT = Rect(1237, 485, 1702, 682)
#: 挑战进度条全槽(1080p;帧实测,end_loss/end_final_fail 两帧条槽左右端一致)。
#: 总格数未在帧内暴露,只产出 fill_ratio,格数换算由读端乘——避免 schema 绑死总格数。
_SETTLE_PROGRESS_BAR_RECT = Rect(710, 422, 1210, 444)
#: 列扫描判「该列已填充」的红像素占比阈值(条体 y 高 ~18px,抗边缘半红/压缩噪声)。
_PROGRESS_COL_FILL_RATIO = 0.3


def settle_page1_progress_sign(ocr_texts: list[str]) -> str | None:
    """结算页 1「挑战进度 ±N」符号三态('pos'/'neg'/None = OCR 未读到;纯函数)。
    ``None`` 是漏读不是败局真值——失败页须 'neg' 显式负增量才认败局,拿漏读置位会把 boss 胜局 run 判废。
    无 'zero' 态:游戏进度 UI 只渲染增量绝对值 ≥1 的带符号行,屏上不存在 '±0' 形态。
    """
    _pg = parse_settlement_progress(ocr_texts)
    if _pg is None:
        return None
    return 'pos' if _pg > 0 else 'neg'


def parse_settle_damage_breakdown(items: list) -> dict:
    """掉血说明 tooltip 三行 → 结算伤害分量(纯函数):输出 {'visible', 'damage_base', 'damage_unfinished_progress', 'heal_longline'}(输入 = tooltip 区域裁剪 OCR,禁全屏)。
    行定位 = 标签词(「基础伤害」「未完成进度伤害」「长线作战」,「未完成进度伤害」允许断词按「未完成」+「伤害」匹配);值 = 同行右侧最近带符号数字 token(y 中心差 ≤20px)或同 token 粘连。
    值域先验:基础伤害/未完成进度伤害恒 ≤ 0(无符号正值 = OCR 丢负号 → 拒信 None;裸「0」合法),长线作战为正(回血);visible = 标题或任一行标签命中,False = 面板不在场。
    """
    out: dict = {'visible': False, 'damage_base': None,
                 'damage_unfinished_progress': None, 'heal_longline': None}
    _rows = (('damage_base', ('基础伤害',), False),
             ('damage_unfinished_progress', ('未完成进度伤害', '未完成'), False),
             ('heal_longline', ('长线作战',), True))
    _title_hit = any('结算说明' in (getattr(it, 'data', '') or '') for it in items)
    _any_row = False
    for key, labels, _allow_positive in _rows:
        _lab = next((it for it in items
                     if any(lb in (getattr(it, 'data', '') or '') for lb in labels)), None)
        if _lab is None:
            continue
        _any_row = True
        # ① 同 token 粘连(基础伤害-10 / 长线作战+2):数字必须紧贴标签词尾
        _lab_txt = (getattr(_lab, 'data', '') or '').strip()
        _tail = re.search(r'(?:' + '|'.join(re.escape(lb) for lb in labels) + r')\s*([+−-]?)\s*(\d{1,3})$', _lab_txt)
        if _tail is not None:
            out[key] = _signed_value(_tail.group(1), _tail.group(2), _allow_positive)
            continue
        # ② 同行右侧最近带符号数字 token
        _lcy = _lab.y + (getattr(_lab, 'height', 0) or 0) / 2
        _lcx = _lab.x + (getattr(_lab, 'width', 0) or 0) / 2
        _cands = []
        for it in items:
            t = (getattr(it, 'data', '') or '').strip().replace('−', '-').replace('—', '-')
            _vm = re.fullmatch(r'([+]?)(-?)(\d{1,3})', t)
            if _vm is None:
                continue
            _cy = it.y + (getattr(it, 'height', 0) or 0) / 2
            _cx = it.x + (getattr(it, 'width', 0) or 0) / 2
            if abs(_cy - _lcy) <= 20 and _cx > _lcx:
                _cands.append((_cx - _lcx, _vm.group(2), _vm.group(3)))
        if _cands:
            _, _sign, _num = min(_cands)
            out[key] = _signed_value(_sign, _num, _allow_positive)
    out['visible'] = _title_hit or _any_row
    return out


def _signed_value(sign: str, digits: str, allow_positive: bool) -> int | None:
    """带符号数字 token → int(值域先验守卫;纯函数)。
    ``allow_positive=False`` 的行(基础伤害/未完成进度伤害)恒 ≤ 0:无符号正数 = OCR 丢负号、显式 '+' = 游戏该行不显正,都拒信 None;裸「0」合法。
    """
    v = int(digits)
    if sign == '-':
        return -v
    if allow_positive:
        return v
    return None if v > 0 else 0


def read_settle_damage_breakdown(ctx: SrContext, screen: MatLike | None) -> dict:
    """掉血说明 tooltip 区域裁剪 OCR → 三分量读数(区域读;禁全屏)。

    screen None(测试注入态/无帧)→ 全 None + visible False,不冒认。
    """
    if screen is None:
        return {'visible': False, 'damage_base': None,
                'damage_unfinished_progress': None, 'heal_longline': None}
    try:
        items = ctx.ocr_service.get_ocr_result_list(
            image=screen, rect=_SETTLE_DMG_PANEL_RECT, crop_first=True)
        return parse_settle_damage_breakdown(items)
    except Exception as e:   # noqa: BLE001  观测读数失败不阻塞调用方
        log.warning('[cw-settle] 伤害分量 tooltip 读取失败(不阻塞): %s', e)
        return {'visible': False, 'damage_base': None,
                'damage_unfinished_progress': None, 'heal_longline': None}


def parse_progress_fill_ratio(screen: MatLike | None) -> float | None:
    """挑战进度条红色填充列扫描 → fill_ratio ∈ [0,1](纯像素,无 OCR;可单测)。
    列的红像素占比 ≥ ``_PROGRESS_COL_FILL_RATIO`` 记已填充,fill_ratio = 最右填充列右缘占全槽宽比;条不可见/帧缺 → None。
    只对页 1 帧调用:进度条只在页 1 存在,页 2 帧同一矩形罩在 HP 心形图标上会恒定读出假值;调用方用页 1 标记词「点击空白加速」做帧态门。
    """
    if screen is None:
        return None
    try:
        r = _SETTLE_PROGRESS_BAR_RECT
        bar = np.asarray(screen)[r.y1:r.y2, r.x1:r.x2, :3]
        if bar.size == 0:
            return None
        red = ((bar[:, :, 0].astype(int) - bar[:, :, 1].astype(int) > 50)
               & (bar[:, :, 0].astype(int) - bar[:, :, 2].astype(int) > 50)
               & (bar[:, :, 0].astype(int) > 100))
        col_frac = red.mean(axis=0)
        filled = col_frac >= _PROGRESS_COL_FILL_RATIO
        if not filled.any() or red.sum() < 30:
            return None
        last = int(np.max(np.nonzero(filled)[0]))
        return round((last + 1) / filled.shape[0], 4)
    except Exception:   # noqa: BLE001  像素读数 best-effort
        return None


# ===== 结算演出页「挑战进度」变化值的定点读(画面观察器调;一条龙暂不消费) =====


#: 演出页读区:心形宝石右边的带正负号数(优先)。
A_SETTLE_ANIM_DELTA_SIDE: str = '结算-演出-进度变化值-右侧'
#: 演出页读区:心形宝石下面的带正负号数(右边各档都没有时的兜底)。
A_SETTLE_ANIM_DELTA_UNDER: str = '结算-演出-进度变化值-下方'

#: 红字颜色范围(RGB):负数的字;只用在读数上,不进识别标志。
_SETTLE_ANIM_RED_RANGE: list[list[int]] = [[150, 20, 25], [255, 140, 150]]
#: 绿字颜色范围(RGB):正数的字;只用在读数上,不进识别标志。
_SETTLE_ANIM_GREEN_RANGE: list[list[int]] = [[40, 150, 80], [200, 255, 220]]
#: 纯数字的字高门槛(原尺寸像素):真数字高 50 到 88,滚动数字叠出的碎块不超过 29,挡碎块。
_SETTLE_ANIM_MIN_DIGIT_HEIGHT: int = 40
#: 放大倍率档,从小到大逐档试;2 倍是为 1 倍读不出、2 倍读得出的红字帧。
_SETTLE_ANIM_SCALES: tuple[int, ...] = (1, 2)


def _ocr_anim_delta_rect(
        ctx: SrContext, screen: MatLike, rect: Rect, *,
        color_range: list[list[int]] | None, scale: int) -> list:
    """读区单次识别(裁剪、按颜色过滤、放大后识别):入参画面是 RGB。
    1 倍档走识别服务自带的路:整帧按颜色范围过滤、再裁出读区、只识别这一小块;
    放大档先裁出读区放大,再交给识别服务过滤识别(过滤逐像素,先裁后滤结果相同、更快)。
    """
    if scale == 1:
        return ctx.ocr_service.get_ocr_result_list(
            image=screen, color_range=color_range, rect=rect, crop_first=True)
    crop = screen[rect.y1:rect.y2, rect.x1:rect.x2]
    if crop.size == 0:
        return []
    up = cv2.resize(crop, (crop.shape[1] * scale, crop.shape[0] * scale),
                    interpolation=cv2.INTER_CUBIC)
    return ctx.ocr_service.get_ocr_result_list(
        image=up, color_range=color_range, rect=None, crop_first=False)


def _pick_anim_delta(results: list, *, signed_only: bool, scale: int,
                     height_gate: bool) -> int | None:
    """从一次识别的结果里挑进度变化值(纯函数):读不到给 ``None``。
    ``signed_only`` = 只认自带正负号的词(不限颜色那一路),否则认纯数字或自带符号的数
    (正负号由颜色定,词里的符号弃用——识别时负号可能丢也可能带出,都不拒)。
    ``height_gate`` = 字高门槛:识别框高先折算回原尺寸(除以
    ``scale``)再比 ``_SETTLE_ANIM_MIN_DIGIT_HEIGHT``,挡滚动数字叠出的碎块。
    """
    for r in results:
        t = (getattr(r, 'data', '') or '').strip()
        if signed_only:
            if re.fullmatch(r'[+-]\d+', t) is None:
                continue
            return int(t)
        if re.fullmatch(r'[+-]?\d+', t) is None:
            continue
        if height_gate and r.h / scale < _SETTLE_ANIM_MIN_DIGIT_HEIGHT:
            continue
        # 返回绝对值:主循环按颜色统一加符号(红负绿正),词里的符号弃用防双重取负
        return abs(int(t))
    return None


def _read_anim_delta(ctx: SrContext, screen: MatLike) -> int | None:
    """:func:`read_settle_anim_progress_delta` 主体(读数;异常上抛由壳兜)。"""
    side = _area_rect(ctx, A_SETTLE_ANIM_DELTA_SIDE, SETTLEMENT_ANIM_SCREEN)
    under = _area_rect(ctx, A_SETTLE_ANIM_DELTA_UNDER, SETTLEMENT_ANIM_SCREEN)
    missing = [name for name, rect in (
        (A_SETTLE_ANIM_DELTA_SIDE, side), (A_SETTLE_ANIM_DELTA_UNDER, under))
        if rect is None]
    if missing:
        log.warning('[cw][settle-anim] 演出页的读区没建档,这一帧读不到它们: %s', missing)
    # 心形宝石右边优先:红字、绿字各识别一次,只有一边读到数就是它(红字负、绿字正);
    # 两边都读到时不取任何一边、两边都没读到时,都退到不限颜色识别一次、只认自带正负号的词。
    # 1 倍读不到按放大档再试一遍。
    for scale in _SETTLE_ANIM_SCALES:
        if side is None:
            break
        red = _pick_anim_delta(
            _ocr_anim_delta_rect(ctx, screen, side,
                                 color_range=_SETTLE_ANIM_RED_RANGE, scale=scale),
            signed_only=False, scale=scale, height_gate=True)
        green = _pick_anim_delta(
            _ocr_anim_delta_rect(ctx, screen, side,
                                 color_range=_SETTLE_ANIM_GREEN_RANGE, scale=scale),
            signed_only=False, scale=scale, height_gate=True)
        if (red is None) != (green is None):
            return -red if red is not None else green
        unsigned = _pick_anim_delta(
            _ocr_anim_delta_rect(ctx, screen, side, color_range=None, scale=scale),
            signed_only=True, scale=scale, height_gate=True)
        if unsigned is not None:
            return unsigned
    # 右边各档都没有:心形宝石下面兜底,不限颜色,只认自带正负号的词(不限字高)。
    if under is None:
        return None
    return _pick_anim_delta(
        _ocr_anim_delta_rect(ctx, screen, under, color_range=None, scale=1),
        signed_only=True, scale=1, height_gate=False)


def read_settle_anim_progress_delta(ctx: SrContext, screen: MatLike) -> int | None:
    """结算演出页「挑战进度」旁带正负号的数(int;读不到/异常 → ``None``,不阻塞调用方)。

    读法:心形宝石右边的读区优先——红字过滤、绿字过滤各识别一次,只有一边读到纯数字
    (字高折算回原尺寸后 ≥ ``_SETTLE_ANIM_MIN_DIGIT_HEIGHT``)就是它,红字是负数、绿字是正数;
    红绿两边都读到时不取任何一边,退到不限颜色识别一次、只认自带正负号的词;1 倍读不到按
    ``_SETTLE_ANIM_SCALES`` 里的下一档放大再试;右边各档都没有,再看心形宝石下面的读区
    (不限颜色,只认自带正负号的词)。负号由颜色定、不靠识别出的字。
    只收运行上下文 ``ctx`` 和一帧画面(``screen``,RGB,1920×1080),不依赖画面观察器、
    不依赖对局上下文,也不判断这一帧是不是演出页——这件事由调用方保证(画面观察器靠
    读屏精准命中);读区坐标从画面档「货币战争-结算-演出」按区域名取。读区没建档时
    记一条告警、给 ``None``。一条龙的战斗等待暂不消费(见 ``cw_screen_battle_wait.py`` 的 TODO)。
    """
    try:
        return _read_anim_delta(ctx, screen)
    except Exception:   # noqa: BLE001  观测面 best-effort(帧哨兵/识别链异常)
        return None


# ===== 结算画面的「认一遍」和「拼遥测行」(画面 op 和 MCP 的画面观察器调的都是这一段) =====


@dataclass
class SettlementFrameReading:
    """结算画面一帧的读数(认一遍的产物)。每一项都是读这一帧时的值;读不到的是 ``None``,不伪造。

    生命值和置信度成对:读到数字 = 值加置信度 1.0;「挑战失败」(团灭)页读不到数字按 0 算、
    置信度也是 1.0;别的页读不到 = ``None`` 加置信度 0(上报时过不了置信度门,不写)。
    """

    #: 整图文字识别的全部文字(下面多数读数都从这里面解析出来)。
    ocr_texts: list[str] = field(default_factory=list)
    #: 战后小队生命值。
    hp_after: int | None = None
    hp_confidence: float = 0.0
    #: ``win``(挑战成功)/ ``ended``(挑战结束)/ ``failed``(挑战失败)/ ``None``(标题没读到)。
    verdict: str | None = None
    #: 杀没杀光:挑战成功 = 真;败局页(进度为负)= 假;挑战结束 = ``None``。
    killed: bool | None = None
    #: 连胜连败,带正负号(连胜 +,连败 −);这一页没有这一行时是 ``None``。
    streak: int | None = None
    #: 挑战进度的变化(败局页才有)。
    progress_delta: int | None = None
    #: 头部的节点类型词(普通战斗 / 奖励 / 首领 / 遭遇);和「X-Y」粘在一起时读不出。
    node_type: str | None = None
    #: 头部「X-Y」:(位面, 轮次)。
    plane_round: tuple[int, int] | None = None
    #: 等级/经验金币读数(键 ``gold`` / ``level`` / ``xp_cur`` / ``xp_next``):
    #: ``parse_settlement_assets`` 的整图解析结果,等级与经验被六边形定点读覆盖(定点优先、整图兜底)。
    assets: dict = field(default_factory=dict)
    #: 下面六项是遥测用的读数(伤害和进度条),不进状态容器。
    damage_dealt: int | None = None
    progress_fill_ratio: float | None = None
    damage_base: int | None = None
    damage_unfinished_progress: int | None = None
    damage_breakdown_visible: bool = False
    heal_longline: int | None = None

    @property
    def level(self) -> int | None:
        """等级(「Lv.5」);读不到是 ``None``。"""
        return self.assets.get('level')

    @property
    def xp(self) -> tuple[int, int] | None:
        """经验 (当前, 升级需要);两样缺一样就是 ``None``。"""
        cur, nxt = self.assets.get('xp_cur'), self.assets.get('xp_next')
        return (int(cur), int(nxt)) if cur is not None and nxt is not None else None


def read_settlement_frame(
        ctx: SrContext, screen: MatLike, *,
        round_caps: dict[int, tuple[str, ...]] | None = None,
) -> SettlementFrameReading:
    """认一遍:从一张结算画面截图读出这一帧上不用再截图就能读的全部读数。
    不点击、不截图、不写状态(写状态在 ``report_settlement_frame``,operations/cw_screen/cw_screen_settlement_observer.py)。
    右上角金币不在这里读,由调用方按需要单独调 ``read_settle_gold``(读一次)或 ``read_settle_gold_opt``(带稳定门,首读失败会等一下再截一帧)。

    Args:
        ctx: 运行上下文。
        screen: 画面(RGB,1920×1080)。
        round_caps: 各位面的轮次上限(校验头部「X-Y」用);``None`` = 按默认长度校验。
    """
    items = ctx.ocr_service.get_ocr_result_list(
        image=screen, rect=None, crop_first=False)
    texts = [r.data for r in items]
    hp = parse_settlement_hp(texts)
    if hp is None and parse_settlement_verdict(texts) == SETTLE_VERDICT_FAILED:
        hp = 0   # 团灭 = 生命值 0 是确定的真值;团灭页上常读不到数字
    panel = read_settle_damage_breakdown(ctx, screen)
    assets = parse_settlement_assets(texts)
    # 六边形定点读优先,整图解析作兜底(整帧识别对六边形里的「Lv.N」系统性漏检)
    hex_level, hex_xp = read_settle_level_xp(ctx, screen)
    if hex_level is not None:
        assets['level'] = hex_level
    if hex_xp is not None:
        assets['xp_cur'], assets['xp_next'] = hex_xp
    return SettlementFrameReading(
        ocr_texts=texts,
        hp_after=hp,
        hp_confidence=1.0 if hp is not None else 0.0,
        verdict=parse_settlement_verdict(texts),
        killed=parse_settlement_won(texts),
        streak=parse_streak_items(items),
        progress_delta=parse_settlement_progress(texts),
        node_type=parse_settlement_node_type(texts),
        plane_round=parse_settlement_round(texts, round_caps=round_caps),
        assets=assets,
        damage_dealt=parse_settlement_damage(items),
        # 填充率只对页 1 帧读:页 2 帧的矩形罩在生命值的心形上,会恒定读出假值
        progress_fill_ratio=(parse_progress_fill_ratio(screen)
                             if any('点击空白加速' in t for t in texts) else None),
        damage_base=panel['damage_base'],
        damage_unfinished_progress=panel['damage_unfinished_progress'],
        damage_breakdown_visible=panel['visible'],
        heal_longline=panel['heal_longline'],
    )


def round_outcome_from_reading(reading: SettlementFrameReading, *, plane: int, round_num: int,
                               comp_tag: str, node_type: str = '普通战斗') -> RoundOutcome:
    """把一帧的结算读数拼成遥测行 ``RoundOutcome``(位面、轮次、阵容标签由调用方给)。

    节点类型的取法:结算画面头部的类型词优先,但调用方传的是 ``boss`` 时不被画面上的词覆盖
    (画面上的词把「战斗」读错会把首领战的期望拉低);画面上读不出就用调用方传的。
    """
    from sr_od.application.currency_war.kernel.cw_performance import RoundOutcome
    st_node = reading.node_type
    if st_node is not None and st_node != node_type and node_type != 'boss':
        log.info('[cw-settle] node_type 结算屏真值「%s」覆盖传入「%s」',
                 st_node, node_type)
        node_type = st_node
    return RoundOutcome(
        round_num=round_num, plane=plane, node_type=node_type, comp_tag=comp_tag,
        hp_after=reading.hp_after if reading.hp_after is not None else 0,
        hp_confidence=reading.hp_confidence,
        streak=reading.streak,
        killed=reading.killed,
        progress_delta=reading.progress_delta,
        damage_dealt=reading.damage_dealt,
        progress_fill_ratio=reading.progress_fill_ratio,
        damage_base=reading.damage_base,
        damage_unfinished_progress=reading.damage_unfinished_progress,
        damage_breakdown_visible=reading.damage_breakdown_visible,
        heal_longline=reading.heal_longline,
    )
