"""零写动作族上报集中件(状态容器零写,等观察覆盖)。
族策略:视觉域/转场/选择类动作的字段写语义 = 零(逐类函数体 =
三行委托 :func:`_report_zero_write`),集中一文件不逐类开文件;
包级 ``__getattr__`` 未命中落本模块(命名规约无专项完备测试,
现役锁 = 动作 op 注册表测试)。

唯一非零写例外 = 占席件选卡上报的前置清槽步(:func:`_clear_opened_slot`,
星徽秘典/武装箱选卡两件共用):占席件离席建模为「开件零写 + 选卡清槽」
两拍契约——开件上报零状态容器写、登记携被点开槽;选卡上报消费登记
清该槽。清槽四个出口均零写仅披露。

工具原子七类(冶金炉/特权赋予卡/拆装扳手/精密拆装扳手/员工投影仪/
完美投影仪/好运令牌)不在零写族:上报升格为字段写,实现 = 同包
``tool_use``;包级 ``__getattr__`` 命名规约解析具名模块先于本模块。
"""

from __future__ import annotations

from dataclasses import replace as _dc_replace
from typing import TYPE_CHECKING, Any

from sr_od.application.currency_war.kernel.cw_game_state import (
    BenchSlot,
    BenchView,
    ChannelSig,
    GameState,
    LogicOutcome,
    _emit_defect,
    _validate_sig,
    node_screen_now,
)
from sr_od.application.currency_war.kernel.cw_overlay_register import (
    KIND_SCREEN_NAMES,
    consume_screen_change,
    register_screen_change,
)
from sr_od.application.currency_war.kernel.cw_world_decl import WorldDecl

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_overlay_register import (
        PendingScreen,
    )

#: 语义申报 kind 非缺陷(不入 DEFECT_ 词表):解锁名缺登记是观察数据缺口,
#: 真值归观察覆盖。
EXPERT_UNLOCK_NAME_UNOBSERVED: str = 'pick_expert_name_unobserved'

#: 占席件选卡「被点开槽未清」语义申报 kind,非缺陷不入 DEFECT_ 词表;
#: 真值归下一 heavy 实读覆盖,evidence 后缀区分出口(见 _clear_opened_slot)。
PICK_OPEN_SLOT_UNCLEARED: str = 'pick_open_slot_uncleared'

# —— 转移动作声明构造(trigger 沿用现役动作名,封闭集 = sim 后端 advance 分派表键集)——
# 「返回节点屏」按当前生效节点推导(遭遇/补给/boss 各归其档),硬编码备战
# 会在 overlay 落到非备战槽时漂移;节点缺位回退备战档。

# open_box 声明 next_screen = 底层屏(武装箱选择画面的出现事实由 box_card
# 登记承载);trigger='open_box' 保留——backend 开箱采样仍挂触发分派。


def _decl_bottom(gs: GameState, trigger: str,
                 slots: tuple[int, ...] = ()) -> WorldDecl:
    """底层屏声明构造(trigger 沿用动作名;next_screen = 当前节点屏)。
    ``slots`` = 占席件开件上报透传的被点开槽(备战栏物理槽 1 基单元素,
    ``WorldDecl.slots`` 索引定义);其余动作缺省空元组。"""
    return WorldDecl(next_screen=node_screen_now(gs), trigger=trigger,
                     slots=slots)

# —— 零写动作族(状态容器零写,真值归观察;函数在场 = 包级 __getattr__ 命名规约解析落点,禁当死代码删除)——


