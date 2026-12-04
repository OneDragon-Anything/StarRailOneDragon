"""环境条件发放 kernel:连胜/刷新次数/利息累计/首领节点/合并升星/晶矿开启计数/同战共现触发检查 + 持续伤害契约条件分支(猜测写+证实)+ 上场锁守卫判定 + 赠卡锁完胜提前检查 + 宝钻获得回调。
live 与 sim 两端共用本模块函数,条件判定不漂移。
通道分工(硬约束):装备发放走 write_logic_rand(库存落位游戏侧决定,观察整表覆盖自动纠偏),done 追加走 write_logic,回调三写(diamond_count/deploy_cap/back_layout)走 observe——live 不调回调,三域 live 写端 = 观察识别器,逻辑侧禁写。
sig 单形态:触发函数的 sig 入参必须 logic_action / logic_hook 族(obs 族进 write_logic_rand 即炸渠道族校验);是否含 rng 逐函数标注。
边界披露(显式接受):发放后同窗的确定性 equips 写会把字段来源翻成纯 logic,下一 heavy 帧观察失配告警(值由观察采新,续跑即愈);中断恢复局 done 为空,首个 streak ≥ 阈值结算触发发放 = 最佳猜测;OCR 假阳假发放永久占据一次性(done 不回收)。
"""
from __future__ import annotations

import random

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_effect_inventory import (
    CounterKey,
)
from sr_od.application.currency_war.kernel.cw_gain_chain import (
    GAIN_CHAIN_PRODUCER,
    _node_frame,
    gain_character,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    DEPLOYED_BACK_CAPACITY_MAX,
    BenchView,
    ChannelSig,
    DeployedView,
    GameState,
    Unit,
    _emit_defect,
    back_capacity_of,
    effective_node_pos,
    level_of,
)
from sr_od.application.currency_war.kernel.cw_investments import (
    ENV_BATTLE_GRANTS,
    ENV_BOSS_GRANTS,
    ENV_DELAYED_ITEM_GRANTS,
    ENV_DEPLOY_LOCK_GRANTS,
    ENV_INTEREST_GRANTS,
    ENV_MERGE_GRANTS,
    ENV_ORE_OPEN_GRANTS,
    ENV_PICK_GRANTS,
    ENV_REFRESH_GRANTS,
    ENV_STREAK_GRANTS,
    STRATEGY_PERFECT_RESCUE_GRANTS,
    RandomCharSpec,
)
from sr_od.application.currency_war.kernel.cw_node_schedule import (
    sequence_next,
    sequence_prev,
)
from sr_od.application.currency_war.kernel.cw_pool import grant_char_pool

#: 触发函数两写(发放/done)的写入者标识(journal/台账过滤键)。
_PRODUCER: str = 'env_conditional_grant'

#: done 域条件键:本局首次连胜达成(具名触发器)。
FIRST_STREAK_KEY: str = 'first_streak'

#: done 域条件键:刷新次数阈值触发器(每环境至多一个)。
REFRESH_THRESHOLD_KEY: str = 'refresh_threshold'

#: done 域条件键:利息累计阈值触发器(每环境至多一个)。
INTEREST_THRESHOLD_KEY: str = 'interest_threshold'

#: done 域条件键:随机星徽授予分支,键值携带发放装备名,格式 'star_grant#<装备名>'。
STAR_GRANT_KEY_PREFIX: str = 'star_grant#'

#: done 域条件键:首领节点周期发放,每节点一键,格式 'boss#<位面>-<轮>'。
BOSS_NODE_KEY_PREFIX: str = 'boss#'

#: 持续伤害契约条件分支的注册环境名(条件门与契约键分支共用)。
#: 不入五张条件发放登记表:计数源无状态副本真值生产点,走猜测写+证实,非条件检查型。
DOT_CONTRACT_ENV: str = '持续伤害契约'

#: 持续伤害契约条件分支发放物注册名(猜测写/幂等守卫/证实判据共用身份)。
_DOT_CHAR: str = '黑天鹅'

#: done 域条件键:持续伤害契约条件分支证实,键在场 = 已证实封账,猜测写永久短路。
#: 一次性通道:卖出后不重发,done 不回收。
#: live 证实 = 备战观察含黑天鹅即证(不区分来源),sim 证实 = 进度键计数达阈值。
DOT_CONFIRM_KEY: str = 'dot_confirm'

#: done 域契约键前缀:'dot_anchor#<位面>-<轮>'(纯登记件,非门控)。
#: 开局三选一获取时不写 = 预期形态,缺记不影响猜测写/计数/证实任何一步。
DOT_ANCHOR_KEY_PREFIX: str = 'dot_anchor#'

#: done 域进度键前缀:'dot_battle#<k>'(k 从 1 起,append-only 逐战斗结算追加)。
#: 进度分支 sim 专用,live 不追加——live 计数真值由现实本身决定。
DOT_BATTLE_KEY_PREFIX: str = 'dot_battle#'

#: done 域条件键:晶矿开启阈值触发器,阈值嵌键,格式 'ore_open#<阈值>',每阈值一键(重复型通道)。
ORE_OPEN_THRESHOLD_KEY_PREFIX: str = 'ore_open#'

#: done 域条件键:同战共现触发器(星核猎手契约),每环境至多一个。
BATTLE_CO_PRESENCE_KEY: str = 'battle_co_presence'

#: done 域作用域键前缀:'deploy_lock_uid#<uid>',# 后载荷 = 赠卡实例号。
#: 完胜作用域隔离键:完胜改写(check_env_deploy_lock_perfect)只回退本键集内的 uid 锁记录,
#: 流萤等其他环境的锁记录不受同卡完胜加速(卡面「将其」= 本卡赠卡)。
DEPLOY_LOCK_UID_KEY_PREFIX: str = 'deploy_lock_uid#'

#: done 域条件键:状态副本发放域(环境 ∪ 策略)倒计时件完胜加速,每卡至多一个。
#: 消费端 = check_env_item_open_perfect 完胜改写,只回退本键集卡名的 pending_item_opens 条目解锁位。
DELAYED_OPEN_ACCEL_KEY: str = 'delayed_open_accel'

