"""货币战争备战画面「认一遍」的读法:从一张截图读出全部读数,交给底层函数去上报。
底层函数 = ``operations/cw_screen/cw_screen_prep_observer.py::observe_prep_screen``,bot 的画面 op 和 MCP 的画面观察器都调它。
本模块只管认,不写对局状态——唯一例外 ``read_game_state``:「认数字 + 上报」一体,原样调用。
线程规矩:文字识别只在主线程调(缓存没有锁);进工作线程的只有纯计算函数,不能留证、停机、读帧来源标记。
认前排 → 算后排格数 → 认后排有先后(后排格数要带前排「多一格」信号,一帧只算一次、三处共用)。
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable, Container
from dataclasses import asdict, dataclass, field, replace
from functools import partial
from typing import TYPE_CHECKING, Any

from cv2.typing import MatLike

from one_dragon.base.geometry.rectangle import Rect
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.data.cw_equipment_wear_rules_data import wear_check
from sr_od.application.currency_war.kernel.cw_bond_equips import _recount_board
from sr_od.application.currency_war.kernel.cw_game_state import (
    DEPLOYED_FRONT_CAPACITY_DEFAULT,
    BenchView,
    Unit,
    gs_of_ctx,
    team_size_of_units,
    unit_is_unknown,
    unknown_unit,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    SCREEN_NAME,
    SHOP_SCREEN_NAME,
    _area_rect,
    candidates_over_deploy_count,
    false_candidates_by_count,
    gold_info_overlay_open,
    prep_frame_block_reason,
)
from sr_od.application.currency_war.kernel.cw_reconcile import is_merge_effect_window
from sr_od.application.currency_war.knowledge.cw_aura_facts import (
    aura_team_size_cost,
)
from sr_od.application.currency_war.obs.currency_war_cv import slot_occupied
from sr_od.application.currency_war.obs.cw_aura_cursor import read_front_aura_slot
from sr_od.application.currency_war.obs.cw_back_layout import (
    front_summon_extra,
    resolve_back_slots,
)
from sr_od.application.currency_war.obs.cw_chimera_banner_obs import (
    merge_chimera_garden,
    read_chimera_banner_cv,
    read_chimera_energy_text,
)
from sr_od.application.currency_war.obs.cw_convert_marker import (
    ConvertMarkerReading,
    read_convert_marker,
)
from sr_od.application.currency_war.obs.cw_equipment import (
    EQUIP_UNKNOWN,
    EquipCell,
    EquipHit,
    EquippedLog,
    _hits,
    ensure_equip_sift_templates,
    ensure_equip_tm_templates,
    ensure_tool_band_templates,
    ensure_worn_hack_templates,
    is_advanced_equip,
    read_equip_cells_cached,
    write_equipped_logs,
)
from sr_od.application.currency_war.obs.cw_identity_obs import (
    _bench_item_kind_by_slot,
    _ctx_slots,
    _level_trusted,
    active_bench_capacity,
    after_bench_row_read,
    after_deployed_row_read,
    all_empty_bench_view,
    bench_unknown_candidates,
    confirm_unknown_slots,
    confirmed_unknown_slots,
    ensure_portrait_templates,
    find_giftbox_sight,
    identify_back_row,
    identify_bench_row,
    identify_front_row,
    identify_slots,
    plan_unknown_recheck,
    read_armory_boxes,
    read_ore_sights,
    read_row_corner_equips,
    read_row_equipped,
    reread_frame_after_wait,
    settle_unknown_slots,
    unknown_evidence_due,
)
from sr_od.application.currency_war.obs.cw_left_panels_obs import (
    read_elation_banner,
    read_moon_game,
    read_rail_shop,
)
from sr_od.application.currency_war.obs.cw_observation import (
    PHASE_PREP_SHOP_OPEN,
    read_game_state,
    read_level,
    read_node_sequence,
    read_phase_round,
    start_gold_probe,
)
from sr_od.application.currency_war.obs.cw_slot_schema import (
    indexed_item,
    indexed_point_item,
)
from sr_od.application.currency_war.obs.cw_synthesis_overlay_obs import (
    CANCEL_TEMPLATE_ID,
    MISC_TMPL_DIR,
    OK_TEMPLATE_ID,
    STATE_ABSENT,
    STATE_PRESENT,
    read_synthesis_overlay,
)
from sr_od.context.frame_source import frame_is_live
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )
    from sr_od.application.currency_war.obs.cw_observation import (
        GameStateReadReceipt,
    )
    from sr_od.context.sr_context import SrContext

FindArea = Callable[[MatLike, str, str], bool]
"""按画面档找区域的判定 ``(screen, screen_name, area_name) -> 是否找到``。"""

IsScreen = Callable[[MatLike, str], bool]
"""「这帧是不是某个画面」的判定 ``(screen, screen_name) -> 是不是``:画面 op 传它自己的
``CwOperation.at_screen``(框架认画面,该画面档识别标志全中;模拟后端的改道保留在那边),
不经 op 实例的调用方传按框架 ``is_target_screen`` 直判的函数。轻段(:func:`read_prep_frame_light`)
的「商店开没开 / 哪个事件浮层在场」只用它;:data:`FindArea` 只给重段找横幅这类非画面身份的区域。"""

#: 认一遍的并行开不开。关掉 = 主线程那一路先做、其余几路顺着做,读数应当和并行完全相同(对拍用)。
PREP_READ_PARALLEL: bool = True


# ===== 轻段 =====

@dataclass(frozen=True)
class PrepFrameLight:
    """轻段读数。调用方不要的几项留空(None),由 :func:`read_prep_frame` 在并行段补读,留空 = 还没读。
    ores_raw: 奖励面板的晶矿 ``[(颜色, 中心点, 半径)]``;shop_open: 商店开着吗;event_overlay: 在场的事件浮层(浮层注册表里的 bail 标签),没有 → None。
    front_occupied: 前排哪几格有人;槽号 = 画面建档「前排-N」的 N(1 基,画面物理槽位)。
    back_occupied: 后排哪几格有人;槽号 = 当帧后排档位前缀(「后排」/「后排7槽」…)里的物理槽号(1 基)。
    认一遍里这一帧的后排格数没认出来时 back_occupied 是 None(没算);只做轻段时按 6 格的「后排」算。
    取值时机都是本帧现读。
    """

    ores_raw: list | None = None
    shop_open: bool = False
    event_overlay: str | None = None
    front_occupied: frozenset[int] | None = None
    back_occupied: frozenset[int] | None = None


def _row_occupied(ctx: SrContext, screen: MatLike, prefix: str) -> frozenset[int]:
    """一排里哪几格有人(看像素)→ 槽号集合(槽号口径同 :class:`PrepFrameLight`)。纯计算。"""
    from sr_od.application.currency_war.prep_actions import row_area_centers
    return frozenset(i + 1 for i, p in enumerate(row_area_centers(ctx, prefix))
                     if slot_occupied(screen, int(p.x), int(p.y)))


def read_prep_frame_light(ctx: SrContext, screen: MatLike, *,
                          marks: bool = True, is_screen: IsScreen) -> PrepFrameLight:
    """轻段读数:商店开没开、事件浮层;``marks`` 为真时连晶矿和前后排占用一起读。
    商店开没开 = 框架认不认得出「货币战争-备战-开商店」画面。:param marks: 只做轻段的调用方传真;做重段的传假,这三样留给 :func:`read_prep_frame` 的并行段去读,主线程不花这段时间。
    :param is_screen: 「这帧是不是某个画面」的判定,见 :data:`IsScreen`。
    """
    from sr_od.application.currency_war.kernel.cw_overlay_registry import (
        derive_decision,
    )
    shop_open = is_screen(screen, SHOP_SCREEN_NAME)
    # 事件浮层:全屏顶层弹窗,在场时 deploy/equip 全被挡;识别标志互斥,先命中哪个即哪个在场,
    # 任一浮层在场的处理相同:立刻交给外层循环处理。
    event_overlay: str | None = None
    for spec in derive_decision():
        if is_screen(screen, spec.screen_name):
            event_overlay = spec.bail_tag
            break
    if not marks:
        return PrepFrameLight(shop_open=shop_open, event_overlay=event_overlay)
    return PrepFrameLight(
        ores_raw=read_ore_sights(ctx, screen),
        shop_open=shop_open,
        event_overlay=event_overlay,
        front_occupied=_row_occupied(ctx, screen, '前排'),
        back_occupied=_row_occupied(ctx, screen, '后排'),
    )


# ===== 认一遍 =====

@dataclass(frozen=True)
class PrepFrameReading:
    """一帧备战画面认出来的全部读数(给底层函数上报、给 prep_extras_of 拼结果用)。
    除 light 和 read_receipt 外都带缺省值,缺省 = 这一项没读;商店开着时不认角色(front_hits/back_hits/bench_hits = 空表)、多项读数 → None。
    front_hits/back_hits: [(槽号, 角色)] 槽号 = 画面物理槽位 1 基;bench_hits 槽号 = 画面建档「备战栏-N」的 N(1 基)。
    owned_hits: [(名字, 格心坐标, 分数, 角标, 候选)] 按置信降序,模板库没有的装备名 = EQUIP_UNKNOWN;
    back_layout_slots = 本帧后排格数,后排角色、后排穿戴装备、写状态三处共用(没算出来 → None);merge_effect = 合成特效窗内(门命中,并且这一局里门连续命中的时长还没到上限;星级读数不可信)。
    """

    light: PrepFrameLight
    read_receipt: GameStateReadReceipt
    portraits_loaded: bool = False
    front_hits: list[tuple[int, Unit]] = field(default_factory=list)
    back_hits: list[tuple[int, Unit]] = field(default_factory=list)
    bench_hits: list[tuple[int, Unit]] = field(default_factory=list)
    bench_view: BenchView | None = None
    #: 备战席这一帧判了、逐格占用判断都是空时的全空视图(每格 empty,格数 = 活跃容量)。
    #: 没判、有占用、或在合成特效窗内是 None。只给 agent 的读数用;
    #: 写状态那一侧不看它(空读照旧沿用上一次的值)。
    bench_all_empty: BenchView | None = None
    back_layout_slots: int | None = None
    owned_hits: list[EquipHit] | None = None
    owned_cells: list[EquipCell] | None = None
    owned_equip_xy: dict | None = None
    #: 装备栏逐格伴随读数(对局状态 owned_equip_cells 的产物;名字认不出的格是空串,
    #: 与给 agent 的读数那一面 name='unknown' 不同,见 :func:`_owned_equip_cells_of`)。
    owned_equip_cells: list | None = None
    occupied_equips: dict | None = None
    #: 这一帧认出的卡片左上角件 ``{(排, 槽号): 件名}``;没读是 None(商店开着、装备模板未加载),
    #: 没认出的槽不在 dict 里(9 种骇客改件只认得 2 种,读数不完整,写端与消费端沿用现账)。
    corner_equips: dict | None = None
    node_slots: list | None = None
    substate: dict = field(default_factory=dict)
    bench_overflow: bool = False
    overflow_card: str = ''
    armory_boxes: list = field(default_factory=list)
    aura_slot: int | None = None
    synthesis_overlay_state: str | None = None
    synthesis_overlay_reading: dict | None = None
    merge_effect: bool = False
    giftbox: tuple = ()
    gold_reread: bool = False
    rail_shop: dict | None = None
    moon_game: dict | None = None
    elation_banner: dict | None = None
    chimera_garden: dict | None = None
    #: 白厄卡片上部「可转化」标记的单帧读数;None = 白厄不在上阵的前后排、商店开着、合成特效期间或卡片区域取不到。
    convert_marker: ConvertMarkerReading | None = None
    #: 判了未知格的前排 / 后排槽号集合。[索引定义] 槽号 = 排内 1 基物理槽号(前排 1..4、后排 1..当帧格数),
    #: 取值时机 = 本帧复核与人数证据之后的现读快照。这一排没判(商店开着、门挡着、后排格数没认出来)是 None,
    #: 和「判了、没有未知格」的空集合区分。规则出处 flow/guards.md「认不出的格子如实上报」。
    front_unknown: frozenset[int] | None = None
    back_unknown: frozenset[int] | None = None
    #: 过门的结果:None = 不挡;其余取值见 prep_frame_block_reason。
    prep_block: str | None = None
    #: 金币说明浮层是否开着(只影响备战席)。
    gold_overlay_open: bool = False
    #: 认出的规模合计加未知格数超过画面上阵人数(人数证据对不上):上阵两排本帧不采
    #: (疑遮挡假未知,清成空格会抹掉被遮的真身)。取值时机 = 本帧人数证据之后。
    deploy_over_count: bool = False
    #: 这一帧要留证的未知格。[索引定义] 元素 = (域, 槽号),域取 'bench' / 'front' / 'back',
    #: 槽号同上;取值时机 = 本帧确认门之后(留证间隔已到的格子)。
    unknown_evidence: tuple[tuple[str, int], ...] = ()
    #: 认出是角色、但没数到星(星级读数 None)的格子。给 agent 的读数里这些格子的 ``unit.star`` 是 None
    #: (bot 的 ``Unit.star`` 照旧记 1)。[索引定义] 格子号 = 排内从 1 数的物理格子号
    #: (前排 1..4、后排 1..当帧格数、备战席 1..9);取值时机 = 本帧复核之后。
    star_unread_front: frozenset[int] = frozenset()
    star_unread_back: frozenset[int] = frozenset()
    star_unread_bench: frozenset[int] = frozenset()


def _run_alongside(main_job: Callable[[], Any], jobs: tuple[Callable[[], Any], ...],
                   *, parallel: bool) -> tuple[Any, list[Any]]:
    """编排一段「同时做」的活:``main_job`` 在调用线程里做,``jobs`` 各开一个线程同时做,全部做完一起交回。
    ``parallel`` 为假 = 不开线程:``main_job`` 先做,``jobs`` 按传入顺序顺着做,读数和并行完全相同(对拍用)。
    ``main_job`` 抛了异常也要等工作线程做完再往外抛;工作线程的异常等全部收完后在调用线程重抛,调用线程自己也出了异常时,线程异常只记日志。
    """
    if not parallel:
        return main_job(), [job() for job in jobs]
    results: list[Any] = [None] * len(jobs)
    errors: list[BaseException | None] = [None] * len(jobs)

    def _wrap(i: int, fn: Callable[[], Any]) -> None:
        try:
            results[i] = fn()
        except BaseException as e:   # noqa: BLE001  先记下,等全部线程收完再在调用线程里处理
            errors[i] = e

    threads = [threading.Thread(target=_wrap, args=(i, fn), name=f'cw-prep-read-{i}', daemon=True)
               for i, fn in enumerate(jobs)]
    main_result: Any = None
    main_error: BaseException | None = None
    try:
        for t in threads:
            t.start()
        main_result = main_job()
    except BaseException as e:   # noqa: BLE001  记下,等线程收完再抛(启动线程失败也算)
        main_error = e
    finally:
        # 没启动成功的线程不能 join(会抛「线程还没启动」),只等启动了的。
        for t in threads:
            if t.ident is not None:
                t.join()
    if main_error is not None:
        for i, e in enumerate(errors):
            if e is not None:
                log.warning(f'[cw][read_prep_frame] 主线程已经报错,线程 {i} 的异常只记日志: {e!r}')
        raise main_error
    for e in errors:
        if e is not None:
            raise e
    return main_result, results


def read_owned_equips_cells(ctx: SrContext, frame: MatLike) -> list[EquipCell] | None:
    """右侧装备栏占用格读数 ``list[EquipCell]``(按填充序,每格带 1 基 ``slot`` 1..15);
    模板未加载或画面档缺「区域-道具装备」→ None(原因记警告日志)。"""
    sift = ensure_equip_sift_templates(ctx)
    if sift is None:
        log.warning('[cw][equip_dual_key] 装备观察域未就绪:'
                    '装备模板库未加载(owned 不采集)')
        return None
    # 网格是 cw_equipment 里的固定常量,不取自这个矩形;矩形在不在只当「建档在场」的前置检查。
    rect = _area_rect(ctx, '区域-道具装备', SCREEN_NAME)
    if rect is None:
        log.warning('[cw][equip_dual_key] 装备观察域未就绪:'
                    'screen_info 区域-道具装备 缺失(owned 不采集)')
        return None
    return read_equip_cells_cached(ctx, frame, sift, ensure_tool_band_templates(ctx))


def owned_names_of(hits: list[EquipHit]) -> list[str]:
    """装备栏读数里认得出名字的装备名单(认不出名字的 ``EQUIP_UNKNOWN`` 不算:它没有名字,进不了对局状态)。"""
    return [n for n, _p, _s, _b, _m in hits if n != EQUIP_UNKNOWN]


def _owned_dual_key_of(hits: list[EquipHit]) -> tuple[list[str], dict]:
    """装备栏读数 → ``(名单, 坐标伴随域)``。条目序 = 识别命中序,只在这里派生一次。
    名单和坐标不带角标和「只能给谁装备」:这两样只给 agent 看(``prep_extras_of``),不进对局状态。
    """
    names = owned_names_of(hits)
    xy: dict = {}
    for n, (cx, cy), _s, _b, _m in hits:
        if n != EQUIP_UNKNOWN:
            xy.setdefault(n, []).append((int(cx), int(cy)))
    return names, xy


def _owned_equip_cells_of(cells: list[EquipCell] | None) -> list[dict] | None:
    """装备栏逐格读数 → 对局状态 ``owned_equip_cells`` 的产物 | None。备战观察(:func:`read_prep_frame`)和
    直调刷新(:func:`read_owned_equips_keys`)都调它,两面只差这一处:名字是 ``EQUIP_UNKNOWN`` 的格
    (有东西认不出)在对局状态这一份里换成空串,给 agent 的读数那一面原样是 ``'unknown'``;
    坐标 = 名义格心(``grid_cx`` / ``grid_cy``,动作落点用),不是给 agent 的模板峰心 ``cx`` / ``cy``。
    按槽位号升序;空槽不写;``None`` = 识别域未就绪,空列表 = 读到了、装备栏全空。
    """
    if cells is None:
        return None
    occupied = sorted((c for c in cells if c.name is not None), key=lambda c: c.slot)
    return [indexed_point_item(
        c.slot if c.slot >= 1 else idx,
        cx=c.grid_cx, cy=c.grid_cy,
        name='' if c.name == EQUIP_UNKNOWN else c.name,
    ) for idx, c in enumerate(occupied, 1)]


def read_owned_equips_keys(ctx: SrContext,
                           frame: MatLike) -> tuple[list[str], dict, list[dict]] | None:
    """装备栏 owned 三键 → ``(名单, 坐标伴随域, 逐格伴随读数)`` | None,同一次读派生。
    备战画面的观察走 :func:`read_prep_frame`,三键从它记下的原始读数(``owned_hits`` / ``owned_cells``)派生。
    ``None`` = 识别域未就绪(装备模板库未加载 / screen_info 缺「区域-道具装备」,原因记警告日志)。
    消费方按 None 走「不写保现值」守卫(宁缺勿造)。
    """
    cells = read_owned_equips_cells(ctx, frame)
    if cells is None:
        return None
    names, xy = _owned_dual_key_of(_hits(cells))
    return names, xy, _owned_equip_cells_of(cells)


def _read_synthesis_overlay(ctx: SrContext, frame: MatLike, equip_grays: dict | None,
                            shop_open: bool,
                            ) -> tuple[str | None, dict | None, str | None]:
    """合成确认浮层 → ``(状态, 读数, 识别函数交回的状态)``:状态是在场 ``'present'``(带读数)/ 不在场 ``'none'``(常量 ``cw_synthesis_overlay_obs.STATE_PRESENT`` / ``STATE_ABSENT``)/ None 本帧给不出。
    给不出的两种情况:商店开着(右侧装备栏被面板挡着,不读);读不准——按钮模板或搜索矩形取不到(识别函数这时会抛异常),或者按钮候选配不成对、有歧义。
    给不出时不当成「不在场」:调用方看到 None 就知道这个读数没有。
    第三项 = 识别函数原样交回的四态之一(有歧义、配不成对也原样留着,给过门用:那两种也算浮层在场),没读是 None。
    """
    if shop_open or equip_grays is None:
        return None, None, None
    try:
        overlay = read_synthesis_overlay(
            frame,
            ctx.template_loader.get_template(MISC_TMPL_DIR, OK_TEMPLATE_ID),
            ctx.template_loader.get_template(MISC_TMPL_DIR, CANCEL_TEMPLATE_ID),
            _area_rect(ctx, '区域-道具装备'),
            equip_grays)
    except Exception as e:   # noqa: BLE001  入参缺失按「给不出」处理,观察链不断
        log.warning(f'[cw] 合成确认浮层读不了,本帧不给这个读数: {e!r}')
        return None, None, None
    if overlay.state == STATE_PRESENT:
        return STATE_PRESENT, overlay.reading, overlay.state
    if overlay.state == STATE_ABSENT:
        return STATE_ABSENT, None, overlay.state
    log.warning(f'[cw] 合成确认浮层读不准,本帧不给这个读数: {overlay.candidates_detail()}')
    return None, None, overlay.state


def _read_overflow_card(ctx: SrContext, frame: MatLike, bench_overflow: bool) -> str:
    """「备战席已满」横幅在场时,认溢出位那个角色是谁;横幅不在场、认不出 → ``''``。"""
    if not bench_overflow:
        return ''
    rect = _area_rect(ctx, '区域-溢出角色', SCREEN_NAME)
    templates = ensure_portrait_templates(ctx)
    if rect is None or templates is None:
        return ''
    chars = identify_slots(frame, templates, [(1, rect)], '')
    # 识别函数交回的是「(槽号, 角色)」对,角色在第二项。
    return (chars[0][1].char_id or '') if chars else ''


def _bench_occ_n(view: BenchView | None) -> int:
    """日志计数:备战席视图占用槽数(占用条目数)。"""
    if view is None:
        return 0
    return sum(1 for s in view.slots if s.kind != 'empty')


def _rows_n(front: list, back: list) -> int:
    """日志计数:上场位两排合计条目数。"""
    return len(front or []) + len(back or [])


# ===== 认一遍的几组读法 =====

@dataclass
class UnitRows:
    """认角色的结果。
    bench_hits: 备战席的命中 ``[(槽号, 角色)]``,槽号 = 画面建档「备战栏-N」的 N(1 基,画面物理槽位)。
    front_hits: 前排的命中,槽号 = 画面建档「前排-N」的 N(1 基)。back_hits: 后排的命中,槽号 = 后排档位前缀里的物理槽号(1 基)。
    back_slots: 后排格数解析时顺带的槽位表 ``[(槽号, 矩形)]``,没解析 → None。
    前排不在这段里认:认完前排才能算后排格数,所以前排由调用方在主线程认好传进来。
    """

    bench_hits: list = field(default_factory=list)
    front_hits: list = field(default_factory=list)
    back_hits: list = field(default_factory=list)
    back_slots: list | None = None


def identify_unit_rows(ctx: SrContext, frame: MatLike, templates: Any, layout: dict,
                       session: StrategySession | None, *,
                       read_deployed: bool = True,
                       front_hits: list | None = None,
                       star_unread_bench: set[int] | None = None,
                       star_unread_back: set[int] | None = None) -> UnitRows:
    """认角色:备战席 → 后排,纯计算,两步在同一个线程里顺着做。前排不在这里认:认完前排才能算后排格数,前排由调用方在主线程认好、经 ``front_hits`` 传进来,原样放进结果。
    头像模板没加载 → 全空。
    ``read_deployed`` 为假(商店开着:棋盘缩小挪位,备战档的前排、后排槽位区域对不上卡片,读出来的不可靠)时只认备战席,不认前排和后排。
    ``star_unread_bench`` / ``star_unread_back`` = 没数到星的格子号集合,原样转交对应排(口径见 :func:`cw_identity_obs.identify_slots`);None = 不记。
    """
    if templates is None:
        return UnitRows()
    bench_hits = identify_bench_row(ctx, frame, templates, session=session,
                                    star_unread=star_unread_bench)
    if not read_deployed:
        return UnitRows(bench_hits=bench_hits, front_hits=list(front_hits or []))
    back_hits, back_slots = identify_back_row(ctx, frame, templates, layout, session=session,
                                              star_unread=star_unread_back)
    return UnitRows(bench_hits=bench_hits, front_hits=list(front_hits or []), back_hits=back_hits,
                    back_slots=back_slots)


@dataclass
class FrameMarks:
    """找标记的结果。
    ores_raw: 奖励面板的晶矿 ``[(颜色, 中心点, 半径)]``;front_occupied / back_occupied: 前 / 后排哪几格有人,槽号口径同 :class:`PrepFrameLight`。
    back_occupied 为 None = 这一帧后排格数没认出来,没算后排占用。
    armory_boxes: 备战栏里的武装箱 ``[(槽号, 中心点, 箱型名)]``。
    """

    ores_raw: list | None = None
    front_occupied: frozenset[int] = frozenset()
    back_occupied: frozenset[int] | None = frozenset()
    armory_boxes: list = field(default_factory=list)


def read_frame_marks(ctx: SrContext, frame: MatLike, light: PrepFrameLight, *,
                     back_prefix: str = '后排') -> FrameMarks:
    """找标记:晶矿、前后排占用、备战栏里的武装箱;轻段已经读过的晶矿和占用不再读。纯计算。
    商店开着时不读晶矿和前后排占用(奖励区被商店牌行盖住、棋盘缩小挪位使占用判定点落空),返回空,只认备战栏武装箱。
    后排占用按 ``back_prefix`` 这套槽位表算(当帧的后排档位前缀,同认后排角色用的那一套);
    传空串 = 这一帧后排格数没认出来,不算后排占用。
    """
    if light.shop_open:
        return FrameMarks(
            ores_raw=light.ores_raw if light.ores_raw is not None else [],
            front_occupied=light.front_occupied if light.front_occupied is not None else frozenset(),
            back_occupied=light.back_occupied if light.back_occupied is not None else frozenset(),
            armory_boxes=read_armory_boxes(ctx, frame))
    return FrameMarks(
        ores_raw=(light.ores_raw if light.ores_raw is not None
                  else read_ore_sights(ctx, frame)),
        front_occupied=(light.front_occupied if light.front_occupied is not None
                        else _row_occupied(ctx, frame, '前排')),
        back_occupied=(light.back_occupied if light.back_occupied is not None
                       else (_row_occupied(ctx, frame, back_prefix) if back_prefix else None)),
        armory_boxes=read_armory_boxes(ctx, frame))


def read_worn_row(ctx: SrContext, frame: MatLike, equip_grays: Any, row: str, prefix: str,
                  n: int | None, logs: list[EquippedLog],
                  hack_grays: dict | None = None) -> tuple[dict, dict]:
    """认一排角色穿戴的装备 → ``(卡下装备, 左上角件)``:``({(排, 槽号): [件名]}, {(排, 槽号): 件名})``。纯计算。
    两份各管各的位置:卡下装备 = 卡片下面装备位里的装备;左上角件 = 卡片左上角认出的骇客改件
    (不占下面的装备位,不混进名单;没认出的槽不在 dict 里——只认得 2 种,消费端按「读了但没认出」沿用现账)。
    :param row: ``'front'`` / ``'back'``,只用来拼结果的键。
    :param prefix: 这一排槽位在画面建档里的前缀(如 ``'前排'``、``'后排7槽'``)。:param n: 这一排的格数;前缀或格数为空 = 这一排不采集,两份都返回空。
    :param logs: 认到的关注日志和证据图原料攒在这里,由调用方回到主线程按攒的顺序写。
    :param hack_grays: 穿着状态的骇客改件模板 ``{装备名: 灰度图}``(None = 不认左上角,第二份恒空),原样传给 ``read_row_corner_equips``。
    """
    occupied: dict = {}
    corners: dict = {}
    if not prefix or not n:
        return occupied, corners
    for slot, names in read_row_equipped(ctx, frame, equip_grays, prefix, n,
                                         deferred_logs=logs).items():
        occupied[(row, int(slot))] = list(names)
    for slot, name in read_row_corner_equips(ctx, frame, hack_grays, prefix, n).items():
        corners[(row, int(slot))] = name
    return occupied, corners


@dataclass
class IconSignals:
    """只认图标和图案的几处读数(不读文字)。每一项读不到时的取值见各自读法函数的说明。"""

    owned_hits: list | None = None
    owned_cells: list[EquipCell] | None = None
    aura_slot: int | None = None
    synthesis_overlay_state: str | None = None
    synthesis_overlay_reading: dict | None = None
    #: 识别函数原样交回的浮层状态(四态之一),给过门用——门拿着它就不必在主线程再识别一遍;没读是 None。
    synthesis_overlay_raw: str | None = None
    elation_banner: dict | None = None
    chimera_garden_cv: dict | None = None


def read_icon_signals(ctx: SrContext, frame: MatLike, equip_grays: Any,
                      shop_open: bool) -> IconSignals:
    """认图标和图案的几处读数:合成确认浮层、右侧装备栏、主角光环光标、欢愉横幅、奇兽花园横幅(纯 CV 半)。纯计算。
    商店开着时,右侧装备栏、合成确认浮层、主角光环光标和奇兽花园横幅均被商店面板遮挡,不读(返回 None)。
    合成确认浮层所需的装备栏灰度模板未加载时也返回 None。
    """
    synthesis_state, synthesis_reading, synthesis_raw = _read_synthesis_overlay(
        ctx, frame, equip_grays, shop_open)
    owned_cells = None if shop_open else read_owned_equips_cells(ctx, frame)
    return IconSignals(
        owned_hits=None if owned_cells is None else _hits(owned_cells),
        owned_cells=owned_cells,
        aura_slot=None if shop_open else read_front_aura_slot(ctx, frame),
        synthesis_overlay_state=synthesis_state,
        synthesis_overlay_reading=synthesis_reading,
        synthesis_overlay_raw=synthesis_raw,
        elation_banner=read_elation_banner(ctx, frame),
        chimera_garden_cv=None if shop_open else read_chimera_banner_cv(ctx, frame))


@dataclass
class TextSignals:
    """要读文字的几处读数。"""

    node_slots: list | None = None
    giftbox: tuple = ()
    rail_shop: dict | None = None
    moon_game: dict | None = None


def read_text_signals(ctx: SrContext, frame: MatLike,
                      session: StrategySession | None, *,
                      shop_open: bool = False) -> TextSignals:
    """读文字的几处读数:节点行(当前节点的名字)、惊喜盒(角标上的数字)、开拓商店横幅、幻月游戏面板。要读文字,只能在主线程调。
    商店开着时顶部节点行被商店面板挡住,不读(返回 None)。
    惊喜盒只在对局里认;检测出错按「这一帧没有」处理,观察链不断。
    """
    giftbox: tuple = ()
    if session is not None:
        try:
            giftbox = find_giftbox_sight(ctx, frame)
        except Exception as gb_err:   # noqa: BLE001  检测异常 = 本帧无样本,观察链不中断
            log.debug(f'[cw][obs] giftbox 检测异常 → 本帧不上报(零写;{gb_err!r})')
    return TextSignals(
        node_slots=None if shop_open else read_node_sequence(ctx, frame),
        giftbox=giftbox,
        rail_shop=read_rail_shop(ctx, frame),
        moon_game=read_moon_game(ctx, frame))


# ===== 未知格:过门、候选格、双帧确认门、人数证据 =====

#: 确认门给一格的结论:('unit', 认出的角色) / ('empty', None) / ('unknown', None),同 confirm_unknown_slots 的返回值。
SlotVerdict = tuple[str, Unit | None]


@dataclass(frozen=True)
class UnknownSlotReading:
    """认一遍里判未知格那一段的结果(见 :func:`read_unknown_slots`)。
    front_unknown / back_unknown: [索引定义] 排内 1 基物理槽号(前排 1..4、后排 1..当帧格数),取值时机 = 本帧复核与
    人数证据之后;这一排没判(商店开着、门挡着、头像模板没加载、后排格数没认出来)是 None,
    和「判了、没有未知格」的空集合区分。
    """

    prep_block: str | None = None
    gold_overlay_open: bool = False
    #: 认出的规模合计加未知格数超过画面上阵人数(人数证据对不上):上阵两排本帧不采。
    deploy_over_count: bool = False
    #: 物品模板精确档认出的格子,复核时第二帧认出的是物品的格子并了进来(None = 这一段没算,交给 after_bench_row_read 自己算)。
    item_by_slot: dict[int, tuple[str, str]] | None = None
    bench_confirmed: dict[int, SlotVerdict] = field(default_factory=dict)
    front_unknown: frozenset[int] | None = None
    back_unknown: frozenset[int] | None = None
    #: 确认门在第二帧认出的角色,并进第一帧的命中列表。
    front_hits2: tuple[tuple[int, Unit], ...] = ()
    back_hits2: tuple[tuple[int, Unit], ...] = ()
    #: 这一帧要留证的未知格。[索引定义] 元素 = (域, 槽号),域取 'bench' / 'front' / 'back',槽号 = 域内 1 基物理槽号
    #: (备战席 1..容量);取值时机 = 本帧确认门之后(留证间隔已到的格子)。
    evidence: tuple[tuple[str, int], ...] = ()
    #: 复核那一帧认出是角色、但没数到星的格子。[索引定义] 槽号同 front_unknown / back_unknown / bench_confirmed
    #: (排内 1 基物理槽号:前排 1..4、后排 1..当帧格数、备战席 1..容量);取值时机 = 复核那一帧认完。
    #: 没复核(历史图、无待复核格子)= 空集合。
    star_unread_front2: frozenset[int] = frozenset()
    star_unread_back2: frozenset[int] = frozenset()
    star_unread_bench2: frozenset[int] = frozenset()


def _occupied(screen: MatLike, rect: Rect) -> bool:
    """这一格的占用判断:看格子中心那一小块像素乱不乱(全项目只有 slot_occupied 一个函数做这件事)。"""
    return slot_occupied(screen, rect.x1 + (rect.x2 - rect.x1) // 2,
                         rect.y1 + (rect.y2 - rect.y1) // 2)


def _row_candidates(frame: MatLike, slots: list[tuple[int, Rect]],
                    hits: list) -> tuple[frozenset[int], frozenset[int]]:
    """一排逐格看占用判断 → (候选格, 读成空的格子)。候选格 = 占用判断说有人、又不在命中里的格子。
    [索引定义] 格号 = ``slots`` 里的槽号(排内 1 基物理槽号);取值时机 = 本帧首读。"""
    named = {int(s) for s, _u in (hits or [])}
    cand: set[int] = set()
    empty: set[int] = set()
    for s, rect in slots:
        if _occupied(frame, rect):
            if s not in named:
                cand.add(s)
        else:
            empty.add(s)
    return frozenset(cand), frozenset(empty)


def _unknown_of(candidates: frozenset[int],
                verdicts: dict[int, SlotVerdict]) -> frozenset[int]:
    """这一域最后记成未知格的格子:确认门判成未知的,和没复核的候选格(不在确认门结果里的)。"""
    return frozenset(s for s in candidates | set(verdicts)
                     if verdicts.get(s, ('unknown', None))[0] == 'unknown')


def read_unknown_slots(
    ctx: SrContext, frame: MatLike, *, session: StrategySession | None, templates: Any,
    shop_open: bool, layout: dict, bench_hits: list, front_hits: list, back_hits: list,
    back_slots: list | None, overlay_state: str | None, merge_effect: bool,
    deploy_count: int | None, aura_slot: int | None,
) -> UnknownSlotReading:
    """判未知格:认一遍里并行段之后的那一段,只在主线程跑(规则出处 flow/guards.md「认不出的格子如实上报」)。
    顺序:过门 → 各域候选格(只算没被挡的域) → 查表定要复核的格子 → 只截一次第二帧 → 各域过确认门 → 人数证据 →
    算这一帧要留证的格子。只算不写盘,留证由 observe_prep_screen 做。
    合成特效窗内和历史图都只出读数(不查表、不复核、不留证),候选格直接是未知格。
    人数证据两问:认出的规模合计恰等于画面上阵人数 → 候选格全是被浮层骗的,清成空格;认出加候选的人数
    超过画面上阵人数 → 读数当不了真(疑遮挡假未知),``deploy_over_count`` 置位,上阵两排本帧由写端整帧
    不采(不清候选,清成空格会抹掉被遮的真身);画面人数读不到两问都不启用。
    :param overlay_state: 并行段已经读到的合成确认浮层状态(``IconSignals.synthesis_overlay_raw``);门拿着它就不自己识别。
    :param deploy_count: 画面上的上阵规模 X(人数证据用);aura_slot: 这一帧读到的光环光标,没读到传 None。
    """
    try:
        prep_block = prep_frame_block_reason(ctx, frame, overlay_state=overlay_state)
    except Exception as e:   # noqa: BLE001  门的读数取不到就不挡:挡住写入会让备战席一直停在上一次的值上
        log.warning(f'[cw][read_prep_frame] 过门的读数抛异常,这一帧不挡: {e!r}')
        prep_block = None
    gold_overlay_open = gold_info_overlay_open(ctx, frame)
    planned: dict[str, tuple[frozenset[int], frozenset[int]]] = {}   # 域 → (候选格, 读成空的格子)
    bench_rects: dict[int, Rect] = {}
    front_slots: list[tuple[int, Rect]] = []
    item_by_slot: dict[int, tuple[str, str]] | None = None
    if templates is not None and prep_block is None and not gold_overlay_open:
        capacity = active_bench_capacity(ctx, session)
        item_by_slot = _bench_item_kind_by_slot(ctx, frame)
        bench_rects = dict(_ctx_slots(ctx, '备战栏', 9))
        candidates = bench_unknown_candidates(ctx, frame, bench_hits, capacity=capacity,
                                              item_by_slot=item_by_slot)
        # 确认过是未知格的格子这一帧读成空,要复核一次,确认它真的走了
        now_empty = frozenset(s for s in confirmed_unknown_slots(session, 'bench') - candidates
                              if s <= capacity and s in bench_rects
                              and not _occupied(frame, bench_rects[s]))
        planned['bench'] = (candidates, now_empty)
    if templates is not None and not shop_open and prep_block is None:
        front_slots = _ctx_slots(ctx, '前排', 4)
        planned['front'] = _row_candidates(frame, front_slots, front_hits)
        if back_slots and layout.get('prefix'):
            planned['back'] = _row_candidates(frame, back_slots, back_hits)

    confirmed: dict[str, dict[int, SlotVerdict]] = {}
    second_frame_items: dict[int, tuple[str, str]] = {}   # 键 = 备战栏物理槽号(1 基)
    #: 复核那一帧没数到星的格子(按域);结论是「角色」的才留,历史图没复核 = 空。
    star_unread2: dict[str, frozenset[int]] = {}
    # 合成特效窗内只出读数(同历史图):不查表、不复核、不留证
    live = frame_is_live() and not merge_effect
    if live:
        to_recheck = {domain: plan_unknown_recheck(session, domain, cand, empty)
                      for domain, (cand, empty) in planned.items()}
        frame2 = reread_frame_after_wait(ctx) if any(to_recheck.values()) else None

        def second_read(domain: str, requested: frozenset[int],
                        second: MatLike) -> dict[int, SlotVerdict]:
            """第二帧上要复核格子的结论:认出 → unit;占用判断说空 → empty;否则 unknown。整排重认,认法同首读。
            备战席连物品精确档一起重跑:认出是物品的格子算认出了,结论给 empty(只取「不是未知格」),物品记进 second_frame_items。
            没数到星的格子顺手记进本域的 star_unread2(星级以复核那一帧为准)。"""
            items_now: dict[int, tuple[str, str]] = {}
            star2: set[int] = set()
            if domain == 'front':
                slots, hits2 = front_slots, identify_front_row(ctx, second, templates, session=session,
                                                               star_unread=star2)
            elif domain == 'back':
                slots, hits2 = (back_slots, identify_back_row(ctx, second, templates, layout, session=session,
                                                              star_unread=star2)[0])
            else:
                slots, hits2 = (list(bench_rects.items()),
                                identify_bench_row(ctx, second, templates, session=session,
                                                   star_unread=star2))
                items_now = {s: hit for s, hit in _bench_item_kind_by_slot(ctx, second).items()
                             if s in requested}
                second_frame_items.update(items_now)
            rects, by_slot = dict(slots), dict(hits2)
            verdicts: dict[int, SlotVerdict] = {
                s: (('unit', by_slot[s]) if s in by_slot
                    else ('empty', None) if s in items_now or not _occupied(second, rects[s])
                    else ('unknown', None))
                for s in requested}
            star_unread2[domain] = frozenset(
                s for s, (verdict, _u) in verdicts.items() if verdict == 'unit' and s in star2)
            return verdicts

        for domain, (cand, _empty) in planned.items():
            slots_to_recheck = to_recheck[domain]
            if not slots_to_recheck:
                confirmed[domain] = {}
                continue
            verdicts = confirm_unknown_slots(
                slots_to_recheck & cand, slots_to_recheck - cand,
                partial(second_read, domain, slots_to_recheck), frame2)
            settle_unknown_slots(session, domain, verdicts)
            confirmed[domain] = verdicts
            gone = sorted(s for s, (verdict, _u) in verdicts.items() if verdict != 'unknown')
            if gone:
                log.info(f'[cw][read_prep_frame] 候选格复核后消失(动画或浮层): {domain} {gone}')
    # 第二帧认出是物品的备战席格子并进第一帧的物品命中,拼视图时这一格就是那件物品
    item_by_slot = None if item_by_slot is None else {**item_by_slot, **second_frame_items}

    def units2(domain: str) -> dict[int, Unit]:
        return {s: u for s, (verdict, u) in confirmed.get(domain, {}).items()
                if verdict == 'unit' and u is not None}

    def final_unknown(domain: str) -> frozenset[int] | None:
        return (_unknown_of(planned[domain][0], confirmed.get(domain, {}))
                if domain in planned else None)

    front_unknown = final_unknown('front')
    back_unknown = final_unknown('back')
    bench_unknown = final_unknown('bench') or frozenset()
    over_count = False
    if front_unknown is not None and back_unknown is not None:
        candidate_count = len(front_unknown) + len(back_unknown)
        front_by = {int(s): u for s, u in front_hits} | units2('front')
        back_by = {int(s): u for s, u in back_hits} | units2('back')
        # 规模合计要和画面人数同口径:前排 4 格在前、后排接在后面,只放认出的角色(未知格占的位置正是两边的差)
        units = ([front_by.get(s) for s in range(1, DEPLOYED_FRONT_CAPACITY_DEFAULT + 1)]
                 + [back_by.get(int(s)) for s, _r in back_slots or []])
        gs = gs_of_ctx(ctx, session)
        recognized_size = team_size_of_units(
            units, aura_team_size_cost(gs.chosen_aura.value),
            aura_slot if aura_slot is not None else gs.aura_slot.value)
        if false_candidates_by_count(recognized_size, candidate_count, deploy_count):
            from sr_od.application.currency_war.kernel.cw_observe import obs_conflict
            obs_conflict('unknown_slot_overlay', candidate_count, deploy_count, frame,
                         verdict=f'占用判断被浮层骗:{candidate_count} 格候选,画面上阵规模已满',
                         source='read_prep_frame')
            front_unknown, back_unknown = frozenset(), frozenset()
        elif candidates_over_deploy_count(recognized_size, candidate_count,
                                          deploy_count):
            # 候选比留给未知的位置多 = 读数当不了真:不清候选(清成空格会抹掉被遮的真身),
            # 上阵两排整帧不采,写端按被挡帧处理
            from sr_od.application.currency_war.kernel.cw_observe import obs_conflict
            obs_conflict('unknown_slot_over_count',
                         f'{recognized_size}+{candidate_count}', deploy_count, frame,
                         verdict=(f'认出+候选的人数超过画面上阵人数:'
                                  f'{recognized_size}+{candidate_count}>{deploy_count},'
                                  f'上阵两排本帧不采(疑遮挡假未知)'),
                         source='read_prep_frame')
            over_count = True
    evidence: list[tuple[str, int]] = []
    if live:
        for domain, unknown in (('bench', bench_unknown), ('front', front_unknown),
                                ('back', back_unknown)):
            if unknown:
                evidence += [(domain, s) for s in sorted(unknown_evidence_due(session, domain, unknown))]
    return UnknownSlotReading(
        prep_block=prep_block, gold_overlay_open=gold_overlay_open,
        deploy_over_count=over_count,
        item_by_slot=item_by_slot, bench_confirmed=confirmed.get('bench', {}),
        front_unknown=front_unknown, back_unknown=back_unknown,
        front_hits2=tuple(units2('front').items()), back_hits2=tuple(units2('back').items()),
        star_unread_front2=star_unread2.get('front', frozenset()),
        star_unread_back2=star_unread2.get('back', frozenset()),
        star_unread_bench2=star_unread2.get('bench', frozenset()),
        evidence=tuple(evidence))


def read_prep_frame(ctx: SrContext, frame: MatLike, *, session: StrategySession | None,
                    find_area: FindArea, light: PrepFrameLight,
                    reread_frame: Callable[[], MatLike] | None = None,
                    parallel: bool | None = None) -> PrepFrameReading:
    """认一遍:一张备战画面截图 → 这一帧的全部读数。全项目只有 ``observe_prep_screen`` 调它;编排与线程规矩见模块 docstring。
    商店开着时(``light.shop_open``)只认没被面板影响的部分:备战席、武装箱、左侧横幅,加开店阶段的数字类读数;前排、后排、穿戴装备、右侧装备栏、晶矿、占用、节点行、光环光标、奇兽花园横幅都不读(省掉的 extras 键见 :data:`_SHOP_OPEN_OMIT_KEYS`)。
    :param session: 有它认角色先比这一局见过的角色、比不中再对全库,后排格数的等级取状态里的。:param reread_frame: None = 金币读到 0 也不重读。:param parallel: 缺省跟 :data:`PREP_READ_PARALLEL`。
    """
    use_parallel = PREP_READ_PARALLEL if parallel is None else parallel
    shop_open = light.shop_open
    screen_name = SHOP_SCREEN_NAME if shop_open else SCREEN_NAME

    gold_probe = start_gold_probe(ctx, frame)
    # 商店关着时后排格数的公式要用等级:有对局上下文取状态里的等级,拿到的是上一帧的值
    # (状态等级由数字类读数更新,取值排在更新之前);没有对局上下文就读画面上的(位面和轮次先读,读不到按它们估)。
    # 不读的话公式算不出差值,后排靠像素实测;实测给不出数的帧按 6 格认,第 7 格以后的角色就丢了。
    layout_level: int | None = None
    layout: dict = {}
    front_hits: list = []
    # 没数到星的格子号(拼给 agent 的读数按它给 None;bot 的 Unit.star 照旧记 1)。线程:front 只在
    # 主线程碰(认前排、合并在并行段外);bench/back 只在认角色那一个工作线程里写,合并时线程已收完。
    star_unread_front: set[int] = set()
    star_unread_bench: set[int] = set()
    star_unread_back: set[int] = set()
    templates = ensure_portrait_templates(ctx)
    if not shop_open:
        layout_trusted: bool | None = _level_trusted(ctx)
        if session is None:
            layout_plane, layout_round = read_phase_round(ctx, frame)
            layout_level = read_level(ctx, frame, layout_plane, layout_round)
            layout_trusted = None
        # 头像模板没加载就不认前排(命中空表 → 「多一格」的角色信号按 0 算);后排格数照常算:
        # 它读团队规模上限和等级,不依赖头像模板。不算的话后排格数是空,后排穿戴装备跟着丢。
        if templates is not None:
            front_hits = identify_front_row(ctx, frame, templates, session=session,
                                            star_unread=star_unread_front)
        layout = resolve_back_slots(ctx, frame, level=layout_level, level_trusted=layout_trusted,
                                    extra_slots=front_summon_extra(front_hits))
    equip_grays = None if shop_open else ensure_equip_tm_templates(ctx)
    # 穿着状态的骇客改件模板(商店开着时不读:棋盘缩小挪位,卡片左上角的搜索矩形对不上)。
    hack_grays = None if shop_open else ensure_worn_hack_templates(ctx)
    # 两排的日志各攒各的,写的时候前排在前、后排在后,和先后无关。
    front_logs: list[EquippedLog] = []
    back_logs: list[EquippedLog] = []
    game_state_phase = PHASE_PREP_SHOP_OPEN if shop_open else None

    def _main() -> tuple[GameStateReadReceipt, bool, int | None, dict, TextSignals]:
        receipt = read_game_state(
            ctx, frame, phase=game_state_phase, screen_name=screen_name,
            gold_probe=gold_probe)
        gold_reread = False
        if receipt.gold == 0 and reread_frame is not None and shop_open:
            # 重读换进来的是 0.3 到 0.9 秒之后的另一帧,整份数字读数一并替换;只在商店开着时做
            # (关店时金币读数不可信,重读只是白付时间和识别)。
            for _ in range(3):
                time.sleep(0.3)
                try:
                    receipt2 = read_game_state(
                        ctx, reread_frame(), phase=PHASE_PREP_SHOP_OPEN,
                        screen_name=SHOP_SCREEN_NAME)
                except Exception:   # noqa: BLE001  离线调用方给的重截函数可能不可用:按重读不了处理
                    break
                if receipt2.gold > 0:
                    receipt = receipt2
                    gold_reread = True
                    break
        # 后排穿戴装备用的档和格数取自并行段之前算好的那一份(一帧只算一次,三处共用)。
        eq_n: int | None = layout.get('n') if layout else None
        worn_back: dict = {}
        corner_back: dict = {}
        if not shop_open and equip_grays is not None:
            worn_back, corner_back = read_worn_row(ctx, frame, equip_grays, 'back',
                                                   layout.get('prefix', ''),
                                                   eq_n, back_logs, hack_grays=hack_grays)
        return (receipt, gold_reread, eq_n, (worn_back, corner_back),
                read_text_signals(ctx, frame, session, shop_open=shop_open))

    def _job_units() -> UnitRows:
        return identify_unit_rows(
            ctx, frame, templates, layout, session, read_deployed=not shop_open,
            front_hits=front_hits,
            star_unread_bench=star_unread_bench, star_unread_back=star_unread_back)

    def _job_icons() -> tuple[FrameMarks, tuple[dict, dict], IconSignals]:
        worn_front: dict = {}
        corner_front: dict = {}
        if not shop_open and equip_grays is not None:
            worn_front, corner_front = read_worn_row(ctx, frame, equip_grays, 'front', '前排', 4,
                                                     front_logs, hack_grays=hack_grays)
        return (read_frame_marks(ctx, frame, light, back_prefix=layout.get('prefix', '')),
                (worn_front, corner_front),
                read_icon_signals(ctx, frame, equip_grays, shop_open))

    (receipt, gold_reread, eq_n, (worn_back, corner_back), texts), \
        (units, (marks, (worn_front, corner_front), icons)) = _run_alongside(
        _main, (_job_units, _job_icons), parallel=use_parallel)

    # 合成特效窗带计时(按这一局门连续命中多久算),只在主线程问:计时表不让并行段的工作线程碰。
    merge_effect = is_merge_effect_window(frame, session=session)
    if not shop_open:
        write_equipped_logs(front_logs + back_logs)
    # 奇兽花园横幅收尾:文字半以 CV 半的 board_ok 为门,横幅不在场的帧零 OCR 付出(商店开着两半都不读)。
    # 在场与否的最终判定在合成函数里(见 obs/cw_chimera_banner_obs 模块说明)。
    chimera_cv = icons.chimera_garden_cv
    chimera_text = (read_chimera_energy_text(ctx, frame,
                                             two_row=bool(chimera_cv.get('two_row')))
                    if not shop_open and chimera_cv is not None
                    and chimera_cv.get('board_ok') else None)
    chimera_garden = merge_chimera_garden(chimera_cv, chimera_text)
    # 判未知格:被门挡的域这一帧不判,视图给空(写入口那边不碰那一域)。
    unknown = read_unknown_slots(
        ctx, frame, session=session, templates=templates, shop_open=shop_open, layout=layout,
        bench_hits=units.bench_hits, front_hits=units.front_hits, back_hits=units.back_hits,
        back_slots=units.back_slots, overlay_state=icons.synthesis_overlay_raw,
        merge_effect=merge_effect, deploy_count=receipt.deploy_count,
        aura_slot=icons.aura_slot)
    # 星级以复核那一帧为准:首读没数到星、复核认出来的格子从集合里去掉,复核没数到星的并进来。
    star_unread_front = ((star_unread_front - {s for s, _u in unknown.front_hits2})
                         | unknown.star_unread_front2)
    star_unread_back = ((star_unread_back - {s for s, _u in unknown.back_hits2})
                        | unknown.star_unread_back2)
    _bench_named2 = {s for s, (verdict, _u) in unknown.bench_confirmed.items()
                     if verdict == 'unit'}
    star_unread_bench = ((star_unread_bench - _bench_named2)
                         | unknown.star_unread_bench2)
    front_final = units.front_hits + list(unknown.front_hits2)
    back_final = units.back_hits + list(unknown.back_hits2)
    bench_view = None
    bench_all_empty: BenchView | None = None
    if templates is not None and unknown.prep_block is None and not unknown.gold_overlay_open:
        bench_view = after_bench_row_read(
            ctx, frame, units.bench_hits, session=session, confirmed=unknown.bench_confirmed,
            item_by_slot=unknown.item_by_slot)
        # 判了、逐格都是空:给 agent 的读数要数得出空格。合成特效窗内的空读不可信,不给。
        if bench_view is None and not merge_effect:
            bench_all_empty = all_empty_bench_view(active_bench_capacity(ctx, session))
    if templates is not None and not shop_open:
        after_deployed_row_read(ctx, frame, templates, layout, back_final, units.back_slots)
    bench_overflow = find_area(frame, SCREEN_NAME, '告警-备战席已满')
    overflow_card = _read_overflow_card(ctx, frame, bench_overflow)
    owned_hits = icons.owned_hits
    owned_xy = None if owned_hits is None else _owned_dual_key_of(owned_hits)[1]
    owned_cells_state = _owned_equip_cells_of(icons.owned_cells)
    occupied_equips = None if equip_grays is None else {**worn_front, **worn_back}
    corner_equips = None if equip_grays is None else {**corner_front, **corner_back}
    node_slots = texts.node_slots
    # 白厄「可转化」标记:认完前后排才知道白厄在哪张卡片,所以排在并行段之后。合成特效期间闪光盖标记,不读。
    convert_marker = (read_convert_marker(ctx, frame, front_final, back_final, units.back_slots)
                      if not shop_open and templates is not None and not merge_effect else None)

    reading = PrepFrameReading(
        light=PrepFrameLight(ores_raw=marks.ores_raw, shop_open=shop_open,
                             event_overlay=light.event_overlay,
                             front_occupied=marks.front_occupied,
                             back_occupied=marks.back_occupied),
        read_receipt=receipt,
        portraits_loaded=templates is not None,
        front_hits=front_final,
        back_hits=back_final,
        bench_hits=units.bench_hits,
        bench_view=bench_view,
        bench_all_empty=bench_all_empty,
        back_layout_slots=eq_n,
        owned_hits=owned_hits,
        owned_cells=icons.owned_cells,
        owned_equip_xy=owned_xy,
        owned_equip_cells=owned_cells_state,
        occupied_equips=occupied_equips,
        corner_equips=corner_equips,
        node_slots=node_slots,
        substate={'node_seq': node_slots is not None, 'shop_cards': shop_open},
        bench_overflow=bench_overflow,
        overflow_card=overflow_card,
        armory_boxes=marks.armory_boxes,
        aura_slot=icons.aura_slot,
        synthesis_overlay_state=icons.synthesis_overlay_state,
        synthesis_overlay_reading=icons.synthesis_overlay_reading,
        merge_effect=merge_effect,
        giftbox=texts.giftbox,
        gold_reread=gold_reread,
        rail_shop=texts.rail_shop,
        moon_game=texts.moon_game,
        elation_banner=icons.elation_banner,
        chimera_garden=chimera_garden,
        convert_marker=convert_marker,
        front_unknown=unknown.front_unknown,
        back_unknown=unknown.back_unknown,
        prep_block=unknown.prep_block,
        gold_overlay_open=unknown.gold_overlay_open,
        deploy_over_count=unknown.deploy_over_count,
        unknown_evidence=unknown.evidence,
        star_unread_front=frozenset(star_unread_front),
        star_unread_back=frozenset(star_unread_back),
        star_unread_bench=frozenset(star_unread_bench),
    )
    log.info('[cw][read_prep_frame] bench=%s deployed=%s gold=%d substate=%s '
             'owned=%s occupied=%s unknown=%s',
             _bench_occ_n(bench_view), _rows_n(front_final, back_final),
             receipt.gold, reading.substate,
             len(owned_hits or []), len(occupied_equips or {}), _unknown_n(reading))
    return reading


def _unknown_n(reading: PrepFrameReading) -> str:
    """日志用的未知格计数,如 ``bench=1 front=0 back=5``;没判的域不出现。"""
    bench = (None if reading.bench_view is None
             else sum(1 for s in reading.bench_view.slots if s.kind == 'unknown'))
    return ' '.join(f'{domain}={count}' for domain, count in (
        ('bench', bench), ('front', reading.front_unknown), ('back', reading.back_unknown))
        if count is not None) or '-'


# ===== 拼给 agent 看的结果 =====

def _deploy_slot_dict(slot: int, unit: Unit | None,
                      star_unread: Container[int] = frozenset()) -> dict:
    """上阵行单槽 → ``{kind, slot, unit}``。
    ``slot`` = 排内 1 基画面槽号(前排 1..4 / 后排 1..布局档位数),坐标系 = 画面物理槽位。
    ``unit`` = Unit 经 ``asdict``(char_id/star/equips/uid/corner_equip)或 None;``kind`` = 'unit' / 'empty' / 'unknown',
    空槽 unit=None 显式在场;unknown = 上场未知格(有东西但认不出,``unit_is_unknown``),unit 的 char_id 是空字符串。
    ``star_unread`` = 这一帧没数到星的格子号(同 ``slot`` 坐标系):这一格的星级给 None(只改给 agent 的这一份)。
    """
    kind = ('empty' if unit is None
            else 'unknown' if unit_is_unknown(unit) else 'unit')
    unit_dict = asdict(unit) if unit is not None else None
    if unit_dict is not None and (kind == 'unknown' or int(slot) in star_unread):
        # 只改给 agent 的这一份:没数到星、或者这一格认不出是谁,星级不知道就是 None
        unit_dict['star'] = None
    return {'kind': kind,
            'slot': int(slot),
            'unit': unit_dict}


def _shop_slots_to_json(slots: list, badge_costs: dict[int, int | None] | None,
                        affordable: dict[int, bool | None] | None = None) -> list[dict]:
    """ShopSlot 列表 → JSON 可序列化 list(定长 5,slot 1..5)。给 agent 看的那一份:cost = 这一帧徽章读到的数
    (没读到给 None,不退角色表、不记 0);affordable = 这一帧这张牌买不买得起(True/False;判不出给 None,
    不替调用方拿 cost 和金币比);star、cost_source 两个键不返回(画面上没有这两样)。
    ``badge_costs`` / ``affordable`` = 回执里的 ``shop_badges`` / ``shop_affordable``。

    外层每槽带 1 基 ``slot``;内层 ``card`` 的点击横坐标统一命名为 ``cx``。
    """
    out: list[dict] = []
    for slot_no, s in enumerate(slots, 1):
        card_dict: dict | None = None
        if s.card is not None:
            card_dict = asdict(s.card)
            if 'x' in card_dict:
                card_dict['cx'] = card_dict.pop('x')
            # 只改给 agent 的这一份:阿哈装备卡、特殊效果卡的名字是单独做文字识别读的,没读到(空串)是 null
            card_dict['name'] = card_dict['name'] or None
            card_dict['cost'] = badge_costs.get(int(s.card.slot)) if badge_costs else None
            card_dict['affordable'] = (affordable.get(int(s.card.slot))
                                       if affordable else None)
            # 只改给 agent 的这一份:星级和费用的来源标记画面上没有,不在识别范围里
            card_dict.pop('star')
            card_dict.pop('cost_source')
        out.append(indexed_item(slot_no, kind=s.kind, card=card_dict))
    return out


def _synthesis_overlay_to_extras(raw: dict | None) -> dict | None:
    """合成确认浮层读数出口转换:ok_xy/cancel_xy → ok/cancel: {cx, cy}(不动原 dict)。"""
    if raw is None:
        return None
    out = dict(raw)
    ok_xy = out.pop('ok_xy', None)
    if ok_xy is not None:
        out['ok'] = {'cx': int(ok_xy[0]), 'cy': int(ok_xy[1])}
    cancel_xy = out.pop('cancel_xy', None)
    if cancel_xy is not None:
        out['cancel'] = {'cx': int(cancel_xy[0]), 'cy': int(cancel_xy[1])}
    return out


def _free_count_from_button(free: bool | None, free_remaining: int | None) -> int | None:
    """刷新钮按钮态读数 → 免费剩余次数。

    免费态 = 钮内渲染的次数(失读 None);付费态(耗尽 / 灰态,游戏规则下免费余量恒 0)= 0;
    整帧判不出(free=None)= None,不猜。
    """
    if free is True:
        return free_remaining
    if free is False:
        return 0
    return None


#: 开商店画面省掉的键。这些字段在商店开着时被商店面板盖住、或者所在区域挪了位置(棋盘缩小),
#: 读不可靠,不读也不给;连胜数(streak)是开店阶段本来就不读的数字类读数,也在内。
_SHOP_OPEN_OMIT_KEYS: frozenset[str] = frozenset({
    'front_line', 'back_line', 'board', 'deploy_count', 'deploy_cap',
    'team_size_over_cap',
    'hp', 'reward_ores', 'owned_equips', 'aura_slot', 'synthesis_overlay',
    'chimera_garden', 'phainon_convert_ready', 'streak',
})


def _owned_category(name: str) -> str:
    """owned 一格的类别:统一口查到的条目(装备注册表或道具注册表,名字和别名都认,
    材料带上的消耗品)类别;两个注册表都没有 → 空字符串。"""
    entry = _CW.get_equip_or_item(name)
    return entry.category if entry is not None else ''


def _present_of_blocked_frame(panel: dict | None, blocked: bool) -> dict | None:
    """左侧横幅 / 面板读数在被挡帧上的出口:present=False 是「找了一遍没找到」,
    被挡的帧上不算读到了(盖在上面的东西可能正好盖住那块),给 None;找到了的(True)照给。
    复制一份字典再改,不动读数载体上的对象(写对局状态那一步读的是同一个)。"""
    if panel is None or not blocked or panel.get('present') is not False:
        return panel
    out = dict(panel)
    out['present'] = None
    return out


def prep_extras_of(reading: PrepFrameReading, *, full_read: bool) -> dict:
    """把一帧读数拼成给 agent 看的结果。
    full_read 真 = 备战家族里商店关着的画面,给全部键;假 = 开商店画面,省掉 _SHOP_OPEN_OMIT_KEYS 里被面板挡住的键
    (键不出现,和「读了但没读到」区分开)。
    被门挡住的域(读数的 ``prep_block`` 非空)读数键给 None:front_line、back_line、board;备战席被挡(含金币说明浮层开着)时 bench 是 None。
    被挡的帧上「找了一遍没找到」的键也是 None:bench_overflow、四个横幅面板的 present、三个清单(owned_equips、reward_ores、armory_boxes 走各自的标记)。
    人数证据对不上的帧(``deploy_over_count`` 置位:认出加候选的人数超过画面上阵人数)front_line、back_line、board 同样给 None(上阵两排本帧不采)。
    备战席判了、又读成全空、且不在合成特效窗内时,bench 是活跃容量个空格(``PrepFrameReading.bench_all_empty``)。
    标量按键看回执的可读位,没读到给 None;容量不在给 agent 的结果里。
    """
    receipt = reading.read_receipt
    paddle_x = receipt.deploy_count if full_read else None
    paddle_cap = receipt.deploy_cap if full_read else None
    board: dict[str, int] | None = None
    front_line: list[dict] | None = None
    back_line: list[dict] | None = None
    if (full_read and reading.portraits_loaded and reading.prep_block is None
            and not reading.deploy_over_count):
        # 上阵行里每个角色带上这一帧认出的穿戴装备与左上角件(按槽号对齐;没认出的角色 equips 为空、
        # corner_equip 为 None——读数只给本帧读到的,不拿对局状态里记着的值补,同星级没数到给 None 的口径)。
        # 装备没读(装备模板未加载)时 equips 是 None:「没读到」和「读了、没穿装备」分开(只改给 agent
        # 的这一份;board 现算按没有装备算,同空列表口径)。
        worn = reading.occupied_equips or {}
        corner = reading.corner_equips or {}
        equips_unread = reading.occupied_equips is None
        front_units = {s: replace(u, equips=None if equips_unread else worn.get(('front', int(s)), []),
                                  corner_equip=corner.get(('front', int(s))))
                       for s, u in reading.front_hits}
        back_units = {s: replace(u, equips=None if equips_unread else worn.get(('back', int(s)), []),
                                 corner_equip=corner.get(('back', int(s))))
                      for s, u in reading.back_hits}
        # 羁绊计数按这一帧读出的上阵行现算;输入是不截断的前排 + 后排:前排空、后排有时照常算。未知格不算角色,不进输入。
        board = _recount_board(list(front_units.values()) + list(back_units.values()))
        # 判成未知格的槽位放上场未知格(占位、不算角色),和对局状态里的上阵视图同一份
        for s in reading.front_unknown or ():
            front_units[s] = unknown_unit()
        for s in reading.back_unknown or ():
            back_units[s] = unknown_unit()
        front_line = [_deploy_slot_dict(s, front_units.get(s),
                                        star_unread=reading.star_unread_front)
                      for s in range(1, 5)]
        # 后排数组的长度 = 后排格数;没认出来时整键 None,不硬编。
        if reading.back_layout_slots:
            back_line = [_deploy_slot_dict(s, back_units.get(s),
                                           star_unread=reading.star_unread_back)
                         for s in range(1, reading.back_layout_slots + 1)]
    bench: dict | None = None
    bv = reading.bench_view
    if bv is not None and not any(s.kind != 'empty' for s in bv.slots):
        bv = None   # 没有任何占用格的普通视图不当读数(读数函数不给这种视图,手工造的读数里可能有)
    if bv is None:
        bv = reading.bench_all_empty   # 判了、逐格都是空:给空格,调用方数得出空位
    if bv is not None:
        bv_dict = asdict(bv)
        bv_dict.pop('capacity')   # 只改给 agent 的这一份:备战画面上看不到容量这个数
        slots_out: list[dict] = []
        # 备战席格子号和 identify_bench_row 的格子号同一套(「备战栏-N」的 N),超出容量 /
        # 被聘用书模板顶掉的格子视图里不是角色,集合里有号也不会改到。
        for slot_no, slot_dict in enumerate(bv_dict['slots'], 1):
            if (slot_dict['kind'] == 'unit' and slot_dict['unit'] is not None
                    and slot_no in reading.star_unread_bench):
                slot_dict = {**slot_dict, 'unit': {**slot_dict['unit'], 'star': None}}
            slots_out.append(indexed_item(slot_no, **slot_dict))
        bv_dict['slots'] = slots_out
        bench = bv_dict
    owned_equips: list[dict] | None = None
    if full_read and (reading.owned_cells is not None or reading.owned_hits is not None):
        owned: list[dict] = []
        if reading.owned_cells is not None:
            cells_sorted = sorted(
                (c for c in reading.owned_cells if c.name is not None),
                key=lambda c: c.slot,
            )
            for idx, c in enumerate(cells_sorted, 1):
                eq_slot = c.slot if c.slot >= 1 else idx
                eq_info = _CW.get_equip(c.name)
                eq_who, eq_wearable = wear_check(c.name, c.badge)
                owned.append(indexed_item(
                    eq_slot,
                    name=c.name,
                    category=(_owned_category(c.name) or None),
                    cx=c.cx,
                    cy=c.cy,
                    inliers=int(round(c.score * 100)),
                    advanced=(is_advanced_equip(eq_info) if eq_info is not None else None),
                    badge=c.badge,
                    may_be=list(c.may_be),
                    basic_names=(_CW.basic_names_of(c.name, c.badge) or None),
                    wear_only_by=eq_who,
                    wearable=eq_wearable,
                ))
        elif reading.owned_hits is not None:
            for eq_slot, (eq_name, eq_pos, eq_inliers, eq_badge, eq_may_be) in enumerate(reading.owned_hits, 1):
                eq_info = _CW.get_equip(eq_name)
                eq_who, eq_wearable = wear_check(eq_name, eq_badge)
                owned.append(indexed_item(
                    eq_slot,
                    name=eq_name,
                    category=(_owned_category(eq_name) or None),
                    cx=eq_pos[0],
                    cy=eq_pos[1],
                    inliers=eq_inliers,
                    advanced=(is_advanced_equip(eq_info) if eq_info is not None else None),
                    badge=eq_badge,
                    may_be=list(eq_may_be),
                    basic_names=(_CW.basic_names_of(eq_name, eq_badge) or None),
                    wear_only_by=eq_who,
                    wearable=eq_wearable,
                ))
        # 反向口径:装备栏扫过了、「一个都没有」给空列表;被挡的帧上空清单不算数(面板可能盖住装备栏),给 None
        owned_equips = owned or (None if reading.prep_block is not None else [])
    data: dict = {
        'gold': (receipt.gold if receipt.gold_readable else None),
        'phase': ((receipt.plane, receipt.round_num) if receipt.phase_readable else None),
        'hp': (receipt.hp if receipt.hp_readable else None),
        'streak': receipt.streak_on_screen,
        'deploy_count': paddle_x,
        'deploy_cap': paddle_cap,
        'team_size_over_cap': (None if paddle_x is None or paddle_cap is None
                               else paddle_x > paddle_cap),
        'level': (receipt.level if receipt.level_readable else None),
        'bench_overflow': (None if (reading.prep_block is not None
                                    and not reading.bench_overflow) else reading.bench_overflow),
        'board': board,
        'front_line': front_line,
        'back_line': back_line,
        'bench': bench,
        'owned_equips': owned_equips,
        # 反向口径:备战席视图在(这一排读成了)、「一个都没有」给空列表;视图不在(没读成 / 一格都没占着)给 None
        'armory_boxes': ([{'slot': idx, 'name': name, 'cx': p.x, 'cy': p.y}
                          for idx, p, name in reading.armory_boxes]
                         or (None if reading.bench_view is None else [])),
        'aura_slot': reading.aura_slot,
        'phainon_convert_ready': (None if reading.convert_marker is None
                                  else reading.convert_marker.seen),
        # 反向口径:没被挡、「一个都没有」给空列表;被挡的帧上空清单不算数,给 None
        'reward_ores': ([{'color': c, 'cx': p.x, 'cy': p.y, 'r': r}
                         for c, p, r in (reading.light.ores_raw or [])]
                        or (None if reading.prep_block is not None else [])),
        'rail_shop': _present_of_blocked_frame(reading.rail_shop, reading.prep_block is not None),
        'moon_game': _present_of_blocked_frame(reading.moon_game, reading.prep_block is not None),
        'elation_banner': _present_of_blocked_frame(reading.elation_banner,
                                                    reading.prep_block is not None),
        'chimera_garden': _present_of_blocked_frame(reading.chimera_garden,
                                                    reading.prep_block is not None),
        'synthesis_overlay': _synthesis_overlay_to_extras(reading.synthesis_overlay_reading),
        'xp_progress': receipt.xp_progress,
        'levelup_cost': receipt.levelup_cost,
    }
    if not full_read:
        for k in _SHOP_OPEN_OMIT_KEYS:
            data.pop(k, None)
    if reading.synthesis_overlay_state is None:
        # 本帧给不出这个读数(读不准 / 商店开着没读):键不出现。给 null 等于告诉调用方「没有浮层」。
        data.pop('synthesis_overlay', None)
    return data


#: 备战家族给 agent 看的字段说明(键集 = ``prep_extras_of`` 在 ``full_read=True`` 时的键集,
#: 外加一个例外:合成确认浮层读不准时那个键不出现)。
PREP_EXTRAS_DOC: dict[str, str] = {
    'gold': '当前金币(int)。这一帧没读到是 None,不是 0——0 一定是画面上读到的。'
            '没读到的常见情形:金币那一块被面板盖住(例如角色详情面板开着)、画面在过渡、金币刚入账图标在闪。'
            '拿到 None 就自己看截图上右下角商店按钮里金币图标右边的数;被盖住了就收起面板、或者过一会儿再读一次屏',
    'phase': '(位面, 轮次) 二元组,如 [1,3] = 位面1 第3轮。这一帧没读到是 None,不拿上一次读到的值顶;'
             '拿到 None 就自己看画面顶部的「X-Y」。读到的值比上一次小(倒退)时不采信,'
             '连续两次读到同一个倒退值才改过来;被拦下的那一帧也是 None',
    'hp': '小队剩余血量(int;读不到→None)。开商店画面整键省略(计数被商店牌行盖住,收店后用备战画面取)',
    'streak': '画面「文本-连胜数」那一块的数字(int),是连胜的场数,不带正负号;输了以后这一块显示 0(用户口述)。'
              '这一帧没读到是 None;拿到 None 就自己看这一块。开商店画面不读这一块,那个画面没有这个键。'
              '带正负号的连胜连败看结算画面的读数',
    'bench_overflow': '「备战席已满」告警横幅在场(bool)。True = 有未安置单位,出战会被游戏忽略(锁定)——'
                      '先卖角色腾位再出战;被挡的帧(有上层画面或合成确认浮层盖着)没找到横幅时是 null;'
                      '与对局状态里的 overflow_warning 同一次识别;横幅在商店态也可见,两态都返回',
    'deploy_count': '团队规模占用数(int;读不到→None):常规 = 上阵单位数;带「占用2团队规模」主角光环'
                    '(如高傲巨人)且持有者在上场时 = 单位数 + 1。'
                    '开商店画面整键省略(商店牌行盖住计数,遮挡不可靠;完整读数收店后用备战画面取)',
    'deploy_cap': '部署上限真值(int;>level 表示钻石/财富宝钻加成 +1 团队槽;读不到→None)。'
                  '开商店画面整键省略(遮挡不可靠,收店后用备战画面取)(同 deploy_count)',
    'team_size_over_cap': '团队规模超限态(bool|None;= deploy_count > deploy_cap)。True = 游戏红色计数告警态:'
                          '主角光环持有者额外占用把规模顶过上限(实机样本:选「高傲巨人」后 6/5,场上仍 5 个单位),'
                          '此时点「出战」被游戏静默拒绝(无横幅无弹窗、按钮仍亮)——先让占用 ≤ 上限(撤/卖场上单位或升上限)再出战;'
                          '卖备战席角色无效(备战席不计规模)。占用数比上限大的那一帧会再读一帧确认:'
                          '两帧一样才给 True;确认不了(第二帧读数变了或读不到)给 None。任一读数 None → None。'
                          '开商店画面整键省略(同 deploy_count)',
    'level': '团队规模等级 Lv.N(int;cap>level=钻石/宝钻加成)。读到的是「文本-等级」的数字;'
             '数字没读到时按经验条反推;两样都没读到是 None,不按位面和轮次估;'
             '拿到 None 就自己看左下角的等级',
    'board': '上阵羁绊计数 {羁绊名: 单位数}(按本帧读出的 front_line / back_line 现算,'
             '全项目唯一算法;按上场人数数、不看星级;含后排全部格)。'
             '与 front_line 同进退:开商店画面整键省略(不读上阵行);头像模板未加载→None;'
             '画面不干净、被浮层盖住时→None。'
             '两种值不全的形态:后排格数没认出来时只读得到前排,board 不含后排;'
             '装备模板未加载时上阵行的 equips 是 null,board 不含装备授予的羁绊;'
             '卡片左上角的件(corner_equip)同理,没认出就不计。'
             '供智能体交叉验证而非盲信',
    'front_line': '前排全槽显式数组(恒 4 元素;元素 {kind,slot,unit}:'
                  'kind∈unit/empty/unknown,slot=排内 1 基画面槽位号(1..4),unit=Unit dict {char_id,star,equips,uid,corner_equip}'
                  '(star = 星级;这一帧没数到星是 None)'
                  '或 null——空槽 kind=empty + unit=null 显式在场,按元素的 slot 取槽位号,不用数组下标)。'
                  'unknown = 有东西但认不出,这时 unit 的 char_id 是空字符串,star 是 null;'
                  '它算占着位置,不算角色,不要对它做动作。'
                  'equips = 卡片下面装备位里的装备(最多 3 件);这一帧装备没读到(装备模板未加载)时是 null,'
                  '读到了、没穿装备是 [];'
                  'corner_equip = 卡片左上角那件装备的名字(骇客改件,不占下面的装备位、不计入 equips);'
                  'null = 这一帧左上角没认出装备,不等于没有——现在只认得数据拷贝仪和炫酷墨镜两种,'
                  '别的骇客改件穿着时这里是 null;装备模板未加载时 corner_equip 为 null。'
                  'SIFT 立绘识别,供智能体交叉验证而非盲信(证据链见 currency_war_char_id);'
                  '合成特效窗内读数照给;'
                  '头像模板未加载→None;画面不干净、被浮层盖住时→None;'
                  '认出的人数加未知格数超过画面上阵人数的帧→None(疑遮挡假未知,本帧不采);'
                  '开商店画面整键省略(遮挡不可靠,收店后用备战画面取)',
    'back_line': '后排全槽显式数组(N 元素 = 后排布局档位数 6..9;'
                 '元素同 front_line(unit 的 star = 星级;这一帧没数到星是 None),slot=1..N;'
                 'equips = 卡片下面装备位里的装备(最多 3 件;这一帧装备没读到(装备模板未加载)时是 null,'
                 '读到了、没穿装备是 []),corner_equip = 卡片左上角那件装备的名字'
                 '(骇客改件,不占下面的装备位、不计入 equips);'
                 '没认出是 null,不等于没有——现在只认得数据拷贝仪和炫酷墨镜两种,别的骇客改件穿着时这里是 null;'
                 '后排格数没认出来时整键 None,不硬编;头像模板未加载→None;'
                 '画面不干净、被浮层盖住时→None;'
                 '认出的人数加未知格数超过画面上阵人数的帧→None(疑遮挡假未知,本帧不采);'
                 '开商店画面整键省略(遮挡不可靠,收店后用备战画面取))',
    'bench': '备战席视图 dict(BenchView:slots 的长度 = 这一帧画面上备战席的格数(默认 9);元素 dict '
             '{slot: 1..9(1基槽位号,空槽也带), kind: unit/supply_box/tome/bookcard/unknown/empty, '
             'unit: Unit dict 或 null, item: 占槽物品名或 null};'
             'unit 槽元素 = char_id/star/equips/uid/corner_equip,star = 星级;这一帧没数到星是 None,'
             '备战席不读卡片下面的装备图标也不读左上角:equips 恒 []、corner_equip 恒 null;'
             '占位物品槽 kind 识别期细分;unknown = 有东西但认不出,unit 和 item 都是 null;算占位,不算角色;'
             '备战席全空时 slots 里全是 empty(格数 = 备战席当前的格数,缺省 9;历史图按缺省 9),数 empty 就是空格数;'
             '这是本帧从画面上读到的,不是补的默认值。'
             '这种帧对局状态里的备战席没有跟着更新(空读不写,留上一次的值),两面可以不一样。'
             'None = 这一帧没有可信的备战席读数,不是没有空格:头像模板没加载、画面被盖住、金币说明浮层开着、合成特效窗内)',
    'owned_equips': '右侧 owned 装备栏 list(按 slot 升序;元素 {slot,name,category,cx,cy,inliers,advanced,badge,may_be,basic_names,wear_only_by,wearable};'
                    'slot = 1..15 1 基槽位号(按填充序:1..3 顶部材料带右→左,4..9 装备区右列上→下,10..15 左列上→下);'
                    '槽位 1..3 是材料带,放道具(category 是「消耗品」):不是装备,不能穿戴,用工具动作 op 拖着用;'
                    '现在认得员工投影仪、完美投影仪、冶金炉、拆装扳手、精密拆装扳手五种(完美投影仪和员工投影仪图案一样,按颜色分的);'
                    '材料带有别的道具(比如特权赋予卡、好运令牌)时,它和它左边的格子不出现在读数里;材料带有四件工具时,最左边那件不在读数里;拿不准自己看截图;'
                    '开商店画面不读右侧装备栏、整键省略(商店开的画面不识别右侧装备,'
                    '完整读数收店后取);'
                    'category = 装备类别(简易装备/钻石/?/进阶装备/特权装备/星徽/餐品改件/列车改件/宝钻/固有装备/骇客改件/消耗品);名字没认出时是 null;'
                    'advanced = 类别是进阶装备或特权装备;名字没认出时是 null;'
                    '特权装备的名字带「·特权」(例如「永动机·特权」):它的图标和同名的进阶装备是同一张,右下角多一个白色的勾;'
                    'badge = 图标右下角认出的白色角标,按角标名报(欢愉 / 星核猎手 / 三瓣形 / 月牙 / 白勾;没认出 = 空字符串;材料带上的东西恒为空字符串);'
                    'may_be = 这一件可能是哪几条装备(名字列表):一件装备和另一件共用同一张图标、靠角标分不出是哪一条时,'
                    'name 是 unknown、may_be 列出这几条;分得出时是空列表;'
                    'basic_names = 这件装备的基础名称(看图标就能叫出的名字):名字认出来时带上它的类别,'
                    '认出角标时再加上角标标出的名称(欢愉 → 阿哈装备,星核猎手 → 剧本装备,三瓣形 → 列车改件,月牙 → 骇客改件,'
                    '白勾 → 特权装备);'
                    '基础名称只说看图能叫它什么,不表示谁能穿;名字没认出、角标也没有时是 null;'
                    'wear_only_by = 只能给谁装备,羁绊名或角色名的列表(查穿戴规则表,这件装备叫得出的每个名字的限制都在里面);'
                    '没查到限制、「谁都能穿」、「谁都不能穿」都是空列表,靠 wearable 区分;'
                    'wearable = 能不能穿:true = 有能穿的人(登记了能穿的范围,或者登记了谁都能穿:简易装备、进阶装备、特权装备、星徽、宝钻、钻石、垃圾袋),'
                    'false = 谁都不能穿(比如带面具的阿哈装备),null = 没查到、不表示谁都能穿;'
                    '机器人手里记的装备不带角标,「谁都不能穿」这一条它自动穿装备时用不上;'
                    'name = unknown = 认不出是哪一件,有两种情况:模板库里没有这件装备、只认出角标(category 空、cx/cy 是格子中心);'
                    '或者这件装备和另一件共用同一张图标、分不出是哪一条(这时 may_be 里有内容);'
                    '认角标只看样子、每种角标的样本很少:没认出不等于没有,拿不准自己看图'
                    '(各种角标的样子见货币战争玩法 skill 的 05-装备与道具);'
                    'cx/cy=1080p 原图绝对坐标(点该坐标开对应物品详情);'
                    '用工具的动作 op 传元素的 slot(装备栏 1 基槽位号):源工具传 src_slot、目标装备传 slot,'
                    '目标侧材料带(1 到 3)和左列(10 到 15)不能当落点,会被拒(左列的工具可以当源);'
                    '自己用 drag 做合成时,落点别用左列元素的 cx/cy'
                    '(机器拖到左列格会被游戏认成同一行右列的装备,原因在查);'
                    '空列表 = 装备栏扫过了、一件都没认出来。第一件装备的图标不在模板库里、又没认出角标时,'
                    '清单可能是空的,拿不准看图。有弹窗压着备战画面时是 null;模板未加载→None)',
    'armory_boxes': '备战栏武装箱 list(四种箱型分型;元素 {slot,name,cx,cy},'
                    'name∈简易武装箱/进阶武装箱/特权武装箱/阿哈·简易武装箱(同槽多模板交叉核对高分者赢),'
                    'cx/cy=槽 rect 几何中心'
                    '(slot = 备战栏物理槽位 1 基;开箱点击坐标另走建档「武装箱开启位-N」直查,'
                    '本坐标供交叉定位);奖励球(晶矿)开启可能掉箱占 1 备战席槽;'
                    '空列表 = 备战席这一排读成了、没有箱子(武装箱的模板文件缺失时也是空列表);'
                    '是 null 有两种情形,分不开:这一排没读成(有弹窗压着备战画面、金币说明浮层开着、头像模板没加载),'
                    '或者备战席一格都没占着;拿不准看图',
    'aura_slot': '前排主角光环光标槽位(int|None;备战前排头顶蓝色雪花光标 = 主角光环归属可视标记,'
                 '带内模板匹配,命中槽映射 1 基前排物理槽;未命中→None〔无光环/主角在后排未采样形态〕;'
                 '开商店画面整键省略(同 front_line 口径)。与对局状态里的 aura_slot 同一次识别'
                 '(obs/cw_aura_cursor),选择记账(CwScreenAuraSelect 落账)互证',
    'phainon_convert_ready': '白厄头顶的「可转化」标记在不在(bool|None;白厄在上阵的前排或后排时,卡片上部有紫色发光标记 = '
                             '这个备战阶段还能把 1 个角色持续拖动给白厄转化为火种,true = 标记在,false = 白厄在场上、标记不在'
                             '(这个备战阶段已经转化过);null = 这一帧没读:白厄坐在备战席(这时没有标记)、合成出星的闪光期间、'
                             '开商店画面〔整键省略〕。标记会闪:false 是确认过的——没看到时隔 0.3 秒复看,最多 3 次,都没看到才报 false。'
                             '与对局状态里的 phainon_convert_ready 同一次识别(obs/cw_convert_marker)',
    'reward_ores': '奖励面板晶矿 list(多尺度模板匹配;元素 {color,cx,cy,r},'
                   'color=gold/blue/gray,cx/cy=采晶矿坐标;通关奖励节点后出现;席满点不动(先开箱腾席);'
                   '晶矿堆叠时可能只识别出顶层晶矿,拾取顶层后下层露出,重读画面即可继续拾取;'
                   '空列表 = 场上没有晶矿(读区没建档时也是空列表);有弹窗压着备战画面时是 null;'
                   '开商店画面整键省略(晶矿在商店画面不可见,检出全是商品图标误报)',
    'rail_shop': '左侧开拓银轨商店入口域 dict {present, cx, cy, open_cx, open_cy, balance, buyable}'
                 '(横幅列车图案带内模板匹配 ≥0.7 定位锚;横幅文字带 / 胶囊带按**锚相对偏移**取、带内 OCR;'
                 '两态都返回,不进开商店省略清单)。'
                 'present=列车图案在场(商店开张指示:开拓银轨≥2 开张;银轨<2 商店未开张→False;'
                 '被挡的帧没匹配到时是 null);'
                 'cx/cy=列车图案匹配中心(1080p 绝对坐标,**在场定位用,不是点击点**;不在场→None);'
                 'open_cx/open_cy=横幅「打开商店」文本 OCR 锚中心(**开店点击点**:横幅 = 入口按钮区,'
                 '点文本即开面板;菱形徽记锚定羁绊面板行、位置浮动,别当开店点击目标;OCR 无锚→None,'
                 '此时无可靠开店点击点);balance=「×N」开拓力余额(横幅文字带 = 锚相对带,先裁后 OCR 且'
                 '左界排除列车图案——含图案宽带实测漏检小字行;商店面板开启态横幅被面板盖住→None 正确降级;'
                 '入口不在场→None);'
                 'buyable=「有商品可购买」黄胶囊条在场性(胶囊带 = 锚相对带;OCR 到→True,带内未读到→None;'
                 '⚠️ 游戏语义未收敛:现假设=商品池刚刷新出余额可负担的新商品,已实测否定「恒定可负担指示」'
                 '(同局多帧在场/缺席与余额-可负担性不相关),待采样收敛,勿当「现在买得起」用;'
                 'False 不产出:「确无胶囊」与「OCR 失读」不可区分,消费方按「未知」处理)。'
                 '模板/画面档缺失→整键 None。面板 y 随羁绊面板布局浮动:图案锚带内全搜,文字带跟锚走'
                 '(偏移按「横幅单独在场」「幻月面板压在横幅上方」两种布局标定,两布局下读数位置一致;'
                 '其他堆叠布局未采样)',
    'moon_game': '左侧幻月游戏面板域 dict {present, cx, cy, level}(面板左段图案带内模板匹配 ≥0.7 定位锚;'
                 '「等级」文字带按锚相对偏移取、带内 OCR;两态都返回,不进开商店省略清单)。'
                 'present=面板图案在场(羁绊「幻月游戏」激活时左侧出现的面板;不在场→False;'
                 '被挡的帧没匹配到时是 null;'
                 '⚠️ 只覆盖已采样的【愿力】规则面板——【经验】【唱名】规则下面板图形无样本、未建模板,'
                 '那两种规则下面板在场也读 False,不是面板缺席);'
                 'cx/cy=面板图案匹配中心(1080p 绝对坐标,在场定位用,不是点击点;不在场→None);'
                 'level=面板「等级 N/M」读数 [N, M](原样取自 OCR 文本「等级N/M」;OCR 读不到→None;'
                 '⚠️ 游戏口径未经现场确认:渲染上该读数的首位数字与其后数字之间字距约为普通字距两倍,'
                 '可能实为「等级 + 进度」两段读数(例:读成 10/18 的帧也可能是在显示等级 1 与 0/18),'
                 '消费方先看图确认再用)。偏移只按「幻月面板压在横幅上方」一种布局的单帧标定。'
                 '模板/画面档缺失→整键 None',
    'elation_banner': '左侧欢愉横幅域 dict {present, cx, cy}(横幅左段红面具脸图案带内模板匹配 ≥0.7 定位锚,'
                      '多尺度扫描取最高分;两态都返回,不进开商店省略清单)。'
                      'present=欢愉横幅在场(出现条件 = 用户口述:激活羁绊「欢愉」(3 档)后出现,'
                      '位于左栏横幅堆中部——幻月游戏面板之下、开拓银轨横幅之上;未激活→False;'
                      '被挡的帧没匹配到时是 null;待实机复核);'
                      'cx/cy=图案匹配中心(1080p 绝对坐标,在场定位用,不是点击点;不在场→None)。'
                      '横幅 y 随横幅堆浮动:图案锚带内全搜(搜索带与幻月面板图案同域),'
                      '布局样本仅「幻月面板 + 欢愉横幅 + 银轨横幅」三块同屏一局。'
                      '模板/画面档缺失→整键 None',
    'chimera_garden': '左上角奇兽花园横幅读数 dict {present, layout, capacity, slots, energy, bar, overflow}'
                      '(出现条件 = 羁绊「奇兽花园」到 3 档并完成首次招聘;全部读数在画面档'
                      '固定区域实测)。'
                      'present = 横幅在场(板色占比过线 且 槽位证据≥3 或 N/M 读到;'
                      'False 不分「没到 3 档」「到 3 档未首次招聘」两种情形;'
                      '被挡的帧没匹配到时是 null);'
                      'layout 恒 known;capacity 如实 = 4(单排形态)或 8(满羁绊两排形态,'
                      '2×4 两排,第一排相对单排整体上移,几何由画面档两排区域给出);'
                      'slots = 逐格数组(present=True 时定长 = capacity;'
                      'present=False 时 None)。元素 {slot, occupied, name, star}:'
                      'slot = 槽号(第一排从左到右 1..4,两排形态第二排 5..8);'
                      'occupied = True 已招 / False 空位爪印 / '
                      'None 本格判不出(看图);name = 认出的游戏内真名(现库:努努斯/咕噜鱼儿/'
                      '胶糖卷/蜜果羹,与 OCR 侧「胶糖巻」读法比对时注意巻/卷变体;'
                      'None = 已招但认不出——库里没有的物种,或最高分过线但与次高分分不开;'
                      '画饼王/工作狂/金币只在选择卡图标上见过,横幅位样本候实机补;'
                      '两排形态头像渲染变体与库模板分不开,一律走有色兜底 name=None);'
                      'star = 星标颗数(头像左下角橙黄四角星;空位/判不出/没数到 → None;'
                      '单排形态 = 星模板峰计数,两排形态 = 金色簇宽换算——遮挡使峰计数漏数;'
                      '两排 1/2 星簇宽口径无样本未标定,已知边界);'
                      'energy = {n, m} 奇美能量「N/M」右下角读数(OCR 约 1/13 帧斜杠失读 → None,'
                      '可看 bar.lit 或看图;n >= m = 能量满,招聘时机归调用方判);'
                      'bar = {segments, lit} 能量条段数与亮段数(找不到 → None);'
                      'overflow = 第 9+ 只溢出指示「⋯」白泡在场(bool;仅两排形态读,'
                      '单排形态恒 None——第 5 格起本就无显示)。'
                      'energy 与 bar 对不上时照实各报各的,不仲裁。'
                      '商店开着整键省略(面板盖住横幅,不读);画面档缺区域 → 值 None、键在;'
                      '与对局状态 chimera_garden 字段同一次识别(两面同源)',
    'synthesis_overlay': '合成确认浮层(备战画面的子态:把一件装备拖到另一件装备上弹出的确认条)'
                         '读数 dict {ok, cancel, panel_rect, inputs, product}:'
                         'ok / cancel = {cx, cy} ✓ / ✕ 按钮中心(1080p 绝对坐标,确认 / 取消的点击点);'
                         'panel_rect = 浮层外接范围 [x1,y1,x2,y2];inputs = 两件原料 [{name,conf,cx,cy}],'
                         'product = 产物预览 {name,conf,cx,cy}(cx/cy = 装备格中心;name = 装备图标模板名,'
                         '未识别→None,只是参考读数;conf = 模板匹配最高分)。'
                         '不在场→None(= 无浮层)。**键不出现 = 本帧没提供这个读数**,两种情况:'
                         '一是商店面板展开着(商店开着时不读右侧装备栏,要这个读数先收起商店);'
                         '二是浮层的按钮候选配不成对或有歧义(这种形态框架接不住,先人工看画面)。'
                         '浮层在场期间一切点击 / 拖拽都会被它拦住,排查点击 / 拖拽失效时先看这个字段',
    'xp_progress': '经验面板「N/M」进度 [已攒, 升级所需](读不到→None;已攒的大于升级所需、或有哪个超过 100 '
                   '→按读错处理,给 None)',
    'levelup_cost': '购买经验按钮价格(int 金币;读不到→None)',
}

#: 开商店画面在 :data:`PREP_EXTRAS_DOC` 之外多给的三个键。
SHOP_OPEN_EXTRAS_DOC: dict[str, str] = {
    'shop_cards': '商店五槽 list(定长 5,slot 1..5);元素 {slot: 1..5, kind: content/empty/unknown,'
                  'card: {slot: 1..5, cx: 槽中心横坐标(点击用), faction, name, cost, affordable, trial, card_type} | null}。'
                  'cost = 费用徽章上读到的数;徽章没读到是 None(不退角色表里的基准价,也不记 0),要用就自己看牌上的费用徽章;'
                  'affordable = 这张牌现在买不买得起:True = 买得起,False = 买不起(标价数字是粉红色的就是买不起),'
                  'None = 判不出(牌还在、标价数字没读到,或金币没读到);只对 kind=content 的槽有意义;'
                  '星级不返回:看牌底的星排,有星排的是 2 星以上,1 星的牌没有星排;'
                  'trial=「试用」标签命中(试用形态卡,右上角红底白字「试用」标签是唯一判别;同一形态有灰暗化与'
                  '正常亮度两种渲染,亮度不可作判据;试用标签没认出来时也是 false,拿不准看图);'
                  'card_type=卡类:character=角色卡(缺省)/aha_equip=阿哈装备卡(红底面具卡框,'
                  '激活羁绊「欢愉」后商店刷新出现——用户口述待实机复核;name=装备名OCR〔注册表规范名优先,没读到是 null〕、'
                  'faction 恒空串=装备无阵营);'
                  'aha_special=特殊效果卡(红底剪影卡框+顶部菱形纹章,星神★阿哈角色的商店神迹——'
                  '用户口述待实机复核;name=效果名OCR原文〔没读到是 null〕、faction 恒空串=无阵营);'
                  '买光 = [empty×5] 合法真值;unknown = 应为内容但识别失败(决策一律跳过);店未开读不到→None',
    'refresh_probs': '刷新概率条 {费用档: 概率}(读不到→None)',
    'refresh_free_count': '刷新钮免费剩余次数(int|None):免费态 = 钮内渲染数字;'
                          '付费态(「刷新 N金」耗尽/不可用灰态)= 0(游戏规则免费余量恒 0);'
                          '整帧判不出/次数失读→None(不猜,禁当 0 用)',
}

#: 开商店画面给 agent 看的字段说明:备战家族的说明去掉被商店面板挡住的键
#: (:data:`_SHOP_OPEN_OMIT_KEYS`,这个画面的结果里也不出现),再加上商店域的三个键与状态说明。
SHOP_OPEN_PREP_EXTRAS_DOC: dict[str, str] = {
    **{k: v for k, v in PREP_EXTRAS_DOC.items() if k not in _SHOP_OPEN_OMIT_KEYS},
    **SHOP_OPEN_EXTRAS_DOC,
    'state_note': (
        '商店展开形态不识别前排(front_line)、后排(back_line)、已穿装备、右侧装备栏(owned_equips)、'
        '上阵羁绊(board)、部署数(deploy_count/deploy_cap/team_size_over_cap)、血量(hp)、连胜数(streak)、'
        '奖励晶矿(reward_ores)、主角光环光标(aura_slot)、合成确认浮层(synthesis_overlay)、'
        '奇兽花园横幅(chimera_garden)和白厄可转化标记(phainon_convert_ready)——这些区域在商店展开时被面板盖住,或者随棋盘缩小挪了位置,'
        '读不可靠(连胜数是开店阶段本来就不读的数字类读数);'
        '对应键整键省略(不代表场上为空、没装备或晶矿消失);'
        '需要看完整棋盘与装备请先收起商店。'
    ),
}

#: 备战家族三个变体画面在 :data:`PREP_EXTRAS_DOC` 之外多给的 ``state_note``(键 = 画面名)。
PREP_VARIANT_STATE_NOTES: dict[str, str] = {
    '货币战争-备战-免战': '本画面 = 备战全量读数;出战钮形态为「跳过(N/N)」(免战牌激活,'
                          '点「按钮-跳过」直接进战斗,语义同出战)。剩余免战次数见跳过钮文案 N/N。',
    '货币战争-备战-选择主角': '本画面 = 备战全量读数;出战钮形态为「选择主角」(位面末 BOSS 战前'
                             '需重选主角,点「按钮-选择主角」进主角光环选择流程,选定后回备战恢复出战钮)。',
    '货币战争-备战-茶歇预告': '本画面 = 备战全量读数;出战钮形态为「幕后茶歇」(下一节点为幕后茶歇,'
                             '点「按钮-幕后茶歇」进「货币战争-幕后茶歇」画面)。',
}


def shop_open_extras_of(reading: PrepFrameReading) -> dict:
    """开商店画面多给的三个键,取自同一帧的数字类读数回执(商店牌、刷新概率、刷新钮都在那里读好了)。"""
    receipt = reading.read_receipt
    probs = receipt.refresh_probs
    btn = receipt.refresh_btn
    return {
        'shop_cards': (_shop_slots_to_json(receipt.shop, receipt.shop_badges,
                                           receipt.shop_affordable)
                       if reading.light.shop_open else None),
        'refresh_probs': ({str(k): v for k, v in probs.items()} if probs else None),
        'refresh_free_count': (_free_count_from_button(btn.free, btn.free_remaining)
                               if btn is not None else None),
    }
