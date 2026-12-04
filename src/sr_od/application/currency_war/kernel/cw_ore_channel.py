"""晶矿奖励附着通道:spheres 观察写端单一挂接入口 + 声明入队/过期电平检查。
live/sim 两端写 spheres 一律经 report_spheres_observed,禁第二观察写径——
附着奖励身份键与坐标耦合,散落写端会键漂移,声明金被「消失清洗+新现重掷」静默蒸发。
通道分工:spheres 本体(画面真值)走 observe;ore_rewards 附着值(猜测快照)走 write_logic_rand
(混域会让 logic_rand_fields 消费门失灵);pending/done(登记事实)走 write_logic。入队/过期 = 电平触发,次序硬约束 = 先于同帧 spheres 写。
"""
from __future__ import annotations

from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    OreSight,
)
from sr_od.application.currency_war.kernel.cw_ore_reward import (
    OreReward,
    generate_ore_rewards,
)

#: ore_rewards 域三写(rekey/生成/清理)的写入者标识(journal/台账过滤键)。
_ATTACH_PRODUCER: str = 'ore_reward_attach'
#: 声明域两字段(入队/消费/过期)的写入者标识。
_DECLARE_PRODUCER: str = 'ore_declared_channel'
# : 挂接生成采样分支的 rng 具名键(经 cw_action_report.action_sampling_rng 解析;
# : live 缺省回退现掷,sim 装配方供流键 rng)。
_ORE_GEN_RNG_KEY: str = 'ore_reward_gen'


def _ore_key(xy: tuple[int, int]) -> str:
    """矿身份键 'x,y'(与状态容器 ore_rewards 键制同格,JSON 安全字符串)。"""
    return f'{int(xy[0])},{int(xy[1])}'


def _pair_tolerance(old_coords: list[tuple[int, int]],
                    new_coords: list[tuple[int, int]]) -> dict[int, int]:
    """容差配对(身份连续性判定):旧列 × 新列贪心最近一一配对 → ``{旧下标: 新下标}``。
    配对门 = 双轴独立 ≤ ``cw_identity_obs.SPHERE_PERSIST_POS_TOL``(kernel→obs 导入在函数体内 lazy——
    模块级反向边破坏 kernel←obs 单向分层;禁复制数值)。排序键 = 欧氏距离(实现为整数平方距离);
    距离平局按枚举序(旧列序 × 新列序)先者优先,禁随机——配对不得引入系统偏差。
    误配几何可达(矿心最小间距由 NMS 中心距容差保证,常态下贪心选真对),误配接受并披露。
    """
    # 函数体内 lazy import 公开名(kernel→obs 单向分层的本迭代立例形态)
    from sr_od.application.currency_war.obs.cw_identity_obs import (
        SPHERE_PERSIST_POS_TOL,
    )
    tol = SPHERE_PERSIST_POS_TOL
    cands: list[tuple[int, int, int]] = []   # (平方距离,旧下标,新下标)
    for i, (ox, oy) in enumerate(old_coords):
        for j, (nx, ny) in enumerate(new_coords):
            if abs(ox - nx) <= tol and abs(oy - ny) <= tol:
                cands.append(((ox - nx) ** 2 + (oy - ny) ** 2, i, j))
    cands.sort()
    used_old: set[int] = set()
    used_new: set[int] = set()
    pairs: dict[int, int] = {}
    for _d2, i, j in cands:
        if i in used_old or j in used_new:
            continue
        used_old.add(i)
        used_new.add(j)
        pairs[i] = j
    return pairs


