"""货币战争 获得效果面(cw_gain_effects):策略卡「获得时效果」的注册表 + 效果函数体 +
骇客改件采样池 + 随机装备泛化发放表。过程语义(链原语/合成/回调枚举)住
``cw_gain_chain.py``;本模块效果体函数内惰性 import 链原语(运行时解析破环),
链模块模块级 import 本模块的 ``PICK_INVEST_EFFECTS``。
rand 两通道分野:同为「选卡时点获得具名装备」,env 侧即时装备支 = rand=True 恒随机态,策略卡侧具名分支 = rand=False 确定发放,禁跨通道「对齐」。
"""
from __future__ import annotations

import random
from collections.abc import Callable

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.data.cw_equipment_categories import (
    CAT_HACKER_MOD,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    _emit_defect,
)
from sr_od.application.currency_war.kernel.cw_investments import (
    STRATEGY_DELAYED_GRANTS,
    STRATEGY_DELAYED_OFFERS,
    STRATEGY_ORE_OPEN_EFFECTS,
    RandomCharSpec,
    dakuozhao_deduction_plan,
    equips_by_category,
    random_char_pool,
)
from sr_od.application.currency_war.kernel.cw_pool import (
    grant_char_pool,
)

_PRODUCER = 'CwGainChain'

# ===== 骇客改件采样 =====

#: 骇客改件采样池 = 注册表里类别为骇客改件的全部装备。卡文写「随机4费」,
#: 但注册表没有费用字段筛不出来,取整个类别;等概率均匀是建模假设,分布未实测。
#: 实机抽到池外的件时 ``logic_rand_outcome`` 行收束,不报失配。
HACKER_MOD_POOL_V0: tuple[str, ...] = equips_by_category(CAT_HACKER_MOD)

#: 建模假设披露键,随局披露面消费;校准只改池常量与本键,不动结构。
HACKER_MOD_ASSUMPTION_KEYS: tuple[str, ...] = (
    'hacker_mod_pool_v0_whole_category',
)

#: 骇客改件可能影响的域(翻变化来源用);gold 不受改件影响不入集,防噪声行。
_HACKER_MARK_DOMAINS: tuple[str, ...] = ('equips', 'bench', 'deployed')


def roll_hacker_mod(rng: random.Random) -> str:
    """单次骇客改件身份采样(纯函数;rng 注入,sim/live 共用同一语义)。
    池 = :data:`HACKER_MOD_POOL_V0`(等概率均匀;分布形态未实测,披露键
    ``hacker_mod_pool_v0_whole_category``)。"""
    return rng.choice(HACKER_MOD_POOL_V0)


def _make_owned_emblem_copy_effect() -> Callable[..., list[str]]:
    """复印件复制效果条目的效果体工厂:池 = gs.equips 按 category==星徽 过滤(经 get_equip
    词表双验)。池语义 = 已持有星徽子集,禁误并入 _STRATEGY_RANDOM_EQUIP_GRANTS 全集类别池泛化表
    (两族池语义不同)。空池/未观察 fail-closed 零写,效果串记录;XP 效果条目独立照常,不因复制条目空池短路灯。
    """

    def _effect(gs, *, sig, rng) -> list[str]:
        # 惰性 import 链原语(运行时解析破环;骇客效果条目同款)
        from sr_od.application.currency_war.data.cw_equipment_data import (
            get_equip,
        )
        from sr_od.application.currency_war.kernel.cw_gain_chain import (
            gain_equipment,
        )
        equips_val = gs.equips.value
        if equips_val is None:
            return ['emblem_copy:skipped(equips_unobserved)']
        pool = [n for n in equips_val
                if get_equip(n) is not None
                and get_equip(n).category == '星徽']
        if not pool:
            return ['emblem_copy:none(空池)']
        picked = rng.choice(pool)
        eq = gain_equipment(gs, picked, rand=True, sig=sig,
                            evidence='pick_invest_owned_emblem_copy',
                            producer=_PRODUCER)
        return [f'emblem_copy:{picked}(placed={eq.placed})']

    return _effect


# ===== 效果函数(键 = 注册表规范名) =====
# 只覆盖「获得该卡后的字段写分支」(bench/装备/采样链);持卡经济效果在
# cw_investments.STRATEGY_EFFECTS,职责不同不合并。未收录卡零效果不写。


def _apply_effect_hacker_wolf(gs: GameState, *, sig: ChannelSig,
                              rng: random.Random) -> list[str]:
    """效果函数·骇客专家:银狼。银狼解锁入商店池(官方卡文 = 入池可刷,非直接送单位),
    权威字段 = gs.unlocked_experts,由获得链 advisor 道写,本函数零写该分支。
    随机改件分支:采样骇客改件 → gain_equipment(rand=True) 入栏,后果送单位经 on_equipment_gained 回调自动消费。
    """
    # 惰性 import 链原语(运行时解析破环;模块 docstring import 方向声明)
    from sr_od.application.currency_war.kernel.cw_gain_chain import (
        gain_equipment,
    )
    steps: list[str] = ['shop_pool_unlock:银狼(advisor 道权威写,零本体重写)']
    # 随机改件分支(采样链)。前后值快照用 repr:写端恒构造新值对象,值变签名必变。
    mod = roll_hacker_mod(rng)
    pre = {dom: repr(getattr(gs, dom).value) for dom in _HACKER_MARK_DOMAINS}
    eq = gain_equipment(gs, mod, rand=True, sig=sig,
                        evidence='pick_invest_hacker_mod',
                        producer=_PRODUCER)
    if eq.placed:
        steps.append(f'mod_equip:{mod}')
    else:
        steps.append(f'mod_sampled:{mod}(equips 未观察,入栏跳写)')
    if eq.effects:
        # 后果送单位经 on_equipment_gained 回调入席(链内递归)
        steps.append(f'mod_consequence:{mod}')
    # 本轮未写的域值不变才翻来源(未观察域跳写,宁缺勿造)。
    # Field 必须现取禁缓存:写 = 整帧替换(换新 Field 实例),写前捕获的引用
    # 过首次写即失效。
    for dom in _HACKER_MARK_DOMAINS:
        fld = getattr(gs, dom)
        if fld.value is None:
            continue
        if repr(fld.value) != pre[dom]:
            continue   # 本次效果体(含回调子链)已写,不再翻来源
        gs.write_logic_rand(fld, fld.value, produced_by=_PRODUCER,
                            evidence=f'pick_invest_hacker_mark_{dom}',
                            sig=sig)
        steps.append(f'mark:{dom}')
    return steps


# ===== 开箱分支效果(策略卡获得时点占席道具发放;进阶武装箱首例)=====

#: 开箱卡发放名单:卡规范名 → 发放道具名。登记面镜像 = cw_investments.STRATEGY_GRANTS
#: 同名卡 items_immediate,一致性测试逐对相等。条目由下方工厂生成,禁另写字面量
#: (两处独立字面量的漂移备战断言看不见,只有本测试与落位真值兜得住)。
_STRATEGY_BOX_GRANTS: dict[str, tuple[str, ...]] = {
    # 战术义眼+(id 350402):箱条目直读卡文。
    '战术义眼+': ('简易武装箱',),
    '战术义眼++': ('进阶武装箱',),
    '保守派': ('进阶武装箱',),
    '快请专家·彩': ('进阶武装箱',),
    '军火贸易': ('简易武装箱',),
    '军火贸易+': ('简易武装箱',),
    '步狸村之谜': ('简易武装箱',),
    # 阿哈大悦:箱条目直读卡文;40% 伤害增幅/拆散回栏系召唤物战斗数值面,零建模。
    '阿哈大悦': ('简易武装箱',),
    # 秘密典籍:箱条目直读「获得1个【星徽秘典】」(金条目 instant_gold=8 已登记)。
    '秘密典籍': ('星徽秘典',),
    '秘密典籍+': ('进阶武装箱',),
    # 大变活狸:箱条目直读卡文;卡文句①零登记零建模,实机与模拟器行为无分叉。
    '大变活狸': ('星徽秘典', '星徽秘典'),
    # 终身学习:箱条目直读卡文;位面段效果条目另表 STRATEGY_PLANE_START_GRANTS。
    '终身学习': ('星徽秘典',),
    # 融合召唤(id 332301):箱条目直读卡文;「穿戴2件相同进阶装备合成为特权装备」句零登记。
    '融合召唤': ('简易武装箱',),
    # 贸易专家:停云(360401):顾问族混发卡,箱条目直读「获得4个【简易武装箱】」。
    # 组合登记行的箱条目参数引自本行,不另写字面量(镜像派生的单箱条目效果体
    # 会被同键组合行覆盖,本行保留为箱条目单一源);顾问解锁与扳手效果不入本表。
    '贸易专家:停云': ('简易武装箱',) * 4,
}


def _make_all_cost_chars_effect(cost: int) -> Callable[..., list[str]]:
    """全员同费档发放效果体工厂(闭包销 = 费用档)。池 = ``chars_by_cost(cost)`` 注册表派生全集
    (静态池,含专家,披露键 ``strategy_all_chars_pool_includes_expert``);
    ``rng`` 零消费(rand=False 确定发放),逐名 ``gain_character`` 入席,效果串逐名一条恒 Σ池数条。
    """

    def _effect(gs: GameState, *, sig: ChannelSig,
                rng: random.Random) -> list[str]:
        # 惰性 import 破循环依赖
        _ = rng  # 零随机面(全员确定性发放)
        from sr_od.application.currency_war.data.cw_chars import (
            chars_by_cost,
        )
        from sr_od.application.currency_war.kernel.cw_gain_chain import (
            gain_character,
        )
        steps: list[str] = []
        for ch in chars_by_cost(cost):
            name = ch.name
            gain_character(gs, name, 1, rand=False, sig=sig,
                           evidence='pick_invest_all_chars',
                           producer=_PRODUCER)
            steps.append(f'all_cost_chars:{name}@1star')
        return steps

    return _effect

