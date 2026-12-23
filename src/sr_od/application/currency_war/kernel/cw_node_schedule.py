"""货币战争节点日程真值表(kernel 纯数据件,零依赖)。
节点身份 = (位面, 轮) 序位元组(NodePos,1 基);「推进 +1」后继 = sequence_next(全仓唯一实现,位面切换在此发生),None = 超出序列表,调用方按局终处理——超 P3 末节点 = 胜利终局,hp 归零 = 败局不经后继原语。
P1=9/P2=7/P3=7 节点,默认序列 = 地面真值(docs/game/currency_war/research/plane_schedule_observed.md;P3 证据等级低于 P1/P2)。
改节点序列的环境经 resolve_plane_node_seqs 修饰,修饰结果落 GameState 场字段 node_seq_by_plane,运行时读场字段,不逐点重推。
模块归属:真值表住 kernel,sim 后端同源 import 本表;kernel 模块级禁 import sim。
"""
from __future__ import annotations

from typing import TypeAlias

#: 节点序位(位面,轮次),二元素整数元组,1 基;字典序 = 有效节点序列按位面拼接展平的全序。
NodePos: TypeAlias = tuple[int, int]

#: 节点类型词表(NodeKey.kind 合法值;与状态容器/日程表同域)。
NODE_KINDS: frozenset[str] = frozenset({
    'reward', 'battle', 'supply', 'encounter', 'boss',
})

#: P1 地面真值序列(9 节点;来源 plane_schedule_observed.md,42 局零反例)。
P1_NODE_SEQUENCE: tuple[str, ...] = (
    'reward', 'reward', 'battle', 'battle', 'supply',
    'battle', 'encounter', 'reward', 'boss',
)

#: P2 地面真值序列(7 节点;来源同上)。
P2_NODE_SEQUENCE: tuple[str, ...] = (
    'battle', 'battle', 'supply', 'battle', 'encounter', 'reward', 'boss',
)

#: P3 默认序列(7 节点,与 P2 同型;来源 = plane_schedule_observed.md 单局实盘截图节点条,
#: 证据等级低于 P1/P2,逐格复核待实机局,详见该文档「位面 3 观测现状」)。
P3_NODE_SEQUENCE: tuple[str, ...] = (
    'battle', 'battle', 'supply', 'battle', 'encounter', 'reward', 'boss',
)

#: 逐位面真值表(键 = 位面 1 基;三位面全序列在表)。
PLANE_NODE_TABLES: dict[int, tuple[str, ...]] = {
    1: P1_NODE_SEQUENCE,
    2: P2_NODE_SEQUENCE,
    3: P3_NODE_SEQUENCE,
}

#: 节点改写规则(两类封闭集):
#: - ('insert_supply_before_boss',) 插入型:每个 'boss' 位前插一个 'supply';
#: - ('replace', 位面, 旧kind, 新kind) 替换型:指定位面把旧 kind 槽位换为新 kind(位面 = PLANE_NODE_TABLES 键,1 基)。
NodeRewriteRule: TypeAlias = tuple[str] | tuple[str, int, str, str]

#: 统一节点改写注册表:键 = 归一名(cw_investments.normalize_invest_name 口径),值 = 规则元组的元组,按序应用,多规则正交可同 env 共存。
#: 表外环境 = 无节点改写(白名单制,禁从效果原文自动猜规则;归属校验 = cw_investments._validate_env_node_seq)。
ENV_NODE_REWRITE_RULES: dict[str, tuple[NodeRewriteRule, ...]] = {
    # 「所有首领节点前都加入一个额外补给阶段」(效果原文):插入型,修饰后 P1=10/P2=8/P3=8。
    '人身意外险': (('insert_supply_before_boss',),),
    # 「第三位面的所有战斗节点都替换为遭遇节点」(id 117):替换型;
    # 「战斗节点」= 类型读法仅普通战斗,奖励/首领/补给/遭遇四类不换。
    '战争边疆': (('replace', 3, 'battle', 'encounter'),),
}


class PlaneSeqMissingError(RuntimeError):
    """序列直查缺键的显式停机:三位面默认序列均已在表,本异常只拦损坏半态字段或越界位面的直查,禁静默回退。"""