def _clear_opened_slot(gs: GameState, entry: PendingScreen | None,
                       kind: str, sig: ChannelSig,
                       produced_by: str) -> None:
    """占席件「选卡即离席」清槽(星徽秘典/武装箱选卡上报共用的唯一实现)。
    被点开槽 = 开件拍登记携带的 ``entry.slot``(备战栏物理槽 1 基快照,
    ``PendingScreen.slot`` 索引定义)→ 整表 logic 写、他槽原样保留
    (evidence ``pick_open_slot_clear``)。槽件两态:无溢出告警 =
    ``BenchSlot(kind='empty')``;溢出告警在场 = 经包级注入
    ``overflow_pick_resolver(gs)`` 取被腾槽终态——返回 None(实机缺省)
    不写 bench/overflow 两字段、仅披露 ``overflow_in_play``,bench 留原源
    由下一 heavy 实读承接真实终态(归位机制未实证,不写未证机制)/
    返回槽件(sim 注入 = empty 槽件;sim 无 bench 观察通道,不写即占席件
    永不离席 → 重发活锁)。

    四个不清槽出口均零写仅披露(kind = :data:`PICK_OPEN_SLOT_UNCLEARED`,
    evidence 后缀区分):登记缺位 / bench 未观察 / 槽越界·该槽 None·
    kind ≠ 登记件 kind(禁全 kind 清——「终身学习」跨位面累积多件同席合法,
    只清被点开的一枚)/ 溢出在场。

    签名校验前置:``write_logic`` 接受 logic_action/logic_hook 两族而
    ``_report_zero_write`` 只接受 logic_action,校验若后置则 bench 已写后才抛。
    """
    _validate_sig(sig, ('logic_action',))

    def _disclose(suffix: str, actual: Any) -> None:
        _emit_defect(field_name='bench', expected=kind, actual=actual,
                     evidence=f'{PICK_OPEN_SLOT_UNCLEARED}:{suffix}',
                     sig=sig, kind=PICK_OPEN_SLOT_UNCLEARED)

    if entry is None or entry.slot is None:
        _disclose('no_entry', None)
        return
    idx = int(entry.slot) - 1
    view = gs.bench.value
    if view is None:
        _disclose('bench_unobserved', None)
        return
    cur = view.slots[idx] if 0 <= idx < len(view.slots) else None
    if cur is None or cur.kind != kind:
        _disclose('slot_kind_mismatch', None if cur is None else cur.kind)
        return
    if gs.overflow_warning.value:
        from sr_od.application.currency_war.kernel.cw_action_report import (
            overflow_pick_resolver,
        )
        new_slot = overflow_pick_resolver(gs)
        if new_slot is None:
            _disclose('overflow_in_play', kind)
            return
    else:
        new_slot = BenchSlot(kind='empty')
    slots = list(view.slots)
    slots[idx] = new_slot
    _grp_sig = (sig if sig.group_id is not None else _dc_replace(
        sig, group_id=f'act:{sig.actor}@{gs.write_seq + 1}'))
    gs.write_logic(gs.bench, BenchView(slots=slots, capacity=view.capacity),
                   produced_by=produced_by, evidence='pick_open_slot_clear',
                   sig=_grp_sig)


def _report_zero_write(gs: GameState, param: Any, sig: ChannelSig,
                        note: str,
                        decl: WorldDecl | None = None) -> LogicOutcome:
    """零写动作统一实现(状态容器零写,等观察覆盖;applied=True = 动作受理,
    非拒绝)。转移类动作随附后果声明 decl,非转移类缺省 None。"""
    _validate_sig(sig, ('logic_action',))
    return LogicOutcome(applied=True, reason=note or 'zero_write',
                        world_decl=decl)



