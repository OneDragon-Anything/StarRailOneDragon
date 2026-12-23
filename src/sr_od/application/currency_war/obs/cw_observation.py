"""货币战争备战屏观测:备战截图 → 状态容器直写 + 轻量回执(read_game_state)。
只管备战屏 reads(gold/hp/level/phase_round/shop/bench_full);简报 reads 在 cw_briefing_obs、结算 reads 在 cw_settlement_obs、
共享 helper/常量在 cw_obs_core(消费方一律直连 owner 模块 import,本模块不再 re-export)。
每字段用 _ocr(rect=...) 定区域读,不合并重复文本(地图版按文本聚合,两张同阵营牌会撞键丢一张;list 版保留全部)。
读不到时回执里是给 bot 用的保守值、不抛错(gold 默认 0 → plan 不买;hp 走开局先验或沿用);给 agent 的读数不看这些值,看读数函数交回来的「读到了没有」标记(规则出处 flow/screen-op.md §2);shop 开启帧 HP 区空,plan-time 读不到 hp,非读取器坏。
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import cv2
import numpy as np
from cv2.typing import MatLike

from one_dragon.base.geometry.rectangle import Rect
from one_dragon.utils import cv2_utils, str_utils
from one_dragon.utils.file_utils import get_project_root
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_economy import (
    XP_TO_NEXT_LEVEL,
    effective_cost,
)
from sr_od.application.currency_war.kernel.cw_exec_state import (
    get_node_ledger,
    ledger_node_type,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    NodeChain,
    ShopSlot,
    TokenCell,
    carried_value_origin,
    game_state_from_ctx,
    is_opening_seed,
)
from sr_od.application.currency_war.kernel.cw_node_schedule import (
    node_round_cap,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    A_GOLD,
    A_GOLD_ICON,
    A_PHASE,
    A_SHOP_CARD_PREFIX,
    GOLD_MAX,
    GOLD_MIN,
    HP_MAX,
    HP_MIN,
    LEVEL_MAX,
    LEVEL_MIN,
    MAGNIFIED_OCR_SCALE,
    SCREEN_NAME,
    SHOP_SCREEN_NAME,
    _area_rect,
    _first_int,
    _ocr,
)
from sr_od.application.currency_war.kernel.cw_observe import obs_conflict
from sr_od.application.currency_war.kernel.cw_vocab import ShopCard
from sr_od.application.currency_war.obs.cw_identity_obs import (
    ensure_portrait_templates,
    identify_character,
    resolve_char_name,
)
from sr_od.context.frame_source import frame_is_live
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from one_dragon.base.screen.template_info import TemplateInfo
    from sr_od.application.currency_war.obs.cw_shop_refresh_obs import (
        ShopRefreshButton,
    )


def _expected_level(plane: int, round_num: int) -> int:
    """阶段期望等级,单一源 = cw_economy._expected_level,本函数只做参数序 (plane, round_num) 转接(防止两处副本漂移)。
    level 不可 OCR 时作兜底:≈ 真实等级,使 economy level_val≈0(不误判欠等级 → 不滥升)。
    """
    from sr_od.application.currency_war.kernel.cw_economy import (
        _expected_level as _econ_expected_level,
    )
    return _econ_expected_level(round_num, plane)


# ===== 备战单字段读取(读不到 → bot 用的保守值,回执带可读位)=====
#: 金币图标模板在模板库里的位置:目录名、模板名(assets/template/<目录名>/<模板名>/)。货币战争的杂项模板统一放 cw_others。
_GOLD_ICON_TMPL_DIR: str = 'cw_others'
_GOLD_ICON_TMPL_ID: str = 'gold_icon'
#: 模板(官方成品图的整张画布)缩放到 1080p 画面上的宽、高,实机标定的值;原图原尺寸入库,缩放在这里做。
#: 历史帧上 56 到 59 都能把图标找出来,58 的余量(到线的最低分减不到线的最高分)最大。
_GOLD_ICON_TMPL_SIZE: tuple[int, int] = (58, 58)
#: mask.png 是硬币本体向内收这么多像素(画布上的像素)得到的;从掩码的右缘换算本体右缘要加回去。
_GOLD_ICON_MASK_INSET: int = 2
#: 数字裁片从硬币本体右缘往右隔这么多像素开始。
_GOLD_ICON_GAP: int = 2
#: 金币图标模板匹配的采信线。匹配上的历史帧最低 0.908,没匹配上的最高 0.689;不能往下调——
#: 降到 0.689 以下,金币入账时图标闪动的那一帧会被认成金币。
_GOLD_ICON_TM_THR: float = 0.8


def _gold_icon_template(ctx: SrContext) -> TemplateInfo | None:
    """取金币图标模板(框架的模板加载器读入的原尺寸原图和掩码)。目录不在、原图或掩码读不出来、两者尺寸不一致 → None,记一条警告。"""
    template = ctx.template_loader.get_template(_GOLD_ICON_TMPL_DIR, _GOLD_ICON_TMPL_ID)
    if (template is None or template.raw is None or template.mask is None
            or template.mask.shape[:2] != template.raw.shape[:2]):
        log.warning('[cw!] 金币图标模板读不到,读金币一律按读不到处理: %s/%s',
                    _GOLD_ICON_TMPL_DIR, _GOLD_ICON_TMPL_ID)
        return None
    return template


def _find_gold_icon(ctx: SrContext, screen: MatLike, *,
                    screen_name: str = SCREEN_NAME,
                    icon_size: tuple[int, int] = _GOLD_ICON_TMPL_SIZE,
                    ) -> tuple[float, int] | None:
    """找金币图标,返回 (最高分, 数字裁片左边界在 1080p 画面上的列号);找不到 → None。
    带掩码的模板匹配:模板 = 官方成品图的整张画布缩放到 ``icon_size``(原图用面积插值,掩码用最近邻),搜索框 = ``screen_name`` 画面档「标识-金币图案」,采信线 _GOLD_ICON_TM_THR。
    数字裁片的左边界 = 硬币本体右缘往右 _GOLD_ICON_GAP 个像素。本体右缘从 mask.png 读(最右边一列不是 0 的地方,加上向内收的 _GOLD_ICON_MASK_INSET),按缩放比换算到画面上;从缩放前的掩码读,最近邻缩放会把右缘量偏。
    ``icon_size``:金币图标在画面上的渲染尺寸,随画面布局不同而不同(备战 58,见 _GOLD_ICON_TMPL_SIZE;别的画面传自己的实测值)。
    通道口径:入参画面是 RGB 三通道(框架截图口径),模板原图也是 RGB,掩码是单通道;本函数不产出图像。"""
    box = _area_rect(ctx, A_GOLD_ICON, screen_name)
    if box is None:
        return None
    template = _gold_icon_template(ctx)
    if template is None:
        return None
    mask = template.mask if template.mask.ndim == 2 else template.mask[:, :, 0]
    raw = cv2.resize(template.raw, icon_size, interpolation=cv2.INTER_AREA)
    res = cv2_utils.match_template(
        screen[box.y1:box.y2, box.x1:box.x2], raw, _GOLD_ICON_TM_THR,
        mask=cv2.resize(mask, icon_size, interpolation=cv2.INTER_NEAREST),
        only_best=True, ignore_inf=True)
    if res.max is None:
        return None
    body_right = int(np.flatnonzero(mask.any(axis=0))[-1]) + 1 + _GOLD_ICON_MASK_INSET
    digit_left = round(body_right * icon_size[0] / template.raw.shape[1]) + _GOLD_ICON_GAP
    return float(res.max.confidence), box.x1 + res.max.x + digit_left


def read_gold_opt(ctx: SrContext, screen: MatLike, *,
                  screen_name: str = SCREEN_NAME,
                  icon_size: tuple[int, int] = _GOLD_ICON_TMPL_SIZE,
                  ) -> int | None:
    """当前金币;读不到 → None。先在商店按钮下半块里找金币图标(带掩码的模板匹配,搜索框 = ``screen_name`` 画面档「标识-金币图案」,模板 = 官方成品图的整张画布缩放到 ``icon_size``),找到后从硬币本体右缘往右 2 个像素起只裁数字、放大后识别;每一框文字去掉首尾空白后按框从左到右拼,整串是数字、且在 GOLD_MIN 到 GOLD_MAX 之间才采。图标没找到 = 这一帧金币那一块不是平常的显示(被面板盖住、画面在过渡、入账时图标在闪),按读不到处理,不换裁法补读。参数默认值 = 备战画面;金币控件布局不同(图标渲染尺寸/区域框不同)的画面传自己的画面名与模板尺寸。
    通道口径:入参画面是 RGB 三通道(框架截图口径),本函数不产出图像。"""
    hit = _find_gold_icon(ctx, screen, screen_name=screen_name, icon_size=icon_size)
    if hit is None:
        return None
    rect = _area_rect(ctx, A_GOLD, screen_name)
    if rect is None:
        return None
    crop = screen[rect.y1:rect.y2, hit[1]:rect.x2]
    if crop.size == 0:
        return None
    up = cv2.resize(crop, None, fx=MAGNIFIED_OCR_SCALE, fy=MAGNIFIED_OCR_SCALE,
                    interpolation=cv2.INTER_CUBIC)
    text = ''.join((r.data or '').strip() for r in
                   sorted(ctx.ocr_service.get_ocr_result_list(image=up), key=lambda r: r.x))
    if not text.isdecimal():
        return None
    v = int(text)
    return v if GOLD_MIN <= v <= GOLD_MAX else None


def read_gold(ctx: SrContext, screen: MatLike) -> int:
    """当前金币(底部右侧数字)。读不到/越界 → 0(plan 不买,安全保守);0 是给 bot 用的;给 agent 的读数看回执的可读位。
    gold 数字小 + stylized,native det 几乎总漏 → 裁 area 后放大 3x 再 OCR;area 已收紧到只含 gold 数字(排除隔壁 G0/0 货币)。
    读值走 read_gold_settled 稳定门:读金瞬间数字在动,单帧读会拿到入账前旧值。
    """
    v = read_gold_settled(ctx, screen)
    return 0 if v is None else v


#: 金稳定门补采帧数上限(首帧之外最多再采 3 帧,间隔见 GOLD_SETTLE_INTERVAL_S)。
#: 首帧之后无条件补采一次:读到和首帧一致就返回,所以静止画面每次至少多花一个间隔
#: (传探针可把这段等待藏进别的读数里,见 read_gold_settled 的 probe 参数)。
GOLD_SETTLE_MAX_POLLS: int = 3
#: 金稳定门补采间隔(秒)。局收入入账计数器从起跳到停约 1s 量级,
#: 0.5s 步长下 3 帧覆盖 ~1.5s 足够越过入账窗;再长会拖慢每个 read_game_state。
GOLD_SETTLE_INTERVAL_S: float = 0.5

#: 「文本-难度」数字区徽记带上沿(裁片内 y,1080p 像素):徽记占 y 0..45、数字带 y≥55,取 48 留双向安全距。
_DIFFICULTY_EMBLEM_BAND_Y: int = 48

#: 数字带内一列黑像素占比 ≥ 此值 = 旗外背景整列抹白:OTSU 阈值随明暗浮动,旗外背景
#: 会被归黑读成数字前的「1」;数字没有贯穿整个数字带的竖笔,不会误伤。
_DIFFICULTY_SOLID_COL_RATIO: float = 0.9

#: 难度合理带下限,滤掉 OTSU 纹理噪声/徽记残影读出的一位数:难度恒为两至三位数,
#: 压低类词缀叠加最坏(难度修改器 -4 + 简单模式 -3 + 退化 -5)最低探到 ~30,20 留裕量。
_DIFFICULTY_MIN: int = 20
#: 难度合理带上限(沿用简报解析 parse_enemy_difficulty 的越界线 300)。
#: 刻意不取 200:敌方溢出阈值 200 是合法游戏态,200 封顶会在溢出区致盲。
_DIFFICULTY_MAX: int = 300


@dataclass(frozen=True)
class GoldProbe:
    """金币稳定门的首读:值和读的时刻(time.monotonic() 口径);value 为 None = 首读没读到。
    给调用方在「读别的之前」先把金币读一次,稳定门补采以它为首帧,第一次补采只睡到「离首读满一个间隔」为止。
    """

    value: int | None
    at: float


def start_gold_probe(ctx: SrContext, screen: MatLike) -> GoldProbe:
    """先读一次金币,记下时刻,交给 :func:`read_gold_settled` 的 ``probe``。"""
    return GoldProbe(value=read_gold_opt(ctx, screen), at=time.monotonic())


def read_gold_settled(ctx: SrContext, screen: MatLike,
                      probe: GoldProbe | None = None) -> int | None:
    """带稳定门的金读数(读不到/越界 → None):局收入在轮/位面切换后入账计数器仍在跳,单帧读会把未入账旧值当真值;
    同读点补采重读,两帧一致才采信,不一致取末帧(计数器单调向上,末帧即入账后真值)+ obs_conflict 保留证据 + warning。
    控制器不可得(离线/单测)或 frame_is_live() 为假 → 退单帧读(历史图没有「稍后再读」);probe = 事先做好的首读,传了就以它为首帧不再读 screen。
    """
    first_at: float | None = None
    if probe is None:
        v = read_gold_opt(ctx, screen)
    else:
        v = probe.value
        first_at = probe.at
    if v is None:
        return None
    if not frame_is_live():
        return v   # 离线帧:单帧读即全部能力,不补采实时窗口
    controller = getattr(ctx, 'controller', None)
    if controller is None or not hasattr(controller, 'screenshot'):
        return v   # 离线/单测:无真控制器,单帧读即全部能力
    last = v
    final = v
    disagreed = False
    for _i in range(GOLD_SETTLE_MAX_POLLS):
        try:
            if _i == 0 and first_at is not None:
                # 首读之后调用方读过别的东西:只补足离首读不满一个间隔的那一段
                remain = GOLD_SETTLE_INTERVAL_S - (time.monotonic() - first_at)
                if remain > 0:
                    time.sleep(remain)
            else:
                time.sleep(GOLD_SETTLE_INTERVAL_S)
            screen2 = _reread_frame(ctx)
            nxt = None if screen2 is None else read_gold_opt(ctx, screen2)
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
    obs_conflict('gold', v, final, screen,
                 verdict=('采新-多帧稳定门(读金期间数字在动:局收入入账计数器/'
                          '动画,单帧读会拿入账前旧值;取末帧=入账后真值;'
                          '复现高频回查收入入账时序)'),
                 source='gold_settle_gate')
    log.warning('[cw!] gold 稳定门:首帧=%s 末帧=%s(帧间在动,采末帧)', v, final)
    return final


def read_refresh_probs(ctx: SrContext, screen: MatLike) -> dict[int, float] | None:
    """商店开态的概率条 → {费用档 1-5: 概率};读不到 → None(消费方退基线)。
    为什么读屏:投资环境轮岗每备战阶段随机翻倍一个费用档,概率条直接印在商店面板上,OCR 即真值,无需建模哪个档被翻倍。
    消费方:plan._sample_cost(刷新找牌蒙特卡洛)/ refresh 价值评估。
    """
    from sr_od.application.currency_war.kernel.cw_obs_core import (
        SHOP_SCREEN_NAME,
        _area_rect,
    )
    rect = _area_rect(ctx, '按钮-刷新概率表', SHOP_SCREEN_NAME)   # 概率条在开商店子态屏
    if rect is None:
        return None
    from sr_od.application.currency_war.data.cw_shop_odds import parse_prob_bar
    # 全图 OCR 后按 rect 过滤:read_game_state 链同帧多 reader 共享一次全图识别(帧级缓存)。
    texts = [r.data for r in _ocr(ctx, screen, rect)]
    return parse_prob_bar(texts)


_HP_DIGITS_RE: re.Pattern[str] = re.compile(r'[0-9]+')


def _parse_hp_int(texts: list[str]) -> int | None:
    """把血量区域的文字识别结果解析为合法血量整数;非纯数字、多候选或越界 → None。
    识别区域「文本-剩余血量」已收紧至仅含数字本身;拒绝含杂字的串(如「6品3」「1广」)与多块候选,避免正则截取首段数字制造假低血读数。
    """
    vals: list[int] = []
    for raw in texts:
        s = (raw or '').strip()
        if not s:
            continue
        if _HP_DIGITS_RE.fullmatch(s) is None:
            return None
        v = int(s)
        if not (HP_MIN <= v <= HP_MAX):
            return None
        vals.append(v)
    if len(vals) != 1:
        return None
    return vals[0]


def read_hp_opt(ctx: SrContext, screen: MatLike) -> int | None:
    """读取备战画面当前小队剩余血量;读不到、越界或双通道冲突 → None(默认值由调用方定)。
    原生全图通道与 3 倍放大通道双读交叉验证:仅接受严格纯数字且落在 HP_MIN..HP_MAX 的单候选;两通道一致或仅单侧有效时采信有效值,
    两通道均合法但数值不同 → 记录冲突证据并返回 None。不做 OTSU 全局二值化兜底:遮挡/暗背景时全局阈值会把边框线条拉白造出假数字。
    """
    rect = _area_rect(ctx, '文本-剩余血量')
    v_native = _parse_hp_int([r.data for r in _ocr(ctx, screen, rect)])
    v_up = _parse_hp_int([r.data for r in _ocr_upscaled(ctx, screen, rect)])
    if v_native is not None and v_up is not None and v_native != v_up:
        obs_conflict(
            'hp', v_native, v_up, screen,
            verdict='拒信-双通道不一致(原生与3倍放大读出不同纯数字,返回None交上层沿用,不偏信单侧)',
            source='hp_dual_pass',
        )
        log.warning(f'[cw!] hp 双通道不一致:原生={v_native} 放大={v_up} → 拒信返回None')
        return None
    return v_native if v_up is None else v_up


def _ocr_upscaled(ctx: SrContext, screen: MatLike, rect: Rect | None,
                  scale: int = 3) -> list:
    """裁剪 + 放大后 OCR:小字区域(XP 条/等级数字)原生分辨率下 paddle det 漏检,3x CUBIC 放大后恢复读数。"""
    if rect is None:
        return []
    if screen is None:
        # 测试注入态(mock ocr_service,screen 不承载像素;仓内既有约定)→ 不裁剪直接透传
        return ctx.ocr_service.get_ocr_result_list(image=screen, rect=rect, crop_first=False)
    crop = screen[rect.y1:rect.y2, rect.x1:rect.x2]
    if crop.size == 0:
        return []
    up = cv2.resize(crop, (crop.shape[1] * scale, crop.shape[0] * scale),
                    interpolation=cv2.INTER_CUBIC)
    return ctx.ocr_service.get_ocr_result_list(image=up)


def _ocr_upscaled_binarized(ctx: SrContext, screen: MatLike, rect: Rect | None,
                            scale: int = 3) -> list:
    """裁剪 + 放大 + OTSU 二值化后 OCR(_ocr_upscaled 的对比度增强变体),只作其读空后的第二级重试。
    低对比背景上金色费用数字放大仍漏时,OTSU 全局阈值把数字从底色分离;二值化对彩色小字有信息损失,不可作第一级(会伤及放大即可读的帧)。
    """
    if rect is None:
        return []
    if screen is None:
        return ctx.ocr_service.get_ocr_result_list(image=screen, rect=rect, crop_first=False)
    crop = screen[rect.y1:rect.y2, rect.x1:rect.x2]
    if crop.size == 0:
        return []
    up = cv2.resize(crop, (crop.shape[1] * scale, crop.shape[0] * scale),
                    interpolation=cv2.INTER_CUBIC)
    gray = cv2.cvtColor(up, cv2.COLOR_RGB2GRAY)
    _, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return ctx.ocr_service.get_ocr_result_list(image=cv2.cvtColor(bw, cv2.COLOR_GRAY2RGB))


def read_level_raw_opt(ctx: SrContext, screen: MatLike) -> int | None:
    """「文本-等级」区直读等级(无任何兜底;None=失读,调用方决定退路);放大读,值域 LEVEL_MIN..LEVEL_MAX 外按失读处理。
    read_level(决策)与 read_game_state(三源解析基值)共用本直读,prep_actions._read_level_raw 同源语义,不各写一份裁剪 OCR。
    """
    v = _first_int([r.data for r in _ocr_upscaled(ctx, screen, _area_rect(ctx, '文本-等级'))])
    if v is not None and (LEVEL_MIN <= v <= LEVEL_MAX):
        return v
    return None


def _parse_xp_pair(blob: str, expected_level: int | None = None) -> tuple[int, int] | None:
    """XP 文本 → (cur, next);解析不出 → None(纯函数可单测)。
    两级解析:1. 数字间非数字单字符 normalize 成「/」再正则;2. 斜杠被识成 '1'(「2/4」→「214」)时遍历 '1' 位插入「/」拆分。
    拆分仅当分子分母同时合法(两侧皆数字、cur≤next、next 落在等级表分母集合)且与 expected_level 先验一致才采信;None=无先验旧行为。
    """
    norm = re.sub(r'(?<=\d)\D(?=\d)', '/', blob)
    m = re.search(r'(\d+)\s*/\s*(\d+)', norm)
    if m:
        return int(m.group(1)), int(m.group(2))
    _valid_next = set(XP_TO_NEXT_LEVEL.values())
    _denom_to_lv = {v: k for k, v in XP_TO_NEXT_LEVEL.items()}
    for i, ch in enumerate(blob):
        if ch != '1':
            continue
        cur_s, nxt_s = blob[:i], blob[i + 1:]
        if cur_s.isdigit() and nxt_s.isdigit():
            cur, nxt = int(cur_s), int(nxt_s)
            if nxt in _valid_next and cur <= nxt:
                # 上下文先验一致才采信(分母 4 单数字易混;先验 None=无历史放行)
                if expected_level is not None and _denom_to_lv.get(nxt) != expected_level:
                    continue
                return cur, nxt
    return None


def read_level(ctx: SrContext, screen: MatLike, plane: int, round_num: int) -> int:
    """玩家等级(= 可上阵数上限,封顶 10):OCR「文本-等级」取首个数字(区域已排除下方 XP 与「购买经验金币」)。
    读不到 → 经验条反推(xp_to_next 经 XP_TO_NEXT_LEVEL 倒查,如「0/4」→ lv3);仍读不到 → _expected_level 启发式兜底(≈真实等级,不误判欠等级)。
    部分截图 OCR 漏读等级数字(只出「LV.」),此时走反推/兜底。
    """
    v = read_level_raw_opt(ctx, screen)
    if v is not None:
        return v
    xp = read_xp_progress(ctx, screen, expected_level=None)
    if xp is not None:
        from sr_od.application.currency_war.kernel.cw_economy import XP_TO_NEXT_LEVEL
        for lv, need in XP_TO_NEXT_LEVEL.items():
            if need == xp[1]:
                return lv
    return _expected_level(plane, round_num)


# 备战顶部节点类型标签 → node_type 关键词。仅「首领」boss 经实机核实,
# 其余节点类型的标签措辞待多子态实机核实补全。
_NODE_TYPE_KEYWORDS: dict[str, str] = {
    '首领': 'boss', '补给': 'supply', '遭遇': 'encounter', '巨星': 'megastar',
    '战斗': 'battle', '精英': 'elite', '奖励': 'reward', '投资': 'invest',
}


def _node_type_label(ctx: SrContext, screen: MatLike) -> tuple[str | None, int | None]:
    """节点行标签带 OCR → (node_type, 标签中心 x 全屏);无已知关键词 → (None, None)。
    标签不止出现在当前节点下方——「首领」也会出现在即将到来的 boss 节点下方,只查关键词不看位置会把非 boss 轮误判 boss;本函数带位置返回,调用方做锚定校验。
    """
    results = _ocr(ctx, screen, Rect(500, 65, 1700, 115))
    for r in results:
        for kw, nt in _NODE_TYPE_KEYWORDS.items():
            if kw in r.data:
                return nt, int(r.x + r.w / 2)
    return None, None


#: 标签 x 与当前槽 cx 容差(节点槽距 ~90px + 标签中心偏差;超过 = 标签属于别的节点)
_NODE_LABEL_X_TOL: int = 110
#: boss 语义门:首领 = 位面最后节点(无环境加节点时是第 9 轮)。round < 9 时读到的
#: 「首领」是即将到来的 boss 节点标签,不是当前节点;取 9 不取 10,宁紧勿松。
_BOSS_MIN_ROUND: int = 9


def gate_node_type(node_type: str | None, round_num: int | None,
                   label_x: int | None = None, current_cx: int | None = None) -> str | None:
    """无锚定 OCR 读到的 node_type 语义门(纯函数可测):两道门,任一不过 → None(不覆盖)。
    1. boss 轮次门(带轮次锚时生效):node_type=='boss' 且 round_num < _BOSS_MIN_ROUND → 即将到来的 boss 节点标签,非当前节点 → None;
       round_num=None = 调用方无轮次锚(read_node_sequence 带位置锚),门①跳过——x 对齐的「首领」标签就是当轮标签,None 当 round 0 会恒拒;
    2. 标签位置门(给了识别标志):|label_x - current_cx| > _NODE_LABEL_X_TOL → 标签在别的节点下方 → None。
    """
    if node_type is None:
        return None
    if round_num is not None and node_type == 'boss' and round_num < _BOSS_MIN_ROUND:
        return None
    if label_x is not None and current_cx is not None \
            and abs(label_x - current_cx) > _NODE_LABEL_X_TOL:
        return None
    return node_type


def read_node_type(ctx: SrContext, screen: MatLike) -> str | None:
    """备战顶部「当前节点类型」标签 → node_type(boss/补给/遭遇/...)。
    ⚠️ 无锚定的宽松读:「首领」等标签也会出现在即将到来的节点下方,返回值不可直接当当前节点类型,消费方必须过 gate_node_type 语义门。
    仅 boss(首领)实机核实;其它节点类型标签措辞待多子态实机核实。
    """
    t, _lx = _node_type_label(ctx, screen)
    return t


# clean 备战帧最少圆数门:节点行基础 8 槽,容许 2 个漏检 → 6。圆数少于此 = shop 开 /
# 过渡 / overlay 遮挡的坏帧,数据不可信,返 None 等下轮重读。
_MIN_CLEAN_CIRCLES: int = 6


def _classify_node_row(ctx: SrContext, screen: MatLike) -> tuple[list | None, tuple[int, int, int, int]]:
    """节点行 CV 核心(HoughCircles + 三态 + 官方图标库认图标 + boss SIFT)+ 行矩形。
    返回 (slots, (x0, y0, x1, y1)):slots 为行裁图坐标的 NodeSlot 列表;行矩形 = 行区域全屏坐标,三票校验的动态 ROI 从该几何推导,不写死坐标(投资环境会增删节点,固定坐标无意义)。
    None = 图标模板库缺失 / 非 clean 备战帧(圆数 < _MIN_CLEAN_CIRCLES:shop 开/过渡/overlay 遮挡 → 坏帧数据不可信)。
    """
    from sr_od.application.currency_war.obs.cw_node_icon_matcher import (
        load_node_icon_templates,
    )
    from sr_od.application.currency_war.obs.cw_node_reader import (
        NODE_ROW_RECT,
        classify_node_row,
        get_boss_templates,
    )
    _icon_templates = load_node_icon_templates()
    if not _icon_templates:
        return None, (0, 0, 0, 0)
    _rect = _area_rect(ctx, '区域-节点条')
    _x0, _y0, _x1, _y1 = (
        (_rect.x1, _rect.y1, _rect.x2, _rect.y2) if _rect is not None
        else NODE_ROW_RECT)
    _slots = classify_node_row(screen[_y0:_y1, _x0:_x1], _icon_templates,
                               boss_templates=get_boss_templates() or None)
    if len(_slots) < _MIN_CLEAN_CIRCLES:
        return None, (_x0, _y0, _x1, _y1)   # 非 clean 备战帧(shop 开 / 过渡 / overlay 遮挡 → 圆数少);数据不可信,跳过等下轮重读
    return _slots, (_x0, _y0, _x1, _y1)


def read_node_sequence(ctx: SrContext, screen: MatLike) -> list | None:
    """备战顶部「节点行」→ 节点槽列表(cw_node_reader.NodeSlot);每次备战调(投资环境增/改节点 → 重识别)。
    当前节点类型用节点名标签(只有当前节点有文字标签)覆盖;首领 = 位面最后节点(按位置判,头像另走 SIFT);未来格 icon=None = 未识别,图标对上但没有类型词(如茶歇)= node_type None、icon 照给。
    返回 None = 图标模板库缺失 / 非 clean 备战帧,调用方遇 None 跳过等下个 clean 帧重读。screen 为框架 RGB;S/V 对 RGB/BGR 无关,图标匹配内部转灰度 → 直传 classify。
    """
    _slots, (_x0, _y0, _x1, _y1) = _classify_node_row(ctx, screen)
    if _slots is None:
        return None
    _t, _lx = _node_type_label(ctx, screen)
    if _t:
        _cur_slot = next((s for s in _slots if s.state == 'current'), None)
        if _cur_slot is None:
            pass   # 无当前识别标志(罕见)→ 不覆盖
        elif _t == 'boss' and _cur_slot is not _slots[-1]:
            # 「首领」标签 boss 前夕也画在 upcoming boss 槽下(308c7b25a 2-7 先例);
            # 槽距 96 < 位置门容差 110,相邻槽对不上位置门 → boss 标签只在当前槽
            # 即最右槽(boss 当轮)时放行覆盖,其余形态一律不覆盖
            pass
        elif gate_node_type(_t, None, label_x=_lx,
                            current_cx=_cur_slot.cx + _x0) is None:
            log.info('[cw!][nodeseq] 标签x错位不覆盖:type=%s 标签x=%d vs 当前槽cx=%d'
                      '(标签属即将到来的节点,如 boss 前夕「首领」)', _t, _lx or -1,
                      _cur_slot.cx + _x0)
        else:
            _cur_slot.node_type = _t
    return _slots


def supply_divert_needed(ctx: SrContext, screen: MatLike) -> bool:
    """补给分流条件成不成立:节点序列当前节点是补给节点 ∧ 补给还没选过(对局状态 chosen_supply 不在)。
    「返回补给阶段」钮不能单独当分流依据:战斗节点的备战帧上也见过这个钮;补给选过以后游戏回备战、自动弹店,这时钮还在——对这种帧再回补给画面会来回打转,所以本函数不认钮。
    节点序列读不出来(非干净备战帧)→ 不分流,照常规备战走;没有对局上下文 → 按没选过处理。
    """
    cur_slot = next((s for s in (read_node_sequence(ctx, screen) or [])
                     if s.state == 'current'), None)
    if cur_slot is None or cur_slot.node_type != 'supply':
        return False
    try:
        gs = game_state_from_ctx(ctx)
    except Exception:  # noqa: BLE001  状态容器缺席 = 局外语境,按没选过处理
        return True
    return gs is None or gs.chosen_supply.value is None


def build_prep_node_chain(session: object, slots: list | None) -> NodeChain | None:
    """备战帧现行链构造(观察侧标准化转换:识别域读数 → 类型化链载荷;写端 = report_screen_prep_obs 链域)。
    逐格映射:past→dim/None;current→左移携带上一帧该位 upcoming 的图标读数(自锚定,首帧无携带 = none/None);upcoming→认出类型记 icon+icon_dist,没认出记 none;boss 末槽→sift,没比中禁回落图标匹配(头像圆对符号图标模板没有意义)。
    写门 = 轮位对齐门(current 槽 idx == round-1,错位帧拒写);镜像已在新节点上时(前序商店面板帧的类型派生推进了镜像)对齐基准随镜像前移,节点链可写在位面轮次没读出的帧上——链读自节点行图标,对齐基准取镜像,结果不受影响。返回 None = 本帧无链可写,异常按 best-effort 收敛为 None(不阻塞观察链)。
    """
    if session is None or not slots:
        return None
    try:
        from sr_od.application.currency_war.kernel.cw_game_state import (
            game_state_of,
        )
        gs = game_state_of(session)
        nd = gs.node.value
        if nd is None or not nd.round_num:
            return None
        ordered = sorted(slots, key=lambda s: s.idx)
        cur = next((s for s in ordered if s.state == 'current'), None)
        if cur is None or cur.idx != int(nd.round_num) - 1:
            return None   # 轮位对齐门:Hough 漏检左移的错位帧拒写
        prev = gs.node_path.value
        carry = None
        if isinstance(prev, NodeChain) and prev.plane == nd.plane \
                and 0 <= cur.idx < len(prev.seq):
            pc = prev.seq[cur.idx]
            if pc is not None and pc.channel == 'icon' and pc.token:
                carry = pc
        last_idx = ordered[-1].idx
        cells: list[TokenCell] = []
        for s in ordered:
            if s.state == 'past':
                cells.append(TokenCell(None, 'dim'))
            elif s.state == 'current':
                if carry is not None:
                    cells.append(
                        TokenCell(carry.token, 'icon', icon_dist=carry.icon_dist))
                else:
                    cells.append(TokenCell(None, 'none'))
            elif s.idx == last_idx:
                cells.append(TokenCell('boss', 'sift', boss_good=getattr(s, 'boss_good', None))
                             if s.boss else TokenCell(None, 'none'))
            elif s.node_type and s.icon_dist is not None:
                cells.append(TokenCell(s.node_type, 'icon', s.icon_dist))
            else:
                cells.append(TokenCell(None, 'none'))
        return NodeChain(plane=int(nd.plane), seq=cells)
    except Exception:   # noqa: BLE001  观测写点 best-effort,不阻塞观察链
        return None


#: 当前槽圆心 ±60px 的小窗半径:窗内覆盖圆 + 下方标签,又远小于全行,邻槽标签不入窗。
_VOTE_ROI_HALF: int = 60


def _node_label_in_roi(ctx: SrContext, screen: MatLike,
                       cx: int, cy: int) -> str | None:
    """三票·票A:当前槽圆心 ±_VOTE_ROI_HALF 小窗 OCR → 节点类型 token | None。
    ROI 从检测圆几何推导(cx/cy = 检测圆心 + 行偏移),不写死坐标(投资环境会改变节点行布局);窗口内命中多个关键词取第一个(60px 窗内正常只容一个标签,真混入按噪声靠多数票兜)。
    """
    results = _ocr(ctx, screen, Rect(cx - _VOTE_ROI_HALF, cy - _VOTE_ROI_HALF,
                                     cx + _VOTE_ROI_HALF, cy + _VOTE_ROI_HALF))
    for r in results:
        for kw, nt in _NODE_TYPE_KEYWORDS.items():
            if kw in r.data:
                return nt
    return None


def node_vote_verdict(table_type: str, votes: dict[str, str | None]) -> str:
    """三票裁决(纯函数可测):'ok' = 无反对;'noise' = 单票异议(不告警,防逐帧刷屏);'defect' = ≥2 非弃权票一致反对表值(告警)。"""
    cast = [v for v in votes.values() if v is not None]
    against = [v for v in cast if v != table_type]
    with_t = [v for v in cast if v == table_type]
    if len(against) >= 2 and len(against) >= len(with_t):
        return 'defect'
    if against:
        return 'noise'
    return 'ok'


def verify_node_type_votes(ctx: SrContext, screen: MatLike,
                           plane: int | None, round_num: int | None) -> None:
    """当前节点类型三票校验(纯日志告警,零行为):查表值(session 节点序列表,权威)vs 三张独立票——票A 当前槽圆心 ±60px 小窗 OCR、票B 序列位置推断、票C 当前槽高亮态图标对官方图标库。
    ≥2 张非弃权票一致反对表值 → warning;同一 (plane, round) 只告警一行(逐帧校验防刷屏);投资环境变异窗(ledger.env_grace_until)内不一致是预期而非识别错误,不告警。
    任何前置不满足(无表值/非 clean 帧/无当前槽)→ 静默跳过。
    """
    _match = getattr(ctx, 'cw_match', None)
    _sess = getattr(_match, 'session', None)
    if _sess is None:
        return
    ledger = get_node_ledger(_sess)
    if ledger is None:
        return
    table_t = ledger_node_type(_sess, plane, round_num)
    if table_t is None:
        return   # 无表值可校(表缺/该位次未识别)
    if time.monotonic() < ledger.env_grace_until:
        return   # 投资环境变异窗:合法变异中,豁免
    slots, (rx0, ry0, rx1, ry1) = _classify_node_row(ctx, screen)
    if not slots:
        return   # 非 clean 帧(shop 开/过渡),票全弃权
    cur = next((s for s in slots if s.state == 'current'), None)
    if cur is None:
        return
    seq = ledger.seq_by_plane.get(int(plane or 0)) or []
    # 票A:动态 ROI OCR(当前槽圆心 ±60px,几何来自检测圆 + 行偏移)
    vote_a = _node_label_in_roi(ctx, screen, cur.cx + rx0, cur.cy + ry0)
    # 票B:已过槽数 p → 表第 p 位应 = 查表值;第 j 个 upcoming 槽对应表位 past_n+1+j(节点行左→右递进)。
    past_n = sum(1 for s in slots if s.state == 'past')
    vote_b = seq[past_n] if 0 <= past_n < len(seq) else None
    _upcoming = sorted((s for s in slots if s.state == 'upcoming'), key=lambda s: s.idx)
    _future_bad = sum(
        1 for j, s in enumerate(_upcoming)
        if s.node_type is not None
        and past_n + 1 + j < len(seq)
        and seq[past_n + 1 + j] is not None
        and seq[past_n + 1 + j] != s.node_type)
    # 票C:当前槽高亮态图标对官方图标库(行裁图同源,几何来自检测行)
    from sr_od.application.currency_war.obs.cw_node_icon_matcher import (
        load_node_icon_templates,
    )
    from sr_od.application.currency_war.obs.cw_node_reader import current_slot_icon_type
    vote_c, icon_dist = current_slot_icon_type(
        screen[ry0:ry1, rx0:rx1], cur, load_node_icon_templates())
    votes = {'roi_ocr': vote_a, 'position': vote_b, 'cur_icon': vote_c}
    _verdict = node_vote_verdict(table_t, votes)
    _key = f'{plane}:{round_num}'
    if _verdict == 'defect' and _key not in ledger.defect_seen:
        ledger.defect_seen.add(_key)
        log.warning('[cw!][node_votes] 查表=%s vs 三票=%s(past=%d 图标距离=%.2f 未来对表不符=%d)'
                    ' → 识别错误候选(单票异议不告警,复现面 = 主日志本行)',
                    table_t, votes, past_n, icon_dist, _future_bad)
    elif _verdict == 'noise':
        log.info('[cw][node_votes] 单票异议不告警(噪声纪律):表=%s 票=%s past=%d',
                 table_t, votes, past_n)


def read_xp_progress(ctx: SrContext, screen: MatLike,
                     expected_level: int | None = None) -> tuple[int, int] | None:
    """购买经验进度 (cur_xp, xp_to_next_level):OCR 购买经验按钮下方「X/Y」(如「4/20」)→ (4, 20);读不到/越界 → None。
    level 升级时机决策用(cur 接近 next → 即将升级,影响找牌窗口/买经验优先级)。
    :param expected_level: 上下文等级先验(透传 _parse_xp_pair 的 '1' 拆分收紧;None=无先验旧行为)。
    """
    blob = ''.join(r.data for r in _ocr_upscaled(ctx, screen, _area_rect(ctx, '文本-升级所需经验')))
    pair = _parse_xp_pair(blob, expected_level=expected_level)
    if pair is not None:
        cur, nxt = pair
        if 0 <= cur <= nxt <= 100:      # sanity:cur≤next,XP 上限合理(封顶 10 级,每级 XP 个位~十几)
            return cur, nxt
    return None


def _ocr_difficulty_binarized(ctx: SrContext, screen: MatLike, rect: Rect | None,
                              scale: int = 4) -> list:
    """敌方难度读数专用预处理 OCR:裁剪 → 放大 → OTSU → 反转 → 徽记 y 分带剔除。
    白色艺术字数字 + 深色纹理旗底 + 顶部徽记贴边,原生直读必失;反转成黑字白底(paddle 对白底黑字稳)。
    徽记在同区域上半(裁片 y<48,数字带 y>=55),按 y 分带剔除防混入图形噪声;旗外背景在数字带里是整列全黑竖条,按 _DIFFICULTY_SOLID_COL_RATIO 整列抹白。
    """
    if rect is None:
        return []
    if screen is None:
        # 测试注入态(mock ocr_service,screen 不承载像素;仓内既有约定)→ 不裁剪直接透传
        return ctx.ocr_service.get_ocr_result_list(image=screen, rect=rect, crop_first=False)
    crop = screen[rect.y1:rect.y2, rect.x1:rect.x2]
    if crop.size == 0:
        return []
    up = cv2.resize(crop, (crop.shape[1] * scale, crop.shape[0] * scale),
                    interpolation=cv2.INTER_CUBIC)
    gray = cv2.cvtColor(up, cv2.COLOR_RGB2GRAY)
    _, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    inv = 255 - bw
    inv[:_DIFFICULTY_EMBLEM_BAND_Y * scale, :] = 255   # 徽记带抹白(黑字白底)
    band_top = _DIFFICULTY_EMBLEM_BAND_Y * scale
    solid_dark = (inv[band_top:, :] < 128).mean(axis=0) >= _DIFFICULTY_SOLID_COL_RATIO
    inv[:, solid_dark] = 255
    return ctx.ocr_service.get_ocr_result_list(image=cv2.cvtColor(inv, cv2.COLOR_GRAY2RGB))


def read_enemy_difficulty(ctx: SrContext, screen: MatLike) -> int | None:
    """当前敌人难度(左上角「文本-难度」区域;boss 血量 ≈ base×1.052^难度)。
    难度数字白色艺术字 + 深色纹理旗底,原生直读必失 → 两级管线:1. _ocr_difficulty_binarized(OTSU+反转+徽记剔除,为主);2. 读空 → _ocr_upscaled 4x 放大保底(防 OTSU 在异常背景下反转失效)。
    合理带 _DIFFICULTY_MIN.._DIFFICULTY_MAX 外 → None(根除单帧噪声读数);无敌方难度读数帧(补给节点等)区域空白 → 两级皆空 → None(正确语义)。
    """
    rect = _area_rect(ctx, '文本-难度')
    v = _first_int([r.data for r in _ocr_difficulty_binarized(ctx, screen, rect)])
    if v is None:
        v = _first_int([r.data for r in _ocr_upscaled(ctx, screen, rect, scale=4)])
    if v is not None and _DIFFICULTY_MIN <= v <= _DIFFICULTY_MAX:
        return v
    return None


def read_level_up_cost(ctx: SrContext, screen: MatLike) -> int | None:
    """买一次经验的花费(「文本-购买经验金币数」),替代 LEVEL_UP_COST_TABLE 估。
    费用数字与 XP/等级同属原生分辨率下 det 漏检的小字目标,两级管线:_ocr_upscaled 读空 → _ocr_upscaled_binarized 重试(58 张 fixture:3x 读 55/58,加二值化 57/58);两级均未检出 → None(plan 用 LEVEL_UP_COST_TABLE 兜底)。
    """
    rect = _area_rect(ctx, '文本-购买经验金币数')
    v = _first_int([r.data for r in _ocr_upscaled(ctx, screen, rect)])
    if v is None:
        v = _first_int([r.data for r in _ocr_upscaled_binarized(ctx, screen, rect)])
    if v is not None and 0 <= v <= 20:
        return v
    return None


def _parse_coin_fee_digit(texts: list[str]) -> int | None:
    """刷价 rect 文本 → int(字段先验:rect 内恒为 金币图标+一位费用数字)。
    金币图标被 OCR 系统性并入前缀('GO'/'G0'/'G2'):先归一大写、残留字母 O 映射成 0,再取首个整数;无数字(两级管线全空)→ None。
    """
    for t in texts:
        m = re.search(r'\d+', (t or '').upper().replace('O', '0'))
        if m:
            return int(m.group())
    return None


def read_shop_refresh_cost(ctx: SrContext, screen: MatLike) -> int | None:
    """商店面板「↻ N」徽标读数(「文本-刷新金币数」rect)——非刷价,仅旁证:数值 = min(gold//10,5)(利息公式),与实付刷新费无关(实付恒基价 cw_state.REFRESH_COST_BASE)。
    保留作旁证/测试用,已退出 read_game_state 主链;实现为放大两级管线 + 0..10 守卫,两级读空 → None。
    """
    rect = _area_rect(ctx, '文本-刷新金币数')
    v = _parse_coin_fee_digit([r.data for r in _ocr_upscaled(ctx, screen, rect)])
    if v is None:
        v = _parse_coin_fee_digit([r.data for r in _ocr_upscaled_binarized(ctx, screen, rect)])
    if v is not None and 0 <= v <= 10:
        return v
    return None


def read_streak(ctx: SrContext, screen: MatLike) -> int | None:
    """连胜/连败数(「文本-连胜数」);正负语义待核(正=连胜?),现读 magnitude;None=未读到。
    两级管线:_ocr_upscaled 取不到整数 → _ocr_upscaled_binarized 重试;两级互不可替——3 倍放大读不到「6」「8」「9」的实机帧(二值化读得到),二值化读不到「1」(放大读成「01」)。
    """
    rect = _area_rect(ctx, '文本-连胜数')
    v = _first_int([r.data for r in _ocr_upscaled(ctx, screen, rect)])
    if v is None:
        v = _first_int([r.data for r in _ocr_upscaled_binarized(ctx, screen, rect)])
    if v is not None and 0 <= v <= 20:      # magnitude(符号待核);连胜/连败一般 ≤20
        return v
    return None


# last-known-good (plane, round):过渡帧 OCR 失败时返回上次成功值,避免 (1,1) 兜底误导;
# 跨局由 reset_phase_round_cache 清空。
_last_phase_round: tuple[int, int] | None = None

_phase_round_suspect: dict | None = None
#: 连续读到同一倒退值 2 帧才修正:复现压单帧 OCR 噪声。
_PHASE_ROUND_CONFIRM_FRAMES: int = 2


def reset_phase_round_cache() -> None:
    """新对局开始时清空 last-known-good(防跨局复用上局 plane/round)。"""
    global _last_phase_round, _phase_round_suspect
    _last_phase_round = None
    _phase_round_suspect = None


#: 顶栏「X-Y」解析正则,两位数形态整读:修饰局「1-10」不会被单字符类截成 (1,1) 倒退误读。
_PHASE_ROUND_XY_RE = re.compile(r'(\d{1,2})\s*-\s*(\d{1,2})')

#: 「第X位面」无轮次形态正则(产出 (p,p),round ≡ 位面 ≤ 3,与两位数
#: 放行无涉)。
_PHASE_ROUND_PLANE_ONLY_RE = re.compile(r'第\s*(\d)\s*位面')


def parse_phase_round_text(blob: str) -> tuple[int, int] | None:
    """顶栏文本 → (plane, round) 解析纯函数(read_phase_round 的解析单一源,同正则同解析序)。
    解析序:「X-Y」两位数形态(修饰局「1-10」整读)→「第X位面」(产出 (p,p));读数只认带短横线的完整「X-Y」或「第X位面」,不做数字回退——孤立的首个数字会读成 (2,2) 这种值域内假值,None 是「不知道」,假值会误导消费方。
    全不中 → None。
    """
    m = _PHASE_ROUND_XY_RE.search(blob)
    if m:
        return int(m.group(1)), int(m.group(2))
    plane_m = _PHASE_ROUND_PLANE_ONLY_RE.search(blob)
    if plane_m:
        return int(plane_m.group(1)), int(plane_m.group(1))
    return None


def phase_round_in_range(cand: tuple[int, int],
                         round_caps: dict[int, tuple[str, ...]] | None = None,
                         ) -> bool:
    """候选 (plane, round) 值域守卫(共享单一源):plane∈1-3 ∧ round ≤ node_round_cap(plane, round_caps)。
    上限随场字段,错源窗口极窄,单调守卫/确认通道仍兜底;plane 判定短路在前(node_round_cap 对集外位面响亮抛错)。"""
    return (1 <= cand[0] <= 3
            and 1 <= cand[1] <= node_round_cap(cand[0], round_caps))


#: 「区域-阶段」记号进拼接的最小边(像素,宽与高都要 ≥ 它):真「X-Y」记号最小边 ≥33,
#: 混进读区的杂散小记号(如 9×6、11×10)会被 OCR 读成「0」/「√」拼出假值;读区备战/
#: 开商店两态共用,不能靠收窄读区排除杂散记号。
_PHASE_TOKEN_MIN_SIDE: int = 12


def phase_blob_from_tokens(results: list) -> str:
    """「区域-阶段」OCR 记号 → 待解析文本:按原顺序取各项 data,剔除宽或高小于 _PHASE_TOKEN_MIN_SIDE 的记号再拼接(只删不改序,不影响「X-Y」正则搜索)。
    已知边界:短横线在画面上只有 8×3 像素,识别偶尔把它单独吐成小记号,该记号会被剔掉、「X-Y」读不出——实时帧走 last-known-good,历史图给上次读到的值。
    不为它降阈值:杂散记号「√」与短横线记号在最小边区间上重叠,纯最小边阈值分不开。
    """
    return ''.join(r.data for r in results
                   if r.w >= _PHASE_TOKEN_MIN_SIDE and r.h >= _PHASE_TOKEN_MIN_SIDE)


def read_phase_round_detailed(ctx: SrContext, screen: MatLike,
                              round_caps: dict[int, tuple[str, ...]] | None = None,
                              ) -> tuple[tuple[int, int], bool]:
    """位面 + 轮次,连同「这个值是不是这一帧读到的」:返回 ((plane, round_num), 读到了没有)。
    值和 read_phase_round 完全一样。第二项为真 = 这个值是这一帧从画面上读出来、并且被采信了的。为假有两种情况:
    这一帧没有可用的读数(没读出数,或者读出的数在值域外被拒;这时返回上一次读到的值,一次都没读到过是 (1, 1));
    读到的值比上一次小、被拦下没采信(返回上一次读到的值)。单调守卫、回退确认、模块记忆都和以前一样。
    """
    global _last_phase_round
    blob = phase_blob_from_tokens(_ocr(ctx, screen, _area_rect(ctx, A_PHASE)))
    new = parse_phase_round_text(blob)
    if new is not None and not phase_round_in_range(new, round_caps):
        # 值域守卫:plane 只有 1-3,读出 8 = OCR 抓到别处的数字(如 A8 难度/Lv.8,顶栏被
        # overlay 遮时)→ 会误判局终假通关。值域外当 miss 处理走兜底,不进缓存;
        # round 上限取 node_round_cap 场字段现值,默认回退表长。
        obs_conflict('phase_round', _last_phase_round, new, screen,
                     verdict='拒-值域外(plane∈1-3/round≤位面上限,OCR抓错源如A8难度)',
                     source='ocr_range')
        new = None
    if not frame_is_live():
        # 历史图:读数照给,不动模块里的记忆(上一次读到的值、回退确认计数)——那是给当前
        # 对局的过渡帧兜底用的,旧图的读数不该改它。
        return (new, True) if new is not None else (_last_phase_round or (1, 1), False)
    if new is not None:
        if _last_phase_round is not None and (new[0] < _last_phase_round[0]
                                              or (new[0] == _last_phase_round[0] and new[1] < _last_phase_round[1])):
            # 回退修正确认通道:单调守卫只拦单帧倒退噪声;前帧被错读缓存后,真值每帧被守卫打回,
            # 错读反而固化——连续 _PHASE_ROUND_CONFIRM_FRAMES 帧读到同一倒退值才采新;
            # 前进/正常读清挂起自愈。
            global _phase_round_suspect
            sus = _phase_round_suspect
            if sus is not None and sus.get('value') == new:
                sus['count'] = int(sus.get('count', 0)) + 1
            else:
                sus = {'value': new, 'count': 1}
                _phase_round_suspect = sus
            if sus['count'] >= _PHASE_ROUND_CONFIRM_FRAMES:
                obs_conflict('phase_round', _last_phase_round, new, screen,
                             verdict='采新-回退修正确认(连续2帧同值倒退,前值疑错读固化)',
                             source='ocr')
                _last_phase_round = new
                _phase_round_suspect = None
                return _last_phase_round, True
            obs_conflict('phase_round', _last_phase_round, new, screen,
                         verdict='保旧-回退防抖(单帧倒退疑OCR噪声,连续2帧同值才修正)',
                         source='ocr')
            return _last_phase_round, False
        _phase_round_suspect = None   # 倒退消失(前进/正常读)→ 挂起自愈
        _last_phase_round = new
        return _last_phase_round, True
    # OCR 失败(过渡帧/错源单数字)→ 返回上次成功值,避免 (1,1) 误导找牌窗口
    if _last_phase_round is not None:
        return _last_phase_round, False
    return (1, 1), False


def read_phase_round(ctx: SrContext, screen: MatLike,
                     round_caps: dict[int, tuple[str, ...]] | None = None
                     ) -> tuple[int, int]:
    """位面 + 轮次(顶栏「X-Y」= 位面-轮次,如「1-3」= 位面1 第3轮);:return: (plane, round_num),读不到 → 上次成功值(过渡帧兜底),无历史 → (1, 1)。
    :param round_caps: 位面 round 读数上限源(= gs.node_seq_by_plane 现值;None = 未注册/局外读回退默认长度),live 调用方恒传状态容器现值。
    单调守卫:plane 局内单调递增、round 同位面内递增,读到倒退值 = OCR 假阳 → 保旧 + obs_conflict 保留证据;历史图(frame_is_live() 为假)只读:读得到给图上自己的值(不看单调守卫),读不到给上次读到的值,模块记忆不动。
    返回的值是不是这一帧读到的,见 read_phase_round_detailed。
    """
    return read_phase_round_detailed(ctx, screen, round_caps)[0]


#: 数字/斜杠字形连通域全高下限(1080p「区域-部署数」裁片实测):人形图标两块
#: (头 h≈19 + 身 h≈39)恒低于线,据此剔图标;图标/数字起点逐帧漂移,
#: 固定偏移蒙版不可用,形状过滤是唯一可靠面。
_PADDLE_GLYPH_MIN_H: int = 45
#: 斜杠判别:细长斜笔画连通域面积 < 450,数字(含 '1')实心面积 ≥550
#: (斜杠实测 356-370,'1' 实测 ~550,'7' ~640,'8' ~1060)。
_PADDLE_SLASH_MAX_AREA: int = 450


def _paddle_glyph_strip(crop: MatLike) -> list[tuple[int, int, int, int]]:
    """「X/Y」裁片二值化 → 连通域字形清单(剔图标/噪声):按 x 排序的 [(x, w, h, area), ...](裁片内坐标,数字+斜杠字形)。
    OTSU 极性取「白像素少数派」为前景(数字浅色平底,占比恒小);h < _PADDLE_GLYPH_MIN_H 的连通域(图标头/身、overlay 小字、噪点)剔除。
    """
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    _, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if bw.mean() > 127:                     # 前景恒为少数派(字形面积 << 底)
        bw = 255 - bw
    n, _, stats, _ = cv2.connectedComponentsWithStats(bw, connectivity=8)
    glyphs = []
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in stats[i])
        if area < 30 or h < _PADDLE_GLYPH_MIN_H:
            continue
        glyphs.append((x, w, h, area))
    glyphs.sort()
    return glyphs


def _paddle_binary_stripped(crop: MatLike) -> MatLike:
    """「X/Y」裁片 → OTSU 二值化 + 图标/噪声抹白(黑字白底,二级重 OCR 用);与 _paddle_glyph_strip 同一套几何阈值。
    抹白对象 = h < _PADDLE_GLYPH_MIN_H 或面积 <30 的连通域(人形图标头/身、overlay 小字、噪点),数字/斜杠字形保留。
    """
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    _, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if bw.mean() > 127:                         # 前景恒为少数派
        bw = 255 - bw
    n, labels, stats, _ = cv2.connectedComponentsWithStats(bw, connectivity=8)
    for i in range(1, n):
        x, _, _, h, area = (int(v) for v in stats[i])
        if area < 30 or h < _PADDLE_GLYPH_MIN_H:
            bw[labels == i] = 255
    return bw


#: 「X/X」同形收口的两个字形宽差上界(像素):同数字两字形宽差实测 ≤1,不同数字更大,
#: 挡「3/4」靠的就是宽差;面积比分不开 3 与 4,两判据是与关系。
_PADDLE_SAME_SHAPE_MAX_W_DIFF: int = 3
#: 同形收口两字形面积比上界(|a1−a2| / max(a1,a2)):同数字实测差 ≤1.9%,不同数字最近
#: 2.83%,单靠它分不开不同数字;与宽差是与关系,单独放宽会放过「3/4」。
_PADDLE_SAME_SHAPE_MAX_AREA_RATIO: float = 0.05


def _resolve_paddle_digits(text_digits: str, glyph_digit_n: int, slash_idx: int | None,
                           level: int | None,
                           text_has_slash: bool = False,
                           digit_glyph_shapes: list[tuple[int, int]] | None = None,
                           ) -> tuple[int | None, int | None,
                                      list[tuple[int, int, bool]]]:
    """位置感知解析核心(纯逻辑,可构造测试):OCR 框文本数字串对齐连通域数字字形,返回 (x, y, candidates)。
    对齐候选 = 直接 / 去首 / 去斜杠位 / 去首+去斜杠位四式;有 direct 取 direct(唯一);多候选歧义且恰两字形同形 → 收口只留 x==y;
    收口后仍多候选 → (None, None, 候选清单)交调用方保留证据。glyph_digit_n 的取法必须与调用方数它是同一循环同一分支。
    """
    x_n: int | None = None if slash_idx is None else slash_idx
    y_n: int | None = None if x_n is None else glyph_digit_n - x_n
    cands: list[tuple[int, int, bool]] = []

    def _try(drop_idx: tuple[int, ...], direct: bool) -> None:
        """按「去掉文本数字串中 drop_idx 各下标处字符(空元组=不去) + 斜杠位切分」生成并验证候选。"""
        if x_n is None or y_n is None or y_n <= 0:
            return
        seg = ''.join(ch for i, ch in enumerate(text_digits) if i not in drop_idx)
        if len(seg) != x_n + y_n or len(seg[:x_n]) == 0:
            return
        x, y = int(seg[:x_n]), int(seg[x_n:])
        if _validate_paddle_xy(x, y, level):
            if (x, y, direct) not in cands:
                cands.append((x, y, direct))

    if slash_idx is not None:
        _try((), True)                          # 直接对齐
        _try((0,), False)                       # 去首(图标/幻影前缀)
        if not text_has_slash:
            _try((slash_idx,), False)           # 去斜杠位(斜杠被读成数字)
            if (glyph_digit_n == 2 and len(text_digits) == glyph_digit_n + 2
                    and text_digits[0] == '1'):
                # 去首 + 去斜杠位:第 0 位 = 图标前缀,slash_idx + 1 = 斜杠读成的数字
                # (前缀占第 0 位,把它从斜杠下标位往后推一位)。不用 {0, slash_idx}:
                # 那删的是「前缀 + X 的末位」,不对应任何真实错位。
                _try((0, slash_idx + 1), False)
    else:
        # 斜杠字形未识别:按数字字形拆分点枚举(约束唯一才采)
        for cut in range(1, glyph_digit_n):
            x_s, y_s = text_digits[:cut], text_digits[cut:]
            if len(y_s) == glyph_digit_n - cut and x_s:
                x, y = int(x_s), int(y_s)
                if _validate_paddle_xy(x, y, level):
                    cands.append((x, y, False))

    directs = [c for c in cands if c[2]]
    if len(directs) == 1:
        return directs[0][0], directs[0][1], cands
    distinct = {(c[0], c[1]) for c in cands}
    if len(distinct) > 1 and glyph_digit_n == 2 and digit_glyph_shapes is not None \
            and len(digit_glyph_shapes) == 2:
        (w1, a1), (w2, a2) = digit_glyph_shapes
        if (abs(w1 - w2) <= _PADDLE_SAME_SHAPE_MAX_W_DIFF
                and abs(a1 - a2) / max(a1, a2) <= _PADDLE_SAME_SHAPE_MAX_AREA_RATIO):
            same = {c for c in distinct if c[0] == c[1]}
            if same:
                distinct = same
    if len(distinct) == 1:
        x, y = distinct.pop()
        return x, y, cands
    return None, None, cands


def _validate_paddle_xy(x: int, y: int, level: int | None) -> bool:
    """「X/Y」语义约束验证器(玩法先验):0≤x≤13;1≤y≤13(前台 4+后台 9);y≥level(cap=level+宝钻,宝钻只增不减;level 未提供跳过该条)。
    X = 团队规模占用数(各单位占用之和)不是单位数:主角光环持有者可占 2 点,板满后再选即 X > Y——是合法读数不是误读(游戏红色计数告警并静默拒绝出战)。
    X 上界取板面物理槽上界 13 而非 14:斜杠字形丢失时的枚举切分会把前缀幻影读成 (14, 5),放行 14 等于把误读当超限。
    """
    return (0 <= x <= DEPLOY_CAP_ABS_MAX and 1 <= y <= DEPLOY_CAP_ABS_MAX
            and (level is None or y >= level))


def _parse_paddle_positional(crop: MatLike, ocr_results: list, level: int | None,
                             ) -> tuple[int | None, int | None,
                                       list[tuple[int, int, bool]] | None, bool]:
    """单次 OCR 结果 → 位置感知解析(与 _read_deploy_paddle 守卫分层:本函数只管解析,证据行由其在管线出口统一发)。
    流程:连通域字形(剔图标)→ 细长字形判斜杠 → OCR 文本数字串对齐字形 → 约束验证;对齐规则与同形收口见 _resolve_paddle_digits。
    返回 (x, y, candidates, level_relaxed):candidates=None = 没走到约束出口(无合格字形/OCR 文本无数字);[] = 走了约束出口但没有合法候选——调用方据此区分「读到了数字却解析不出」(留证)与「区域被遮挡/不在部署计数画面」(零证据)。
    """
    glyphs = _paddle_glyph_strip(crop)
    if not glyphs:
        return None, None, None, False
    blob = ''.join(r.data for r in ocr_results)
    text_digits = re.sub(r'\D', '', blob)
    if not text_digits:
        return None, None, None, False
    slash_idx: int | None = None
    digit_n = 0
    digit_shapes: list[tuple[int, int]] = []
    for _, w, _h, area in glyphs:           # glyphs 已按 x 排序
        if area < _PADDLE_SLASH_MAX_AREA:
            if slash_idx is None:
                slash_idx = digit_n         # 只认首个细长字形为斜杠
        else:
            digit_n += 1
            digit_shapes.append((w, area))  # 与 digit_n 同一分支收集,口径恒同
    x, y, cands = _resolve_paddle_digits(text_digits, digit_n, slash_idx, level,
                                         text_has_slash='/' in blob,
                                         digit_glyph_shapes=digit_shapes)
    if x is not None:
        return x, y, cands, False
    # level 先验放宽通道:level 自身可误读,不该让间接先验一票否决直接几何读——
    # 全部候选落空时用绝对域(0≤x≤13,1≤y≤13)重解析一次并采回;披露行由
    # _read_deploy_paddle 在该级成功时发,超限态(X>Y)采信门仍归调用侧 _confirm_over_cap。
    if level is not None:
        x, y, cands = _resolve_paddle_digits(text_digits, digit_n, slash_idx, None,
                                             text_has_slash='/' in blob,
                                             digit_glyph_shapes=digit_shapes)
        if x is not None:
            return x, y, cands, True
    return None, None, cands, False


def _emit_paddle_relaxed(text_l1: str, text: str,
                         cands: list[tuple[int, int, bool]], screen: MatLike) -> None:
    """发 level 先验放宽成功的披露行(哪级成功在哪级发;截图节流由 obs_conflict 自带)。
    text_l1 = 一级原生 OCR 文本(让判读者看见一级是否失败过);text = 成功那一级的文本(一级成功时两者同值);cands = 成功那一级的候选清单。
    """
    obs_conflict('deploy_paddle', None,
                 {'text_l1': text_l1, 'text': text, 'candidates': cands}, screen,
                 verdict=('采-y<level(唯一合法候选被 level 先验拒;'
                          '对照 level 疑毒化,修正不锁,cap 侧双帧终审)'),
                 source='paddle_positional')


def _read_deploy_paddle(ctx: SrContext, screen: MatLike,
                        level: int | None = None) -> tuple[int | None, int | None]:
    """舞台上方中央「X/Y」指示 → (X 团队规模占用数, Y deploy cap);读不到 → (None, None)。
    X 常规态 = 上阵单位数;主角光环持有者占 2 点规模时可超限(X > Y 是合法读数,采信门见 _confirm_over_cap)。
    两级管线 + 位置感知解析:1. 原生裁片 OCR → _parse_paddle_positional;2. 一级解析失败 → 二值化抹图标重 OCR 再解析。证据行只在管线出口发(两级都未成功且至少一级走到约束出口才 1 条拒信;零重帧原则,重帧归 read_deploy_cap_debounced 的域外防抖)。
    cap = level + 宝钻数(宝钻「拥有即 +1 无论是否被角色穿戴」,可叠加)。保留裁剪读:X/Y 指示全屏 OCR 不稳,裁切(padding 给足)是稳读前提。
    """
    rect = _area_rect(ctx, '区域-部署数')
    if rect is None:
        return None, None
    crop = screen[rect.y1:rect.y2, rect.x1:rect.x2]
    if crop.size == 0:
        return None, None
    results = ctx.ocr_service.get_ocr_result_list(image=crop)
    text_l1 = ''.join(r.data for r in results)
    x, y, cands_l1, relaxed = _parse_paddle_positional(crop, results, level)
    if x is not None:
        if relaxed:
            _emit_paddle_relaxed(text_l1, text_l1, cands_l1, screen)
        return x, y
    # 一级解析失败 → 二值化抹图标后重 OCR:图标移除后 rec 对「斜杠+数字」还原率显著提升
    # (实测 '717'→'7/7');同帧源内重试,不重截帧。一级失败是预期内的,拒信留到两级
    # 都失败的管线出口再发。
    results2 = ctx.ocr_service.get_ocr_result_list(
        image=cv2.cvtColor(_paddle_binary_stripped(crop), cv2.COLOR_GRAY2RGB))
    text_l2 = ''.join(r.data for r in results2)
    x, y, cands_l2, relaxed = _parse_paddle_positional(crop, results2, level)
    if x is not None:
        if relaxed:
            _emit_paddle_relaxed(text_l1, text_l2, cands_l2, screen)
        return x, y
    if cands_l1 is None and cands_l2 is None:
        return None, None    # 两级都没走到约束出口:区域被遮挡/不在部署计数画面,零证据
    # 拒信只带一份清单:优先取非空的(更有判读价值),来源由 candidates_from 如实标注
    if cands_l2:
        cands_reject, cands_from = cands_l2, 'l2'
    elif cands_l1:
        cands_reject, cands_from = cands_l1, 'l1'
    else:
        cands_reject, cands_from = ((cands_l2, 'l2') if cands_l2 is not None
                                    else (cands_l1, 'l1'))
    obs_conflict('deploy_paddle', None,
                 {'text_l1': text_l1, 'text_l2': text_l2, 'candidates': cands_reject,
                  'candidates_from': cands_from}, screen,
                 verdict=('拒-位置感知解析约束不过(斜杠丢失/图标混入后'
                          '候选歧义或语义域外;详见 candidates)'),
                 source='paddle_positional')
    return None, None


def read_deployed_count(ctx: SrContext, screen: MatLike) -> int | None:
    """舞台上方中央「X/Y」指示 → X(团队规模占用数;常规 = 上阵单位数,占 2 光环持有者在场 = 单位数 + 1);读不到 → None。
    单帧读,超限态(X > Y)的双帧采信门见 read_paddle_pair_confirmed。实现见 _read_deploy_paddle(同时给 cap Y,见 read_deploy_cap)。
    """
    return _read_deploy_paddle(ctx, screen)[0]


def read_deploy_cap(ctx: SrContext, screen: MatLike,
                    level: int | None = None) -> int | None:
    """舞台上方中央「X/Y」指示 → Y(deploy cap 真值);读不到 → None(调用方退 level 估,cap=level 故 fallback 仍准)。
    cap = level + 宝钻数(财富宝钻 +1 团队槽且可叠加,「拥有即 +1 无论穿戴」;详见 _read_deploy_paddle docstring)。
    level 提供时参与解析层约束验证(y≥level),不改变返回契约。
    """
    return _read_deploy_paddle(ctx, screen, level)[1]


# cap 真值防抖门:合法域 = level ≤ cap ≤ level+2(宝钻可叠加)。域外值重读一帧,
# 两帧一致且不超过绝对板面上界 → 采信(瞬时误读会被「重读不等」拦住);
# cap<level 不按域拒,同走双帧一致通道(level 先验自身可能读错)。
DEPLOY_CAP_MAX_DIFF: int = 2
#: cap 绝对板面上界(前台 4 + 后台 9 = 13);超界即使两帧一致也拒——结构性误读
#: (如前缀噪声「8/8→12」)可能跨帧复现。
DEPLOY_CAP_ABS_MAX: int = 13


def _reread_frame(ctx: SrContext) -> MatLike | None:
    """双帧门的重读帧获取:截一帧并取裸帧;截图异常/帧为 None → None。
    controller.screenshot() 返回 (时刻, 帧) 元组,取帧口径只住本函数——重读门各自解包会把元组当帧传读链,切片异常被门的 except 吞成「重读不可得」,双帧确认静默退化成单帧且无报错;全部重读门共用,新增重读门不得各自解包。
    当前帧非实时帧(frame_is_live() 为假)不调截图口直接返 None:本函数是全部重读门的单一取帧口,离线读历史图时任何门都不该回抓实时窗口。
    """
    if not frame_is_live():
        return None
    try:
        shot = ctx.controller.screenshot()
    except Exception:   # noqa: BLE001  重读帧不可得(控制器异常)按未读到处理
        return None
    return shot[1] if isinstance(shot, tuple) else shot


def _debounce_cap(ctx: SrContext, screen: MatLike, cap: int | None,
                  level: int) -> int | None:
    """cap 真值防抖门核:read_deploy_cap_debounced 与 resolve_paddle_pair 共用,防抖语义单一出口;首读值已得时复用,避免重跑整条 paddle 管线。
    重读帧经 _reread_frame 取得(元组取帧单一源)。"""
    if cap is None or level <= 0:
        return cap
    if level <= cap <= level + DEPLOY_CAP_MAX_DIFF:
        return cap
    cap2 = None
    try:
        screen2 = _reread_frame(ctx)
        if screen2 is not None:
            cap2 = read_deploy_cap(ctx, screen2)
    except Exception:   # noqa: BLE001  读链异常按重读不可得处理(截图异常已由 _reread_frame 归 None)
        cap2 = None
    if cap2 is not None and level <= cap2 <= level + DEPLOY_CAP_MAX_DIFF:
        return cap2
    if (cap2 is not None and cap2 == cap
            and 1 <= cap2 <= DEPLOY_CAP_ABS_MAX):
        # 域外双帧一致才采信(cap<level 也走本通道:cap<level 的唯一现实来源是 level 读错,
        # 采真值比拒信退 level 兜底更接近画面事实)。
        obs_conflict('deploy_cap_domain', cap, cap2, screen,
                     verdict=('采信-域外双帧一致('
                              + ('cap<level:对照 level 先验疑毒化' if cap2 < level
                                 else '真实高档,迁移审计 w292(git 历史)/:e4972b43 实拍 diff=5 真档')
                              + ';本行供判读核对 paddle X/Y 与经验面板等级;'
                                '复现高频则回查读链)'),
                     source='paddle_cap_debounce')
        return cap2
    obs_conflict('deploy_cap_domain', cap, cap2, screen,
                 verdict=('拒信-域外(cap<level 不可能/|cap−level|>2 且重读'
                          '不一致或超绝对上界 13;重读一帧仍异 → None,决策'
                          '兜底 level;复现 ≥3 次排查 read_deploy_cap/level 读链'),
                 source='paddle_cap_debounce')
    return None


def read_deploy_cap_debounced(ctx: SrContext, screen: MatLike,
                              level: int) -> int | None:
    """cap 真值防抖读。域 = level ≤ cap ≤ level + DEPLOY_CAP_MAX_DIFF;域外时独立再截一帧重读:
    重读入域 → 采重读值;重读与首读一致且 level ≤ cap ≤ DEPLOY_CAP_ABS_MAX → 采信(域外双帧一致 = 真实高档)+ obs_conflict 保留证据;
    其余(重读仍域外且不一致/cap<level/超绝对上界)→ 保留证据 + None(调用方 max_units 兜底 level,与「未读到」同态)。截图失败(异常)按重读不可得处理;防抖核 = _debounce_cap。
    """
    cap = read_deploy_cap(ctx, screen, level)
    return _debounce_cap(ctx, screen, cap, level)


def _confirm_over_cap(ctx: SrContext, screen: MatLike, x: int | None,
                      cap: int | None, level: int | None = None,
                      ) -> tuple[int | None, int | None]:
    """超限读数(X > cap)双帧确认门(与 _debounce_cap 同一条「域外读数跨帧一致才采信」纪律)→ (X, cap) 采信值;重读帧经 _reread_frame 取得。
    判别依据:超限是持续态(选「占 2」光环后读数跨小时不变),误读是瞬态,唯一判别 = 两帧同值——只要求两帧各自超限不够,两次不同的瞬态误读也会都超限。
    首读不超限/任一不可读 → 原值透传,零重读零证据;双帧同值仍超限 → 采信 + team_size_over_cap 证据行;
    其余(重读超限但不同值/重读不超限/重读不可得)→ 不按超限采信:X 置 None(cap 保留)留「未确认」证据行(重读不超限时采重读值)。
    """
    if x is None or cap is None or x <= cap:
        return x, cap
    x2: int | None = None
    cap2: int | None = None
    try:
        screen2 = _reread_frame(ctx)
        if screen2 is not None:
            x2, cap2 = _read_deploy_paddle(ctx, screen2, level)
    except Exception:   # noqa: BLE001  读链异常按重读不可得处理(截图异常已由 _reread_frame 归 None)
        x2, cap2 = None, None
    if x2 is None or cap2 is None:
        obs_conflict('team_size_over_cap', (x, cap), (x2, cap2), screen,
                     verdict=('未确认-超限首读重读不可得(X 不按超限采信置 None,'
                              'cap 保留;复现 ≥3 次排查 paddle 读链/截图链)'),
                     source='paddle_over_cap_debounce')
        return None, cap
    if x2 > cap2:
        if (x2, cap2) == (x, cap):
            obs_conflict('team_size_over_cap', (x, cap), (x2, cap2), screen,
                         verdict=('超限-双帧一致(团队规模占用数 > 上限:主角光环'
                                  '持有者额外占用;游戏红字告警态,出战被静默拒绝;'
                                  '解除〔撤/卖场上单位或升上限〕归策略侧)'),
                         source='paddle_over_cap_debounce')
            return x2, cap2
        obs_conflict('team_size_over_cap', (x, cap), (x2, cap2), screen,
                     verdict=('未确认-两帧超限读数不等(瞬态误读形态,X 不按超限'
                              '采信置 None、cap 保留;复现 ≥3 次排查 paddle 读链)'),
                     source='paddle_over_cap_debounce')
        return None, cap
    obs_conflict('team_size_over_cap', (x, cap), (x2, cap2), screen,
                 verdict=('未确认-超限首读重读不超限(首读按误读,采重读值;'
                          '复现 ≥3 次排查 paddle 读链)'),
                 source='paddle_over_cap_debounce')
    return x2, cap2


def read_paddle_pair_confirmed(ctx: SrContext, screen: MatLike,
                               level: int | None = None,
                               ) -> tuple[int | None, int | None]:
    """「X/Y」指示单读 + 超限双帧确认 → (团队规模占用数 X, deploy cap Y)。
    观察写端路径(resolve_paddle_pair)与出战前规模超限守卫对「X > Y」的采信判据由此单一源承载。"""
    x, cap = _read_deploy_paddle(ctx, screen, level)
    return _confirm_over_cap(ctx, screen, x, cap, level)


def arbitrate_deployed_count(paddle_n: int | None,
                             cv_n: int | None,
                             cap: int | None = None) -> tuple[int | None, bool]:
    """deployed 计数双源仲裁(纯函数)→ (采信值, 是否结构性分歧)。
    paddle_n = 舞台上方「X/Y」的 X(游戏自带计数器,构造上即真值);cv_n = CV 槽位占用实测(像素推断,特效/布局档错位可虚高);cap 给定时超限态(X > cap)不取低值——X 是团队规模占用数,CV 只数单位看不见规模。
    两源都可读 → 取 min(fail-closed 向「板未满」侧:计数偏高 → 「板满」假判 → 零推进死锁,偏低 → 多试一次拖拽被游戏拒,恒取廉价侧);|paddle−cv|>1 = 结构性分歧,调用方须保留证据(obs_conflict 行),≤1 属两源合法读数差。
    单源缺席返另一源:paddle 缺席 = 按 CV 行动(向「板满」侧,与 min 方向相反),调用方必须先重读一帧仍失读才接受退化(不得静默);双缺席 → (None, False)。裁决内核 = cw_arbitration.combine_deployed_count,本函数保留作既有消费面入口(内核转调)。
    """
    from sr_od.application.currency_war.obs.cw_arbitration import (
        combine_deployed_count,
    )
    return combine_deployed_count(paddle_x=paddle_n, cv_occupied=cv_n,
                                  cap=cap)


def resolve_paddle_pair(ctx: SrContext, screen: MatLike,
                        level: int) -> tuple[int | None, int | None]:
    """「X/Y」指示单读 → (deployed_count X, deploy_cap Y):一次解析产出两值,语义与逐个读等价(仅省一次重复识别)。
    cap 过同一防抖核 _debounce_cap;X 过超限双帧确认门(read_paddle_pair_confirmed),采信判据与出战守卫同源。
    """
    x, cap = read_paddle_pair_confirmed(ctx, screen, level)
    return x, _debounce_cap(ctx, screen, cap, level)


# ===== 商店牌费用徽章数字识别 =====
# 牌底名字条右端金色徽章内的白色数字 = 该牌当前星级的实付费用(费用 = 原费用 × 3^(星级−1))。
#: 数字模板目录(assets/template/ 下子路径,根级 cw_ 前缀)。
_SHOP_COST_TMPL_DIR: str = 'cw_shop_cost'
#: 费用 area 名后缀(screen_info「货币战争-备战-开商店」屏,商店牌-N-费用)。
_SHOP_COST_AREA_SUFFIX: str = '-费用'
#: TM 采信阈值(二值掩码 TM_CCOEFF_NORMED):正确数字实测最低 0.78、错误数字最高
#: 0.59,0.60 居中、两侧余量 ≥0.19。
_SHOP_COST_TM_THRESH: float = 0.60
_SHOP_COST_MULT_TO_STAR: dict[int, int] = {1: 1, 3: 2, 9: 3}
#: 徽章数字合理域上界(3★ 顶格 = 9×5费 = 45,两位数;99 留余量滤 OCR 噪声)。
_SHOP_COST_MAX: int = 99
#: 字形分割过滤:数字字形高 ≥12(实测 22-24)、面积 ≥30(剔白字抗锯齿噪声/
#: 徽章高光残点);低于阈值的连通域不进识别。
_SHOP_COST_GLYPH_MIN_H: int = 12
_SHOP_COST_GLYPH_MIN_AREA: int = 30
#: OCR 二级路径的放大倍数(小裁片 det 天花板,同 ``_ocr_upscaled`` 手法)。
_SHOP_COST_OCR_SCALE: int = 4
#: 数字模板模块级缓存(dict[digit] → 0/255 灰度掩码;None=未加载,{}=目录缺)。
_COST_DIGIT_TEMPLATES: dict[int, MatLike] | None = None

#: roster 费用兜底时的信源标记(ShopCard.cost_source;徽章直读 = 'badge')。
COST_SOURCE_ROSTER_FALLBACK: str = 'roster_fallback'
#: 费用数字买不起时的粉红字形判据(R−G ≥ 本值 且 R ≥ _COST_PINK_MIN_R);白数字不命中。
_COST_PINK_MIN_RG: int = 60
_COST_PINK_MIN_R: int = 150
#: 费用字形形态(``read_shop_card_cost_form`` 的第二个返回值):白 = 买得起,粉红 = 买不起,'' = 两种都不在。
COST_FORM_WHITE: str = 'white'
COST_FORM_PINK: str = 'pink'
#: 「商店牌-N-名字」area 内算白字的通道下限(三通道最小值 ≥ 本值)及其像素数下界:亮度不到 60 的槽,
#: 名字带白字像素达到下界才放行头像识别(压暗有卡槽实测 196-685px,空槽与「卖掉了」占位卡 ≤1px)。
_SHOP_NAME_WHITE_MIN_CHANNEL: int = 200
_SHOP_NAME_WHITE_MIN_PX: int = 100


def _load_cost_digit_templates() -> dict[int, MatLike]:
    """加载费用数字模板(模块级缓存;目录缺 → {})。
    模板 = 白色数字字形的二值掩码(白 ≥235 全通道,最大连通域紧裁),来源与裁法见 assets/template/cw_shop_cost/。
    样本覆盖 = 数字 1-4(存档帧徽章数字只出现过 1/2/3/4;5-9 无样本):模板只作一级快路(全部字形皆 1-4 可分类时直出),多位数徽章(6/9/12/15/18/27)与数字 5-9 均由二级 OCR 覆盖;采到新字形后可重裁扩充模板目录。
    """
    global _COST_DIGIT_TEMPLATES
    if _COST_DIGIT_TEMPLATES is None:
        out: dict[int, MatLike] = {}
        base = get_project_root() / 'assets' / 'template' / _SHOP_COST_TMPL_DIR
        for d in range(1, 5):
            p = base / f'cost_digit_{d}.png'
            if p.exists():
                out[d] = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
        _COST_DIGIT_TEMPLATES = out
    return _COST_DIGIT_TEMPLATES


def _white_glyph_mask(crop: MatLike) -> MatLike:
    """费用徽章数字 → 二值掩码(数字为纯白 (255,255,255),底 = 彩色卡条/灰条);白判据 = RGB 三通道最小值 ≥235(白字 vs 各色卡条底)。
    输入为框架 RGB crop。
    """
    return ((crop.min(axis=2) >= 235) * 255).astype(np.uint8)


def _pink_glyph_mask(crop: MatLike) -> MatLike:
    """费用徽章买不起渲染的粉红数字 → 二值掩码;判据 = R−G ≥ _COST_PINK_MIN_RG 且 R ≥ _COST_PINK_MIN_R。
    输入为框架 RGB crop;输出带金币图标边缘的碎块(高 ≤9),靠 _glyph_boxes 的高度过滤剔除。
    """
    r = crop[:, :, 0].astype(np.int16)
    return (((r - crop[:, :, 1].astype(np.int16) >= _COST_PINK_MIN_RG)
             & (r >= _COST_PINK_MIN_R)) * 255).astype(np.uint8)


def _cost_glyph_mask(crop: MatLike) -> tuple[MatLike, str]:
    """费用裁片 → (进识别管线的字形掩码, 字形形态)。输入为框架 RGB crop。
    白掩码里有合格字形 = (白掩码, COST_FORM_WHITE);白掩码非空但没合格字形 = (白掩码, ''),照旧交给慢路;
    白掩码全空且粉红掩码里有合格字形 = (只留合格连通域的粉红掩码, COST_FORM_PINK);其余 = (空掩码, '')。
    """
    white = _white_glyph_mask(crop)
    if _glyph_boxes(white):
        return white, COST_FORM_WHITE
    if white.any():
        return white, ''
    pink = _pink_glyph_mask(crop)
    boxes = _glyph_boxes(pink)
    if not boxes:
        return white, ''
    kept = np.zeros_like(pink)
    for x, y, w, h, _area in boxes:
        kept[y:y + h, x:x + w] = pink[y:y + h, x:x + w]
    return kept, COST_FORM_PINK


def _glyph_boxes(mask: MatLike) -> list[tuple[int, int, int, int, int]]:
    """字形掩码 → 过分割滤的连通域外接框 [(x, y, w, h, 面积)](x 序);掩码空 → []。
    过滤条件 = 高 ≥ _SHOP_COST_GLYPH_MIN_H 且面积 ≥ _SHOP_COST_GLYPH_MIN_AREA(滤掉金币图标边缘的碎块)。
    """
    if mask.size == 0 or not mask.any():
        return []
    n, _lab, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    boxes = [tuple(int(v) for v in stats[i])
             for i in range(1, n)
             if stats[i][3] >= _SHOP_COST_GLYPH_MIN_H
             and stats[i][4] >= _SHOP_COST_GLYPH_MIN_AREA]
    boxes.sort(key=lambda b: b[0])
    return boxes


def _classify_glyph_digits(mask: MatLike) -> list[int | None]:
    """字形掩码 → 逐字形数字分类(纯函数可测;x 序):连通域分割滤噪 → 每字形紧裁对数字模板 TM,≥ _SHOP_COST_TM_THRESH 记该数字,否则 None(= 模板外字形,如 5-9);掩码空/模板缺 → []。
    调用方语义:列表含 None 或为空 = 一级路径不采信,走二级 OCR;全数字且 1-3 个 → 拼接成费用读数(多位数支持,'1'+'2' → 12)。
    """
    tmpls = _load_cost_digit_templates()
    if not tmpls or mask.size == 0 or not mask.any():
        return []
    glyphs = _glyph_boxes(mask)
    out: list[int | None] = []
    for x, y, w, h, _area in glyphs:
        local = mask[max(0, y - 1):y + h + 1, max(0, x - 1):x + w + 1]
        best: int | None = None
        best_v = -1.0
        for d, t in tmpls.items():
            if local.shape[0] < t.shape[0] or local.shape[1] < t.shape[1]:
                continue
            v = float(cv2.matchTemplate(local, t, cv2.TM_CCOEFF_NORMED).max())
            if v > best_v:
                best, best_v = d, v
        out.append(best if best_v >= _SHOP_COST_TM_THRESH else None)
    return out


def _ocr_cost_digits(ctx: SrContext, mask: MatLike) -> int | None:
    """字形掩码二级 OCR:掩码反转(黑字白底)→ 放大 → OCR 取整数。
    服务一级模板路径覆盖不到的形态:多位数徽章(6/9/12/15/18/27)、模板外数字字形(5-9 无样本)。读不到/域外(> _SHOP_COST_MAX)→ None。
    """
    if mask.size == 0 or not mask.any():
        return None
    up = cv2.resize(mask, (mask.shape[1] * _SHOP_COST_OCR_SCALE,
                           mask.shape[0] * _SHOP_COST_OCR_SCALE),
                    interpolation=cv2.INTER_NEAREST)
    inv = cv2.cvtColor(255 - up, cv2.COLOR_GRAY2RGB)
    v = _first_int([r.data for r in ctx.ocr_service.get_ocr_result_list(image=inv)])
    if v is None or not (1 <= v <= _SHOP_COST_MAX):
        return None
    return v


def read_shop_card_cost_form(ctx: SrContext, screen: MatLike,
                             slot: int) -> tuple[int | None, str]:
    """商店牌 slot(1-5)费用徽章读数 → (费用, 字形形态)。费用 = 1-_SHOP_COST_MAX | None(失读);
    字形形态 = COST_FORM_WHITE(买得起的白数字)/ COST_FORM_PINK(买不起的粉红数字)/ ''(两种字形都不在)。
    裁 screen_info「商店牌-{slot}-费用」area(名字条右端数字窗)。
    两级管线(白字形、粉红字形同走):1. 字形模板快路(数字 1-4 有样本,单/多位数同权——'1'+'2' 两字形即 12),全部字形可分类才拼接直出;
    2. 快路不采信(掩码空返 None/含模板外字形/模板缺)→ 掩码反转黑字白底放大 OCR 慢路(覆盖 5-9 与多位数渲染)。两级皆失读 → 费用 None(调用方走 roster 兜底);空槽(牌区无卡)两种掩码都没字形 → 即时返 (None, ''),零 OCR 成本。
    """
    rect = _area_rect(ctx, f'{A_SHOP_CARD_PREFIX}{slot}{_SHOP_COST_AREA_SUFFIX}',
                      SHOP_SCREEN_NAME)
    if rect is None or screen is None:
        return None, ''
    crop = screen[rect.y1:rect.y2, rect.x1:rect.x2]
    if crop.size == 0:
        return None, ''
    mask, form = _cost_glyph_mask(crop)
    if not mask.any():
        return None, ''
    digits = _classify_glyph_digits(mask)
    if digits and all(d is not None for d in digits) and len(digits) <= 3:
        return int(''.join(str(d) for d in digits)), form
    return _ocr_cost_digits(ctx, mask), form


def read_shop_card_cost(ctx: SrContext, screen: MatLike, slot: int) -> int | None:
    """商店牌 slot(1-5)费用徽章读数 → 1-_SHOP_COST_MAX | None(失读);只要费用时的取法,读法规格见 ``read_shop_card_cost_form``。"""
    return read_shop_card_cost_form(ctx, screen, slot)[0]


def _name_white_px(ctx: SrContext, screen: MatLike, slot: int) -> int:
    """「商店牌-{slot}-名字」area 内三通道最小值 ≥ _SHOP_NAME_WHITE_MIN_CHANNEL 的像素数(名字条白字有多少);area 缺失 → 0。"""
    rect = _area_rect(ctx, f'{A_SHOP_CARD_PREFIX}{slot}{_SHOP_NAME_AREA_SUFFIX}',
                      SHOP_SCREEN_NAME)
    if rect is None or screen is None:
        return 0
    band = screen[rect.y1:rect.y2, rect.x1:rect.x2]
    return 0 if band.size == 0 else int((band.min(axis=2)
                                         >= _SHOP_NAME_WHITE_MIN_CHANNEL).sum())


def _cost_pink_px(ctx: SrContext, screen: MatLike, slot: int) -> int:
    """「商店牌-{slot}-费用」area 内粉红字形判据命中的像素数(留证日志分流用);area 缺失 → 0。"""
    rect = _area_rect(ctx, f'{A_SHOP_CARD_PREFIX}{slot}{_SHOP_COST_AREA_SUFFIX}',
                      SHOP_SCREEN_NAME)
    if rect is None or screen is None:
        return 0
    crop = screen[rect.y1:rect.y2, rect.x1:rect.x2]
    return 0 if crop.size == 0 else int(_pink_glyph_mask(crop).astype(bool).sum())


def _affordable_of(form: str, badge: int | None, gold: int | None) -> bool | None:
    """这一帧这张牌买不买得起:粉红字形 = False(游戏把标价染成粉红就是买不起,数字读没读出都算);
    白字形 = 金币 ≥ 徽章读数;其余(两种字形都不在,或白字形但徽章、金币有一个没读到)= None。"""
    if form == COST_FORM_PINK:
        return False
    if form != COST_FORM_WHITE or badge is None or gold is None:
        return None
    return gold >= badge


def resolve_cost_star(badge_cost: int | None, base_cost: int) -> tuple[int, int, str]:
    """徽章读数 + 1星基准费 → (cost, star, cost_source)(纯函数可单测)。星级 = 读数 ÷ 基准费(费用倍数体系 3^(星级−1):1★×1/2★×3/3★×9)。
    基准费 = 当前费用档(银狼LV.999 升费后 ≠ 注册表起始费),调用方传 cw_economy.effective_cost(唯一读口;普通角色两值恒等)。
    badge 缺失 / base_cost≤0(名字未识别)/ 倍数 ∉ {1,3,9}(含 ×27 超 CW 星级域、非整数倍疑误读)→ 兜底基准费记 1★,cost_source='roster_fallback';倍数命中 → star 1/2/3,cost = 读数实付真值。
    """
    if badge_cost is None or base_cost <= 0:
        return base_cost, 1, COST_SOURCE_ROSTER_FALLBACK
    star = _SHOP_COST_MULT_TO_STAR.get(badge_cost // base_cost) \
        if badge_cost % base_cost == 0 else None
    if star is not None:
        return badge_cost, star, 'badge'
    return base_cost, 1, COST_SOURCE_ROSTER_FALLBACK


# ===== 商店牌试用形态分流(「试用」标签检测)=====
# 判别依据只有右上角「试用」标签:同一试用形态有灰暗化(亮度 50-60)与正常亮度(≥60)
# 两种渲染,亮度门判不出;身份仍走既有 SIFT 链,标签只回答「是不是试用形态」。
_TRIAL_BADGE_TM_SUB_DIR: str = 'cw_others'
_TRIAL_BADGE_TMPL_ID: str = 'trial_badge'
#: 标签搜索带(相对「商店牌-N」rect 的右上角子区偏移 (x1,y1,x2,y2)):标签实测落在
#: (187,52)-(228,77)(相对槽5 rect),搜索带包住之并留浮动余量(标签右缘恒贴卡右缘)。
_TRIAL_BADGE_SUB_RECT: tuple[int, int, int, int] = (150, 30, 228, 100)
#: TM 采信阈值(TM_CCOEFF_NORMED):带标签牌过线侧最低 0.8875、无标签牌最高 0.4645,0.68 两侧余量 ≥0.20;
#: 带标签未过线的 6/979 张落在 0.33-0.46(551 张商店展开帧全量扫描实测)。
_TRIAL_BADGE_TM_THRESH: float = 0.68
#: 标签灰度模板模块级缓存(None=未加载,加载失败亦置 None 不重试)。
_trial_badge_gray: MatLike | None = None
_trial_badge_loaded: bool = False


def _get_trial_badge_gray() -> MatLike | None:
    """加载试用标签 TM 模板灰度图(模块级缓存,幂等,读不到 → None)。
    模板 = 实帧裁片 41×25 红底白字「试用」标签本体(assets/template/cw_others/trial_badge/,经框架 TemplateLoader 读,加载手法同 cw_identity_obs._load_star_tmpl)。
    """
    global _trial_badge_gray, _trial_badge_loaded
    if not _trial_badge_loaded:
        from one_dragon.base.screen.template_loader import TemplateLoader

        _trial_badge_loaded = True
        ti = TemplateLoader().get_template(_TRIAL_BADGE_TM_SUB_DIR,
                                           _TRIAL_BADGE_TMPL_ID)
        _trial_badge_gray = ti.gray if ti is not None else None
    return _trial_badge_gray


def _trial_badge_hit_in_crop(card_crop: MatLike) -> bool:
    """牌面裁片(RGB,「商店牌-N」rect 域)右上角搜索带 TM → 试用标签在场(纯 CV 离线可测,无 ctx 依赖)。
    搜索带 = _TRIAL_BADGE_SUB_RECT 相对偏移,带内定点搜不搜全牌(标签在卡内位置固定,立绘红色元素不进搜索域);调用方 crop 与模板同走灰度 TM(模板源自同灰度管线实帧裁片)。
    """
    tm = _get_trial_badge_gray()
    if tm is None or card_crop is None or card_crop.size == 0:
        return False
    sx1, sy1, sx2, sy2 = _TRIAL_BADGE_SUB_RECT
    sub = card_crop[sy1:sy2, sx1:sx2]
    if sub.shape[0] < tm.shape[0] or sub.shape[1] < tm.shape[1]:
        return False
    gray = cv2.cvtColor(sub, cv2.COLOR_RGB2GRAY)
    _, max_val, _, _ = cv2.minMaxLoc(
        cv2.matchTemplate(gray, tm, cv2.TM_CCOEFF_NORMED))
    return bool(max_val >= _TRIAL_BADGE_TM_THRESH)


# ===== 商店牌阿哈装备卡分流(卡框纹样 TM 判卡类 + 名字带 OCR 判条目)=====
# 红底装备卡(激活羁绊「欢愉」后商店刷新出现),牌面非角色立绘 → SIFT 恒 miss。
# 分流只放在 SIFT-miss 侧(SIFT 能认出的照旧走角色卡,零回归);名字是唯一条目锚(实测 conf 0.94)。
_AHA_MASK_TMPL_ID: str = 'shop_aha_mask'
#: 纹样搜索带(相对「商店牌-N」rect 的子区偏移 (x1,y1,x2,y2)):纹样实测落在
#: (64,2)-(162,54)(相对槽5 rect),搜索带包住之并留余量(纹样在卡内位置固定)。
_AHA_MASK_SUB_RECT: tuple[int, int, int, int] = (50, 0, 175, 65)
#: TM 采信阈值(TM_CCOEFF_NORMED):正样本 1.000、负样本最高 0.353,0.6 两侧余量 ≥0.25。
#: ⚠️ 正样本只有模板同源一帧,跨帧稳定性未测,待新样本回填复核。
_AHA_MASK_TM_THRESH: float = 0.6
#: 名字带 area 后缀(与「商店牌-N-费用」同 y 带、位于费用徽章左侧)。
_SHOP_NAME_AREA_SUFFIX: str = '-名字'
#: 纹样灰度模板模块级缓存(None=未加载,加载失败亦置 None 不重试)。
_aha_mask_gray: MatLike | None = None
_aha_mask_loaded: bool = False


# ===== 商店牌特殊效果卡分流(与欢愉羁绊装备卡分属两族)=====
# 红底效果卡(上场星神★阿哈角色时出现),牌面是剪影非角色立绘 → SIFT 恒 miss;
# 两族纹章 TM 互不命中(互测 ≤0.413 < 阈 0.6)分流无歧义,卡类 = 纹章 TM,条目 = 名字带 OCR。
_SPECIAL_CREST_TMPL_ID: str = 'shop_special_crest'
#: 纹章搜索带(相对「商店牌-N」rect 的子区偏移):与阿哈装备纹样同带
#: ``(50,0)-(175,65)``——两族纹章同在卡顶中央,共用搜索带减少一处常量。
_SPECIAL_CREST_SUB_RECT: tuple[int, int, int, int] = (50, 0, 175, 65)
#: TM 采信阈值(TM_CCOEFF_NORMED):正样本 1.000、负样本最高 0.453,0.6 两侧余量 ≥0.147。
#: ⚠️ 正样本只有模板同源一帧,跨卡稳定性未测;红底但非本族的卡未采样,待新样本回填复核。
_SPECIAL_CREST_TM_THRESH: float = 0.6
#: 纹章灰度模板模块级缓存(加载手法与 ``_get_aha_mask_gray`` 同)。
_special_crest_gray: MatLike | None = None
_special_crest_loaded: bool = False


def _get_special_crest_gray() -> MatLike | None:
    """加载特殊效果卡卡框纹章 TM 模板灰度图(模块级缓存,幂等,读不到 → None)。
    模板 = 实帧裁片 65×48 菱形纹章(assets/template/cw_others/shop_special_crest/,经框架 TemplateLoader 读)。
    """
    global _special_crest_gray, _special_crest_loaded
    if not _special_crest_loaded:
        from one_dragon.base.screen.template_loader import TemplateLoader

        _special_crest_loaded = True
        ti = TemplateLoader().get_template(_TRIAL_BADGE_TM_SUB_DIR,
                                           _SPECIAL_CREST_TMPL_ID)
        _special_crest_gray = ti.gray if ti is not None else None
    return _special_crest_gray


def _special_crest_hit_in_crop(card_crop: MatLike) -> bool:
    """牌面裁片(RGB,「商店牌-N」rect 域)顶部搜索带 TM → 特殊效果卡框纹章在场。

    纯 CV 离线可测(无 ctx 依赖);TM 公共体见 ``_crest_tm_hit``。
    """
    return _crest_tm_hit(card_crop, _get_special_crest_gray(),
                         _SPECIAL_CREST_SUB_RECT, _SPECIAL_CREST_TM_THRESH)


def _get_aha_mask_gray() -> MatLike | None:
    """加载阿哈卡框纹样 TM 模板灰度图(模块级缓存,幂等,读不到 → None)。
    模板 = 实帧裁片 98×52 新月+面具纹样(assets/template/cw_others/shop_aha_mask/);加载手法同 _get_trial_badge_gray。
    """
    global _aha_mask_gray, _aha_mask_loaded
    if not _aha_mask_loaded:
        from one_dragon.base.screen.template_loader import TemplateLoader

        _aha_mask_loaded = True
        ti = TemplateLoader().get_template(_TRIAL_BADGE_TM_SUB_DIR,
                                           _AHA_MASK_TMPL_ID)
        _aha_mask_gray = ti.gray if ti is not None else None
    return _aha_mask_gray


def _aha_mask_hit_in_crop(card_crop: MatLike) -> bool:
    """牌面裁片(RGB,「商店牌-N」rect 域)顶部搜索带 TM → 阿哈卡框纹样在场(纯 CV 离线可测,无 ctx 依赖)。
    搜索带 = _AHA_MASK_SUB_RECT 相对偏移,带内定点搜(纹样在卡内位置固定);调用方 crop 与模板同走灰度 TM(模板源自同灰度管线实帧裁片)。
    """
    return _crest_tm_hit(card_crop, _get_aha_mask_gray(),
                         _AHA_MASK_SUB_RECT, _AHA_MASK_TM_THRESH)


def _crest_tm_hit(card_crop: MatLike, tm: MatLike | None,
                  sub_rect: tuple[int, int, int, int],
                  thresh: float) -> bool:
    """卡框纹章 TM 公共体(两卡族分流共用;模板/搜索带/阈值参数化)。

    搜索带 = ``sub_rect`` 相对「商店牌-N」rect 的偏移(纹章在卡内位置
    固定,带内定点搜);灰度口径:调用方 crop 与模板同走灰度 TM。
    """
    if tm is None or card_crop is None or card_crop.size == 0:
        return False
    sx1, sy1, sx2, sy2 = sub_rect
    sub = card_crop[sy1:sy2, sx1:sx2]
    if sub.shape[0] < tm.shape[0] or sub.shape[1] < tm.shape[1]:
        return False
    gray = cv2.cvtColor(sub, cv2.COLOR_RGB2GRAY)
    _, max_val, _, _ = cv2.minMaxLoc(
        cv2.matchTemplate(gray, tm, cv2.TM_CCOEFF_NORMED))
    return bool(max_val >= thresh)


def _read_shop_card_name(ctx: SrContext, screen: MatLike, slot: int,
                         via_equip_registry: bool) -> str:
    """非角色卡 slot(1-5)名字带 OCR → 条目名;失读 → ''(不猜)。
    裁 screen_info「商店牌-{slot}-名字」area(费用徽章左侧同带);阿哈装备卡(via_equip_registry=True)注册表规范名优先:get_equip 精确命中 → 官方名,未命中 → OCR 原文照返,不做模糊纠错(阿哈商品池成员未采样,模糊匹配对小词表才安全);特殊效果卡(False)无注册表,OCR 原文照返。
    条目名与费用读数独立降级(名字失读不拖累费用)。
    """
    rect = _area_rect(ctx, f'{A_SHOP_CARD_PREFIX}{slot}{_SHOP_NAME_AREA_SUFFIX}',
                      SHOP_SCREEN_NAME)
    if rect is None or screen is None:
        return ''
    crop = screen[rect.y1:rect.y2, rect.x1:rect.x2]
    if crop.size == 0:
        return ''
    text = ''.join(r.data for r in ctx.ocr_service.get_ocr_result_list(image=crop)).strip()
    if not text:
        return ''
    if not via_equip_registry:
        return text
    eq = ctx.currency_war_service.get_equip(text)
    return eq.name if eq is not None else text


# ===== 商店牌角色卡名字条 OCR 兜底(SIFT-miss 侧)=====
# 压暗/变体形态 SIFT miss 时裁名字条直读文字、纠名对已知牌名单,过线才认;
# 不加压暗态模板(规范:识别兜底一律走名字条文字识别+纠名)。
# 分流只放在 SIFT-miss 侧,SIFT 认得出的照旧走卡面比对,零回归。
#: 名字条 OCR 归一文本对规范名的 LCS 相似度采信线(LCS 长/规范名长):miss 槽实测 1.0,
#: 已知最差误读「菈→拉」0.75 亦过;分隔点互串已由归一消除,再低的线会给杂讯放行。
_SHOP_NAME_BAND_LCS_MIN: float = 0.6


def _normalize_card_name(text: str) -> str:
    """名字条文本归一:去全部空白;OCR 的「•」当「·」(画面与 roster 的名字分隔点各用其一,识别互串)。"""
    return str_utils.remove_whitespace(text).replace('•', '·')


def _pick_roster_name_by_lcs(norm: str, names: list[str]) -> str | None:
    """归一名对规范名清单取 LCS 最佳(纯函数可测);无过线候选 → None。
    选序 = (LCS 绝对字数, 占规范名长比例) 双键取大:OCR 文本含短名全文时两者比例同为满分
    (知更鸟·晴歌 vs 知更鸟),绝对字数大者解释更多原文,短名前缀误抢靠它压掉;比例只作
    同字数时的贴合度平局裁决。"""
    best: str | None = None
    best_key: tuple[int, float] = (0, 0.0)
    for name in names:
        norm_name = _normalize_card_name(name)
        if not norm_name:
            continue
        lcs = str_utils.longest_common_subsequence_length(norm, norm_name)
        if lcs == 0:
            continue
        ratio = lcs / len(norm_name)
        if ratio < _SHOP_NAME_BAND_LCS_MIN:
            continue
        if (lcs, ratio) > best_key:
            best, best_key = name, (lcs, ratio)
    return best


def _char_name_by_name_band(ctx: SrContext, screen: MatLike, slot: int) -> str | None:
    """商店牌 slot(1-5)名字条 OCR 兜底读角色名 → 规范名;失读/纠名不过线 → None(维持 unknown 不猜)。
    裁「商店牌-{slot}-名字」area 原分辨率直读(与 ``_read_shop_card_name`` 同一裁法),归一(去空白、
    「•」当「·」)后对已知牌名单(= SIFT 同源 roster,``all_unit_names``)按 ``_pick_roster_name_by_lcs``
    纠名,过线才认;出口域与 SIFT 命中同为 roster 规范名。
    """
    text = _read_shop_card_name(ctx, screen, slot, via_equip_registry=False)
    if not text:
        return None
    norm = _normalize_card_name(text)
    if not norm:
        return None
    return _pick_roster_name_by_lcs(norm, sorted(ctx.currency_war_service.all_unit_names))


def _anchor_hit_full_ocr(full_ocr, area) -> bool:
    """全帧 OCR 位匹配识别标志判定:token 文本 LCS≥0.5 且 bbox 中心落在 area.rect 内。
    走全帧路径是刻意的:裁剪路径对买光态暗钮确定性拒识(det 对低对比小图不可检);识别层与漏斗既有全帧结果同源。"""
    from one_dragon.utils import str_utils
    if not full_ocr or area is None:
        return False
    area_rect = getattr(area, 'rect', None)
    expected = str_utils.gt(getattr(area, 'text', '') or '', 'game')
    if area_rect is None or not expected:
        return False
    for r in full_ocr:
        data = getattr(r, 'data', '')
        if not data or not str_utils.find_by_lcs(expected, data,
                                                 percent=0.5):
            continue
        # OcrMatchResult 几何 = x/y/w/h(无 rect 属性;位匹配按中心点)
        cx = getattr(r, 'x', None)
        cy = getattr(r, 'y', None)
        rw = getattr(r, 'w', 0)
        rh = getattr(r, 'h', 0)
        if cx is None or cy is None:
            continue
        cx = cx + rw / 2
        cy = cy + rh / 2
        if area_rect.x1 <= cx <= area_rect.x2 \
                and area_rect.y1 <= cy <= area_rect.y2:
            return True
    return False


def read_shop_cards(ctx: SrContext, screen: MatLike,
                    full_ocr: list | None = None,
                    *, badge_costs: dict[int, int | None] | None = None,
                    gold: int | None = None,
                    affordable: dict[int, bool | None] | None = None,
                    ) -> list[ShopSlot] | None:
    """SIFT 商店牌行 → 定长 5 槽三态数组(ShopSlot);返回 None = 店未开(收起识别标志 miss,调用方漏斗不写 payload)。买光 = [empty×5] 是合法真值,unknown = 应为内容但识别失败(决策一律跳过)。
    `gold` = 调用方已读的本帧金币(读数链自身不读金币),只进留证行内容不参与判定;本帧有 unknown 槽(偶发识别失败 = 取证目标)即记 info 留证,同一帧合并成一行,槽号+判定值+亮度+名字带白字+帧序(金币 0 的买不起压暗帧同样留——压暗帧上也可能有认不出的槽要对),empty 槽(常态占位带)照旧 debug 且仅金币充足时记,防常态刷屏。
    逐槽判定:rect 缺失 = unknown(建档漂移);亮度均值 <50 且名字带白字不足 = empty(确定性占位带,实测真卡 min 67.4 vs 空槽 19.5);亮度 <60 的槽要有「试用」标签或名字带白字才放行(买不起的牌卡面压暗后亮度落到 42-57,名字条白字还在),两样都没有 = unknown 灰带不猜;亮度 ≥60 直接放行。放行后进 SIFT:命中 = content;miss 依次查阿哈装备卡、特殊效果卡(纹样/纹章 TM 分流),再 miss 走名字条 OCR 纠名兜底(裁「商店牌-N-名字」直读,对 roster 同源名单 LCS 过线才认,成功侧日志注明「名字条兜底」),仍不中 = unknown 不猜;SIFT 阈值不变,兜底只放在 SIFT-miss 侧。
    终判稳定门:全 empty 或含 unknown 的判定成立前 0.8s 后重读一次,两帧逐槽一致才接受,不一致 = 过渡帧以第二次为准(上限一次,不构成等待环);离线帧不睡,重读经 _reread_frame(非实时帧返 None → 收起标志重判返 None、其余保首读)。
    faction 语义:'?'= 未知(name 空/不在注册表);''= 已知无阵营(白厄类)。返回的牌面是该图自己的,不是当前画面。
    调用方给了 `badge_costs` 字典,每一槽内容牌费用徽章的读数会另记进去(没读到记 None),给 agent 拼读数用;给了 `affordable` 字典,每一槽内容牌买不买得起另记进去(True/False/None,算法见 ``_affordable_of``),同样只给 agent 用。
    """
    templates = ensure_portrait_templates(ctx)
    _si = ctx.screen_loader.get_screen(SHOP_SCREEN_NAME)
    _collapse_area = next((a for a in _si.area_list if a.area_name == '按钮-收起'), None) if _si else None
    if _collapse_area is None:
        # 识别标志缺失 fail-open 告警(改名/删 area 的回归可见性,r9 review)。
        from one_dragon.utils import log_utils
        log_utils.log.warning('[cw!] read_shop_cards 商店开态识别标志「按钮-收起」缺失(fail-open)→ 检查 yml')
    if _collapse_area is not None and full_ocr is not None:
        # 全帧 OCR 位匹配判定收起标志:裁剪路径对买光态暗钮确定性拒识(det 对低对比小图
        # 不可检,二值化也不救),全帧结果漏斗本就有,零额外成本。判定确定 → 无重试。
        if not _anchor_hit_full_ocr(full_ocr, _collapse_area):
            return None
    elif _collapse_area is not None:
        # 无全帧结果的调用方:二值化裁剪门,首判 miss → 0.6s 单次重判(过渡帧防抖)。
        # 离线帧不睡不截屏:重读帧经 _reread_frame,非实时帧下返 None → 第二帧不可得,
        # 与截屏失败同形,按店未开处理返 None。
        from one_dragon.base.screen.screen_utils import (
            find_area_in_screen,
        )
        from one_dragon.utils import cv2_utils
        _bin_screen = cv2_utils.to_binary(screen, threshold=127)
        if _bin_screen.ndim == 2:
            import cv2 as _cv2
            _bin_screen = _cv2.cvtColor(_bin_screen, _cv2.COLOR_GRAY2BGR)
        if find_area_in_screen(ctx, _bin_screen, _collapse_area).value != 1:
            import time as _time
            if frame_is_live():
                _time.sleep(0.6)
            _frame2 = _reread_frame(ctx)
            if _frame2 is None:
                return None
            _bin2 = cv2_utils.to_binary(_frame2, threshold=127)
            if _bin2.ndim == 2:
                _bin2 = _cv2.cvtColor(_bin2, _cv2.COLOR_GRAY2BGR)
            if find_area_in_screen(ctx, _bin2, _collapse_area).value != 1:
                return None

    def _read_once(scr: MatLike, frame_tag: str) -> list[ShopSlot]:
        # 当前费用档来自状态容器(银狼 LV.999 升费后商店费用除数):局外/无对局 = None,
        # 调用点回退注册表起始费;费用档读口 = cw_economy.effective_cost。
        # 这是 bot 那份费用的算法;给 agent 的费用只看徽章读数,不看费用档。
        _gs = game_state_from_ctx(ctx)
        # unknown 槽留证无条件(本帧有就留,金币 0 的压暗帧同样取证);金币充足门只管
        # empty 槽的 debug 行(常态空槽每帧都有,防刷屏)。
        _log_empty_debug = gold is not None and gold > 0
        # 同帧 unknown 槽留证段,循环结束合并成一行 info(防金币 0 全 unknown 一次五行)。
        _unknown_notes: list[str] = []

        def _cost_of(i: int) -> int | None:
            """读本槽费用徽章;调用方给了字典时,徽章读数与买不买得起各另记一笔。"""
            badge, form = read_shop_card_cost_form(ctx, scr, i)
            if badge_costs is not None:
                badge_costs[i] = badge
            if affordable is not None:
                affordable[i] = _affordable_of(form, badge, gold)
            return badge
        out: list[ShopSlot] = []
        for i in range(1, 6):
            rect = _area_rect(ctx, f'{A_SHOP_CARD_PREFIX}{i}',
                              SHOP_SCREEN_NAME)
            if rect is None:
                _unknown_notes.append(f'商店牌{i} 判unknown-area缺失')
                out.append(ShopSlot(kind='unknown'))
                continue
            crop = scr[rect.y1:rect.y2, rect.x1:rect.x2]
            _mean = float(crop.mean())
            _name_white = _name_white_px(ctx, scr, i)
            if _mean < 50 and _name_white < _SHOP_NAME_WHITE_MIN_PX:
                # 确定性占位带(实测空槽 19.5;低等级商店后槽未解锁是常态)
                if _log_empty_debug:
                    # 常态空槽每帧都有,降 debug 防噪音;取证目标(偶发识别失败)只在 unknown 档 info。
                    log.debug('[cw][read_shop_cards] 商店牌%d 留证:判empty'
                              '(亮度%.1f 名字带白字%dpx,%s,gold=%s)',
                              i, _mean, _name_white, frame_tag, gold)
                out.append(ShopSlot(kind='empty'))
                continue
            # 「试用」标签检查对全部内容亮度域(≥50)无条件执行:同一试用形态有灰暗化与正常
            # 亮度两种渲染,亮度门判不出,标签是唯一判别;两形态都标 trial 放行既有 SIFT 链。
            _is_trial = _trial_badge_hit_in_crop(crop)
            if _mean < 60 and not _is_trial and _name_white < _SHOP_NAME_WHITE_MIN_PX:
                # 灰带里既没标签也没名字条白字 = 维持 unknown 不猜(防线不放松:亮度不到 60
                # 只凭标签或名字条白字放行,SIFT 阈值不变)。
                _unknown_notes.append(
                    f'商店牌{i} 判unknown-灰带无试用标'
                    f'(亮度{_mean:.1f} 名字带白字{_name_white}px)')
                out.append(ShopSlot(kind='unknown'))
                continue
            avatar_id, _inliers = (identify_character(crop, templates)
                                   if templates is not None else (None, 0))
            # SIFT miss → 依次查阿哈装备卡(纹样 TM)、特殊效果卡(纹章 TM),均不命中维持
            # unknown 不猜;分流只在 SIFT-miss 侧做,SIFT 认出的照旧走角色卡。
            if avatar_id is None:
                if _aha_mask_hit_in_crop(crop):
                    _badge = _cost_of(i)
                    if _badge is not None:
                        _cost, _star, _cost_src = _badge, 1, 'badge'
                    else:
                        # 装备注册表无售价字段可兜底(与角色卡 roster 兜底不同源),
                        # 失读如实记 0;cost_source 沿用「非直读」标记族。
                        _cost, _star, _cost_src = 0, 1, COST_SOURCE_ROSTER_FALLBACK
                    out.append(ShopSlot(kind='content', card=ShopCard(
                        x=(rect.x1 + rect.x2) // 2,
                        slot=i,
                        faction='',   # 装备无阵营(已知无,非未知 '?')
                        name=_read_shop_card_name(ctx, scr, i,
                                                  via_equip_registry=True),
                        cost=_cost,
                        star=_star,
                        cost_source=_cost_src,
                        trial=_is_trial,
                        card_type='aha_equip',
                    )))
                    continue
                if _special_crest_hit_in_crop(crop):
                    _badge = _cost_of(i)
                    # 特殊效果卡无注册表售价可兜底(与装备卡同),失读如实记 0。
                    _cost, _star, _cost_src = ((_badge, 1, 'badge')
                                               if _badge is not None
                                               else (0, 1, COST_SOURCE_ROSTER_FALLBACK))
                    out.append(ShopSlot(kind='content', card=ShopCard(
                        x=(rect.x1 + rect.x2) // 2,
                        slot=i,
                        faction='',   # 特殊效果卡无阵营(已知无,非未知 '?')
                        name=_read_shop_card_name(ctx, scr, i,
                                                  via_equip_registry=False),
                        cost=_cost,
                        star=_star,
                        cost_source=_cost_src,
                        trial=_is_trial,
                        card_type='aha_special',
                    )))
                    continue
                # 名字条 OCR 兜底(规范:压暗/变体形态识别兜底走名字条文字识别+纠名,不加暗态模板):
                # 两族红底卡都不在场 → 裁名字条纠名,过线才认;不过线维持 unknown 不猜。
                _band_name = _char_name_by_name_band(ctx, scr, i)
                if _band_name is None:
                    _unknown_notes.append(
                        f'商店牌{i} 判unknown-SIFT未命中'
                        f'(亮度{_mean:.1f} 试用={_is_trial} 名字带白字{_name_white}px'
                        f' 费用粉红{_cost_pink_px(ctx, scr, i)}px)')
                    out.append(ShopSlot(kind='unknown'))
                    continue
                log.info('[cw][read_shop_cards] 商店牌%d 名字条兜底:纠名=%s'
                         '(SIFT未命中,名字条OCR纠名过线)', i, _band_name)
                name = _band_name
            else:
                name = resolve_char_name(avatar_id) if avatar_id else ''
            ch = ctx.currency_war_service.get_char(name) if name else None
            _badge = _cost_of(i)
            if ch is not None:
                _base = effective_cost(_gs, name) if _gs is not None else ch.cost
                cost, star, cost_src = resolve_cost_star(_badge, _base)
                if _badge is not None and cost_src == COST_SOURCE_ROSTER_FALLBACK:
                    if _badge == _base * 27:
                        log.warning('[cw!] 商店牌%d 费用读数=%s = 基准费 %s 的 27 倍(=4★,'
                                    '超 CW 3★ 星级域)→ 基准费兜底留证(复现即 gameplay 异常信号)',
                                    i, _badge, _base)
                    else:
                        log.warning('[cw!] 商店牌%d 费用读数=%s 非基准费 %s 的 1/3/9 倍'
                                    '(疑误读)→ 基准费兜底留证', i, _badge, _base)
            else:
                # 名字未识别:徽章可读时费用信徽章(实付价真值),星级保守 1。
                if _badge is not None:
                    cost, star, cost_src = _badge, 1, 'badge'
                else:
                    cost, star, cost_src = 0, 1, COST_SOURCE_ROSTER_FALLBACK
            card = ShopCard(
                x=(rect.x1 + rect.x2) // 2,
                # 物理槽号 = 循环 area 序号(1-5):执行侧点击按它取「商店牌-N」坐标。
                slot=i,
                faction=(ch.factions[0] if (ch is not None and ch.factions)
                         else ('' if ch is not None else '?')),
                name=name,
                cost=cost,
                star=star,
                cost_source=cost_src,
                trial=_is_trial,
            )
            out.append(ShopSlot(kind='content', card=card))
        if _unknown_notes:
            log.info('[cw][read_shop_cards] 留证:同帧%d槽unknown(%s;%s,gold=%s)',
                     len(_unknown_notes), '; '.join(_unknown_notes),
                     frame_tag, gold)
        while len(out) < 5:
            out.append(ShopSlot(kind='empty'))
        return out

    slots = _read_once(screen, '首读')

    def _volatile(ss: list[ShopSlot]) -> bool:
        return (all(s.kind == 'empty' for s in ss)
                or any(s.kind == 'unknown' for s in ss))

    if not _volatile(slots):
        return slots
    # 终判稳定门:全 empty / 含 unknown 的易误判判定强制重观察一次——防淡入帧被误判
    # empty → 买光店假象 → 误关店。不一致 = 过渡帧,以第二次为准;上限一次不构成等待环。
    # 离线帧不睡,重读帧经 _reread_frame(非实时帧返 None)→ 保首读。
    import time as _time

    if frame_is_live():
        _time.sleep(0.8)
    # 重读帧缺席(截取失败 / 离线帧)= 无法重观察,保首读不猜。
    _frame2 = _reread_frame(ctx)
    slots2 = (_read_once(_frame2, '复判') if _frame2 is not None else slots)
    return slots2



# ===== 组合入口 =====
def _level_from_xp(xp_progress: tuple[int, int] | None) -> int | None:
    """XP 条分母反推当前等级:"cur/need" 的 need = 当前级→下一级门槛,反查
    ``XP_TO_NEXT_LEVEL``。1-2 级门槛不在表(用户表从 LV.3 起)→ None(调用方不覆盖,安全)。"""
    if not xp_progress:
        return None
    _inv = {v: k for k, v in XP_TO_NEXT_LEVEL.items()}
    return _inv.get(xp_progress[1])


def _resolve_level(
    ocr_raw: int | None,
    heuristic: int,
    xp_level: int | None,
    last_level: int,
) -> tuple[int, list[tuple[str, int, int, str, str]], bool]:
    """等级三源解析(纯函数):输入 ocr_raw(「文本-等级」直读,无兜底)/ heuristic(_expected_level 兜底值)/ xp_level(XP 条分母反推)/ last_level(session 上次值;0=新局无历史)。
    返回 (level, events, authoritative):events = [(kind, old, new, verdict, source)] 供调用方记 [cw!]/obs_conflict;authoritative = 本帧等级是否来自真实观测,False=纯启发式——调用方不得写回 last_level_obs(毒化防线)。
    解析序:基值 = ocr_raw(可读)否则 heuristic;xp_level 可读且 ≠ 基值 → 采 XP;
    单调守卫:较 last 下降 → XP 已确认豁免采新,XP 未确认视为 OCR 误读保旧;跳变守卫:较 last 跳 >+2 且 XP 未确认 → 保旧。
    """
    level = ocr_raw if ocr_raw is not None else heuristic
    events: list[tuple[str, int, int, str, str]] = []
    # XP 覆盖只在真实双源分歧(OCR 可读)时记事件;OCR 失读时兜底让位 XP 是设计常态,不留证。
    if xp_level is not None and xp_level != level and ocr_raw is not None:
        events.append(('xp_override', level, xp_level, '采新-XP分母反推', 'xp_denominator'))
    if xp_level is not None and xp_level != level:
        level = xp_level
    if last_level:
        _xp_sovereign = xp_level is not None and level == xp_level
        if level < last_level:
            if _xp_sovereign:
                # 上次值疑似被启发式/误读毒化,XP 独立源向下校正(乒乓根治)。
                events.append(('xp_down', last_level, level,
                               '采新-XP下行校正(上次值疑似毒化)', 'xp_denominator'))
            else:
                events.append(('mono', last_level, level,
                               '保旧-单调守卫(下降强可疑)', 'ocr'))
                level = last_level
        elif level > last_level + 2:
            if _xp_sovereign:
                events.append(('jump_ok', last_level, level,
                               '采新-XP确认真跳变放行', 'ocr+xp_denominator'))
            else:
                events.append(('jump', last_level, level,
                               '保旧-跳变守卫(单源跳变拒,XP未确认)', 'ocr'))
                level = last_level
    authoritative = ocr_raw is not None or xp_level is not None
    return level, events, authoritative


#: _resolve_level 事件 → 日志格式({o}=旧值,{n}=新值;消费方 read_game_state)
_LV_LOG_FMT: dict[str, str] = {
    'xp_override': '[cw!] level 修正:OCR 读 {o},XP 分母反推 {n}(以 XP 为准)',
    'xp_down': '[cw!] level XP下行校正:上次 {o}(疑似兜底毒化) → XP 反推 {n}(乒乓根治)',
    'mono': '[cw] level 单调守卫:OCR 读 {n} < 上次 {o}(误读)→ 用 {o}',
    'jump': '[cw!] level 跳变守卫:OCR 读 {n} > 上次 {o}+2(疑似 XP 数字混入) → 用 {o}(误读不锁死)',
    'jump_ok': '[cw] level 真跳变放行:{o} → {n}(XP 分母独立确认)',
}


# ===== 规范入口序列:阶段键 + 每阶段字段规格 =====
# 「先清场、再识别、后动作」:P0 清场期零业务识别 → P1 干净备战期全量基线 →
# P2 动作期(开店/overlay)只读该动作决策所需。字段规格 = read_game_state 的逐字段门。

#: P1 干净备战期(关店备战帧):全量识别基线,含 hp 真读主路径(shop 关帧血量区
#: 可见)。shop_cards/refresh_probs 属开店面板,必空不读。
PHASE_PREP_CLEAN: str = 'prep_clean'
#: P2a 开店动作期:仅买牌决策所需;hp/node_type 结构必空,
#: cap/deployed/难度/连胜以 P1 基线为准。
PHASE_PREP_SHOP_OPEN: str = 'prep_shop_open'
#: 战斗/过渡帧:仅位面轮次(恢复对局检测消费面只有 plane/round)。
PHASE_BATTLE_OR_TRANSIT: str = 'battle_or_transit'

#: 每阶段可读字段集(read_game_state 逐段门;phase=None=全量=现行为)。
#: 字段键与 read_game_state 内各识别段一一对应;hp 段特殊:在集内=真读
#: (read_hp_opt),不在=对账沿用(reconcile,零 OCR)。
PHASE_FIELD_SPEC: dict[str, frozenset[str]] = {
    PHASE_PREP_CLEAN: frozenset({
        'gold', 'phase_round', 'hp', 'node_type', 'xp', 'level',
        'deploy_cap', 'deployed_count', 'enemy_difficulty',
        'level_up_cost', 'streak',
    }),
    PHASE_PREP_SHOP_OPEN: frozenset({
        'gold', 'phase_round', 'xp', 'level', 'level_up_cost',
        'shop_cards', 'refresh_probs',
    }),
    PHASE_BATTLE_OR_TRANSIT: frozenset({'phase_round'}),
}


@dataclass(frozen=True)
class GameStateReadReceipt:
    """read_game_state 轻量回执:本帧逐面读数 + 保真位(状态容器直写已在读取过程内完成,状态容器单例 game_state_of(session) 才是决策真值源)。
    gold 失读 raw 0(gold_readable=False);hp = 对账层决策值(hp_readable/hp_trusted 位);level = 三源解析值(level_readable 阶段跳过帧按缺省 True)。
    board = 状态容器按现有上阵行现算的羁绊计数,不是本帧读数(可能滞后本帧画面;没有对局上下文 = 空表)。
    shop 读数域 None(离屏/店未开)在回执域归并为空载荷,三态区分归状态容器域 gs.shop.value;deploy_count/deploy_cap = 「X/Y」两个数,streak = 带符号连胜连败值(结算值优先)。
    refresh_btn = 刷新钮按钮态读数(仅开店动作期、或全量路径且画面是开商店画面时读);analyze_screen 的 extras 从这里取,没读的阶段是缺省值。
    ``phase_readable``、``streak_on_screen``、``shop_badges``、``shop_affordable`` 给 agent 的读数用,bot 不读它们。
    """

    gold: int = 0
    gold_readable: bool = False
    hp: int | None = None
    hp_readable: bool = False
    hp_trusted: bool = False
    level: int = 1
    level_readable: bool = True
    plane: int = 1
    round_num: int = 1
    node_type: str | None = None
    board: dict[str, int] = field(default_factory=dict)
    shop: list = field(default_factory=list)
    streak: int | None = None
    deploy_count: int | None = None
    deploy_cap: int | None = None
    xp_progress: tuple[int, int] | None = None
    levelup_cost: int | None = None
    refresh_probs: dict[int, float] | None = None
    refresh_btn: ShopRefreshButton | None = None
    #: 下面三项只给 agent 的读数用,bot 不读。phase_readable = 位面和轮次是这一帧读到、并且被采信了的;
    #: streak_on_screen = 这一帧「文本-连胜数」那一块读到的数字(不带正负号);没读到、或者这个阶段不读 = None。
    #: shop_badges = 本帧读牌那一步每一槽费用徽章的读数(槽号 1..5 → 徽章上的数,徽章没读到是 None);
    #: 这一帧没读商店牌 = None。
    #: shop_affordable = 本帧读牌那一步每一槽内容牌买不买得起(槽号 1..5 → True/False/None,
    #: 算法见 read_shop_cards 的 ``_affordable_of``);这一帧没读商店牌 = None。
    phase_readable: bool = False
    streak_on_screen: int | None = None
    shop_badges: dict[int, int | None] | None = None
    shop_affordable: dict[int, bool | None] | None = None


# ===== 账实金对账生产者 =====

#: 同帧去重键(最近一次已产证的对账 (frame, 实读, 账面)):同帧并发重入只产一条
#: 证据行防刷屏;跨帧或读数/账面任一变化 = 新事件照常对账。best-effort 无锁:
#: 并发竞态最坏多写一条,证据行幂等可接受。
_last_gold_reconcile_key: tuple[str, int, int] | None = None


def _reconcile_gold_against_container(gs, gold_read: int,
                                      frame: str, screen) -> None:
    """账实金对账生产者:备战帧金实读 vs 状态容器账面。入口第一句取走节点开头收入窗口(读一次即清):
    实读大于账面、且账面来源是观察或从观察沿用下来(:func:`carried_value_origin`)= 节点开头收入预期内,落 obs_conflict('boundary_income_credited') 台账行,
    不落 gold_delta、不告警;数额不建模,金币由漏斗里紧随的 ``gs.observe(gs.gold, …)`` 写入。
    其余:gap = |实读(稳定门采信值) − gs.gold 现值(账面)|;gap>0 落 obs_conflict('gold_delta') 证据行,
    分级由告警门承担(阈值单一源 = kernel/cw_observe.GOLD_DELTA_ALARM_GAP,超阈 → [cw!][alarm][gold_delta] 告警行,≤阈仅留存证据);gap=0 = 账实一致静默;账面 None(本局尚无金读数)= 无基线静默跳过;
    账面还是开局种子(:func:`is_opening_seed`,对局中途重建上下文后的猜测基线)= 读屏覆盖是随机态规范的预期内覆盖(game-state.md §4),与 None 同出口静默跳过、不产冲突证据。
    ⚠️ 时点约束:必须挂在本帧 observe 写之前的状态容器现值上——插在写后容器已被本帧读数覆盖,gap 恒 0,告警静默死亡且无报错。
    """
    global _last_gold_reconcile_key
    boundary_due = gs.take_boundary_income_due()
    ledger = gs.gold.value
    if ledger is None or is_opening_seed(gs.gold):
        return
    gap = abs(int(gold_read) - int(ledger))
    if gap == 0:
        return
    if boundary_due and int(gold_read) > int(ledger) \
            and carried_value_origin(gs.gold) == 'observation':
        obs_conflict('boundary_income_credited', int(ledger), int(gold_read),
                     screen,
                     verdict=('节点开头收入入账(节点推进落账后第一个带金币读数的帧,'
                              '实读多于账面;账面来源 = 观察或从观察沿用下来;'
                              '数额不建模,金币由紧随的观察写入)'),
                     source=f'gold_boundary_income,ledger_source={gs.gold.source}')
        return
    key = (str(frame), int(gold_read), int(ledger))
    if key == _last_gold_reconcile_key:
        return   # 同帧并发重入:已产证,不重复
    _last_gold_reconcile_key = key
    obs_conflict('gold_delta', int(ledger), int(gold_read), screen,
                 verdict=('备战帧账实金对账(实读 vs 状态容器账面;'
                          '超阈=告警行,≤阈=留存证据;账面来源见 source 位)'),
                 source=f'gold_ledger_reconcile,ledger_source={gs.gold.source}')


def read_game_state(ctx: SrContext, screen: MatLike,
                    phase: str | None = None,
                    screen_name: str | None = None,
                    gold_probe: GoldProbe | None = None) -> GameStateReadReceipt:
    """备战屏截图 → 状态容器直写(obs 族 sig)+ 轻量回执(GameStateReadReceipt);phase: prep_clean/prep_shop_open/battle_or_transit 阶段键,None = 全量路径。
    历史图(frame_is_live() 为假)只读不写:读数照常进回执,状态容器一个字段都不动——旧图的读数不属于正在跑的那一局,写进去会盖掉这一局的真值。
    各字段读不到时,回执里是给 bot 用的保守值(默认值、兜底的估计、对账先验),同时带「读到了没有」的标记;给 agent 的读数按标记给 None(规则出处 flow/screen-op.md §2);hp 读不到 → reconcile_hp 对账;本漏斗不写席位域(v1 不读 bench/deployed 身份)。
    """
    from sr_od.application.currency_war.kernel import cw_observe as _obs_mod
    _spec = PHASE_FIELD_SPEC.get(phase) if phase is not None else None
    if phase is not None and _spec is None:
        # fail-open:未知阶段名不猜 → 全量 + 告警(拼错阶段名立即暴露,不静默)
        log.warning('[cw!] read_game_state 未注册阶段 %r → 全量读取(fail-open)', phase)
        _spec = None

    def _w(key: str) -> bool:
        """本阶段是否读该字段(None 阶段=全量恒 True)。"""
        return _spec is None or key in _spec

    if _spec is not None:
        # 只有注册阶段才置位:未注册阶段名(fail-open 走全量)置位会把证据行打上假阶段名。
        _obs_mod.set_obs_phase(phase)   # 冲突证据行带阶段(噪声判定位)
    # 金币放到其余读数都读完以后再读:稳定门要等数字稳定,先读别的,等待时间与
    # 别的读数重叠。位面/轮次提前读:round_caps = 状态容器场字段现值(修饰局两位数
    # round 随场字段放行);局外无状态容器 = None 回退默认长度。
    _caps_gs = game_state_from_ctx(ctx)
    (plane, round_num), phase_readable = (
        read_phase_round_detailed(
            ctx, screen,
            round_caps=(_caps_gs.node_seq_by_plane.value
                        if _caps_gs is not None else None))
        if _w('phase_round') else ((1, 1), False))
    from sr_od.application.currency_war.kernel.cw_reconcile import reconcile_hp
    # hp 真读的门 = PHASE_FIELD_SPEC('hp' 在集内才 OCR):hp 区物理只在 shop 关态可见,
    # spec 无 'hp' 的阶段 OCR 必然 miss,是每帧必付的死读。phase=None 全量路径必须与
    # prep_clean 同读 hp(全量调用方的帧多为关店备战帧、hp 可见;跳过会让可见字段恒失读)。
    _hp_opt = (read_hp_opt(ctx, screen)
               if (_spec is None or 'hp' in _spec) else None)
    _sess_hp = getattr(getattr(ctx, 'cw_match', None), 'session', None)
    # 真值帧采新;读不到 = 开局先验或 None 交 reconcile_hp 沿用;hp_trusted = 真读位(判定归 hp_decision_trusted_of)。
    hp_val, hp_readable = reconcile_hp(
        _sess_hp, _hp_opt, screen, source='read_game_state')
    hp_trusted = hp_readable
    # 节点类型查表优先(session 节点序列表;位面内节点类型与数量只有投资环境选择能改变):
    # 表缺/该位次未识别 → 退逐帧标签 OCR,boss 轮次门等语义门不变。三票校验纯日志告警:
    # 表可查时逐帧识别降级为校验票,≥2 独立票一致反对表值才告警(投资环境变异窗豁免),不改行为。
    _ledger_session = getattr(getattr(ctx, 'cw_match', None), 'session', None)
    # spec 无 node_type 的阶段不读节点标签:prep_shop_open 节点行被遮恒 None,battle_or_transit 无消费方
    node_type: str | None = None
    if _w('node_type'):
        _obs_t = gate_node_type(read_node_type(ctx, screen), round_num)
        _ledger_t = ledger_node_type(_ledger_session, plane, round_num)
        node_type = _ledger_t if _ledger_t is not None else _obs_t
        if _ledger_t is not None:
            verify_node_type_votes(ctx, screen, plane, round_num)
    # _last_lv 恒 0 = 无历史先验;等级真值由 gs.level(结算/观察覆盖 + carried)承载
    # _expected_level 结构先验(位面/轮次推算)保留。
    _match = getattr(ctx, 'cw_match', None)
    _last_lv = 0
    xp_progress = (read_xp_progress(ctx, screen, expected_level=(_last_lv or None))
                   if _w('xp') else None)
    level = 1
    level_readable = True
    if _w('level'):
        # 等级三源(OCR 直读/XP 分母反推/启发式兜底)经 _resolve_level 统一仲裁,纯函数语义/事件/防线详见其 docstring。
        _lv_raw = read_level_raw_opt(ctx, screen)
        _xp_lv = _level_from_xp(xp_progress)
        level, _lv_events, _lv_authoritative = _resolve_level(
            _lv_raw, _expected_level(plane, round_num), _xp_lv, _last_lv)
        # level_readable 保真位:False = OCR 与 XP 双失读,纯 _expected_level 启发式兜底,「兜底 4」与「真读 4」遥测可分
        # spec 无 level 的帧保持缺省 True(sim 恒真读帧约定)。
        level_readable = _lv_authoritative
        for _kind, _old, _new, _verdict, _src in _lv_events:
            _fmt = _LV_LOG_FMT.get(_kind)
            if _fmt is not None:
                _msg = _fmt.format(o=_old, n=_new)
                if _kind in ('xp_override', 'xp_down', 'jump'):
                    log.warning(_msg)
                else:
                    log.info(_msg)
            else:
                log.warning(f'[cw!] level {_kind}:{_old}->{_new}')
            obs_conflict('level', _old, _new, screen, verdict=_verdict, source=_src,
                         plane=plane, round_num=round_num)
        # cap 采信门:防抖通过才采信(决策层 max_units 优先读真值、level 兜底),读不到/域外拒信 → None 保持兜底语义
        # 生产 cap = level + 宝钻数。全量路径与阶段 gate 路径同走 resolve_paddle_pair,一次解析产 X/cap 两值,
        # X 供 team_size_used,仅省一次重复识别。
    deploy_cap: int | None
    if _spec is None or 'deploy_cap' in _spec or 'deployed_count' in _spec:
        _paddle_x, deploy_cap = resolve_paddle_pair(ctx, screen, level)
    else:
        deploy_cap = None
        _paddle_x = None
    # enemy_difficulty 逐帧真读优先(备战「文本-难度」OCR):真读命中 → 真值 + live=True;真读 None(stylized OCR 常空)
    # 不落新证,失读帧走 carry 沿用——live=False 的值别当「难度 vs 轮次」曲线样本
    # spec 无此字段的阶段(prep_shop_open 以 P1 基线为准;battle 帧无敌方难度读数)跳过读链。
    enemy_difficulty: int | None
    enemy_difficulty_live = False
    if _w('enemy_difficulty'):
        _ed_live = read_enemy_difficulty(ctx, screen)
        if _ed_live is not None:
            enemy_difficulty = _ed_live
            enemy_difficulty_live = True
        else:
            enemy_difficulty = None
    else:
        enemy_difficulty = None
    level_up_cost: int | None = (
        read_level_up_cost(ctx, screen) if _w('level_up_cost') else None)
    # streak:结算真值带符号直入 gs;无值(离线/测试/开局未结算)→ read_streak 备战 magnitude 兜底
    # 双源交叉核对:|结算|≠备战 且非结算重置边缘(胜→连胜≥1/败→连败≤-1 或 0)→ 一方误读,保留证据。
    _m_st = getattr(ctx, 'cw_match', None)
    _sess = getattr(_m_st, 'session', None) if _m_st is not None else None
    _gs_st = getattr(_m_st, 'gs', None)
    if _gs_st is None and _m_st is not None \
            and getattr(_m_st, 'session', None) is not None:
        from sr_od.application.currency_war.kernel.cw_game_state import (
            game_state_of as _gso_st,
        )
        _gs_st = _gso_st(_m_st.session)
    streak_val: int | None
    _settled = int(_gs_st.streak.value) \
        if (_gs_st is not None and _gs_st.streak.value is not None) else None
    # 画面上的连胜数只读一次:对局状态里有结算画面读来的值时,它只用来交叉核对;没有时它就是 streak
    _prep_streak = read_streak(ctx, screen) if _w('streak') else None
    if _settled is not None:
        streak_val = _settled
        if _w('streak'):
            if (_prep_streak is not None and streak_val != 0
                    and abs(streak_val) != _prep_streak):
                obs_conflict('streak', streak_val, _prep_streak, screen,
                             verdict=('留证-双源不等(结算带符号 vs 备战magnitude,一方误读;'
                                      '处理:单次按噪声忽略,同局 JSONL 频发 >10 行/时'
                                      '→ 排查 read_streak 与结算 streak reader'),
                             source='settlement_vs_prep', plane=plane, round_num=round_num)
    else:
        streak_val = (_prep_streak or 0) if _w('streak') else 0
    # 金读走稳定门 read_gold_settled:开店帧收入计数器可能在跳,单帧读会拿到入账前旧值
    # gold 值 = raw 读数,失读兜底 0;要可信金判读走 gold_readable 位(None=读不到)。
    _gold_opt = (read_gold_settled(ctx, screen, probe=gold_probe)
                 if _w('gold') else None)
    gold_val = 0 if _gold_opt is None else _gold_opt
    gold_readable = _gold_opt is not None   # r319 保真位(对齐 hp_readable)
    # board 不是本帧读数:状态容器按它现有的上阵行现算,本漏斗不写上阵行,可能滞后本帧画面
    # 没有对局上下文(局外/离线)= 空表。
    board_val: dict[str, int] = (
        dict(_caps_gs.board.value) if _caps_gs is not None else {})
    active_strategies_val: list[str] = []
    active_env_val = ''
    plane_bosses_val: list[str | None] = []
    enemy_affixes_val: list[str] = []
    if _match is not None and _match.session is not None:
        from sr_od.application.currency_war.kernel.cw_game_state import (
            game_state_of as _gso_mirror,
        )
        _gs_m = _match.gs if getattr(_match, 'gs', None) is not None \
            else _gso_mirror(_match.session)
        active_strategies_val = list(_gs_m.active_strategies.value or [])
        active_env_val = str(_gs_m.active_env.value or '')
        # 观察了但未回写决策 state 的恒空字段在此集中补(复盘与决策同源);策略器的方向刷新注入保留,两处都幂等(非空才覆)
        # shop_cards:spec 无的阶段(prep_clean/battle)直置 None,连识别标志判定都省
        # 全帧 OCR 一次,识别标志位匹配与牌面判定同源。
    _full_ocr = (ctx.ocr_service.get_ocr_result_list(image=screen, crop_first=False)
                 if _w('shop_cards') else None)
    _shop_badges: dict[int, int | None] = {}
    _shop_affordable: dict[int, bool | None] = {}
    shop_val = (read_shop_cards(ctx, screen, full_ocr=_full_ocr, badge_costs=_shop_badges,
                                affordable=_shop_affordable,
                                gold=(int(gold_val) if gold_readable else None))
                if _w('shop_cards') else None)
    # 概率条只印在开店面板,prep_clean/battle 等 spec 无的阶段读出恒 None,直接跳过
    refresh_probs_val = read_refresh_probs(ctx, screen) if _w('refresh_probs') else None
    # 刷新钮按钮态读数(读链 = cw_shop_refresh_obs.read_shop_refresh_button)
    # 免费态按钮渲染的剩余次数与标价同 rect,免费帧的次数数字会被标价解析误读,按「免费」识别标志分流
    # 灰态判别走金价对比(用本帧已读值,失读传 None 禁 0 假值)。开店动作期与全量路径的开商店帧都读。
    refresh_btn: ShopRefreshButton | None = None
    if phase in (PHASE_PREP_SHOP_OPEN,) or (
            phase is None and screen_name == SHOP_SCREEN_NAME):
        from sr_od.application.currency_war.obs.cw_shop_refresh_obs import (
            read_shop_refresh_button,
        )
        try:
            refresh_btn = read_shop_refresh_button(
                ctx, screen,
                gold=(int(gold_val) if gold_readable else None))
        except Exception:   # noqa: BLE001  读链异常按判不出处理(这一项给空值)
            refresh_btn = None
    # 席满判定 = GameState 派生(kernel/cw_game_state.bench_is_full);
    # 本帧不产席满警告读数。
    if phase is not None:
        from sr_od.application.currency_war.kernel.cw_observe import set_obs_phase
        set_obs_phase(None)   # 冲突行阶段标注随本次读取结束清位(best-effort)

    # ===== 状态容器直写 =====
    # best-effort:任何异常不阻塞返回(记录层故障不毒化决策链),诊断走 [cw!][gs-feed] 日志。
    # 来源标记与失读口径 = skills/sr-od-dev-currency-war/references/game-state.md。
    try:
        from sr_od.application.currency_war.kernel.cw_game_state import (
            ChannelSig,
            NodeKey,
            ShopPayload,
            effective_node_pos,
            game_state_of,
        )
        session = (getattr(_match, 'session', None)
                   if _match is not None and frame_is_live() else None)
        if session is not None:
            gs = game_state_of(session)
            frame = f'p{plane}-r{round_num}'
            _sig_read = ChannelSig(family='obs', actor='cw_observation',
                                   screen=screen_name, mode='read')
            _sig_carry = ChannelSig(family='obs', actor='cw_observation',
                                    screen=screen_name, mode='carried')

            # node kind 未读帧禁合成 'prep' 占位假值:kind 从 gs.node 现值继承合成新键(plane/round 真读更新),evidence 标继承
            # 无现值且未读 → 不写(禁猜);继承窗口内 kind = 上一已知节点类型,备战帧真读即覆盖。
            # 位面轮次本帧没读出的帧(plane/round 是沿用值,含被单调守卫拦下的帧),沿用值
            # 落在生效序位后面时不写镜像:推进落账后写回旧节点会造反向失配,与节点锚定的
            # 倒退免疫同一条纪律。
            _node_mirror_blocked = False
            if not phase_readable:
                _eff_pos = effective_node_pos(gs)
                if _eff_pos is not None and (int(plane), int(round_num)) < _eff_pos:
                    _node_mirror_blocked = True
                    obs_conflict('node', f'{plane}-{round_num}',
                                 f'{_eff_pos[0]}-{_eff_pos[1]}', screen,
                                 verdict='位面轮次本帧没读出,沿用值落在生效序位'
                                         '后面,镜像不写(倒退免疫)',
                                 source='node_mirror_gate')
            if _node_mirror_blocked:
                pass   # 本帧不写 gs.node(两个写分支同过这道门)
            elif node_type is not None:
                gs.observe(gs.node, NodeKey(plane=int(plane),
                                            round_num=int(round_num),
                                            kind=str(node_type)),
                           sig=_sig_read)
            else:
                _prev_node = gs.node.value
                if _prev_node is not None:
                    gs.observe(gs.node,
                               NodeKey(plane=int(plane),
                                       round_num=int(round_num),
                                       kind=_prev_node.kind),
                               evidence='kind_inherited', sig=_sig_read)
                # 无现值且未读:node 不写,保持 None(诚实缺位)
            if _w('gold'):
                if gold_readable:
                    # 账实金对账必须在本帧 observe 写之前、状态容器现值上做——写后容器已被本帧读数覆盖,gap 恒 0,告警静默失效
                    _reconcile_gold_against_container(gs, int(_gold_opt),
                                                      frame, screen)
                    gs.observe(gs.gold, int(gold_val), sig=_sig_read)
                else:
                    gs.carry(gs.gold, frame=frame,
                             sig=_sig_carry)   # raw 0 是 miss 兜底,禁入记录
            if _w('level'):
                if level_readable:
                    gs.observe(gs.level, int(level), sig=_sig_read)
                else:
                    gs.carry(gs.level, frame=frame,
                             sig=_sig_carry)   # 启发式兜底值不是观察
            if _w('xp') and xp_progress is not None:
                gs.observe(gs.xp, tuple(xp_progress), sig=_sig_read)
            if _w('hp'):
                # hp 判读面质量标记落 sig.quality,词表 = real_read/prior(决策消费统一经政策层读口 decision_hp)。
                if hp_readable:
                    gs.observe(gs.hp, int(hp_val), sig=ChannelSig(
                        family='obs', actor='cw_observation',
                        screen=screen_name, mode='read',
                        quality={'hp': 'real_read'}))
                elif hp_val is not None:
                    gs.write_prior(gs.hp, int(hp_val), evidence='prior:adr-0559',
                                   sig=ChannelSig(
                                       family='obs', actor='cw_observation',
                                       screen=screen_name, mode='prior',
                                       quality={'hp': 'prior'}))
                else:
                    gs.carry(gs.hp, frame=frame, sig=ChannelSig(
                        family='obs', actor='cw_observation',
                        screen=screen_name, mode='carried'))
            if _w('enemy_difficulty'):
                if enemy_difficulty_live and enemy_difficulty is not None:
                    gs.observe(gs.enemy_difficulty, int(enemy_difficulty),
                               sig=_sig_read)
                else:
                    gs.carry(gs.enemy_difficulty, frame=frame,
                             sig=_sig_carry)   # session 恒值=沿用
            if _w('level_up_cost') and level_up_cost is not None:
                gs.observe(gs.level_up_cost, int(level_up_cost),
                           sig=_sig_read)
            if _w('deploy_cap'):
                # deploy_cap 只有防抖采信门(双帧一致)的输出才 observe;None = 拒信/失读帧 → carry 沿用
                # 宝钻只增不减,沿用旧值方向安全;禁拿 None/兜底当观察。
                if deploy_cap is not None:
                    gs.observe(gs.deploy_cap, int(deploy_cap),
                               sig=_sig_read)
                else:
                    gs.carry(gs.deploy_cap, frame=frame, sig=_sig_carry)
            if _w('deployed_count'):
                # team_size_used = 同一次「X/Y」读的 X(超限读数已过双帧确认门);None(拒信/失读/超限未确认)→ carry 沿用
                # 字段一旦有过值不得清回 None,同 deploy_cap 处理。
                if _paddle_x is not None:
                    gs.observe(gs.team_size_used, int(_paddle_x),
                               sig=_sig_read)
                else:
                    gs.carry(gs.team_size_used, frame=frame, sig=_sig_carry)
            if _w('streak') and streak_val is not None:
                gs.carry(gs.streak, frame=frame,
                         sig=_sig_carry)   # 结算带符号真值的跨帧沿用
            if _w('shop_cards'):
                if shop_val is not None:
                    # 定长 5 槽直写,三态:read 产物即槽数组,买光 = [empty×5] 是合法真值,None 仅离屏
                    # 内容牌换算已在 read 链内 shop_card_to_container 完成,此处透传。
                    probs = ({int(k): float(v) for k, v in
                              (refresh_probs_val or {}).items()}
                             if refresh_probs_val else {})
                    gs.observe(gs.shop, ShopPayload(cards=shop_val,
                                                    refresh_probs=probs),
                               sig=_sig_read)
                # 识别标志门 miss(shop_val=None)→ 沿用现值不写,照旧决策、执行侧核对兜底;真离屏结构事实由下方 elif 承载
            elif gs.shop.value is not None:
                gs.leave_screen(gs.shop,
                                sig=_sig_read)   # 离开商店画面 = 结构事实(例外)
            if phase in (PHASE_PREP_SHOP_OPEN,) and refresh_btn is not None:
                # 刷新费现场识别通道,识别失败 = None 禁兜底;按钮态读数取自上方读段回执 refresh_btn,这里只写
                # 免费判定输入 = 按钮态识别标志命中(免费帧 = 「免费刷新」+次数,不是「渲染无数字」)
                # 非免费帧 price 与旧直读同源 read_shop_refresh_price;免费帧 → carry 沿旧值。
                _btn = refresh_btn
                # 免费刷新次数复用按钮态读数,零新增读屏:免费态取识别标志次数
                # 付费域(识别标志未中∧标价读出,含耗尽/灰态,游戏规则免费余量恒 0)识别标志计数 0
                # 整帧判不出(free=None)或免费态次数失读 → 跳写(宁缺勿造,读缺值留观察覆盖)。
                if _btn.free is True and _btn.free_remaining is not None:
                    gs.observe(gs.free_refresh_left, int(_btn.free_remaining),
                               sig=_sig_read)
                elif _btn.free is False:
                    gs.observe(gs.free_refresh_left, 0, sig=_sig_read)
                if _btn.free is not True and _btn.price is not None:
                    gs.observe(gs.shop_refresh_cost, int(_btn.price), sig=_sig_read)
                else:
                    gs.carry(gs.shop_refresh_cost, frame=frame, sig=_sig_carry)
            # ===== 开局域/持卡/环境镜像(中继) =====
            # 真写端在各自画面(难度确认屏/简报/事件屏 handler),中继只补写从未写过的字段
            # (source=logic + evidence='session_carrier',已有正式值一律跳过;走 logic_hook 族签名)。
            from sr_od.application.currency_war.kernel.cw_game_state import (
                ChannelSig as _ChannelSig,
            )
            _relay_sig = _ChannelSig(family='logic_hook', actor='cw_observation',
                                     mode='compute')
            gs.relay(gs.active_strategies, list(active_strategies_val),
                     sig=_relay_sig)
            gs.relay(gs.active_env, str(active_env_val), sig=_relay_sig)
            gs.relay(gs.plane_bosses, list(plane_bosses_val), sig=_relay_sig)
            gs.relay(gs.enemy_affixes, list(enemy_affixes_val), sig=_relay_sig)
            # equips 装备库存的观察写端 = 备战入口观察链装备区采集(cw_screen_prep_observer.observe_prep_screen 装配点)
            # 画面上下文:本函数无条件随分派写 prev/current 上下文对(上下文域唯一写点);battle_or_transit 记分支 token,
            # phase None 按干净备战帧记;本调用只写上下文对/顶栏原文,gs.node 观察镜像写端保留在上方 node 段。
            _ctx_name = _phase_screen_context(phase, plane, round_num)
            if _ctx_name is not None:
                gs.observe_screen_context(
                    _ctx_name,
                    sig=_ChannelSig(family='obs', actor='cw_observation',
                                    screen=_ctx_name, mode='read'))
            gs.mark_frame_obs('view' if _spec is not None else 'full')
    except Exception as e:  # noqa: BLE001  记录层 best-effort,不毒化决策链
        log.warning('[cw!][gs-feed] GameState 观察流跳过: %s', e)
    # 回执 None 容缺:空表与 None 同判 = 离屏;shop_val=None 是设计态——spec 无 shop_cards 的阶段直置 None,
    # 或收起识别标志 miss = 店未开(「不在商店」≠「没牌」,三态权威承载在 gs.shop.value)
    # board 值域恒 dict(没有对局上下文 = 空表),or {} 是同口径防御。
    return GameStateReadReceipt(
        gold=gold_val, gold_readable=gold_readable,
        hp=hp_val, hp_readable=hp_readable, hp_trusted=hp_trusted,
        level=level, level_readable=level_readable,
        plane=plane, round_num=round_num, phase_readable=phase_readable,
        node_type=node_type, board=dict(board_val or {}),
        shop=list(shop_val or []),
        streak=streak_val, streak_on_screen=_prep_streak,
        shop_badges=(_shop_badges if _w('shop_cards') else None),
        shop_affordable=(_shop_affordable if _w('shop_cards') else None),
        deploy_count=_paddle_x, deploy_cap=deploy_cap,
        xp_progress=xp_progress, levelup_cost=level_up_cost,
        refresh_probs=refresh_probs_val, refresh_btn=refresh_btn)
def _phase_screen_context(phase: str | None, plane: int | None,
                          round_num: int | None,
                          ) -> str | None:
    """阶段键 → 画面上下域标识(映射单一源):prep_clean / None(全量路径)→ 干净备战帧(SCREEN_PREP_FRAME);
    prep_shop_open → 商店面板块(「货币战争-备战-开商店」);battle_or_transit → 战斗/结算段内相位 token(分支级标识,段内多物理屏无法细分建档名,边界申报见 kernel 常量注释);
    未注册阶段名(read_game_state fail-open 态)→ None = 不写(画面身份未知禁猜,与「禁拿兜底默认值当观察」同义);plane/round None 时不写(画面身份伴随读数缺位,身份不猜)。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import (
        BATTLE_WAIT_CONTEXT,
        SCREEN_PREP_FRAME,
    )
    if plane is None or round_num is None:
        return None
    if phase is None or phase == PHASE_PREP_CLEAN:
        return SCREEN_PREP_FRAME
    if phase == PHASE_PREP_SHOP_OPEN:
        from sr_od.application.currency_war.kernel.cw_obs_core import (
            SHOP_SCREEN_NAME,
        )
        return SHOP_SCREEN_NAME
    if phase == PHASE_BATTLE_OR_TRANSIT:
        return BATTLE_WAIT_CONTEXT
    return None   # fail-open 未知阶段:身份不猜不写


# ==================== 局终判定面 ====================
# 对局结束识别判定核心,判据复用现有建档判据、零新增画面建档:胜利/失败复用结算观察链判据
# (killed 显式败局 / 回大厅收尾的 plane==3 通关语义),主动停止复用 run_context 停止语义,异常终局 = 无收尾证据补写(标 abnormal)。


def runs_result_to_final_type(result: str) -> str | None:
    """现役 runs result 词表 → 局终类型并入映射:win/loss/stopped 同名直映;abandoned 及其余非完结值(含空串)= abnormal(非完结值域 = 异常终局家族,与档案装配器 _TERMINAL_RESULTS 的完结判定同界)。
    None 不出现——空串也归 abnormal,调用方无须判空。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import (
        FINAL_ABNORMAL,
        FINAL_LOSS,
        FINAL_STOPPED,
        FINAL_WIN,
    )
    if result == 'win':
        return FINAL_WIN
    if result == 'loss':
        return FINAL_LOSS
    if result == 'stopped':
        return FINAL_STOPPED
    return FINAL_ABNORMAL


@dataclass(frozen=True)
class MatchFinalDraft:
    """局终判定产出(段级;喂 :func:`kernel.cw_game_state.write_match_final`
    的判据半)。``ts`` = 判定基准行时间戳(回放对账用);``evidence`` = 命中的
    证据通道名(runs_summary/terminal_closure/no_close_evidence——本函数三
    通道;在线判定面 :func:`resolve_final_type` 不经本通道词表)。
    """

    final_type: str
    plane: int | None = None
    round_num: int | None = None
    hp: int | None = None
    ts: str = ''
    evidence: str = ''


def resolve_final_type(*, stop_requested: bool, saw_defeat: bool,
                       plane_reached: int | None,
                       rounds_played: bool = True) -> str | None:
    """在线局终判定面核心(回大厅收尾/收尾兜底共用;纯函数)。判定序 = 主动停止 > 失败 > 通关(与在产收尾语义同序):
    stop_requested(run_context 停止语义)→ 'stopped';saw_defeat(败局标志 = 结算观察链见过显式败局帧)→ 'loss';plane_reached == 3 精确值(假 win 守卫同口径:OCR 难度泄漏会读出 plane=8,禁 >=)且非败局 → 'win';
    rounds_played=False(未打过任何结算轮)→ None(开局失败形态,非终局,禁拼假终局行);其余(未停止、无败局、plane<3 的真实结束)→ 'abnormal'。
    消费契约:返回值直接作 write_match_final(final_type=…) 入参;None = 调用方跳过收尾。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import (
        FINAL_ABNORMAL,
        FINAL_LOSS,
        FINAL_STOPPED,
        FINAL_WIN,
    )
    if stop_requested:
        return FINAL_STOPPED
    if saw_defeat:
        return FINAL_LOSS
    if plane_reached == 3:
        return FINAL_WIN
    if not rounds_played:
        return None   # 开局失败形态:非终局(假局守卫同判)
    return FINAL_ABNORMAL


def _int_or_none(v: Any) -> int | None:
    """行值 → int(None/bool/畸形 = None,不猜)。"""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return int(v)


def detect_match_final(*, run_id: str,
                       runs_summary: dict | None = None,
                       outcome_rows: list[dict] | None = None,
                       journal_final: dict | None = None,
                       ) -> MatchFinalDraft | None:
    """段级局终判定(离线回放/判读读面形态;在线消费同判据经 resolve_final_type)。证据阶梯(先到先定,通道名记入 evidence):
    1. journal_final(新账局终行在档)→ None(本段已收尾,幂等跳过);2. runs_summary(现役收尾行,并入对象)→ result 经 runs_result_to_final_type 映射,plane/round/hp 取行值;
    3. terminal_closure 结算行(收尾行;match_result 值 = 收尾时点的对局级结果)→ 同映射;4. 无收尾证据(断流/进程死亡)→ abnormal(补写形态判据,启动扫描按本判定补写,note=recovered 暴露)。
    outcome_rows = 本段结算观察行(现役结算观察链产物,阶梯 3 的证据源)。纯读函数,零副作用。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import (
        FINAL_ABNORMAL,
    )
    if journal_final is not None:
        return None
    summary = runs_summary if isinstance(runs_summary, dict) else None
    if summary is not None:
        return MatchFinalDraft(
            final_type=runs_result_to_final_type(str(summary.get('result') or '')),
            plane=_int_or_none(summary.get('plane_reached')),
            round_num=_int_or_none(summary.get('rounds_survived')),
            hp=_int_or_none(summary.get('final_hp')),
            ts=str(summary.get('ts') or ''),
            evidence='runs_summary')
    for r in (outcome_rows or []):
        if str(r.get('source') or '') != 'terminal_closure':
            continue
        return MatchFinalDraft(
            final_type=runs_result_to_final_type(
                str(r.get('match_result') or '')),
            plane=_int_or_none(r.get('plane')),
            round_num=_int_or_none(r.get('round_num')),
            hp=None,
            ts=str(r.get('ts') or ''),
            evidence='terminal_closure')
    return MatchFinalDraft(final_type=FINAL_ABNORMAL, plane=None,
                           round_num=None, hp=None, ts='',
                           evidence='no_close_evidence')

