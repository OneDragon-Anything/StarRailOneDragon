"""备战画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。
模块级函数 observe_prep_screen 是识别的底层函数——画面 op 与画面观察器(analyze_screen 在备战家族画面上写状态的入口)调的都是它,识别只有这一段。
读画面的代码在 obs/cw_observe_full,本函数负责编排和把读数写进状态容器。
画面观察器在模块末尾(基类 BattlePrepObserverBase 下五个子类,一个画面一个),analyze_screen 画面精准命中后按画面名取它调。
住本目录不住 obs/ 的理由:obs/ 只回答「读到什么、可不可信」,不持有「写进哪个容器的哪一段」;导入方向只有一个——画面 op 导入本模块,本模块不导入画面 op。
"""
from __future__ import annotations

import contextlib
import time
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING

from cv2.typing import MatLike

from one_dragon.base.geometry.rectangle import Rect
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_env_grants import (
    check_env_dot_grants,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    BenchView,
    ChannelSig,
    DeployedView,
    OreSight,
    Unit,
    bench_slot_is_unknown,
    deployed_view_of_hits,
    game_state_of,
    gs_of_ctx,
    observe_node_anchor,
)
from sr_od.application.currency_war.kernel.cw_node_schedule import (
    node_sequence_of,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    SHOP_SCREEN_NAME,
)
from sr_od.application.currency_war.kernel.cw_ore_channel import (
    check_ore_declared_level,
    report_giftbox_sight_observed,
    report_spheres_observed,
)
from sr_od.application.currency_war.kernel.cw_prep_actions import (
    PrepObservation,
)
from sr_od.application.currency_war.kernel.cw_screen_report.prep import (
    CwScreenPrepObs,
    report_screen_prep_obs,
)
from sr_od.application.currency_war.obs import cw_convert_marker, cw_observe_full
from sr_od.application.currency_war.obs.cw_identity_obs import (
    filter_persistent_ores,
)
from sr_od.application.currency_war.obs.cw_observation import (
    build_prep_node_chain,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_observer import (
    CwScreenObserverBase,
    find_area,
    is_screen,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_observer import (
    is_screen as is_screen_direct,
)
from sr_od.context.frame_source import frame_is_live

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_game_state import GameState
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )
    from sr_od.context.sr_context import SrContext

#: 晶矿奖励通道的挂接写 sig(live 侧):声明入队/过期/消费与附着 rekey/生成/清洗全部挂接写共用,组标识恒 'prep:ore-channel'
#: (判读面按组过滤本通道全部写行)。logic_hook 族 = 观察 op 内流程 hook 的逻辑写,非动作 op 上报。
_ORE_HOOK_SIG: ChannelSig = ChannelSig(
    family='logic_hook', actor='CwScreenPrep', group_id='prep:ore-channel')

#: 持续伤害契约观察证实写 sig(live 侧):logic_hook 族(与 _ORE_HOOK_SIG 同族——obs 族 sig 进写通道会被渠道族校验拒),组标识 'prep:env-dot'
#: (判读面按组过滤本通道全部写行)。
_DOT_HOOK_SIG: ChannelSig = ChannelSig(
    family='logic_hook', actor='CwScreenPrep', group_id='prep:env-dot')


def _hits_with_corner(row: str, hits: list[tuple[int, Unit]],
                      corners: dict | None) -> list[tuple[int, Unit]]:
    """认出的左上角件放到一排上阵读数命中对应的角色上(frozen replace,进对账前)。
    ``corners`` = 读数的 ``corner_equips``(``{(排, 槽号): 件名}``);那一格没认出时原样(Unit 缺省 None)。"""
    out: list[tuple[int, Unit]] = []
    for s, u in hits:
        corner = (corners or {}).get((row, int(s)))
        out.append((s, replace(u, corner_equip=corner) if corner else u))
    return out


def observe_prep_screen(
    ctx: SrContext,
    screen: MatLike,
    *,
    heavy: bool,
    session: StrategySession | None,
    find_area: Callable[[MatLike, str, str], bool],
    prev_spheres_raw: list | None = None,
    gold_reread: Callable[[], MatLike] | None = None,
    confirm_frame: Callable[[], MatLike | None] | None = None,
    is_screen: Callable[[MatLike, str], bool] | None = None,
    entry_screen_name: str | None = None,
) -> tuple[PrepObservation, list]:
    """从一张备战画面截图读出全部读数,并写进状态容器;画面 op 与画面观察器调的都是这一个函数,识别的底层只有它。
    调用方必须给鼠标已停好的那一帧:本函数不停光标、不截图、不点击。session 为空或传的是历史图 = 没有对局上下文,读数照出但一步都不写(旧图读数写进去会盖掉这一局真值)。
    商店开着时场上阵容/装备三路/晶矿不读、上报跳过(状态里留关店帧的值);返回 (观察载体, 本帧晶矿原始读数),存不存由调用方定。
    有上层画面盖着、合成确认浮层在场、金币说明浮层开着(只影响备战席)的帧,被挡的域不写、不沿用、不对账,状态里留上一次的值
    (规则出处 flow/guards.md「认不出的格子如实上报」);认不出的格子记成未知格照常写入,并经汇点留证。
    认出加候选的人数超过画面上阵人数的帧(人数证据对不上,``deploy_over_count``)上阵两排同被挡帧处置:不写、不沿用、对账收空值。
    :param gold_reread: 金币读到 0 时的重新截图函数,None = 不重读。
    :param confirm_frame: 白厄「可转化」标记没看到时的重新截图函数(隔 0.3 秒调一次,最多 3 次),None = 不复看、按单帧判。
        画面 op 传自己的截图口;画面观察器只对实时帧交 ``capture_now``,历史图不交(读屏只分析传进来的这一帧)。
    :param entry_screen_name: 调用方入口画面判定命中的画面名(画面观察器传自己的 ``screen_name``),None = 没有入口判定,
        商店开没开只看轻段重判;命中「货币战争-备战-开商店」时轻段重判翻转以入口为准(入口是全图 OCR、轻段是裁剪
        识别,同一帧可能只翻转一边,翻转帧会按普通备战帧全读上阵两排,把面板挡住的格子判成未知格写进状态)。
    """
    obs = PrepObservation()
    if is_screen is None:
        # 缺省 = 按框架画面判定直查:框架判定带 ctx(三个参数),绑好再交给按两个参数用的读法
        is_screen = partial(is_screen_direct, ctx)
    if session is not None and not frame_is_live():
        session = None
    # 轻段 → 认一遍:两段读法都在 obs 层(cw_observe_full);这里只编排、只写状态。
    light = cw_observe_full.read_prep_frame_light(
        ctx, screen, marks=not heavy, is_screen=is_screen)
    if entry_screen_name == SHOP_SCREEN_NAME and not light.shop_open:
        # 入口精准命中开商店为准:轻段重判是另一条 OCR 路径(裁剪识别),同一帧可能翻转成 False,
        # 那样会按普通备战帧全读上阵两排,把面板挡住的格子判成未知格写进状态。
        light = replace(light, shop_open=True)
    if heavy:
        obs.reading = cw_observe_full.read_prep_frame(
            ctx, screen, session=session, find_area=find_area, light=light,
            reread_frame=gold_reread)
        light = obs.reading.light
        _store_unknown_slot_evidence(ctx, screen, obs.reading)
    _spheres_raw = light.ores_raw
    # 晶矿读带两帧持存交叉验证(奖励域防幻检):瞬态特效假圆下一帧即消失,不采信;
    # 上一帧原始读数由调用方经 prev_spheres_raw 传入,本帧的经返回值带回,存不存由调用方定
    # (画面 op 存实例属性:CwScreenPrep 每备战环重建 → 跨环不残留,语义 = 环内连续帧)。
    _sph_list = (filter_persistent_ores(_spheres_raw, prev_spheres_raw)
                 if prev_spheres_raw else _spheres_raw)
    obs.shop_open = light.shop_open
    obs.event_overlay = light.event_overlay
    obs.front_occupied = set(light.front_occupied)
    # 后排格数没认出来的帧没算后排占用(读数里是 None):照实留空,下面的人数交叉核对也不做。
    obs.back_occupied = None if light.back_occupied is None else set(light.back_occupied)
    if not heavy:
        return obs, _spheres_raw
    _reading = obs.reading
    obs.substate = _reading.substate
    _st = _reading.read_receipt
    # 备战渠道签名:备战帧观察写入,actor=CwScreenPrep、screen=备战建档名、quality=真读标记。
    # 画面 op 与画面观察器两条路径都用它,写出的行同形。
    _prep_sig = ChannelSig(family='obs', actor='CwScreenPrep',
                           screen='货币战争-备战', mode='read',
                           quality={'bench': 'real_read'})
    # 过门的结果管写入(规则出处 flow/guards.md「认不出的格子如实上报」):被挡的域这一帧不判、不写、不对账、不沿用。
    # 不沿用是因为沿用会把字段的来源改成「沿用」,刚做完的那个动作的对账就被跳过了;状态里留着上一次的值。
    _bench_blocked = _reading.prep_block is not None or _reading.gold_overlay_open
    # 人数证据对不上的帧(认出+候选超过画面上阵人数)上阵两排整帧不采,同被挡帧:不判、不写、不对账
    _rows_read = (not light.shop_open and _reading.prep_block is None
                  and not _reading.deploy_over_count)
    _gs_obs: GameState | None = None
    if session is not None:
        # ===== 上报:把这一帧的读数写进状态容器(写语句只在这里)=====
        _bench_view = _reading.bench_view
        # 直产形态:认出来的就是状态容器形状(备战席 BenchView / 上场位 DeployedView)。读侧仍分排读屏,
        # 落状态容器 = 一次 observe 写 DeployedView(两排同帧合一,视图构造 = kernel deployed_view_of_hits)。
        # 商店开着、被门挡住时不上阵视图 → 传 None 给对账(不覆盖、不报漂移);头像模板未加载 → 换空载体。
        # 判成未知格的槽位(读链挂在读数上的集合;没判的排是 None)在视图里放上场未知格。
        # 进对账前把这一帧认出的左上角件放到上阵读数对应的角色上:认出的格子以读数为准(进失配比对),
        # 没认出的格子留空、由对账续接沿用现账;未知格不带左上角件(未知槽位在视图里由 unknown_unit 覆写)。
        _corner = _reading.corner_equips
        _dep_view_in = (None if not _rows_read or not _reading.portraits_loaded else
                        deployed_view_of_hits(
                            _hits_with_corner('front', _reading.front_hits, _corner),
                            _hits_with_corner('back', _reading.back_hits, _corner),
                            back_capacity=(int(_bk_n)
                                           if (_bk_n := _reading.back_layout_slots)
                                           is not None else None),
                            unknown_front=_reading.front_unknown or (),
                            unknown_back=_reading.back_unknown or ()))
        # 环入口对账(读数与 tracking 漂移是既有 bug 源 → 以实读重置 tracking),统一走
        # 公共 cw_reconcile.reconcile_tracking。空读补成空视图——对账空读可清账,
        # 不是「读失败不覆盖」;没读的域(商店开着或被门挡住时的上场位、被挡的备战席)传 None,不比、不记纠漂。
        from sr_od.application.currency_war.kernel.cw_reconcile import (
            reconcile_tracking,
        )
        _dep_reconcile_in = (None if not _rows_read
                             else (_dep_view_in if _dep_view_in is not None else DeployedView()))
        _wr, _bench_obs, _dep_view = reconcile_tracking(
            session,
            None if _bench_blocked
            else (_bench_view if _bench_view is not None else BenchView()),
            _dep_reconcile_in,
            screen, source='director', ctx=ctx)
        _gs_obs = gs_of_ctx(ctx, session)
        # 备战帧节点锚定:heavy 观察回执携带本帧 plane/round → kernel observe_node_anchor
        # (处置规则 = first_anchor/advance 补推/reanchor/stale_dropped,在 kernel helper);本写点 = 干净备战帧的唯一锚定写点。
        # 读数缺位 = 跳过(禁猜,best-effort 不阻塞观察链)。
        if _st.plane is not None and _st.round_num is not None:
            with contextlib.suppress(Exception):
                # 锚定输入即键:(位面, 轮) 元组直传,调用方零坐标换算。
                # 备战帧锚定 = 位面内全部战斗/奖励节点(含 boss)的唯一 node_pos 观察写端;漏传/错读的越域形态由 kernel 位面在表守卫丢弃。
                observe_node_anchor(
                    _gs_obs,
                    (int(_st.plane), int(_st.round_num)),
                    trigger_screen='货币战争-备战',
                    actor='CwScreenPrep')
        # 备战席观察写端:认出来的就是状态容器视图(占位件 kind 识别期细分,零换形),对账门后随写(星级保旧/装备续接同帧共享)。
        # 空视图 = 失读非全空(overlay 残留/动画帧/识别退化)→ 走 carried 失读保旧值,
        # 禁把「9 槽全空」当 observation 入记录(席空数派生误报 free=9,污染席满决策)。
        if _bench_blocked:
            log.info('[cw][gs] 备战席这一帧被门挡住 → 不写、不沿用(状态里留上一次的值)')
        elif _bench_obs is not None and any(
                s.kind != 'empty' for s in _bench_obs.slots):
            # 合成特效窗门:星爆动画窗(≥2 帧)内 read_star_opt 读旧星,读数物理不可信(reconcile_tracking 防抖同口径)——本帧不写观察,
            # 保 bench 的 logic 逻辑态值。窗的连续时长有上限:门连续命中到了上限的帧不算窗内,照写(判法见 cw_reconcile.is_merge_effect_window)。
            # 逻辑态与实读一致 = 零缺陷行;失配 = 逻辑态 bug 保留证据。
            if _reading.merge_effect:
                log.info('[cw][gs] 合成特效窗内读数不可信 → 本帧观察'
                         '不写(保 logic 逻辑态值,下帧干净帧覆盖)')
            else:
                _gs_obs.observe(_gs_obs.bench, _bench_obs, sig=_prep_sig)
                obs.slots_written['bench'] = True
                # 持续伤害契约观察证实(挂在 bench 整表观察同步点,证实消费本帧观察值):
                # 观察含黑天鹅 && env active && 未证实 → done 封账(不区分来源);观察无 → 零写,猜测态由观察覆盖抹除、下次结算重写(自愈循环)。
                # 特效窗门内/空视图失读帧不写观察 → 本证实同帧不触发,下帧干净帧补证;条件本体在 kernel check_env_dot_grants,写径 = logic 通道(_DOT_HOOK_SIG)。
                check_env_dot_grants(_gs_obs, sig=_DOT_HOOK_SIG,
                                     bench_observation=_bench_obs)
        else:
            _gs_obs.carry(_gs_obs.bench,
                          frame=f'p{_st.plane}-r{_st.round_num}',
                          sig=ChannelSig(
                              family='obs', actor='CwScreenPrep',
                              screen='货币战争-备战', mode='carried'))
        # 上场席位观察写端:读侧分排读屏,落状态容器 = 一次 observe 写 DeployedView(两排同帧合一,换排/重排/容量变化都是单字段整值替换)。
        # 商店开着时上场位未读,跳过不写(保关店帧读到的值);空读(两排全空)= 失读非全空 → carry,禁「全场无人」假观察。
        # 合成特效窗门同 bench:窗内不写(保 logic 逻辑态),不落 carried 假新鲜度;门连续命中到了上限的帧不算窗内,照写。
        if _rows_read:
            _dep_carried_sig = ChannelSig(
                family='obs', actor='CwScreenPrep',
                screen='货币战争-备战', mode='carried')
            _dep_has_units = (_dep_view is not None and any(
                u is not None
                for u in list(_dep_view.front_slots or [])
                + list(_dep_view.back_slots or [])))
            if _dep_view is not None and _dep_has_units:
                if not _reading.merge_effect:
                    _gs_obs.observe(_gs_obs.deployed, _dep_view,
                                    sig=_prep_sig)
                    # 前后排是一起写的(同一个上场位字段),回执按域给时两个键同值
                    obs.slots_written['front'] = obs.slots_written['back'] = True
            else:
                _gs_obs.carry(_gs_obs.deployed,
                              frame=f'p{_st.plane}-r{_st.round_num}',
                              sig=_dep_carried_sig)
        elif not light.shop_open and _reading.deploy_over_count:
            log.info('[cw][gs] 认出+候选的人数超过画面上阵人数 → 上阵两排这一帧'
                     '不写、不沿用(疑遮挡假未知,状态里留上一次的值)')
        elif not light.shop_open:
            log.info('[cw][gs] 上阵两排这一帧被门挡住 → 不写、不沿用(状态里留上一次的值)')
        # 主角光环光标观察写端(备战 heavy 帧顺带读,光环归属标记):取数 = 备战帧读前排头顶蓝标,不点左上角角落;
        # 识别实现 = obs/cw_aura_cursor(与给 agent 看的读数同源),命中才写,读不到不写保旧值。
        # 商店开态牌行盖住前排卡不读光标;合成特效窗闪光盖标记,窗内不写(连续命中到了上限的帧不算窗内)——失读语义与 bench/deployed 写端同族。
        if not _reading.merge_effect and _reading.aura_slot is not None:
            _gs_obs.observe(_gs_obs.aura_slot, _reading.aura_slot,
                            sig=_prep_sig)
        # 备战帧现行链写端:节点行的读数在认一遍里读好(回传 slots),写状态容器在这里(单写者);
        # 逐格映射/写门/基线回填语义见 ``_write_prep_node_chain``。
        _write_prep_node_chain(session, _reading.node_slots,
                               _prep_sig, screen=screen)
        # 装备库存观察写端:owned 采集在认一遍里,写端在这里。全量名单入记录(采集层不丢数据,工具件照录);
        # 失读(None)= 识别域未就绪,不写保现值(宁缺勿造,同 bench 空集守卫族);
        # 装备区读不受合成特效窗影响,无需特效窗门。
        if _reading.owned_hits is not None:
            # 认不出名字的装备(EQUIP_UNKNOWN,只认出角标)没有名字,不进名单;agent 从 extras 的 owned_equips 看得到它。
            _gs_obs.observe(_gs_obs.equips,
                            cw_observe_full.owned_names_of(_reading.owned_hits),
                            sig=_prep_sig)
            if _reading.owned_equip_xy is not None:
                # 装备库存坐标伴随域平行写(同环同 sig,整表覆盖):名 → 格心坐标列表,与名单同一次 read_equips 派生(认一遍的产物双键);
                # 语义/禁写端条款见 gs.owned_equip_xy 字段注释。产物无键(资源未就绪)不写保现值。
                _gs_obs.observe(_gs_obs.owned_equip_xy,
                                _reading.owned_equip_xy,
                                sig=_prep_sig)
            if _reading.owned_equip_cells is not None:
                # 装备栏逐格伴随读数平行写(同环同 sig,整表覆盖):占用格列表(slot/name/名义格心;认不出格名字空串),
                # 与坐标伴随域同一次读、同一个派生入口(obs/cw_observe_full._owned_equip_cells_of);
                # 语义/禁写端条款见 gs.owned_equip_cells 字段注释。产物无键(资源未就绪)不写保现值。
                _gs_obs.observe(_gs_obs.owned_equip_cells,
                                _reading.owned_equip_cells,
                                sig=_prep_sig)
        if _reading.occupied_equips is not None:
            # 穿戴位置观察写端:采集产物 {(row, slot): [件名]} → 状态容器键
            # 'front:1' 形态(tuple 键 JSON 序列化不安全);失读
            # None 不写保现值(同 owned 守卫族,宁缺勿造)。
            _gs_obs.observe(
                _gs_obs.occupied_equips,
                {f'{row}:{int(slot)}': list(names)
                 for (row, slot), names
                 in _reading.occupied_equips.items()},
                sig=_prep_sig)
        # 声明入队/过期电平检查:判定点固定在数字类读数的回执之后、spheres 写前
        # (次序硬约束 = 入队完成先于同帧 spheres 写,接反则位面首帧新现生成时声明未入队,之后无新现即永不附着)。
        # 电平规则本体在 kernel(check_ore_declared_level),本点只接入调用;node 未锚定 = 函数内自跳过(下一 heavy 帧兜住)。
        check_ore_declared_level(_gs_obs, hook_sig=_ORE_HOOK_SIG)
        # 晶矿点击目标观察写端:空读照写 count=0——空读 = 真无晶矿,跳写会留上一帧残留假晶矿坐标喂进点击载荷(幽灵晶矿);
        # 商店开着时奖励区被牌行盖住、没读晶矿,跳过不写(照写会把已有晶矿清掉);两帧持存防抖已在 _sph_list 现读链完成,本点只做形态搬运。
        # 写一律过挂接入口,禁第二写径:容差配对轨迹继承/声明出队生成/消失清洗都在入口逐帧判定,散写即身份键漂移(正本 = flow/projection_contract.md §2 晶矿附着节)。
        if not light.shop_open:
            _sph_pts = tuple((color, int(p.x), int(p.y), int(r))
                             for color, p, r in _sph_list)
            report_spheres_observed(
                _gs_obs,
                OreSight(
                    count=len(_sph_pts),
                    colors=tuple(dict.fromkeys(
                        c for c, _p, _r in _sph_list)),
                    points=_sph_pts),
                obs_sig=_prep_sig, hook_sig=_ORE_HOOK_SIG, evidence='')
        # 惊喜盒板件 ⏳N 读数观察写端:检测→上报经写入口单一写径,读到数字才整条替换写,读不到 → no-op 零写(域原值与 pending_item_opens 逻辑态保持,纯旁路留证)。
        # 检测异常 = 本帧无样本不上报(认一遍里按空读数处理);evidence 必须非空——空串经 observe 转 None 后 prov 无行,校准时间线失效。
        # 序位注记取本帧 node 现值;未锚定用 0,仅作 evidence 面注记(判读可辨「未知」档)。
        _gb_node = _gs_obs.node.value
        _gb_plane = (int(_gb_node.plane)
                     if _gb_node is not None
                     and _gb_node.plane is not None else 0)
        _gb_round = (int(_gb_node.round_num)
                     if _gb_node is not None
                     and _gb_node.round_num is not None else 0)
        report_giftbox_sight_observed(
            _gs_obs, _reading.giftbox, sig=_prep_sig,
            evidence=f'giftbox#p{_gb_plane}-r{_gb_round}')
        # 溢出告警观察写端:横幅 = 游戏侧权威信号(出战被游戏忽略的处理门,策略消费 = mandate 溢出门强收窄);
        # 溢出位 SIFT = 入位对象身份旁路(CwActionSellBenchParam 溢出分支;缺读 '' = 未识别,分支降级槽留空等下帧)。
        # 两读独立;横幅在场 = 唯一门语义,身份只作 tracked 闭合不作门。
        _gs_obs.observe(_gs_obs.overflow_warning, _reading.bench_overflow,
                        sig=_prep_sig)
        _gs_obs.observe(_gs_obs.overflow_card, _reading.overflow_card,
                        sig=_prep_sig)
        # 奇兽花园横幅观察写端(obs/cw_chimera_banner_obs 读数):出现条件 = 奇兽花园 3 档并完成首次招聘,
        # 横幅不在场的帧报 present=False 的字典;值 None = 没读/画面档缺区域,不写保现值(observe 拒 None,门在调用侧)。
        if _reading.chimera_garden is not None:
            _gs_obs.observe(_gs_obs.chimera_garden, _reading.chimera_garden,
                            sig=_prep_sig)
    # 盗火行者「可转化」标记定值(识别 = obs/cw_convert_marker,与给 agent 看的读数同源):只有白厄在场上才有读数。
    # 看到就算在;没看到时本节点已确认过「不在」才算不在,否则重新截图复看(标记会闪)。
    # 有没有对局上下文都定值:给 agent 看的读数同样要避开标记闪暗的那一帧;定下的值写回读数,有对局上下文才写进状态容器。
    if _reading.convert_marker is not None:
        _cm_tag = f'p{_st.plane}-r{_st.round_num}'
        _cm_field = None if _gs_obs is None else _gs_obs.phainon_convert_ready
        # 位面或轮次没读到时节点标签对不上号,旧值不能当作「本节点已确认过」
        _cm_prior = ((None, None) if (_cm_field is None or _st.plane is None
                                      or _st.round_num is None)
                     else (_cm_field.value, _cm_field.evidence))

        def _reread_marker() -> bool | None:
            time.sleep(cw_convert_marker.CONFIRM_INTERVAL_S)
            try:
                return cw_convert_marker.reread_seen(confirm_frame(), _reading.convert_marker)
            except Exception:   # noqa: BLE001  重新截图可能失败:这一帧按没看成,交给复看规则
                return None

        _cm_final = cw_convert_marker.resolve_marker_seen(
            _reading.convert_marker,
            reread=_reread_marker if confirm_frame is not None else None,
            node_tag=_cm_tag, prior=_cm_prior)
        obs.reading = replace(obs.reading, convert_marker=_cm_final)
        if _cm_field is not None:
            _gs_obs.observe(_cm_field, _cm_final.seen, sig=_prep_sig,
                            evidence=cw_convert_marker.evidence_of(_cm_tag))
    if light.shop_open:
        return obs, _spheres_raw
    # cap/双源审计:上限和上场人数取数字类读数的回执(过了双帧确认门的值;
    # 没过门的那一帧是空,这一帧不做这两项审计)。商店开着时不读部署数与前后排占用,
    # 上方已早退。
    cap = _st.deploy_cap
    _audit_level = _st.level
    # 观察冲突审计:财富宝钻官方效果「拥有即可使团队规模上限+1,无论是否被角色穿戴」可叠加(宝钻数 = cap−level)。
    # cap < level → 不可能(读错/毒化)→ 保留证据;
    # cap ≥ level → 合法(cap>level = 宝钻叠加,debug 记宝钻数)。
    if cap is not None and _audit_level is not None \
            and cap < _audit_level:
        from sr_od.application.currency_war.kernel.cw_observe import (
            obs_conflict,
        )
        obs_conflict('deploy_cap_vs_level', _audit_level, cap, screen,
                     verdict=('留证-cap<level不可能(cap或level读错;'
                              '处理:看截图读「区域-部署数」X/Y 原文核 X>Y guard '
                              '是否该拒,level 查 XP 反推是否一致;'
                              '确认 reader 缺陷则修 read_deploy_cap/level 守卫;'
                              '单次按 OCR 噪声忽略,复现 ≥3 次才排期)'),
                     source='paddle_cap')
    elif cap is not None and _audit_level is not None:
        # cap>level(宝钻叠加)不只是经济信息:公式「后台格数 = 6+(cap−level)」使 cap 差直接驱动布局选档(cw_back_layout.select_back_layout)。
        # cap==level 是常态(无宝钻),别打「宝钻×0」误导判读;仅真叠加(cap>level)才记。
        if cap > _audit_level:
            log.debug('[cw][obs] cap=%d(宝钻×%d 叠加,合法;后排扩展 +%d 格)',
                      cap, cap - _audit_level, cap - _audit_level)
    dep_n = _st.deploy_count
    # deployed 总数双源交叉核对(同帧全齐):paddle X(读 deployed_count) vs CV 占用(front+back)。
    # board 的 X 是「该阵营在场人数」非「角色数」——一个角色贡献多阵营(如藿藿=仙舟+治疗),
    # board_sum 系统性 ≥ 部署数,board 给不出角色数 → 移出交叉核对,保持双源(paddle X vs CV 占用)。
    # 后排格数没认出来的帧没有后排占用,不做(按别的槽位表硬算会留下假的分歧);前后排被门挡住的帧占用读数不可信,也不做。
    if dep_n is not None and obs.back_occupied is not None and _rows_read:
        _cv_occ = len(obs.front_occupied) + len(obs.back_occupied)
        # 双源分歧裁决走仲裁注册面(注册键 deployed_count:计数类取低值 + spread>1 告警带),证据行/分键仍在此处按键发出。
        # cap 随读数传入 = 超限态裁决输入(paddle X > cap,光环持有者额外占用 → 不取低值)。
        from sr_od.application.currency_war.obs.cw_arbitration import (
            arbitrate,
        )
        _value, _verdict, _divergent = arbitrate(
            'deployed_count',
            {'paddle_x': dep_n, 'cv_occupied': _cv_occ, 'cap': cap})
        if _divergent:
            from sr_od.application.currency_war.kernel.cw_observe import (
                obs_conflict,
            )
            obs_conflict('deployed_count_2src',
                         {'paddle_x': dep_n, 'cv_occupied': _cv_occ},
                         'spread>1', screen,
                         verdict=('留证-双源分歧(处理:看截图数前排+后排占用实数,'
                                  '与 paddle X 对拍;哪源对修哪源——paddle 对→CV '
                                  '阈值/遮挡误漏,CV 对→X/Y 拆框;'
                                  '消费侧板满门已按取低值仲裁'
                                  '(cw_observation.arbitrate_deployed_count);'
                                  '单次按噪声忽略,同局 ≥3 次排期修)'),
                         source='director_heavy')
    return obs, _spheres_raw


def _store_unknown_slot_evidence(
        ctx: SrContext, screen: MatLike,
        reading: cw_observe_full.PrepFrameReading) -> None:
    """未知格留证:按读数的 ``unknown_evidence`` 逐格存一张卡面裁片和一张整帧,经汇点
    ``cw_shot_unique`` / ``cw_shot``(实时帧才落盘,历史图不写;规则出处 flow/guards.md「认不出的格子如实上报」)。
    裁片取画面档里那一格的矩形,每边不加余量;整帧同名覆盖,每一格只留最新一张。文件名里各域的中文名同对账证据行。
    哪一格这一帧该留证、同一格隔多久再留,由读链算(``UNKNOWN_SLOT_EVIDENCE_INTERVAL``),这里只存;
    合成特效窗内和被门挡住的域读链不列进名单。存不下不阻塞观察链。
    """
    if not reading.unknown_evidence:
        return
    try:
        from sr_od.application.currency_war.kernel.cw_observe import (
            cw_shot,
            cw_shot_unique,
        )
        from sr_od.application.currency_war.kernel.cw_reconcile import (
            _ROW_CN,
        )
        from sr_od.application.currency_war.obs.cw_back_layout import (
            _LAYOUT_PREFIX,
            back_row_slot_rects_ctx,
        )
        from sr_od.application.currency_war.obs.cw_identity_obs import (
            _ctx_slots,
        )
        back_n = reading.back_layout_slots
        rects: dict[str, dict[int, Rect]] = {
            'bench': dict(_ctx_slots(ctx, '备战栏', 9)),
            'front': dict(_ctx_slots(ctx, '前排', 4)),
            'back': (dict(back_row_slot_rects_ctx(ctx, _LAYOUT_PREFIX[back_n]))
                     if back_n in _LAYOUT_PREFIX else {}),
        }
        for domain, slot in reading.unknown_evidence:
            rect = rects.get(domain, {}).get(slot)
            if rect is None:
                continue
            where = f'{_ROW_CN[domain]}{slot}'
            cw_shot_unique(screen[rect.y1:rect.y2, rect.x1:rect.x2],
                           f'unknown_slot_{where}')
            cw_shot(screen, f'unknown_slot_frame_{where}')
    except Exception as e:   # noqa: BLE001  留证 best-effort,不阻塞观察链
        log.warning(f'[cw][prep] 未知格留证失败(不阻塞观察): {e!r}')


# ===== 节点行观察消费位(归位:识别零新增,写点自商店域迁入)=====

#: 未识别节点图标采集防抖(idx → 上次采集时刻)。module-level 常量:画面 op 每轮重建、实例属性跨环零存活,
#: 300s 窗靠它跨环存活(同 idx 每环各采一张;内容哈希对帧微变不设防)。
_NODE_ICON_SHOT_TS: dict[int, float] = {}


def store_plane_table(sess, seq: list[str], plane: int | None) -> bool:
    """开局槽序表的**每位面首帧**写入:write-once 会让 P1 的 9 槽表整局滞留,P2 的 7 槽真值永不落盘 → 本位面轮数消费口全读错(表「在」但是错的)。
    按 ``plane_node_table_plane`` 锚定,位面变更即重写(同位面多次 probe 不覆写);同时 append ``plane_lengths_seen``(位面长度真值序列)。
    返回是否写入(供调用方记日志);纯簿记写入,无画面依赖。
    """
    if not seq or plane is None:
        return False
    from sr_od.application.currency_war.kernel.cw_game_state import game_state_of
    _nb = game_state_of(sess).node_books
    if _nb.plane_node_table_plane == plane:
        return False
    _nb.plane_node_table = list(seq)
    _nb.plane_node_table_plane = plane
    if _nb.plane_lengths_seen is None:
        _nb.plane_lengths_seen = []
    _nb.plane_lengths_seen.append(len(seq))
    return True


def _full_plane_seq(slots_sorted: list, plane: int | None,
                    seqs: dict[int, tuple[str, ...]] | None
                    ) -> tuple[list[str] | None, str | None]:
    """一排槽(按槽序)→ 完整槽序表,不变量 = 表在场即完整(格数对、尾位 boss)。
    返回 (表, None);拼不完整 → (None, 跳写原因)。三关:
    ① 中间格(除最右一格,含当前格)类型全有;② 格数 = 本位面模型表长度
    (node_sequence_of(plane, seqs),seqs = 场字段,None 按默认表;只此模型表取不到才免,
    漏检一个中间圆会写出左移一位的表,头像命中也不豁免);③ 最右格是首领:
    头像命中,或格数 = 模型表长度(位置先验;模型表取不到时只剩头像一条路)。"""
    if len(slots_sorted) < 2:
        return None, f'行格数不足(n={len(slots_sorted)})'
    _holes = [s.idx for s in slots_sorted[:-1] if not s.node_type]
    if _holes:
        return None, f'中间格未认出类型 idx={_holes}'
    try:
        _model_len: int | None = len(node_sequence_of(plane, seqs))
    except Exception:   # noqa: BLE001  位面未知 / 序列表缺该位面 → 模型表取不到
        _model_len = None
    if _model_len is not None and len(slots_sorted) != _model_len:
        return None, f'格数 {len(slots_sorted)} 与模型表长度 {_model_len} 不一致'
    _last = slots_sorted[-1]
    if _last.boss is None and _model_len is None:
        return None, '尾格未认出首领头像且模型表取不到,首领位无从佐证'
    return [s.node_type for s in slots_sorted[:-1]] + ['boss'], None


def _capture_unrecognized_node_icons(screen: MatLike, slots: list,
                                     node_row_rect: tuple[int, int, int, int]) -> None:
    """未识别图标采集(版本前哨):未来格的图标在官方图标库里对不上任何一个 → 裁图标存盘(内容哈希去重);仅 upcoming 槽。
    RGB 裁剪存盘(颜色信息保留,模板同样 RGB)。同 idx 300s 时间窗防抖——内容哈希防不住备战帧微变(光标/金币动画/抗锯齿 → 哈希必新),同 idx 每帧重采刷屏。
    库里对得上的图标(菱形、茶歇)icon 非空,不算未识别,不采。
    """
    import time as _time

    from sr_od.application.currency_war.kernel.cw_observe import cw_shot_unique
    icon_r = 24   # 采集分析窗(比识别取样的圆略大,多留上下文)
    x0, y0, x1, y1 = node_row_rect
    row = screen[y0:y1, x0:x1]
    now = _time.monotonic()
    last_idx = max(s.idx for s in slots) if slots else -1
    for s in slots:
        if s.state != 'upcoming' or s.icon is not None or s.idx == last_idx:
            continue   # 最右一格是首领头像,本来就不是图标,不采
        if now - _NODE_ICON_SHOT_TS.get(s.idx, 0.0) < 300:
            continue   # 同 idx 时间窗内已采过(帧微变哈希必新,内容哈希去重失效;module-level 跨环存活)
        yc0, yc1 = max(0, s.cy - icon_r), s.cy + icon_r
        xc0, xc1 = max(0, s.cx - icon_r), s.cx + icon_r
        fn = cw_shot_unique(row[yc0:yc1, xc0:xc1], f'node_unknown_{s.idx}')
        if fn:
            _NODE_ICON_SHOT_TS[s.idx] = now
            log.info(f'[cw-director][nodeseq] 未识别图标 idx={s.idx} 最像的匹配距离='
                     f'{s.icon_dist if s.icon_dist is None else round(s.icon_dist, 3)} → 采 {fn}')


def _write_prep_node_chain(session: object, slots: list | None,
                           sig: ChannelSig,
                           screen: MatLike | None = None) -> None:
    """备战帧现行链写端 + 节点行观察消费位(slots 由认一遍读好回传,识别零新增)。
    依次落三件:未识别图标采集(300s 防抖;screen 缺席 = 跳过,离线/测试零 IO)、槽序表只在位面第 1 轮的对齐帧写(含 plane_lengths_seen;之后的帧跳过,要写就写完整的:格数与模型表长度一致〔模型表取不到才免〕、尾位补 boss、中间格未认出该帧不写)、节点台账按位合并(守卫 = 轮位对齐门 + 环境宽限窗关)。
    台账写受窗关守卫,链写不设变异窗门——窗内错读由现行链整帧覆盖自愈 + diff 两帧门拦误报;纯观测写点,异常不阻塞观察链。
    """
    if not slots:
        # 读器非 clean 备战帧空转守卫随迁(模板未加载 / 圆数不足 → 跳过等下轮)。
        log.info('[cw-director][nodeseq] skip(模板未加载 / 非 clean 备战帧)')
        return
    _sorted_slots = sorted(slots, key=lambda s: s.idx)

    def _seg(s) -> str:
        """一格的概要片段;认出首领的格子带 ``[boss=名/好匹配数]``(``boss_good`` 是 None 时只打名),
        名册 23 家的名字里没有斜杠、方括号、逗号,拼完整行仍能按逗号拆格。"""
        text = f'{s.idx}:{s.state}:{s.node_type}' + (f'({s.icon_dist:.1f})' if s.icon_dist else '')
        if s.boss is not None:
            text += f'[boss={s.boss}' + (f'/{s.boss_good}' if s.boss_good is not None else '') + ']'
        return text

    _summary = ', '.join(_seg(s) for s in _sorted_slots)
    log.info(f'[cw-director][nodeseq] n={len(slots)} | {_summary}')
    if screen is not None:
        try:
            from sr_od.application.currency_war.obs.cw_node_reader import NODE_ROW_RECT
            _capture_unrecognized_node_icons(screen, slots, NODE_ROW_RECT)
        except Exception:   # noqa: BLE001  采集 best-effort,不阻塞观察链
            pass
    # 槽序表写点(只在位面第 1 轮的对齐帧写入,write-once-per-plane 守卫在 store_plane_table 内):
    # 走过格类型恒空,中段帧拼出来的是从当前轮开始、尾部被截掉的表,一律不写;对齐判法与下方台账写点同口径。
    # 表要写就写完整的(不变量:格数对、尾位 boss):中间格有没认出的、格数与本位面模型表
    # 长度不一致(头像命中也不豁免,漏检中间圆会写出左移的表;模型表取不到才免)→ 本帧不写,
    # 轮 1 后续帧再试;一直写不成就无表走回退。
    try:
        _gs = game_state_of(session)
        _nd_now = _gs.node.value
        _plane_now = (_nd_now.plane if _nd_now is not None else None)
        _table_cur = next((s for s in _sorted_slots if s.state == 'current'), None)
        _table_ok = (_table_cur is not None
                     and _nd_now is not None and _nd_now.round_num
                     and _table_cur.idx == int(_nd_now.round_num) - 1
                     and _table_cur.idx == 0)
        if _table_ok:
            _seq, _skip = _full_plane_seq(
                _sorted_slots, _plane_now, _gs.node_seq_by_plane.value or None)
            if _skip is None:
                if store_plane_table(session, _seq, _plane_now):
                    log.info('[cw-director][nodeseq] 槽序表存 p%s %d 槽:%s',
                             _plane_now, len(_seq), _seq)
            else:
                log.debug('[cw-director][nodeseq] 槽序表本帧不写(%s),位面第 1 轮'
                          '后续帧再试;一直写不成就无表走回退', _skip)
        else:
            log.debug('[cw-director][nodeseq] 槽序表跳过(当前格 idx=%s 轮数=%s,'
                      '只在位面第 1 轮的对齐帧写入)',
                      None if _table_cur is None else _table_cur.idx,
                      None if _nd_now is None else _nd_now.round_num)
    except Exception:   # noqa: BLE001  观测写点 best-effort,不阻塞观察链
        pass
    _chain = build_prep_node_chain(session, slots)
    if _chain is None:
        return
    try:
        from sr_od.application.currency_war.kernel.cw_exec_state import (
            get_node_ledger,
            ledger_update_plane,
        )
        from sr_od.application.currency_war.kernel.cw_game_state import (
            maybe_emit_chain_diff,
        )
        gs = game_state_of(session)
        report_screen_prep_obs(gs, CwScreenPrepObs(node_path_chain=_chain),
                               sig=sig)
        ledger = get_node_ledger(session)
        # 台账写点·备战行源(遥测观测面):读数按位合并进权威表(槽 idx 0-based = 该位面第 idx+1 轮,与台账 seq 下标同基);
        # 合并语义 = None 位保旧,past 槽 None 不覆盖历史非 None 读数。
        # 守卫:轮位对齐门(检测圆漏检 → 槽枚举左移的错位帧拒写)+ 环境宽限窗(变异窗内不写,窗关判定在下方关窗之前评估)。纯观测写入,失败不阻塞观察链。
        if ledger is not None:
            try:
                _align_cur = next(
                    (s for s in _sorted_slots if s.state == 'current'), None)
                _align_ok = (
                    _align_cur is not None
                    and _nd_now is not None and _nd_now.round_num
                    and _align_cur.idx == int(_nd_now.round_num) - 1)
                _ledger_seq = [s.node_type for s in _sorted_slots]
                if (_plane_now and _ledger_seq and _align_ok
                        and ledger.env_grace_until <= time.monotonic()):
                    _lchanged = ledger_update_plane(
                        session, int(_plane_now), _ledger_seq, 'prep_row')
                    if _lchanged:
                        log.info('[cw-director][nodeseq] 台账落账 p%d(prep_row):%s',
                                 _plane_now, _ledger_seq)
            except Exception:   # noqa: BLE001  台账合并 best-effort
                pass
        was_open = (ledger is not None
                    and ledger.env_grace_until > time.monotonic())
        if ledger is not None:
            ledger.env_grace_until = 0.0
        # 链 diff 触发(窗内豁免清候选,窗关后按两帧确认补比对)
        maybe_emit_chain_diff(gs, snapshot=False,
                              in_mutation_window=was_open, sig=sig)
    except Exception:   # noqa: BLE001  观测写点 best-effort,不阻塞观察链
        pass


def capture_now(ctx: SrContext) -> MatLike | None:
    """现在重新截一帧(不动鼠标、不点击);截不到 → None。给需要复看的读数用。"""
    return ctx.controller.screenshot()[1]


# ===== 画面观察器:analyze_screen 在备战家族画面上写状态的入口 =====
# 回执的形状、取对局上下文、原因的先后在 cw_screen_observer(各画面共用)。


class BattlePrepObserverBase(CwScreenObserverBase[PrepObservation]):
    """备战家族画面的观察器基类:子类共用本类,各设 ``screen_name`` 和 ``extras_doc``。
    类名以 ``Base`` 结尾——观察器扫描器不登记以 ``Base`` 结尾的类,本类不是运行单元。
    analyze_screen 精准命中后调 observe_prep_screen 一次,从读数拼出给 agent 看的结果;商店开着命中的就是开商店画面,走 BattlePrepShopOpenObserver。
    回执里另给这一帧写进状态的未知格子号、这一帧没写的域(``unknown_slots_of``)。
    与画面 op 的入口观察不同,本观察器不点击(入口清场/收店探针不做,弹窗由调用方处置完再读)、不停光标(analyze_screen 截图前已做)。
    也不做只有 bot 决策入口才消费的步骤:接管探针/补采、合成浮层上报、帧代次标注、晶矿两帧持存过滤、金币为 0 的重读、进首次备战前的就绪等待。
    """

    #: 给 agent 看的字段说明(键集 = ``extras_of`` 返回的键集)。
    extras_doc: dict[str, str] = cw_observe_full.PREP_EXTRAS_DOC

    def read_and_report(
        self, ctx: SrContext, image: MatLike, session: StrategySession | None,
    ) -> PrepObservation:
        """调 :func:`observe_prep_screen` 一次(完整读),返回观察载体(这一帧的全部读数在它的 ``reading`` 上)。

        白厄「可转化」标记的复看按帧来源分:实时帧(``analyze_screen`` 自己截的当前画面)交重新
        截图的函数,标记没看到时底层复看;传的是历史图就不交——读屏只分析传进来的这一帧,不回抓
        实时窗口。区分用 ``frame_is_live()``:后端 analyze 对传图路径整段套 ``offline_frame()``,
        实时分支不套(缺省实时),口径同 ``obs/cw_observation.py::_reread_frame`` 的守卫。
        """
        obs, _ = observe_prep_screen(
            ctx, image, heavy=True, session=session,
            entry_screen_name=self.screen_name,
            find_area=lambda screen, screen_name, area_name:
                find_area(ctx, screen, screen_name, area_name),
            is_screen=lambda screen, screen_name:
                is_screen(ctx, screen, screen_name),
            prev_spheres_raw=None, gold_reread=None,
            confirm_frame=partial(capture_now, ctx) if frame_is_live() else None)
        return obs

    def extras_of(self, obs: PrepObservation) -> dict:
        """把这一帧的读数拼成给 agent 看的结果(备战家族里商店关着的画面:全部键)。"""
        return cw_observe_full.prep_extras_of(obs.reading, full_read=True)

    def unknown_slots_of(
            self, obs: PrepObservation) -> dict[str, list[int] | None] | None:
        """备战家族画面的未知格子号,给回执用(规则出处 flow/guards.md「认不出的格子如实上报」)。
        三个键恒在。这一帧写进了对局状态的域给格子号列表(没有未知格是空列表),没写的域给 None:
        商店开着(只有上阵两排,被面板挡住没读)、被门挡住、读成全空、合成特效窗内(连续命中到了上限的帧不算)、
        认出加候选的人数超过画面上阵人数(只有上阵两排,本帧不采)、头像模板没加载、没有对局上下文、传的是历史图;
        后排另加后排格数没认出来。
        哪几格认不出、哪一排这一帧没写进状态,没有对局上下文、合成特效窗内时看读数里的 kind。
        [索引定义] 槽号 = 域内 1 基物理槽号(备战席 1..9、前排 1..4、后排 1..当帧格数);取值时机 = 本帧写入口(观察载体的
        slots_written)和本帧读数。"""
        reading = obs.reading
        if reading is None:
            return {'bench': None, 'front': None, 'back': None}
        written = obs.slots_written
        return {
            'bench': (sorted(i for i, s in enumerate(reading.bench_view.slots, 1)
                             if bench_slot_is_unknown(s))
                      if written['bench'] else None),
            'front': (sorted(reading.front_unknown)
                      if written['front'] and reading.front_unknown is not None else None),
            'back': (sorted(reading.back_unknown)
                     if written['back'] and reading.back_unknown is not None else None),
        }


class BattlePrepObserver(BattlePrepObserverBase):
    """普通备战画面(``货币战争-备战``)的观察器。"""

    screen_name: str = '货币战争-备战'


class BattlePrepSkipObserver(BattlePrepObserverBase):
    """免战备战画面(``货币战争-备战-免战``,出战按钮被「跳过」替换)的观察器。"""

    screen_name: str = '货币战争-备战-免战'
    extras_doc: dict[str, str] = {
        **cw_observe_full.PREP_EXTRAS_DOC,
        'state_note': cw_observe_full.PREP_VARIANT_STATE_NOTES['货币战争-备战-免战'],
    }


class BattlePrepSelectHeroObserver(BattlePrepObserverBase):
    """选择主角形态的备战画面(``货币战争-备战-选择主角`)的观察器。"""

    screen_name: str = '货币战争-备战-选择主角'
    extras_doc: dict[str, str] = {
        **cw_observe_full.PREP_EXTRAS_DOC,
        'state_note': cw_observe_full.PREP_VARIANT_STATE_NOTES['货币战争-备战-选择主角'],
    }


class BattlePrepTeaNoticeObserver(BattlePrepObserverBase):
    """茶歇预告形态的备战画面(``货币战争-备战-茶歇预告`)的观察器。"""

    screen_name: str = '货币战争-备战-茶歇预告'
    extras_doc: dict[str, str] = {
        **cw_observe_full.PREP_EXTRAS_DOC,
        'state_note': cw_observe_full.PREP_VARIANT_STATE_NOTES['货币战争-备战-茶歇预告'],
    }


class BattlePrepShopOpenObserver(BattlePrepObserverBase):
    """开商店的备战画面(``货币战争-备战-开商店``)的观察器:调同一个底层函数。

    给 agent 看的结果省掉被商店面板挡住的键(上阵两排、上场人数、血量、右侧装备栏这些),多给
    商店牌、刷新概率、刷新钮免费次数三个键。
    """

    screen_name: str = SHOP_SCREEN_NAME
    extras_doc: dict[str, str] = cw_observe_full.SHOP_OPEN_PREP_EXTRAS_DOC

    def extras_of(self, obs: PrepObservation) -> dict:
        return {**cw_observe_full.prep_extras_of(obs.reading, full_read=False),
                **cw_observe_full.shop_open_extras_of(obs.reading)}
