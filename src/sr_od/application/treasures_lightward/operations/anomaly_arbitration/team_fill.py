"""异相仲裁骑士编队屏填人:三支队伍(每行一支,每支 4 人)按名单一次全部填满,不点「确认」。
填人算法走行槽位公共件(operations/row_slot_fill.py):一键清空(按钮 +
「队伍N」标记复验,先于选行)→ 行选中(点该行第一个空槽)→ 整页批量点卡。
起点 = 异相仲裁-编队屏;终点 = 同一画面(三行已按名单填入)。
官方规则:重新编队会重置那一关的挑战进度——已有骑士通关时不要用本操作单元。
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
from sr_od.application.treasures_lightward.obs.tl_team_common import read_left_tab
from sr_od.application.treasures_lightward.operations.row_slot_fill import (
    RowSlotFillMixin,
    RowSlotFillSpec,
)
from sr_od.operations.sr_operation import SrOperation

if TYPE_CHECKING:

    from sr_od.context.sr_context import SrContext

_AA_TEAM_SCREEN: str = '异相仲裁-编队'

#: 「切换角色列表」页签点击的连点上限(三步统一写法):点击后返回的等待不计
#: 节点重试预算,页签切不过去时到上限转失败
_TAB_CLICK_LIMIT: int = 6

#: 骑士编队屏的行槽位填人配置(设计见 `docs/develop/sr_od/application/treasures_lightward/design.md` §9)。
#: fmt 含 {slot}:点该行第一个空槽(「点有人的槽 = 移出队伍」,实机证实;
#: 四槽独立建档)。这一屏的选人列表恒可见,「展开选人列表」守卫在实机上
#: 不会触发,保留为通用防线。
_KNIGHT_FILL_SPEC: RowSlotFillSpec = RowSlotFillSpec(
    screen_name=_AA_TEAM_SCREEN,
    title_anchors=('标题-异相仲裁行', '标题-编队行', '行标题-骑士一'),
    row_slot_area_fmt='行{row}槽位头像-{slot}',
    trash_area='按钮-清空编队',
    list_open_area='列表-角色列表页签',
)

#: 遍历取证截图目录(与末日幻影填人同一套逐页取证;.debug 已 gitignore)。
_DIAG_SHOT_DIR: Path = Path(os_utils.get_work_dir()) / '.debug' / 'temp' / 'aa_fill_diag'


class TlAaFillKnightTeams(RowSlotFillMixin, SrOperation):
    """异相仲裁骑士编队屏按名单填满三支队伍(每行一支,每支 4 人),不点「确认」。
    起点:异相仲裁-编队屏;终点:同一画面,三行已按名单填入。
    副作用:编队屏上原有的队伍会被清空重填。已经有骑士通关时不要用:重填会重置那一关的挑战进度。
    退出编队屏会丢弃填入的内容;不消耗任何游戏资源。

    :param ctx: 上下文
    :param team_names: 按骑士行序的 12 个角色中文名,前 4 人是骑士（一）的队伍;角色互不相同;与脸库识别名一致
    """

    def __init__(self, ctx: SrContext, team_names: list[str]):
        SrOperation.__init__(self, ctx, op_name='异相仲裁 骑士编队填人')
        if len(team_names) != 12:
            raise ValueError(
                f'异相仲裁骑士需 12 人(三行×4): {len(team_names)}')
        if len(set(team_names)) != len(team_names):
            raise ValueError(f'异相仲裁骑士角色须互不相同: {team_names}')
        per_row = 4
        teams = [
            team_names[i:i + per_row]
            for i in range(0, len(team_names), per_row)
        ]
        for names in teams:
            for name in names:
                if next((c for c in self.ctx.character_service.characters if c.cn == name), None) is None:
                    raise ValueError(
                        f'未知角色名: {name} (须为角色中文名,与脸库识别名一致)')
        self._init_row_slot_fill(_KNIGHT_FILL_SPEC, teams)
        self._tab_clicks: int = 0  #: 「切换角色列表」本轮已点次数(切过去后清零)

    def handle_init(self) -> None:
        """每次 execute 前重置跨轮点击计数(操作可重复使用)。"""
        self._tab_clicks = 0

    def _diag_shot(self, tag: str) -> None:
        """每轮列表扫描落一张当前帧(逐页截图取证,与末日幻影填人同一套):
        「目标找不到」时区分「列表没遍历到那页」与「该页识别漏卡」。"""
        self._shot_seq += 1
        safe_tag = re.sub(r'[\\/:*?"<>|]', '_', tag)
        path = _DIAG_SHOT_DIR / f'{self._shot_seq:03d}_{safe_tag}.png'
        path.parent.mkdir(parents=True, exist_ok=True)
        cv2_utils.save_image(self.last_screenshot, path)
        log.info('AA遍历截图: %s', path.name)

    @operation_node(name='切换角色列表', is_start_node=True, node_max_retry_times=12)
    def _switch_tab(self) -> OperationRoundResult:
        """确认在骑士编队屏(三个判定锚全中,否则显式失败)并把左侧页签切到「角色列表」。

        三步统一写法:先验页签已是「角色列表」就通过;再查连点上限;最后点
        「tab-角色列表」(不传 until,到达验证由下一轮本节点开头完成)。"""
        screen = self.last_screenshot
        for anchor in _KNIGHT_FILL_SPEC.title_anchors:
            if not self.round_by_find_area(screen, _AA_TEAM_SCREEN, anchor).is_success:
                return self.round_fail(f'不在{_AA_TEAM_SCREEN}(前置:选关点骑士入口)')
        if read_left_tab(self.ctx, screen, screen_name=_AA_TEAM_SCREEN) == '角色列表':
            return self.round_success(wait=0.5)
        if self._tab_clicks >= _TAB_CLICK_LIMIT:
            return self.round_fail(
                f'点了 {self._tab_clicks} 次 tab-角色列表，'
                f'{_AA_TEAM_SCREEN} 左侧页签没有切到角色列表')
        result = self.round_by_find_and_click_area(
            screen, _AA_TEAM_SCREEN, 'tab-角色列表',
            pre_delay=0.3, success_wait=0, retry_wait=0.5,
        )
        if result.is_success:
            self._tab_clicks += 1
            return self.round_wait(f'已点 tab-角色列表({self._tab_clicks})', wait=1)
        return result

    @node_from(from_name='切换角色列表')
    @operation_node(name='清空编队')
    def _clear_teams(self) -> OperationRoundResult:
        """一键清空三行(公共件入口,无条件点一次垃圾桶,恒一次成功);
        清空有没有生效,到填充循环里按「队伍N」标记复验(未清净时重按垃圾桶)。"""
        return self.clear_row_slot_teams()

    @node_from(from_name='清空编队')
    @operation_node(name='填充循环', node_max_retry_times=160)
    def _fill_loop(self) -> OperationRoundResult:
        """填人循环(公共件一轮:清空防线 → 行选中(点第一个空槽) → 列表展开守卫 → 整页批量点卡)。"""
        return self.fill_row_slot_round()