#: done 域条件键前缀:羁绊档位触发器,格式 'bond_tier_<档位>',每档一键,一次性封账降档再回不重发。
BOND_TIER_KEY_PREFIX: str = 'bond_tier_'

#: sim 条件分支证实的战斗结算数:active_env 门真后第 8 个战斗结算追加证实
#: (单位 = 战斗结算次数;非机制推导的代理口径——180 计数在 sim 无状态副本真值生产点)。
#: 计数值 = done 域 dot_battle# 键数。
ENV_DOT_CONFIRM_BATTLES: int = 8

#: 回调三写证据串;刻意不带 ``sim:engine`` 前缀——该前缀族 = sim 后端外部事件写,回调写不属该族。
_DIAMOND_EVIDENCE: str = 'env_diamond'

#: 财富宝钻注册名,cap 加成语义唯一适用装备(官方条目「拥有宝钻可以使团队规模上限 +1」)。
_RICH_DIAMOND: str = '财富宝钻'

#: 回调三写的渠道签名(obs 族——observe 渠道校验只收 obs 族),group_id 'sim:env-diamond' 三写同组。
#: actor 不引 sim 侧 ``SIM_ENGINE_ACTOR``——kernel→sim 模块级反向依赖禁止(sim 依赖 kernel,反向即环)。
_DIAMOND_SIG: ChannelSig = ChannelSig(family='obs', actor='EnvDiamondGrant',
                                      mode='synthesized',
                                      group_id='sim:env-diamond')

#: 羁绊档位发放两写的渠道签名(logic_hook 族——值回调上下文无上报 sig 可透传,函数内构)。
#: mode = compute 是 logic 两族唯一合法 mode,'synthesized' 属 obs 族专用。
_GRANT_SIG: ChannelSig = ChannelSig(family='logic_hook',
                                    actor='EnvBondTierGrant',
                                    mode='compute',
                                    group_id='env-bond-grant')


def check_env_streak_grants(gs: GameState, streak_after: int,
                            sig: ChannelSig) -> str | None:
    """结算连胜条件发放触发检查,调用点 = streak 落账之后(live = apply_settlement_cover 结算覆盖调用点后,sim = 结算分支 streak observe 后)。
    发放 = equips 尾部追加(write_logic_rand)+ done 追加(write_logic)两笔相邻写;返回被发装备名,None = 未发放——sim 据返回值决定是否调宝钻回调,live 忽略返回值。
    streak_after 为带符号连胜数(负 = 连败方向,≤0 → 未发放);sig 必须 logic_action / logic_hook 族(obs 族即炸渠道族校验);零 rng。equips 现值 None → 不发放也不标 done,下次结算自动重试。
    """
    env = gs.active_env.value
    if not env:
        return None
    grant = ENV_STREAK_GRANTS.get(env)
    if grant is None:
        return None
    if streak_after <= 0:
        return None
    threshold, equip_name = grant
    if streak_after < threshold:
        return None
    done = tuple(gs.env_grants_done.value or ())
    if (env, FIRST_STREAK_KEY) in done:
        return None
    base = gs.equips.value
    if base is None:
        return None
    evidence = f'env_grant#{env}#streak{threshold}'
    gs.write_logic_rand(gs.equips, list(base) + [equip_name],
                        produced_by=_PRODUCER, evidence=evidence, sig=sig)
    gs.write_logic(gs.env_grants_done,
                   done + ((env, FIRST_STREAK_KEY),),
                   produced_by=_PRODUCER, evidence=evidence, sig=sig)
    return equip_name


def check_env_refresh_grants(gs: GameState, sig: ChannelSig) -> str | None:
    """刷新次数条件发放触发检查,唯一调用点 = 刷新上报函数 report_action_refresh_shop_param 尾部(第 N 次刷新动作窗内)。
    发放 = 金 + 装备(仅装备入账分支非 None)+ done 三笔相邻写,同 evidence 同 sig;返回被发装备名,金-only 发放返回 None(返回值仅日志面消费)。
    gold / equips 缺任一承载 → 整体缓发不标 done,下次刷新自动重查——禁半发放(金已入账而装备永久漏发);sig 必须 logic_action 族(obs 族进 write_logic_rand 即炸);零 rng。
    """
    env = gs.active_env.value
    if not env:
        return None
    grant = ENV_REFRESH_GRANTS.get(env)
    if grant is None:
        return None
    count_key, threshold, gold_amount, equip_name = grant
    done = tuple(gs.env_grants_done.value or ())
    if (env, REFRESH_THRESHOLD_KEY) in done:
        return None
    count = (gs.effects.refresh_total if count_key == CounterKey.REFRESH_TOTAL
             else gs.effects.refresh_paid)
    if count < threshold:
        return None
    gold_now = gs.gold.value
    if gold_now is None:
        return None
    if equip_name is not None and gs.equips.value is None:
        # 装备库存从未观察:缺任一承载即整体缓发(禁半发放)
        return None
    evidence = f'env_grant#{env}#refresh{threshold}'
    gs.write_logic(gs.gold, int(gold_now) + gold_amount,
                   produced_by=_PRODUCER, evidence=evidence, sig=sig)
    if equip_name is not None:
        gs.write_logic_rand(gs.equips, list(gs.equips.value) + [equip_name],
                            produced_by=_PRODUCER, evidence=evidence, sig=sig)
    gs.write_logic(gs.env_grants_done,
                   done + ((env, REFRESH_THRESHOLD_KEY),),
                   produced_by=_PRODUCER, evidence=evidence, sig=sig)
    return equip_name


def check_env_interest_grants(gs: GameState, sig: ChannelSig) -> str | None:
    """利息累计条件发放触发检查,调用点 = 各收入刻先 gs.effects.record_interest_earned 落账再调本检查:sim 收入应用两处 + live 三来源计数刻。
    发放 = gain_character(1★,rand=False 具名单名确定发放)+ done 追加两笔相邻写;返回发放角色名(仅日志面消费,无行为分支)。bench 现值 None → 不发放不标 done(宁缺勿造),下次自动重查。
    sig 必须 logic_action / logic_hook 族(obs 族进写通道即炸渠道族校验);零 rng。
    """
    env = gs.active_env.value
    if not env:
        return None
    grant = ENV_INTEREST_GRANTS.get(env)
    if grant is None:
        return None
    threshold, char_name = grant
    done = tuple(gs.env_grants_done.value or ())
    if (env, INTEREST_THRESHOLD_KEY) in done:
        return None
    if gs.effects.interest_earned < threshold:
        return None
    if gs.bench.value is None:
        return None
    evidence = f'env_grant#{env}#interest{threshold}'
    gain_character(gs, char_name, 1, rand=False, sig=sig, evidence=evidence,
                   producer=_PRODUCER)
    gs.write_logic(gs.env_grants_done,
                   done + ((env, INTEREST_THRESHOLD_KEY),),
                   produced_by=_PRODUCER, evidence=evidence, sig=sig)
    return char_name


