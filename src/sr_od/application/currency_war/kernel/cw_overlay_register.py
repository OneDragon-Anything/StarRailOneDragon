"""货币战争 overlay 登记簿记:待处理弹窗的登记/消费/清空入口,存于 ``GameState.screen_changes``
sidecar(单局生命周期随状态容器建亡,实机/sim 同一份存储)。登记 = register_screen_change
(pending FIFO,同 kind 去重;slot 仅占席件开件上报透传备战栏物理槽号);消费 = consume_screen_change
(按 kind 移除并回传条目,未登记 = None);清空 = clear_screen_changes。kind 词表封闭 = SCREEN_CHANGE_KINDS,
sim 旧名('fate'/'expert'/'hack')不提供别名;触发簿记 = planner 费用档集合(每费用档首 2★ 一次)。
"""
from __future__ import annotations

from dataclasses import dataclass, field

#: kind 词表封闭集(集外登记炸错 = 防拼写漂移)。
SCREEN_CHANGE_KINDS: frozenset[str] = frozenset({
    'planner',        # 银狼升星「我来当策划」(pick_planner)
    'star_tome',      # 星徽秘典四选一(pick_star_tome)
    'box_card',       # 武装箱四选一(pick_box_card)
    'expert_invite',  # 专家邀请函五选一(pick_expert_invite)
    'aha',            # 阿哈简易装备选择(无上报动作;识别标志 = 备战.标识-简易装备)
})

# : kind → 分发画面档名(检测标志 = 画面档;aha 无独立画面档,
# : 识别标志 = 备战屏标识区,档名取底层备战屏)。
KIND_SCREEN_NAMES: dict[str, str] = {
    'planner': '货币战争-银狼升星',
    'star_tome': '货币战争-星徽秘典弹窗',
    'box_card': '货币战争-备战-武装箱选择',
    'expert_invite': '货币战争-备战-专家邀请函',
    'aha': '货币战争-备战',
}


@dataclass(frozen=True)
class PendingScreen:
    """一条待处理弹窗登记(pending 条目)。

    [索引定义] kind ∈ SCREEN_CHANGE_KINDS(封闭集);screen_name = 分发
    档名(检测提示单一源);source = 来源注记(判据/写点,诊断与对账用,
    如 'open_box')。
    """

    kind: str
    screen_name: str
    source: str
    # : 被点开的备战栏物理槽位,1 基(与 CwActionOpenTomeParam/CwActionOpenBoxParam 的 slot 同坐标系,透传不换算)。
    # : None = 非占席件开件登记(其余 kind 恒 None);开件上报生成期快照(开件拍写入、选卡拍消费,期间槽未变)。
    # : 写入端 = register_screen_change 的 slot 形参;消费端 = zero_writes._clear_opened_slot,登记缺位/槽 None = 不清+披露。
    slot: int | None = None


@dataclass
class ScreenChanges:
    """overlay 登记簿记 sidecar(GameState.screen_changes 值载体)。

    - pending:登记队列(FIFO;同 kind 去重——多判据同帧命中同屏只留
      一条,弹出顺序不可枚举);
    - planner_tiers_fired:planner 已触发费用档集合(银狼每费用档一次)。
    """

    pending: list[PendingScreen] = field(default_factory=list)
    planner_tiers_fired: set[int] = field(default_factory=set)


def register_screen_change(gs, kind: str, screen_name: str,
                           source: str, *,
                           slot: int | None = None) -> None:
    """登记一条待处理弹窗(同 kind 已登记不重复,去重命中丢弃后来条目)。
    kind 集外 = 编程错误,响亮炸出。``slot`` 仅占席件开件上报传入(被点开的备战栏物理槽 1 基快照,
    索引定义见 :class:`PendingScreen`);其余登记调用不传,恒 None。
    """
    if kind not in SCREEN_CHANGE_KINDS:
        raise ValueError(
            f'screen_change kind 集外: {kind!r}'
            f'(封闭集 = {sorted(SCREEN_CHANGE_KINDS)})')
    sc = gs.screen_changes
    if any(p.kind == kind for p in sc.pending):
        return   # 同 kind 去重(多判据同帧命中同屏)
    sc.pending.append(PendingScreen(kind=kind, screen_name=screen_name,
                                    source=source, slot=slot))


def consume_screen_change(gs, kind: str) -> PendingScreen | None:
    """消费:按 kind 匹配移除(与顺序无关;不已登记 = no-op),回传被消费条目(未登记 = None)。
    占席件选卡上报据此取被点开槽号清席(slot 索引定义见 :class:`PendingScreen`),其余消费方忽略返回值。
    """
    sc = gs.screen_changes
    consumed = next((p for p in sc.pending if p.kind == kind), None)
    sc.pending = [p for p in sc.pending if p.kind != kind]
    return consumed


def clear_screen_changes(gs) -> None:
    """整列清空(识别回备战底屏的兜底清;簿记不清——簿记生命周期 = 局)。"""
    gs.screen_changes.pending.clear()