def _make_random_star_char_effect(cost: int, star: int,
                                  count: int = 1) -> Callable[
        ..., list[str]]:
    """随机星档角色效果体工厂(援军族同构;star = 卡面明写结构值,非句式先验)。
    采样 = ``roll_reinforcement_names(cost, star=star)``,发放 = ``gain_character(star=star, rand=True)``,
    效果串 = ``strategy_gift_random:<名>@<star>star``(@ 后缀一体登记同援军族)。
    """

    def _effect(gs: GameState, *, sig: ChannelSig,
                rng: random.Random) -> list[str]:
        from sr_od.application.currency_war.kernel.cw_gain_chain import (
            gain_character,
        )
        steps = []
        for _ in range(count):
            name = roll_reinforcement_names(rng, cost, 1, star=star)[0]
            gain_character(gs, name, star, rand=True, sig=sig,
                           evidence='pick_invest_random_star',
                           producer=_PRODUCER)
            steps.append(f'strategy_gift_random:{name}@{star}star')
        return steps

    return _effect


def _make_box_grant_effect(items: tuple[str, ...]) -> Callable[
        ..., list[str]]:
    """开箱分支效果体工厂(闭包销 = 发放道具名,单源取自 :data:`_STRATEGY_BOX_GRANTS`)。
    ``rng`` 不消费——开箱分支确定发放(rand=False),无采样面。本工厂只辖获得时点
    占席道具发放分支;卡面另带的战斗被动类效果条目(能量恢复/伤害减免等)非获得时点效果,不在本体。
    """

    def _effect(gs: GameState, *, sig: ChannelSig,
                rng: random.Random) -> list[str]:
        # 惰性 import 破循环依赖
        from sr_od.application.currency_war.kernel.cw_gain_chain import (
            gain_bench_item,
        )
        _ = rng   # 开箱分支确定发放,无采样面(rng 形参沿注册表分派契约保留)
        steps: list[str] = []
        for it in items:
            placed = gain_bench_item(gs, it, rand=False, sig=sig,
                                     evidence='pick_invest_box_grant',
                                     producer=_PRODUCER)
            steps.append(f'box_grant:{it}(placed={placed})')
        return steps

    return _effect


# ===== 援军族效果:策略卡获得时点随机同费角色群发 =====
# 采样池复用随机赠卡家族载体 random_char_pool,禁直读 chars_by_cost 另立第二采样源。

#: 建模假设披露键:uniform = 费用档池内均匀 v0(真分布未知,含「随机」字样缺席的卡);
#: star_prior = desc 未标星按 star=1 先验(实机高星直出时观察覆盖);
#: with_replacement = 抽取放回假设(实机证据缺,待实采校准)。
REINFORCEMENT_ASSUMPTION_KEYS: tuple[str, ...] = (
    'strategy_gift_random_char_uniform',
    'strategy_gift_random_char_star_prior',
    'strategy_gift_random_char_with_replacement',
)

#: 援军族发放表:卡规范名 → (费用档, 名数) 对序列,按卡文语序排列;档位×数量全为
#: desc 明写结构值,随机仅在池内进席身份。掷序 = 表内对序(同 rng 顺序推进),
#: 不按费用重排;条目由下方工厂生成,禁另写字面量。
_STRATEGY_REINFORCEMENT_GRANTS: dict[str, tuple[tuple[int, int], ...]] = {
    '二费援军': ((2, 4),),
    '三费援军': ((3, 4),),
    '四费援军': ((4, 4),),
    '扩充团队': ((1, 2), (2, 2), (3, 1)),
}


def roll_reinforcement_names(rng: random.Random, cost: int,
                             count: int, *, star: int = 1) -> list[str]:
    """援军族身份采样(纯函数;rng 注入,sim/live 共用同一语义)。池 = ``random_char_pool(RandomCharSpec(cost, star=1))``,
    count 次独立 ``rng.choice`` 放回(抽重 = 设计语义非缺陷)。前置值域校验:cost ∉ 1..5 → ValueError
    (cost=0 档系统单位不入随机发放池,值域限定是唯一保证)。
    """
    if cost not in (1, 2, 3, 4, 5):
        raise ValueError(f'援军族费用档越界:cost={cost!r}(合法域 1-5;'
                         f'cost=0 系统单位不入随机发放池)')
    pool = random_char_pool(RandomCharSpec(cost=cost, star=star))
    return [rng.choice(pool) for _ in range(count)]


def _make_reinforcement_effect(
        pairs: tuple[tuple[int, int], ...]) -> Callable[..., list[str]]:
    """援军族效果体工厂(闭包销 = (费用档, 名数) 对序列,单源取自 :data:`_STRATEGY_REINFORCEMENT_GRANTS`)。
    按表内对序循环,同 rng 实例跨档顺序推进不重置(改序 = 掷序漂移);星级 1 = desc 未标星的句式先验。
    效果串 = ``strategy_gift_random:<名>@1star``,前缀 + @ 后缀一体登记(@ 后缀 = 校准归组键,只断前缀会漏校准分组)。
    """

    def _effect(gs: GameState, *, sig: ChannelSig,
                rng: random.Random) -> list[str]:
        # 惰性 import 破循环依赖
        from sr_od.application.currency_war.kernel.cw_gain_chain import (
            gain_character,
        )
        steps: list[str] = []
        for cost, count in pairs:
            for name in roll_reinforcement_names(rng, cost, count):
                gain_character(gs, name, 1, rand=True, sig=sig,
                               evidence='pick_invest_reinforcement',
                               producer=_PRODUCER)
                steps.append(f'strategy_gift_random:{name}@1star')
        return steps

    return _effect


# ===== 变量计数随机角色条目 =====
# 发放只数按拿卡时持金现算(卡文「每损失N金币获得一个随机X费角色」),
# 非表载常量,不入 _STRATEGY_REINFORCEMENT_GRANTS 表,专用效果体直书。

def _apply_effect_recruit_drain(gs: GameState, *, sig: ChannelSig,
                                rng: random.Random) -> list[str]:
    """效果函数·大扩招:发放只数按拿卡拍持金现算(``dakuozhao_deduction_plan`` 角色数分量,数量随持金线性变化 0..10),
    本函数只取 n 零扣金(扣金归 sim 选卡落地拍写,效果体写金会让 live 误写实机自扣的金面);
    持金读数缺(None)= 按 0 现算 → n=0 零发放。链序:cost=4 star=1 池 n 抽放回 → 逐只 ``gain_character(rand=True)``。
    """
    # 惰性 import 破循环依赖
    from sr_od.application.currency_war.kernel.cw_gain_chain import (
        gain_character,
    )
    _, n = dakuozhao_deduction_plan(int(gs.gold.value or 0))
    steps: list[str] = []
    pool = random_char_pool(RandomCharSpec(cost=4, star=1))
    for _ in range(n):
        name = rng.choice(pool)
        gain_character(gs, name, 1, rand=True, sig=sig,
                       evidence='pick_invest_recruit_drain',
                       producer=_PRODUCER)
        steps.append(f'strategy_gift_random:{name}@1star')
    return steps


# ===== 绑定型随机角色授予族效果 =====
# 随机发放 + 名字绑定,采样池/掷序复用援军族;差异 = 到手星级表载 + 采样后
# sim 门控写绑定域,供每节点复制发放条目消费。

#: 复用援军族两键(uniform v0 池内均匀 / with_replacement 放回),本族零新增键;
#: 不设 star 键:绑定卡到手星级 = desc 明写结构值非先验,star 先验键仍属
#: 援军族 REINFORCEMENT_ASSUMPTION_KEYS,不随本族携带。
STRATEGY_RANDOM_CHAR_GRANT_ASSUMPTION_KEYS: tuple[str, ...] = (
    'strategy_gift_random_char_uniform',
    'strategy_gift_random_char_with_replacement',
)

#: 绑定型随机角色授予表:卡规范名 → (费用档, 名数, 到手星级),星级 = 卡文
#: 「2星」明写结构值(异于援军族先验)。条目由下方工厂生成,禁另写字面量;绑定名
#: 由每节点复制发放条目消费(check_strategy_node_char_grants),存 strategy_char_grant_bindings。
_STRATEGY_CHAR_GRANT_BINDINGS: dict[str, tuple[int, int, int]] = {
    '价值投资·金': (1, 1, 2),
    # 价值投资·彩(id 302601):卡文「获得1个随机的2星2费角色」直读。
    '价值投资·彩': (2, 1, 2),
}


