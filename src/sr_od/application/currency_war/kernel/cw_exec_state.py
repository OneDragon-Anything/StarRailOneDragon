"""货币战争 执行域领域模型与纯函数宿主(无状态面;局内事实宿主 = GameState,住 kernel/cw_game_state.py)。
- 确认族到账推进:apply_confirm_effect;
- bench/deployed 槽位语义 helpers(状态容器原生槽表;下标→(排,槽号)桥见 cw_game_state.deployed_indexed_of_view);
- 位面节点序列台账访问:get_node_ledger / ledger_node_type / ledger_update_plane / fill_boss_by_position
  (载体 PlaneNodeLedger 住 kernel/cw_game_state.py,本模块运行时转发,保持既有 import 路径不断链)。
"""
from __future__ import annotations

# PlaneNodeLedger 类本体住 kernel/cw_game_state.py,本模块转发只为保持既有 import 路径不断链。
# cw_game_state 模块级不反向 import 本模块,此模块级引入不成环。
from sr_od.application.currency_war.kernel.cw_game_state import (
    BenchSlot,
    PlaneNodeLedger,
    Unit,
)

# ===== 确认族到账推进 =====
# ⚠️ cw_vocab/cw_merge_simulate 模块级 import 本模块,本模块对它们的依赖必须函数内惰性 import(模块级引入会成环)。

def _session_seats(session) -> tuple[list, list]:
    # 返回 (bench, deployed):bench = list[BenchSlot | None],deployed = 视图派生的定长 10 工作表。
    from sr_od.application.currency_war.kernel.cw_game_state import (
        bench_view_slots_of,
        deployed_indexed_of_view,
        game_state_of,
    )
    _gs = game_state_of(session)
    return (list(bench_view_slots_of(_gs)),
            deployed_indexed_of_view(_gs.deployed.value))


def _advance_gold(session, delta: int, *,
                  produced_by: str = 'PrepActionExecutor') -> None:
    """op 逻辑效果的金账直推:gold 经 logic_action 通道 write_logic,可为负;现值 None 视 0 基线。
    金账由商店波顶/结算屏可信读覆盖修正,以实际观察为准。
    """
    try:
        from sr_od.application.currency_war.kernel.cw_game_state import (
            ChannelSig,
            game_state_of,
        )
        gs = game_state_of(session)
        base = gs.gold.value
        gs.write_logic(gs.gold, int(base or 0) + int(delta),
                       produced_by=produced_by,
                       evidence='op_effect_gold_delta',
                       sig=ChannelSig(family='logic_action',
                                      actor='PrepActionExecutor',
                                      mode='compute'))
    except Exception:   # noqa: BLE001  逻辑推进不阻塞执行链(观察覆盖兜底)
        pass


def _owned_add(session, item: str) -> None:
    """owned 库存逻辑推进:+1 件(选卡/确认到账类;单一源 =
    gs.equips,现读-改写-回写)。"""
    from sr_od.application.currency_war.kernel.cw_game_state import (
        ChannelSig,
        game_state_of,
    )
    _gs = game_state_of(session)
    owned = list(_gs.equips.value or [])
    owned.append(item)
    _gs.write_logic(_gs.equips, owned, produced_by='PrepActionExecutor',
                    evidence=f'owned[{item}] +1',
                    sig=ChannelSig(family='logic_action',
                                   actor='PrepActionExecutor',
                                   screen='', mode='compute'))