def resolve_plane_node_seqs(env_name: str) -> dict[int, tuple[str, ...]]:
    """环境名 → 逐位面节点序列(修饰规则唯一计算点,只在环境注册写场字段时执行一次;运行时消费面读 GameState 场字段 node_seq_by_plane,不逐点重推)。
    注册表命中环境 → 逐位面按序应用其规则元组(插入型 = 逐 'boss' 位前插 'supply',替换型 = 指定位面旧 kind 换新 kind);未命中 → 原样返回默认表。
    未被规则触达的位面原样复用默认表元组(对象同一性,供消费侧「修饰表与默认表逐值同」断言)。
    """
    rules = ENV_NODE_REWRITE_RULES.get(str(env_name or ''))
    if not rules:
        return dict(PLANE_NODE_TABLES)
    out: dict[int, tuple[str, ...]] = {}
    for plane, seq in PLANE_NODE_TABLES.items():
        mods: list[str] | None = None
        for rule in rules:
            if rule[0] == 'insert_supply_before_boss':
                src = seq if mods is None else mods
                mods = []
                for kind in src:
                    if kind == 'boss':
                        mods.append('supply')
                    mods.append(kind)
            else:
                _, tgt_plane, old_kind, new_kind = rule
                if int(tgt_plane) != plane:
                    continue
                src = seq if mods is None else mods
                mods = [new_kind if k == old_kind else k for k in src]
        out[plane] = tuple(mods) if mods is not None else seq
    return out


def node_sequence_of(plane: int,
                     seqs: dict[int, tuple[str, ...]] | None = None
                     ) -> tuple[str, ...]:
    """位面节点类型序列真值(缺键 → PlaneSeqMissingError)。
    seqs 给定(= GameState 场字段现值)→ 字段即权威(缺键 = 损坏半态或越界位面,同样抛);None → 默认表(未注册读回退)。
    """
    tables = seqs if seqs is not None else PLANE_NODE_TABLES
    seq = tables.get(int(plane))
    if seq is None:
        raise PlaneSeqMissingError(
            f'位面 {plane} 不在节点序列表中(表键 {sorted(tables)};'
            '序列直查缺键禁静默回退)')
    return seq


def sequence_next(pos: NodePos,
                  seqs: dict[int, tuple[str, ...]] | None = None,
                  ) -> NodePos | None:
    """节点序位的后继(「推进 +1」全仓唯一实现,位面切换在此发生)。四态:
    位面内 → 同位面下一轮 (p, r+1);位面末 → 下一位面首 (p+1, 1);pos 位面不在序列表或下一位面无序列表(现役 = 位面 3 末 = 对局走完)→ None = 调用方按局终处理。
    位面内 pos 超序列长(损坏坐标)→ ValueError,禁静默跨位面。
    seqs 给定(= GameState 场字段现值)→ 字段即权威;None → 默认表(与 node_sequence_of 同参约定)。
    """
    tables = seqs if seqs is not None else PLANE_NODE_TABLES
    plane, r = int(pos[0]), int(pos[1])
    seq = tables.get(plane)
    if seq is None:
        return None
    if r > len(seq):
        raise ValueError(
            f'节点序位 {plane}-{r} 超出位面 {plane} 序列长度 {len(seq)}'
            '(modeled 位面内损坏坐标,禁静默跨位面)')
    if r < len(seq):
        return (plane, r + 1)
    if plane + 1 in tables:
        return (plane + 1, 1)
    return None


def sequence_prev(pos: NodePos,
                  seqs: dict[int, tuple[str, ...]] | None = None,
                  ) -> NodePos | None:
    """节点序位的前驱(sequence_next 的镜像逆原语,位面切换在此发生;现役消费面 = 环境发放锁的完胜提前改写 cw_env_grants)。四态:
    位面内 → (p, r-1);位面首 → (p-1, len(前位面序列));pos 位面不在表或前一位面无表(现役 = 位面 1 首 = 全序列起点)→ None = 无前驱不回退;损坏坐标 → ValueError(与后继原语同判)。
    seqs 约定同 node_sequence_of;前一位面长度取当前 seqs 现值——解锁序位按发放刻日程写入而前驱按改写刻日程回退,同窗追加修饰环境的长度差 = 披露键 env_deploy_lock_modified_schedule_drift。"""
    tables = seqs if seqs is not None else PLANE_NODE_TABLES
    plane, r = int(pos[0]), int(pos[1])
    seq = tables.get(plane)
    if seq is None:
        return None
    if r > len(seq):
        raise ValueError(
            f'节点序位 {plane}-{r} 超出位面 {plane} 序列长度 {len(seq)}'
            '(modeled 位面内损坏坐标,禁静默跨位面)')
    if r > 1:
        return (plane, r - 1)
    prev_seq = tables.get(plane - 1)
    if prev_seq is None:
        return None
    return (plane - 1, len(prev_seq))