def check_env_boss_grants(gs: GameState, *, node_pos: tuple[int, int] | None,
                          rng: random.Random | None,
                          sig: ChannelSig) -> str | None:
    """首领节点条件发放触发检查,两端接入:live = observe_boss_briefing_screen 观察上报后 best-effort 调用(hist = settle_confirm 推进后的 boss 坐标),sim = cw_sim_backend._begin_node_window 的 boss 分支——两支天然互斥,done 短路兜第二层。
    node_pos = (位面, 轮) 的 NodePos 二元组;None → live hist 未建,坐标不可知禁猜。done 无本环境 star_grant# 前缀键(星徽绑定缺失)→ 零写,该节点漏发。
    发放 = 绑定星徽名解池 → rng.choice 采样 → gain_character(1★,rand=True)+ done 追加 boss 键;池空 → None 短路留 log 不标 done;返回角色名(仅日志面消费)。sig 必须 logic_action / logic_hook 族;含采样:rng 缺省回退自掷(live 猜测口径,观察校准;sim 传流键 = 状态副本真值)。
    """
    env = gs.active_env.value
    if not env:
        return None
    if env not in ENV_BOSS_GRANTS:
        return None
    if node_pos is None:
        return None
    plane, round_num = int(node_pos[0]), int(node_pos[1])
    done = tuple(gs.env_grants_done.value or ())
    boss_key = f'{BOSS_NODE_KEY_PREFIX}{plane}-{round_num}'
    if (env, boss_key) in done:
        return None
    bind_keys = [k for e, k in done
                 if e == env and k.startswith(STAR_GRANT_KEY_PREFIX)]
    if not bind_keys:
        # 绑定缺失(分支1 未发放,典型 = 无快照接管局):宁缺勿造零写
        return None
    if gs.bench.value is None:
        return None
    star_name = bind_keys[0][len(STAR_GRANT_KEY_PREFIX):]
    faction = (star_name[:-len('星徽')] if star_name.endswith('星徽')
               else '')
    # 池 = 规格域 ∩ 当时牌库:开拓者双形态合并随池基底收尾,未解锁专家剔除。
    # faction 空 = 星徽名无后缀畸形,spec 双空 → 恒空池,走下方守卫零写。
    pool = grant_char_pool(gs, RandomCharSpec(faction=faction, star=1))
    if not pool:
        # 构建期已校验池非空,运行期再空 = 注册表漂移或全专家域未解锁;零写留 log 防御分支,不标 done。
        log.warning(f'[cw-env-grants] 首领节点羁绊池空(注册表漂移?):'
                    f'{env} star={star_name!r} faction={faction!r}')
        return None
    roll_rng = rng if rng is not None else random.Random()
    name = roll_rng.choice(pool)
    evidence = f'env_grant#{env}#boss{plane}-{round_num}'
    gain_character(gs, name, 1, rand=True, sig=sig, evidence=evidence,
                   producer=_PRODUCER)
    gs.write_logic(gs.env_grants_done, done + ((env, boss_key),),
                   produced_by=_PRODUCER, evidence=evidence, sig=sig)
    return name


#: 合并升星触发发放的采样分支具名键。
ENV_MERGE_GRANT_RNG_TOOL: str = 'env_merge_grant'


def check_env_merge_grants(gs: GameState, facts: tuple[tuple[str, int], ...],
                           *,
                           sig: ChannelSig) -> tuple[str, ...]:
    """合并升星触发发放检查(事件携带事实,无 done——每个升星事件恰好经过发火点一次):调用点 = 四发火点收尾(买牌上报/补给单位入账分支/晶矿角色入账分支/获得链顶层 gain_character),均在各自全部字段写毕后调用。
    facts 逐条 (char_id, new_star) 过滤触发角色集,每条命中 → 池内均匀采样 1 名 gain_character(1★,恒 rand=True)+ 效果串一条 env_merge_grant:<名>;同窗多条 facts 逐条发。rng = action_sampling_rng('env_merge_grant', None) 函数内解析(注入槽 = sim 状态副本真值,回退自掷 = live 猜测口径);发放物不在触发集,递归安全,链天然终止;sig 必须 logic_action / logic_hook 族。
    另挂策略卡(飞光·映月)费用档升星写端,插入位置 = 本函数入口(条件矩阵之前):gating = 档字段已观察(非 None = 已持卡,未拿卡不触变费),写值只升不降(游戏真值按最高星计,模型同口径)。
    """
    # 飞光·映月升星拍:镜流合成事件 2★→3 费 / 3★→5 费。
    # 3★(注册表起始费恒等值)也显式写,保留「已拿卡」事实,与 None = 未拿卡两态可分。
    held = getattr(gs.yingyue_cost_tier, 'value', None)
    if held is not None:
        for cid, new_star in facts:
            if cid == '镜流' and new_star >= 2:
                nxt = 5 if new_star >= 3 else 3
                if nxt > held:
                    gs.write_logic(gs.yingyue_cost_tier, nxt,
                                   produced_by=GAIN_CHAIN_PRODUCER,
                                   evidence='env_merge_yingyue_tier', sig=sig)
                    held = nxt
    env = gs.active_env.value
    if not env:
        return ()
    grant = ENV_MERGE_GRANTS.get(env)
    if grant is None:
        return ()
    triggers, pool = grant
    hits = [cid for cid, _new_star in facts if cid in triggers]
    if not hits:
        return ()
    # action_sampling_rng 住上报函数族包,函数内惰性 import,避免 kernel 模块级反向依赖(破环)。
    from sr_od.application.currency_war.kernel.cw_action_report import (
        action_sampling_rng,
    )
    roll_rng = action_sampling_rng(ENV_MERGE_GRANT_RNG_TOOL, None)
    effects: list[str] = []
    for _cid in hits:
        name = roll_rng.choice(pool)
        gain_character(gs, name, 1, rand=True, sig=sig,
                       evidence=f'env_merge_grant:{env}',
                       producer=GAIN_CHAIN_PRODUCER)
        effects.append(f'env_merge_grant:{name}')
    return tuple(effects)


