"""末日幻影编队选人:清空编队 + 按目标填 8/12 人(落位回验/整页批量驱动)。
关键交互:点击已在编队中的角色 = 将其移除;列表识别锚驱动,页签名集合判到底;
星启走行槽位填人公共件(整页批量点卡,不逐人回验,见 operations/row_slot_fill.py)。
起点 = 末日幻影-编队屏;终点 = 编队屏(已填满)。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils import cv2_utils, os_utils
from one_dragon.utils.log_utils import log
from sr_od.application.treasures_lightward.obs.tl_team_obs import (
    AnchorCell,
    read_character_cells_by_level,
    read_team_nodes,
)
from sr_od.application.treasures_lightward.operations.row_slot_fill import (
    RowSlotFillMixin,
    RowSlotFillSpec,
)
from sr_od.operations.sr_operation import SrOperation

if TYPE_CHECKING:

    from one_dragon.base.geometry.point import Point
    from sr_od.context.sr_context import SrContext

_TEAM_SCREEN: str = '末日幻影-编队'

#: 星启(难度04,三节点)的行槽位填人配置:交互坐标建档在 screen_info「末日幻影-编队」(04- 前缀 area)。
_ARC_FILL_SPEC: RowSlotFillSpec = RowSlotFillSpec(
    screen_name=_TEAM_SCREEN,
    title_anchors=('标题-末日幻影行', '标题-编队行'),
    row_slot_area_fmt='04-行{row}槽位1',
    trash_area='04-垃圾桶',
    list_open_area='列表-角色列表页签',
)

#: 双节点(8 人)的配置:仅守卫路径的行推进兜底会用 row_slot_area_fmt,
#: 清空/页签两个取值双节点路径不用,按同屏现值补齐保字段完整。
_TWO_NODE_FILL_SPEC: RowSlotFillSpec = RowSlotFillSpec(
    screen_name=_TEAM_SCREEN,
    title_anchors=('标题-末日幻影行', '标题-编队行'),
    row_slot_area_fmt='槽位{row}头像-1',
    trash_area='04-垃圾桶',
    list_open_area='列表-角色列表页签',
)

#: 遍历取证截图目录(.debug 已 gitignore;每次填充运行覆盖式新建序号文件)。
_DIAG_SHOT_DIR: Path = Path(os_utils.get_work_dir()) / '.debug' / 'temp' / 'as_fill_diag'


class TlAsTeamFillOp(RowSlotFillMixin, SrOperation):
    """编队选人:清空两行 + 按目标填 8 人(或星启 12 人)。
    起点:末日幻影-编队屏;终点:编队屏(目标队伍已填)。"""

    def __init__(self, ctx: SrContext, team_names: list[str]):
        SrOperation.__init__(self, ctx, op_name='末日幻影 编队选人')
        if len(team_names) not in (8, 12):
            raise ValueError(f'末日幻影需 8 人(双节点)或 12 人(星启三节点): {len(team_names)}')
        if len(set(team_names)) != len(team_names):
            raise ValueError(f'末日幻影角色须互不相同: {team_names}')
        per_row = 4
        self._arc_mode: bool = len(team_names) == 12  #: 星启三节点布局(坐标/清空/回验分派)
        self.teams: list[list[str]] = [
            team_names[i:i + per_row]
            for i in range(0, len(team_names), per_row)
        ]
        for names in self.teams:
            for name in names:
                if next((c for c in self.ctx.character_service.characters if c.cn == name), None) is None:
                    raise ValueError(f'未知角色名: {name}')
        self._init_row_slot_fill(
            _ARC_FILL_SPEC if self._arc_mode else _TWO_NODE_FILL_SPEC, self.teams)

    def _diag_shot(self, tag: str) -> None:
        """每轮列表扫描落一张当前帧(逐页截图取证):
        「目标找不到」时区分「列表没遍历到那页」与「该页识别漏卡」。"""
        self._shot_seq += 1
        safe_tag = re.sub(r'[\\/:*?"<>|]', '_', tag)
        path = _DIAG_SHOT_DIR / f'{self._shot_seq:03d}_{safe_tag}.png'
        path.parent.mkdir(parents=True, exist_ok=True)
        cv2_utils.save_image(self.last_screenshot, path)
        log.info('AS遍历截图: %s', path.name)

    @operation_node(name='清空编队', is_start_node=True, node_max_retry_times=24)
    def _clear_teams(self) -> OperationRoundResult:
        """确认在编队屏并清空两行(点已入队槽位逐个移除)。

        AS 垃圾桶无清空功能;移除语义依赖列表展开态(见模块 docstring),
        本节点按实读行成员驱动,每轮点一个目标槽位,由回验收敛;
        星启走公共件一键全清(按钮一键清空 + 填充循环里按「队伍N」标记复验)。"""
        screen = self.last_screenshot
        if not (self.round_by_find_area(screen, _TEAM_SCREEN, '标题-末日幻影行').is_success
                and self.round_by_find_area(screen, _TEAM_SCREEN, '标题-编队行').is_success):
            return self.round_fail('不在末日幻影编队屏(前置:选关点前往挑战)')
        if self._arc_mode:
            return self.clear_row_slot_teams()
        nodes = read_team_nodes(self.ctx, screen, screen_name=_TEAM_SCREEN)
        if not nodes:
            # 锚未读到 = 降级空列表,不等于编队已空(弹窗遮挡锚行会走到这);
            # 误判已空会跳过清队,行满导致填充死循环
            return self.round_retry('节点锚未读到(画面遮挡?),重读', wait=1.5)
        list_open = self.round_by_find_area(
            screen, _TEAM_SCREEN, '列表-角色列表页签').is_success

        # 找第一个有成员的槽位(行 0 基、槽 0 基)
        target: tuple[int, int] | None = None
        for r, node in enumerate(nodes):
            for s, member in enumerate(node.members):
                if member.char or member.candidates:
                    target = (r, s)
                    break
            if target is not None:
                break
        if target is None:
            return self.round_success('编队已空', wait=1)

        r, s = target
        point = self._area_center(f'槽位{r + 1}头像-{s + 1}')
        self.ctx.controller.click(point, press_time=0.15)
        log.info('AS清空: 点行%d槽%d (列表展开=%s)', r + 1, s + 1, list_open)
        # 展开态且该行为选中行 = 移除;否则本点击只做展开/收起,下一轮实读继续
        return self.round_wait(f'点行{r + 1}槽{s + 1}', wait=1.2)

    @node_from(from_name='清空编队')
    @operation_node(name='填充循环', node_max_retry_times=160)
    def _fill_loop(self) -> OperationRoundResult:
        """逐行填充:星启 = 公共件整页批量(见 fill_row_slot_round);
        双节点 = 行成员名字匹配回验 + 逐人找卡。"""
        if self._arc_mode:
            return self.fill_row_slot_round()

        image = self.last_screenshot
        if self._row_idx >= len(self.teams):
            return self.round_success('填充完成', wait=1)

        nodes_probe = read_team_nodes(self.ctx, image, screen_name=_TEAM_SCREEN)
        if not nodes_probe:
            return self.round_retry('节点锚未读到(画面遮挡?),重读', wait=1.5)
        if len(nodes_probe) != len(self.teams):
            return self.round_fail(
                f'编队屏节点数 {len(nodes_probe)} 与队伍数 {len(self.teams)} 不符:'
                f'请让选关屏选中的难度与目标角色数匹配(8 人=01-03,12 人=星启)')

        row_no = self._row_idx + 1
        if self._char_idx >= len(self.teams[self._row_idx]):
            # 游标越界守卫(双节点逐人推进不会越界,_advance_row 对两者都安全)
            return self._advance_row(row_no)
        target = self.teams[self._row_idx][self._char_idx]
        row_slot_point = self._row_slot_point(row_no)

        # 展开态判定用「角色列表」页签(展开态独有锚)。角色卡识别在展开动画帧会
        # 整帧空识别,据此判收起态会误点收起箭头(收起态该坐标 = 关闭编队屏),流程发散。
        list_open = self.round_by_find_area(
            image, _TEAM_SCREEN, '列表-角色列表页签').is_success

        # 行选中守卫(双节点):点目标行槽位 → 复验展开收敛:收起态点 = 展开+选中;
        # 展开态目标行已选中 = 空槽无操作;展开态点他行 = 仅收起列表,下轮再点。
        if not self._row_selected:
            if self._awaiting_expand:
                if list_open:
                    self._row_selected = True
                    self._need_top = True
                    self._awaiting_expand = False
                    return self.round_wait(f'行 {row_no} 展开复验通过', wait=0.5)
                self.ctx.controller.click(row_slot_point, press_time=0.15)
                return self.round_wait(f'选中行 {row_no}(重试)', wait=1.5)
            self.ctx.controller.click(row_slot_point, press_time=0.15)
            self._awaiting_expand = True
            return self.round_wait(f'选中行 {row_no}(待展开复验)', wait=1.5)

        # 找卡:逐人找卡 + 落位回验。
        cells = read_character_cells_by_level(self.ctx, image)
        self._diag_shot(
            f'行{row_no}找{target}_stagnation{self._down_stagnation}')

        nodes = read_team_nodes(self.ctx, image, screen_name=_TEAM_SCREEN)
        if not nodes:
            # 锚未读到的降级空列表不可当「成员为空」用(会误判落位失败死循环点卡)
            return self.round_retry('落位回验锚未读到,重读', wait=1.5)
        row_members = nodes[row_no - 1].members if len(nodes) >= row_no else []
        members_dbg = [f'{m.char or "?"}[{"|".join(n for n, _ in m.candidates)}]'
                       for m in row_members]
        log.info('AS填充回验: 行%d 成员=%s 目标=%s', row_no, members_dbg, target)
        if self._member_has(row_members, target):
            log.info('AS填充: 行%d %s 已落位', row_no, target)
            return self._advance_after_hit(target, row_no)
        return self._seek_and_click(cells, target, row_no)

    def _seek_and_click(self, cells: list[AnchorCell], target: str,
                        row_no: int) -> OperationRoundResult:
        """双节点找卡:回顶守卫 → 当前页找目标 → 点卡 → 无匹配翻页。"""
        if self._need_top:
            return self._return_to_top()

        # 名字精确匹配:变体卡(丹恒•腾荒/姬子•启行)是独立角色,前缀/分隔符
        # 模糊匹配会把不同角色误当目标——队伍名必须给列表卡的全名。
        hit: AnchorCell | None = None
        for cell in cells:
            if target in self._cell_names(cell):
                hit = cell
                break
        if hit is not None:
            self.ctx.controller.click(hit.center, press_time=0.15)
            log.info('AS填充: 行%d 点 %s', row_no, target)
            return self.round_wait(f'点击 {target}', wait=1)
        return self._page_down(cells, target, row_no)

    def _advance_after_hit(self, target: str, row_no: int) -> OperationRoundResult:
        """落位推进游标(仅双节点):行内下一角色 → 跨行(点右上收起箭头)
        → 全部完成。星启走 fill_row_slot_round 的批量推进,不经此方法。"""
        self._char_idx += 1
        self._need_top = True
        if self._char_idx >= 4:
            self._char_idx = 0
            self._row_idx += 1
            self._row_selected = False
            if self._row_idx < len(self.teams):
                self._click_area_center(_TEAM_SCREEN, '按钮-收起列表')
                return self.round_wait(f'行 {row_no} 填充完成,切下一行', wait=1.2)
            return self.round_success('填充完成', wait=1)
        return self.round_wait(f'{target} 已落位', wait=0.8)

    def _row_slot_point(self, row_no: int) -> Point:
        """行槽位 1 点击点,仅双节点路径用(星启路径在公共件按 spec 取):
        从 screen_info area 读 rect 中心(坐标单一真相源)。"""
        return self._area_center(f'槽位{row_no}头像-1')

    @staticmethod
    def _member_has(members: list, name: str) -> bool:
        """落位回验:成员的置信名或候选集含目标名即算落位。"""
        for m in members:
            if m.char == name:
                return True
            if any(n == name for n, _ in m.candidates):
                return True
        return False