def apply_confirm_effect(session, payload: dict, *,
                         produced_by: str = 'PrepActionExecutor',
                         detail: str = '') -> list[dict]:
    """确认类到账 dict 的逻辑效果推进:ConfirmBox/ConfirmTome(owned +1)、ConfirmExpertCash(现金为王弃卡回金 +4)、
    CwActionBuyCardParam(合成引擎算购买数,金账逻辑推进);其余/未知 op 零推进。
    返回推进清单 [{path, value, kind}](本函数实际写过的字段,best-effort 记录)。"""
    effects: list[dict] = []
    if session is None or not isinstance(payload, dict):
        return effects

    def _eff(path: str, value, kind: str) -> None:
        effects.append({'path': path, 'value': value, 'kind': kind})

    op = payload.get('op', '')
    item = payload.get('item', '')
    if op in ('ConfirmBox', 'ConfirmTome') and item:
        _owned_add(session, item)
        _eff(f'owned[{item}]', f'+1({op})', 'owned')
    elif op == 'ConfirmExpertCash':
        _advance_gold(session, 4, produced_by=produced_by)
        _eff('gold', '+4(现金为王弃卡回金)', 'gold')
    elif op == 'CwActionBuyCardParam':
        # dict 形 = 模拟/离线入口;tracked 真实买牌由执行器/调用方另行推进,不走本口。
        _apply_buy_card(session, payload, _eff)
    return effects


def _apply_buy_card(session, action: dict, _eff) -> None:
    """dict 形 CwActionBuyCardParam 的金账推进(merge_simulate 单一引擎算购买数;
    免费购买闸与买牌上报单点同构:免张数源 = 实扣张数,免费帧零金写零置位)。"""
    from sr_od.application.currency_war.kernel.cw_game_state import (
        ChannelSig,
        game_state_of,
        mark_gold_spent,
    )
    from sr_od.application.currency_war.kernel.cw_investments import (
        STRATEGY_EFFECTS,
    )
    from sr_od.application.currency_war.kernel.cw_merge_simulate import (
        merge_simulate,
    )
    name = action.get('name', '')
    star = int(action.get('star', 1) or 1)
    k = int(action.get('k', 1) or 1)
    cost = int(action.get('cost', 0) or 0)
    bench, dep = _session_seats(session)
    res = merge_simulate(bench, dep, name, star, k=k,
                         in_shop_count=action.get('in_shop_count'),
                         gs=game_state_of(session))
    bought = max(1, res.buy_k or 1)
    # 降本增效免费购买闸:免张数源 = 实扣张数(与扣金张数同一来源)。
    # 递减是游戏侧事实,与金账观察无关,先于金写判定;全免帧零金写零置位。
    _free = 0
    _spec = STRATEGY_EFFECTS.get('降本增效')
    if _spec is not None:
        _free = game_state_of(session).effects.consume_uses_up_to(
            _spec.id, bought)
    _paid = bought - _free
    if cost and _paid > 0:
        _advance_gold(session, -cost * _paid)
        _free_tag = f',免费{_free}' if _free else ''
        _eff('gold', f"-{cost * _paid}(买牌×{res.buy_k}{_free_tag})",
             'gold')
        # 金币花费事件置位(存款回报的条件输入):付费帧才置位,免费帧零金变动不置;
        # dict 形买牌同属花费事件。sig 自构(本作用域无动作窗 _grp_sig),对齐 _advance_gold 构形。
        mark_gold_spent(game_state_of(session),
                        produced_by='PrepActionExecutor',
                        sig=ChannelSig(family='logic_action',
                                       actor='PrepActionExecutor',
                                       mode='compute'))



# ===== 席位/槽位域 + 节点台账访问函数 + 布局转发 =====

BENCH_CAPACITY: int = 9  # 备战栏固定 9 槽,不随等级变;「节省工位」效果激活期 kernel 容量域照 3,本常量是策略侧定长 9 基线口径
# deployed 动作坐标系:定长 10 槽表,下标 0-3 = 前排槽 1-4、4-9 = 后排槽 1-6。
# 后排实际格数 = 6 + (cap−level),值域 6-9(裁决见 cw_back_layout);超 6 的扩展格超出动作坐标系不可寻址,工作表桥按 6 截断。
DEPLOYED_FRONT_CAPACITY: int = 4
DEPLOYED_BACK_CAPACITY: int = 6
DEPLOYED_CAPACITY: int = DEPLOYED_FRONT_CAPACITY + DEPLOYED_BACK_CAPACITY


# ===== bench 槽位语义 helpers(消费端唯一合法入口)=====


