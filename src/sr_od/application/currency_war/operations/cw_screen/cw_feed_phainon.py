"""拖角色给白厄转化为火种 op(agent 经 MCP 直调;bot 没有对应动作,对局状态里也没有这笔账,
所以不记账、不写回执)。
"""
from __future__ import annotations

import time
from math import isfinite

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war.kernel.cw_game_state import (
    game_state_from_ctx,
    observed_back_slot_count,
)
from sr_od.application.currency_war.operations.cw_operation_base import (
    CwOperation,
    forced_unknown_status,
    reject_unknown_slot,
    slot_int,
)
from sr_od.application.currency_war.prep_actions import (
    domain_slot_point,
    drag_char_guarded,
    row_area_centers,
)
from sr_od.context.sr_context import SrContext

#: 入口画面:普通备战、出战钮换成「选择主角」的备战(两者棋盘相同)。
_ENTRY_SCREENS: tuple[str, ...] = ('货币战争-备战', '货币战争-备战-选择主角')
#: 鼠标停在白厄卡片上多久再松手(秒)的缺省值:悬停约 4 秒完成转化(从停上去开始算),留 1 秒余量。
DEFAULT_HOVER_SECONDS: float = 5.0
#: 定住时长的上限(秒):再长的值只可能是传错参数,照做会把鼠标按死在画面上。
MAX_HOVER_SECONDS: float = 30.0
#: 松手后的固定等待(秒):转化动画约 1 秒。
FEED_POST_WAIT_S: float = 1.0


def _reject_caller_fixable(ctx: SrContext, src_domain: str, src_slot: int,
                           dst_domain: str, dst_slot: int, hover_seconds: float,
                           back_slot_count: int | None,
                           force_unknown: bool = False) -> None:
    """调用方可纠正的拒绝,构造 op 时抛 ValueError;参照物没就绪时不报,留给 run。
    [索引定义] src_slot / dst_slot = 各自那一域的 1 基物理槽号(备战席 / 前排 / 后排);
    back_slot_count = 后排格数(布局档 6-9),起点或终点在后排时才取;
    force_unknown = 强制执行参数,为真时起点、终点是未知格也不拒。"""
    if src_domain not in ('front', 'back', 'bench'):
        raise ValueError(
            f'CwFeedPhainon src_domain={src_domain!r} 非法(front/back/bench)')
    if dst_domain not in ('front', 'back'):
        raise ValueError(
            f'CwFeedPhainon dst_domain={dst_domain!r} 非法(front/back):'
            '白厄要站在上阵的前排或后排')
    if not (isfinite(hover_seconds) and 0 < hover_seconds <= MAX_HOVER_SECONDS):
        raise ValueError(
            f'hover_seconds 须大于 0 且不超过 {MAX_HOVER_SECONDS}(秒),得到 {hover_seconds!r}')
    from sr_od.application.currency_war.obs.cw_back_layout import _layout_prefixes
    prefixes: dict[str, str] = {'bench': '备战栏', 'front': '前排'}
    if 'back' in (src_domain, dst_domain):
        if back_slot_count is None:
            gs = game_state_from_ctx(ctx)
            back_slot_count = observed_back_slot_count(gs) if gs is not None else None
            if back_slot_count is None:
                return
        else:
            back_slot_count = slot_int(back_slot_count, 'back_slot_count')
        if back_slot_count not in _layout_prefixes():
            raise ValueError(
                f'CwFeedPhainon back_slot_count={back_slot_count} '
                f'域外(6-9,布局档键域)')
        prefixes['back'] = _layout_prefixes()[back_slot_count]
    src_slot = slot_int(src_slot, 'src_slot')
    dst_slot = slot_int(dst_slot, 'dst_slot')
    for domain, name, slot in ((src_domain, 'src_slot', src_slot),
                               (dst_domain, 'dst_slot', dst_slot)):
        pts = row_area_centers(ctx, prefixes[domain])
        if pts and not 1 <= slot <= len(pts):
            suffix = (f';back_slot_count={back_slot_count}' if domain == 'back' else '')
            raise ValueError(
                f'CwFeedPhainon {domain} {name}={slot} 越界(1-{len(pts)}{suffix})')
    gs = game_state_from_ctx(ctx)
    reject_unknown_slot(gs, src_domain, src_slot, force=force_unknown)
    reject_unknown_slot(gs, dst_domain, dst_slot, force=force_unknown)