def node_round_cap(plane: int,
                   seqs: dict[int, tuple[str, ...]] | None = None) -> int:
    """位面 round 读数上限(cap 与序列同源 = 有效序列长度,序列修则 cap 随动)。三态:
    seqs 给定且含该位面 → len(seqs[plane]);给定但缺该位面(损坏半态)→ 12;None → 默认表长度(未注册读回退)。
    注意与恒 9 守卫不是逐位等价:P1 同为 9,P2 收紧 7 < 9(修饰局 P2 真长 8 由场字段覆盖,不受此回退影响)。
    """
    if seqs is not None:
        seq = seqs.get(int(plane))
        return len(seq) if seq is not None else 12
    seq = PLANE_NODE_TABLES.get(int(plane))
    return len(seq) if seq is not None else 12


def final_supply_pos(seqs: dict[int, tuple[str, ...]] | None = None,
                     ) -> NodePos | None:
    """展平全序列最后一个补给阶段位(卡文「进入最后一个补给阶段后获得30金币」的「最后一个」为全局限定词,整局恰一次;键升序位面拼接展平取末个 supply 位)。
    默认表现值 (3,3);修饰局触发位随 seqs 现值天然后移(如人身意外险 (3,7))。
    seqs 约定同 node_sequence_of;域内无 supply → None(现表恒非空,支未来形状防御)。
    """
    tables = seqs if seqs is not None else PLANE_NODE_TABLES
    anchor: NodePos | None = None
    for plane in sorted(tables):
        for r, kind in enumerate(tables[plane], start=1):
            if kind == 'supply':
                anchor = (plane, r)
    return anchor


def validate_sequences() -> None:
    """真值表结构守卫(模块自检,导入期执行):P1=9/P2=7/P3=7 轮数真值在此钉住,序列错位导入期炸错而非局中静默漂移。"""
    expected_lengths: dict[int, int] = {1: 9, 2: 7, 3: 7}
    for plane, seq in PLANE_NODE_TABLES.items():
        if len(seq) != expected_lengths[plane]:
            raise ValueError(
                f'P{plane} 序列长度 {len(seq)} ≠ 地面真值 '
                f'{expected_lengths[plane]}(plane_schedule_observed.md)')
        unknown = set(seq) - NODE_KINDS
        if unknown:
            raise ValueError(f'P{plane} 序列含集外节点类型: {sorted(unknown)}')


def validate_rewrite_rules() -> None:
    """改写注册表结构守卫(模块自检,import 即炸):规则形状封闭集——插入型单元素 / 替换型四元素(位面在真值表、kind ∈ NODE_KINDS、old≠new),键与规则元组非空。"""
    if not ENV_NODE_REWRITE_RULES:
        raise ValueError('ENV_NODE_REWRITE_RULES 空表(注册表必须显式留白'
                         '为空 dict 字面量,禁缺声明)')
    for name, rules in ENV_NODE_REWRITE_RULES.items():
        if not name:
            raise ValueError('ENV_NODE_REWRITE_RULES 含空串键')
        if not rules:
            raise ValueError(f'ENV_NODE_REWRITE_RULES[{name!r}] 空规则元组')
        for rule in rules:
            if not isinstance(rule, tuple) or not rule:
                raise ValueError(
                    f'规则形状非法({name!r}): {rule!r}(须为非空元组)')
            if rule[0] == 'insert_supply_before_boss':
                if len(rule) != 1:
                    raise ValueError(
                        f'插入型规则形状非法({name!r}): {rule!r}(单元素)')
            elif rule[0] == 'replace':
                if len(rule) != 4:
                    raise ValueError(
                        f'替换型规则形状非法({name!r}): {rule!r}'
                        '(四元素 = replace/位面/旧kind/新kind)')
                _, tgt_plane, old_kind, new_kind = rule
                if int(tgt_plane) not in PLANE_NODE_TABLES:
                    raise ValueError(
                        f'替换型规则位面 {tgt_plane} 不在真值表({name!r};'
                        f'表键 {sorted(PLANE_NODE_TABLES)})')
                if old_kind not in NODE_KINDS or new_kind not in NODE_KINDS:
                    raise ValueError(
                        f'替换型规则 kind 集外({name!r}): {old_kind!r}→'
                        f'{new_kind!r}(词表 {sorted(NODE_KINDS)})')
                if old_kind == new_kind:
                    raise ValueError(
                        f'替换型规则 old=new 无义({name!r}): {old_kind!r}')
            else:
                raise ValueError(
                    f'未知节点改写规则种类({name!r}): {rule[0]!r}'
                    '(封闭集 = insert_supply_before_boss / replace)')


validate_sequences()
validate_rewrite_rules()
