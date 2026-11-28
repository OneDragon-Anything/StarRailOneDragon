"""货币战争 结算画面的读法:战后生命值、胜负、连胜连败、挑战进度、等级经验、伤害。

结算画面三个:「货币战争-结算」(带「继续挑战」的那一页)、「货币战争-结算-失败」(败局页)、
「货币战争-挑战失败」(团灭页),读法是同一套。入口是 :func:`read_settlement_frame`(认一遍):
整图文字识别一次,下面的 ``parse_*`` 纯函数都从这一份文字里解析。两处调它:MCP 的画面观察器
(经 ``observe_settlement_screen``,operations/cw_screen/cw_screen_settlement_observer.py)和 bot 的
战斗等待状态机(``CwScreenBattleWait._record_round_outcome``,它把读数拼成遥测行再上报)。

各种 ``parse_*`` 是纯函数(可单测)。位面和阵容标签由调用方传入(结算画面上没有阵容);
节点类型和位面轮次优先取画面头部的词。

共享常量(HP_MIN/HP_MAX)在 ``cw_obs_core``。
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
    _area_rect,
    _first_int,
)
from sr_od.application.currency_war.obs.cw_observation import _reread_frame
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import (
        GameState,
    )
    from sr_od.application.currency_war.kernel.cw_performance import RoundOutcome

#: 结算三个画面名(currency_war_settlement.yml / currency_war_settlement_fail.yml 等的 screen_name)。
SETTLEMENT_SCREEN: str = '货币战争-结算'
SETTLEMENT_FAIL_SCREEN: str = '货币战争-结算-失败'
CHALLENGE_FAILED_SCREEN: str = '货币战争-挑战失败'


def parse_settlement_node_type(ocr_texts: list[str]) -> str | None:
    """结算屏节点类型(纯函数;r366)→ 中文标准词或 None。

    权威源 = 结算屏自身头部:``挑战成功/挑战结束`` 后 1-4 个 token 内
    出现的类型词(奖励/战斗/遭遇/补给/首领)。实跑 token 形态
    (局48 七轮已实测确认):
    - reward: ['挑战成功','奖励','Lv.3',...]
    - battle: ['挑战成功','1-3X点','战斗','火热连胜×1',...]('1-N'带 OCR 噪声)
    - encounter: ['挑战结束','遭遇','火热连胜×0',...]
    精确 token 匹配(非包含):'基础奖励'≠'奖励' 不会误中(r260 弃结算屏
    OCR 的旧顾虑是全屏搜'奖励'误中金币区——邻位窗口+精确匹配根除)。
    读时点 = record outcome 那一刻的同一张屏,零跨帧状态,首节点覆盖。
    """
    _TYPES = {'战斗': '普通战斗', '奖励': '奖励', '遭遇': '遭遇',
              '补给': '补给', '首领': 'boss', '巨星': '巨星'}
    _hdr = next((i for i, t in enumerate(ocr_texts)
                 if '挑战成功' in t or '挑战结束' in t), None)
    if _hdr is None:
        return None
    # 窗口扩到 hdr 自身(OCR 把头部与类型词粘成
    # '挑战成功战斗' 的形态)+ 带前缀形态匹配(emoji/词缀 '👩首领')。
    # 前缀白名单(而非长度门——'基础奖励' 4 字也过长度门,实测误中):
    # 允许 = 头部词本身(粘着)与 ≤1 个装饰字符(emoji/点号);修饰词
    # 前缀('基础''火热'等)不在白名单 → 拒。
    _ALLOWED_PREFIX = ('挑战成功', '挑战结束', '👩', '●', '★')
    _TYPES = {'战斗': '普通战斗', '奖励': '奖励', '遭遇': '遭遇',
              '补给': '补给', '首领': 'boss', '巨星': '巨星'}

    def _match(t: str) -> str | None:
        if t in _TYPES:
            return _TYPES[t]
        for k in _TYPES:
            if t.endswith(k):
                _pre = t[:-len(k)]
                if _pre in ('',) or any(_pre.startswith(p) for p in _ALLOWED_PREFIX):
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
    """结算屏头部「X-Y」→ (plane, round)(纯函数;缺陷①修 a)。

    relaunch 残留结算屏场景(根因):run 启动首帧即结算屏(上一进程留下),
    loop 的 last-known plane/round 缓存已被 reset → read_phase_round 兜底 (1,1)
    → 残留屏上的真实轮次(如 r6 结算)被错记成 r1。结算屏**头部自身**带
    「X-Y」轮次标识(实跑 token 形态:['挑战结束','1-6','战斗',...],与
    parse_settlement_node_type 同一窗口),此处直接解析恢复真值。

    - 只在头部(挑战成功/挑战结束)后 5 token 窗口内找(防误中远处数字对);
    - 值域守卫:plane∈1-3(嵌进正则字符类)+ round ≤ :func:`node_round_cap`
      (位面化随场字段:round 字符类放宽两位数 ``\\d{1,2}``——「1-10」
      形修饰局结算读数不再整体不匹配;round 上限后置校验,cap None = 回退
      默认长度);位面/轮次越界 = OCR 假阳;
    - 前后不得紧邻数字(``(?<!\\d)``/``(?!\\d)``:防「11-6」这类粘连噪声的子串误取)。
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
    """结算屏「小队生命值<N>」→ hp_after(纯函数,可单测;P1.5)。

    取含「生命值」的文本,解析其**紧邻后方**的数字(``生命值\\s*(\\d+)``)—— 紧邻而非首部/尾部,
    防「每损失20点小队生命值获得5」(投资策略描述,偶同屏)误取 20/5。越界(HP_MIN..HP_MAX)→ 丢弃。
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


#「数据统计」面板伤害列区(结算屏右侧;win/ended 两 fixture 实测校准)
# ——「数据统计」标题下方右列,每角色一行伤害值(「396.3万」形,
# 实测 token x∈[1196,1280]、行 y 随上阵数下探;区放宽留边)。1080p 坐标
# (项目既有前提,截图像素与游戏空间 1:1)。
_STAT_COL_RECT = (1130, 580, 1310, 860)


def parse_settlement_assets(ocr_texts: list[str]) -> dict[str, int | None]:
    """结算屏金币存量/等级/经验读数 → {'gold','level','xp_cur','xp_next'}
    (纯函数,可单测;05-battle §1「结算屏 hp/gold/level 写 session」的
    gold/level 读口,期望态结算覆盖点消费)。

    证据口径(EXPECTED_STATE.md §1 节引 win 帧亲读):结算页含「金币总览
    <获得>」与「存量 <当前>」两组金币数——**存量**才是当前金币(总览=本
    节点获得量);等级形「Lv.5」,经验形「4/20」。失败结算页无等级/经验
    (败局链读数口径,05-battle §1)→ 对应键 None。全部 best-effort:
    读不到 = None(宁缺勿造,不冒认)。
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
            if m and out['level'] is not None:
                out['xp_cur'] = int(m.group(1))
                out['xp_next'] = int(m.group(2))
    return out


