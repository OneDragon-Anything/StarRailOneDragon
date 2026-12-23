"""战力模型特征面:13 维特征向量,训练期另加截距。
单侧算术:特征核心 compute_features 只写一次,sim 侧经 features_from_game_state、
实机侧经 features_from_decision_row 适配,任何一侧不另写第二份特征算术。
decisions 行 state.deployed 条目可带 char_id=''(识别失败件,约占 7.8%),不计入任何单位计数。
提交 3a59ab4c9 之前的对局记录里 state.board 是画面面板读数,含未识别件的贡献。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sr_od.application.currency_war.kernel.cw_battle_calib import (
    _settle_rung,
    deployed_star_depth,
)
from sr_od.application.currency_war.kernel.cw_comps import (
    COMP_LIBRARY,
    Comp,
    form_progress,
)
from sr_od.application.currency_war.kernel.cw_game_state import (
    DeployedView,
    GameState,
)

#: 难度数值合理带;缺失口径 = None 或带外。
DIFFICULTY_VALID_RANGE: tuple[int, int] = (20, 300)

#: rung 分档上界(rung 四档 0-3;钳位依据见模块 docstring)。
RUNG_MAX: int = 3

#: 战斗类节点词表(outcomes 映射后的英文规范名;node_type one-hot 的域)。
BATTLE_NODE_TYPES: frozenset[str] = frozenset({'battle', 'encounter', 'boss'})

#: node_type one-hot 的参考档(并入截距,不出现在向量位中)。
NODE_TYPE_REFERENCE: str = 'battle'

#: outcomes node_type 中文 → 英文规范名映射;查不到的键原样返回(ASCII 恒等)。
NODE_TYPE_CN_TO_EN: dict[str, str] = {
    '普通战斗': 'battle',
    '遭遇': 'encounter',
    '奖励': 'reward',
    '补给': 'supply',
}


def normalize_node_type(raw: Any) -> str:
    """outcomes/帧的 node_type 原值 → 英文规范名(ASCII 恒等;查不到
    原样透传,调用方按 BATTLE_NODE_TYPES 判战斗类)。"""
    raw_str = str(raw) if raw is not None else ''
    return NODE_TYPE_CN_TO_EN.get(raw_str, raw_str)


@dataclass(frozen=True)
class FeatureVector:
    """一场战斗的 13 维特征向量(训练期另加截距)。字段序 = 向量位序(to_list 输出序);
    训练脚本按 FEATURE_NAMES 对齐列,禁按位置隐式耦合。
    """

    rung_1: float
    rung_2: float
    rung_3: float
    final_form_progress: float
    total_star_depth: float
    core_star_depth: float
    enemy_difficulty: float
    enemy_difficulty_missing: float
    plane_not_first: float
    node_encounter: float
    node_boss: float
    round_num: float
    deployed_minus_level: float

    def to_list(self) -> list[float]:
        """特征向量(字段声明序;与 FEATURE_NAMES 同序)。"""
        return [float(getattr(self, name)) for name in FEATURE_NAMES]

    def as_dict(self) -> dict[str, float]:
        """具名特征 dict(训练样本行的 features 域)。"""
        return {name: float(getattr(self, name)) for name in FEATURE_NAMES}


#: 特征名序:训练脚本与产物消费按名对齐。
FEATURE_NAMES: tuple[str, ...] = tuple(
    f.name for f in FeatureVector.__dataclass_fields__.values()  # type: ignore[attr-defined]
)


@dataclass
class _FeatureView:
    """特征核心的 duck GameState 视图(板面/上阵/等级三要素)。
    kernel 特征函数按状态容器鸭子类型读 .value,本视图以真实状态容器类型(Field/DeployedView)承载,两侧适配产物同构。
    """

    board: Any = field(default=None)   # Field 形(.value = dict)
    deployed: Any = field(default=None)   # Field 形(.value = DeployedView)
    level: Any = field(default=None)   # Field 形(.value = int)


def row_deployed_view(entries: list[dict[str, Any]] | None) -> DeployedView:
    """decisions 行 state.deployed 条目列表 → 上阵槽位视图。
    条目 slot = 排内槽号(前排 1-4/后排 1-6 独立编号),position_pref('front'/'back')分排,排内按 slot 升序落位。
    适配成 duck Unit(char_id/star/equips/corner_equip/position_pref 透传,不携带 faction;旧档案条目缺 ``corner_equip`` 键当没有);空槽(None)保留位置,非 dict 条目跳过。
    """
    front: list[Any] = []
    back: list[Any] = []
    for e in (entries or []):
        if not isinstance(e, dict):
            continue
        pref = str(e.get('position_pref') or 'back')
        unit = SimpleUnit(
            char_id=str(e.get('char_id') or ''),
            star=int(e.get('star') or 1),
            equips=list(e.get('equips') or []),
            corner_equip=e.get('corner_equip') or None,
            position_pref=pref,
        )
        (front if pref == 'front' else back).append((int(e.get('slot') or 0), unit))

    def _fill(row: list[tuple[int, Any]]) -> list[Any]:
        row.sort(key=lambda x: x[0])
        return [u for _slot, u in row]

    return DeployedView(front_slots=_fill(front), back_slots=_fill(back))


class SimpleUnit:
    """decisions 行条目的 duck Unit 适配,只带 kernel 特征链读取的属性
    (char_id/star/equips/corner_equip/position_pref);故意无 faction 位,与 sim Unit 结构同形。"""

    def __init__(self, char_id: str, star: int,
                 equips: list[str], corner_equip: str | None,
                 position_pref: str) -> None:
        self.char_id = char_id
        self.star = star
        self.equips = equips
        self.corner_equip = corner_equip
        self.position_pref = position_pref


def best_line(board_value: dict[str, int] | None,
              deployed: DeployedView | None) -> tuple[Comp, float]:
    """取大线:best_line(B) = argmax form_progress(comp, B) over COMP_LIBRARY,
    平局取注册序首个(确定性,两侧一致)。返回 (阵容, 达成度);
    板面状态容器值为 None/缺键按空板计。
    """
    view = _FeatureView(
        board=SimpleNamespaceValue(board_value or {}),
        deployed=SimpleNamespaceValue(deployed),
        level=SimpleNamespaceValue(0),
    )
    best_comp = COMP_LIBRARY[0]
    best_fp = -1.0
    for comp in COMP_LIBRARY:
        fp = form_progress(comp, view)
        # 严格大于:平局保注册序首个(遍历序即注册序)。
        if fp > best_fp:
            best_fp = fp
            best_comp = comp
    return best_comp, best_fp


class SimpleNamespaceValue:
    """``.value`` 载体(特征链鸭子类型读取的最小面)。"""

    def __init__(self, value: Any) -> None:
        self.value = value


def compute_features(board_value: dict[str, int] | None,
                     deployed: DeployedView | None,
                     level: int | None,
                     *,
                     plane: int,
                     round_num: int,
                     node_type: str,
                     enemy_difficulty: float | int | None) -> FeatureVector:
    """特征核心(双侧唯一算术,定义见模块 docstring)。
    board_value/deployed/level = 板面羁绊计数 dict/上阵槽位视图/人口等级(level None 按 0);
    enemy_difficulty None 或 [20,300] 外 = 缺失;node_type 须由调用方传 normalize_node_type 产物。
    """
    view = _FeatureView(
        board=SimpleNamespaceValue(board_value or {}),
        deployed=SimpleNamespaceValue(deployed),
        level=SimpleNamespaceValue(int(level) if level is not None else 0),
    )
    rung = min(_settle_rung(view), RUNG_MAX)
    best_comp, best_fp = best_line(board_value, deployed)
    total_depth = float(deployed_star_depth(view))

    rows = deployed_rows(view)
    core_set = set(best_comp.core_chars)
    core_depth = float(sum(int(getattr(u, 'star', 1) or 1) - 1
                           for u in rows
                           if getattr(u, 'char_id', '') in core_set))
    deployed_n = float(sum(1 for u in rows if getattr(u, 'char_id', '')))

    diff = None if enemy_difficulty is None else float(enemy_difficulty)
    lo, hi = DIFFICULTY_VALID_RANGE
    diff_missing = diff is None or not (lo <= diff <= hi)
    diff_val = 0.0 if diff_missing else float(diff)

    return FeatureVector(
        rung_1=1.0 if rung == 1 else 0.0,
        rung_2=1.0 if rung == 2 else 0.0,
        rung_3=1.0 if rung >= 3 else 0.0,
        final_form_progress=float(best_fp),
        total_star_depth=total_depth,
        core_star_depth=core_depth,
        enemy_difficulty=diff_val,
        enemy_difficulty_missing=1.0 if diff_missing else 0.0,
        plane_not_first=1.0 if int(plane) >= 2 else 0.0,
        node_encounter=1.0 if node_type == 'encounter' else 0.0,
        node_boss=1.0 if node_type == 'boss' else 0.0,
        round_num=float(int(round_num)),
        deployed_minus_level=deployed_n - float(int(level) if level is not None else 0),
    )


def deployed_rows(view: _FeatureView | GameState) -> list[Any]:
    """上阵紧缩行(前排在前;duck 读取,两侧同式)。"""
    dep_value = getattr(view.deployed, 'value', None)
    if dep_value is None:
        return []
    front = [u for u in (getattr(dep_value, 'front_slots', None) or [])
             if u is not None]
    back = [u for u in (getattr(dep_value, 'back_slots', None) or [])
            if u is not None]
    return [*front, *back]


def features_from_game_state(gs: GameState, *,
                             node_type: str,
                             enemy_difficulty: float | int | None,
                             ) -> FeatureVector:
    """sim 侧适配:GameState 状态容器 → 特征向量(读状态容器三要素后进核心)。"""
    return compute_features(
        getattr(gs.board, 'value', None) or {},
        getattr(gs.deployed, 'value', None),
        getattr(gs.level, 'value', None),
        plane=int(getattr(getattr(gs.node, 'value', None), 'plane', 1) or 1),
        round_num=int(getattr(getattr(gs.node, 'value', None),
                              'round_num', 1) or 1),
        node_type=node_type,
        enemy_difficulty=enemy_difficulty,
    )


def features_from_decision_row(row: dict[str, Any],
                               *,
                               node_type: str) -> FeatureVector:
    """实机行侧适配:decisions 快照行 → 特征向量。字段映射:板面 = state.board、
    上阵 = state.deployed、等级 = state.level、难度 = state.enemy_difficulty、
    位面/轮次 = 行顶层;node_type 以 outcomes 判定为准,由调用方传 normalize_node_type 产物。
    """
    state = row.get('state') or {}
    return compute_features(
        state.get('board') or {},
        row_deployed_view(state.get('deployed')),
        state.get('level'),
        plane=int(row.get('plane') or 0),
        round_num=int(row.get('round_num') or 0),
        node_type=node_type,
        enemy_difficulty=state.get('enemy_difficulty'),
    )
