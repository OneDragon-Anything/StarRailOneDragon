"""货币战争 事件/节点族 kernel 决策:选卡选项载体 + 银狼策划/专家邀请函判据 + 装备名归一。
遭遇/补给选卡决策与投资两屏选卡评序不在本模块,归策略层 strategies/impl/mandate_v1
(encounter_pick / supply / invest_env / invest_strategy),本模块仅留观察载荷契约 EncounterOption/SupplyOption。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from one_dragon.utils.str_utils import longest_common_subsequence_length
from sr_od.application.currency_war.data.cw_equipment_data import (
    EQUIPMENT_ROSTER,
)
from sr_od.application.currency_war.data.cw_equipment_wear_rules_data import (
    restricted_equipment_names,
)
from sr_od.application.currency_war.kernel.cw_equip_value import (
    equip_generic_value,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    GameState,
    bench_units_of,
    deployed_rows_of,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_comps import Comp

# ===== 遭遇节点观察载荷契约(决策本体在策略层 encounter_pick.py)=====

@dataclass

class EncounterOption:
    """一个遭遇分支:难度档 + 敌人词缀 + 奖励(OCR 读,read_encounter_options 阶段5)。
    slot:画面物理卡位 1 基(左→右,1=遭遇卡-其一 / 2=遭遇卡-其二,对应 encounter.options[slot - 1]);取值时机 = 本帧观察快照。
    difficulty:难度档 1-6,越高敌人越强、奖励越好(画面标题「遭遇其X」派生,OCR 漏读「一」→ 1)。
    affixes:敌人词缀 OCR 原名;写端恒空列表(遭遇选项 UI 不显词缀,画面无数据源)。
    rewards:奖励(钻/装备/金币)。
    """
    slot: int
    # [索引定义] 坐标系: 遭遇候选物理槽位 1 基(左→右,对应 encounter.options[slot - 1])
    #             取值时机: 本帧观察快照
    difficulty: int = 1
    affixes: list[str] = field(default_factory=list)
    rewards: list[str] = field(default_factory=list)



# ===== 补给节点观察载荷契约(决策本体在策略层 supply.py)=====

@dataclass

class SupplyOption:
    """一个补给选项 = 一列(卡名行识别标志 + 随选装备组;选中一并获得,非穿戴语义——装备入栏)。
    slot:补给列物理槽位 1 基(左→右,对应 supply.options[slot - 1]);取值时机 = 本帧观察快照。
    equip/extra_equips:列内装备名 OCR 原文未归一(归一发生在选卡上报);extra_equips 默认 () = 单装备布局。
    has_diamond:装备位带三钻之一(红钻/蓝钻/财富宝钻)。
    kind:'char'/'supply_box'/'unknown' 封闭三值,原文保留在 anchor_text 禁丢禁猜;char 非空 = 可入席角色的唯一判据。
    """
    slot: int
    # [索引定义] 坐标系: 补给候选列物理槽位 1 基(左→右,对应 supply.options[slot - 1])
    #             取值时机: 本帧观察快照
    char: str = ""
    equip: str = ""
    has_diamond: bool = False
    extra_equips: tuple[str, ...] = ()
    kind: str = "char"
    anchor_text: str = ""


def _equip_value(equip: str) -> int:
    """装备通用价值(0=未知/无)。"""
    return equip_generic_value(equip)


@dataclass

class ChimeraOption:
    """一个奇美拉候选(奇兽花园选择画面;读法 = obs/cw_chimera_select_obs.py::read_chimera_select_frame)。
    slot:画面物理卡位 1 基(左→右,对应 chimera_opts[slot - 1]);取值时机 = 本帧观察快照。
    name:名字原文,不归一(奇美拉没有代码注册表)。
    effect:卡面效果文字原文(道具面板卡无效果文字 = 空串);含「→」= 升星版卡。
    xy:点击坐标 (x, y,1080p;观察期快照,动作执行期恒稳);None = 未观察。
    """
    slot: int
    # [索引定义] 坐标系: 奇美拉候选物理卡位 1 基(左→右,对应 chimera_opts[slot - 1])
    #             取值时机: 本帧观察快照
    name: str = ""
    effect: str = ""
    xy: tuple[int, int] | None = None


@dataclass

class DreamDanceOption:
    """一个候选舞伴(梦境交织共舞弹窗;读法 = obs/cw_dream_dance_obs.py::read_dream_dance_frame)。
    slot:画面物理卡位 1 基(左→右 = 观察顺序);取值时机 = 本帧观察快照。
    name:名字原文,不归一(策略层按角色注册表精确查,查不到落最低档)。
    xy:点击坐标 (x, y,1080p,点在卡面名字行中心);None = 未观察。
    selected:本帧是否已带「已选择」标记(已选的卡不再点)。
    """
    slot: int
    # [索引定义] 坐标系: 候选舞伴物理卡位 1 基(左→右,对应 dream_dance_opts[slot - 1])
    #             取值时机: 本帧观察快照
    name: str = ""
    xy: tuple[int, int] | None = None
    selected: bool = False


@dataclass

class MachinistModuleOption:
    """一个候选模组卡(机心巧匠改装弹窗;读法 = obs/cw_machinist_module_obs.py::read_machinist_module_frame)。
    slot:画面物理卡位 1 基(左→右 = 观察顺序);取值时机 = 本帧观察快照。
    name:名字原文,不归一(初版策略不查注册表)。
    desc:卡面效果文字原文(按行序拼接)。cost:价格角标数字(按角标扣金币;None = 角标漏读,不伪造 0)。
    xy:点击坐标 (x, y,1080p,点在卡面名字行中心;观察期快照,动作执行期恒稳)。
    """
    slot: int
    # [索引定义] 坐标系: 候选模组物理卡位 1 基(左→右,对应 machinist_module_opts[slot - 1])
    #             取值时机: 本帧观察快照
    name: str = ""
    desc: str = ""
    cost: int | None = None
    xy: tuple[int, int] | None = None


# ===== 银狼策划事件(decide_planner;机制见 docs/game/currency_war/research/equipment_mechanics.md §7)=====

@dataclass
class PlannerOption:
    """一个策划选项(OCR 卡文字)。
    slot:策划选项物理卡位 1 基(1=左卡 / 2=右卡);取值时机 = 本帧观察快照。
    text:卡描述全文;「提升费用」字样判升费卡由本模块打分表达,handler 不写死。
    升费分支结果 = 变为下一个费用档的 1 星银狼LV.999(单位身份保持、费用档升一级、星级为 1 星;
    机制见 docs/game/currency_war/research/equipment_mechanics.md)。
    """
    slot: int
    # [索引定义] 坐标系: 策划选项物理卡位 1 基(1=左卡 / 2=右卡,对应 planner_opts[slot - 1])
    #             取值时机: 本帧观察快照
    text: str = ''


@dataclass
class PlannerPick:
    """decide_planner 返回:选第几张卡(1 基槽位号) + 原因。"""
    slot: int
    # [索引定义] 坐标系: 策划选项物理卡位 1 基(1=左卡 / 2=右卡,与 PlannerOption.slot 同基)
    #             取值时机: 本帧决策期快照
    reason: str = ''


def decide_planner(options: list[PlannerOption], gs: GameState,
                   target_comp: Comp | None = None) -> PlannerPick:
    """银狼「我来当策划」二选一策略:升费档 > 装备档两档定序打分,handler 不写死默认,由本函数打分定。
    升费基准 100(「提升费用」):target 含银狼线 +30,银狼确定不在场 −60;装备档 key_equip 命中 +15。
    各分数只承载层间/层内定序,非基准基数;未识别文字 0 分按 slot 顺序兜底,空候选返回 slot=1。
    """
    _tgt_chars = set(target_comp.core_chars) if target_comp is not None else set()
    _tgt_factions = set(target_comp.factions) if target_comp is not None else set()
    has_wolf_line = bool(_tgt_chars & {'银狼LV.999'}) or bool(
        _tgt_factions & {'欢愉'})
    # 在场判定:bench+deployed 的 char_id(状态容器单位域现读;信息缺失=空→不降权,保守)
    front, back = deployed_rows_of(gs)
    _owned = {u.char_id for u in (*front, *back, *bench_units_of(gs))
              if getattr(u, 'char_id', '')}
    wolf_owned = ('银狼LV.999' in _owned) if _owned else True

    best_slot, best_score, best_reason = 1, -1.0, ''
    for opt in options:
        score, reason = 0.0, ''
        t = opt.text
        if '提升费用' in t:
            score, reason = 100.0, '升费(滚动投资前提)'
            if has_wolf_line:
                score += 30.0
                reason += '+银狼线'
            elif not wolf_owned:
                score -= 60.0
                reason += '-银狼不在场无处兑现'
        else:
            score = float(_equip_value(t)) if t else 0.0
            reason = f'装备({t[:8]})' if t else '未识别'
            if t and target_comp is not None:
                _ke = getattr(target_comp, 'key_equips', None) or []
                if any(e in t for e in _ke):
                    score += 15.0
                    reason += '+key_equip'
        if score > best_score:
            best_slot, best_score, best_reason = opt.slot, score, reason
    return PlannerPick(slot=best_slot, reason=best_reason or '全部未识别,兜底左卡')


# ===== 银狼策划分支类型判定(记账分类器)=====
# 只答「这张卡怎么记账」,与 decide_planner 的选卡打分词表是两套语义,禁互相复用
# (混用会把装备卡按决策词表误判 → 记账缺位;碰撞例:破解芯片卡文含「弱化」而实为装备卡)。

# : 分支类型词表(封闭集):upgrade=升费分支 / equip=装备入账分支 / unknown=未识别。
# : 含弱化词且装备识别标志未命中的卡文落 unknown(零记账)。
PLANNER_LEG_UPGRADE: str = 'upgrade'
PLANNER_BRANCH_EQUIP: str = 'equip'
PLANNER_LEG_UNKNOWN: str = 'unknown'

# : 装备域基准名单 = 有「只能给谁穿」限制的装备名,直取 restricted_equipment_names(),
# : 禁复制成第二源;longest-first 构建期定序,防短名截胡归一。
_PLANNER_EQUIP_ANCHORS: tuple[str, ...] = tuple(
    sorted(restricted_equipment_names(), key=len, reverse=True))

#: 注册表相似归一的 LCS 占比下限(相对件名长度;0.75 = 件名 4 字容错 1 字
#: OCR 缺字,再低会把升费卡文「…银狼LV.999」等长文本误挂到短件名上)。
_EQUIP_NORM_LCS_FLOOR: float = 0.75


def _similar_equip_hits(text: str) -> list[str]:
    """注册表相似候选集(longest-first;LCS 占比 ≥
    :data:`_EQUIP_NORM_LCS_FLOOR`,相对件名长度)。"""
    t = text or ''
    if not t:
        return []
    return [name for name in _PLANNER_EQUIP_ANCHORS
            if (longest_common_subsequence_length(t, name) / len(name))
            >= _EQUIP_NORM_LCS_FLOOR]


def normalize_equip_name(text: str) -> str:
    """卡面 OCR 文本 × 装备注册表相似归一:唯一命中才返回归一件名,零/多命中返回 ''(禁猜名)。
    纯函数零副作用。
    """
    hits = _similar_equip_hits(text)
    return hits[0] if len(hits) == 1 else ''


# ===== 补给装备名注册表级分层归一(与银狼基准集归一两入口分立,互不复用)=====

#: 装备注册表全键集 longest-first 定序(分层归一第 2 层 containment 与
#: 第 3 层相似的遍历序;构建期定序,「分身墨镜Max」先于「分身墨镜」受检)。
_REGISTRY_EQUIP_NAMES: tuple[str, ...] = tuple(
    sorted(EQUIPMENT_ROSTER, key=len, reverse=True))


def normalize_registry_equip_name(text: str) -> str:
    """补给侧装备名归一(注册表 158 键全键集分层归一;与 normalize_equip_name 的银狼基准集 10 件集分立——补给基础件不在其名单,恒未解析)。
    层级定死:1 精确全等直返;2 containment 取最长唯一(并列最长落第 3 层);3 LCS 相似(占比 ≥ _EQUIP_NORM_LCS_FLOOR)唯一命中;
    多命中/零命中一律返回 ''(禁猜);相似判据不得为首层(158 名键集下 LCS 直移大量互撞,精确相等必须走快道)。
    """
    t = text or ''
    if not t:
        return ''
    if t in EQUIPMENT_ROSTER:
        return t
    best_len = 0
    contain_hits: list[str] = []
    for name in _REGISTRY_EQUIP_NAMES:
        if len(name) < best_len:
            break   # longest-first 定序,更短的不可能再并列最长
        if name in t:
            best_len = len(name)
            contain_hits.append(name)
    if len(contain_hits) == 1 and best_len > 0:
        return contain_hits[0]
    # 并列最长(歧义)或零 containment 命中 → 相似救援层。
    sim = [name for name in _REGISTRY_EQUIP_NAMES
           if (longest_common_subsequence_length(t, name) / len(name))
           >= _EQUIP_NORM_LCS_FLOOR]
    return sim[0] if len(sim) == 1 else ''


def classify_planner_branch(text: str) -> tuple[str, str]:
    """策划选项分支类型判定(记账分类器;装备域优先全序):装备基准名 containment → 相似归一 → 「提升费用」关键词 → unknown。
    装备相似多命中也归 equip 但件名返回 ''(装备信号成立而件名不可辨,禁猜);
    返回 (branch_type, norm_item):norm_item 仅 equip 分支携带归一件名,其余分支恒 ''。
    """
    t = text or ''
    if not t:
        return (PLANNER_LEG_UNKNOWN, '')
    for anchor in _PLANNER_EQUIP_ANCHORS:   # longest-first:Max 先于短名
        if anchor in t:
            return (PLANNER_BRANCH_EQUIP, anchor)
    hits = _similar_equip_hits(t)
    if len(hits) == 1:
        return (PLANNER_BRANCH_EQUIP, hits[0])
    if len(hits) > 1:
        return (PLANNER_BRANCH_EQUIP, '')
    if '提升费用' in t:
        return (PLANNER_LEG_UPGRADE, '')
    return (PLANNER_LEG_UNKNOWN, '')


# ===== 专家邀请函选卡(choose_expert_index;判据正本 = cw_screen_expert_invite)=====


def choose_expert_index(card_bonds: list[str | None],
                        board: dict[str, int]) -> int:
    """默认策略:返回应点选的卡槽位(1..n 1 基);0 = 现金为王。
    判据:① 主力阵营(在场计数最大,并列取名字序首个)同线优先 → ② 任意在场阵营(board 计数 > 0)同线 → ③ 全无同线返回 0。
    board 按上阵单位的全部羁绊标签并计、按上场人数数;board 为空走 ③(选卡无依据时经济兜底优于盲选)。
    """
    if not card_bonds or not board:
        return 0
    dominant = max(sorted(board), key=lambda f: board[f])
    for i, bond in enumerate(card_bonds, 1):
        if bond is not None and bond == dominant:
            return i
    for i, bond in enumerate(card_bonds, 1):
        if bond is not None and board.get(bond, 0) > 0:
            return i
    return 0