def _make_bound_char_grant_effect(
        card: str, cost: int, count: int, star: int) -> Callable[..., list[str]]:
    """绑定型随机角色授予效果体工厂(闭包销 = (卡规范名, 费用档, 名数, 到手星级),单源取自
    :data:`_STRATEGY_CHAR_GRANT_BINDINGS`);逐名放回采样 → ``gain_character(rand=True)`` 入席,
    采样后 sim 门控写绑定:sim 直写 ``gs.strategy_char_grant_bindings`` 合并 ``{卡名: 名}``,live 零写(掷骰是猜测,假绑定禁入状态容器)。
    """

    def _effect(gs: GameState, *, sig: ChannelSig,
                rng: random.Random) -> list[str]:
        # 惰性 import 破循环依赖
        from sr_od.application.currency_war.kernel.cw_gain_chain import (
            gain_character,
        )
        if cost not in (1, 2, 3, 4, 5) or star not in (1, 2, 3):
            raise ValueError(
                f'绑定型随机角色授予表值越界:cost={cost!r} star={star!r}'
                f'(合法域 cost 1-5 / star 1-3;cost=0 系统单位不入随机'
                f'发放池,star 值域 = Unit.star 合法域)')
        steps: list[str] = []
        picked: list[str] = []
        pool = random_char_pool(RandomCharSpec(cost=cost, star=star))
        for _ in range(count):
            name = rng.choice(pool)
            picked.append(name)
            gain_character(gs, name, star, rand=True, sig=sig,
                           evidence='pick_invest_bound_char',
                           producer=_PRODUCER)
            steps.append(f'strategy_gift_random:{name}@{star}star')
        # 采样后 sim 门控写绑定,放在发放循环后:先完成全部采样再落账,掷点顺序与
        # 援军族同构可复现。live 零写:禁假绑定进状态容器(复制发放条目唯一判据)。
        from sr_od.application.currency_war.sim.cw_sim_ports import (
            sim_backend_installed,
        )
        if sim_backend_installed():
            # 绑定名仅对 count=1 的表行成立;count>1 行卡文「该角色」指代未定义,
            # 禁 picked[0] 静默代答,届时在登记面显式补语义。
            merged = dict(gs.strategy_char_grant_bindings.value or {})
            merged[card] = picked[0]
            gs.write_logic(gs.strategy_char_grant_bindings, merged,
                           produced_by=_PRODUCER,
                           evidence=f'value_invest_bind:{card}:{picked[0]}',
                           sig=sig)
        return steps

    return _effect


# ===== 策略域具名角色每节点发放表 =====

#: 每节点具名固定形发放表:卡规范名 → (具名角色规范名, 每节点名数),名数缺省 1;
#: 禁为具名形建绑定条目,与获得时点具名发放 _STRATEGY_CHAR_GRANTS 分表(两时点)。
#: 复制星级 = 1★ 先验(desc 未载),desc 明写 ≠1 卡届时扩第 3 元;检查函数第二分支计数恒名数。
_STRATEGY_NODE_CHAR_GRANTS: dict[str, tuple[str, int]] = {
    '本姑娘就是罗刹': ('三月七', 1),
}


# ===== 随机装备族效果 =====

#: 打捞人才库+ 句2「获得1个随机简易装备和4金币」按获得时点即时条目建模
#: (instant_gold 口径「选牌当场给金」);本键辖该卡金条目读法,全族采样分布
#: 假设另键 STRATEGY_RANDOM_EQUIP_ASSUMPTION_KEYS。
STRATEGY_SALVAGE_PLUS_ASSUMPTION_KEYS: tuple[str, ...] = (
    'strategy_salvage_plus_instant_reading',
)

#: 随机装备族采样分布键,类别无关 uniform v0:池 = 表值类别的注册表全集均匀。
#: 游戏真分布未实测(是否全池、是否受持有约束未证),待实采校准。
STRATEGY_RANDOM_EQUIP_ASSUMPTION_KEYS: tuple[str, ...] = (
    'strategy_random_equip_uniform',
)

#: 随机装备族发放表:卡规范名 → (装备类别名, 件数),卡文直读,类别词用注册表现役词
#: (卡文「简易/进阶/特权」对应注册表词「简易装备/进阶装备/特权装备」,「星徽」同名)。
#: 条目由下方工厂生成,禁另写字面量;登记类别词池空 = 错字或版本改名,构建期即报错。
_STRATEGY_RANDOM_EQUIP_GRANTS: dict[str, tuple[str, int]] = {
    '打捞人才库+': ('简易装备', 1),
    '买彩票': ('星徽', 1),
    '公司军火更新·银': ('简易装备', 1),
    '公司军火更新·金': ('简易装备', 2),
    # 公司军火更新·彩(id 330601):「获得1件随机特权装备」直读,特权装备类别泛化表首例;
    # 变异效果条目由 STRATEGY_EFFECTS 承载(银/金/彩三卡全建)。
    '公司军火更新·彩': ('特权装备', 1),
    # 数值碾压(id 332101):「获得2件随机简易装备」直读,放回,两次独立掷可重复同件;
    # 条目1「简易装备 8 倍基础属性」战力类零建模。
    '数值碾压': ('简易装备', 2),
    # 自由市场(id 130601):「获得1个随机的简易装备」直读;条目1「改为获得」转换
    # 另表 cw_investments.STRATEGY_EQUIP_GAIN_CONVERSIONS 在获得原语顶段拦截。
    # 自我交互属卡面字面:先掷后转,rng 消耗序不变,采样名被转换消费,净得 1 箱。
    '自由市场': ('简易装备', 1),
    # 枪在手(id 200501):「立刻获得1件随机简易装备」即时条目直读;同卡首领战后
    # 条目触发时点不同,另表 cw_investments.STRATEGY_BOSS_BATTLE_GRANTS。
    '枪在手': ('简易装备', 1),
    # 枪在手+(id 200502):「立刻获得2件随机简易装备」直读;count=2 放回,
    # 两次独立掷可重复同件(卡面无「不同」限定);战后条目另表
    # cw_investments.STRATEGY_BOSS_BATTLE_GRANTS。
    '枪在手+': ('简易装备', 2),
    # 空仓(id 202401):「获得1件随机的简易装备」即时条目直读;同卡「进入新节点
    # 无装备则得2经验」条件条目另表 cw_investments.STRATEGY_EMPTY_EQUIP_XP_GRANTS
    # (判定 = check_strategy_empty_equip_xp)。
    '空仓': ('简易装备', 1),
    '空仓+': ('简易装备', 1),
    # 好运来(id 231601):「获得2件随机简易装备」直读,count=2 放回可重复同件。
    # 条目1「改为获得好运令牌」转换另表 cw_investments.STRATEGY_EQUIP_GAIN_CONVERSIONS
    # 拦截;掷得的简易装备不入本卡进阶谓词,照常入栏(异于自由市场的净转换)。
    '好运来': ('简易装备', 2),
}


def roll_random_equip(rng: random.Random, category: str) -> str:
    """单次随机装备身份采样(纯函数;rng 注入,sim/live 共用同一语义)。池 =
    ``cw_investments.equips_by_category(category)`` 等概率均匀,披露键 ``strategy_random_equip_uniform``。
    池空防御归工厂构建期哨(本函数纯采样,零日志面)。"""
    from sr_od.application.currency_war.kernel.cw_investments import (
        equips_by_category,
    )
    return rng.choice(equips_by_category(category))


def _make_random_equip_effect(
        category: str, count: int) -> Callable[..., list[str]]:
    """随机装备效果体工厂(闭包销 = (装备类别名, 件数),单源取自 :data:`_STRATEGY_RANDOM_EQUIP_GRANTS`)。
    逐件采样 → ``gain_equipment(rand=True)`` 入栏,equips 未观察 = 拒落跳写;效果串
    ``strategy_random_equip:<名>(placed=<bool>)`` 恒 count 条。count>1 = 放回采样,可重复件名(v0 口径)。"""

    # 构建期池空哨(池派生口 = 模块级既有 import 边,零新增模块级边)
    if not equips_by_category(category):
        raise ValueError(
            f"策略随机装备类别池空(category={category!r} count={count}):"
            f"过滤后无装备(类别词漂移/注册表漂移?——现役体系见 "
            f"cw_equipment_data 模块头)")

    def _effect(gs: GameState, *, sig: ChannelSig,
                rng: random.Random) -> list[str]:
        # 惰性 import 破循环依赖
        from sr_od.application.currency_war.kernel.cw_gain_chain import (
            gain_equipment,
        )

        # 运行期池空 = 注册表被运行时改写的异常态,显式报错;静默丢发会洗成 sim/live 分叉。
        if not equips_by_category(category):
            raise ValueError(
                f'[cw-gain] 策略随机装备类别池空(注册表运行期漂移?):'
                f'category={category!r}')
        steps: list[str] = []
        for _ in range(count):
            name = roll_random_equip(rng, category)
            eq = gain_equipment(gs, name, rand=True, sig=sig,
                                evidence='pick_invest_random_equip',
                                producer=_PRODUCER)
            if eq.placed:
                steps.append(f'strategy_random_equip:{name}')
            else:
                steps.append(f'strategy_random_equip:{name}(skipped)')
        return steps

    return _effect


# ===== 具名装备授予族效果 =====

#: 精密金面申报行 kind(语义申报,非缺陷告警词表成员)。金面未建模期凭它
#: 拒入栏留证;金面接入后随前置分支一并退役。
NAMED_EQUIP_PRECISE_DECL: str = 'named_equip_grant_precise_decl'

#: 具名装备授予的金面判据映射:装备名 → 触发「已持精密拆装扳手后再获得拆装
#: 扳手,改为获得 1 金币」的在场判据物。按物判不按卡判,后继卡发放同物规则
#: 自动生效;禁卡级前置分支,否则会给不携金面规则的发放物误拒。
_NAMED_EQUIP_PRECISE_GATES: dict[str, str] = {
    '拆装扳手': '精密拆装扳手',
}