#: 晶矿开启触发发放的采样分支具名键。
ORE_OPEN_GRANT_RNG_TOOL: str = 'env_ore_open_grant'


def check_env_ore_open_grants(gs: GameState, sig: ChannelSig
                              ) -> tuple[str, ...]:
    """晶矿开启计数触发发放检查,唯一调用点 = 采晶矿上报函数 report_action_collect_ore_param 尾部(批内计数入账后、同动作窗内);触发注册表 = cw_investments.ENV_ORE_OPEN_GRANTS,计数载体 = gs.effects.ore_open_total。返回本次发放角色名列表(仅日志面消费,调用方不分支)。
    阈值 loop:t 从登记表首阈值起,ore_open#<t> 已在 done 则 t += 步长跳过,t > ore_open_total = 未达标。先守卫后发放:随机分支池非空才发,空 → 整体缓发不标 done——半发放会在下批重触发同一阈值时重复发放,重复发放比漏发更劣;sig 必须由调用方传 logic_action / logic_hook 族。
    发放 = 具名角色逐个 + 随机分支池内均匀采样 1 名,各 gain_character(1★,两分支恒 rand=True——晶矿开启计数为未验证推演,按随机态定级走台账纠偏 + bench 首观察覆盖);done 与落位成败解耦(溢出位被占时该阈值第二分支漏发 = 接受面)。rng = action_sampling_rng(ORE_OPEN_GRANT_RNG_TOOL, None) 函数体内惰性解析,首个未封账达标阈值确认后才取(无命中不消耗采样流键)。
    """
    env = gs.active_env.value
    if not env:
        return ()
    grant = ENV_ORE_OPEN_GRANTS.get(env)
    if grant is None:
        return ()
    if gs.bench.value is None:
        return ()
    first_threshold, step, named_chars, random_faction = grant
    done = tuple(gs.env_grants_done.value or ())
    total = gs.effects.ore_open_total
    roll_rng: random.Random | None = None
    granted: list[str] = []
    t = first_threshold
    while t <= total:
        key = f'{ORE_OPEN_THRESHOLD_KEY_PREFIX}{t}'
        if (env, key) in done:
            t += step   # 已封账:推进找下一个未封账阈值(断档续发)
            continue
        pool = grant_char_pool(gs, RandomCharSpec(faction=random_faction, star=1))
        if not pool:
            # 整体缓发(先守卫后发放,禁半发放;生产不可达的防御分支:注册表漂移或全专家域未解锁)。
            log.warning(f'[cw-env-grants] 晶矿随机羁绊池空(注册表漂移?):'
                        f'{env} faction={random_faction!r}')
            break
        if roll_rng is None:
            # action_sampling_rng 住上报函数族包,函数内惰性 import,避免 kernel 模块级反向依赖(破环)。
            from sr_od.application.currency_war.kernel.cw_action_report import (
                action_sampling_rng,
            )
            roll_rng = action_sampling_rng(ORE_OPEN_GRANT_RNG_TOOL, None)
        evidence = f'env_grant#{env}#ore_open{t}'
        for name in named_chars:
            gain_character(gs, name, 1, rand=True, sig=sig,
                           evidence=evidence, producer=_PRODUCER)
            granted.append(name)
        random_name = roll_rng.choice(pool)
        gain_character(gs, random_name, 1, rand=True, sig=sig,
                       evidence=evidence, producer=_PRODUCER)
        granted.append(random_name)
        gs.write_logic(gs.env_grants_done, done + ((env, key),),
                       produced_by=_PRODUCER, evidence=evidence, sig=sig)
        done = done + ((env, key),)
        t += step
    return tuple(granted)


def check_env_battle_grants(gs: GameState, sig: ChannelSig) -> str | None:
    """同战共现条件发放触发检查,唯一调用点 = report_node_advance settle_confirm 分支(分支在 advance_node_effective 真推进之后,重复上报结构性不重查)。
    共现判定:在场 char_id 集取自上阵单位(bench 不算,胜负不计),登记表逐组 set(group) & present 非空、全组满足(组间 AND、组内 OR)。
    发放 = 顶层四笔相邻写(同 evidence 前缀 env_grant#<env>#battle):发号 uid(env_grant_uid_seq 现值 + 1 写回)→ gain_character(1★,rand=False,uid=uid 实例号随行)→ 生效序位沿节点日程表步进 deploy_lock_nodes 步(遇 None 停留最后合法值)+ 锁域写 → done 追加;落位成败与登记解耦。sig 必须 logic_action / logic_hook 族;零 rng;返回发放角色名(仅日志面消费,无行为分支)。
    """
    env = gs.active_env.value
    if not env:
        return None
    grant = ENV_BATTLE_GRANTS.get(env)
    if grant is None:
        return None
    done = tuple(gs.env_grants_done.value or ())
    if (env, BATTLE_CO_PRESENCE_KEY) in done:
        return None
    if gs.deployed.value is None:
        return None
    if gs.bench.value is None:
        return None
    eff = effective_node_pos(gs)
    if eff is None:
        return None
    from sr_od.application.currency_war.kernel.cw_faction_callbacks import (
        _iter_field_units,
    )
    present = {str(u.char_id) for u in _iter_field_units(gs.deployed.value)}
    if not all(any(name in present for name in group)
               for group in grant.presence_groups):
        return None
    evidence = f'env_grant#{env}#battle'
    uid = int(gs.env_grant_uid_seq.value or 0) + 1
    gs.write_logic(gs.env_grant_uid_seq, uid, produced_by=_PRODUCER,
                   evidence=f'{evidence}#uid', sig=sig)
    gain_character(gs, grant.reward_char, 1, rand=False, sig=sig,
                   evidence=evidence, producer=_PRODUCER, uid=uid)
    unlock = eff
    for _ in range(grant.deploy_lock_nodes):
        nxt = sequence_next(unlock, gs.node_seq_by_plane.value)
        if nxt is None:
            break   # 局终方向无后继:停留最后合法值(锁已无消费面)
        unlock = nxt
    locks = tuple(gs.env_grant_deploy_locks.value or ())
    gs.write_logic(gs.env_grant_deploy_locks,
                   locks + ((grant.reward_char, uid, unlock),),
                   produced_by=_PRODUCER, evidence=evidence, sig=sig)
    gs.write_logic(gs.env_grants_done,
                   done + ((env, BATTLE_CO_PRESENCE_KEY),),
                   produced_by=_PRODUCER, evidence=evidence, sig=sig)
    return grant.reward_char