def report_action_open_tome_param(gs: GameState, param: Any, sig: ChannelSig) -> LogicOutcome:
    """开秘密典籍上报:零写占位形态——状态容器零写,占席件仍占席(弹窗期
    典籍在席,选卡后才离席;离席归 ``report_action_pick_star_tome_param``
    选卡上报清槽);star_tome 登记携被点开槽 + applied 出口构造后果声明
    (trigger='open_tome',slots=(被点开槽,)——sim 无星徽弹窗呈现面、选卡拍
    不存在,sim 后端据此在开件拍代清席)。

    开件拍零写使弹窗瞬态窗逻辑态与游戏事实一致——弹窗识别 miss 使备战环
    重观察踩中弹窗期时,实读 tome 对 logic tome 零失配;离席由选卡拍 logic
    清槽保证(全空备战栏形态不滞留)。可复核指针 =
    ``sr-od-test/test/sr_od/application/currency_war/kernel/cw_action_report/test_zero_writes.py``
    瞬态窗主剧本。

    param 唯一读 = ``param.slot``,进登记与声明载体(零写族「函数体零读」
    口径的显式偏离;OpenBox 同形)。弹窗期晶矿谓词把 bench 席空数少计一席
    (少买不误买,方向保守),选卡清槽后即时修正。零拒单出口(零写族恒
    applied=True,无 slot/kind 校验,错槽真值归 heavy 实读对账);slot 必填
    口径见词表 ``CwActionOpenTomeParam`` 类 docstring。"""
    slot = int(param.slot)
    register_screen_change(
        gs, 'star_tome', KIND_SCREEN_NAMES['star_tome'],
        source='s6_click@open_tome', slot=slot)
    return _report_zero_write(gs, param, sig, 'zero_write(open_tome)',
                              decl=_decl_bottom(gs, 'open_tome',
                                                slots=(slot,)))



def report_action_open_box_param(gs: GameState, param: Any, sig: ChannelSig) -> LogicOutcome:
    """开补给箱上报:零写占位形态——状态容器零写,占席件仍占席(弹窗期
    箱在席,选完才离席;离席归 ``report_action_pick_box_card_param`` 选卡
    上报清槽);box_card 登记携被点开槽 + applied 出口构造后果声明
    (open_box;武装箱选择画面出现;喂入与消费面 = ``cw_sim_ports.declare_world``
    / sim 后端 advance,声明 next_screen 语义 = 底层屏)。

    与 OpenTome 同构:``param.slot`` 读入登记与声明载体,零状态容器写,
    零拒单出口(零写族恒 applied=True,无 slot 校验,错槽真值归 heavy 实读
    对账);slot 必填口径见词表 ``CwActionOpenBoxParam`` 类 docstring
    (slot 由发出点 entry._consumable_open_action 计算)。"""
    slot = int(param.slot)
    register_screen_change(
        gs, 'box_card', KIND_SCREEN_NAMES['box_card'],
        source='s6_click@open_box', slot=slot)
    return _report_zero_write(gs, param, sig, 'zero_write(open_box)',
                              decl=_decl_bottom(gs, 'open_box',
                                                slots=(slot,)))


# 工具族七上报(冶金炉/特权赋予卡/拆装扳手/精密拆装扳手/员工投影仪/
# 完美投影仪/好运令牌七函数)不在本文件:字段写形态,实现 = 同包 tool_use;
# 包级 __getattr__ 命名规约解析具名模块先于本模块。



def report_action_open_shop_param(gs: GameState, param: Any, sig: ChannelSig) -> LogicOutcome:
    """开商店上报:画面态周转(开店事实由 shop payload 观察
    写入),状态容器零写。"""
    return _report_zero_write(gs, param, sig, 'zero_write(open_shop)')



def report_action_pick_event_param(gs: GameState, param: Any, sig: ChannelSig) -> LogicOutcome:
    """选事件选项上报(CwActionPickEventParam 参数载体 + sim 脚本动作;
    策略器不发出),状态容器零写。"""
    return _report_zero_write(gs, param, sig, 'zero_write(pick_event)')

# report_action_pick_invest_param / pick_equip / pick_supply / pick_encounter
# 四上报不在零写族,实现在同包具名模块(pick_invest 拆为 strategy/env 两函数
# 走获得链;pick_encounter 发出即写 chosen_encounter);包级 __getattr__ 解析具名模块先于本模块。



