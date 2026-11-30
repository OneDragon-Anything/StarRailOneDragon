"""货币战争 overlay 登记簿记(design.md 契约 C-登记/C-簿记;详设 overlay 生命周期契约)。

三个登记入口(固定位置参数,用户裁定):
- ``register_screen_change(gs, kind, screen_name, source, *, slot=None)``:
  登记一条待处理弹窗(pending FIFO,同 kind 已登记去重);``slot`` 为
  keyword-only 可选形参,仅占席件开件上报(OpenTome/OpenBox)透传被点开的
  备战栏物理槽号,其余登记调用不传(三个固定位置参数契约不变);
- ``consume_screen_change(gs, kind)``:按 kind 匹配移除(与顺序无关——
  弹出顺序不可枚举,用户裁定不强断言),**回传被消费条目**(未登记 =
  None)——占席件选卡上报据此取被点开槽号清席,其余消费方忽略返回值;
- ``clear_screen_changes(gs)``:整列清空(识别回备战底屏的兜底清)。

存处 = ``GameState.screen_changes`` 状态容器簿记 sidecar(overlay 生命周期契约
「存处」节裁定):单局生命周期随状态容器建亡、实机/sim 字面同一份存储、
判据点全在 kernel 手里有 gs;先例 = 非 Field 簿记组(node_books 族)。

kind 词表(识别标志 = 现役选卡动作/画面名,禁新造同物异名;
overlay 生命周期契约 kind 表):planner / star_tome / box_card / expert_invite / aha。
sim 现役旧名('fate'/'expert'/'hack')随 3.4 消费面切换正名,本模块不提供别名。

触发簿记(契约 C-簿记;与 pending 同住 sidecar):
- planner 费用档集合(银狼 LV.999 每费用档首 2★ 一次)。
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

#: kind → 分发档名单一源(检测提示标志 = 画面档;aha 无独立画面档,
#: 识别标志 = 备战屏上的标识区,档名取底层备战屏)。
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
    #: [索引定义] 被点开的备战栏**物理槽位,1 基**(与
    #: CwActionOpenTomeParam/CwActionOpenBoxParam 的 slot 同坐标系,透传
    #: 不换算;消费端按 slots[idx-1] 定位 bench 槽表)。None = 非占席件
    #: 开件登记(其余 kind 恒 None)。[取值时机] 开件上报生成期快照
    #: (开件拍写入、选卡拍消费,期间该槽未变)。[写入端] 仅占席件开件
    #: 上报经 ``register_screen_change`` 的 ``slot`` 形参写入(OpenTome/
    #: OpenBox 无条件);消费端 = 选卡上报清槽助手
    #: (``zero_writes._clear_opened_slot``),登记缺位/槽 None = 不清+披露。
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
    """登记一条待处理弹窗(同 kind 已登记不重复)。

    kind 集外 = 编程错误,响亮炸出(词表封闭集纪律)。``slot`` 仅占席件
    开件上报传入(被点开的备战栏物理槽 1 基快照,索引定义见
    :class:`PendingScreen`);其余登记调用不传,恒 None。同 kind 去重语义
    不变:去重命中丢弃后来条目。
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
    """消费:按 kind 匹配移除(与顺序无关;不已登记 = no-op)。

    回传被消费的条目(未登记 = None):占席件选卡上报据此取被点开槽号
    清席(条目 ``slot`` 索引定义见 :class:`PendingScreen`);其余消费方
    忽略返回值。同 kind 去重保证至多一条,回传即该条。
    """
    sc = gs.screen_changes
    consumed = next((p for p in sc.pending if p.kind == kind), None)
    sc.pending = [p for p in sc.pending if p.kind != kind]
    return consumed


def clear_screen_changes(gs) -> None:
    """整列清空(识别回备战底屏的兜底清;簿记不清——簿记生命周期 = 局)。"""
    gs.screen_changes.pending.clear()
