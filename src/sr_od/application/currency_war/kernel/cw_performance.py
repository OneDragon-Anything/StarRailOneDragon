"""货币战争 观测反馈层(RoundOutcome + PerformanceTracker;纯逻辑,可测,不碰游戏)。"""
from __future__ import annotations

from dataclasses import dataclass

# ===== RoundOutcome(双侧观测;r6 F1/F3/F4)=====

@dataclass
class RoundOutcome:
    """一回合战斗的双侧观测结果(OCR 填;telemetry 采集)。
    自身侧(生存信号)= hp_after + hp_confidence;敌方侧(击杀信号)= enemy_hp_after / damage_dealt / killed,None = 游戏不暴露。
    comp_tag = 打这关时的 target 阵容名;intentional_fold = 本回合"故意输攒钱"态(plan fold 写入)。
    """
    round_num: int
    plane: int
    node_type: str              # "普通战斗"/"精英"/"遭遇"/"boss"
    comp_tag: str               # 打这关时的 target 阵容名
    intentional_fold: bool = False
    # —— 自身侧 ——
    hp_after: int | None = 0    # 结算后 HP(hp_delta = 本回合 − 上回合,差分);
    # None 仅收束终局行携带(cw_loop._write_terminal_outcome_row,不发 hp 真值)
    hp_confidence: float = 1.0  # OCR 置信度(0-1)
    # —— 敌方侧(击杀信号)——
    enemy_hp_after: int | None = None
    damage_dealt: int | None = None
    killed: bool | None = None
    # —— 进度真值 ——
    progress_delta: int | None = None   # 结算屏「挑战进度 ±N」带符号(赢 +2 / 输 -22);None=未读到
    # —— streak(连胜/连败)——
    streak: int | None = 0    # 带符号:+N 连胜 / -N 连败 / 0 无(结算 OCR 读;economy C 杠杆用);
    # streak 的 None 仅收束终局行携带(镜像 hp_after 口径)。progress_fill_ratio = 挑战进度条填充率 [0,1]
    # damage_base/damage_unfinished_progress = 掉血说明 tooltip 两分量(进页瞬窗内捕获,读不到 = None,勿造假值);
    # damage_breakdown_visible = tooltip 在场(False+None=不在场,True+None=解析失败);heal_longline = 回血(恒 ≥0,净变化含它)
    progress_fill_ratio: float | None = None
    damage_base: int | None = None
    damage_unfinished_progress: int | None = None
    damage_breakdown_visible: bool = False
    heal_longline: int | None = None
    # difficulty_node = 结算快照取该节点最近备战帧现场真读的敌方难度值(无现场读 = None);
    # encounter_tier = 遭遇战决策落点难度档,普通战斗行恒 None
    difficulty_node: float | None = None
    encounter_tier: int | None = None
    # 仅对局收束终局行携带('stopped'/'abandoned'),普通结算行恒 ''
    match_result: str = ""


class PerformanceTracker:
    """跨回合观测追踪器(回合结果存档面)。
    RoundOutcome 敌方三字段保留 dataclass 定义仅为与 telemetry OutcomeRecord 同 schema:
    enemy_hp 仍未灌值,damage_dealt 已由结算屏「数据统计」面板求和灌值。
    """

    def __init__(self) -> None:
        self.history: list[RoundOutcome] = []

    def record(self, outcome: RoundOutcome) -> None:
        """存档一条回合观测。"""
        self.history.append(outcome)


# : OCR 置信度门槛:低于此值的 hp_after 不落状态容器真值,防 OCR 抖动污染结算覆盖
HP_CONFIDENCE_THRESHOLD: float = 0.7