def report_spheres_observed(gs: GameState, sight: OreSight, *,
                            obs_sig: ChannelSig,
                            hook_sig: ChannelSig,
                            evidence: str) -> None:
    """spheres 观察写端单一挂接入口(live/sim 共用,两端写 spheres 一律经此):
    1. 旧坐标列 = 写前 ``gs.spheres.value.points`` 的 (x,y) 列(值 None → 空列);
    2. ``gs.observe(gs.spheres, sight, sig=obs_sig)``,空读照写 count=0;
    3. 容差配对 → 配对命中 = 同身份,ore_rewards 键 old→new 重挂(write_logic_rand,
       值不变不重掷——声明金在坐标抖动下保全);
    4. 生成集 = 重挂后仍无附着的现役身份:level 缺读 → 本帧不生成(保真防御,下帧自动再进);
       否则出队当前 plane 声明 → generate_ore_rewards → 合并写;声明消费写 = pending 移除 + done 追加;
    5. 未配对消失身份:键从 ore_rewards 移除(evidence ``ore_gen_cleanup``;零变化 → 零写)。
    ``obs_sig`` = spheres 观察写签名;``hook_sig`` = 挂接写(ore_rewards/声明域)签名,族形态归两端接入调用;
    ``evidence`` = spheres 观察写证据串(空串按无证据透传)。
    点击未真开的回补形态(点击已摘除、下帧矿重现):无旧坐标可配对 → 按未配对新现重掷,新猜测无偏。
    """
    prev = gs.spheres.value
    old_coords = [(int(p[1]), int(p[2]))
                  for p in (prev.points if prev is not None else ())]
    gs.observe(gs.spheres, sight, evidence=(evidence if evidence else None),
               sig=obs_sig)
    new_coords = [(int(p[1]), int(p[2])) for p in sight.points]
    node = gs.node.value
    # plane 未知(首锚定前)用 0,仅作 evidence 注记;声明侧 check_ore_declared_level 对 node None 整段跳过,不依赖本值
    plane = int(node.plane) if node is not None else 0

    # —— 步序 3:容差配对 → 键重挂(值不变不重掷)——
    pairs = _pair_tolerance(old_coords, new_coords)
    rewards: dict[str, OreReward] = (
        dict(gs.ore_rewards.value) if gs.ore_rewards.value is not None else {})
    rekeyed_any = False
    for i in sorted(pairs):
        old_key = _ore_key(old_coords[i])
        new_key = _ore_key(new_coords[pairs[i]])
        if old_key != new_key and old_key in rewards:
            rewards[new_key] = rewards.pop(old_key)
            rekeyed_any = True
    if rekeyed_any:
        gs.write_logic_rand(gs.ore_rewards, rewards,
                            produced_by=_ATTACH_PRODUCER,
                            evidence=f'ore_gen_rekey#p{plane}', sig=hook_sig)

    # —— 步序 4:生成集 = 无附着的现役身份 ——
    gen_coords = [xy for xy in new_coords if _ore_key(xy) not in rewards]
    if gen_coords:
        level = gs.level.value
        if level is None:
            # 本帧不生成(种子恒写 level=3,生产近乎不可达,保真防御):该批身份仍无键,下帧自动再进生成集
            pass
        else:
            pending = tuple(gs.ore_declared_pending.value or ())
            done = tuple(gs.ore_declared_done.value or ())
            # 出队当前 plane 声明条目,按生成集大小截断(余量留队,下帧新现再附着;
            # generate 的「构造方保证 declared ≤ coords」契约由此成立)
            consumed = [e for e in pending if e[1] == plane][:len(gen_coords)]
            from sr_od.application.currency_war.kernel.cw_action_report import (
                action_sampling_rng,
            )
            generated = generate_ore_rewards(
                tuple(e[2] for e in consumed), tuple(gen_coords), int(level),
                action_sampling_rng(_ORE_GEN_RNG_KEY, None))
            # 新 dict 合并,禁就地改步序 3 已写入 Field 的同一对象(frozen 帧替换语义,持旧引用的读者不被污染)
            merged = dict(rewards)
            merged.update(generated)
            gs.write_logic_rand(
                gs.ore_rewards, merged, produced_by=_ATTACH_PRODUCER,
                evidence=f'ore_gen#p{plane}+{len(gen_coords)}', sig=hook_sig)
            if consumed:
                # 声明消费写 = pending 移除 + done 追加(消费与标记原子;done = 幂等守卫第二分支)
                gs.write_logic(
                    gs.ore_declared_pending,
                    tuple(e for e in pending if e not in consumed),
                    produced_by=_DECLARE_PRODUCER, sig=hook_sig)
                gs.write_logic(
                    gs.ore_declared_done,
                    done + tuple((e[0], e[1]) for e in consumed),
                    produced_by=_DECLARE_PRODUCER, sig=hook_sig)

    # —— 步序 5:未配对消失身份 → 清洗 ——
    cur = gs.ore_rewards.value
    if cur:
        dead_keys = {_ore_key(old_coords[i])
                     for i in range(len(old_coords)) if i not in pairs}
        cleaned = {k: v for k, v in cur.items() if k not in dead_keys}
        if len(cleaned) != len(cur):
            gs.write_logic_rand(gs.ore_rewards, cleaned,
                                produced_by=_ATTACH_PRODUCER,
                                evidence='ore_gen_cleanup', sig=hook_sig)