def _make_named_equip_grant_effect(
        item: str, count: int) -> Callable[..., list[str]]:
    """具名装备授予效果体工厂(闭包销 = (装备名, 件数));``rng`` 不消费(具名确定发放 rand=False)。
    效果串逐件一条 ``named_equip_grant:<名>(placed=<bool>)``;同局重复获得同卡每次各发 count 件,不设判重闸。
    发放物命中 :data:`_NAMED_EQUIP_PRECISE_GATES` 且判据物在场 → 整个条目零字段写、效果串仍逐件登记(placed=False),fail-closed。
    """

    def _effect(gs: GameState, *, sig: ChannelSig,
                rng: random.Random) -> list[str]:
        # 惰性 import 破循环依赖
        from sr_od.application.currency_war.kernel.cw_gain_chain import (
            gain_equipment,
        )
        _ = rng   # 具名确定发放,无采样面(rng 形参沿注册表分派契约保留)
        gate = _NAMED_EQUIP_PRECISE_GATES.get(item)
        if gate is not None:
            # 惰性 import 破循环依赖(纯读零写)
            from sr_od.application.currency_war.kernel.cw_effect_inventory import (
                held_equip_count,
            )
            if held_equip_count(gs, gate) >= 1:
                _emit_defect(field_name='equips',
                             expected=f'{count}件{item}(精密在场,官方改道'
                                      f'+{count}金)',
                             actual='零状态容器写(fail-closed,金面未建模,'
                                    '真值归观察/接入调用覆盖批)',
                             evidence=f'pick_invest_named_equip:{item}',
                             sig=sig, kind=NAMED_EQUIP_PRECISE_DECL)
                return [f'named_equip_grant:{item}(placed=False)'
                        for _ in range(count)]
        steps: list[str] = []
        for _ in range(count):
            outcome = gain_equipment(gs, item, rand=False, sig=sig,
                                     evidence='pick_invest_named_equip',
                                     producer=_PRODUCER)
            steps.append(f'named_equip_grant:{item}'
                         f'(placed={outcome.placed})')
        return steps

    return _effect


# ===== 策略延时 offer 族效果 =====

def _make_delayed_offer_effect(name: str) -> Callable[..., list[str]]:
    """延时 offer 登记分支效果体工厂(闭包销 = 规范卡名,登记值单源取自
    cw_investments.STRATEGY_DELAYED_OFFERS);``rng`` 不消费(登记零采样,倒计时按登记值推算)。
    入队即写,到期呈现归 sim 呈现条目(live 队列恒悬置);效果串 ``strategy_offer_scheduled:<品质>@<节拍>`` 每条目一枚。"""

    def _effect(gs: GameState, *, sig: ChannelSig,
                rng: random.Random) -> list[str]:
        # 惰性 import 破循环依赖
        from sr_od.application.currency_war.kernel.cw_gain_chain import (
            queue_delayed_invest_offer,
        )
        _ = rng   # 登记分支零采样,倒计时推算确定(rng 形参沿分派契约保留)
        return list(queue_delayed_invest_offer(gs, name, sig=sig))

    return _effect


# ===== 策略延时发放族效果 =====

def _make_delayed_grant_effect(name: str) -> Callable[..., list[str]]:
    """延时发放登记分支效果体工厂(闭包销 = 规范卡名,登记值单源取自 cw_investments.STRATEGY_DELAYED_GRANTS)。
    ``rng`` 不消费。即时条目 = ``gain_equipment`` 具名入栏(equips 未观察 = 拒落零写)+ 延时条目入队
    (到点发放归 sim 专用);效果串 ``equip_grant:<item>(placed=<bool>)`` / ``strategy_grant_scheduled:<item>@<节拍>``。"""

    def _effect(gs: GameState, *, sig: ChannelSig,
                rng: random.Random) -> list[str]:
        # 惰性 import 破循环依赖
        from sr_od.application.currency_war.kernel.cw_gain_chain import (
            gain_equipment,
            queue_delayed_strategy_grant,
        )
        _ = rng   # 两条效果条目零采样,具名确定发放(rng 形参沿分派契约保留)
        spec = STRATEGY_DELAYED_GRANTS[name]
        outcome = gain_equipment(gs, spec.item, rand=False, sig=sig,
                                 evidence='strategy_grant_instant',
                                 producer=_PRODUCER)
        return [f'equip_grant:{spec.item}(placed={outcome.placed})',
                *queue_delayed_strategy_grant(gs, name, sig=sig)]

    return _effect


def _make_delayed_only_grant_effect(name: str) -> Callable[..., list[str]]:
    """延时-only 登记分支效果体工厂(卡文纯延时单句卡专属:直用两条效果条目工厂会把即时装备
    条目错发给无即时句的卡,故姊妹工厂并列、按卡文句式分流)。仅入队条目:按注册表 ``spec.count``
    逐条 ``queue_delayed_strategy_grant`` 入队(数量单一源 = count 字段,禁闭包另写字面);零即时条目零 equip_grant 串。"""

    def _effect(gs: GameState, *, sig: ChannelSig,
                rng: random.Random) -> list[str]:
        # 惰性 import 破循环依赖
        from sr_od.application.currency_war.kernel.cw_gain_chain import (
            queue_delayed_strategy_grant,
        )
        _ = rng   # 登记分支零采样,倒计时推算确定(rng 形参沿分派契约保留)
        spec = STRATEGY_DELAYED_GRANTS[name]
        return [q
                for _entry in range(spec.count)
                for q in queue_delayed_strategy_grant(gs, name, sig=sig)]

    return _effect


# ===== 多条效果条目组合效果(混发卡;各条目复用单族工厂)=====
# 组合卡禁入任何单族表:表行生成的单条目效果体会被同键组合体经 dict
# 字面量顺序覆盖静默丢条目;组合登记行是条目参数唯一出现点。

def _compose_grant_legs(
        *legs: Callable[..., list[str]]) -> Callable[..., list[str]]:
    """多条效果条目组合效果体工厂(闭包销 = 条目效果体序列,依组合登记行形参序)。
    按形参序逐条目调用,各条目共享同一 ``(gs, sig, rng)``——同 rng 实例跨条目顺序推进
    不重置(改序 = 掷序漂移);条目序 = 卡文语序,效果串按条目序拼接。"""

    def _effect(gs: GameState, *, sig: ChannelSig,
                rng: random.Random) -> list[str]:
        steps: list[str] = []
        for leg in legs:
            steps.extend(leg(gs, sig=sig, rng=rng))
        return steps

    return _effect


# ===== 具名角色发放族效果 =====

#: 具名角色发放名单:卡规范名 → (发放角色, 只数, 星级);镜像 cw_investments.STRATEGY_GRANTS
#: 同名卡 chars_immediate(只数/星级不进登记),一致性测试逐对相等。星级三态:
#: cost0 召唤单位占位落 1 / roster 未标星 = 1★ 先验 / desc 明写 = 结构值;条目由工厂生成,禁另写字面量。
_STRATEGY_CHAR_GRANTS: dict[str, tuple[str, int, int]] = {
    '溜佩佩': ('佩佩', 1, 1),
    '溜佩佩+': ('佩佩', 1, 1),
    '招财狗': ('佩佩', 1, 1),
    # 艾丝妲的猛犬!:卡文「获得一个穿戴【穿刺死棘之枪】的【佩佩】」——发放对象佩佩,
    # 佩戴条目零建模(披露键 strategy_worn_equip_unmodeled);枪战斗数值归装备注册表。
    '艾丝妲的猛犬！': ('佩佩', 1, 1),
    # 狸职手续:卡文「获得3个穿着1件简易装备的【狸狸】」——卡面用名「狸狸」
    # ∉ CHARACTER_ROSTER,按实机录名归一为狸职狸狸;只数 3 = 卡面明写。
    # 穿戴句与周期离场句零建模(cw_investments.STRATEGY_DESC_UNMODELED_KEYS 申报)。
    '狸职手续': ('狸职狸狸', 3, 1),
    # 佩佩客串(id 331001):卡文「佩佩闪亮登场!」为登场发放非「获得」直读,人工登记入册。
    # 穿戴/离场条目异轴不入本表:另表 cw_investments.STRATEGY_KECHUAN_WEAR_GRANTS /
    # STRATEGY_KECHUAN_LEAVE_GRANTS,离场倒计时队列在本工厂发放刻登记。
    '佩佩客串': ('佩佩', 1, 1),
    # 佩佩驾到(id 350601):「获得1个携带着3个永久附着星徽的【佩佩】。获得8金币。」
    # 「获得」直读入表;「永久附着星徽」佩戴条目零建模(STRATEGY_DESC_UNMODELED_KEYS
    # 在码申报,后继引用不重立);「获得8金币」= 组合行第二条目(grant_gold_leg)。
    '佩佩驾到': ('佩佩', 1, 1),
    # 轮回不止(id 332201):「获得【白厄】」具名直读(白厄 ∈ CHARACTER_ROSTER,3 费),
    # 星级 1 = roster 未标星先验口径;「一件【轮回者】装备」条目零建模;「进入第二/
    # 三位面时再获得一次」另表 cw_investments.STRATEGY_PLANE_START_CHAR_GRANTS。
    '轮回不止': ('白厄', 1, 1),
    # 本姑娘就是罗刹(id 352501):首句「获得2星【三月七】」直读,2★ = desc 明写
    # 结构值(家族首个非 1 星级行);「化身【罗刹】」变身机制非发放不入册;
    # 每节点重复条目走 _STRATEGY_NODE_CHAR_GRANTS(获得时点/每节点两时点分表)。
    '本姑娘就是罗刹': ('三月七', 1, 2),
}