def bench_slot_unit(slot: BenchSlot | None) -> Unit | None:
    """BenchSlot → 内嵌 Unit 的解包读口:kind='unit' 且内嵌非空返回该 Unit;占位件、空槽、None 洞返回 None。
    占位 kind ∈ tome/bookcard/supply_box。消费面统一经本口解包,禁消费点各自内联 kind 判断。"""
    if slot is None or slot.kind != 'unit':
        return None
    return slot.unit


def bench_place(bench: list[BenchSlot | None], slot: BenchSlot) -> int | None:
    """放入首个空槽(买入落位语义);无空槽返回 None(=bench_full 拒)。
    空槽 = None 洞(卖出/上阵置 None 不移位)或 kind='empty';权威槽位 = 表下标(Unit.slot 已停用),非 unit kind 原样落槽。
    """
    for i, b in enumerate(bench):
        if b is None or b.kind == 'empty':
            bench[i] = slot
            return i
    return None


# ===== 位面节点序列台账(session 级) =====
# 位面内节点类型与数量只有投资环境选择能改变(变异位唯一),同一位面内序列是常量:
# 进位面读一次建档、投资环境选完后重读刷新,此后每帧查表,逐帧识别只作校验。


def get_node_ledger(session: object) -> PlaneNodeLedger | None:
    """取状态容器节点台账(session None → None,调用方跳过)。宿主 = GameState.plane_node_sequences(kernel/cw_game_state.py)。
    状态容器每局新建 = 台账天然清零,无惰性建面(缺省即空账)。
    读写全经本函数与 ledger_node_type,消费点禁直摸载体字段。
    """
    if session is None:
        return None
    from sr_od.application.currency_war.kernel.cw_game_state import (
        game_state_of,
    )
    return game_state_of(session).plane_node_sequences


def ledger_node_type(session: object, plane: int | None,
                     round_num: int | None) -> str | None:
    """查表:当前位面第 round_num 轮的节点类型(1-based round → 0-based 下标)。
    表缺 / 位面轮越界 / 该位次未识别 → None(调用方退逐帧识别链,不猜)。
    boss 位存 'boss' token(写入端按「首领 = 位面最后节点」位置先验回填)。
    """
    ledger = get_node_ledger(session)
    if ledger is None or not plane or not round_num:
        return None
    seq = ledger.seq_by_plane.get(int(plane))
    if not seq:
        return None
    idx = int(round_num) - 1
    if not 0 <= idx < len(seq):
        return None
    return seq[idx]


def ledger_update_plane(session: object, plane: int, seq: list[str | None],
                        source: str) -> bool:
    """按位合并写入一位面的序列:同位次新非 None 覆盖,None 保旧(整表覆盖会把各写入端认不出的位置已识别值洗成 None)。
    序列变长(如环境加节点)时右侧扩展;投资环境变异位由最新的非 None 读数天然覆盖。
    返回是否有实际变化(判读用)。
    """
    ledger = get_node_ledger(session)
    if ledger is None or not plane or not seq:
        return False
    old = ledger.seq_by_plane.get(int(plane)) or []
    n = max(len(old), len(seq))
    merged: list[str | None] = []
    changed = False
    for i in range(n):
        new_v = seq[i] if i < len(seq) else None
        old_v = old[i] if i < len(old) else None
        v = new_v if new_v is not None else old_v
        merged.append(v)
        if v != old_v:
            changed = True
    ledger.seq_by_plane[int(plane)] = merged
    if changed or ledger.seq_source.get(int(plane)) != source:
        ledger.seq_source[int(plane)] = source
    return changed


def fill_boss_by_position(seq: list[str | None]) -> list[str | None]:
    """序列副本的最右 None 位回填 'boss'(位置先验:首领 = 位面最后节点)。
    只在 boss 位经详情条「首领节点」标签验证过的写入端调用;未经标签验证的写入端不回填(备战行 boss 位已 past,回填无依据)。
    原序列不动,返回副本。
    """
    out = list(seq)
    if out and out[-1] is None:
        out[-1] = 'boss'
    return out
