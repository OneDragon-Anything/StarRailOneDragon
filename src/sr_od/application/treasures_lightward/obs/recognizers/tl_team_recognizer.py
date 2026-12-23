"""忘却之庭-编队画面额外识别器(per-screen recognizer)。

``analyze_screen`` 精准命中「忘却之庭-编队」后,框架按 ``screen_name`` 查表调用本识别器,
把编队画面的结构化领域事实(关卡名 / 环境效果 / 挑战目标 / 左侧激活 tab / 右侧两队伍槽
成员 / 左侧列表内容)塞进 ``extras``。识别算法、阈值标定与歧义策略见
:mod:`sr_od.application.treasures_lightward.obs.tl_team_obs`(纯读,并发安全)。
"""
from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING

from one_dragon.base.screen.screen_recognizer import ScreenRecognizer
from sr_od.application.treasures_lightward.obs.tl_team_obs import (
    SCREEN_NAME,
    collect_tl_team_info,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.screen.screen_info import ScreenInfo
    from sr_od.context.sr_context import SrContext


class TlTeamRecognizer(ScreenRecognizer):
    """忘却之庭-编队画面额外识别器。"""

    screen_name: str = SCREEN_NAME

    extras_doc: dict[str, str] = {
        'stage_name': '右上关卡名(如 物竞天择其一);读不到 None',
        'environment_text': '环境效果全文(本期记忆紊流文本,与选关画面紊流弹窗同文)',
        'star_targets': '挑战目标行 list(满星条件,通常 3 行);读不到时是 null,'
                        '不是空列表(读区没建档时也是 null)',
        'left_tab': '左侧激活 tab(角色列表|预设编队);判不出 None',
        'nodes': '节点列表 list[NodeInfo](每元素 {node_idx,weaknesses,members};'
                 '每队伍行=一节点,数量实读——混忆常规 2 节点,星启 3 节点)。术语定案见 skill '
                 'sr-od-treasures-lightward references/gameplay.md「关卡结构术语」:编队屏一行 = '
                 '关卡的一段战斗(节点,游戏内行标签/节点结算页显式「节点N」);波(第N波)是节点内'
                 '一场战斗的敌人批次,两者不同层级。锚没读到 nodes 是 null,不是空列表;'
                 'weaknesses=该节点敌人弱点属性名list(左右序;'
                 '元素图标按色相分道找连通块定元素,物理走白色道),'
                 '一个弱点图标都没读出来是 null;'
                 'members=该节点当前编队 4 元素按槽位序,'
                 '每元素 {char,confident,candidates,empty}:empty=true 这一格是空的'
                 '(读区没建档裁片拿不到时也是 true,分不开,拿不准看图),false 格子里有东西、'
                 '认没认出看 char 和 confident(没认出 char 是 null,头像模板没加载时也是 false);'
                 '这一行的槽位没读到 members 是 null',
        'character_grid': '角色列表 tab:可见网格 list[GridCell](元素 {row,col,guess};row/col 0 基,'
                          '4 列×可见 4 行,滚动后需多帧);非该 tab 为 null;'
                          '读不到时是 null,不是空列表(读区没建档时也是 null)',
        'preset_teams': '预设编队 tab:队伍组 list[PresetTeam](元素 {team_idx,members};team_idx 1 基从上到下,'
                        'members=4 成员绑组);非该 tab 为 null;卡内小头像歧义率高,以 candidates 为准;'
                        '读不到时是 null,不是空列表(读区没建档时也是 null)',
    }

    def recognize(
        self,
        ctx: SrContext,
        image: MatLike,
        screen_info: ScreenInfo,   # noqa: ARG002  本识别器经 screen_loader 读 area,未直接用入参
    ) -> dict | None:
        """读编队画面结构化事实 → dict;字段含义见 ``extras_doc``。"""
        result = asdict(collect_tl_team_info(ctx, image))
        if not result['nodes']:
            result['nodes'] = None
        else:
            for node in result['nodes']:
                if not node['weaknesses']:
                    node['weaknesses'] = None
                if not node['members']:
                    node['members'] = None
        for key in ('star_targets', 'character_grid', 'preset_teams'):
            if result[key] == []:
                result[key] = None
        return result