def report_action_pick_chimera_param(gs: GameState, param: Any, sig: ChannelSig) -> LogicOutcome:
    """奇兽花园选择上报:状态容器零写。applied 出口构造后果声明(纯画面转移 trigger='',
    next_screen = 当前节点屏——面板由游戏按档位/能量弹出,不走 overlay 登记簿,
    ``SCREEN_CHANGE_KINDS`` 不扩)。为什么零写:招聘结果(入住/道具进道具行/升星)没有 game state
    字段可写,写了就是编造;「已招名单」读横幅线 ``gs.chimera_garden``,不自己攒。"""
    return _report_zero_write(gs, param, sig, 'zero_write(pick_chimera)',
                              decl=WorldDecl(next_screen=node_screen_now(gs), trigger=''))



def report_action_set_dance_partners(gs: GameState, param: Any, sig: ChannelSig) -> LogicOutcome:
    """梦境交织共舞选舞伴上报:状态容器零写。applied 出口构造后果声明(纯画面转移 trigger='',
    next_screen = 当前节点屏——弹窗由游戏按机制触发(新面孔/舞伴离场失效),不走 overlay
    登记簿,``SCREEN_CHANGE_KINDS`` 不扩)。为什么零写:舞伴选择结果没有 game state 字段
    可承载自记——下一帧若重弹,观察层按「已选择」标记重读,比自记真;若不重弹,没有任何
    策略消费它,写了就是无人对账的账。"""
    return _report_zero_write(gs, param, sig, 'zero_write(set_dance_partners)',
                              decl=WorldDecl(next_screen=node_screen_now(gs), trigger=''))



def report_action_pick_module(gs: GameState, param: Any, sig: ChannelSig) -> LogicOutcome:
    """机心巧匠改装选模组上报:状态容器零写。applied 出口构造后果声明(纯画面转移
    trigger='',next_screen = 当前节点屏——弹窗由游戏按机制篇触发(上场即首改,
    每 N 新节点),不走 overlay 登记簿,``SCREEN_CHANGE_KINDS`` 不扩)。为什么零写:
    模组选择结果没有 game state 字段可承载自记——下一帧若重弹,观察层按卡底白描边
    重读,比自记真;若不重弹,没有任何策略消费它,写了就是无人对账的账。"""
    return _report_zero_write(gs, param, sig, 'zero_write(pick_module)',
                              decl=WorldDecl(next_screen=node_screen_now(gs), trigger=''))



def report_action_pick_star_tome_param(gs: GameState, param: Any, sig: ChannelSig) -> LogicOutcome:
    """星徽秘典选择上报:选卡即离席——消费 star_tome 登记取被点开槽 logic
    清该槽(整表写、他槽不动;溢出告警在场实机口径不写让实读承接,
    :func:`_clear_opened_slot`)+ 零写委托。applied 出口构造后果声明
    (纯转移返回当前节点屏)。"""
    entry = consume_screen_change(gs, 'star_tome')
    _clear_opened_slot(gs, entry, 'tome', sig,
                       produced_by='CwActionPickStarTomeParam')
    return _report_zero_write(gs, param, sig, 'zero_write(pick_star_tome)',
                              decl=_decl_bottom(gs, ''))



def report_action_pick_box_card_param(gs: GameState, param: Any, sig: ChannelSig) -> LogicOutcome:
    """武装箱选择上报:选卡即离席——消费 box_card 登记取被点开槽 logic
    清该槽(整表写、他槽不动;溢出告警在场实机口径不写让实读承接,
    :func:`_clear_opened_slot`)+ 零写委托。applied 出口构造后果声明
    (pick_box_card;选卡即终结返回当前节点屏;装备入栏归 backend)。"""
    entry = consume_screen_change(gs, 'box_card')
    _clear_opened_slot(gs, entry, 'supply_box', sig,
                       produced_by='CwActionPickBoxCardParam')
    return _report_zero_write(gs, param, sig, 'zero_write(pick_box_card)',
                              decl=_decl_bottom(gs, 'pick_box_card'))