def check_env_deploy_lock_perfect(gs: GameState, sig: ChannelSig
                                  ) -> tuple[str, ...]:
    """完胜提前检查(环境随机赠卡锁家族,登记表 = cw_investments.ENV_DEPLOY_LOCK_GRANTS):唯一调用点 = report_node_advance settle_confirm 分支(check_env_battle_grants 调用邻位;真推进之后,重复上报结构性不重查)。
    判据 = 结算胜利 ∧ 本节点未损失小队生命值 = 结算环尾行 killed=True ∧ 尾行 hp_after 与前一行 hp_after 持平(瞬时位 settlement_perfect_rescue True = 损血局亦判完胜);环不足两行(首战)或任一侧 hp_after None → 不判定(宁缺勿造)。偏差面:战斗外 hp 写事件(选卡时点扣血类)误计为本节点损血 → 漏判完胜,方向单一偏严。
    作用域 = env_grants_done 中 perfect_win_accel=True 环境的 deploy_lock_uid#<uid> 键集(异环境锁记录不受本卡完胜加速);改写 = unlock 沿序列表前驱回退一步(sequence_prev;P1 首节点前驱不存在 = 不回退留原值),unlock ≤ 生效序位不动,多次完胜每帧各回退一步。sig 必须 logic_action / logic_hook 族;零 rng;返回效果串元组(每回退一条 env_deploy_lock_perfect:<名>@<位>-<轮>,空 = 零改写;仅日志面消费)。"""
    if effective_node_pos(gs) is None:
        return ()
    rows = gs.settlement_ring.last_two_rows()
    if len(rows) < 2:
        return ()
    tail, prev = rows[-1], rows[-2]
    if tail.killed is not True:
        return ()
    if tail.hp_after is None or prev.hp_after is None:
        return ()
    if int(tail.hp_after) != int(prev.hp_after) \
            and not gs.settlement_perfect_rescue.value:
        return ()
    done = tuple(gs.env_grants_done.value or ())
    scope_uids: set[int] = set()
    for env_name, grant in ENV_DEPLOY_LOCK_GRANTS.items():
        if not grant.perfect_win_accel:
            continue
        for e, key in done:
            if e != env_name or not key.startswith(DEPLOY_LOCK_UID_KEY_PREFIX):
                continue
            try:
                scope_uids.add(int(key[len(DEPLOY_LOCK_UID_KEY_PREFIX):]))
            except ValueError:
                continue   # 畸形键跳过(宁缺勿造,禁猜)
    if not scope_uids:
        return ()
    eff = effective_node_pos(gs)
    new_locks: list[tuple[str, int, tuple[int, int]]] = []
    effects: list[str] = []
    changed = False
    for char, uid, unlock in tuple(gs.env_grant_deploy_locks.value or ()):
        if uid in scope_uids and unlock > eff:
            prev_pos = sequence_prev(unlock, gs.node_seq_by_plane.value)
            if prev_pos is not None:
                new_locks.append((char, uid, prev_pos))
                effects.append(f'env_deploy_lock_perfect:'
                               f'{char}@{prev_pos[0]}-{prev_pos[1]}')
                changed = True
                continue
        new_locks.append((char, uid, unlock))
    if changed:
        gs.write_logic(gs.env_grant_deploy_locks, tuple(new_locks),
                       produced_by=_PRODUCER,
                       evidence='env_deploy_lock_perfect', sig=sig)
    return tuple(effects)


def check_env_item_open_perfect(gs: GameState, sig: ChannelSig
                                ) -> tuple[str, ...]:
    """完胜回退检查(状态副本发放域〔环境 ∪ 策略〕倒计时件家族,登记表 = cw_investments.ENV_DELAYED_ITEM_GRANTS):唯一调用点 = report_node_advance settle_confirm 分支(check_env_deploy_lock_perfect 调用邻位;真推进之后,重复上报结构性不重查)。
    判据 = check_env_deploy_lock_perfect 同判据(结算胜利 ∧ 本节点未损失小队生命值;环不足两行或任一侧 hp_after None 不判定)。
    作用域 = env_grants_done 中本表 perfect_win_accel=True 卡名的 delayed_open_accel 键集(键查表卡名无关,通用卡名键);改写 = pending_item_opens 中件名命中作用域 ∧ unlock > 生效序位的条目各沿序列表前驱回退一步,unlock ≤ 生效序位(已到点)不动,多次完胜每帧各回退一步。sig 必须 logic_action / logic_hook 族;零 rng;返回效果串元组(每回退一条 item_open_perfect:<件名>@<位>-<轮>,空 = 零改写;仅日志面消费)。"""
    if effective_node_pos(gs) is None:
        return ()
    rows = gs.settlement_ring.last_two_rows()
    if len(rows) < 2:
        return ()
    tail, prev = rows[-1], rows[-2]
    if tail.killed is not True:
        return ()
    if tail.hp_after is None or prev.hp_after is None:
        return ()
    if int(tail.hp_after) != int(prev.hp_after) \
            and not gs.settlement_perfect_rescue.value:
        return ()
    done = tuple(gs.env_grants_done.value or ())
    scope_items: set[str] = set()
    for env_name, grant in ENV_DELAYED_ITEM_GRANTS.items():
        if not grant.perfect_win_accel:
            continue
        if (env_name, DELAYED_OPEN_ACCEL_KEY) not in done:
            continue
        scope_items.add(grant.item)
    if not scope_items:
        return ()
    eff = effective_node_pos(gs)
    new_queue: list[tuple[str, tuple[int, int]]] = []
    effects: list[str] = []
    changed = False
    for item, unlock in tuple(gs.pending_item_opens.value or ()):
        if item in scope_items and unlock > eff:
            prev_pos = sequence_prev(unlock, gs.node_seq_by_plane.value)
            if prev_pos is not None:
                new_queue.append((item, prev_pos))
                effects.append(f'item_open_perfect:'
                               f'{item}@{prev_pos[0]}-{prev_pos[1]}')
                changed = True
                continue
        new_queue.append((item, unlock))
    if changed:
        gs.write_logic(gs.pending_item_opens, tuple(new_queue),
                       produced_by=_PRODUCER,
                       evidence='env_item_open_perfect', sig=sig)
    return tuple(effects)