#: 结算屏右上角金币存量 area(screen「货币战争-结算」;坐标单一真相源)。
#: 只框数字区(排除左邻金币图标),备战 read_gold 同款收紧先例。
A_SETTLE_GOLD: str = '结算-右上金币存量'

#: 金存量稳定门补采参数(含义与量级出处 = cw_observation.read_gold_settled:
#: 入账计数器单调向上,单帧可能拿到入账前旧值,两帧一致才采信/取末帧)。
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
    """右上角金币数,读一次(不带稳定门;读不到是 ``None``)。

    画面观察器走这一个:agent 读一帧要快,稳定门每回至少等 0.5 秒再截一张。右上角的数在
    结算页刚出现时还会跳(入账在滚),读到入账前的数时,下一帧备战的观察会重新读到对的。
    bot 拿这个数入账,用带稳定门的 :func:`read_settle_gold_opt`。
    """
    try:
        return _read_settle_gold_once(ctx, screen)
    except Exception:   # noqa: BLE001  观测面 best-effort(帧哨兵/识别链异常)
        return None


def read_settle_gold_opt(ctx: SrContext, screen: MatLike) -> int | None:
    """结算屏右上角金币存量(稳定门版;None = 读不到)。

    为什么存在:``parse_settlement_assets`` 的「存量 <N>」识别标志属旧版结算布局,
    当前版本 token 流无该词 → 胜局金解析全失败(已实测确认 run_20260918_084010 结算
    帧 .debug/temp/currency_war/redesign/fixtures/settle_ocr/window_batch/
    h_004_084253.png 亲读 + 当日 6/6 胜局读失败警告),战后金真值入口全灭。
    真值实际挂在**右上角货币计数**(同帧实证:计数 11 = 账本 7 + 获得金币
    总览 4,分毫不差),本函数定点读它。
    稳定门(纪律单一源 = cw_observation.read_gold_settled,`w489_sim_real_gap/`
    审计感知面):计数器可在结算展示期仍在入账滚动(settle_ocr 时序批实测
    165656..165808 帧 9,9,空,空,13),单帧可能拿旧值 → 首读失败补采一帧
    (渲染未就绪形态),读到后帧间不一致取末帧 + 冲突保留证据;控制器不可得
    (离线/单测)退单帧读,行为与无门一致。边界:area 缺失/裁空/越界
    (GOLD_MIN..GOLD_MAX)→ None,不猜;任何异常(帧不可下标/识别链故障)
    → None,观测面 best-effort 不毒化结算覆盖链。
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


# ===== 「获得金币总览」面板息行读数(T-27 公司契约条件分支,来源 A)=====
# 行序铁证(有息实拍帧亲读定标):获得金币总览/基础奖励/利息/连胜/分隔线/
# 掉落晶矿——息行在连胜**之上**(economy.md §11「基础收入+连胜奖励+利息」
# 是枚举语序非空间行序);息 = 0 时息行整行缺席,基础与连胜相邻(缺席 =
# 零值形态非失读)。定标帧 = window_batch 批 h_004_012710(有息,总览 7 =
# 基础 4 + 息 2 + 连胜 1)/ h_004_084253(无息)。

#: 「获得金币总览」面板读数带 area(screen「货币战争-结算」;坐标
#: 单一真相源)。读数走本带裁剪 + 放大 OCR——全帧 det 对金币列小数值
#: 系统性漏检(定标两帧全帧 token 流币值全缺/仅剩 1 枚,与
#: read_settle_gold_once 同款 det 天花板),裁剪放大后识别标志/息值/三分量
#: 全可读(暖读 ~0.1s)。
A_SETTLE_COIN_PANEL: str = '结算-金币总览面板带'

#: 息行基准带 area(息行在场时的行位定标记录)。无息形态该带被上移的
#: 连胜行占据——息行判别靠标签 token 内容(「利息」)非行位,本带作
#: 行序对账基准,不作运行时候选过滤。
A_SETTLE_INTEREST_ROW: str = '结算-利息行'

#: 面板读数放大倍率(裁剪后放大再 OCR,read_settle_gold_once 3x 同族;
#: 面板整体 2x 已可读全分量,倍率再高无益)。
_SETTLE_COIN_PANEL_SCALE: int = 2


def read_settle_interest_panel(ctx: SrContext, screen: MatLike | None) -> list:
    """「获得金币总览」面板区域裁剪 + 放大 OCR(来源 A 读链;区域读,
    禁全屏重扫)。返回裁剪坐标系 items(坐标相对面板原点,解析函数只
    用面板内相对几何);失败/无帧/area 缺失 → [](空列表 = 面板不在,
    消费端按不计数短路)。best-effort,异常不毒化结算覆盖链。"""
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
    """面板 token 流指定标签行的数值双出(标签在场?, 数值或 None;
    纯函数)。数值两形态(实测定标):①标签 token 粘连数值(「利息5」
    形;allow_glued 门——仅息行开放,连胜行带「×N」次数修饰,粘连式
    会把修饰数误当金额);②标签 + 独立数值 token(定标两帧实态):同行
    (y 中心差 ≤30px,2x 帧行距 ~100px)标签右侧最近纯 1-2 位数字 token
    (fullmatch 门把「×0」类带乘号修饰天然排除在候选外)。数值域由
    1-2 位正则约束(息/分量金当前值域远小于 100,越界形 = OCR 噪声)。"""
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
    """「获得金币总览」面板息行读数(纯函数,可单测;输入 =
    :func:`read_settle_interest_panel` 产物)。三态语义(T-27 迭代设计
    来源 A 计数判据,消费端按 None 不计数/0 与 N 入账):

    - ``None`` = 面板识别标志不在(异常形态,该刻不计数,宁缺勿造,不猜)
      ∨ 息行在而数值失读(0 是合法读数,失读非零值,不冒认);
    - ``0`` = 面板在而息行整行缺席(息 0 零值形态,1-1 帧实证);
    - ``N > 0`` = 息行读数。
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
    """面板分量读数(纯函数;闭合校验兜底用,消费纪律 = 三读数齐才
    对账):{'overview' 总览行, 'base' 基础奖励行, 'streak' 连胜行},
    各键 = 该行金额数值,行缺席/数值失读 = None(best-effort;全帧 det
    天花板下分量值可读率有限,对账是留证面非计数门)。"""
    out: dict[str, int | None] = {'overview': None, 'base': None,
                                  'streak': None}
    for key, label in (('overview', '获得金币总览'),
                       ('base', '基础奖励'), ('streak', '连胜')):
        _found, value = _panel_row_value(items, label, allow_glued=False)
        out[key] = value
    return out