def _make_char_grant_effect(char: str, count: int = 1, *,
                            card: str | None = None,
                            star: int = 1) -> Callable[..., list[str]]:
    """具名角色发放效果体工厂(闭包销 = 发放角色名 + 发放只数 + 所属卡名,单源取自 :data:`_STRATEGY_CHAR_GRANTS`)。
    ``rng`` 不消费(rand=False 确定发放);``star`` 语义三态见该表注;``card`` 命中离场登记表才逐发登记 pending_kechuan_leaves。
    每发先 uid = ``env_grant_uid_seq`` 现值+1 发号再入席;效果串 ``char_grant:<名>(placed,merge,uid)``,merge = 本次获得链上升星级数。"""

    def _effect(gs: GameState, *, sig: ChannelSig,
                rng: random.Random) -> list[str]:
        # 惰性 import 破循环依赖
        from sr_od.application.currency_war.kernel.cw_gain_chain import (
            _select_write,
            gain_character,
        )
        from sr_od.application.currency_war.kernel.cw_investments import (
            STRATEGY_KECHUAN_LEAVE_GRANTS,
        )
        _ = rng   # 具名确定发放,无采样面(rng 形参沿注册表分派契约保留)
        write = _select_write(gs, False)   # 登记全确定事件,零采样
        leave_nodes: int | None = None
        if card is not None:
            leave_nodes = STRATEGY_KECHUAN_LEAVE_GRANTS.get(card)
        steps: list[str] = []
        for _i in range(count):
            uid = int(gs.env_grant_uid_seq.value or 0) + 1
            write(gs.env_grant_uid_seq, uid,
                  produced_by=_PRODUCER,
                  evidence='pick_invest_char_grant#uid', sig=sig)
            if leave_nodes:
                # 离场倒计时入队(仅登记表命中的卡):剩余节拍 = 登记值,节点推进边界递减,
                # remaining<=0 弹除;拿卡节点不计入「N个节点后」的 N。
                queue = tuple(gs.pending_kechuan_leaves.value or ())
                write(gs.pending_kechuan_leaves,
                      queue + ((uid, int(leave_nodes)),),
                      produced_by=_PRODUCER,
                      evidence='pick_invest_char_grant#leave_queue', sig=sig)
            r = gain_character(gs, char, star, rand=False, sig=sig,
                               evidence='pick_invest_char_grant',
                               producer=_PRODUCER, uid=uid)
            steps.append(
                f'char_grant:{char}(placed={r.placed},merge={r.merge_levels},'
                f'uid={uid})')
        return steps

    return _effect


#: 延时发放两条目成员:卡文「获得1个【X】,N个节点后…」带即时短句的注册卡,
#: 按两条目工厂派生;纯延时单句卡不入本集,走注册表单行登记延时-only 载体
#: (无差别派生会错发即时条目)。新卡注册二选一:扩员或单行登记,漏做注册即红。
_STRATEGY_DELAYED_TWO_LEG_GRANTS: tuple[str, ...] = ('人才激励', '人才激励+')


def _make_ore_open_pick_effect(count: int) -> Callable[..., list[str]]:
    """晶矿立刻条目效果体工厂(闭包销 = 发放金矿数,取值自 ``cw_investments.STRATEGY_ORE_OPEN_EFFECTS`` 表值位 1)。
    ``rng`` 消费 = 矿内容采样(「金矿确定发放」仅对发放物数量成立,矿内容是采样面);状态副本写走
    ``cw_gain_chain._grant_ores_to_world``。live 该写 = 随机态预测(下一备战轻段现读覆盖自愈),sim = 状态副本真值。"""

    def _effect(gs: GameState, *, sig: ChannelSig,
                rng: random.Random) -> list[str]:
        # 惰性 import 破循环依赖
        from sr_od.application.currency_war.kernel.cw_gain_chain import (
            _STRATEGY_ORE_PICK_EV,
            _grant_ores_to_world,
        )
        level = gs.level.value
        n = _grant_ores_to_world(gs, ('金',) * count, sig=sig,
                                 level=level, rng=rng,
                                 evidence_base=_STRATEGY_ORE_PICK_EV)
        return [f'{_STRATEGY_ORE_PICK_EV}#{n}'] if n else []

    return _effect


def _make_yingyue_tier_init_leg() -> Callable[..., list[str]]:
    """飞光·映月拿卡拍写费用档初始值的效果条目(值 1 = 特殊1费景元起始档,档载体 =
    ``gs.yingyue_cost_tier``,读口唯一 = ``cw_economy.effective_cost``,禁另起平行写端)。
    条目序必须 = 组合行首位:发放条目可触发合成级联写档,初始写后置会被值 1 覆盖升星结果(档字段 None = 未拿卡)。"""

    def _effect(gs: GameState, *, sig: ChannelSig,
                rng: random.Random) -> list[str]:
        _ = rng   # 确定写,零采样面(rng 形参沿注册表分派契约保留)
        gs.write_logic(gs.yingyue_cost_tier, 1, produced_by=_PRODUCER,
                       evidence='pick_invest_yingyue_tier', sig=sig)
        return ['pick_invest_yingyue_tier']

    return _effect


