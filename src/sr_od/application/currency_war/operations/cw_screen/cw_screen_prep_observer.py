"""备战画面的观察函数与画面观察器:从一张截图读出全部读数,并写进状态容器。

模块级函数 :func:`observe_prep_screen`——画面 op(``CwScreenPrep._observe``,同目录
cw_screen_prep.py)与画面观察器(``analyze_screen`` 在备战家族画面上写状态的入口)都调
它:两边写状态走的是同一段代码,写出的行同形。

画面观察器(模块末尾,基类 :class:`BattlePrepObserverBase` 下四个子类,一个画面一个)——
公共包 ``ScreenObserver`` 契约在备战家族画面上的实现。``analyze_screen`` 画面精准命中
后按画面名取它调:它判这一帧该不该写、调 :func:`observe_prep_screen`、出一份回执。

住在这个目录而不住 ``obs/`` 的理由:``obs/`` 的模块只回答「读到什么、可不可信」,
不持有「写进哪个容器的哪一段」的编排;这段编排与画面 op 同住一个目录。
导入方向只有一个——画面 op 的模块导入本模块,本模块不导入画面 op 的模块。
"""
from __future__ import annotations

import contextlib
import time
from collections.abc import Callable
from typing import TYPE_CHECKING

from cv2.typing import MatLike

from one_dragon.base.screen import screen_utils
from one_dragon.base.screen.screen_observer import ScreenObserver
from one_dragon.base.screen.screen_utils import FindAreaResultEnum
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_env_grants import (
    check_env_dot_grants,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    BenchView,
    ChannelSig,
    DeployedView,
    OreSight,
    deployed_view_of_hits,
    game_state_of,
    gs_of_ctx,
    mcp_write_path,
    observe_node_anchor,
)
from sr_od.application.currency_war.kernel.cw_obs_core import (
    PREP_FAMILY_SCREENS,
    SHOP_SCREEN_NAME,
    gold_info_overlay_open,
    is_prep_like_frame,
    stop_hook_fired_on,
)
from sr_od.application.currency_war.kernel.cw_ore_channel import (
    check_ore_declared_level,
    report_giftbox_sight_observed,
    report_spheres_observed,
)
from sr_od.application.currency_war.kernel.cw_overlay_registry import (
    derive_decision,
)
from sr_od.application.currency_war.kernel.cw_prep_actions import (
    PrepObservation,
)
from sr_od.application.currency_war.kernel.cw_screen_report.prep import (
    CwScreenPrepObs,
    report_screen_prep_obs,
)
from sr_od.application.currency_war.obs.currency_war_cv import slot_occupied
from sr_od.application.currency_war.obs.cw_aura_cursor import (
    read_front_aura_slot,
)
from sr_od.application.currency_war.obs.cw_identity_obs import (
    ensure_portrait_templates,
    find_giftbox_sight,
    read_ore_sights,
)
from sr_od.application.currency_war.obs.cw_observation import (
    build_prep_node_chain,
    read_deploy_cap,
    read_deployed_count,
)
from sr_od.application.currency_war.prep_actions import row_area_centers
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.operations.sr_operation import SrOperation

if TYPE_CHECKING:
    from one_dragon.base.screen.screen_info import ScreenInfo
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )
    from sr_od.context.sr_context import SrContext

#: 晶矿奖励通道挂接写 sig(live 侧;详设 ore-reward-channel §5 sig 形态:
#: logic_hook 族 = 观察 op 内流程 hook 的逻辑写,非动作 op 上报):
#: 声明入队/过期/消费与附着 rekey/生成/清洗全部挂接写共用,组标识恒
#: 'prep:ore-channel'(判读面按组过滤本通道全部写行)。
_ORE_HOOK_SIG: ChannelSig = ChannelSig(
    family='logic_hook', actor='CwScreenPrep', group_id='prep:ore-channel')

#: 持续伤害契约观察证实写 sig(live 侧;T-28 设计稿 §2.2):logic_hook
#: 族 = 观察 op 内流程 hook 的逻辑写(先例 = _ORE_HOOK_SIG 同族——obs
#: 族 sig 进写通道即炸渠道族校验),组标识 'prep:env-dot'(判读面按组
#: 过滤本通道全部写行)。
_DOT_HOOK_SIG: ChannelSig = ChannelSig(
    family='logic_hook', actor='CwScreenPrep', group_id='prep:env-dot')