def estimate_node_interest(gs: GameState, base_gold: int | None) -> int | None:
    """败局/补给轮息推算(T-27 来源 B/C 计数单一源;纯读 kernel 公式,
    零状态容器写):息 = ``interest(基座金, resolved cap) + interest_flat``
    (kernel round_start_income 息分量同式,economy.md §10.1 收入口径;
    cap/flat 聚合链 = aggregate_economy ← gs.active_strategies,live/sim
    同一单一源,cap None 经 interest_cap_resolved 归一,0 = 有效覆写不
    折叠)。

    - ``base_gold`` = 推算基座金(来源 B = 出战前最后备战帧金观察,战斗
      期间金库不变故计数刻现读 gs.gold 即该值;来源 C = 同口径备战帧
      gs.gold 观察——常规形态备战帧已锚定本节点,「获取补给之后」已定案下
      即领取前真值;「自动弹」形态无备战帧 → 宿主形态门宁缺不传);
      ``None`` = 基座从未观察/形态门关 → 返回 None,该刻宁缺不计数
      (接管局基座污染/读缺同此);
    - 返回值 ≥ 0(公式天然非负;负金按 0 计,interest 同源)。
    """
    if base_gold is None:
        return None
    eff = aggregate_economy(list(gs.active_strategies.value or []))
    cap = interest_cap_resolved(eff.interest_cap_override)
    return interest(int(base_gold), cap) + int(eff.interest_flat_per_node)