def report_action_pick_expert_invite_param(gs: GameState, param: Any, sig: ChannelSig) -> LogicOutcome:
    """专家邀请函选卡上报:状态容器零写(现金为王回金 = dict 确认族通道)。
    applied 出口构造后果声明(纯转移返回当前节点屏)。

    专家解锁登记缺口申报:选中卡(slot≥1)对应的专家名不可观察
    (``expert_invite`` payload 只有羁绊解析无候选名;羁绊 → 名非唯一映射,
    如停云/青雀同仙舟)→ 只落 ``_emit_defect`` 语义申报一行
    (kind = :data:`EXPERT_UNLOCK_NAME_UNOBSERVED`,留存证据不停机),
    ``gs.unlocked_experts`` 解锁写端暂缺,真值归观察覆盖。slot=0
    (现金为王)= 无专家解锁,零申报。"""
    consume_screen_change(gs, 'expert_invite')
    slot = getattr(param, 'slot', None)
    if isinstance(slot, int) and slot >= 1:
        _emit_defect(field_name='unlocked_experts', expected=None,
                     actual=(f'已选专家邀请函第 {slot} 卡(名字不可观察,'
                             '解锁登记待候选名观察建档)'),
                     evidence='pick_expert_invite:name_unobserved', sig=sig,
                     kind=EXPERT_UNLOCK_NAME_UNOBSERVED)
    return _report_zero_write(gs, param, sig, 'zero_write(pick_expert_invite)',
                              decl=_decl_bottom(gs, ''))



def report_action_synthesis_confirm_param(gs: GameState, param: Any, sig: ChannelSig) -> LogicOutcome:
    """确认合成上报:状态容器零写——不写 ``synthesis_overlay``,也不写装备库存。
    「浮层已处理」由下一帧观察写成 ``'none'`` 或新的读数结构;在这里写逻辑态的话,
    点击没生效的下一帧(浮层仍在场)会落一条「修推算代码」的真失配缺陷行——点击没生效、
    再处置一次是设计明示的重试形态,不该记成 bug。合成产物需要可靠的装备名才能记账,
    框内图标识别只是参考读数,写错比不写糟;库存真值由下一帧全量观察覆盖。

    applied 出口构造后果声明:动作后仍在备战画面。``next_screen`` 直接写备战画面档名,
    不走 :func:`_decl_bottom`——那个函数按当前节点推导底层画面,点这颗按钮不改画面。"""
    return _report_zero_write(
        gs, param, sig, 'zero_write(synthesis_confirm)',
        decl=WorldDecl(next_screen='货币战争-备战', trigger=''))



def report_action_synthesis_cancel_param(gs: GameState, param: Any, sig: ChannelSig) -> LogicOutcome:
    """取消合成上报:状态容器零写,理由与后果声明同确认合成
    (:func:`report_action_synthesis_confirm_param`)——材料不动,库存无变化。"""
    return _report_zero_write(
        gs, param, sig, 'zero_write(synthesis_cancel)',
        decl=WorldDecl(next_screen='货币战争-备战', trigger=''))



# —— 刷新建议四动作(遭遇/补给/投资/奇美拉):投资刷新 = 画面 op 刷新链自上报取声明
#    喂入 cw_sim_ports.declare_world,奇美拉刷新 = 动作 op CwActionRefreshChimera
#    点击后自上报;遭遇/补给两函数零生产调用方,在场 = 包级命名规约解析落点,禁当死代码删除。——



def report_action_refresh_node_options_param(gs: GameState, param: Any, sig: ChannelSig) -> LogicOutcome:
    """遭遇刷新建议上报:刷新链 = 同访问重决策,状态容器零写。"""
    return _report_zero_write(gs, param, sig, 'zero_write(refresh_node_options)')



def report_action_refresh_supply_param(gs: GameState, param: Any, sig: ChannelSig) -> LogicOutcome:
    """补给刷新建议上报:状态容器零写。"""
    return _report_zero_write(gs, param, sig, 'zero_write(refresh_supply)')