# ===== 策略卡完胜判定改写检查 =====

#: 完胜判定改写写端署名(写端 = check_strategy_perfect_rescue,结算位改写拍)。
_PERFECT_RESCUE_PRODUCER: str = 'strategy_perfect_rescue'

#: 完胜判定改写触发卡规范名(现单成员,函数体点名;表 dict 形为后续改写卡预留)。
_PERFECT_RESCUE_CARD: str = '都是这家伙的错！'

#: 配额一次性标志位键前缀,完整键 = <前缀><卡名>#<已耗序号>,判定只数前缀不依赖序号取值。
#: 统一计数形,禁布尔形——配额 >1 时布尔判定把部分耗尽误判耗尽 = 静默漏发。
_PERFECT_RESCUE_LATCH_PREFIX: str = 'perfect_rescue#'


def check_strategy_perfect_rescue(gs: GameState, sig: ChannelSig
                                  ) -> tuple[str, ...]:
    """策略卡完胜判定改写检查(【命运圣杯星徽】id 352801 触发器,登记表 = cw_investments.STRATEGY_PERFECT_RESCUE_GRANTS):唯一调用点 = report_node_advance settle_confirm 分支,先于两完胜判据消费函数——改写先于消费。判据权威版本 = docs/game/currency_war/research/combat.md §3。
    判据 = 结算环尾行 killed=True ∧ 相邻两帧 hp_after 差 ≠ 0(胜利但损血,可救援;真完胜 hp 持平无需救援)∧ deployed 视图任一单位携带徽名 ∧ 配额未耗尽;环 <2 行 / 任一侧 hp_after None / killed≠True / deployed 未观察 → 不判定(偏严,禁猜)。
    成立 → 三笔:配额键 perfect_rescue#<卡名>#<已耗序> 追加(前缀计数 < 配额放行)、瞬时位 settlement_perfect_rescue 写 True(两完胜判据 hp 持平判定的旁路)、sim 门内出售 deployed 序首个携带者(槽置 None + 定长视图重建写 + 退款金 observe + 装备回收;live 零写,游戏自执行出售);不成立 → 瞬时位写 False(每次判定重写)。sim 结构性休眠:徽携带恒假,恒零救援。sig 必须 logic_action / logic_hook 族;零 rng;返回效果串元组(救援成立一条 strategy_perfect_rescue:<出售角色名>,空 = 零救援;仅日志面消费)。"""
    if _PERFECT_RESCUE_CARD not in (gs.active_strategies.value or []):
        return ()
    equip, quota = STRATEGY_PERFECT_RESCUE_GRANTS[_PERFECT_RESCUE_CARD]
    frame = _node_frame(gs)
    evidence = f'strategy_perfect_rescue:{_PERFECT_RESCUE_CARD}'

    def _mark(value: bool) -> None:
        gs.write_logic(gs.settlement_perfect_rescue, value,
                       produced_by=_PERFECT_RESCUE_PRODUCER,
                       evidence=f'{evidence}:mark', sig=sig)

    done = tuple(gs.strategy_conditional_done.value or ())
    spent = sum(1 for k in done
                if k.startswith(
                    f'{_PERFECT_RESCUE_LATCH_PREFIX}'
                    f'{_PERFECT_RESCUE_CARD}#'))
    if spent >= quota:
        _mark(False)
        return ()
    rows = gs.settlement_ring.last_two_rows()
    if len(rows) < 2:
        _mark(False)
        return ()
    tail, prev = rows[-1], rows[-2]
    if tail.killed is not True \
            or tail.hp_after is None or prev.hp_after is None:
        _mark(False)
        return ()
    if int(tail.hp_after) == int(prev.hp_after):
        # 真完胜(未损血):改写无效果面,零救援。
        _mark(False)
        return ()
    view = gs.deployed.value
    if view is None:
        # 部署视图未观察:携带判定无基准,宁缺勿造零救援(偏严禁猜)。
        _mark(False)
        return ()
    # 出售对象 = deployed 序首个携带者:前排子表优先、排内物理槽号序。
    # 动态子表直读,不经定长 10 截断桥——扩格帧后排扩展格携带者可命中。
    front = list(view.front_slots or [])
    back = list(view.back_slots or [])
    sold: Unit | None = None
    for row in (front, back):
        for i, u in enumerate(row):
            if u is not None and equip in (u.equips or []):
                sold = u
                row[i] = None
                break
        if sold is not None:
            break
    if sold is None:
        _mark(False)
        return ()
    # ① 配额一次性标志位(计数形,序号 = 写入时点「已耗+1」快照,判定只数前缀)。
    gs.write_logic(gs.strategy_conditional_done,
                   done + (f'{_PERFECT_RESCUE_LATCH_PREFIX}'
                           f'{_PERFECT_RESCUE_CARD}#{spent + 1}',),
                   produced_by=_PERFECT_RESCUE_PRODUCER,
                   evidence=evidence, sig=sig)
    # ② 瞬时位置位(消费端两完胜判据行的 hp 持平判定旁路)。
    _mark(True)
    # ③ 出售写状态分支(sim 门内状态副本写;live 游戏自执行出售零写观察覆盖)。
    from sr_od.application.currency_war.sim.cw_sim_ports import (
        sim_backend_installed,
    )
    if sim_backend_installed():
        # 槽写(定长保持,槽置 None 不移位;禁空列表违定长不变量)
        gs.write_logic(gs.deployed, DeployedView(front_slots=front,
                                                 back_slots=back),
                       produced_by=_PERFECT_RESCUE_PRODUCER,
                       evidence=f'{evidence}:sell', sig=sig)
        # 退款金 observe 笔(金面 sim 结算 observe 惯例,obs 族签名函数内自构)。
        from sr_od.application.currency_war.kernel.cw_economy import (
            bench_char_cost,
            sell_refund,
        )
        from sr_od.application.currency_war.sim.cw_sim_base import (
            obs_sig,
            sim_evidence,
        )
        refund = sell_refund(int(getattr(sold, 'star', 1) or 1),
                             bench_char_cost(sold, gs))
        gs.observe(gs.gold, int(gs.gold.value or 0) + refund,
                   evidence=sim_evidence(
                       f'strategy_perfect_rescue:gold:{frame}'),
                   sig=obs_sig(group_id='sim:strategy'))
        # 装备回收第三笔(sold.equips 非空追加回库存)——防 sim 穿戴面激活后徽随救援出售静默消失。
        if sold.equips:
            gs.write_logic(gs.equips,
                           list(gs.equips.value or []) + list(sold.equips),
                           produced_by=_PERFECT_RESCUE_PRODUCER,
                           evidence=f'{evidence}:equips:{frame}', sig=sig)
    return (f'strategy_perfect_rescue:{sold.char_id}',)