def parse_streak(ocr_texts: list[str]) -> int | None:
    """结算屏「连胜×N」/「连败×N」→ 带符号 streak(连胜 + / 连败 −;纯函数可单测)。

    fixture 核实:结算屏 OCR 含 '连胜×0' 形态,**前缀连胜/连败 = 方向**(read_streak
    备战只读 magnitude 无方向)。OCR 偶把 × 读成 x/X/*;前缀与尾随数字在同一 token。
    失读(全帧无连胜/连败 token)→ None:『连胜×0』真 0 与失读 None 分写,None 化后
    消费链守卫 = 结算观察半 None 跳过沿用(原 is_losing_streak None 行守卫已随
    死代码清偿移除)。
    """
    for t in ocr_texts:
        if '连胜' in t or '连败' in t:
            m = re.search(r'(\d+)', t)
            if m:
                n = int(m.group(1))
                return n if '连胜' in t else -n
    return None


def parse_settlement_progress(ocr_texts: list[str]) -> int | None:
    """结算屏「挑战进度 ±N」→ 带符号进度增量(纯函数;用户点破接)。

    **胜负+扣血的游戏内真值记录**(用户:「扣血其实就是战斗失败,这个玩法里
    应该有记录」):赢 = 正进度(挑战进度 +2,live 11:32 样本),输 = 负进度(M41 已实测确认
    「2-1战斗 -22 挑战进度」——**数字前置**形态)。OCR 三形态:
    ① 同 token 粘连('挑战进度+2');
    ② 后随分离 token('挑战进度' '+2';注意「挑战成功」屏另有**无符号累计值**形态
      '挑战进度' '46' —— 裸数字无号 = 累计进度非 delta,不取,防 -22 被记成 +46);
    ③ 前置分离 token('-22' '挑战进度',战败屏)。
    未读到 → None。
    """
    for i, t in enumerate(ocr_texts):
        if '挑战进度' not in t:
            continue
        # 形态①:同 token 粘连(挑战进度+2 / 挑战进度-22)
        m = re.search(r'挑战进度\s*([+-]\d+)', t)
        if m:
            return int(m.group(1))
        # 形态②:后随分离 token —— 仅带符号数(裸数字=累计值不取)
        if i + 1 < len(ocr_texts):
            m2 = re.search(r'^\s*([+-]\d+)$', ocr_texts[i + 1].strip())
            if m2:
                return int(m2.group(1))
        # 形态③:前置分离 token('-22' '挑战进度',战败屏;同样要求独立带符号 token)
        if i > 0:
            m3 = re.search(r'^\s*([+-]\d+)$', ocr_texts[i - 1].strip())
            if m3:
                return int(m3.group(1))
    return None