class CwFeedPhainon(CwOperation):
    """把一个角色拖到白厄身上,停住几秒再松手,转化为火种(单次拖拽 + 固定等待,零判效)。
    起点/终点:货币战争-备战 或 货币战争-备战-选择主角(拖拽已发出;转化成没成由调用方下一帧
    analyze_screen 确认)。
    副作用:被拖的角色离队,不可逆;这个备战阶段的转化机会用掉,白厄头顶的可转化标记消失。

    注意事项:
    - 只在读屏结果 ``phainon_convert_ready`` 为 true 时调用:标记不在时,这一拖会变成两个角色换位置;
    - 白厄必须站在上阵的前排或后排(坐在备战席时没有可转化标记);被拖的角色可以从备战席、前排、
      后排任一处拖,拖到白厄卡片中心即可;
    - 本 op 不记账、不写回执:调用前先 analyze_screen 认出画面并看清槽位,调用后再读屏对账。

    :param src_domain: 被拖角色所在的位置域:'bench' 备战席 / 'front' 前排 / 'back' 后排;别的值构造 op
        时报错、零拖拽。
    :param src_slot: 被拖角色在该域的物理槽位,1 基(备战席 1 到 9,前排 1 到 4,后排 1 到后排格数);
        越界或不是整数时构造 op 报错、零拖拽。
    :param dst_domain: 白厄所在的排:'front' 前排 / 'back' 后排(白厄要站在上阵的前排或后排);别的值
        构造 op 时报错、零拖拽。
    :param dst_slot: 白厄在该排的物理槽位,1 基(前排 1 到 4,后排 1 到后排格数);越界或不是整数时
        构造 op 报错、零拖拽。
    :param hover_seconds: 鼠标停在白厄卡片上多久再松手(秒),缺省 5.0;取值范围 0 到 30 之间(不含 0、含 30),
        范围外的值构造 op 时报错。
    :param back_slot_count: 后排格数 6 到 9,被拖角色在后排或白厄在后排时才用;不传时取对局状态里
        后排格数的读数,没有读数时带原因失败、零拖拽;传了 6 到 9 以外的值构造 op 时报错。
    :param force_unknown: 起点或终点是未知格(有东西但认不出)时是否照常执行,缺省 False。起点或终点
        是未知格(对局状态里那一格是未知格)时,构造 op 就被拒绝,报错里写着「是未知格」;换一个格子,
        或等下一帧认出来再调。自己看过画面、确定这一格是什么的,带上 ``force_unknown=True`` 就照常
        执行;本 op 不记账,没有要记的账,状态文案以「强制执行(目标是未知格);」开头。直接调用时
        写在外层 ``args`` 里,没有 ``param`` 这一层(例:``args={'src_domain': 'bench',
        'src_slot': 6, 'dst_domain': 'front', 'dst_slot': 2, 'force_unknown': True}``)。
    """

    def __init__(self, ctx: SrContext, src_domain: str, src_slot: int,
                 dst_domain: str, dst_slot: int,
                 hover_seconds: float = DEFAULT_HOVER_SECONDS,
                 back_slot_count: int | None = None,
                 force_unknown: bool = False):
        _reject_caller_fixable(ctx, src_domain, src_slot, dst_domain, dst_slot,
                               hover_seconds, back_slot_count, force_unknown)
        CwOperation.__init__(self, ctx, op_name='拖角色给白厄',
                             need_check_game_win=False)
        self.src_domain: str = src_domain
        self.src_slot: int = src_slot
        self.dst_domain: str = dst_domain
        self.dst_slot: int = dst_slot
        self.hover_seconds: float = hover_seconds
        self.back_slot_count: int | None = back_slot_count
        self.force_unknown: bool = force_unknown

    @operation_node(name='拖角色给白厄', is_start_node=True)
    def run(self) -> OperationRoundResult:
        """入口认画面 → 两张卡片的中心按槽位号从画面档取(零截图找卡)→ 角色拖拽原语(到位定住)→ 固定等待。
        参数不合法在构造 op 时拒绝;画面档缺 area(点表为空)时,取点函数 ``domain_slot_point`` 在节点里
        抛「越界」的 AssertionError,零拖拽。
        """
        screen = self.last_screenshot
        name = self.check_and_update_current_screen(
            screen, screen_name_list=list(_ENTRY_SCREENS))
        if name not in _ENTRY_SCREENS:
            return self.round_fail(status=f'不在备战画面(识别={name!r}),零拖拽')
        back_slot_count = self.back_slot_count
        if 'back' in (self.src_domain, self.dst_domain) and back_slot_count is None:
            gs = game_state_from_ctx(self.ctx)
            back_slot_count = None if gs is None else observed_back_slot_count(gs)
            if back_slot_count is None:
                return self.round_fail_back_layout_unready('CwFeedPhainon')
        src = domain_slot_point(self.ctx, self.src_domain, int(self.src_slot),
                                back_slot_count, 'CwFeedPhainon')
        dst = domain_slot_point(self.ctx, self.dst_domain, int(self.dst_slot),
                                back_slot_count, 'CwFeedPhainon')
        drag_char_guarded(self, self.ctx, src, dst, hold=self.hover_seconds)
        time.sleep(FEED_POST_WAIT_S)   # 等转化动画(固定时长,非判效)
        return self.round_success(
            status=forced_unknown_status(
                self,
                f'已把 {self.src_domain}-{self.src_slot} 拖到白厄'
                f'({self.dst_domain}-{self.dst_slot})身上,停住 {self.hover_seconds} 秒后松手'
                '(机械发出,零判效;转化成没成看下一帧 phainon_convert_ready)'),
            data={'start': (src.x, src.y), 'end': (dst.x, dst.y),
                  'hover_seconds': self.hover_seconds},
            wait=0)