def observe_prep_screen(
    ctx: SrContext,
    screen: MatLike,
    *,
    heavy: bool,
    session: StrategySession | None,
    find_area: Callable[[MatLike, str, str], bool],
    prev_spheres_raw: list | None = None,
    gold_reread: Callable[[], MatLike] | None = None,
) -> tuple[PrepObservation, list]:
    """从一张备战画面截图读出全部读数,并写进状态容器。

    画面 op 与画面观察器(``analyze_screen`` 在备战家族画面上写状态的入口)都调它:
    规范里「画面 op 观察节点里『读屏 + 写入』那一段」就是本函数,两条路径同一段代码。

    调用方必须保证给的是鼠标已停好的那一帧:本函数不停光标、不截图、不点击。
    读数函数在实时帧上的自己重读(金币稳定门等)照常做,不在此限。

    轻段(每次都做,现读):晶矿、商店开态、事件 overlay、前后排占用;
    重段(``heavy``)::func:`observe_full` 全量识别之后的全部写入——备战席、场上阵容、
    主角光环光标、节点行、装备三路、晶矿、惊喜盒、溢出告警、两项审计。
    ``session`` 为空(局外)时只产观察载体,不写状态容器。

    Args:
        ctx: 运行上下文。
        screen: 画面(RGB,1920×1080),调用方已停好光标的那一帧。
        heavy: 是否做重段。
        session: 对局 session;``None`` = 局外。
        find_area: 按画面档找区域的判定 ``(screen, screen_name, area_name) -> 是否找到``。
            画面 op 传它自己的 ``round_by_find_area(...).is_success``(模拟后端的改道
            保留在那边);不经 op 实例的调用方传按画面档直查的函数。
        prev_spheres_raw: 上一帧的晶矿原始读数,给两帧持存过滤用;``None`` = 不过滤。
        gold_reread: 重新截图的函数(返回 RGB 画面),商店开着且金币读到 0 时用;
            ``None`` = 不重读。

    Returns:
        ``(观察载体, 本帧的晶矿原始读数)``。晶矿原始读数存不存、存在哪,由调用方定。
    """
    obs = PrepObservation()
    # 轻:晶矿/箱/典籍/overlay/占用(每步现读)
    # 晶矿读带两帧持存交叉验证(奖励域防幻检):瞬态特效假圆下一帧
    # 即消失,不采信;上一帧原始读数(含黑名单过滤)由调用方经
    # prev_spheres_raw 传入,本帧的经返回值带回,存不存由调用方定
    #(画面 op 把它存在实例属性上:跨步存活,CwScreenPrep 每备战环重建
    # → 跨环不残留,语义 = 环内连续帧)。
    from sr_od.application.currency_war.obs.cw_identity_obs import (
        filter_persistent_ores,
    )
    _spheres_raw = read_ore_sights(ctx, screen)
    _prev_spheres = prev_spheres_raw
    _sph_list = (filter_persistent_ores(_spheres_raw, _prev_spheres)
                 if _prev_spheres else _spheres_raw)
    # (箱/典籍/书册卡占槽物品的识别与 kind 细分已随 P6 观察链直产移驻
    #  读链 read_bench_view(同帧 _bench_item_kind_by_slot)——轻段不再
    #  现读三族槽号集,heavy 观察少三次冗余扫描,写端语义不变。)
    obs.shop_open = find_area(screen, SHOP_SCREEN_NAME, '按钮-收起')
    # 事件 overlay(挡操作:deploy/equip 全灭根因,live 2026-08-15):检测到即由环 bail 交外环。
    # 扫描集单一源 = kernel/cw_overlay_registry 的 decision 派生段(B 面切换,
    # 零成员变化):识别标志 = spec.anchor_area,tag = spec.bail_tag,消费方拼
    # '事件overlay:' 前缀。命中即短路;break 语义与手写清单时代一致。
    # 遍历序 = 注册表声明序(与旧手写序不同但行为等价):各 decision overlay
    # 是全屏顶层弹窗,单帧识别标志互斥(历史帧组 ≤1 命中实证),先命中哪个即哪个
    # overlay 在场;且任一 decision overlay 在场的外层行为相同(即刻 bail 交
    # 外环 handler),序只影响多命中假想帧的 tag 归属。
    for _spec in derive_decision():
        if find_area(screen, _spec.screen_name, _spec.anchor_area):
            obs.event_overlay = _spec.bail_tag
            break
    # (席空数 = 状态容器 bench_free_slots 派生,前排槽数 =
    #  row_area_centers 现算;front/back_occupied = 交叉核对分支识别轻字段,
    #  消费在观察链内部存续。)
    front_pts = row_area_centers(ctx, '前排')
    back_pts = row_area_centers(ctx, '后排')
    obs.front_occupied = {i + 1 for i, p in enumerate(front_pts)
                          if slot_occupied(screen, int(p.x), int(p.y))}
    obs.back_occupied = {i + 1 for i, p in enumerate(back_pts)
                         if slot_occupied(screen, int(p.x), int(p.y))}
    # 重:身份/星级/cap(入口 heavy + 环内 CwActionObs 重观察)
    if heavy:
        # 可重定位读取(身份/gold==0 重读/substate)进组装层
        # 单一源(observe_full);director 保留副作用编排(session 写/审计/
        # 缓存——单写者原则)。
        from sr_od.application.currency_war.obs.cw_observe_full import (
            observe_full,
        )
        _of = observe_full(ctx, screen, tier='heavy',
                           source='director', reread_frame=gold_reread,
                           shop_open=obs.shop_open,   # gold 仅 shop 开态可信门
                           session=session)   # SIFT 三层漏斗(session 优先匹配)
        # P6 观察链直产:observe_full 回传状态容器形状(备战席 BenchView /
        # 上场位 (前排命中对,后排命中对)——读侧
        # 仍分排读屏,落状态容器 = 一次 observe 写 DeployedView(两排同帧
        # 合一,视图构造单一源 = kernel deployed_view_of_hits)。templates
        # 未加载 → None → 下方换空载体(与旧 [] 等价:对账空读可清账、
        # 状态容器写端 carry)。
        _bench_view = _of.get('bench_view')
        _dep_hits = _of.get('deployed_rows')
        _dep_view_in = (None if _dep_hits is None else
                        deployed_view_of_hits(
                            _dep_hits[0], _dep_hits[1],
                            back_capacity=(int(_gs_layout)
                                           if (_gs_layout :=
                                               _of.get('back_layout_slots'))
                                           is not None else None)))
        # 环入口对账(读数与 tracking 漂移是既有 bug 源 → 以实读重置 tracking),统一走
        # 公共 cw_reconcile.reconcile_tracking。两句守卫:session 缺席 = 三个值原样
        # 返回;空读补成空视图——对账空读可清账,不是「读失败不覆盖」。
        if session is None:
            _wr, _bench_obs, _dep_view = False, _bench_view, _dep_view_in
        else:
            from sr_od.application.currency_war.kernel.cw_reconcile import (
                reconcile_tracking,
            )
            _wr, _bench_obs, _dep_view = reconcile_tracking(
                session,
                _bench_view if _bench_view is not None else BenchView(),
                _dep_view_in if _dep_view_in is not None else DeployedView(),
                screen, source='director', ctx=ctx)
        _st = _of.get('read_receipt')
        # PrepObservation 消费切换转适配器:
        # 决策读自 GameState 状态容器单例(read_game_state 漏斗直写;
        # 旧 last_state 装配源契约随装配源迁移终结,换源核销;
        # obs.state 视图槽已随黑板槽停用消亡)。
        if session is not None:
            from sr_od.application.currency_war.kernel.cw_reconcile import (
                is_merge_effect_window,
            )
            _gs_obs = gs_of_ctx(ctx, session)
            # 备战帧节点锚定(观察锚定 = kernel
            # observe_node_anchor;写端申报见 flow/README.md 推进喂入节):heavy 观察回执携带本帧
            # plane/round → observe_node_anchor(处置规则 = kernel
            # helper 单一源:first_anchor/advance 补推/reanchor/
            # stale_dropped)。锚定输入与旧备战分支同源(read_phase_round
            # 直读/缓存/守卫语义不变);漏斗已退出推进域,本写端 = 干净
            # 备战帧的唯一生产识别标志点(外循环仲裁路径的 prep_clean 漏斗读
            # 不挂锚定,攻击 R4 适用范围界定)。读数缺位/局外 = 跳过(禁猜,
            # best-effort 不阻塞观察链)。
            if _st is not None and _st.plane is not None \
                    and _st.round_num is not None:
                with contextlib.suppress(Exception):
                    # 锚定输入即键((位面,轮) 元组直传;键表示下调用方
                    # 零坐标换算义务)——
                    # 备战帧锚定是位面内全部战斗/奖励节点含 boss 的唯一
                    # node_pos 观察写端(漏传/错读的越域形态由 kernel
                    # 位面在表守卫丢弃保留证据)。
                    observe_node_anchor(
                        _gs_obs,
                        (int(_st.plane), int(_st.round_num)),
                        trigger_screen='货币战争-备战',
                        actor='CwScreenPrep')
        # 备战渠道签名:备战帧观察写入 = 渠道①,actor=CwScreenPrep
        # (画面 op 与观察器两条路径同名,写出的行同形)、
        # screen=备战建档名、quality=真读标记(承接现役真读/兜底可分
        # 语义)。
            _prep_sig = ChannelSig(family='obs', actor='CwScreenPrep',
                                   screen='货币战争-备战', mode='read',
                                   quality={'bench': 'real_read'})
            # 备战席观察写端(观察写端=本屏;P6 直产):read_bench_view
            # 直产状态容器视图(占位件 kind 识别期细分,零换形),对账门后
            # 副本随写(星级保旧/装备续接同帧共享)。
            # 空视图 = 失读非全空(overlay 残留/动画帧/识别退化)——
            # 走 carried(失读保旧值;宁缺勿造,先例=商店空牌面观察漏斗
            # shop_cards 分支),禁把「9 槽全空」当 observation 入记录
            # (席空数派生误报 free=9 污染席满决策)。
            if _bench_obs is not None and any(
                    s.kind != 'empty' for s in _bench_obs.slots):
                # 合成特效窗态门:星爆动画窗(≥2 帧)内 read_star 读旧星
                # (reconcile_tracking 防抖同口径,读数物理不可信)——本帧
                # **不写观察**(保 bench 的 logic 逻辑态值,失读保旧值的
                # 同族语义),下帧干净帧实读覆盖:逻辑态与实读一致 = 零缺陷
                # 行;失配 = 逻辑态 bug 保留证据。原「挂起预期顺延核对」的
                # 防噪声语义由此承接(原核对半随 expected 机制废除)。
                if is_merge_effect_window(screen):
                    log.info('[cw][gs] 合成特效窗内读数不可信 → 本帧观察'
                             '不写(保 logic 逻辑态值,下帧干净帧覆盖)')
                else:
                    _gs_obs.observe(_gs_obs.bench, _bench_obs, sig=_prep_sig)
                    # —— 持续伤害契约观察证实(T-28;插入位置 = bench 整表
                    # 观察同步点,证实消费本帧观察值):观察含黑天鹅 &&
                    # env active && 未证实 → done 封账(不区分来源,
                    # v2-5 裁定;观察无 → 零写,猜测态由观察覆盖契约
                    # 抹除、下次结算重写 = 自愈循环)。特效窗门内/空视图
                    # 失读帧不写观察 → 本证实同帧不触发(宁缺语义自洽,
                    # 下帧干净帧补证);条件单一源 = kernel
                    # check_env_dot_grants,写径 logic 通道(_DOT_HOOK_SIG)。
                    check_env_dot_grants(_gs_obs, sig=_DOT_HOOK_SIG,
                                         bench_observation=_bench_obs)
            else:
                _gs_obs.carry(_gs_obs.bench,
                              frame=(f'p{_st.plane}-r{_st.round_num}'
                                     if _st is not None else ''),
                              sig=ChannelSig(
                                  family='obs', actor='CwScreenPrep',
                                  screen='货币战争-备战', mode='carried'))
            # 上场席位观察写端(与 bench 写端同环同纪律;P6 直产;
            # 合一写):读侧仍分排读屏,落状态容器 =
            # 一次 observe 写 DeployedView(两排同帧合一——换排/重排/
            # 容量变化都是单字段整值替换,无跨字段中间态);空读(两排
            # 全空)= 失读非全空 → carry,禁「全场无人」假观察;特效窗
            # 门同 bench(star 读数物理不可信)。
            _dep_carried_sig = ChannelSig(
                family='obs', actor='CwScreenPrep',
                screen='货币战争-备战', mode='carried')
            _dep_has_units = (_dep_view is not None and any(
                u is not None
                for u in list(_dep_view.front_slots or [])
                + list(_dep_view.back_slots or [])))
            if _dep_view is not None and _dep_has_units:
                if is_merge_effect_window(screen):
                    # 与 bench 特效窗门同语义:窗内不写(保 logic 逻辑态值,
                    # 下帧干净帧实读覆盖),不落 carried 假新鲜度。
                    pass
                else:
                    _gs_obs.observe(_gs_obs.deployed, _dep_view,
                                    sig=_prep_sig)
            else:
                _dep_frame = (f'p{_st.plane}-r{_st.round_num}'
                              if _st is not None else '')
                _gs_obs.carry(_gs_obs.deployed,
                              frame=_dep_frame,
                              sig=_dep_carried_sig)
            # 主角光环光标观察写端(备战 heavy 帧顺带读;光环归属标记,
            # 用户设计裁定 = 备战帧读前排头顶蓝标取数走状态,不点左上角
            # 角落):识别单一实现 = obs/cw_aura_cursor(识别器 extras
            # 同源消费),命中才写(读不到不写保旧值,全库纪律);商店
            # 开态牌行盖住前排卡与合成特效窗闪光盖标记两门跳读,失读
            # 语义与 bench/deployed 写端同族。
            if not obs.shop_open and not is_merge_effect_window(screen):
                _aura_slot = read_front_aura_slot(ctx, screen)
                if _aura_slot is not None:
                    _gs_obs.observe(_gs_obs.aura_slot, _aura_slot,
                                    sig=_prep_sig)
            # 备战帧现行链写端:slots 由 observe_full
            # heavy 回传(原弃槽点改造),写状态容器在 director 侧(单写者
            # 原则);逐格映射/写门/基线回填语义见函数 docstring。
            # 节点行观察消费位同帧同点(正本 =
            # flow/projection_contract.md 备战观察行):槽序表/台账/图标
            # 采集写点随迁此处,识别复用现役读零新增。
            _write_prep_node_chain(session, _of.get('node_slots'),
                                   _prep_sig, screen=screen)
            # 装备库存观察写端:owned
            # 采集已归位本入口观察链(observe_full heavy),写端随迁本
            # 装配点——原写点 = prep_actions._build_equip_wear_plan 两
            # 分支,随其三路现读停用消失。全量名单入记录(采集层无权
            # 丢数据,工具件照录);失读(None)= 识别域未就绪
            # 不写保现值(宁缺勿造,同 bench 空集守卫族;装备区读不受
            # 合成特效窗影响,无需 is_merge_effect_window 门)。
            if _of.get('owned_equips') is not None:
                # gs.equips 观察写端即单一源,商店线权重/
                # flow 打分/库存 ±1 分支全部读状态容器。
                _gs_obs.observe(_gs_obs.equips,
                                list(_of.get('owned_equips')),
                                sig=_prep_sig)
                if _of.get('owned_equip_xy') is not None:
                    # 装备库存坐标伴随域平行写(同环同 sig,整表覆盖):
                    # 名 → 格心坐标列表,与名单同一次 read_equips 派生
                    # (observe_full heavy 产物双键);消费面 = 发出面
                    # 坐标源 + 记账面反查键(语义/禁写端条款见
                    # gs.owned_equip_xy 字段注释)。宁缺勿造守卫同族:
                    # 产物无键(资源未就绪)不写保现值。
                    _gs_obs.observe(_gs_obs.owned_equip_xy,
                                    _of.get('owned_equip_xy'),
                                    sig=_prep_sig)
            if _of.get('occupied_equips') is not None:
                # 穿戴位置观察写端:采集产物 {(row, slot): [件名]} → 状态容器键
                # 'front:1' 形态(tuple 键 JSON 序列化不安全);失读
                # None 不写保现值(同 owned 守卫族,宁缺勿造)。
                _gs_obs.observe(
                    _gs_obs.occupied_equips,
                    {f'{row}:{int(slot)}': list(names)
                     for (row, slot), names
                     in _of.get('occupied_equips').items()},
                    sig=_prep_sig)
            # 声明入队/过期电平检查(
            # 详设 ore-reward-channel §5 live 接入调用规约):判定点固定在
            # observe_full 回执后、spheres 写前——node 域 plane 的写点
            # 在回执内的 read_game_state 漏斗,回执前无「旧 plane 现值」
            # 可交叉核对(observe_node_anchor 只推进序号不更新 plane);次序
            # 硬约束 = 入队完成先于同帧 spheres 写(接反则位面首帧新现
            # 生成时声明未入队,该帧后无新现即永不附着)。电平规则本体
            # (无边沿/无 op 成员,守卫住 GameState)单一源在 kernel,
            # 本点只接入调用;node 未锚定 = 函数内自跳过(下一 heavy 帧兜住)。
            check_ore_declared_level(_gs_obs, hook_sig=_ORE_HOOK_SIG)
            # 晶矿点击目标观察写端(空读照写 count=0——空读 = 真无晶矿,
            # 跳写会留上一帧残留假晶矿坐标喂进点击载荷(幽灵晶矿);
            # 两帧持存防抖已在 _sph_list 现读链完成(本点只做形态搬运)。
            # 写一律过挂接入口(单一写径,禁第二写径):容差配对轨迹
            # 继承/声明出队生成/消失清洗都在入口对「写前旧坐标 × 写后
            # 新坐标」逐帧判定,散写即身份键漂移(声明金被「消失清洗 +
            # 新现重掷」链路静默蒸发,正本 = flow/projection_contract.md §2
            # 晶矿附着节)。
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
            # 惊喜盒板件 ⏳N 读数观察写端(设计 giftbox-piece-obs §2.3,
            # 与 spheres 写同段 = 同帧序位一致):检测→上报经写入口
            # 单一写径,读到数字才整条替换写,读不到 → no-op 零写
            # (域原值与 pending_item_opens 逻辑态均保持;运行时零比较
            # 零纠偏,纯旁路留证)。检测异常 = 本帧无样本不上报(上报
            # 矩阵「不停机」行;观察链不因旁路读数中断,记 debug 防
            # 静默漏检无从排查)。evidence 非空(空串经 observe 转
            # None 后 prov 无行,校准时间线失效;spheres 先例 live 传
            # 空串系既有债,勿效仿)。序位注记取本帧 node 现值(锚定
            # 已在回执后完成);未锚定用 0 仅作 evidence 面注记(判读
            # 可辨「未知」档,同 spheres 入口 plane 缺省惯例)。
            try:
                _gb_readings = find_giftbox_sight(ctx, screen)
            except Exception as _gb_err:   # noqa: BLE001  检测异常=零样本零写
                log.debug('[cw][obs] giftbox 检测异常 → 本帧不上报'
                          f'(零写;{_gb_err!r})')
                _gb_readings = ()
            _gb_node = _gs_obs.node.value
            _gb_plane = (int(_gb_node.plane)
                         if _gb_node is not None
                         and _gb_node.plane is not None else 0)
            _gb_round = (int(_gb_node.round_num)
                         if _gb_node is not None
                         and _gb_node.round_num is not None else 0)
            report_giftbox_sight_observed(
                _gs_obs, _gb_readings, sig=_prep_sig,
                evidence=f'giftbox#p{_gb_plane}-r{_gb_round}')
            # 溢出告警观察写端(2026-09-15 实机建档 prep.md 告警/溢出节):横幅 = 游戏侧权威信号(出战被游戏忽略的
            # 处理门,策略消费 = mandate 溢出门强收窄);溢出位 SIFT =
            # 入位对象身份旁路(CwActionSellBenchParam 溢出分支;缺读 '' = 未识别,
            # 分支降级槽留空等下帧)。两读独立;横幅在场 = 唯一门语义,
            # 身份只作 tracked 闭合不作门。
            _ov_hit = find_area(
                screen, '货币战争-备战', '告警-备战席已满')
            _ov_id = ''
            if _ov_hit:
                # ensure_portrait_templates 保持模块级导入:函数内重绑定
                # 会遮蔽 observe_prep_screen 前段的引用(ruff F823 实证)。
                from sr_od.application.currency_war.kernel.cw_obs_core import (
                    _area_rect,
                )
                from sr_od.application.currency_war.obs.cw_identity_obs import (
                    identify_slots,
                )
                _ov_rect = _area_rect(ctx, '区域-溢出角色',
                                      '货币战争-备战')
                _ov_tmpl = ensure_portrait_templates(ctx)
                if _ov_rect is not None and _ov_tmpl is not None:
                    _ov_chars = identify_slots(screen, _ov_tmpl,
                                               [(1, _ov_rect)], '')
                    if _ov_chars:
                        _ov_id = _ov_chars[0].char_id or ''
            _gs_obs.observe(_gs_obs.overflow_warning, _ov_hit,
                            sig=_prep_sig)
            _gs_obs.observe(_gs_obs.overflow_card, _ov_id,
                            sig=_prep_sig)
        # substate 消费:observe_full 的可读性
        # 标注落 PrepObservation(下游对账/日志可判)。
        obs.substate = _of.get('substate') or {}
        # ⚠ 以下 cap/双源审计用 heavy 段
        # 开头的旧 screen,而回执可能来自 gold 重读的 0.3-0.9s
        # 后异帧——跨帧交叉核对在轮转动画窗内可假分歧(低概率,
        # 保留证据非阻塞);重读仅在 shop 开态,窗口缩小。
        cap = read_deploy_cap(ctx, screen)
        _audit_level = _st.level if _st is not None else None
        # 观察冲突审计(2026-08-16 立,2026-08-23 再适配):财富宝钻官方
        # 效果「拥有即可使团队规模上限+1,无论是否被角色穿戴」可叠加
        # (局38 r2 实证 cap5/lv3=两宝钻)。布局与 cap 无关(level 驱动)
        # 后本检查只剩:
        # - cap < level → 不可能(读错/毒化)→ 保留证据;
        # - cap ≥ level → 合法(cap>level=宝钻叠加,debug 记宝钻数)。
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
            # cap>level(宝钻/钻石叠加)不只
            # 是经济信息——口述
            # 公式「后台格数 = 6+(cap−level)」使 cap 差直接驱动布局选档
            # (cw_back_layout.select_back_layout,含 7 格未建档保留证据)。
            # cap==level 是常态(无宝钻),别打
            # "宝钻×0"误导判读;仅真叠加(cap>level)才记
            if cap > _audit_level:
                log.debug('[cw][obs] cap=%d(宝钻×%d 叠加,合法;后排扩展 +%d 格)',
                          cap, cap - _audit_level, cap - _audit_level)
        dep_n = read_deployed_count(ctx, screen)
        _cv_occ = len(obs.front_occupied) + len(obs.back_occupied)
        # (frame.deploy_vacancy 为 frame 属性现算,仲裁值仅在下方
        #  交叉核对注册面就地消费。)
        # deployed 总数双源交叉核对(同帧全齐):paddle X(读 deployed_count)
        # vs CV 占用(front+back)。
        # ⚠️ board 的 X 是「该阵营在场人数」非「角色数」——
        # 一个角色贡献多阵营(藿藿=仙舟+治疗,4 人可贡献 11 阵营次),
        # board_sum 系统性 ≥ 部署数,board 根本给不出角色数 →
        # **移出交叉核对**,交叉核对保持双源(paddle X vs CV 占用)。
        if dep_n is not None:
            # 交叉核对裁决迁仲裁注册面(15_observation_multisource_arbitration.md;
            # 注册键 deployed_count,
            # 计数类取低值+spread>1 告警带):divergent 判定经注册面,
            # 保留证据行/分键仍在此处按键发出——行数/field/新旧值/verdict
            # 文本逐字节不变(零行为验收交叉核对)。cap 随读数传入 = 超限态
            # (paddle X > cap,光环持有者额外占用)不取低值的裁决辅助输入。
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


