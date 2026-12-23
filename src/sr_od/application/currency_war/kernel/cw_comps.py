"""货币战争 阵容库(纯逻辑,可测,不碰游戏)。
⚠️ COMP_LIBRARY 条目为 V4.4 旧赛季口径:v4.7 换赛季后条目内羁绊键不在新注册表(trait_by_name),条目内容不更新。
两层架构:plaza_comps.json = base 事实层(实战频次/装备/节奏);本文件 COMP_LIBRARY = 手判层(深入游戏理解逐个敲定)。
factions = 核心羁绊键集(faction_reqs 档 0 派生,成型判定);flex_factions = 弹性次要羁绊(板面朝它铺不被 board_alignment 罚)。
知识源 = docs/game/currency_war/research/final_comps/ 系列 + docs/game/currency_war/data/plaza_meta.md。
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field

from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_game_state import (
    GameState,
    bench_units_of,
    deployed_rows_of,
)
from sr_od.application.currency_war.kernel.cw_investments import (
    GiftGrant,
)
from sr_od.application.currency_war.knowledge.cw_line_facts import (
    bond_members,
)
from sr_od.services.currency_war.currency_war_service import CurrencyWarService

_CW = CurrencyWarService()


def clamp(x: float, lo: float, hi: float) -> float:
    """限幅(lo..hi)。"""
    return lo if x < lo else (hi if x > hi else x)


# ===== 数据结构 =====

@dataclass(frozen=True)
class EquipChoice:
    """装备到人的两档选择(equip_assign 值元素):
    fixed = 首选装备(choices 单元素或多件固定);
    pool = 候选池(按优先序全候选都是关键件,黄泉第四件类)。
    """
    kind: str                       # 'fixed' | 'pool'
    choices: tuple[str, ...]        # fixed: 固定件;pool: 候选池按优先序


@dataclass
class Comp:
    """一套目标阵容(目标态快照:终局形态定义,不含时间过程)。
    factions = 核心羁绊键集(faction_reqs 档 0 派生,成型判定只看它);
    flex_factions = 弹性次要羁绊(不进 faction_reqs,板面朝它铺不被 board_alignment 罚、env/策略绑定照常亲和)。
    core_chars[0] = 定义件(主C),carry_anchor 的派生源。
    """
    name: str                    # "追击飞霄"/"昼神阿雅"/"万敌单C"(roster 单一源 = 本注册表)
    core_chars: list[str]        # 核心角色(名),首位 = 定义件(主C,carry_anchor 派生源)["姬子·启行","三月七"]
    faction_reqs: dict[int, dict[str, int]] = field(default_factory=dict)
    """羁绊要求(优先级结构):键 = 优先级档(0 最高,档号小 = 重要),
    值 = {羁绊规范名: 目标人数(几人激活算达标)}。
    - 档 0 = 核心羁绊层:同档多键 = 需要多个核心羁绊,等权、全部凑齐才成型;
    - 档 ≥1 = 加分层:进部署次层与采购面,不进成型判定;
    - 档 0 可缺席(非羁绊成型阵容,如反甲白厄——空 dict)。
    档内键书写顺序零语义(结构契约:阵容注册表结构统一裁定的羁绊
    优先级契约;唯一过渡期例外 =
    cw_intention 面板主羁绊名首键读法,随配方机器退役)。"""

    @property
    def key_equips(self) -> list[str]:
        """关键装备清单 = equip_assign 投影(汇总 + 去到人,可含重复,如阿雅需 2 反重力皮靴);实现委托 derive_key_equips。"""
        return derive_key_equips(self)

    shared_chars: list[str] = field(default_factory=list)
    """第二档终局成员(进终局成员集/采购面/送卡 shared 档;
    身份行为包——装备 key 件绑定/不卖保护/优先级 0 档——
    只挂 core,这是与 core 的语义边界)。"""
    # 站位要求:值域 'front'/'back'(排级)或 'front@0'-'front@3'/'back@4'-'back@9'
    # (槽位级,@n = board_index 全局槽位坐标,0-3=前排、4-9=后排;解析见 parse_char_position);
    # 槽位级优先占该槽,被占/超容则该排自适应回退;空 = 全按注册表 position_pref 默认。
    char_positions: dict[str, str] = field(default_factory=dict)
    flex_factions: list[str] = field(default_factory=list)  # 弹性次要羁绊(不进 faction_reqs;与档 ≥1 键互斥——建库校验)

    # equip_assign 字段语义冻结,各套填值为草案级(流派统计刷新可再改);
    # 教义级内容(铁三角/替班不卖)逐条对 final_comps 各篇原文,不自创。
    equip_assign: dict[str, list[str | EquipChoice]] = field(default_factory=dict)
    """装备到人(C4 最大新增;C5 完成态 = 关键装备唯一真源):角色名 → 装备序列
    (str=fixed 首选 / EquipChoice 两档)。键 ⊆ core_chars ∪ shared_chars(替班者
    并入成员名单承载,建库期 ``__post_init__`` 校验);``key_equips`` 为本字段的
    投影读口(委托 :func:`derive_key_equips`,恒等由构造保证——无独立数据字段);
    终局条目非空由库级建库校验钉住(防新条目开空账)。"""

    # ===== 知识卡字段:选线/升级的共用知识地基 =====
    # 这组字段是玩法知识(终局阵容的客观攻略数据,换策略不变其值),非策略层立场数据。
    need_star: dict[str, int] = field(default_factory=dict)
    """每角色必要星级(锁定后星级目标单一源;12 号篇 §1.4;停留门/
    刷新判据消费)。键 = 角色规范名(线终局成员:核心输出位 + core_chars +
    攻略明文星级成员),值 = 必要星级;定义 3★ 就追到底无降档、定义 2★ 即完成
    (12 号篇 §1.4)。**值 = 1 的条目是活数据不是死行**:``unfinished_star_targets``
    的「未持有 → 0 < 1 → 入未完成目标集」分支使 1★ 行承载「首张即目标」语义
    (停留刷牌目标驱动);勿按「消费端缺省 1 等价」误判清理(comp-data-row-cleanup
    迭代曾误判撤销,窄子集测试 stay_target 断言拦截——先例见该迭代 attack.md)。
    定值规则:核心输出位按线攻略明文,无明文线按星级饥饿两档表定为
    (final_comps README A4:高饥渴线 Final 3★ 占 80-94% 标 3★/低饥渴线 ≤2★ 过半
    标 2★);辅助 1★(A4 辅助普适档——D 牌预算全落核心,辅助升星只吃自然来牌);
    攻略明文更高者以明文为准。(旧双源 level_plan.star_goals「对拍基准」已随
    level_plan 退役删除——对拍测试从未存在,消费单一源 = 本字段。)"""
    def __post_init__(self) -> None:
        # 建库校验:core 与 shared 不得重复登记同一角色(成员身份由 core 列单列承载)
        _echo = set(self.core_chars) & set(self.shared_chars)
        if _echo:
            raise ValueError(
                f'{self.name}: shared_chars 与 core_chars 交集非空 '
                f'{sorted(_echo)}(双列回声;终局成员身份由 core 列承载,'
                'shared 只登记第二档终局成员)')
        # 建库期校验:站位值须在合法值域,解析统一走 parse_char_position
        for _who, _pos in self.char_positions.items():
            if _pos not in _VALID_CHAR_POSITIONS:
                raise ValueError(
                    f'{self.name}: char_positions[{_who!r}] = {_pos!r} '
                    '不在合法值域(front/back/front@0-3/back@4-9)')
        # faction_reqs 结构建库期校验,非法数据 import 即炸
        # (羁绊名白名单校验已随 v4.7 换赛季退役:数据羁绊键为 V4.4 口径,保留会 import 期整表炸)
        seen_bonds: dict[str, int] = {}
        prios = sorted(self.faction_reqs)
        # ④ 档号非负、不跳档(连续 0..max;档 0 缺席 = 全空 dict)
        if prios and (prios[0] != 0
                      or prios != list(range(prios[-1] + 1))):
            raise ValueError(
                f'{self.name}: faction_reqs 档号须非负且连续 0..max,'
                f'实得 {prios}')
        for prio in prios:
            layer = self.faction_reqs[prio]
            for bond, need in layer.items():
                # ② 同一羁绊不得跨档
                if bond in seen_bonds:
                    raise ValueError(
                        f'{self.name}: 羁绊 {bond!r} 同时出现在档 '
                        f'{seen_bonds[bond]} 与 {prio}(禁跨档)')
                seen_bonds[bond] = prio
                # ⑤ 值恒为正整数(几人激活算达标;区间形态不合法)
                if not isinstance(need, int) or isinstance(need, bool) \
                        or need <= 0:
                    raise ValueError(
                        f'{self.name}: faction_reqs[{prio}][{bond!r}] '
                        f'= {need!r} 须为正整数(几人激活算达标)')
        # 建库期校验:equip_assign 键须 ⊆ core ∪ shared(替班者并入成员名单承载)
        for _who in self.equip_assign:
            if _who not in self.core_chars and _who not in self.shared_chars:
                raise ValueError(
                    f'{self.name}: equip_assign 键 {_who!r} ∉ '
                    'core_chars ∪ shared_chars(替班者须并入成员名单承载)')
        # 建库校验:flex 与档 ≥1 键互斥(有档位目标进 faction_reqs,无档位目标才进 flex)
        _flex_echo = set(self.flex_factions) & set(self.bonus_faction_reqs)
        if _flex_echo:
            raise ValueError(
                f'{self.name}: flex_factions 与档 ≥1 键重叠 '
                f'{sorted(_flex_echo)}(次要羁绊登记单一状态容器:'
                '有档位目标进 faction_reqs 档 ≥1,无档位目标才进 flex)')

    @property
    def core_faction_reqs(self) -> dict[str, int]:
        """档 0:核心羁绊层(成型判据层)。"""
        return self.faction_reqs.get(0, {})

    @property
    def bonus_faction_reqs(self) -> dict[str, int]:
        """档 ≥1 合并:加分层(部署次层/采购面)。档号升序合并——同一羁绊
        不跨档(建库校验②),故合并顺序不产生覆盖歧义,仅为确定的遍历序。"""
        out: dict[str, int] = {}
        for p in sorted(self.faction_reqs):
            if p:
                out.update(self.faction_reqs[p])
        return out

    @property
    def factions(self) -> list[str]:
        """核心羁绊键集(档 0 派生;单一源 = faction_reqs 档 0)。
        成型判定/集合消费语义;序 = 档 0 插入序(零序敏感消费,
        消费面全是集合语义)。"""
        return list(self.core_faction_reqs.keys())

    @property
    def all_factions(self) -> set[str]:
        """阵容轮廓:核心 ∪ 副档 ∪ 弹性羁绊全集(亲和/过滤/板面判定用;成型判定仍只看档 0)。"""
        return (set(self.factions) | set(self.bonus_faction_reqs)
                | set(self.flex_factions))

    @property
    def members(self) -> tuple[str, ...]:
        """终局成员集 = core ∪ shared 两名单,注册表声明序去重(core 位在前);集合消费写 set(comp.members)。
        序 = 注册表声明序(首位 = 定义件,截断/排序 tie-break 消费)。"""
        return tuple(dict.fromkeys(tuple(self.core_chars)
                                   + tuple(self.shared_chars)))


#: char_positions 合法值域(排级两值 + 槽位级;@n = board_index 全局坐标)
_VALID_CHAR_POSITIONS: frozenset[str] = frozenset({'front', 'back'}) | {
    f'front@{i}' for i in range(4)} | {f'back@{i}' for i in range(4, 10)}


def parse_char_position(value: str) -> tuple[str, int | None]:
    """char_positions 值解析 → (排, 排内槽号或 None):'front'/'back' = 排级(None = 落位自适应选槽);
    'front@0'-'front@3'/'back@4'-'back@9' = 槽位级,返回排内 1 基槽号(@n → n-3);
    语义 = 落位优先占该槽,被占/超容 → 该排自适应回退(软约束)。"""
    if value in ('front', 'back'):
        return value, None
    if '@' in value:
        row, _, num = value.partition('@')
        if row in ('front', 'back') and num.isdigit():
            slot = int(num)
            if row == 'front' and 0 <= slot <= 3:
                return row, slot + 1
            if row == 'back' and 4 <= slot <= 9:
                return row, slot - 3
    raise ValueError(f'char_positions 非法值: {value!r}'
                     '(合法: front/back/front@0-3/back@4-9)')


def derive_key_equips(comp: Comp) -> list[str]:
    """关键装备清单 = equip_assign 投影(汇总 + 去到人)。
    展开规则:按 equip_assign 字典序逐人逐件——fixed 条目原样,pool 条目贡献全部候选(候选池内每件都是关键件),展开顺序 = choices 优先序;
    equip_assign 为空(过渡组合条目/手构桩)→ 空表。
    """
    out: list[str] = []
    for _person, items in comp.equip_assign.items():
        for it in items:
            if isinstance(it, EquipChoice):
                out.extend(it.choices)
            else:
                out.append(it)
    return out


def _validate_comp_equip_assign(library: list[Comp]) -> None:
    """终局条目建库校验:逐条目 equip_assign 非空,非法 raise ValueError。
    key_equips 是纯投影,equip_assign 空 = 无到人真源,import 期即炸(防新条目开空账)。
    过渡组合条目(TRANSITION_LIBRARY)不在本库,空配方合法。
    """
    for comp in library:
        if not comp.equip_assign:
            raise ValueError(
                f'{comp.name}: equip_assign 为空(终局条目必须登记装备到人配方)')


def derive_member_priority(comp: Comp) -> dict[str, int]:
    """成员优先级两档派生:core = 0,其余终局成员 = 1;序数小 = 优先级高。
    消费规格 = skill strategy/32_unified_sell_priority.md,装配读口 = member_rank_of。"""
    rank: dict[str, int] = dict.fromkeys(comp.core_chars, 0)
    for n in comp.shared_chars:
        rank.setdefault(n, 1)
    return rank


def member_rank_of(comp: Comp) -> dict[str, int]:
    """成员优先级序数表读口:两档派生(core 0/其余 1)由 derive_member_priority 现算。
    消费端 = mandate_v1/criteria/priority.py 装配。
    """
    return derive_member_priority(comp)


# 库藏生锈词缀的词条识别名(w607_affix_consumption 消费钩子用):
# 词缀效果 = 备战席每 1 件未穿装备,敌方造成伤害 +3%、受到伤害 -4%,最多计 10 件
# (数据源:docs/game/currency_war/data/competitors.md:45 游戏内实采)。
RUST_AFFIX_NAME: str = '库藏生锈'


# ===== COMP_LIBRARY:起步 roster(V4.4 估值,待实玩校准)=====
# faction_reqs 档 0 用羁绊注册表 tier 设「成型」里程碑;数值待实玩精确。

# 家族键(9 个):plaza 统计分组的命名空间,cw_plugins 过半统计与 cw_system_cards
# 意向映射共用此键空间(绯英/银狼同归欢愉族属统计分组口径)。
V2_FAMILIES: tuple[str, ...] = (
    "万敌燃血", "希儿量子", "DOT卡芙卡", "姬子列车", "黄泉减益",
    "欢愉族", "圣杯双C", "大黑塔群攻", "白厄反甲",
)

COMP_LIBRARY: list[Comp] = [
    # ===== S 级(V4.4 合集 76807134)=====
    # 姬子列车 A/B 两套共享 core_chars/档 0/need_star/站位,仅 equip_assign/档 1 分岔:
    # 同一引擎两种结算方向(A=受击反伤,B=助战技直伤,切换件不改引擎;final_jizi 装备原理)。
    Comp(
        # 打法知识出处:docs/game/currency_war/research/final_comps/final_jizi_train.md(无同步义务)
        name="列车同行·反震", core_chars=["姬子·启行", "三月七", "花火", "瓦尔特"],
        faction_reqs={0: {"列车同行": 4}, 1: {"护盾": 2}},   # 档1 加分层 = A 流护盾2(50% 盾循环必然)
        # bot 默认首选(A850 挂机流 76824096:全程自动/不凹开局/适应负面环境);
        # 领航员绑三月七 = 全队 500% 反伤、受击结算(plaza 784 篇 carry 断层级第一);
        # 「护盾」不在 flex 列:A 流副档在 faction_reqs 档 1 承载。
        flex_factions=["减益", "战技点", "量子同频", "盛会之星", "能量", "星间旅人"],
        # A 流铁三角:三月七=自适应外骨骼+速度鞋(盾循环),姬子=以牙还牙甲×2-3 取 ×2(×3 完全体留实装校准);
        # 反重力皮靴是 A/B 通用的速度件,不进 key_equips 分化面;
        # 坑:反震吃「受击」,吸仇恨件互斥——攻略明言「不要杰帕德,分受击概率」。
        char_positions={"三月七": "back@5"},  # 站位:三月七后排中段@5(攻略 @4-6 取中值;星3「低血+相邻目标也获得护盾」→中段=相邻覆盖最大化;final_jizi_train)
        # 双列回声清理:三月七/花火/瓦尔特 core 列已登记;members 读口去重(core 位在前),全消费面输出不变
        shared_chars=[],
        # ===== 姬子列车家族·A 反震 =====   # ②类信号:四人 100% 固定(A/B 共用)
        equip_assign={"姬子·启行": ["以牙还牙甲", "以牙还牙甲"], "三月七": ["自适应外骨骼"]},
        # ===== 知识卡字段(A/B 共享;数据源=final_comps/final_jizi_train.md)=====
        need_star={
            # 姬子 3★=攻略节奏「停留 7 级猛 D 三星姬子」;三月七/花火 2★=攻略口径;瓦尔特辅助普适档 1★。
            '姬子·启行': 3, '三月七': 2, '花火': 2, '瓦尔特': 1,
        },
        # 主羁绊=列车同行,成型档 4 → synergy 4
    ),
    Comp(
        name="列车同行·直伤", core_chars=["姬子·启行", "三月七", "花火", "瓦尔特"],
        faction_reqs={0: {"列车同行": 4}, 1: {"减益": 2}},   # 档1 加分层 = B 流减益2(58%)
        # B 流 = 输出姬子(~25%):装备公式 火力风暴潮×2+高周波电锯,助战技直伤结算;
        # 「减益」不在 flex 列:B 流副档在 faction_reqs 档 1 承载。
        flex_factions=["护盾", "战技点", "量子同频", "盛会之星", "能量", "星间旅人"],
        # 装备公式出处:final_jizi B 节「火力风暴潮×2+高周波电锯」;三月七外骨骼归 A 铁三角,不随 B。
        char_positions={"三月七": "back@5"},   # 站位:三月七后排中段(同 A;领航员载体共享)
        # 双列回声清理:三月七/花火/瓦尔特 core 列已登记;members 读口去重(core 位在前),全消费面输出不变
        shared_chars=[],
        # ===== 姬子列车家族·B 直伤 =====
        equip_assign={"姬子·启行": ["火力风暴潮", "火力风暴潮", "高周波电锯"],
                      "花火": ["蓄能帆"]},
        # 到人出处(final_jizi B 节+构造机理):蓄能帆 = 能量引擎,喂星期日/姬子终结技循环;
        # 冷笑话等变体件原文无到人归属,不入册。
        # ===== 知识卡字段(数据源 = final_comps/final_jizi_train.md)=====
        need_star={
            '姬子·启行': 3, '三月七': 2, '花火': 2, '瓦尔特': 1,
        },
    ),
    Comp(
        name="命运圣杯红A", core_chars=["Archer", "远坂凛"],
        faction_reqs={0: {"命运圣杯": 3}},
        # S 级(V4.4 评级 76807134);攻略(76924524):高倍率九五核心+远坂凛+圣杯 → +150%攻击+战技点;
        # 坑:core_chars 必须用图鉴规范名 "Archer" 不是"红A"(OCR/char_id 匹配走 svc.characters);
        # plaza 62 篇:3星率 0.18(5 费 carry 常驻 2 星),速升 9 级节奏。
        flex_factions=["战技点", "量子同频", "列车同行", "能量", "治疗", "盛会之星"],
        # 双列回声清理:远坂凛 core 列已登记;members 读口去重(core 位在前),全消费面输出不变
        shared_chars=["瓦尔特", "Saber"],   # Saber = 替班者转成员(「Archer 不来 Saber 一直 C,不卖转副C」,替班叙事见 final_grail_dual)
        # ===== 圣杯双C家族 A Archer 战技点线(燃料线官方接力结构)=====   # ②类信号:2 档开任务=燃料线入口
        equip_assign={"Archer": ["火力风暴潮", "高周波电锯", "动能激发剑"],
                      "远坂凛": ["火力风暴潮", "动能激发剑"],
                      "Saber": ["碎星斩舰刀"]},   # Saber 键经 substitute_plan 容纳(替班者)
        # 到人出处 = final_grail_dual 装备节(序=频次);动能激发剑 = 战技点燃料件
        # (回合开始+消耗各回 1 战技点);远坂凛三件全做好才能切阵容(攻略)。
        # ===== 知识卡字段(数据源 = final_comps/final_grail_dual.md)=====
        need_star={
            # Archer 2★=出手门槛(「红A必须得有二星」);远坂凛 1★=「1星即够」(攻略口径)。
            'Archer': 2, '远坂凛': 1,
        },
    ),
    # ===== A 级(版本强势,V4.4 合集 76807134)=====
    Comp(
        name="千冶减益", core_chars=["千冶·刃", "瓦尔特", "卡芙卡", "缇宝", "符玄"],
        faction_reqs={0: {"减益": 4, "星核猎手": 2}},
        # plaza 千冶·刃簇 n=29:2 费 carry、6 级停搜牌节奏,与黄泉减益(3 费/7 级)错位;
        # 千冶·刃 carry 吃鞋(皮靴 30 断层第一);减益 4 档乘区为战力主体;
        # 辅助群常驻:瓦尔特 24/29、卡芙卡 16、缇宝 15、符玄 14。
        shared_chars=["黄泉", "花火", "不死途", "开拓者·记忆", "椒丘"],
        flex_factions=["燃血", "量子同频", "列车同行", "治疗", "持续伤害"],
        equip_assign={"千冶·刃": ["反重力皮靴"]},
        # 到人出处 = 本条 plaza 校准注(n=29);其余装备(风暴潮/螺旋桨等)只有簇级统计、
        # 无到人归属,不入册。数据源:plaza 校准注(长尾线无 final_comps 专篇)。
        need_star={
            # 千冶·刃 3★=A4 高饥渴线 94%(饥饿表榜首);其余辅助普适档 1★(A4)
            '千冶·刃': 3, '瓦尔特': 1, '卡芙卡': 1, '缇宝': 1, '符玄': 1,
        },
    ),
    Comp(
        # 主羁绊依据 final_feiying_joy 类结构:欢愉 4-7 + 星间旅人(25/25 双 100%),
        # 星间旅人下限 2 档(绯英本人在 core 即可达成);能量降为挂件进 flex。
        name="绯英欢愉", core_chars=["绯英", "瓦尔特", "爻光", "开拓者·欢愉", "符玄"],
        faction_reqs={0: {"欢愉": 4, "星间旅人": 2}},
        # 欢愉下限 4 = 教义「欢愉 4-6 档(≤4 档即主流)」;绯英 A 级,大招永久 +2% 伤害(无限成长);
        # 节奏:前期狼尊开 3 欢愉过渡 → 上 8 踢狼尊换主角 → 上 9 找杨叔大成;爻光穿鞋频召阿哈叠层。
        shared_chars=["火花"],   # 交叉核对注:常驻是火花(16/25,4费)非花火;爻光 25/25 常驻(core 列已登记)
        char_positions={"爻光": "back", "绯英": "front@0"},  # 站位:爻光必后台(后台跑条给绯英多开大,总伤更高;前台倍率<20%残血版);绯英前排@0(攻略 Final 标准式,25 帖归纳)
        # ===== 欢愉族家族·绯英档(资源基准 6 级,无信号时的默认落点)=====
        # 欢愉上限 5 = 4-5 主流带(final_feiying「不到 7 也成型」,7 特权化属银狼档语义)。
        equip_assign={"绯英": ["火力风暴潮", "火力风暴潮", "永动机"],
                      "爻光": ["反重力皮靴", "反重力皮靴"]},
        # 到人出处 = final_feiying_joy 装备公式:绯英 = 火力风暴潮×2+永动机(「只要保证绯英
        # 有两个火力风暴潮,输出不会低」);爻光 = 反重力皮靴×2-3 取下界 ×2(靴 = 阿哈时刻触发)。
        flex_factions=["能量", "仙舟", "治疗", "量子同频", "战技点"],   # 能量降挂件(final_feiying 挂件层),
        # ===== 知识卡字段(数据源=final_comps/final_feiying_joy.md)=====
        need_star={
            # 绯英 3★=节奏基准「6 级 D 三星绯英+爻光」(19/25 帖,冲突以攻略重述为准);
            # 爻光 2★=姊妹线明文(「开局追爻光 2 星」);其余辅助普适档 1★。
            '绯英': 3, '爻光': 2, '瓦尔特': 1, '开拓者·欢愉': 1, '符玄': 1,
        },
    ),
    Comp(
        name="希儿量子", # core(依据=final_seele_quantum.md「构造机理」)
        # 依据 final_seele_quantum 构造机理(n=67):引擎核心组 = 希儿/花火/符玄/缇宝/刻律德菈
        core_chars=["希儿", "花火", "符玄", "缇宝", "刻律德菈"],
        faction_reqs={
            # 档 0 = 终局完全体:量子同频 4(易伤乘区)× 贝洛伯格 4(造物引擎拉条——伤害最多的贝成员
            # 立即行动 → 希儿拉条正循环),两层乘法即唯一主流终局形态;
            # 贝取 4 =「2 贝起步,至少 2 尽量追 4」的终局值(n=67 构造机理)。
            0: {"量子同频": 4, "贝洛伯格": 4},
            # 档 1 = Final 标准式的加分层:战技点 2/治疗 2(实证 53/67 与 36/67),不到档 0 的成型强度。
            1: {"战技点": 2, "治疗": 2},
        },
        # 希儿 A 级,前期无装也能换怪/胜 → 强烈推荐希儿过渡;坑:战场进化手册不是本套件(归大黑塔条目);
        # boss 克制登记在 cw_affinity_table.BOSS_AFFINITY;量子熄火局是本套主输出瘫痪级 counter;
        # 知更鸟/瓦尔特 = 补位件留 shared;插件层五人(千冶·刃/布洛妮娅/杰帕德/娜塔莎/佩拉)不入 core/shared。
        shared_chars=["知更鸟", "布洛妮娅", "瓦尔特"],
        # ===== 希儿量子家族(五线最收敛,无流派)=====
        equip_assign={"希儿": ["火力风暴潮", "高周波电锯", "火力风暴潮·特权"]},
        # 希儿 = 火力风暴潮×2(其中 1 件特权版)+高周波电锯,几乎唯一公式(final_seele_quantum);
        # 特权件只登记 1 件:特权件获取面窄,多登记会让囤货/合成面追不可得件;
        # 弹性挂件(盛会之星/列车同行)免 board_alignment 罚即可,不进加分层。
        flex_factions=["盛会之星", "列车同行"],
        # ===== 知识卡字段(数据源=final_comps/final_seele_quantum.md)=====
        need_star={
            # 希儿 3★=「终局几乎必追三星」(3 星 62/67);其余辅助普适档 1★。
            '希儿': 3, '花火': 1, '符玄': 1, '缇宝': 1, '刻律德菈': 1,
        },
    ),
    Comp(
        name="黄泉减益", core_chars=["黄泉", "不死途", "乱破", "千冶·刃", "瓦尔特"],
        faction_reqs={0: {"减益": 4, "巡海游侠": 4}, 1: {"击破": 2}},   # 档0 键序:减益为主羁绊(原 bond_signal 语义,同值键序对齐);档1 加分层 = 击破 58% 升格候选
        # 巡海游侠档 4 = 教义单点档(后排星级 1/3/6/12 倍放大);黄泉 A 级;
        # core 用「千冶·刃」非本体刃(V4.4 实战常驻,plaza 50 篇校准)。
        flex_factions=["治疗", "追击", "量子同频"],   # (「击破」随 flex∩bonus 互斥清理移除——副档在档 1 承载)
        # 攻略:单体 boss 黄泉输出乏力;攻略无黄泉×具体公司名 boss 记载,故未登记 boss 行(版本重跑再补)。
        shared_chars=["刃", "符玄", "卡芙卡"],   # 成型羁绊队:巡海4+减益4 档乘区;卡芙卡 = 替班者转成员(黄泉缺席时顶 C,不卖转副C;DOT 队核心亦常驻此线)
        # ===== 黄泉减益家族(无流派;第四件=装备池)=====   # ②类信号:4-6 档主体,到前 DOT 班底共享牌桌
        equip_assign={"黄泉": ["高周波电锯", EquipChoice("pool", ("永动机", "光速螺旋桨", "火力风暴潮"))],
                      "不死途": ["反重力皮靴", "反重力皮靴", "反重力皮靴"]},
        # 黄泉 = 高周波电锯(69% 近必选);第四件 = 池(取频次前三,平缓分散,见 EquipChoice);
        # 不死途 = 反重力皮靴×3(攻略引文明确三双鞋,不取统计下界)——高速不死途 = 黄泉充能泵;
        # 数据源:final_comps/final_huangquan_debuff.md。
        need_star={
            # 黄泉 3★=「7 级 D 三星黄泉」节奏共识;不死途 3★=「必须要有三星不死途」;乱破 2★=攻略口径。
            '黄泉': 3, '不死途': 3, '乱破': 2, '千冶·刃': 1, '瓦尔特': 1,
        },
    ),
    Comp(
        name="巡海击破", core_chars=["波提欧", "不死途", "乱破", "忘归人", "大丽花", "灵砂", "阮·梅"],
        # 首位波提欧 = 本套 carry(基准 = plaza 波提欧簇);不死途次位(巡海引擎件)。
        faction_reqs={0: {"击破": 6, "巡海游侠": 4}},
        # 击破基准 = 波提欧簇(plaza 784 篇:流萤在场仅 29 篇不当代表;不死途簇主体是减益板);
        # 常驻:忘归人 12/大丽花 11/灵砂 11/乱破 11/阮·梅 10。
        shared_chars=["黄泉", "流萤"],   # 成型羁绊队:击破6 档乘区
        flex_factions=["减益", "盛会之星"],
        equip_assign={"波提欧": ["虫洞掘进钻头", "光速螺旋桨"], "不死途": ["反重力皮靴"]},
        # 到人出处 = plaza 校准注(波提欧簇 n=12);特权螺旋桨等只有簇级统计、无到人归属,不入册。
        # 数据源:plaza 校准注(长尾线无专篇)。
        need_star={
            # 波提欧/不死途 2★(波提欧无攻略明文,按饥饿表低饥渴线定为);其余辅助普适档 1★。
            '波提欧': 2, '不死途': 2, '乱破': 1, '忘归人': 1, '大丽花': 1, '灵砂': 1, '阮·梅': 1,
        },
    ),
    Comp(
        name="龙丹战技点", core_chars=["丹恒·饮月", "远坂凛", "瓦尔特", "花火", "刻律德菈"],
        faction_reqs={0: {"战技点": 4, "列车同行": 4}},
        # 龙丹 A 级:4 战技点+4 列车(周日开),4 列车给 160% 前台强度;
        # 远坂凛宝石叠 99 层 → 拐 198% 爆伤(默认 70%,合计 268%)。
        shared_chars=[],
        flex_factions=["量子同频", "盛会之星"],
        equip_assign={"丹恒·饮月": ["高周波电锯", "高周波电锯", "火力风暴潮"]},
        # 饮月 = 双电锯+风暴潮(构造机理 V4.4:电锯 10/10 首位;V3.8「电锯无用」不采)。
        # 数据源:final_comps/final_longtail_others.md 龙丹节。
        need_star={
            # 饮月 2★=攻略口径「6 级停 roll 追 2 星」(无 3★ 明文不拍 3★);其余辅助普适档 1★。
            '丹恒·饮月': 2, '远坂凛': 1, '瓦尔特': 1, '花火': 1, '刻律德菈': 1,
        },
    ),
    Comp(
        name="双王圣杯", core_chars=["Saber", "吉尔伽美什", "瓦尔特", "符玄", "开拓者·记忆", "藿藿"],
        # 首位 Saber = 能量线主C(攻略明言「Saber主c」);吉尔伽美什次位(锁轴后台)。
        faction_reqs={0: {"命运圣杯": 3, "能量": 5}},
        # 双王 = 闪闪(吉尔伽美什)+Saber:每 8 行动连携+回能,圣杯羁绊给经济+改件加速 3 星;
        # 闪闪 = 反重力皮靴(锁轴速度载体,final_grail_dual 圣杯A);Saber 主c=风暴潮+冷笑话+永动机;
        # 过渡:做 3 圣杯任务,7-8 级找 3 星 Saber 或闪闪 → 上 9 挂杨叔。
        shared_chars=[],   # 成型羁绊队:能量5 硬约束+圣杯任务链=档位乘区
        # 远坂凛不在本套 core_chars(名单 = 双王主体),星级知识(1 星即够)经 need_star 入册。
        # ===== 圣杯双C家族·B Saber 能量线 =====
        equip_assign={"Saber": ["火力风暴潮", "永动机", "冷笑话引擎"], "吉尔伽美什": ["反重力皮靴"]},
        # ↑ 教义:Saber=充能件(永动机/冷笑话引擎/电光履,主C 满能自拉条伪永动)
        flex_factions=["列车同行", "战技点", "治疗", "盛会之星"],
        # ===== 知识卡字段(数据源=final_comps/final_grail_dual.md)=====
        need_star={
            # Saber 3★=「7 级 D 三星 Saber」节奏共识;远坂凛 1★=「1 星即够」攻略口径;其余辅助普适档 1★。
            'Saber': 3, '吉尔伽美什': 1, '瓦尔特': 1, '符玄': 1, '开拓者·记忆': 1,
            '藿藿': 1, '远坂凛': 1,
        },
    ),
    Comp(
        # BV1vVcLzXEN8 转录(V4.0 口径):怕正当防卫;极速制冷不怕(R 时刻解控);
        # 好运令牌给阿雅(装备最顶级),勿给花火/爻光。
        name="火花星间旅人", core_chars=["火花", "花火", "爻光", "开拓者·欢愉", "银狼LV.999"],
        # 火花进首位(V4.4 实战 carry,plaza 火花簇 n=25;BV 单篇为 V4.0 口径),花火保留 core 次位(3★ 质变仍成立);
        # 坑:本套 roster 星间成员只有火花,星间 4 不可构造,星间旅人只能降 flex(欢愉队顺手开出的第二增益源)。
        faction_reqs={0: {"欢愉": 3}},
        shared_chars=["银狼", "符玄", "丹恒·饮月"],
        flex_factions=["星间旅人", "战技点", "列车同行", "量子同频", "星核猎手"],   # 星间=顺手增益源
        equip_assign={"花火": ["火力风暴潮"], "爻光": ["反重力皮靴", "反重力皮靴", "反重力皮靴"]},
        # 到人出处:爻光 = 反重力皮靴×3(装备公式与 BV 转录双源,速度=阿哈触发);
        # 电锯等只有簇级统计、无到人归属,不入册。数据源:BV 转录注+plaza 火花簇校准注。
        need_star={
            # 花火 3★=攻略明文「上 8 大 D 找 2 星花火,3 星质变/有机会追 3 必试」;火花 2★=无攻略明文,按饥饿表低饥渴线定为。
            '火花': 2, '花火': 3, '爻光': 1, '开拓者·欢愉': 1, '银狼LV.999': 1,
        },
        # 银狼LV.999 = 升费链累积型但「不适用有空位就上例外」,按线 synergy 窗
    ),
    Comp(
        # plaza 大族群补缺:大黑塔 carry 38 篇+小黑塔 26 篇;augment 定义型阵容——
        # 35 篇带「黑塔纪元」拿到即玩(定义卡通道 +500,见 kernel/cw_invest_channels),无它则强度降档;
        # 黑塔纪元特型:备战席囤小黑塔,强度 = 小黑塔合计星级(bench 语义特例)。
        name="大黑塔银河学者", core_chars=["大黑塔", "黑塔", "缇宝", "翡翠"],
        faction_reqs={0: {"银河学者": 4, "群攻": 3}},
        # plaza:大黑塔 3星率 0.82(4费);5级搜牌 20/38 篇(小黑塔 1费 5级 D 干);装备 电锯29/永动机20/蓄能帆17/电光履16
        # 记忆主必拿(后台花火防战技点不足);后期可上花火补战技点
        shared_chars=[],   # 成型羁绊队:学者档=星级总量成长乘区
        # ===== 大黑塔群攻家族(档位=连续深度谱,非流派)=====   # ②类信号:星级总量成长
        equip_assign={"大黑塔": ["高周波电锯", "永动机", "电光履", "蓄能帆"],
                      "黑塔": ["战场进化手册", "高周波电锯"]},
        # 装备到人出处=final_daheita_aoe 公式与实证:大黑塔充能三件套(电锯/永动机/电光履/蓄能帆,保证开大效率),小黑塔=电锯+战场进化手册
        # 高周波电锯只取 1(双电锯系攻略要点上端形态,标准式/实证口径 1);战场进化手册=小黑塔星级装备(星级→速度+伤害)
        # 大黑塔实证的风暴潮 26 不在公式行,不入册
        flex_factions=["量子同频", "列车同行", "公司", "减益"],
        # ===== 知识卡字段(数据源=final_comps/final_daheita_aoe.md)=====
        need_star={
            # 大黑塔 3★=3星 39/52+A4 大黑塔 84%;黑塔 3★=小黑塔也追 3星(与其他类辅助 2★ 通则相反),备战席星级=学者档强度源
            # 缇宝/翡翠辅助普适档 1★
            '大黑塔': 3, '黑塔': 3, '缇宝': 1, '翡翠': 1,
        },
    ),
    Comp(
        name="银枝群攻", core_chars=["银枝", "翡翠", "知更鸟"],
        faction_reqs={0: {"群攻": 3}},
        # 评级 B(V4.4 合集 76807134);攻略(77006068):银枝风暴潮+冷笑话,翡翠3群攻+鸟拉条加攻增伤,必须3星银枝,适合对群,对单大降
        # ⚠️ 银枝=星间旅人 2费,非贝洛伯格(24 篇银枝帖贝洛伯格激活 0 次);核心只有群攻,星间旅人/公司/盛会之星是 flex
        # 成型羁绊队:群攻档乘区
        shared_chars=[],
        flex_factions=["星间旅人", "公司", "盛会之星", "列车同行"],
        equip_assign={"银枝": ["火力风暴潮", "冷笑话引擎"]},
        # 到人出处=攻略 77006068「银枝:风暴潮+冷笑话」明文;绝对热量无到人线索,不入册
        # ===== 知识卡字段 =====
        need_star={
            # 银枝 3★=攻略明文「必须3星银枝」;翡翠/知更鸟辅助普适档 1★
            '银枝': 3, '翡翠': 1, '知更鸟': 1,
        },
    ),
    Comp(
        name="反甲白厄", core_chars=["白厄", "三月七", "姬子·启行"],
        faction_reqs={0: {}, 1: {"护盾": 2}},   # 档0 空=非羁绊成型(装备流例外);档1 = B 流护盾 2(多数停此)
        # 白厄无阵营(独立羁绊「救世主」),反甲流靠白厄单核+以牙还牙甲×3 受击反伤,不靠羁绊成型 → 档 0 空
        # form_progress 恒 0 → 轮数兜底不触发(兜底要求 fp>0);装备依赖:反甲链以牙还牙甲×3+掩体生成枪=胜利条件本身
        # boss 克制:史瓦罗=重开级;「红绿灯」=小怪非 boss,走非 boss 强敌段重开级;变宝为废词条降分走 junk_first,两半互补
        shared_chars=[],
        # ===== 白厄反甲家族 =====
        # A 巡海流 ~64% / B 列车护盾流 ~29%,未拆条;档 1 只收 B 流护盾2,巡海 3 属 A 流、现仅在 flex(不数完成度)
        equip_assign={"白厄": ["以牙还牙甲", "以牙还牙甲·特权", "热血沸腾拳"], "三月七": ["胜利之旗", "很硬的甲"]},
        # 装备到人出处=final_baie_reflect 装备体系:白厄 A 套以牙还牙甲×3+热血沸腾拳;三月七取标准式(胜利之旗+很硬的甲)
        # plaza 校准:38 篇白厄 carry 中 33 篇挂在列车同行——纯反甲白厄是小众硬流派,主流是列车护盾流的副 carry 位
        flex_factions=["列车同行", "巡海游侠", "减益"],   # (「护盾」随 flex∩bonus 互斥清理移除——副档在档 1 承载)
        # ===== 知识卡字段(数据源=final_comps/final_baie_reflect.md)=====
        need_star={
            # 白厄 3★=主流追三星(3星 72/78)+A4 92%(2星即可开线,3星是上限);三月七/姬子辅助普适档 1★(姬子明文 1星 30/38 生效)
            '白厄': 3, '三月七': 1, '姬子·启行': 1,
        },
        # 位面段条目:白厄战力随装备合成累积(满编后期常态),前中期上=裸装送战损
    ),
    # ===== B 级(强度一般,V4.4 合集 76807134)=====
    Comp(
        name="狼尊欢愉", core_chars=["银狼LV.999", "爻光", "千冶·刃", "开拓者·欢愉", "火花", "绯英"],
        faction_reqs={0: {"欢愉": 5, "星核猎手": 2}},
        # 评级 B(V4.4 合集 76807134);攻略(76832783):5欢愉最大利用阿哈装备,狼尊双风暴潮+爻光双鞋,强依赖鞋≥6
        # 刃+狼尊行动7次→狼尊释放欢愉技;也作绯英早期过渡
        # core 用千冶·刃非本体刃(狼尊簇 68 篇核对:本体刃仅 2/68,千冶·刃 36/68)
        shared_chars=["花火"],
        # ===== 欢愉族家族·银狼档 =====
        # 资源基准 9 级,与绯英档互含单向(银狼局含绯英 76%);星核 2=笑点泵(银狼每攻 7 次放 40 笑点欢愉技)——已在档 0,档 1 不重复登记
        equip_assign={"银狼LV.999": ["火力风暴潮", "火力风暴潮", "高周波电锯"],
                      "爻光": ["反重力皮靴", "反重力皮靴"]},
        # 装备到人出处=final_yinlang_joy 公式+攻略 76832783:银狼风暴潮×2-3 取下界×2+高周波电锯;爻光皮靴×2(统计口径靴×3 系上端形态)
        # 银狼皮靴行、开拓者行无直读到人出处,不入册
        flex_factions=["星间旅人", "战技点", "列车同行"],
        # 「战技点」由购买/D 驱动而非上场时间,不适用「有空位就上」部署例外,仅作类型区分
        # ===== 知识卡字段 =====
        need_star={
            # 银狼LV.999 2★=A4 低饥渴线 48%(强度轴在升费链 5 费完全体非星级);爻光 2★=「开局追爻光2星」;其余辅助普适档 1★
            '银狼LV.999': 2, '爻光': 2, '千冶·刃': 1, '开拓者·欢愉': 1, '火花': 1, '绯英': 1,
        },
        # synergy 5;银狼LV.999 = cost_escalation 不适用早上例外(字段注)
    ),
    Comp(
        name="昼神阿雅", core_chars=["阿格莱雅", "风堇", "昔涟"],
        faction_reqs={0: {"昼之半神": 4}},
        # 评级 B(V4.4 合集 76807134;V3.8 最轮椅降 B):需反重力皮靴×2+速度投资,plaza 8 篇 carry 皮靴×16 断层第一(「有鞋跟本输不了」)
        # 阿格莱雅 3星率 0.88;昼之半神4 主档为战力底盘,速度件是执行载体非战力源
        shared_chars=["银狼"],
        flex_factions=["能量", "列车同行", "量子同频", "治疗"],
        equip_assign={"阿格莱雅": ["反重力皮靴", "反重力皮靴", "白昼·光速螺旋桨"]},
        # 装备到人出处=final_longtail_others.md 昼神节:阿格莱雅需反重力皮靴×2(1费速度流核心)+白昼·光速螺旋桨(V3.7 成型阵容句)
        # 火力风暴潮无到人出处,不入册
        # ===== 知识卡字段 =====
        need_star={
            # 阿格莱雅 3★=3星率 0.88;昔涟/银狼 3★=攻略明文「除阿格莱雅/昔涟/银狼外不必追任何三星」;风堇辅助普适档 1★
            '阿格莱雅': 3, '风堇': 1, '昔涟': 3, '银狼': 3,
        },
    ),
    Comp(
        # 打法知识:docs/game/currency_war/research/final_comps/README.md 类索引(游戏知识,非字段镜像,无同步义务)
        char_positions={"知更鸟": "front"},   # 站位:知更鸟前台(追击攻略:鸟前台支撑中后期;砂金/灵砂/符玄等生存位也优先前台)
        name="追击飞霄", core_chars=["飞霄", "知更鸟", "那刻夏", "不死途"],
        faction_reqs={0: {"追击": 3}},
        # 评级 B(V4.4 合集 76807134);攻略(76883466):飞霄天赋追击永久+6%增伤,≥3追击=300%倍率,追击转→5追击60%真伤
        # 飞霄双风暴潮+鸟(3追击关键);2星飞霄上9(3星锁血反降);那刻夏=追击族真代表(「没鞋也没追击转别上那刻夏,至少得有其1」)
        shared_chars=["缇宝"],
        flex_factions=["公司", "群攻", "昼之半神"],
        equip_assign={"飞霄": ["火力风暴潮", "火力风暴潮"],
                      "那刻夏": ["追击星徽", "白昼·光速螺旋桨", "反重力皮靴"],
                      "知更鸟": ["电磁弹射器", "电磁弹射器"]},
        # 装备到人出处=攻略 76883466+plaza 追击簇:那刻夏行序即优先级(追击星徽→白昼·光速螺旋桨→反重力皮靴);飞霄风暴潮×2;知更鸟电磁弹射器×2
        # 永动机系套级序句无到人线索,不入册
        # ===== 知识卡字段 =====
        need_star={
            # 飞霄 2★=攻略明文「2星飞霄上9(3星锁血反降)」——3★ 有害线,封顶 2★;知更鸟/那刻夏/不死途辅助普适档 1★
            '飞霄': 2, '知更鸟': 1, '那刻夏': 1, '不死途': 1,
        },
    ),
    Comp(
        name="万敌单C", core_chars=["万敌", "千冶·刃", "长夜月", "刻律德菈", "缇宝"],
        faction_reqs={0: {"夜之半神": 2, "燃血": 4}, 1: {"战技点": 2}},   # 档1 = 战技点 2(90%,第三引擎);风堇=第二记录器(治疗转伤害)
        # 评级 A(V4.4 评 B,plaza 40 篇校准升 A;攻略 77056698):「万敌无脑单挂A850 7人成型」,3星率 0.93 场最高
        # debuff=buff 典型,反伤/AoE/持续伤害利燃血;燃血档下限 4(教义 4-6 档),form_progress 成型判定按燃血 4
        # 档 0=夜2+燃2(榜首帖实跑「7人成型」,「夜神燃血也不要凑」);千冶·刃 40/40 全勤;遐蝶=同族副 carry,挂 shared 备转型

        char_positions={"万敌": "front@0"},   # 站位:万敌永远前排1号位(攻略硬约束,final_wandi_burn「万敌@0 独占前排」;燃血吃受击)
# 掉血削上限克燃血(不可玩);利:忍无可忍/正当防卫/灼热轰炸(debuff=buff)
        shared_chars=["风堇", "遐蝶"],
        # ===== 万敌燃血家族(无流派;装备收敛:风暴潮 95%+热血拳 90%)=====   # ②类信号:夜半 2(96% 必配,主档)
        equip_assign={"万敌": ["火力风暴潮", "热血沸腾拳", "绝对热量", "高周波电锯"]},
        # 装备到人出处=final_wandi_burn 公式(40 篇):绝对热量刚需第一(「没有就别玩」)+风暴潮+热血沸腾拳,电锯=B 套备选输出
        # 登记序=plaza 簇频次非公式优先序(容量紧张时按登记序取件);生命之环(奶瓶)转移时序件不在本表
        # 无替班:万敌 1 费开局即在(56% 局 P1 板上),无空窗;P2 加深档数
        flex_factions=["群攻", "量子同频", "治疗", "命运圣杯", "减益"],   # (「战技点」随 flex∩bonus 互斥清理移除——副档在档 1 承载)
        # 敌方多动/反伤类词条环境满足时,适用「有空位就上」部署例外
        # ===== 知识卡字段 =====
        need_star={
            # 万敌 3★=3星率 0.93 全场最高+A4 90%;千冶·刃 2★=攻略 star_goals 口径;长夜月/刻律德菈/缇宝辅助普适档 1★
            '万敌': 3, '千冶·刃': 2, '长夜月': 1, '刻律德菈': 1, '缇宝': 1,
        },
        # 羁绊有空位就上)→ always_on
    ),
    Comp(
        name="DOT队", core_chars=["卡芙卡", "黑天鹅", "千冶·刃", "海瑟音", "符玄"],
        faction_reqs={0: {"持续伤害": 4, "星核猎手": 2}, 1: {"减益": 2}},   # 档1 = 减益 2(43%);星核 2(57%)已在档 0(星核猎手2)
        # 评级 B(V4.4 合集 76807134);攻略(77026641):卡芙卡3风暴潮(dot不吃幸运),需自己卡芙卡,P1强/P2乏力/P3需转
        # plaza 校准(卡芙卡 11/黑天鹅 11 篇):常驻 千冶·刃11/黑天鹅10/符玄9/瓦尔特8/海瑟音7
        # 慢速:DOT 叠层×引爆磨血胜利条件(final_dot_kafka),持续伤害档一路加深(2→4→6)是成长乘区

        # 双列回声清理:千冶·刃/黑天鹅 core 列已登记;members 读口去重(core 位在前),全消费面输出不变
        shared_chars=["桑博"],
        # ===== DOT卡芙卡家族·A 引爆流(~47%;B 速度/昼半流未建条)=====
        equip_assign={"卡芙卡": ["火力风暴潮", "火力风暴潮"],
                      "海瑟音": ["蓄能帆", "碎星斩舰刀"],
                      "黑天鹅": ["天基轨道炮", "天基轨道炮", "反重力皮靴"]},
        # 装备到人出处=final_dot_kafka 公式(20 篇):卡芙卡风暴潮×2-3 取下界×2(攻略「风暴潮至少两把」);海瑟音蓄能帆+碎星斩舰刀;黑天鹅轨道炮×2+皮靴
        # 机制:卡芙卡星3 携带装备直接提高引爆倍率(全游戏唯一);全队铺皮靴,速度→行动次数→触发引爆
        flex_factions=["量子同频", "盛会之星", "昼之半神"],   # (「减益」随 flex∩bonus 互斥清理移除——副档在档 1 承载)
        # ===== 知识卡字段(数据源=final_comps/final_dot_kafka.md)=====
        need_star={
            # 卡芙卡 2★=A4 低饥渴线 DOT 52%(「2星上9」降级路径常在);黑天鹅/千冶·刃/海瑟音/符玄辅助普适档 1★
            '卡芙卡': 2, '黑天鹅': 1, '千冶·刃': 1, '海瑟音': 1, '符玄': 1,
        },
        # DOT 件无「囤而不上」阶段(P1 即终局形态)→ 全员 always_on
    ),
    Comp(
        # 景元仙舟族(plaza 景元 carry 16+彦卿 14 篇);augment 强联动:飞光·映月/传剑(定义卡通道 +500),拿到飞光=1费特殊景元+镜流强化
        # 升星次序:「先 3星景元,否则镜流 3星后景元变 5费难刷」
        name="景元仙舟", core_chars=["景元", "镜流", "彦卿", "符玄"],
        faction_reqs={0: {"仙舟": 5}},
        # plaza:景元 3星率 0.69(5费);7级搜牌 7/16;装备 电锯13/风暴潮12/皮靴6;常驻 符玄13/爻光11/藿藿11
        # 神君=仙舟召唤物计数(12041/12042 变体 id 只计羁绊);仙舟5 召唤计数档乘区
        shared_chars=["忘归人", "藿藿"],
        flex_factions=["治疗", "减益", "量子同频", "列车同行", "燃血", "狼狩"],
        equip_assign={"景元": ["火力风暴潮", "高周波电锯"], "镜流": ["反重力皮靴"]},
        # 装备到人出处=final_longtail_others.md 景元节(n=24):景元 电锯19>皮靴12;镜流 皮靴 7(速度→神君叠段频率)
        # 电光履系簇级聚合、无到人线索,不入册
        # ===== 知识卡字段 =====
        need_star={
            # 景元/镜流 3★=「必须先 3星景元,再追镜流 3星」(升星次序经济);镜流全 12 帖皆 3★;彦卿/符玄辅助普适档 1★
            '景元': 3, '镜流': 3, '彦卿': 1, '符玄': 1,
        },
    ),
    Comp(
        # env 定义型(plaza 33.3k use 帖):开局必须刷专家邀请环境(特邀专家:桑博),无此 env 强度降档(退化为 DOT队)
        # 桑博本体贝洛伯格阵营(DoT 输出位)
        # 节奏:1-6 搜桑博2星 → 2-3 前 3星桑博(装备越早越好)→ 存钱升8 搜海瑟音 → 瓦尔特必上
        name="专家桑博DOT", core_chars=["桑博", "卡芙卡", "千冶·刃"],
        faction_reqs={0: {"持续伤害": 4, "贝洛伯格": 2}},
        # 慢速:DOT 磨血(桑博 DoT 越早越好,同 final_dot_kafka 磨血胜利条件)。
        # 成型羁绊队:持续伤害档乘区。

        # 双列回声清理:卡芙卡/千冶·刃 core 列已登记;members 读口去重(core 位在前),全消费面输出不变
        shared_chars=["海瑟音"],
        # ===== DOT卡芙卡家族·桑博专家变体(策略入口变体,不独立成套)=====
        equip_assign={"桑博": ["反重力皮靴", "反重力皮靴", "物质分解液"]},
        # 装备到人出处=final_dot_kafka 桑博公式行「靴×2+物质分解液(速度引爆)」(n=54 实证互证)
        # 速度引爆机制=桑博星3「风化满层后额外触发风化」,速度→行动次数→触发频率;桑博星3 无「装备提高引爆倍率」缩放(那在卡芙卡星3)
        # 卡芙卡行无到人出处,不入册
        flex_factions=["星核猎手", "减益", "昼之半神"],
        # ===== 知识卡字段(数据源=final_comps/final_dot_kafka.md 桑博专家版节)=====
        need_star={
            # 桑博 3★=「1-6 搜桑博2星 → 2-3 前 3星桑博」(攻略明文);卡芙卡/千冶·刃辅助普适档 1★
            '桑博': 3, '卡芙卡': 1, '千冶·刃': 1,
        },
        # 同体」→ 全员 always_on
    ),
]

# 建库校验:终局条目装备到人配方非空(import 期防线);键域校验在 Comp.__post_init__ 逐实例
_validate_comp_equip_assign(COMP_LIBRARY)


# ===== TRANSITION_LIBRARY(P1 过渡组合条目库)=====
# 锁定域=组合条目:过渡阵容=两个过渡羁绊构造块的完整组合(C(3,2)=3 条),单羁绊块不是阵容、不进库、永不锁定
# 组合条目 fp ≥ 1.0(两羁绊凑齐∧点名件全在板)才锁定;旧条目名历史数据经 transition_entry_of 返 None 自然兼容,勿加兼容层


@dataclass(frozen=True)
class TransitionBond:
    """过渡羁绊构造块:组合条目的生成原料;不是阵容、不进 TRANSITION_LIBRARY、不可锁定。"""
    name: str                        # 块短名(组合条目名与 parts 索引的组成部分)
    bond: str                        # 羁绊规范名(组合条目 faction_reqs 档 0 键)
    tier: int                        # 达标人数阈值(体系判据档 = 羁绊注册表[...].tiers[0] 口径)
    named: tuple[str, ...]           # 点名件(空 = 羁绊型:不限定人)
    need_star: tuple[tuple[str, int], ...]   # 点名件星级目标(键 ⊆ named;frozen 结构用 tuple 对)
    hybrid: bool                     # 羁绊半边是否计入持有分(点名型 False / 羁绊型与混合型 True)


#: 三块数值表(知识源 = game/research/transition_combos.md,依据逐块就地标注)。
#: tier 口径 = 羁绊注册表 tiers[0];点名件 1-3 费,位面 1 可刷
TRANSITION_BONDS: tuple[TransitionBond, ...] = (
    TransitionBond(
        # 点名型:「仙舟3=三人组的同义词,95% 帖含全三人组」,凑数仙舟件非证据;名单与星级复制自体系卡 xianzhou3 行
        name='仙舟3', bond='仙舟', tier=3,
        named=('爻光', '藿藿', '丹恒·饮月'),
        need_star=(('爻光', 2), ('藿藿', 2), ('丹恒·饮月', 2)),
        hybrid=False,
    ),
    TransitionBond(
        # 羁绊型:无引擎、凑出就能用,DOT 不限定人
        name='DOT2', bond='持续伤害', tier=2,
        named=(), need_star=(), hybrid=True,
    ),
    TransitionBond(
        # 点名型:「线定义件引导(姬子·启行在场才值得朝列车走)」;
        # 任意列车成员非证据
        name='列车2', bond='列车同行', tier=2,
        named=('姬子·启行', '三月七'), need_star=(), hybrid=False,
    ),
)

#: 组合条目名 → 两块名;由 _build_transition_combos 建库期填入
TRANSITION_COMBO_PARTS: dict[str, tuple[str, str]] = {}


def _build_transition_combos() -> list[Comp]:
    """建库期组合条目生成器:TRANSITION_BONDS 两两组合 → C(n,2) 条 Comp。
    合并规则:core = 两块点名件保序去重;档 0 = 两块键 AND;need_star = 两块星级目标合批;其余 Comp 字段缺省空。
    过渡条目只填档 0(低门槛快锁);档位推进由部署/买牌机器状态驱动,不预枚举。
    """
    out: list[Comp] = []
    for a, b in itertools.combinations(TRANSITION_BONDS, 2):
        core = list(dict.fromkeys((*a.named, *b.named)))
        name = f'{a.name}+{b.name}'
        TRANSITION_COMBO_PARTS[name] = (a.name, b.name)
        out.append(Comp(
            name=name,
            core_chars=core,
            faction_reqs={0: {a.bond: a.tier, b.bond: b.tier}},
            need_star={n: s for blk in (a, b) for n, s in blk.need_star},
        ))
    return out


def _validate_transition_combos(bonds: tuple[TransitionBond, ...],
                                parts: dict[str, tuple[str, str]],
                                library: list[Comp],
                                *, enforce_piece_cost_gate: bool = True) -> None:
    """建库校验五条,非法 raise ValueError;模块级对真值调用一次 = import 期防线。
    ①库长 = C(len(bonds),2) 且 parts 键集 = 条目名集;②各块 bond 互斥;③named ∪ need_star 键 ∈ 现役角色注册表;
    ④need_star 键 ⊆ named;⑤点名件费段位面 1 可刷(cost ≤ 3,enforce_piece_cost_gate=False 时本面跳过)。
    """
    if len(library) != len(bonds) * (len(bonds) - 1) // 2:
        raise ValueError(
            f'过渡组合库长 {len(library)} != C({len(bonds)},2) = '
            f'{len(bonds) * (len(bonds) - 1) // 2}')
    if set(parts) != {e.name for e in library}:
        raise ValueError('TRANSITION_COMBO_PARTS 键集 != 条目名集')
    if len({b.bond for b in bonds}) != len(bonds):
        raise ValueError('块间 bond 键冲突(组合档 0 两键同名将互相覆盖)')
    for b in bonds:
        star_keys = {n for n, _s in b.need_star}
        if not star_keys <= set(b.named):
            raise ValueError(f'{b.name}: need_star 键 ⊄ named')
        for n in (*b.named, *star_keys):
            if n not in _CW.character_roster:
                raise ValueError(f'{b.name}: 点名件 {n} 不在角色注册表')
        if not enforce_piece_cost_gate:
            continue
        for n in b.named:
            _ch = _CW.get_char(n)
            if _ch.cost > 3:
                raise ValueError(
                    f'{b.name}: 点名件 {n} 费段 {_ch.cost} > 3,'
                    f'位面 1 商店不可刷')


TRANSITION_LIBRARY: list[Comp] = _build_transition_combos()   # 恒 C(3,2)=3 条
# 中间态放行费段闸:v4.7 换赛季费用重排使点名件费段不再满足位面 1 可刷(藿藿 4 费/丹恒·饮月 5 费),库归策略适配批重审;其余校验照常
_validate_transition_combos(TRANSITION_BONDS, TRANSITION_COMBO_PARTS,
                            TRANSITION_LIBRARY,
                            enforce_piece_cost_gate=False)


def transition_bond_of(name: str) -> TransitionBond | None:
    """块名 → ``TRANSITION_BONDS`` 构造块;未知名返 None(combo 展开的块解析口)。"""
    for b in TRANSITION_BONDS:
        if b.name == name:
            return b
    return None


def bond_score_members(block: TransitionBond) -> set[str]:
    """块的计分成员域:named ∪ (羁绊全体注册成员,若 hybrid 或无名件)。
    点名型(named 非空且非 hybrid)羁绊半边不计;羁绊型(named 空)与混合型羁绊半边计入。
    成员口径 = bond_members 的阵营 ∪ 流派全集。
    """
    out: set[str] = set(block.named)
    if block.hybrid or not block.named:
        out |= bond_members(block.bond)
    return out


# ===== CARRY 基准派生 =====


def carry_anchor(comp: Comp) -> str:
    """线 CARRY 单一具名定义件 = core 序顶端(core_chars[0],首位 = 定义件)。"""
    return comp.core_chars[0] if comp.core_chars else ''


def carry_set(comp: Comp) -> set[str]:
    """线 CARRY 档成员全集 = carry_anchor ∪ core_chars 全员,core 至少 1 人 → 恒非空;消费侧禁自拼合流集。"""
    anchor = carry_anchor(comp)
    return ({anchor} if anchor else set()) | set(comp.core_chars)


def named_units(comp: Comp | None) -> tuple[str, ...]:
    """点名件统一表达式(form_progress 折条与部署 L1 named 层共用,禁两处各写半边):
    终局条目 = 单定义件(core[0]);过渡组合条目 = core 全员;None(裸键组)→ 空组。
    过渡判据 = comp.name ∈ TRANSITION_COMBO_PARTS 键集;库外构造(测试桩)恒按终局解释,过渡语义测试须取 TRANSITION_LIBRARY 真条目。"""
    if comp is None:
        return ()
    if comp.name in TRANSITION_COMBO_PARTS:
        return tuple(comp.core_chars)
    return (comp.core_chars[0],) if comp.core_chars else ()


def _validate_anchor_invariants() -> None:
    """定义件体系 import 期防线,非法 raise ValueError;手改库/生成器破坏约定即炸。
    ①COMP_LIBRARY 全线 core_chars 非空;②TRANSITION_COMBO_PARTS 键集 = TRANSITION_LIBRARY 条目名集 ∧ 线名集与键集不相交;
    ③过渡条目 core 规模 ≤ 9(部署 L1 两层支配编码的层间严格性边界)。
    """
    for comp in COMP_LIBRARY:
        if not comp.core_chars:
            raise ValueError(f'{comp.name}: 终局线 core_chars 为空'
                             '(点名件单定义件半边失源)')
    if set(TRANSITION_COMBO_PARTS) != {e.name for e in TRANSITION_LIBRARY}:
        raise ValueError('TRANSITION_COMBO_PARTS 键集 != 条目名集'
                         '(键集是过渡判据单一源,双钉失效)')
    if {c.name for c in COMP_LIBRARY} & set(TRANSITION_COMBO_PARTS):
        raise ValueError('COMP_LIBRARY 线名与 TRANSITION_COMBO_PARTS 键集'
                         ' 相交(终局线撞 combo 命名 → named 语义翻转)')
    for comp in TRANSITION_LIBRARY:
        if len(comp.core_chars) > 9:
            raise ValueError(
                f'{comp.name}: core 规模 {len(comp.core_chars)} > 9'
                '(L1 两层编码层间严格性边界:满点名件板恒压缺点名件板'
                '在 m≤9 时成立)')


_validate_anchor_invariants()


def get_comp(name: str) -> Comp | None:
    """按名取 Comp;无则 None。"""
    for c in COMP_LIBRARY:
        if c.name == name:
            return c
    return None


# ===== 送卡型档位阶梯 =====
# 档 = 角色在候选套中的身份,高→低 core/shared/off;_GIFT_TIER_DOWN = 条件降档链(条件集命中降一档)
_GIFT_TIER_RANK: dict[str, int] = {'off': 0, 'shared': 1, 'core': 2}
_GIFT_TIER_DOWN: dict[str, str] = {
    'core': 'shared', 'shared': 'off', 'off': 'off',
}


def _char_gift_tier(char: str, evicted: frozenset[str] | set[str]) -> str:
    """单张赠卡在候选套中的最高身份档('off' = 两名单皆不在);同名角色跨套身份取最高。"""
    best, rank = 'off', 0
    for comp in COMP_LIBRARY:
        if comp.name in evicted:
            continue
        for names, tier in ((comp.core_chars, 'core'),
                            (comp.shared_chars, 'shared')):
            if char in names and _GIFT_TIER_RANK[tier] > rank:
                best, rank = tier, _GIFT_TIER_RANK[tier]
                if rank == _GIFT_TIER_RANK['core']:
                    return best   # core 为最高档,无需继续扫
    return best


def gift_hit_tier(grant: GiftGrant, evicted: frozenset[str] | set[str] = frozenset(),
                  ) -> str:
    """送卡型环境 GiftGrant 的命中档('core'|'shared'|'off'):
    ①即时集非空取其最优档;②即时集空取条件集最优档降一档(core→shared→off);③advisor 切换由调用方做,本函数不读。
    只产档,禁消费侧二次推导档位;evicted 传导:候选套收窄 → 档随之下调或失格。
    """
    if grant.chars_immediate:
        return max((_char_gift_tier(ch, evicted) for ch in grant.chars_immediate),
                   key=_GIFT_TIER_RANK.__getitem__)
    if not grant.chars_conditional:
        return 'off'
    cond_best = max((_char_gift_tier(ch, evicted)
                     for ch, _note in grant.chars_conditional),
                    key=_GIFT_TIER_RANK.__getitem__)
    return _GIFT_TIER_DOWN[cond_best]


# ===== 评分 helper(阵容相关)=====

def _owned_chars(gs: GameState) -> set[str]:
    """已持有的角色名集合(bench + deployed;状态容器单位域现读)。"""
    front, back = deployed_rows_of(gs)
    return {u.char_id for u in (*front, *back, *bench_units_of(gs))
            if u is not None and u.char_id}


def form_progress(comp: Comp, gs: GameState) -> float:
    """成型度 0..1 = 档 0 各羁绊进度均值 + 点名件逐名 0/1 折条均值;单一源契约:fp = 1.0 ⟺ 档 0 全键达标 ∧ 点名件在场。
    点名件 = named_units 统一表达式(过渡判据 TRANSITION_COMBO_PARTS);入参无 deployed 视图按 0 计(保守,缺读 ≠ 满成);档 0 空 → fp 恒 0。
    禁消费位绕过本函数自写内联成型判定。
    """
    core = comp.core_faction_reqs
    if not core:
        return 0.0
    named = named_units(comp)
    _board = getattr(gs, 'board', None)
    board = getattr(_board, 'value', None) or {}
    total = 0.0
    n = 0
    for f, tier in core.items():
        if tier <= 0:
            continue
        total += min(board.get(f, 0), tier) / tier
        n += 1
    if named:
        # 席位经状态容器视图读;无 deployed 视图(轻量假想面板)= 按 0 计,保守向
        _view = getattr(getattr(gs, 'deployed', None), 'value', None)
        _front = getattr(_view, 'front_slots', None)
        _back = getattr(_view, 'back_slots', None)
        deployed_names = {
            u.char_id
            for u in (*(u for u in (_front or ()) if u is not None),
                      *(u for u in (_back or ()) if u is not None))
            if getattr(u, 'char_id', None)}
        for name in named:
            total += 1.0 if name in deployed_names else 0.0
            n += 1
    if n == 0:
        return 0.0
    return clamp(total / n, 0.0, 1.0)


# ===== M7 装备角色级分配(方法论 M7:装备是角色特定的,51% 文本覆盖)=====

EQUIP_CAPACITY: int = 3   # 每单位装备上限(below-avatar 最多 3 件,D-49 布局约束)


def _pairing_guard_ok(worn_basics: dict[str, list[str]], char: str, basic: str,
                      key_set: set[str], core_set: set[str], rq: set[str]) -> bool:
    """防误合成配对守卫纯判定:同一角色不得穿互为配方的两件基础件,例外①产物 ∈ key_equips 且穿者是 core、②两件均为回收合格死库存且穿者非 core。
    equip_allocation 与 equip_alloc_empty_reason 共用本函数,分配与诊断同判;worn_basics = char 名 → 已穿基础件名单(画面已穿 + 本趟已分配)。
    """
    from sr_od.application.currency_war.data.cw_synthesis import synthesize_target
    for b2 in worn_basics.get(char, ()):
        y = synthesize_target(basic, b2)
        if y is None:
            continue
        if y in key_set and char in core_set:
            return True     # 例外①:想要的配对,core 上穿着合成=快路径
        return basic in rq and b2 in rq and char not in core_set   # 例外②:回收线有意 2合1
    return True


def _wearable_gate_ok(worn_all: list[str], char: str, item: str) -> bool:
    """穿着可行性四谓词纯判定(同名∧非基础件合成图谱对 / 件专属前置 / 只能给谁穿 / 骇客改件只一件),分配前排除实现;equip_allocation 与 equip_alloc_empty_reason 共用。
    worn_all = char 名 → 已穿全名单(画面已穿 + 左上角件 + 本趟已分配,非仅基础件)。同名对 ∈ 合成图谱 = 穿着即合成通道,不拦(判据 = self_advance(item) is None)。
    谓词二取最保守「身上有任意件即拒」;已知失真:worn 为画面现读有漏读,漏读帧拦不全,不能据此判谓词无效;装备读数不带角标,形态限制(阿哈装备)查不到。
    """
    from sr_od.application.currency_war.data.cw_equipment_wear_rules_data import (
        EQUIP_WEAR_PREREQUISITES,
        WEAR_PREREQ_EMPTY_SLOTS,
        char_wears,
        equip_names,
    )
    from sr_od.application.currency_war.data.cw_synthesis import (
        expand_worn_products,
        self_advance,
    )
    from sr_od.application.currency_war.kernel.cw_action_report.wear_equip import (
        is_hacker_mod,
    )
    # 谓词一:同名 ∧ 非两基础件合成图谱对(合成产物展开后判定)
    for w in expand_worn_products(worn_all):
        if w == item and self_advance(item) is None:
            return False
    # 谓词二:件专属前置(定案前保守读法 = 有任意件即拒)
    entry = EQUIP_WEAR_PREREQUISITES.get(item)
    if entry is not None and entry.predicate == WEAR_PREREQ_EMPTY_SLOTS and worn_all:
        return False
    # 谓词三:只能给谁穿(登记了的每条限制都要满足)
    if not char_wears(char, equip_names(item)):
        return False
    # 谓词四:骇客改件只在卡片左上角挂一件(两件能否并存无样本,分配不造两件局面);
    # 已穿全名单里已有骇客改件(左上角已穿的 + 本趟刚分出去的)就不再分
    return not (is_hacker_mod(item) and any(is_hacker_mod(w) for w in worn_all))


def _iter_deployed_rows(view) -> list[tuple[str, int, object]]:
    """上阵视图 → ``(行名, 排内 1 基槽号, Unit)`` 序列(分配器与诊断共用
    同一展开,禁第二份;位置 = DeployedView 子表
    下标派生,视图缺席 = 空序)。"""
    if view is None:
        return []
    out: list[tuple[str, int, object]] = []
    for row_name, sub in (('front', view.front_slots),
                          ('back', view.back_slots)):
        for i, u in enumerate(sub or []):
            if u is not None:
                out.append((row_name, i + 1, u))
    return out


def equip_alloc_empty_reason(comp: Comp | None,
                             view,
                             owned: list[str],
                             occupied: dict[tuple[str, int], list[str]] | None = None,
                             ) -> str:
    """equip_allocation 返回空时的结构化归因(纯函数);仅当分配返回空时调用才精确——分配一旦产出件,容量/已穿随分配演进。
    值域:pool_empty = 池空;no_deployed = 场上无可命名角色;capacity_full = 容量全满;pairing_guard = 配对守卫拦;
    wearable_gate = 穿着三谓词拦;unknown = 有可行组合仍空(不该发生,出现即分配器与诊断漂移,优先查)。
    """
    occ = occupied or {}
    pool = list(owned)
    if not pool:
        return 'pool_empty'
    from sr_od.application.currency_war.data.cw_synthesis import (
        RESERVED_COMPONENTS,
        recycle_qualified,
    )
    key_set = set(comp.key_equips) if comp is not None else set()
    core_set = set(comp.core_chars) if comp is not None else set()
    rq = recycle_qualified(list(comp.key_equips) if comp is not None else None)
    is_basic = RESERVED_COMPONENTS.__contains__
    worn_basics: dict[str, list[str]] = {}
    worn_all: dict[str, list[str]] = {}
    capacity: dict[str, int] = {}
    by_name: dict[str, list] = {}
    for row_name, slot_no, d in _iter_deployed_rows(view):
        n = getattr(d, 'char_id', None)
        if n:
            by_name.setdefault(n, []).append((row_name, slot_no, d))
            for w in occ.get((row_name, slot_no), []):
                worn_all.setdefault(n, []).append(w)
                if is_basic(w):
                    worn_basics.setdefault(n, []).append(w)
            # 左上角件并进已穿全名单(容量不受它影响,used 只数 occ);守卫拦「左上角已有件不再分骇客改件」靠它
            corner = getattr(d, 'corner_equip', None)
            if corner:
                worn_all.setdefault(n, []).append(corner)
    for n, ds in by_name.items():
        used = sum(len(occ.get((_rn, _sn), [])) for _rn, _sn, _d in ds)
        capacity[n] = max(0, EQUIP_CAPACITY * len(ds) - used)
    if not any(v > 0 for v in capacity.values()):
        return 'no_deployed' if not capacity else 'capacity_full'
    wearable_blocked = False
    for n, cap in capacity.items():
        if cap <= 0:
            continue
        for e in pool:
            if is_basic(e) and not _pairing_guard_ok(worn_basics, n, e,
                                                     key_set, core_set, rq):
                continue
            if not _wearable_gate_ok(worn_all.get(n, []), n, e):
                wearable_blocked = True
                continue
            return 'unknown'    # 存在可行组合,分配器本不该返回空
    return 'wearable_gate' if wearable_blocked else 'pairing_guard'


def equip_allocation(comp: Comp | None,
                     view,
                     owned: list[str],
                     occupied: dict[tuple[str, int], list[str]] | None = None,
                     priority_order: list[str] | None = None,
                     ) -> list[tuple[str, str]]:
    """(角色名,装备名) 分配序列:carry 按序拿 key_equips,其余场上 core 次之,剩余 owned 按 deployed 顺序兜底(前排在前);阵容 = None → 全走兜底。
    priority_order = 可选分配优先序(角色名):序成员被吃满至容量,None = 内部派生序;阵容 = None 时强制 None。
    fill-only:occupied 仅作容量扣减,不触碰任何已穿件——任何重排都不可能取下已穿 key 件。
    """
    occ = occupied or {}
    pool = list(owned)
    if comp is None:
        priority_order = None
    _units = _iter_deployed_rows(view)
    by_name: dict[str, list] = {}
    for row_name, slot_no, d in _units:
        n = getattr(d, 'char_id', None)
        if n:
            by_name.setdefault(n, []).append((row_name, slot_no, d))
    capacity: dict[str, int] = {}
    for n, ds in by_name.items():
        used = sum(len(occ.get((_rn, _sn), [])) for _rn, _sn, _d in ds)
        capacity[n] = max(0, EQUIP_CAPACITY * len(ds) - used)

    # =====:防误合成守卫 + 回收去向 =====
    from sr_od.application.currency_war.data.cw_synthesis import (
        RESERVED_COMPONENTS,
        recycle_qualified,
    )
    _key_set = set(comp.key_equips) if comp is not None else set()
    _core_set = set(comp.core_chars) if comp is not None else set()
    _rq = recycle_qualified(list(comp.key_equips) if comp is not None else None)
    # 基础件判定用 RESERVED_COMPONENTS(7 标准 ∪ 光能电池=全 8 件);别用 SYNTHESIS_BASES——它漏光能电池,光能电池系配方全部经它
    _is_basic = RESERVED_COMPONENTS.__contains__
    # 各角色已穿名单 = 画面已穿+左上角件+本趟已分配:worn_basics 基础件子视图(配对守卫输入),worn_all 全名单(穿戴可行性门输入)
    worn_basics: dict[str, list[str]] = {}
    worn_all: dict[str, list[str]] = {}
    for row_name, slot_no, d in _units:
        n = getattr(d, 'char_id', None)
        if not n:
            continue
        for w in occ.get((row_name, slot_no), []):
            worn_all.setdefault(n, []).append(w)
            if _is_basic(w):
                worn_basics.setdefault(n, []).append(w)
        # 左上角件并进已穿全名单(容量不受它影响,capacity 只数 occ);守卫拦「左上角已有件不再分骇客改件」靠它
        corner = getattr(d, 'corner_equip', None)
        if corner:
            worn_all.setdefault(n, []).append(corner)

    # 穿戴规则互检:漏建模/孤儿/措辞漂移 → 显警不拦截,防新件静默漏消费
    from sr_od.application.currency_war.data.cw_equipment_wear_rules_data import (
        check_equipment_wear_rule_coverage,
    )
    for _cov in check_equipment_wear_rule_coverage():
        log.warning('[cw-equip] 装备穿戴规则互检显警: %s', _cov)

    def _pairing_ok(char: str, basic: str) -> bool:
        """基础件 basic 发给 char 是否安全(判定单源在模块级 ``_pairing_guard_ok``)。"""
        return _pairing_guard_ok(worn_basics, char, basic, _key_set, _core_set, _rq)

    def _wearable_ok(char: str, item: str) -> bool:
        """穿着可行性三谓词(判定单源在模块级 ``_wearable_gate_ok``)。"""
        return _wearable_gate_ok(worn_all.get(char, []), char, item)

    def _emblem_ok(char: str, item: str) -> bool:
        """阵营星徽 → 排除已自报同阵营的角色:星徽给已自报同阵营角色时游戏装备不上(拖拽 diff=0)。
        星徽命名统一「X星徽」,X = 授予阵营;非星徽件恒 True。
        """
        if not item.endswith('星徽') or len(item) <= 2:
            return True
        _info = _CW.get_char(char)
        return _info is None or item[:-2] not in _info.factions

    def _assign(char: str, item: str) -> None:
        out.append((char, item))
        capacity[char] -= 1
        if _is_basic(item):
            worn_basics.setdefault(char, []).append(item)
        worn_all.setdefault(char, []).append(item)

    out: list[tuple[str, str]] = []
    if comp is not None and comp.key_equips:
        # 接收者序:priority_order 优先,缺省=carry_anchor 先、再 core_chars 序;只发给场上且容量>0 者
        # key 件绑定不变:重排只动候选序,key 接收者仍限于 carry∪core(非 core 凑谓词只走通用件)
        anchor = carry_anchor(comp)
        if priority_order:
            _core_pref = set(comp.core_chars) | (
                {anchor} if anchor else set())
            order: list[str] = [c for c in priority_order if c in _core_pref]
        else:
            order = []
            if anchor:
                order.append(anchor)
            for c in comp.core_chars:
                if c not in order:
                    order.append(c)
        recipients = [c for c in order if capacity.get(c, 0) > 0]
        for r in recipients:
            for w in list(comp.key_equips):
                if capacity.get(r, 0) <= 0 or not pool:
                    break
                if w in pool:
                    # :key 豁免的基础件同样过配对守卫(防非预期合成)
                    if _is_basic(w) and not _pairing_ok(r, w):
                        continue
                    if not _emblem_ok(r, w):
                        continue    # 阵营星徽 → 同阵营角色 = 装备不上,换目标
                    if not _wearable_ok(r, w):
                        continue    # 穿着可行性门(必拒对排除)→ 件留 pool
                    pool.remove(w)
                    _assign(r, w)
            if not pool:
                break
    # 通用兜底:有 core 在场时兜底优先发 core(哪怕 deployed 序靠后),非 core 每人只 1 件(防裸奔;穿满通用件换人时得一件件拆)
    # 阵容=None 按轮转:每人 1 件轮一圈再回头,否则前排容量全被第一人吃光
    if comp is not None:
        # core 兜底序:priority_order 在列时按其序,缺省 = core_chars 序(调用方契约:只放「谓词未满足成员 ∪ core」)
        if priority_order:
            _cores = [c for c in priority_order if capacity.get(c, 0) > 0]
        else:
            _cores = [c for c in comp.core_chars if capacity.get(c, 0) > 0]
        # _units 元素 = (行名,槽号, Unit) 三元组(_iter_deployed_rows 契约),此处必须占掉槽号位解包;下游全按 (rn, d) 二元组消费,直接二元组解包会炸
        _others = [(rn, d) for rn, _sn, d in _units
                   if getattr(d, 'char_id', '')
                   and d.char_id not in comp.core_chars]
        # 死库存回收:先于 core 兜底抽取(防 core 盲吃),非 core 工具人每人至多 2 件(互为配对 → 游戏自动 2合1),发不完留 owned
        _dead = [e for e in pool if e in _rq]
        if _dead:
            for _pass in range(2):
                if not _dead:
                    break
                for _rn, d in _others:
                    if not _dead:
                        break
                    n = d.char_id
                    if capacity.get(n, 0) <= 0:
                        continue
                    e = _dead[0]
                    if not _pairing_ok(n, e):
                        continue    # 该工具人身上有会配错的残留件 → 换人
                    _dead.pop(0)
                    pool.remove(e)
                    _assign(n, e)
        # core 先吃满(跳过会触发非预期合成的基础件 → 留 owned)
        for cn in _cores:
            while pool and capacity.get(cn, 0) > 0:
                # 只取可安全穿的首件;被守卫/穿戴门拦下的件留在 pool(交 _others 兜底/最终留 owned)
                # 不能 pop 丢弃:否则一个穿残留基础件的 core 会把整池吃光,身后角色一件分不到
                _k = next((i for i, e in enumerate(pool)
                           if not (_is_basic(e) and not _pairing_ok(cn, e))
                           and _emblem_ok(cn, e)
                           and _wearable_ok(cn, e)),
                          None)
                if _k is None:
                    break   # 该 core 对整池都被守卫拦 → 一件不取,整池留 owned
                _assign(cn, pool.pop(_k))
        # 非 core:每人 1 件保底(同样过配对守卫与穿戴可行性门)
        for _rn, d in _others:
            n = d.char_id
            if pool and capacity.get(n, 0) > 0:
                idx = next((i for i, e in enumerate(pool)
                            if not (_is_basic(e) and not _pairing_ok(n, e))
                            and _emblem_ok(n, e)
                            and _wearable_ok(n, e)), None)
                if idx is not None:
                    _assign(n, pool.pop(idx))
        return out
    # 阵容=None:配对守卫照常生效,无豁免信息 → 互为配方的基础件发给不同人
    _names = [d.char_id for _rn, _sn, d in _units
              if getattr(d, 'char_id', '')]
    _round = 0
    while pool:
        _gave = False
        for n in _names:
            if not pool:
                break
            if capacity.get(n, 0) > 0:
                # 被配对守卫/穿戴门拦的件留 pool 轮转给下一个人,不 pop 丢弃——否则一个有残留件的人会把整池吃光
                _k = next((i for i, e in enumerate(pool)
                           if not (_is_basic(e) and not _pairing_ok(n, e))
                           and _emblem_ok(n, e)
                           and _wearable_ok(n, e)),
                          None)
                if _k is None:
                    continue    # 该人对整池都被拦 → 跳过此人(件留 pool)
                _assign(n, pool.pop(_k))
                _gave = True
        _round += 1
        if not _gave and not pool:
            break
        if _round > EQUIP_CAPACITY:
            break
    return out


# ===== commit 判据 =====

COMMIT_FRAC: float = 0.4           # form_progress >=0.4 算已 commit(2 阵营阵容约 1 阵营过半)