#: 结算屏胜负标识三态(``parse_settlement_verdict`` 返回值;analyze_screen extras ``verdict`` 键同值)。
#: 三词为结算屏标题区互斥形态:胜利 / 本轮战败或平局式结束(对局未终,仍有「继续挑战」)/ 团灭终局。
SETTLE_VERDICT_WIN: str = 'win'
SETTLE_VERDICT_ENDED: str = 'ended'
SETTLE_VERDICT_FAILED: str = 'failed'


def parse_settlement_verdict(ocr_texts: list[str]) -> str | None:
    """结算屏标题词 → 胜负标识三态(纯函数):「挑战成功」→ win;「挑战失败」→ failed(团灭);
    「挑战结束」→ ended(本轮战败/平局式结束,对局未终);三者皆无 → None(不冒认)。

    标题词判定只用子串包含、不走 LCS 相似:三个词两两共享 2 字前缀「挑战」,
    相似匹配在 4 字词默认阈值下会放行兄弟词(画面档标题 area 以收紧 lcs 拒兄弟词,
    解析这一侧以子串包含拒兄弟词——两侧口径一致:1 字误读 → None,绝不反向)。
    判序 win → failed → ended 与 ``parse_settlement_won`` 一致;三词屏上互斥,序不影响结果。
    """
    if any('挑战成功' in (t or '') for t in ocr_texts):
        return SETTLE_VERDICT_WIN
    if any('挑战失败' in (t or '') for t in ocr_texts):
        return SETTLE_VERDICT_FAILED
    if any('挑战结束' in (t or '') for t in ocr_texts):
        return SETTLE_VERDICT_ENDED
    return None


def parse_settlement_won(ocr_texts: list[str]) -> bool | None:
    """结算屏胜负真值(纯函数):「挑战成功」→ 赢;「挑战进度」正 → 赢 / 负 → 输;
    其余(无法判定)→ None。输轮结算屏形态 = 「挑战结束」+ 前往结算(无「挑战成功」)。

    标题词分支委托 ``parse_settlement_verdict``(标题词→语义映射单一源):
    win → True;failed(团灭终局)→ False;ended 不在此处判输——「挑战结束」含平局式结束,
    ``killed`` 单一语义 = 「挑战成功」胜利标志,ended 落 None 交进度符号分支。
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
    """结算屏「数据统计」面板己方伤害求和 → damage_dealt(纯函数)。

    已定案:结算屏无敌方血量通道,「数据统计」面板的**己方角色伤害明细**
    是 enemy_hp_after 的最接近语义代理(面板求和≈总输出,与敌方剩余血量强
    负相关)。面板**就在结算屏本体右侧列**(win/ended 两 fixture 已实测确认:
    「数据统计」标题 (~1120,554) 下方,每角色一行「试用」徽标 + 伤害值
    「396.3万」/「137.0万」形,**无需点开放大镜子面板**)——本函数与
    ``parse_settlement_hp`` 消费**同一帧**全图 OCR(``items`` 带坐标,按
    image 缓存零额外识别),读点 = ``_record_round_outcome`` 记录时点
    (继续挑战点击前),零跨帧状态。

    判据(双守卫):① token = 「<数字>万」形(``396.3万`` → 3963000;金币
    明细的裸数字 10/5/4 无「万」后缀,天然区分);② 检测框中心落在右列
    区(``_STAT_COL_RECT``;左侧金币列同形噪声的第二道防线)。求和所有
    命中行;无命中 → None(面板不可见/OCR 未读,不冒认 0)。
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
# 设计出处 = docs/develop/currency_war/strategy/05_observation.md §3.1(持久落点;迭代工作原稿=SETTLE_OCR_DESIGN §1.5/§2/§3(离线设计批,
# 坐标为帧实测提案,窗口标定 C1-C6 待实机复核)。
# 背景:λ 基座攻击点名「OCR 前置零进展」——脱删失 / 幅度授权需要结算屏
# 三项真值(进度幅度绝对值 + 伤害两分量),本段建真值通道;读不到 = None(删失
# 显式可辨,不造假值)。