def deploy_lock_block_reason(gs: GameState, unit: Unit) -> str | None:
    """上场锁守卫判定,消费 = move_unit 统一拖动上报上场分支。
    实例匹配 = unit.uid 非空 ∧ 锁记录同 uid ∧ effective_node_pos(gs) < 解锁序位(元组字典序)→ 返回拒绝原因串 'deploy_locked:<char>#uid<uid>#unlock<位>-<轮>';无命中 → None。
    unit.uid None(购入/观察重建/合成产物单位)= 天然放行;生效序位缺读无比对基准 = fail-open 放行;锁域只登记不清理——到期 = 生效序位 ≥ 解锁序位比对自愈,卖牌/合成消耗后锁记录孤悬永不匹配。"""
    if unit.uid is None:
        return None
    eff = effective_node_pos(gs)
    if eff is None:
        return None
    for _char, uid, unlock in tuple(gs.env_grant_deploy_locks.value or ()):
        if uid == unit.uid and eff < unlock:
            return (f'deploy_locked:{_char}#uid{uid}'
                    f'#unlock{unlock[0]}-{unlock[1]}')
    return None


def _dot_char_in_bench_view(view: BenchView | None) -> bool:
    """备战席视图是否含黑天鹅(观察证实判据与幂等守卫的 bench 侧共用扫描;
    kind='unit' 且身份命中才算——占席道具/空槽不计)。"""
    if view is None:
        return False
    return any(s.kind == 'unit' and s.unit is not None
               and s.unit.char_id == _DOT_CHAR for s in view.slots)


def _dot_char_in_full_view(gs: GameState) -> bool:
    """全视图(备战 ∪ 上阵 ∪ 溢出)是否已含黑天鹅(猜测写幂等守卫);扫描域与 gain_character 3 合 1 扫描域同域(bench 槽表 + 上阵两排 + 溢出位身份串)。
    bench/deployed 未观察(None)= 视为不含——此时猜测写照发,链内 bench 未观察拒落档零写兜底。"""
    if _dot_char_in_bench_view(gs.bench.value):
        return True
    dep = gs.deployed.value
    if dep is not None:
        for u in list(dep.front_slots or []) + list(dep.back_slots or []):
            if u is not None and u.char_id == _DOT_CHAR:
                return True
    return str(gs.overflow_card.value or '') == _DOT_CHAR


def check_env_dot_grants(gs: GameState, sig: ChannelSig, *,
                         count_battle: bool = False,
                         bench_observation: BenchView | None = None,
                         ) -> str | None:
    """持续伤害契约条件分支触发检查(猜测写 + 证实),三个接入调用点共用本函数:live 结算覆盖窗猜测写 / live 备战屏观察证实 / sim 结算分支猜测写+进度累计+证实。
    结算窗分支(bench_observation 为 None):全视图(备战 ∪ 上阵 ∪ 溢出)已含黑天鹅 → 跳过猜测写;否则猜测写 gain_character(黑天鹅,1★,rand=True 认知通道随机态)。count_battle=True(sim 接入调用专用)→ 进度键 dot_battle#<k> 追加 done(k = 已有 dot_battle# 键数 + 1),k == ENV_DOT_CONFIRM_BATTLES 的那笔同窗相邻追加证实 done;进度键按环境连续累计,不随同局内重获得重置。
    观察证实分支(bench_observation 非 None,live 独有,插入位置 = 备战屏 bench 整表观察同步点之后):观察值含黑天鹅 && env active && 未证实 → done 追加证实;观察无黑天鹅 → 零写(猜测态由观察覆盖,下次结算重写 = 自愈循环)。live 无定时保底(证实只认备战观察,猜测写无时间/次数上限)。契约键 dot_anchor#<位面>-<轮> 纯登记件非门控,写入端 = cw_gain_chain.on_env_gained。sig 必须 logic_action / logic_hook 族;零 rng;返回 _DOT_CHAR = 本调用发生过写,None = 零写(仅日志面消费)。
    """
    env = gs.active_env.value
    if env != DOT_CONTRACT_ENV:
        return None
    done = tuple(gs.env_grants_done.value or ())
    if (env, DOT_CONFIRM_KEY) in done:
        return None
    if bench_observation is not None:
        if not _dot_char_in_bench_view(bench_observation):
            return None
        gs.write_logic(gs.env_grants_done,
                       done + ((env, DOT_CONFIRM_KEY),),
                       produced_by=_PRODUCER,
                       evidence='env_dot_confirm#obs', sig=sig)
        return _DOT_CHAR
    # 结算窗分支:猜测写(幂等守卫先行)
    wrote = False
    if not _dot_char_in_full_view(gs):
        frame = _node_frame(gs)
        gain_character(gs, _DOT_CHAR, 1, rand=True, sig=sig,
                       evidence=(f'env_dot_speculate#{frame}'
                                 if frame else 'env_dot_speculate'),
                       producer=_PRODUCER)
        wrote = True
    if count_battle:
        # 进度分支(sim 专用):k = 已有 dot_battle# 键数 + 1(append-only)。
        k = sum(1 for e, key in done if e == env
                and key.startswith(DOT_BATTLE_KEY_PREFIX)) + 1
        progress_key = (env, f'{DOT_BATTLE_KEY_PREFIX}{k}')
        gs.write_logic(gs.env_grants_done, done + (progress_key,),
                       produced_by=_PRODUCER,
                       evidence=f'env_dot_progress#{k}', sig=sig)
        wrote = True
        if k == ENV_DOT_CONFIRM_BATTLES:
            gs.write_logic(gs.env_grants_done,
                           done + (progress_key, (env, DOT_CONFIRM_KEY)),
                           produced_by=_PRODUCER,
                           evidence='env_dot_confirm#sim', sig=sig)
    return _DOT_CHAR if wrote else None