def report_giftbox_sight_observed(gs: GameState, readings: tuple[int, ...], *,
                                  sig: ChannelSig,
                                  evidence: str = '') -> None:
    """giftbox_sight 观察写端单一挂接入口(live = 备战观察 heavy 段;sim 零接入,sim 无板件;纯旁路证据观察域)。
    上报语义:``readings`` 空 → no-op 零写(本帧无样本,无「空读」形态,与 spheres「空读照写 count=0」语义分化);
    非空 → 一次 ``gs.observe`` 整条替换写(部分件读不出 = 可读子集替换写,不可读件上一帧读数丢失)。
    运行时零比较零纠偏:不读 ``pending_item_opens``、不做模型↔观察比较,逻辑态恒由模型事件链更新;
    ``evidence`` 传非空(空串经 observe 转 None 后 prov 无行,校准时间线失效)。
    """
    if not readings:
        return
    gs.observe(gs.giftbox_sight, tuple(int(n) for n in readings),
               evidence=(evidence if evidence else None), sig=sig)


def check_ore_declared_level(gs: GameState, *, hook_sig: ChannelSig) -> None:
    """声明入队/过期电平检查(live 判定点 = 每个 heavy 帧 ``observe_prep_screen`` 回执后、spheres 写之前;
    sim = 节点窗起点,接入归两端调用点)。电平触发(无边沿检测、无帧间记忆、无 op 成员):
    - plane 取 ``gs.node.value.plane`` 回执后现值;None = 首锚定前,本帧不检查,下一 heavy 帧兜住
      (禁找「旧 plane 现值」,回执后已无旧值可用);
    - 入队(电平):active_env 现值 ∈ ENV_ORE_GRANTS ∧ (env, plane) ∉ pending ∧ ∉ done →
      追加 ``(env, plane, ENV_ORE_GRANTS[env][plane-1])``;位面 1 晚选环境、位面 2/3 过渡、
      恢复局续跑同由此一式闭合;
    - 过期(电平清理):移除 pending/done 中 plane ≠ 当前 plane 的条目
      (evidence ``ore_declared_expired#p{old}``)。plane 误读抖动 = 位面内至多重发一条声明,
      观察收尾自愈,接受并披露。
    """
    node = gs.node.value
    if node is None or node.plane is None:
        return
    plane = int(node.plane)
    from sr_od.application.currency_war.kernel.cw_investments import (
        ENV_ORE_GRANTS,
    )
    env = gs.active_env.value
    pending = tuple(gs.ore_declared_pending.value or ())
    done = tuple(gs.ore_declared_done.value or ())
    # 守卫键 = (env, plane) 投影(pending 元素带第三位 gold,二元组对三元组列表做成员判定恒 False,守卫会静默失效)
    pending_keys = {(e, p) for e, p, _g in pending}
    golds = ENV_ORE_GRANTS.get(env) if env is not None else None
    if golds is not None and 0 < plane <= len(golds) \
            and (env, plane) not in pending_keys \
            and (env, plane) not in done:
        gs.write_logic(
            gs.ore_declared_pending,
            pending + ((env, plane, int(golds[plane - 1])),),
            produced_by=_DECLARE_PRODUCER, sig=hook_sig)
        pending = pending + ((env, plane, int(golds[plane - 1])),)
    for old_plane in sorted(
            {p for _e, p, _g in pending if p != plane}
            | {p for _e, p in done if p != plane}):
        new_pending = tuple(e for e in pending if e[1] != old_plane)
        if new_pending != pending:
            gs.write_logic(gs.ore_declared_pending, new_pending,
                           produced_by=_DECLARE_PRODUCER,
                           evidence=f'ore_declared_expired#p{old_plane}',
                           sig=hook_sig)
            pending = new_pending
        new_done = tuple(e for e in done if e[1] != old_plane)
        if new_done != done:
            gs.write_logic(gs.ore_declared_done, new_done,
                           produced_by=_DECLARE_PRODUCER,
                           evidence=f'ore_declared_expired#p{old_plane}',
                           sig=hook_sig)
            done = new_done