#: 掉血说明 tooltip「小队生命值结算说明」整体区域(1080p;帧实测 =
#: fixtures/settle_ocr/end_boss_win_with_breakdown_panel.png)。tooltip 为**进页瞬态**
#: 子件(REAL_MACHINE_COLLECTION_1.md:新采 帧 2s 后 0 命中,首批 4/7 系进页瞬窗)
#: → 读点必须在进页窗口内(页1 即读 / 钩子帧即读),miss 记 None 不阻塞。
_SETTLE_DMG_PANEL_RECT = Rect(1237, 485, 1702, 682)
#: 挑战进度条全槽(1080p;帧实测,end_loss/end_final_fail 两帧条槽左右端一致)。
#: 总格数(每位面满条对应进度上限)未在帧内暴露,只产出 fill_ratio,格数换算
#: 由读端在校准(C2)后乘——避免 schema 绑死总格数。
_SETTLE_PROGRESS_BAR_RECT = Rect(710, 422, 1210, 444)
#: 列扫描判「该列已填充」的红像素占比阈值(条体 y 高 ~18px,抗边缘半红/压缩噪声)。
_PROGRESS_COL_FILL_RATIO = 0.3


def settle_page1_progress_sign(ocr_texts: list[str]) -> str | None:
    """结算页 1「挑战进度 ±N」符号三态('pos'/'neg'/None=OCR 未读到;纯函数)。

    三用途:① boss 胜局页1 判别(='pos',见 ``is_boss_win_settle_page1``);
    ② 失败页分支置位标志门(='neg' 显式负增量才认败局——None 是 OCR 偶漏,两种
    形态页都可能漏,拿漏读当败局真值置位标志会把 boss 胜局 run 判废,真通关永不
    判 win);③ 页1 暂存消费方自读。调用方要几种判定就自己拿 sign 比较,勿按
    bool 再读一遍 OCR。

    符号论域边界(审计补:为何无 'zero' 态):``parse_settlement_progress``
    的正则语法上允许 0(``[+-]\\d+`` 可匹配 '+0'/'-0'),但游戏进度 UI **只
    渲染增量绝对值 ≥1 的带符号行**——0 变化不渲染增量行,屏上不存在 '±0'
    形态可被 OCR 读到,故 0 归入 neg 桶无实际触发面;None(整行漏读)已单列,
    是唯一真实存在的「非 pos 非 neg」态。
    """
    _pg = parse_settlement_progress(ocr_texts)
    if _pg is None:
        return None
    return 'pos' if _pg > 0 else 'neg'