def on_diamond_acquired(gs: GameState, equip_name: str) -> None:
    """宝钻获得回调(状态副本数值面联动;调用点 = sim 状态副本发放路径族:深井连胜发放/策略卡到级装备发放/策略卡拿卡发放)。supply 补给宝钻不采纳(钻类型未建模);live 不调——三域 live 写端 = 观察识别器,逻辑侧禁写。
    equip_name != '财富宝钻' → 直接返回(cap 加成语义只属财富宝钻;红/蓝钻是补给视觉族同框,无 cap 语义);三写全部走 observe,sig 由本函数内部自构 obs 族,入参不传 sig(observe 渠道校验只收 obs 族,复用调用方 logic 族入参首笔即炸)。
    三写:diamond_count 现值 + 1(宝钻族均计数);deploy_cap = level + equips 现值中财富宝钻计数(拥有即算、可叠加,发放同窗已把新宝钻写入现值);back_layout = min(9, 现值 + 1)(值域 6-9;现值 None → 以机制基线 6 起算)。
    """
    if equip_name != _RICH_DIAMOND:
        return
    diamond_after = int(gs.diamond_count.value or 0) + 1
    gs.observe(gs.diamond_count, diamond_after,
               evidence=_DIAMOND_EVIDENCE, sig=_DIAMOND_SIG)
    inv = gs.equips.value or []
    cap_after = level_of(gs) + sum(1 for e in inv if e == _RICH_DIAMOND)
    gs.observe(gs.deploy_cap, cap_after,
               evidence=_DIAMOND_EVIDENCE, sig=_DIAMOND_SIG)
    back_after = min(DEPLOYED_BACK_CAPACITY_MAX, back_capacity_of(gs) + 1)
    gs.observe(gs.back_layout, back_after,
               evidence=_DIAMOND_EVIDENCE, sig=_DIAMOND_SIG)


def grant_env_bond_tier(gs: GameState, env: str, bond: str,
                        tier: int, equip_name: str) -> None:
    """单档羁绊档位装备发放原语:equips 尾追 + done 登记两笔相邻写(同 evidence/sig/produced_by);消费方 = cw_faction_callbacks.check_env_bond_tier_grants(deployed 写尾电平判据逐档调用),门与幂等判定住彼处,本原语只管发放两笔。
    equips 现值 None → 零写零 done(宁缺勿造,下一次任意 deployed 逻辑写自动重试);done 条件键 = bond_tier 前缀 + tier(每档一键,一次性封账,降档再回不重发);evidence = env_grant#{env}#bond{bond}@tier{tier}。
    sig = 模块级常量 _GRANT_SIG 函数内自构(值回调上下文无上报 sig 可透传);零 rng;发放两笔均非 deployed 行域,递归安全;返回 None,无返回值消费面(以太钻头非财富宝钻,无状态副本数值回调)。
    """
    base = gs.equips.value
    if base is None:
        return
    evidence = f'env_grant#{env}#bond{bond}@tier{tier}'
    gs.write_logic_rand(gs.equips, list(base) + [equip_name],
                        produced_by=_PRODUCER, evidence=evidence,
                        sig=_GRANT_SIG)
    done = tuple(gs.env_grants_done.value or ())
    gs.write_logic(gs.env_grants_done,
                   done + ((env, f'{BOND_TIER_KEY_PREFIX}{tier}'),),
                   produced_by=_PRODUCER, evidence=evidence, sig=_GRANT_SIG)


#: 取卡触发发放跳发缺陷 kind:gold 现值 None 时零写留证(取卡事件不可重放,静默放弃 = 永久假账)。
DEFECT_ENV_PICK_GRANT_SKIPPED: str = 'env_pick_grant_skipped'


def check_env_pick_grants(gs: GameState, held_after: int,
                          sig: ChannelSig) -> int:
    """取卡触发发放检查,唯一调用点 = gain_invest_strategy 内、效果账本登记分支之后、策略卡效果分派之前(所有取卡来源的共同必经点);触发注册表 = cw_investments.ENV_PICK_GRANTS。返回发放金额(0 = 未发放)。
    口径 = 含本张:held_after = 本次注册后的已持有策略数,第 k 张到手发 coef×k,首张 coef×1;实参由调用方传注册后现读长度,函数内不读 active_strategies 现值。
    gold 现值 None → 零写 + 缺陷台账 DEFECT_ENV_PICK_GRANT_SKIPPED 留证 → 返回 0——取卡事件不可重放,「等下次重试」不成立,静默放弃 = 永久假账。事件式无 done 键(每个取卡事件恰好经过获得链一次,无重查重发需求);sig 必须由调用方传 logic 族(obs 族进 write_logic 即炸渠道族校验);零 rng;金额恒 ≥ coef×1。
    """
    env = gs.active_env.value
    if not env:
        return 0
    coef = ENV_PICK_GRANTS.get(env)
    if coef is None:
        return 0
    gold = gs.gold.value
    if gold is None:
        _emit_defect(field_name='gold',
                     expected='金账已观察(可写取卡触发增量)',
                     actual='gold None(取卡事件不可重放,零写留证不重试)',
                     evidence=f'env_grant#{env}#pick{held_after}', sig=sig,
                     kind=DEFECT_ENV_PICK_GRANT_SKIPPED)
        return 0
    amount = coef * int(held_after)
    gs.write_logic(gs.gold, int(gold) + amount, produced_by=_PRODUCER,
                   evidence=f'env_grant#{env}#pick{held_after}', sig=sig)
    return amount