# ===== 节点行观察消费位(归位:识别零新增,写点自商店域迁入)=====

#: 未识别节点图标采集防抖(idx → 上次采集时刻)。module-level:备战/商店画面
#: op 每轮重建,实例属性跨环零存活 → 300s 窗失效(同 idx 每环各采一张,
#: 内容哈希对帧微变不设防)。
_NODE_ICON_SHOT_TS: dict[int, float] = {}


def store_plane_table(sess, seq: list[str], plane: int | None) -> bool:
    """开局帧槽序表的**每位面首帧**写入。

    write-once 守卫会使 P1 的 9 槽表整局滞留:进 P2 后 7 槽真值永不落盘 →
    nodes_of_plane / battles_left_p2 等本位面轮数消费口
    全读错(表「在」但是错的)。按 ``plane_node_table_plane`` 锚定,位面变更即
    重写(位面内恒定语义不变,同位面多次 probe 不覆写);同时 append
    ``plane_lengths_seen``(位面长度真值序列,P3 进表即自适应)。

    返回是否写入(供调用方记日志)。纯簿记写入,无画面依赖,可单测。
    (终态契约 §A′:宿主 = gs.node_books,session 中转停用)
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


def _capture_unrecognized_node_icons(screen: MatLike, slots: list,
                                     node_row_rect: tuple[int, int, int, int],
                                     hu_threshold: float) -> None:
    """未识别图标采集(版本前哨):未来圆 Hu 无显著最近 → 裁图标存盘(内容哈希去重)。

    仅 upcoming 槽(判态已修 V 门,变暗过去节点不再混入);RGB 裁剪存盘(颜色信息保留,
    模板同样 RGB——2026-08-16 用户指导)。
    同 idx 300s 时间窗防抖 —— 内容哈希去重防不住备战帧微变
    (光标/金币动画/抗锯齿 → 哈希必新),同 idx 每帧重采刷屏
    (2-7 实证 idx4/5 连发);
    已知误报源是远距小图标 Hu 漂移(61 张复盘),300s 窗足够人工/离线跟进,新类型
    (真未识别)首采不受影响。
    """
    import time as _time

    from sr_od.application.currency_war.kernel.cw_observe import cw_shot_unique
    icon_r = 24   # 采集分析窗(略 > 分类窗 _SAMPLE_R=18,多上下文)
    x0, y0, x1, y1 = node_row_rect
    row = screen[y0:y1, x0:x1]
    now = _time.monotonic()
    for s in slots:
        if s.state != 'upcoming' or s.hu_dist is None or s.hu_dist <= hu_threshold:
            continue
        if now - _NODE_ICON_SHOT_TS.get(s.idx, 0.0) < 300:
            continue   # 同 idx 时间窗内已采过(帧微变哈希必新,内容哈希去重失效;module-level 跨环存活)
        yc0, yc1 = max(0, s.cy - icon_r), s.cy + icon_r
        xc0, xc1 = max(0, s.cx - icon_r), s.cx + icon_r
        fn = cw_shot_unique(row[yc0:yc1, xc0:xc1], f'node_unknown_{s.idx}')
        if fn:
            _NODE_ICON_SHOT_TS[s.idx] = now
            log.info(f'[cw-director][nodeseq] 未识别图标 idx={s.idx} hu={s.hu_dist:.1f} → 采 {fn}')


def _write_prep_node_chain(session: object, slots: list | None,
                           sig: ChannelSig,
                           screen: MatLike | None = None) -> None:
    """备战帧现行链写端 + 节点行观察消费位(现行链 evidence=prep_row,
    轮位对齐门才写)。

    插入位置 = 备战入口 heavy 观察的节点行读(``observe_full`` 现役
    ``read_node_sequence`` 调用回传 slots——识别零新增;director 侧写状态容器,
    组装层单写者原则只回传 slots)。节点行观察已自商店域归位本消费位
    (原宿主 = 商店访问
    尾探针 ``cw_screen_shop.probe_node_type``,随其停用整体迁入,
    守卫逐位随迁;触发面 = 每次备战入口 heavy 观察,覆盖 ≥ 现役仅商店尾
    触发):同帧同点依次落——
    - 未识别图标采集(300s 防抖;``screen`` 缺席 = 跳过,离线/测试零 IO);
    - 槽序表 :func:`store_plane_table`(按位面首帧写,含 ``plane_lengths_seen``);
    - 节点台账按位合并(:func:`ledger_update_plane` 'prep_row' 源;守卫 =
      轮位对齐门 current idx == round_num−1 + 环境宽限窗关,窗关判定在
      本写端关窗之前评估 = 探针时点语义逐位平移)。
    写端 = :func:`report_screen_prep_obs` ``node_path_chain`` 域(kernel 屏
    文件:node_path 双写 + 基线幂等回填,evidence='prep_row'/'prep_row_first'
    原值);其后的台账变异窗关闭与链 diff 触发留本侧——台账经
    ``get_node_ledger(session)`` 访问(session 通道,kernel 屏文件只有 gs
    无 session)。

    变异窗语义:对齐 clean 读成功即关 env_grace_until(投资环境原短窗
    重读职责由本读承接);台账写受窗关守卫,**链写不设变异窗门**——窗内
    错读由现行链整帧覆盖自愈 + diff 两帧门拦截误报;diff 触发(窗内
    豁免清候选,窗关后按两帧确认补比对)。纯观测写点:异常不阻塞观察链
    (链读失败对应字段保持未写,诚实缺失)。
    """
    if not slots:
        # 读器非 clean 备战帧空转守卫随迁(模板未加载 / 圆数不足 → 跳过等下轮)。
        log.info('[cw-director][nodeseq] skip(模板未加载 / 非 clean 备战帧)')
        return
    _sorted_slots = sorted(slots, key=lambda s: s.idx)
    _summary = ', '.join(
        f'{s.idx}:{s.state}:{s.node_type}' + (f'({s.hu_dist:.1f})' if s.hu_dist else '')
        for s in _sorted_slots)
    log.info(f'[cw-director][nodeseq] n={len(slots)} | {_summary}')
    # 未识别图标采集钩子(版本前哨,保留):未来圆 hu_dist > 阈值 → 裁图标存盘。
    # ⚠️ 已知误报(2026-08-16 复盘):历史 61 张采集全是**宝箱(奖励)图标的小尺寸 Hu 漂移**
    # (idx 4/5/7 远处节点,非新类型)——HU_DIST_UNRECOGNIZED=2.8 对远距小图标过严,
    # 修阈值/过滤属 reader 校准待办(与扑满无关:扑满=奖励图标已实证,M45 current:reward
    # 直接命中)。真新类型出现时本钩子仍是唯一自动捕获渠道,保留。
    if screen is not None:
        try:
            from sr_od.application.currency_war.obs.cw_node_reader import (
                HU_DIST_UNRECOGNIZED,
                NODE_ROW_RECT,
            )
            _capture_unrecognized_node_icons(screen, slots, NODE_ROW_RECT,
                                             HU_DIST_UNRECOGNIZED)
        except Exception:   # noqa: BLE001  采集 best-effort,不阻塞观察链
            pass
    # 槽序表写点(按位面首帧;write-once-per-plane 守卫在函数内,无对齐门
    # ——随迁原语义)。位面基准 = 状态容器节点读口(节点未观察 = None,首帧
    # 写入退开局语义不变)。
    try:
        _nd_now = game_state_of(session).node.value
        _plane_now = (_nd_now.plane if _nd_now is not None else None)
        _seq = [s.node_type for s in _sorted_slots if s.node_type]
        if store_plane_table(session, _seq, _plane_now):
            log.info('[cw-director][nodeseq] 槽序表存 p%s %d 槽:%s',
                     _plane_now, len(_seq), _seq)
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
        # 台账写点·备战行源(遥测观测面):读数按位合并进权威表
        # (槽 idx(0-based)= 该位面第 idx+1 轮,与台账 seq 下标同基)。合并
        # 语义(None 位保旧)下 past 槽 None 不覆盖历史非 None 读数。守卫
        # 随迁:轮位对齐门(检测圆漏检 → 槽枚举左移的错位帧拒写)+ 环境
        # 宽限窗(投资环境变异窗内节点行合法变异中,不写——窗关判定在下方
        # 关窗之前评估)。纯观测写入:失败不阻塞观察链。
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


# ===== 画面观察器:analyze_screen 在备战家族画面上写状态的入口 =====

#: 回执原因文案(回执 ``reason`` 键的取值)。``analyze_screen`` 响应里 ``state_sync.reason``
#: 是封闭集,共四句:下面三句由本观察器产生;第四句「有运行中的任务」由 ``analyze`` 在
#: 调观察器之前产生(有运行中的任务时不调观察器)。
NO_MANUAL_MATCH_REASON: str = '没有手动局的对局上下文，先调 CwMatchContextBegin'
OCCLUDED_FRAME_REASON: str = '画面有遮挡，本帧未写'
UNKNOWN_ITEM_REASON: str = '识别到没建档的东西，本帧的状态不可用'


def _receipt(*, written: bool, reason: str | None = None,
             halt_reason: str | None = None) -> dict:
    """观察器的回执,三个键。

    - ``written``:状态容器里的观察数据现在能不能当作这一帧的结果来用;
    - ``reason``:``written`` 为假的原因,为真时是 ``None``;
    - ``halt_reason``:这一帧触发过的采集停机钩子的原因代码,没有就是 ``None``。

    本游戏观察器的回执固定这三个键:后端 ``analyze`` 用 ``StateSync(**回执)`` 转成数据类,
    多一个键,或少 ``written``,都整次报错;少 ``reason``、``halt_reason`` 时按空值补。
    公共包基类说明里「回执的结构各画面自定」说的是框架层不规定;本游戏的约定就是这三个键,
    写新的观察器时照这个返回。
    """
    return {'written': written, 'reason': reason, 'halt_reason': halt_reason}


def _find_area(ctx: SrContext, screen: MatLike, screen_name: str,
               area_name: str) -> bool:
    """按画面档找区域,不经 op 实例(观察器给 :func:`observe_prep_screen` 的 ``find_area``)。

    与画面 op 的 ``round_by_find_area(...).is_success`` 同义:框架那个方法只是把
    ``screen_utils.find_area`` 的结果包成成功 / 重试 / 失败三种。op 那一层对模拟后端的
    改道这里没有——观察器在模拟后端下不干活。
    """
    return screen_utils.find_area(
        ctx, screen, screen_name, area_name,
        crop_first=False) == FindAreaResultEnum.TRUE


def _manual_session_of(ctx: SrContext) -> StrategySession | None:
    """当前手动局的 session;没有对局容器、容器没有 session、或容器不是手动局的 → ``None``。

    对局容器的字段用 ``getattr`` 读:调用方可能传一个没有 ``cw_match`` 属性的上下文对象
    (例如只实现观察器用得到的那几个口的桩),这种对象按「没有容器」处理。
    """
    match = getattr(ctx, 'cw_match', None)
    if match is None or not getattr(match, 'manual', False):
        return None
    return getattr(match, 'session', None)


class BattlePrepObserverBase(ScreenObserver):
    """备战家族画面的观察器:四个子类共用本类的 ``observe``,各设一个 ``screen_name``。

    类名以 ``Base`` 结尾——观察器扫描器不登记以 ``Base`` 结尾的类,本类不是运行单元。

    ``analyze_screen`` 在备战家族画面上精准命中、且满足调观察器的条件之后调
    :meth:`observe`:把这一帧的观察写进对局状态容器。写的动作与画面 op 的入口观察是同
    一段代码(:func:`observe_prep_screen`),两条路径写出的行同形;两路的区别由来源标记
    区分——本类调它时包在 :func:`mcp_write_path` 里,期间写出的每一行来源名带 ``@mcp``。

    :meth:`observe` 按序做(任何一步不通过都不写,回执写明原因):

    1. 装了模拟后端 → 不产生回执。模拟装配下实机读链不该跑(它的截图与点击一碰就报错)。
    2. 现在不是手动局的容器 → 回执「没有手动局的对局上下文」。``analyze`` 在停光标之前
       已经问过 :meth:`wants_state`,走到这里这一条必然成立;留着是防御。
    3. 这一帧不是干净的备战帧 → 回执「画面有遮挡」。三条判据:有上层画面盖着或合成确认
       浮层在场(:func:`is_prep_like_frame`,传备战家族全部画面名);金币说明浮层在场;
       商店开着。为什么单独查金币说明浮层:它是没有画面档的浮层,``is_prep_like_frame``
       的上层画面名单里没有它;它开着时盖住备战栏右端,被盖住的槽位会被身份读链判成
       「占着但认不出」——不查,就把带着被盖住槽位的读数写进了状态,又因为停机钩子触发
       账上有记录而被报成「识别到没建档的东西」,把调用方引去补一个并不存在的档。
    4. 调 :func:`observe_prep_screen`(完整读)。
    5. 查停机钩子触发账:这一帧有采集停机钩子触发过 → 回执不可用,带上原因代码。读数
       已经写进去了,撤不回来(bot 的做法也是先写、再停);没有任务在跑时停机停不了任何
       东西,这一路径上的「停」由回执承载——调用方见到就停下回报,不照这一帧做动作。
    6. 回执可用。

    画面 op 的入口观察会做、本观察器不做的事,以及为什么可以不做:

    - 停光标:由 :meth:`park_cursor` 做,``analyze`` 在重新截图之前调它;
    - 入口清场(点掉可一键关闭的弹窗)、收店探针(点「收起」):观察器不点击。这类帧在第 3
      步判为有遮挡、不写;弹窗由调用方处置,处置完再读;
    - 接管探针、接管补采、合成确认浮层的读数上报、帧代次标注:只有 bot 的决策入口读
      这些结论,手动局的决策由调用方自己做;
    - 晶矿的两帧持存过滤(没有上一帧)、金币读到 0 时的重读(只在商店开着时做,而商店
      开着的帧不写)、进第一次备战前的就绪等待(动画期间的帧一般凑不齐备战的识别标志,
      进不了观察器;万一进了,调用方过几秒再读一次就覆盖)。
    """

    def observe(
        self,
        ctx: SrContext,
        image: MatLike,
        screen_info: ScreenInfo,
    ) -> dict | None:
        """观察这一帧并写状态,返回回执;装了模拟后端时返 ``None``。"""
        if cw_sim_ports.sim_backend_installed():
            return None
        session = _manual_session_of(ctx)
        if session is None:
            return _receipt(written=False, reason=NO_MANUAL_MATCH_REASON)
        if (not is_prep_like_frame(ctx, image, prep_names=PREP_FAMILY_SCREENS,
                                   shop_names=())
                or gold_info_overlay_open(ctx, image)
                or _find_area(ctx, image, SHOP_SCREEN_NAME, '按钮-收起')):
            return _receipt(written=False, reason=OCCLUDED_FRAME_REASON)
        with mcp_write_path():
            observe_prep_screen(
                ctx, image, heavy=True, session=session,
                find_area=lambda screen, screen_name, area_name:
                    _find_area(ctx, screen, screen_name, area_name),
                prev_spheres_raw=None, gold_reread=None)
        halt_reason = stop_hook_fired_on(image)
        if halt_reason is not None:
            return _receipt(written=False, reason=UNKNOWN_ITEM_REASON,
                            halt_reason=halt_reason)
        return _receipt(written=True)

    def park_cursor(self, ctx: SrContext) -> bool:
        """把鼠标移到固定的停放点(画面左下角显示 UID 的位置,bot 每次停光标用的同一点)。

        装了模拟后端 → 不移、返回假(与 ``CwOperation.park_cursor`` 同一道守卫:模拟后端
        下没有光标可停)。本方法不经过 op 实例,直接调控制器层;上下文还没接上控制器时
        没有鼠标可移,同样返回假。

        Args:
            ctx: 运行上下文(提供 controller)。

        Returns:
            有没有移动鼠标。
        """
        if cw_sim_ports.sim_backend_installed():
            return False
        controller = ctx.controller
        if controller is None:
            return False
        controller.park_cursor(SrOperation.PARK_POINT,
                               before_wait=0.1, after_wait=0.2)
        return True

    def wants_state(self, ctx: SrContext) -> bool:
        """这一次调用要不要写状态:现在的对局容器是手动局的才写。

        什么算手动局容器与 :meth:`observe` 第 2 步是同一个判据(:func:`_manual_session_of`)。
        为什么认「手动局」不认「有容器」:手动局容器只由开局原语 ``CwMatchContextBegin``
        建,建它的时候生产接线、运行记录都已就绪;bot 的容器由 bot 自己的画面 op 观察
        上报,``analyze_screen`` 再写就是两处同时写同一个状态容器。

        Args:
            ctx: 运行上下文。

        Returns:
            这一次要不要写状态。
        """
        return _manual_session_of(ctx) is not None


class BattlePrepObserver(BattlePrepObserverBase):
    """普通备战画面(``货币战争-备战``)的观察器。"""

    screen_name: str = '货币战争-备战'


class BattlePrepSkipObserver(BattlePrepObserverBase):
    """免战备战画面(``货币战争-备战-免战``,出战按钮被「跳过」替换)的观察器。"""

    screen_name: str = '货币战争-备战-免战'


class BattlePrepSelectHeroObserver(BattlePrepObserverBase):
    """选择主角形态的备战画面(``货币战争-备战-选择主角``)的观察器。"""

    screen_name: str = '货币战争-备战-选择主角'


class BattlePrepTeaNoticeObserver(BattlePrepObserverBase):
    """茶歇预告形态的备战画面(``货币战争-备战-茶歇预告``)的观察器。"""

    screen_name: str = '货币战争-备战-茶歇预告'
