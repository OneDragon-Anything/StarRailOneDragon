"""cw4 判据契约层:每个判据的语境前提写成谓词级契约,注册于本模块 ``CONTRACTS``
(键集由静态完备性测试与 criteria 公开函数交叉核对)。判据消费位(entry.py / shop.py)经
``ensure_contract`` 核验:前提不成立 ⇒ 该判据本帧弃权 + ``criteria_contract_violation`` 计数,
禁静默执行;fail-closed 不抛异常(谓词异常同判弃权)。契约层只加前提核验,禁改判据本体数学。
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass
class ContractCtx:
    """契约核验的决策帧上下文:字段取值时机 = 判据消费点当帧现读(非生成期快照),缺失语义 = None
    (由各前提谓词自行解读)。k_members 空/None = 目标线未成型;gold 在商店波为支出后逻辑态金;
    reserve = S 预留值;k_target = target_comp 原值(None = 空窗未锁定);k_fallback_available False =
    保守侧不回退(合法);k_fallback_resolved 在供给在场时解析为空 = 违例;k_fallback_band 值域
    p1_gap/p1_lock_band,None = 带未知按保守期待处置(空 = 违例)。
    """

    k_members: tuple[str, ...] | None = None
    gold: int | None = None
    reserve: int | None = None
    k_target: object = field(default=None)
    k_fallback_available: bool = field(default=False)
    k_fallback_resolved: object = field(default=None)
    k_fallback_band: str | None = field(default=None)


def _s_reserve_line_formed(ctx: ContractCtx) -> bool:
    """S 预留前提:S 预留只在对目标线成型的语境下预留(禁恒预留),前提 = k_members 非空。"""
    return bool(ctx.k_members)


def _gold_minus_reserve_ctx(ctx: ContractCtx) -> bool:
    """r2 预算门前提:决策帧现读金与预留值均非 None(金−预留 ≥ 刷价才批),缺任一即弃权。
    澄清:付费刷新预算门不在 S 预留拦截对象列——此处预留是预算语境输入,非硬约束预留。
    """
    return ctx.gold is not None and ctx.reserve is not None


def _k_projection_domain_full(ctx: ContractCtx) -> bool:
    """K 投影前提:target_comp 值域全集含空窗期(None)。把 None 当终局锁定直接投影 = 域错位,
    空窗死锁环(K 空→零买入→板面零变化→永不锁)。k_target 非 None 恒过;None 且供给缺 = 合法不回退;
    供给在场而 ``k_fallback_resolved`` 空 = 违例弃权;回退单一源 = ``cw_intention.k_empty_window_fallback``。"""
    if ctx.k_target is not None:
        return True
    if not ctx.k_fallback_available:
        return True
    return bool(ctx.k_fallback_resolved)


@dataclass(frozen=True)
class Contract:
    """单判据契约:前提谓词(None=无条件)+ 适用范围声明 + 规格基准。

    前提谓词签名统一 ``ContractCtx -> bool``;None=前提恒真(仍需
    显式登记适用范围声明,防「未审计」与「无条件」混淆)。
    """

    precondition: Callable[[ContractCtx], bool] | None
    scope: str     # 适用范围声明一句(该判据语境前提的适用面)
    anchor: str    # 规格基准(现行文档节/引理号/符号名;历史 IMPL_DESIGN 节号已重定基准,映射见 git 历史)


# : (模块,函数) → Contract;键集与 criteria 全公开函数静态交叉核对,漏登记 = 测试红
# : 非 criteria 键(三先例 + K 空窗回退消费位)单列在表尾
CONTRACTS: dict[tuple[str, str], Contract] = {
    # —— criteria/buy ——
    ('buy', 'ev_buy_candidates'): Contract(
        _s_reserve_line_formed,
        'EV 买候选(S 预留消费位):辖 EV 买面,前提=目标线成型',
        '02_mandate_layer §4(硬约束封闭定义)'),
    ('buy', 'ev_buy_veto'): Contract(
        None, 'EV 买否决门(随候选流一体;R7-1 发射面后半)',
        'BYPASS_TABLE 对应行(criteria/__init__.py 单一源;buy.ev_buy_* 行)'),
    # —— criteria/sell ——
    ('sell', 'sell_for_interest'): Contract(
        None, '凑息档 EV 面(T_SEARCH 缺省 fail-closed 自带)',
        '桶不动资格(11_shop_decisions §2)'),
    ('sell', 'funding_support_sell'): Contract(
        None, '支付支撑通道(两臂同开;触发=金不足自带 gold<need 门)',
        '02_mandate_layer §2/§7+BYPASS_TABLE 行(支付支撑通道)'),
    # —— criteria/levelup ——
    ('levelup', 'upgrade_trigger'): Contract(
        None,
        '升级触发单判据三分派(stay_gate/natural):辖锁定后 ∧ '
        'plane2_started 双条件,判据体内自判;前提恒真(旧人口位板满'
        '口径前提随人口位臂删除消亡)',
        '11_shop_decisions §2 升级触发行(用户裁定 2026-10-18)'),
    ('levelup', 'prob_band_of_cost'): Contract(
        None, '最优概率带查表(REFRESH_PROB 1..9 域内峰值区间,平顶'
        '整段;输入全为游戏定义量)',
        '11_shop_decisions §2 停留门(带模型)'),
    ('levelup', 'spend_unified'): Contract(
        None, '整买纪律(M3 义务侧消费)',
        '11_shop_decisions(D-BUYNOTE 修复池编号,原文考古走 git 历史)'),
    ('levelup', 'lv9_stop'): Contract(
        None, '等级上限停(历史键名;单一源=注册表 level_max,消费位传'
        '上下文注册表 .level_max;义务侧消费)',
        '01_math_framework §3.3'),
    ('levelup', 'xp_ledger_stop'): Contract(
        None, 'XP 期望账本升级停(lv9_stop 轮内盲区补位;与 lv9_stop '
        '同位合取消费,消费位=shop M3 批/shop 溢余段 L3;live level_max=10 '
        '无门槛表项判据不辖,行为零变更)',
        'kernel/cw_economy.xp_apply_clicks 推进算子单一源'),
    ('levelup', 'fund_line_gate'): Contract(
        None, '升级资金线门(现金口径单门,花后金 ≥ saturation_line;'
        '出辖两支 = 终局域末战 ALL IN/买断制,判据体内自判)——前提恒真',
        '11_shop_decisions §2 资金线门行'),
    # —— criteria/refresh ——
    ('refresh', 'refresh_warranted'): Contract(
        None,
        '三段式刷新判据主式(查表零计算:P1 恒不刷'
        '〔plane2_started 谓词〕/P2 未锁窗口候选缺件/锁定后星级目标'
        '——带归属绑定 = 当前停留目标的带);目标可买合取已随预测门'
        '退役删除(11 号稿 §3 预测门整拆——刷新时点'
        '预测不可算,判据收敛三分派,拒因键 target_unbuyable 同批'
        '退役);无标定槽位依赖',
        '11 号稿 §3(用户裁定「期望价值难算不'
        '直观,星级目标直接驱动」——R1 路径总账判据面退役的替代面;'
        '预测门整拆)'),
    ('refresh', 'r2_budget'): Contract(
        _gold_minus_reserve_ctx,
        '付费刷新预算门:前提=金−预留语境(现读金与预留均在场;'
        'r2 不在硬约束③ S 预留拦截对象列)',
        'ZERO_REFRESH_DIAG §3 第 3 条(规格辖域)+01_math_framework §3.4'),
    ('refresh', 'r2_card_reserve'): Contract(
        None, 'R2 预算门卡价预留 ρ 单一源(停留目标实费档现读纯函数;'
        '锁定支恒有值,未锁窗口恒 0——两分支口径分行声明)',
        '2026-10-28 用户裁定实费档实现口径(停留目标 = '
        'stay_target_of 单一源)'),
    ('refresh', 'qualified_member_costs'): Contract(
        None, '合格集费带单一源(压牌库同轴带单一消费源;'
        '注册表现读纯函数;T-263 批)',
        '注册表(压牌库轴带)'),
    # —— criteria/stockpile ——
    ('stockpile', 'stockpile_buy'): Contract(
        _s_reserve_line_formed,
        'M6 压库买入(S 预留消费位):辖 M6,前提=目标线成型',
        'ZERO_REFRESH_DIAG §3 第 3 条+02_mandate_layer §4 ③'),
    # —— criteria/equipment ——
    # endgame_context 行是待办登记勿删:定案手段 = 实机 boss 掉血分布交叉核对,尚未执行
    ('equipment', 'endgame_context'): Contract(
        None, 'D-P3 修复池项 OPEN 登记成待办不变(定案手段 = 实机 boss 掉血'
        '分布对拍,从未执行),复活须先「对拍定案→三形态标注→已写进代码」'
        '全流程', 'D-P3 修复池(原文考古走 git 历史)'),
    # —— 第七面「换线」残留件 ——
    ('proof', 'stop_buy'): Contract(
        None, '停买谓词(分类,非发射;输入=K/持有名单)',
        'BYPASS_TABLE 对应行(谓词)+02_mandate_layer §3'),
    # —— 三先例的非 criteria 消费位 ——
    # —— 第三病灶(K 空窗回退)消费位 ——
    ('shop', 'k_projection'): Contract(
        _k_projection_domain_full,
        '商店线方向 pass K 投影:前提=战略层产物 target_comp 值域全集'
        '含 None——回退辖两带(空窗带=hoard 回退见即买并集 / '
        '候选首位带=过渡候选首位条目见即买集;换轴后任意位面同判,'
        '旧 P2+ 位面带已废),单一源=cw_intention(禁复制);'
        '供给在场而回退解析空集即违例(两带均构造性非空)',
        'K 投影 None 值域裁定'
        '+旧核缺口审查修订'
        '+K 空窗回退规格补注'
        '+proofs/p86-proof-batch.md §4.6(带维度非对称期待;甲/乙臂退役修订;'
        '换轴再修订)'),
}


def ensure_contract(fn_key: tuple[str, str], ctx: ContractCtx,
                    counters: dict | None = None) -> bool:
    """判据契约核验入口:返回 True = 前提成立照常求值/发出;False = 该判据本帧弃权,并向 ``counters``
    写 ``criteria_contract_violation:<模块>.<函数>`` 计数。fail-closed 不抛异常不断局:键未登记与
    谓词异常均按违例处置(弃权 + 计数),消费位跳过本帧求值。
    """
    name = f'{fn_key[0]}.{fn_key[1]}'
    contract = CONTRACTS.get(fn_key)
    if contract is None or contract.precondition is None:
        if contract is None:
            if counters is not None:
                key = f'criteria_contract_violation:{name}'
                counters[key] = counters.get(key, 0) + 1
            return False
        return True
    try:
        ok = contract.precondition(ctx)
    except Exception:
        ok = False      # 谓词异常=fail-closed(弃权,不抛出)
    if not ok and counters is not None:
        key = f'criteria_contract_violation:{name}'
        counters[key] = counters.get(key, 0) + 1
    return ok