def parse_settle_damage_breakdown(items: list) -> dict:
    """掉血说明 tooltip 三行 → 结算伤害分量(纯函数,可单测)。

    输入 = tooltip 区域 OCR 结果(``items`` 带坐标;生产走区域裁剪 OCR,禁全屏)。
    输出 ``{'visible': bool, 'damage_base': int|None,
    'damage_unfinished_progress': int|None, 'heal_longline': int|None}``。

    - 行定位 = 标签词(「基础伤害」「未完成进度伤害」「长线作战」;长词抗噪,
      「未完成进度伤害」允许 OCR 断词,按「未完成」+「伤害」两个识别标志匹配);
    - 值 = 同行右侧最近带符号数字 token(行判据 y 中心差 ≤ 20px,帧实测行距 ~33px)
      或同 token 粘连(「基础伤害-10」);
    - 值域先验:基础伤害/未完成进度伤害恒 ≤ 0(负=扣血)——无符号正值 = OCR
      丢负号 → 拒信记 None(docs/develop/currency_war/strategy/05_observation.md §3.1(迭代工作面原稿 SETTLE_OCR_DESIGN §3);「0」裸数字合法(进度打满
      游戏可显 0);长线作战为正(回血);
    - visible = 标题「结算说明」命中 ∨ 任一行标签命中(标题偶 garble,行标签
      在场即面板在场;False = 面板不在场,可分「不在场」vs「在场解析失败」);
    - 符号形变:OCR 常见 −(U+2212)/— 归一到 '-'。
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

    ``allow_positive=False`` 的行(基础伤害/未完成进度伤害)应恒 ≤ 0:显式
    '-' → 负值;无符号正数 = OCR 丢负号 → 拒信 None(docs/develop/currency_war/strategy/05_observation.md §3.1(迭代工作面原稿 SETTLE_OCR_DESIGN §3);
    显式 '+' 同拒(游戏该行不显正);裸「0」合法。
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

    判据:进度条槽 ``_SETTLE_PROGRESS_BAR_RECT`` 内,列的红像素占比 ≥
    ``_PROGRESS_COL_FILL_RATIO`` 记该列已填充;fill_ratio = 最右填充列的右缘
    占全槽宽比(进度条为**连续填充**(C2 已定案:连续条,总长=位面节点数),
    前缀列扫描对刻度分隔免疫)。红 = RGB 通道 R 显著高于 G/B(条体为红填充,
    槽底为暗色)。条不可见(红像素质量过低)/帧缺 → None,不冒认 0。

    **只对页 1 帧调用**:进度条只在页 1(「点击空白加速」帧)存在;
    页 2 帧的同一矩形罩在 HP 心形图标上,橙金色像素满足红色判据 → 恒定假值
    (夜间语料批 3 局 boss 行同读 0.392 = 页 2 心形的确定性读数)。调用方
    (``read_round_outcome``)用页 1 标记词「点击空白加速」做帧态门。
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
    #: ``parse_settlement_assets`` 的原始结果(键 ``gold`` / ``level`` / ``xp_cur`` / ``xp_next``)。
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

    不点击、不截图、不写状态——写状态在 ``report_settlement_frame``
    (operations/cw_screen/cw_screen_settlement_observer.py)。两处调它:MCP 的画面观察器(经
    ``observe_settlement_screen``)和战斗等待状态机的结算观测回路(bot)——两边读的是同一段代码。

    右上角金币不在这里读,由调用方按需要单独调 ``read_settle_gold``(读一次)或
    ``read_settle_gold_opt``(带稳定门,首读失败会等一下再截一帧)。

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
    return SettlementFrameReading(
        ocr_texts=texts,
        hp_after=hp,
        hp_confidence=1.0 if hp is not None else 0.0,
        verdict=parse_settlement_verdict(texts),
        killed=parse_settlement_won(texts),
        streak=parse_streak(texts),
        progress_delta=parse_settlement_progress(texts),
        node_type=parse_settlement_node_type(texts),
        plane_round=parse_settlement_round(texts, round_caps=round_caps),
        assets=parse_settlement_assets(texts),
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


def read_round_outcome(ctx: SrContext, screen: MatLike, *, plane: int, round_num: int,
                       comp_tag: str, node_type: str = '普通战斗') -> RoundOutcome:
    """结算画面 → 遥测行 ``RoundOutcome``:认一遍再拼行(两步合成一个入口)。"""
    return round_outcome_from_reading(
        read_settlement_frame(ctx, screen), plane=plane, round_num=round_num,
        comp_tag=comp_tag, node_type=node_type)