PICK_INVEST_EFFECTS: dict[str, Callable[..., list[str]]] = {
    '骇客专家:银狼': _apply_effect_hacker_wolf,
    **{name: _make_box_grant_effect(item)
       for name, item in _STRATEGY_BOX_GRANTS.items()},
    **{name: _make_ore_open_pick_effect(count)
       for name, (_prob, count) in STRATEGY_ORE_OPEN_EFFECTS.items()},
    **{name: _make_reinforcement_effect(pairs)
       for name, pairs in _STRATEGY_REINFORCEMENT_GRANTS.items()},
    **{name: _make_random_equip_effect(cat, n)
       for name, (cat, n) in _STRATEGY_RANDOM_EQUIP_GRANTS.items()},
    '买彩票+': _compose_grant_legs(_make_random_equip_effect('星徽', 1),
                                   _make_named_equip_grant_effect('冶金炉', 1)),
    # 卡文另有条件金条目「首次 500 强度 +30 金」,bot 零建模。
    '五百强': _compose_grant_legs(_make_named_equip_grant_effect('折叠小刀', 1),
                                  _make_named_equip_grant_effect('和平手枪', 1)),

    '广聚天下英才': _make_all_cost_chars_effect(2),

    # 绯英的星级 1 是占位值,不是先验。
    '欢愉星徽': _compose_grant_legs(_make_named_equip_grant_effect('欢愉星徽', 1),
                                   _make_char_grant_effect('绯英')),

    '列车同行星徽': _compose_grant_legs(_make_named_equip_grant_effect('列车同行星徽', 1),
                                    _make_char_grant_effect('丹恒·饮月')),

    '银河学者星徽': _compose_grant_legs(_make_named_equip_grant_effect('银河学者星徽', 1),
                                    _make_char_grant_effect('艾丝妲')),

    '贝洛伯格星徽': _compose_grant_legs(_make_named_equip_grant_effect('贝洛伯格星徽', 1),
                                    _make_char_grant_effect('希儿')),

    '星间旅人星徽': _compose_grant_legs(_make_named_equip_grant_effect('星间旅人星徽', 1),
                                    _make_char_grant_effect('银枝')),

    '仙舟星徽': _compose_grant_legs(_make_named_equip_grant_effect('仙舟星徽', 1),
                                    _make_char_grant_effect('藿藿')),

    '狼狩星徽': _compose_grant_legs(_make_named_equip_grant_effect('狼狩星徽', 1),
                                    _make_char_grant_effect('椒丘')),

    '盛会之星星徽': _compose_grant_legs(_make_named_equip_grant_effect('盛会之星星徽', 1),
                                    _make_char_grant_effect('花火')),

    '昼之半神星徽': _compose_grant_legs(_make_named_equip_grant_effect('昼之半神星徽', 1),
                                    _make_char_grant_effect('风堇')),

    '夜之半神星徽': _compose_grant_legs(_make_named_equip_grant_effect('夜之半神星徽', 1),
                                    _make_char_grant_effect('万敌')),

    '命运圣杯星徽': _compose_grant_legs(_make_named_equip_grant_effect('命运圣杯星徽', 1),
                                    _make_char_grant_effect('远坂凛')),

    '追击星徽': _compose_grant_legs(_make_named_equip_grant_effect('追击星徽', 1),
                                    _make_char_grant_effect('飞霄')),

    '击破星徽': _compose_grant_legs(_make_named_equip_grant_effect('击破星徽', 1),
                                    _make_char_grant_effect('阮·梅')),

    '群攻星徽': _compose_grant_legs(_make_named_equip_grant_effect('群攻星徽', 1),
                                    _make_char_grant_effect('翡翠')),

    '能量星徽': _compose_grant_legs(_make_named_equip_grant_effect('能量星徽', 1),
                                    _make_char_grant_effect('星期日')),

    # 与昼之半神星徽同人 = 星徽族重复人名是数据现状,非笔误,无特判。
    '治疗星徽': _compose_grant_legs(_make_named_equip_grant_effect('治疗星徽', 1),
                                    _make_char_grant_effect('风堇')),

    # 与夜之半神星徽同人 = 星徽族重复人名是数据现状,非笔误,无特判。
    '燃血星徽': _compose_grant_legs(_make_named_equip_grant_effect('燃血星徽', 1),
                                    _make_char_grant_effect('万敌')),

    '减益星徽': _compose_grant_legs(_make_named_equip_grant_effect('减益星徽', 1),
                                    _make_char_grant_effect('黄泉')),

    '持续伤害星徽': _compose_grant_legs(_make_named_equip_grant_effect('持续伤害星徽', 1),
                                     _make_char_grant_effect('卡芙卡')),

    # 与贝洛伯格星徽同人 = 星徽族重复人名是数据现状,非笔误,无特判。
    '量子同频星徽': _compose_grant_legs(_make_named_equip_grant_effect('量子同频星徽', 1),
                                     _make_char_grant_effect('希儿')),

    '护盾星徽': _compose_grant_legs(_make_named_equip_grant_effect('护盾星徽', 1),
                                    _make_char_grant_effect('砂金')),

    # 与列车同行星徽同人 = 星徽族重复人名是数据现状,非笔误,无特判。
    '战技点星徽': _compose_grant_legs(_make_named_equip_grant_effect('战技点星徽', 1),
                                     _make_char_grant_effect('丹恒·饮月')),

    # 卡文条件段【猎星人】激活机制游戏侧自算,bot 零建模。
    '双人舞': _compose_grant_legs(_make_char_grant_effect('千冶·刃'),
                                 _make_char_grant_effect('卡芙卡')),

    # 卡文条件段【银河学者激活+随机 1/2 费升 3 星】游戏侧自算,bot 零建模。
    '读博深造': _compose_grant_legs(_make_char_grant_effect('艾丝妲'),
                                 _make_char_grant_effect('阮·梅')),

    # 卡文战斗段【造物引擎】强化与禁灭游戏侧自算,bot 零建模。
    '钢铁美学': _compose_grant_legs(_make_char_grant_effect('希儿')),

    # 卡文条件段【星间旅人 ≤3 名登场加成】游戏侧自算,bot 零建模。
    '人在旅途': _compose_grant_legs(_make_char_grant_effect('绯英'),
                                 _make_char_grant_effect('银枝')),

    # 卡文条件段【狼狩激活计件增幅】游戏侧自算,bot 零建模。
    '装备党': _compose_grant_legs(_make_char_grant_effect('椒丘'),
                                 _make_char_grant_effect('飞霄')),

    # 卡文条件段【借力球伤害分摊比例增长】敌方侧召唤物参数游戏侧自算,bot 零建模。
    '借力打力': _compose_grant_legs(_make_char_grant_effect('黑塔'),
                                 _make_char_grant_effect('缇宝')),

    # 卡文条件段【量子同频星数档位】游戏侧自算,bot 零建模。
    '量子力学': _compose_grant_legs(_make_char_grant_effect('希儿')),

    # 卡文条件效果条目「你获得3星【黑塔】时获得【大黑塔】」不入本行:
    # 走 cw_investments.STRATEGY_MERGE_GRANTS + cw_gain_chain.check_strategy_merge_grants;
    # 「216张【黑塔】加入商店」供给面零建模。
    '黑塔纪元': _compose_grant_legs(_make_char_grant_effect('大黑塔')),

    # 卡文「获得【生命之花】和4金币」:顾问解锁与 4 金币已在 GRANTS advisor 面 /
    # ECONOMY instant_gold=4 登记,本行零动作只发【生命之花】。
    '加拉赫顾问': _make_named_equip_grant_effect('生命之花', 1),

    # 卡文「获得【光能电池】和4金币」:顾问解锁与 4 金币已在 GRANTS advisor 面 /
    # ECONOMY instant_gold=4 登记,本行零动作只发【光能电池】。
    '停云顾问': _make_named_equip_grant_effect('光能电池', 1),

    # 卡文第三条目「获得4次免费刷新」由 STRATEGY_ECONOMY burst 注册行承载,本行零动作;
    # 完美投影仪是工具类装备,非占席道具。
    '及时雨': _compose_grant_legs(
        _make_random_star_char_effect(4, 2, count=3),
        _make_named_equip_grant_effect('完美投影仪', 1)),

    # 特殊景元与普通景元按名归并(全场同名同档模型,无独立身份条目);卡文
    # 「师徒」羁绊非注册羁绊(羁绊注册表零条目),零建模。
    '飞光·映月': _compose_grant_legs(
        _make_yingyue_tier_init_leg(),
        _make_char_grant_effect('镜流'),
        _make_char_grant_effect('景元')),

    # 卡文「师徒」羁绊非注册羁绊,零建模;天河泻强化与共场叠层属战斗内技能数值面,
    # repo/sim/live 均无读口,bot 零响应,真值归游戏侧。
    '飞光·传剑': _compose_grant_legs(
        _make_char_grant_effect('彦卿'),
        _make_char_grant_effect('景元')),

    # 卡文「遭遇节点的奖励变为2倍」效果条目实机和模拟器两边均盲,零建模。
    '武装突入': _make_box_grant_effect(('简易武装箱',
                                             '简易武装箱')),
    # 卡文伴生条目「下个节点全部未使用的员工投影仪消失」由 STRATEGY_EQUIP_EXPIRY_GRANTS
    # 表承载,两效果条目异构不入同表。
    '临时工合约': _make_named_equip_grant_effect('员工投影仪', 8),
    # 卡文穿戴条目/条件金条目零建模(STRATEGY_DESC_UNMODELED_KEYS 已登记)。
    '龙虎兄弟狸': _compose_grant_legs(
        _make_char_grant_effect('狸小龙'),
        _make_char_grant_effect('狸小虎'),
        _make_box_grant_effect(('简易武装箱', '简易武装箱'))),
    '列车同行星徽套组': _compose_grant_legs(
        _make_named_equip_grant_effect('列车同行星徽', 1),
        _make_char_grant_effect('丹恒·饮月'),
        _make_named_equip_grant_effect('高周波电锯', 1)),
    '银河学者星徽套组': _compose_grant_legs(
        _make_named_equip_grant_effect('银河学者星徽', 1),
        _make_char_grant_effect('艾丝妲'),
        _make_named_equip_grant_effect('胜利之旗', 1)),
    '贝洛伯格星徽套组': _compose_grant_legs(
        _make_named_equip_grant_effect('贝洛伯格星徽', 1),
        _make_char_grant_effect('希儿'),
        _make_named_equip_grant_effect('武器大师', 1)),
    '星间旅人星徽套组': _compose_grant_legs(
        _make_named_equip_grant_effect('星间旅人星徽', 1),
        _make_char_grant_effect('银枝'),
        _make_named_equip_grant_effect('永动机', 1)),
    '仙舟星徽套组': _compose_grant_legs(
        _make_named_equip_grant_effect('仙舟星徽', 1),
        _make_char_grant_effect('藿藿'),
        _make_named_equip_grant_effect('生命之环', 1)),
    '狼狩星徽套组': _compose_grant_legs(
        _make_named_equip_grant_effect('狼狩星徽', 1),
        _make_char_grant_effect('椒丘'),
        _make_named_equip_grant_effect('生命之环', 1)),
    '盛会之星星徽套组': _compose_grant_legs(
        _make_named_equip_grant_effect('盛会之星星徽', 1),
        _make_char_grant_effect('花火'),
        _make_named_equip_grant_effect('信心注入器', 1)),
    '昼之半神星徽套组': _compose_grant_legs(
        _make_named_equip_grant_effect('昼之半神星徽', 1),
        _make_char_grant_effect('风堇'),
        _make_named_equip_grant_effect('生命之环', 1)),
    '夜之半神星徽套组': _compose_grant_legs(
        _make_named_equip_grant_effect('夜之半神星徽', 1),
        _make_char_grant_effect('万敌'),
        _make_named_equip_grant_effect('杀红眼', 1)),
    '追击星徽套组': _compose_grant_legs(
        _make_named_equip_grant_effect('追击星徽', 1),
        _make_char_grant_effect('飞霄'),
        _make_named_equip_grant_effect('永动机', 1)),
    '击破星徽套组': _compose_grant_legs(
        _make_named_equip_grant_effect('击破星徽', 1),
        _make_char_grant_effect('阮·梅'),
        _make_named_equip_grant_effect('流星飞翼', 1)),
    '群攻星徽套组': _compose_grant_legs(
        _make_named_equip_grant_effect('群攻星徽', 1),
        _make_char_grant_effect('翡翠'),
        _make_named_equip_grant_effect('反卫星狙击枪', 1)),
    '能量星徽套组': _compose_grant_legs(
        _make_named_equip_grant_effect('能量星徽', 1),
        _make_char_grant_effect('星期日'),
        _make_named_equip_grant_effect('胜利之旗', 1)),
    '治疗星徽套组': _compose_grant_legs(
        _make_named_equip_grant_effect('治疗星徽', 1),
        _make_char_grant_effect('风堇'),
        _make_named_equip_grant_effect('生命之环', 1)),
    '燃血星徽套组': _compose_grant_legs(
        _make_named_equip_grant_effect('燃血星徽', 1),
        _make_char_grant_effect('万敌'),
        _make_named_equip_grant_effect('杀红眼', 1)),
    '减益星徽套组': _compose_grant_legs(
        _make_named_equip_grant_effect('减益星徽', 1),
        _make_char_grant_effect('黄泉'),
        _make_named_equip_grant_effect('高周波电锯', 1)),
    '持续伤害星徽套组': _compose_grant_legs(
        _make_named_equip_grant_effect('持续伤害星徽', 1),
        _make_char_grant_effect('卡芙卡'),
        _make_named_equip_grant_effect('反重力皮靴', 1)),
    '量子同频星徽套组': _compose_grant_legs(
        _make_named_equip_grant_effect('量子同频星徽', 1),
        _make_char_grant_effect('希儿'),
        _make_named_equip_grant_effect('反重力皮靴', 1)),
    '护盾星徽套组': _compose_grant_legs(
        _make_named_equip_grant_effect('护盾星徽', 1),
        _make_char_grant_effect('砂金'),
        _make_named_equip_grant_effect('自适应外骨骼', 1)),
    '战技点星徽套组': _compose_grant_legs(
        _make_named_equip_grant_effect('战技点星徽', 1),
        _make_char_grant_effect('丹恒·饮月'),
        _make_named_equip_grant_effect('高周波电锯', 1)),
    '优势火力论': _compose_grant_legs(
        _make_named_equip_grant_effect('特权赋予卡', 1),
        _make_box_grant_effect(('简易武装箱',))),
    '复印件': _make_owned_emblem_copy_effect(),
    # 卡文句①「【随便骰子】会为你的角色随机出其推荐列表中的装备」是随便骰子固有行为说明,
    # 两种读法 bot 行为零差异,零建模。
    '客制化服务': _make_named_equip_grant_effect('幸运星', 3),
    '军备供应链': _make_delayed_grant_effect('军备供应链'),
    # 卡文句②「【和平手枪】提供5%幸运一击率」是装备自身增益,游戏侧自算,零建模。
    '手枪发烧友': _make_named_equip_grant_effect('和平手枪', 5),
    # 卡文条目3「你的羁绊最多只能激活到4人口对应的效果」零建模,两种读法行为等价,
    # 依据见 invest_effects.md D 类行与 13_pick_family.md bond_cap 指针。
    '多元化团队': _make_named_equip_grant_effect('财富宝钻', 2),
    '装备方案A': _compose_grant_legs(
        _make_named_equip_grant_effect('光速螺旋桨', 1),
        _make_named_equip_grant_effect('反重力皮靴', 1),
        _make_named_equip_grant_effect('折叠小刀', 1)),
    '装备方案B': _compose_grant_legs(
        _make_named_equip_grant_effect('冷笑话引擎', 1),
        _make_named_equip_grant_effect('永动机', 1),
        _make_named_equip_grant_effect('和平手枪', 1)),
    # 精密拆装·彩:只辖发放,穿戴面零建模(授予≠穿戴)。
    '精密拆装·彩': _compose_grant_legs(
        _make_named_equip_grant_effect('精密拆装扳手', 1),
        _make_named_equip_grant_effect('随便骰子·特权', 1)),
    # 财富就是力量:只辖「获得1个【财富宝钻】」句;增幅句「额外提供30%前/后台强度和20%速度增幅」战力类零建模。
    '财富就是力量': _make_named_equip_grant_effect('财富宝钻', 1),

    '天降救兵': _compose_grant_legs(_make_random_star_char_effect(1, 3),
                                 _make_box_grant_effect(('简易武装箱',))),

    # 梦境大舞台:只辖即时「获得【花火】」句;条件段(盛会之星羁绊→盛会之星星徽)走 STRATEGY_BOND_TIER_GRANTS 另表
    # 结算拍发放;对应 GRANTS 行 equips_immediate 保持空(条件发放禁补即时字段)。
    '梦境大舞台': _compose_grant_legs(_make_char_grant_effect('花火')),
    # 精密拆装·银:「随机简易武装」并入「简易装备」池(卡文短词,无独立类别);发放精密拆装扳手不走金面拦截
    # (金面规则只辖「再获得拆装扳手」,本卡发放自身照常入栏)。
    '精密拆装·银': _compose_grant_legs(
        _make_named_equip_grant_effect('精密拆装扳手', 1),
        _make_random_equip_effect('简易装备', 1)),

    '精密拆装·金': _compose_grant_legs(_make_named_equip_grant_effect('精密拆装扳手', 1),
                                     _make_named_equip_grant_effect('冶金炉', 1),
                                     _make_random_equip_effect('简易装备', 2)),
    '武装支援': _compose_grant_legs(_make_random_equip_effect('简易装备', 1),
                                    _make_reinforcement_effect(((3, 2),))),
    # 武装支援+:6金币句在 STRATEGY_ECONOMY(instant_gold=6),不入本效果体。
    '武装支援+': _compose_grant_legs(_make_random_equip_effect('简易装备', 1),
                                     _make_reinforcement_effect(((4, 1),))),
    '大扩招': _compose_grant_legs(_apply_effect_recruit_drain,
                                   _make_named_equip_grant_effect(
                                       '完美投影仪', 1)),
    # 全员晋升:只辖「获得2个【拆装扳手】」句;板面重写句在 STRATEGY_EFFECTS(board_rewrite)承载。
    '全员晋升': _make_named_equip_grant_effect('拆装扳手', 2),
    '全武行': _make_named_equip_grant_effect('武器大师', 1),
    # 无伤通关:只辖「获得1个【生命之花】」句;条件金句(战斗结束时无角色陷入无法战斗 → +1金)零建模,
    # 估值登记走 STRATEGY_ECONOMY instant_gold=1。
    '无伤通关': _make_named_equip_grant_effect('生命之花', 1),
    # 幸运星祝福:只辖「获得1个【幸运星】」句;祝福面在 STRATEGY_EFFECTS(UNIT_BUFF 零响应)承载。
    '幸运星祝福': _make_named_equip_grant_effect('幸运星', 1),
    '折叠小刀祝福': _make_named_equip_grant_effect('折叠小刀', 1),
    '和平手枪祝福': _make_named_equip_grant_effect('和平手枪', 1),
    '生命之花祝福': _make_named_equip_grant_effect('生命之花', 1),
    '量产型装甲祝福': _make_named_equip_grant_effect('量产型装甲', 1),
    # 独家代言:「从3件进阶装备中选择一件」按占位选定件固定发放以牙还牙甲(sorted 进阶名单首件),
    # 披露键 = cw_investments.STRATEGY_ENDORSE_ADVANCE_CHOICE_PLACEHOLDER。
    '独家代言': _make_named_equip_grant_effect('以牙还牙甲', 1),
    # 星星相印:只辖「获得1个【员工投影仪】」句;合成金条目另路(STRATEGY_EFFECTS ON_MERGE + kernel 合成事件)。
    '星星相印': _make_named_equip_grant_effect('员工投影仪', 1),
    # 小复制:7金币句在 STRATEGY_ECONOMY(instant_gold=7),不入本效果体。
    '小复制': _make_named_equip_grant_effect('员工投影仪', 2),
    # 小复制+:13金币句在 STRATEGY_ECONOMY(instant_gold=13),不入本效果体(其余同小复制)。
    '小复制+': _make_named_equip_grant_effect('员工投影仪', 2),
    '赌神·银': _make_named_equip_grant_effect('随便骰子', 1),
    # 无害垃圾:8金币句在 STRATEGY_ECONOMY(instant_gold=8),不入本效果体。
    '无害垃圾': _make_named_equip_grant_effect('垃圾袋', 1),
    '黄金垃圾': _make_named_equip_grant_effect('金垃圾袋', 1),
    '钻石恒永久': _make_named_equip_grant_effect('红钻', 1),
    # 这么大的钻石:「佩佩携带宝钻」穿戴句零建模(披露键 cw_investments.STRATEGY_DESC_UNMODELED_KEYS
    # strategy_worn_equip_unmodeled);宝钻数值联动(diamond_count/deploy_cap/back_layout)
    # 由 sim 拿卡落地拍直调 on_diamond_acquired。
    '这么大的钻石': _compose_grant_legs(_make_char_grant_effect('佩佩'),
                                     _make_named_equip_grant_effect(
                                         '财富宝钻', 1)),
    **{name: _make_char_grant_effect(char, count, star=star, card=name)
       for name, (char, count, star) in _STRATEGY_CHAR_GRANTS.items()},
    **{name: _make_bound_char_grant_effect(name, *spec)
       for name, spec in _STRATEGY_CHAR_GRANT_BINDINGS.items()},
    **{name: _make_delayed_offer_effect(name)
       for name in STRATEGY_DELAYED_OFFERS},
    **{name: _make_delayed_grant_effect(name)
       for name in _STRATEGY_DELAYED_TWO_LEG_GRANTS},
    '许诺特权': _make_delayed_only_grant_effect('许诺特权'),
    # 先亏后盈:只辖延时句;损血句不入效果体——kernel 无 hp 轨迹追加原语,只能在 sim 通道(apply_strategy_pick_hp 负值支)处理。
    '先亏后盈': _make_delayed_only_grant_effect('先亏后盈'),
    # 好运令牌·银:发放物「好运令牌」与卡名异名(族内首例,登记行 item 见 STRATEGY_DELAYED_GRANTS)。
    '好运令牌·银': _make_delayed_only_grant_effect('好运令牌·银'),
    '快请专家·金': _make_delayed_only_grant_effect('快请专家·金'),
    '是钻石总会发光': _make_delayed_only_grant_effect('是钻石总会发光'),
    # 回收计划:「获得1件进阶装备」卡面无「随机」词,判读按随机类别池均匀 v0(STRATEGY_RANDOM_EQUIP_ASSUMPTION_KEYS 家族键承载,零新增键)。
    '回收计划': _compose_grant_legs(
        _make_random_equip_effect('进阶装备', 1),
        _make_delayed_only_grant_effect('回收计划')),

    '回收计划+': _compose_grant_legs(_make_random_equip_effect('进阶装备', 1),
                                 _make_delayed_only_grant_effect('回收计划+')),

    '红钻闪耀': _compose_grant_legs(_make_named_equip_grant_effect('红钻', 1),
                                 _make_delayed_only_grant_effect('红钻闪耀')),

    '蓝钻闪耀': _compose_grant_legs(_make_named_equip_grant_effect('蓝钻', 1),
                                 _make_delayed_only_grant_effect('蓝钻闪耀')),

    '好运令牌·金': _compose_grant_legs(_make_named_equip_grant_effect('好运令牌', 1),
                                     _make_random_equip_effect('简易装备', 1)),
    '好运令牌·彩': _make_delayed_grant_effect('好运令牌·彩'),

    # 升级锅炉:获得句后置于条件句仍判选卡即得(「立刻标记」家族口径的反例首例,后继同形卡引用时注意);
    # 句①(对简易装备用冶金炉升格)修饰面零建模,持卡不改冶金炉上报链行为。
    '升级锅炉': _make_named_equip_grant_effect('冶金炉', 2),
    # 控制规模:只辖「获得【财富宝钻】」句;帽改写(最大等级7级)走 STRATEGY_ECONOMY level_cap_override,
    # 40金币句走 instant_gold;宝钻数值联动由 sim 选卡落地拍直调 on_diamond_acquired(本效果体零涉)。
    '控制规模': _make_named_equip_grant_effect('财富宝钻', 1),
    # 分解万物:只辖「获得1个【物质分解液】」句;装备改写句在 STRATEGY_EFFECTS(执行端零写,只靠画面读数),
    # 追伤/减伤句战力类零建模。
    '分解万物': _make_named_equip_grant_effect('物质分解液', 1),
    # 鲜血阶梯:只辖「获得1个【斩首行动】」句;斩首行动 ∈ 进阶类,双持局该获得事件被好运来转换行(STRATEGY_EQUIP_GAIN_CONVERSIONS)
    # 拦截改发好运令牌(链上真值,零特判);逐击杀叠层 +8% 伤害句击杀事件不可数,sim/live 皆盲零建模。
    '鲜血阶梯': _make_named_equip_grant_effect('斩首行动', 1),
    # 完美进化 = 双条目工厂直书登记行(人才激励同形:即时 1 手册+延时
    # 入队 4 节拍;「4个节点后，获得一个【战场进化手册】」延时效果条目;rand=
    # False 确定发放)。
    '完美进化': _make_delayed_grant_effect('完美进化'),
    # 都是这家伙的错！ = 获得时点两条效果条目组合登记行(卡文「获得【命运圣杯星徽】
    # 和10金币」语序直读:徽→金):条目1 徽 = 具名确定发放(rand=False 策略卡
    # 侧具名条目通道归属,分野即终态口径见模块头;命运圣杯星徽 ∉ 精密
    # 金面判据映射 gate 恒 None 走纯发放循环);金条目 = STRATEGY_ECONOMY
    # instant_gold=10 已登记承载,金面禁直写不进效果体;救援效果条目(「视为完美
    # 通关」条件改写)系结算时点条件触发非获得时点,另域分治 =
    # cw_investments.STRATEGY_PERFECT_RESCUE_GRANTS + kernel/cw_env_grants
    # .check_strategy_perfect_rescue 三件套;登记面 STRATEGY_GRANTS 零登记
    # (装备效果条目唯一出现点纪律,控制规模同物同形);不入泛化表防撞键;rng
    # 零消费。
    '都是这家伙的错！': _compose_grant_legs(
        _make_named_equip_grant_effect('命运圣杯星徽', 1)),
    # 摸个鱼吧III = 摸个鱼吧族收官卡两条效果条目分治登记行(卡文「摸到了！获得18个
    # 【青雀】和2个【好运令牌】！」,「和」连接两条效果条目、「获得」句首辖青雀效果条目):
    # 本行只辖令牌效果条目——好运令牌 = 工具类装备(cw_equipment_data
    # category='工具'),归 equips 装备库存域禁入占席道具通道(快请专家·彩
    # 在码裁定:入 items 会错进 BENCH_ITEM_NAMES 被当占席道具),不在精密
    # 金面判据映射内(gate 恒 None)走纯发放循环,获得零级联(∉ EQUIP_ACQUIRE_
    # CONSEQUENCES);count=2 = 卡面明写,循环逐件一条确定发放(rand=False
    # 卡文无随机词,零 rng 消费),即时具名令牌效果条目族内首例 ×2(先例好运令牌·
    # 金/·彩均 ×1);送卡效果条目不入本行:登记面镜像 = cw_investments.STRATEGY_
    # GRANTS 同卡行(已登记 chars_immediate 单元素——「18个」数量失真族
    # 先例申报,估值档机器只读 chars 集合零影响;非 advisor 无运行时消费道,
    # 送卡状态副本写端缺口族级维持);条目参数唯一出现点,不入泛化表防撞键。
    '摸个鱼吧III': _make_named_equip_grant_effect('好运令牌', 2),
    # 琼玉专家:青雀:只辖「获得2个【冶金炉】」句;「装备着3个随机星徽」穿戴句零建模(披露键 strategy_worn_equip_unmodeled)。
    '琼玉专家:青雀': _make_named_equip_grant_effect('冶金炉', 2),
    # 贸易专家:停云:只辖箱×4+扳手×1 句;发放精密拆装扳手不走金面拦截(金面规则只辖「再获得拆装扳手」)。
    '贸易专家:停云': _compose_grant_legs(
        _make_box_grant_effect(_STRATEGY_BOX_GRANTS['贸易专家:停云']),
        _make_named_equip_grant_effect('精密拆装扳手', 1)),
}
"""策略卡获得效果注册表(键 = 注册表规范名;骇客单行自 pick_invest.py 迁入,
开箱分支条目由工厂自 _STRATEGY_BOX_GRANTS 生成,援军族由工厂自
_STRATEGY_REINFORCEMENT_GRANTS 生成,随机装备族由工厂自
_STRATEGY_RANDOM_EQUIP_GRANTS 生成(泛化 (category, count) 行,池 =
装备注册表按类别派生),组合卡(买彩票+/武装支援/武装支援+/
精密拆装·银/大扩招/回收计划/这么大的钻石/贸易专家:停云〔箱条目参数引自镜像表,
组合行覆盖镜像派生的单箱条目〕)直书登记行
由组合子组合两条效果条目(非表生成),具名装备授予族(全员晋升/无伤通关/星星相印/
小复制/小复制+/赌神·银/无害垃圾/黄金垃圾/钻石恒永久/升级锅炉/控制规模/
分解万物/鲜血阶梯/摸个鱼吧III/琼玉专家:青雀)
直书登记行由
_make_named_equip_grant_effect 生成闭包,具名角色发放族(溜佩佩/溜佩佩+/
招财狗/艾丝妲的猛犬!/狸职手续,名单值形 (发放角色, 发放只数))由工厂自
_STRATEGY_CHAR_GRANTS 生成,策略延时 offer 族由工厂自
cw_investments.STRATEGY_DELAYED_OFFERS 派生,策略延时发放族按卡文句式
分流:带即时短句的成员经双条目成员集走双条目工厂派生,纯延时单句卡显式单行
登记延时-only 载体(直用双条目工厂 = 拿卡错发即时条目),随机条目×入队条目组合
(回收计划)由组合子组合两条效果条目——新展开卡注册随批
二选一显式登记,键集封闭断言守住两表面零漂移)。未收录名 = 零效果分派
(查无效果安静不写,真值归观察覆盖)。与 STRATEGY_EFFECTS(经济聚合面)
职责分离声明见各表模块头。"""


