"""行槽位编队屏的填人公共件:选中行 → 清空防线 → 整页批量点卡。

交互模型(实机):点某一行的空槽位选中该行;点左侧角色卡,角色进该行第一个空槽,
卡上出现「队伍N」标记;点有人的槽位会把那个人移出队伍。
算法出处 = operations/apocalyptic_shadow/team_fill.py(抽取前原实现,五条刻画
测试随抽取搬进 test_row_slot_fill.py 当回归闸,断言不改)。
宿主与取值配置:末日幻星星启(TlAsTeamFillOp) / 异相仲裁骑士编队屏(TlAaFillKnightTeams)。
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.geometry.point import Point
from one_dragon.base.geometry.rectangle import Rect
from one_dragon.utils.log_utils import log
from sr_od.application.treasures_lightward.obs.tl_team_obs import (
    AnchorCell,
    read_character_cells_by_level,
    read_team_nodes,
)
from sr_od.application.treasures_lightward.operations.team_list_scroll import (
    page_sig,
    return_to_top,
)

if TYPE_CHECKING:

    from cv2.typing import MatLike

    from one_dragon.base.operation.operation_round_result import OperationRoundResult

#: 「选中目标行」「展开选人列表」两处连点上限:点击后返回的等待不计节点重试
#: 预算(wait 会清零重试计数),槽位点不动(列表展开不了)时到上限转失败
_ROW_SLOT_CLICK_LIMIT: int = 6

#: 列表滚动带按行吸附,拖距与位移非线性:320px ≈ 滚 1 行(相邻页重叠 3 行,
#: 重叠 ≥2 行才防漏扫——可视区首尾各有一行裁切盲区,重叠不足时边界行识别失败即永久漏扫)。
#: 慢拖 0.5s 无惯性过冲(快拖触发惯性跳页,禁用);吸附档位与本机鼠标 DPI/速度相关,换机需重标。
_SCROLL_FROM: Point = Point(300, 850)
_SCROLL_TO: Point = Point(300, 530)
_SCROLL_DURATION: float = 0.5


@dataclass(frozen=True)
class RowSlotFillSpec:
    """一张行槽位编队屏的取值配置(设计 details/anomaly-arbitration.md §5.1)。
    两个宿主的差别只在五个取值,算法共用。"""

    screen_name: str
    """编队屏画面名;槽位/清空/页签区域和「区域-角色网格」都在这个画面档里"""

    title_anchors: tuple[str, ...]
    """在这个编队屏的判定锚,全部对上才算在"""

    row_slot_area_fmt: str
    """点哪里选中一行;{row} 是行号,从 1 数"""

    trash_area: str
    """一键清空的按钮"""

    list_open_area: str
    """选人列表看得见的判定区域"""


class RowSlotFillMixin:
    """行槽位编队屏填人算法混入类:不是 Operation 子类,不进 MCP 操作单元清单。

    宿主 = Operation 子类,须提供 ctx / last_screenshot / round_* 返回方法 /
    _diag_shot(遍历取证截图,由宿主自己实现,本类只调用)。
    用法:宿主构造函数调 ``_init_row_slot_fill(spec, teams)`` 建状态,
    清空节点调 ``clear_row_slot_teams()``,填充循环节点调 ``fill_row_slot_round()``。
    """

    #: 「队伍N」标记匹配:须「队伍」紧跟数字(双保险第二道)。
    _TEAM_TAG_PAT: ClassVar[re.Pattern] = re.compile(r'^队伍\s*\d')

    #: 「队伍N」标记识别区 = 列表展开态的角色卡区(x 40-600 / y 190-970)。
    #: 限定区域是第一道防线:顶部横幅「队伍发生变动…」(右侧节点卡区)与
    #: boss 卡区文字天然排除在裁片外;数字后缀正则为第二道。
    #: 坐标写死欠账:同时服务多个画面,与「坐标只放画面档」不合(迭代任务 11.6)。
    _TEAM_TAG_ZONE: ClassVar[tuple[int, int, int, int]] = (40, 190, 600, 970)

    def _init_row_slot_fill(self, spec: RowSlotFillSpec, teams: list[list[str]]) -> None:
        """建填人循环的全部状态字段(宿主构造函数调用)。"""
        self._fill_spec: RowSlotFillSpec = spec
        self.teams: list[list[str]] = teams
        self._row_idx: int = 0            #: 当前填充的行(0 基)
        self._char_idx: int = 0           #: 当前行填到第几个(0 基)
        self._row_selected: bool = False  #: 目标行已选中(点卡前置守卫)
        self._awaiting_expand: bool = False  #: 已点槽位等待列表展开复验
        self._need_top: bool = True       #: 下一步需先滚回列表顶部
        self._down_stagnation: int = 0    #: 向下翻页停滞计数
        self._seen_sigs: set[str] = set() #: 本次搜索已见页签集合(到底判定)
        self._last_seek_sig: str = ''     #: 上一轮扫描页签名(新页首帧判定)
        self._shot_seq: int = 0           #: 遍历取证截图序号(运行内递增)
        self._slot_cleared: bool = False  #: 清空已验证(列表卡无「队伍N」标记)
        self._select_row_clicks: int = 0  #: 「选中目标行」本轮已点次数(选中通过或切行清零)
        self._expand_clicks: int = 0      #: 「展开选人列表」本轮已点次数(列表恢复或切行清零)

    def clear_row_slot_teams(self) -> OperationRoundResult:
        """无条件点一次清空按钮(一键全清,不做标记计数判定)。

        清空有没有生效,到填人循环里用「队伍N」标记的数量再验。"""
        spec = self._fill_spec
        self._click_area_center(spec.screen_name, spec.trash_area)
        return self.round_success('已按清空编队', wait=2)

    def fill_row_slot_round(self) -> OperationRoundResult:
        """填人循环的一轮:锚行校验 → 行选中守卫 → 列表展开守卫 → 清空防线 →
        读当前页角色卡 → 整页批量点卡(见 _arc_fill_round)。"""
        spec = self._fill_spec
        image = self.last_screenshot
        if self._row_idx >= len(self.teams):
            return self.round_success('填充完成', wait=1)

        nodes_probe = read_team_nodes(self.ctx, image, screen_name=spec.screen_name)
        if not nodes_probe:
            # 锚未读到 = 降级空列表,不等于编队已空(弹窗遮挡锚行会走到这)
            return self.round_retry('节点锚未读到(画面遮挡?),重读', wait=1.5)
        if len(nodes_probe) != len(self.teams):
            return self.round_fail(
                f'{spec.screen_name} 节点行数 {len(nodes_probe)} '
                f'与队伍数 {len(self.teams)} 不符')

        row_no = self._row_idx + 1
        if self._char_idx >= len(self.teams[self._row_idx]):
            # 批量点卡一轮可能点完整行,游标越界 = 行完成待推进
            return self._advance_row(row_no)
        target = self.teams[self._row_idx][self._char_idx]
        row_slot_point = self._area_center(
            spec.row_slot_area_fmt.format(row=row_no))

        # 展开态判定用「角色列表」页签(展开态独有锚)。角色卡识别在展开动画帧会
        # 整帧空识别,据此判收起态会误点收起箭头(收起态该坐标 = 关闭编队屏),流程发散。
        list_open = self.round_by_find_area(
            image, spec.screen_name, spec.list_open_area).is_success

        # 行选中守卫:清空后全部槽位为空,点任何行槽位都无移除风险,
        # 统一「点目标行槽位 → 复验展开」收敛:收起态点 = 展开+选中;展开态目标行
        # 已选中 = 空槽无操作;展开态点他行 = 仅收起列表,下轮再点。
        # 三步统一写法(先验/查上限/才点):首轮必点一次(列表可能本已展开但选中的
        # 是别的行);列表一直展开不了时到连点上限转失败,不再点第 7 次。
        if not self._row_selected:
            if self._awaiting_expand:
                if list_open:
                    self._row_selected = True
                    self._need_top = True
                    self._awaiting_expand = False
                    self._select_row_clicks = 0
                    return self.round_wait(f'行 {row_no} 展开复验通过', wait=0.5)
                if self._select_row_clicks >= _ROW_SLOT_CLICK_LIMIT:
                    return self.round_fail(
                        f'点了 {self._select_row_clicks} 次 行{row_no}槽位，'
                        f'{spec.screen_name} 的 {spec.list_open_area} 没有出现')
                self.ctx.controller.click(row_slot_point, press_time=0.15)
                self._select_row_clicks += 1
                return self.round_wait(f'选中行 {row_no}(重试)', wait=1.5)
            self.ctx.controller.click(row_slot_point, press_time=0.15)
            self._select_row_clicks += 1
            self._awaiting_expand = True
            return self.round_wait(f'选中行 {row_no}(待展开复验)', wait=1.5)

        # 回验与找卡都依赖列表展开(「队伍N」标记在列表卡上,收起态列表
        # 不可见 → 标记恒 0、找卡空识别,双向死循环)——收起态先点目标行槽位
        # 展开(收起态语义 = 展开+选中,不移除角色)。三步统一写法同上。
        if not list_open:
            if self._expand_clicks >= _ROW_SLOT_CLICK_LIMIT:
                return self.round_fail(
                    f'点了 {self._expand_clicks} 次 行{row_no}槽位，'
                    f'{spec.screen_name} 的 {spec.list_open_area} 没有出现')
            self.ctx.controller.click(row_slot_point, press_time=0.15)
            self._expand_clicks += 1
            return self.round_wait('展开列表(回验/找卡前置)', wait=1.5)
        self._expand_clicks = 0

        # 清空防线:垃圾桶点击无到达验证(无弹窗反馈、槽位判空在此布局不可用),
        # 清空失败会带着残留编队填充——已入队卡的找卡排除会让目标「找不到」死路。
        # 用列表卡「队伍N」标记计数验证:标记 >0 = 未清空,重按垃圾桶直至列表无标记。
        if not self._slot_cleared:
            tags = self._team_tag_boxes(image)
            if tags:
                self._click_area_center(spec.screen_name, spec.trash_area)
                return self.round_retry(
                    f'编队未清空(列表仍有{len(tags)}个队伍标记),重按垃圾桶', wait=2)
            self._slot_cleared = True
            return self.round_wait('清空验证通过(列表无队伍标记)', wait=0.5)

        # 找卡 = 整页批量(不逐人回验,点击位置由识别给出,点对即落位)
        cells = read_character_cells_by_level(
            self.ctx, image, screen_name=spec.screen_name)
        self._diag_shot(
            f'行{row_no}找{target}_stagnation{self._down_stagnation}')
        return self._arc_fill_round(image, cells, row_no)

    def _return_to_top(self) -> OperationRoundResult:
        """回顶并验证到位(共用 team_list_scroll.return_to_top)。"""
        result = return_to_top(self)
        if not result.at_top:
            return self.round_fail(f'回列表顶部未验证到位({result.summary()})')
        self._need_top = False
        self._down_stagnation = 0
        self._seen_sigs = set()
        self._last_seek_sig = ''
        return self.round_wait(f'回列表顶部(已验证,{result.summary()})', wait=1)

    def _page_down(self, cells: list[AnchorCell], target: str,
                   row_no: int) -> OperationRoundResult:
        """当前页无目标:页签停滞判定 + 向下翻页(同页 4 次 = 到底 = fail)。"""
        sig = self._page_sig(cells)
        if not sig:
            # 空识别帧(滚动未停/展开动画)不参与停滞计数——快回顶后的首帧
            # 常撞滚动余动,烧光停滞预算会把「没读完」误判成「到底」
            return self.round_wait('列表识别未就绪,不计停滞', wait=1.5)
        log.info('行槽位填充诊断: 找 %s 行%d stagnation=%d 页签=%s',
                 target, row_no, self._down_stagnation, sig[:80])
        if sig in self._seen_sigs:
            self._down_stagnation += 1
        else:
            self._down_stagnation = 0
            self._seen_sigs.add(sig)
        if self._down_stagnation >= 4:
            return self.round_fail(f'列表到底未找到 {target}')
        self._last_seek_sig = ''
        self.ctx.controller.drag_to(
            _SCROLL_TO, start=_SCROLL_FROM, duration=_SCROLL_DURATION)
        return self.round_wait('向下翻页', wait=2)

    @staticmethod
    def _page_sig(cells: list[AnchorCell]) -> str:
        """当前页签名(可见格识别名集合,用于翻页到底判定)。"""
        return page_sig(cells)

    def _advance_row(self, row_no: int) -> OperationRoundResult:
        """行完成推进:游标复位 + 点下一行槽位(收起+重选中,由行守卫
        复验展开);两处连点计数随切行清零;最后一行 = 填充完成。"""
        self._char_idx = 0
        self._row_idx += 1
        self._row_selected = False
        self._need_top = True
        self._select_row_clicks = 0
        self._expand_clicks = 0
        if self._row_idx < len(self.teams):
            self._click_area_center(
                self._fill_spec.screen_name,
                self._fill_spec.row_slot_area_fmt.format(row=self._row_idx + 1))
            return self.round_wait(f'行 {row_no} 填充完成,切下一行', wait=1.2)
        return self.round_success('填充完成', wait=1)

    def _area_center(self, area_name: str) -> Point:
        """本屏某 area 的 rect 中心(坐标单一真相源在 screen_info)。"""
        rect = self.ctx.screen_loader.get_area(
            self._fill_spec.screen_name, area_name).rect
        return Point((rect.x1 + rect.x2) // 2, (rect.y1 + rect.y2) // 2)

    def _click_area_center(self, screen_name: str, area_name: str) -> None:
        """按建档 rect 中心点击(纯定位区;坐标单一真相源在 screen_info)。"""
        area = self.ctx.screen_loader.get_area(screen_name, area_name)
        rect = area.rect
        self.ctx.controller.click(
            Point((rect.x1 + rect.x2) // 2, (rect.y1 + rect.y2) // 2), press_time=0.15)

    def _team_tag_boxes(self, image: MatLike) -> list[Point]:
        """列表卡区内全部「队伍N」标记框中心(全图坐标;裁片结果加区域偏移)。"""
        x1, y1, x2, y2 = self._TEAM_TAG_ZONE
        results = self.ctx.ocr_service.get_ocr_result_list(
            image=image[y1:y2, x1:x2])
        return [
            Point(x1 + r.x + r.w / 2, y1 + r.y + r.h / 2)
            for r in results if self._TEAM_TAG_PAT.match((r.data or '').strip())
        ]

    @staticmethod
    def _point_in_rect(p: Point, rect: Rect) -> bool:
        """点是否在矩形内(闭边界)。"""
        return rect.x1 <= p.x <= rect.x2 and rect.y1 <= p.y <= rect.y2

    def _arc_fill_round(self, image: MatLike, cells: list[AnchorCell],
                        row_no: int) -> OperationRoundResult:
        """行槽位整页批量填人单轮(不逐人回验,点击位置由识别给出,点对即落位)。
        点卡顺序必须严格跟随队伍序:列表卡点击落进当前选中行首个空槽,跳名点击会把人落进前面目标的槽位错位。
        带标记的卡绝不点击:点已入队角色的卡会把人移出队伍;队首目标只剩带标记命中 = 已入队,跳过游标不点。"""
        tag_centers = self._team_tag_boxes(image)

        def badged(cell: AnchorCell) -> bool:
            return cell.rect is not None and any(
                self._point_in_rect(p, cell.rect) for p in tag_centers)

        def find_cell(name: str) -> list[AnchorCell]:
            """该名字在本页的全部命中(置信命中排前)。"""
            hits = [c for c in cells if name in self._cell_names(c)]
            hits.sort(key=lambda c: c.guess.char != name)
            return hits

        # ① 搜索前置:回列表顶部(探拖并验证到顶,见 _return_to_top)
        if self._need_top:
            return self._return_to_top()

        # ② 队首目标只剩带标记命中 = 已入队,跳过游标不点(点 = 移出)
        row_targets = self.teams[self._row_idx]
        while self._char_idx < len(row_targets):
            head_hits = find_cell(row_targets[self._char_idx])
            if not head_hits or not all(badged(c) for c in head_hits):
                break
            log.info('行槽位填充: 行%d %s 已带标记,跳过', row_no,
                     row_targets[self._char_idx])
            self._char_idx += 1

        # ③ 行完成 → 切下一行 / 全部完成
        if self._char_idx >= len(row_targets):
            return self._advance_row(row_no)

        # ④ 本页连续前缀段批量点卡(严格按队伍顺序)
        batch: list[AnchorCell] = []
        for name in row_targets[self._char_idx:]:
            hits = [c for c in find_cell(name) if not badged(c)]
            if not hits:
                break
            batch.append(hits[0])
        if batch:
            clicked: list[str] = []
            for cell in batch:
                self.ctx.controller.click(cell.center, press_time=0.15)
                clicked.append(row_targets[self._char_idx])
                self._char_idx += 1
                time.sleep(0.5)  #: 点击响应垫(选人点击瞬时生效,防连点丢帧)
            self._need_top = True
            log.info('行槽位填充: 行%d 点 %s', row_no, '、'.join(clicked))
            return self.round_wait(f'行{row_no} 点卡{len(batch)}人', wait=0.5)

        # ⑤ 本页无剩余目标前缀:首见页先原页重扫一轮再翻——「等级」锚 OCR
        # 单帧会漏卡(实机:目标所在页 16 格单帧只读出 14,目标格子不存在
        # → 前缀断 → 直接翻页会把目标页落在身后),重扫 = 重掷一次识别
        sig = self._page_sig(cells)
        if sig != self._last_seek_sig:
            self._last_seek_sig = sig
            return self.round_wait('本页重扫(锚漏卡重掷)', wait=1)
        return self._page_down(cells, row_targets[self._char_idx], row_no)

    @staticmethod
    def _cell_names(cell: AnchorCell) -> list[str]:
        """格子可判名字列表:置信名在前,候选第一名在后。"""
        names: list[str] = []
        if cell.guess.char:
            names.append(cell.guess.char)
        if cell.guess.candidates:
            names.append(cell.guess.candidates[0][0])
        return names