def report_action_refresh_invest_cards_param(gs: GameState, param: Any, sig: ChannelSig) -> LogicOutcome:
    """投资逐卡刷新建议上报:状态容器零写(刷新真值归观察覆盖——刷后计数与
    候选由重入观察 report 落状态容器);applied 出口构造刷新状态副本声明
    (喂入与消费面 = ``cw_sim_ports.declare_world`` / sim 后端 advance 分派)。

    trigger 推导依据 = ``gs.active_env`` ∨ ``gs.env_refresh_left`` 现值;
    不能只看 active_env:无环境局(RunConfig.env_present 缺省 False 是合法
    配置)active_env 恒空而策略 offer 照常呈现计数,误派 env 分支会造成
    静默活锁。
    - active_env 非空 = 投资策略屏 → 逐卡刷新(slots 原样透传,坐标系 =
      投资界面卡槽物理排位 1 基);
    - active_env 空 ∧ env_refresh_left 非 None = 投资环境选择屏 → 整组刷新
      (slots 哨兵,不逐槽消费);
    - active_env 空 ∧ env_refresh_left None = 无环境局策略屏 → 逐卡刷新。

    屏名内联声明:kernel→operations 反向 import 禁止,screen_info 档名
    同形内联(权威 = screen_info 档)。"""
    if str(gs.active_env.value or '') \
            or gs.env_refresh_left.value is None:
        _trigger, _screen = 'refresh_invest_strategy', '货币战争-投资策略'
    else:
        _trigger, _screen = 'refresh_invest_env', '货币战争-投资环境'
    decl = WorldDecl(next_screen=_screen, trigger=_trigger,
                      slots=tuple(getattr(param, 'slots', ()) or ()))
    return _report_zero_write(gs, param, sig,
                              'zero_write(refresh_invest_cards)', decl=decl)



def report_action_refresh_chimera_param(gs: GameState, param: Any,
                                        sig: ChannelSig) -> LogicOutcome:
    """刷新奇兽花园候选上报:零字段写——刷新后的候选名单与剩余刷新次数由下一帧读屏写入
    (面板不走画面登记簿,没有后果声明可喂)。"""
    return _report_zero_write(gs, param, sig, 'zero_write(refresh_chimera)')



def report_action_obs_param(gs: GameState, param: Any, sig: ChannelSig) -> LogicOutcome:
    """重观察上报(CwActionObsParam):本动作的状态容器更新通道 = 观察
    漏斗本体(宿主 heavy 观察链直写,观察边界对账),动作上报面零写;
    函数在场 = 包级命名规约 lazy 解析落点 + op 自上报回执统一形态。"""
    return _report_zero_write(gs, param, sig, 'zero_write(obs)')



def report_action_buy_train_shop_card_param(gs: GameState, param: Any,
                                            sig: ChannelSig) -> LogicOutcome:
    """买开拓商店商品上报:零字段写。买后的开拓力余额、商品池、累计消费进度归下一帧
    观察覆盖——补位是随机的,按推算写「待补位」会在下一帧制造假失配。披露行带上买了第
    几槽的什么(牌名取点击前对局状态里的商品池;动作 op 点击前已查过该槽有牌)。"""
    _validate_sig(sig, ('logic_action',))
    slot = int(param.slot)
    cards = gs.train_shop_cards.value or []
    entry = cards[slot - 1] if 1 <= slot <= len(cards) else None
    card = (entry or {}).get('card') or {}
    return _report_zero_write(
        gs, param, sig,
        f'zero_write(buy_train_shop_card):slot={slot} name={card.get("name", "")}')



def report_action_refresh_train_shop_param(gs: GameState, param: Any,
                                           sig: ChannelSig) -> LogicOutcome:
    """刷新开拓商店商品池上报:零字段写——刷新后的商品池与余额归下一帧观察覆盖。"""
    _validate_sig(sig, ('logic_action',))
    return _report_zero_write(gs, param, sig, 'zero_write(refresh_train_shop)')