# ===== 升级触发状态副本发放条目(节节高升族,本节只辖角色条目)=====

#: 升级发放条目采样分支的具名流键(流键形 ``action/level_up_gift/<序>``)。
LEVEL_UP_GIFT_RNG_TOOL: str = 'level_up_gift'

#: 建模假设披露键:满级段费用上钳 5 是采样池值域的代码口径,卡面只载下钳 1,非实测游戏行为。
LEVEL_UP_GIFT_ASSUMPTION_KEYS: tuple[str, ...] = (
    'level_up_gift_cost_clamp_pool_domain',
)


def apply_level_up_char_gift(gs: GameState, *, levels: list[int],
                             sig: ChannelSig) -> list[str]:
    """节节高升升级发放:逐跨级等级各发 1 名随机 2★ 角色(消费位唯一 = 升级值变更回调 gift 分支 sim 门内,live 不调用不采样)。
    费用档 = ``max(1, min(5, lv - 4))``;采样池 = ``cw_pool.grant_char_pool``(规格域 ∩ 当时牌库、未解锁专家剔除,
    禁直接 ``random_char_pool`` 静态取池)→ ``gain_character(star=2, rand=True)``;零金写(金条目由记账层伴生现值覆盖,再写即双记)。
    """
    from sr_od.application.currency_war.kernel.cw_action_report import (
        action_sampling_rng,
    )
    from sr_od.application.currency_war.kernel.cw_gain_chain import (
        gain_character,
    )
    roll_rng = action_sampling_rng(LEVEL_UP_GIFT_RNG_TOOL, None)
    steps: list[str] = []
    for lv in levels:
        cost = max(1, min(5, lv - 4))
        pool = grant_char_pool(gs, RandomCharSpec(cost=cost, star=2))
        if not pool:
            log.warning(f'[cw-gain] 节节高升升级发放池空(注册表漂移?):'
                        f'lv={lv} cost={cost}')
            continue
        name = roll_rng.choice(pool)
        gain_character(gs, name, 2, rand=True, sig=sig,
                       evidence='levelup_gift_char', producer=_PRODUCER)
        steps.append(f'levelup_gift_char:{name}@2star')
    return steps
