"""末日幻影完整挑战(组合 op):编队选人 → 终焉公理装配 → 前往挑战 → 节点战斗推进(前进+秘技+开战) → 最终结算 → 返回选关。
拆分为多个可独立 ``run_operation`` 的 op,按职责拆文件(本文件 = 组合入口 + re-export)::class:`team_fill.TlAsTeamFillOp` 编队选人;:class:`buff_equip.TlAsAxiomEquipOp` 终焉公理装配;:class:`battle.TlAsBattleOp` 节点战斗推进;:class:`battle_exit.TlAsBattleExitOp` 退出当前节点战斗/结算(弃赛/换队场景);:class:`TlApocalypticShadowChallengeOp` 为组合入口(入口多态 → 选人 → 装配 → 前往挑战 → 战斗推进 → 返回选关)。
前置:``GotoTreasuresLightward(ctx, mode='apocalyptic_shadow')`` 到末日幻影选关屏(mode 收 TLMode
的四个值字符串之一:'forgotten_hall' / 'pure_fiction' / 'apocalyptic_shadow' / 'anomaly_arbitration';
成员名(如 'APOCALYPTIC_SHADOW')不认,构造时报错);难度选择不在本 op 内(自动化默认打当前可打的最高难度——3 星通关最高难度视同通关全部前置难度,奖励由「快速通关」弹窗补发)。
战斗以「剩余行动值」计分,行动值耗尽 = 低分结算,不视为失败流程;编队交互细节(槽位展开态点击语义、逐个移除清空、简报横幅自动关闭等)见各子 op docstring。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.treasures_lightward.obs.tl_team_common import (
    get_area_center_point,
)
from sr_od.application.treasures_lightward.operations.apocalyptic_shadow.battle import (
    TlAsBattleOp,
)
from sr_od.application.treasures_lightward.operations.apocalyptic_shadow.battle_exit import (
    TlAsBattleExitOp,
)
from sr_od.application.treasures_lightward.operations.apocalyptic_shadow.buff_equip import (
    TlAsAxiomEquipOp,
)
from sr_od.application.treasures_lightward.operations.apocalyptic_shadow.team_fill import (
    TlAsTeamFillOp,
)
from sr_od.operations.sr_operation import SrOperation

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from sr_od.context.sr_context import SrContext

_SELECT_SCREEN: str = '末日幻影-选关'
_TEAM_SCREEN: str = '末日幻影-编队'
_BANNER_SCREEN: str = '末日幻影-首领简报'
_BOSS_INFO_SCREEN: str = '末日幻影-首领信息'
_RESULT_SCREEN: str = '末日幻影-节点结算'
_MEDAL_SCREEN: str = '末日幻影-限时通关勋章'
_NODE_SCREEN: str = '忘却之庭-节点画面'

#: 首领信息页每个翻页按钮的连点上限:点击后返回的等待不计节点重试预算,
#: 按钮一直在、点了没反应时会无限点下去,到了上限转失败
_BOSS_INFO_CLICK_LIMIT: int = 6

#: 勋章页点面板外空白的连点上限:同上,页面一直在(点了没关掉)时到上限转失败
_MEDAL_CLOSE_CLICK_LIMIT: int = 6

__all__ = [
    'TlAsTeamFillOp',
    'TlAsAxiomEquipOp',
    'TlAsBattleOp',
    'TlAsBattleExitOp',
    'TlApocalypticShadowChallengeOp',
]


class TlApocalypticShadowChallengeOp(SrOperation):
    """末日幻影完整挑战(组合 op):选人 → 装配 buff → 前往挑战 → 战斗推进 → 返回选关。
    起点:末日幻影-选关画面(目标关卡已选中);终点:选关画面(挑战完成)。"""

    STATUS_SUCCESS: ClassVar[str] = '挑战成功'

    def __init__(self, ctx: SrContext, team_names: list[str],
                 buff_slots: tuple[int, ...] | list[int] = (1, 1)):
        """
        Args:
            team_names: 按行(节点)顺序拼接的角色中文名列表,8 人(2 行×4,
                双节点 01-03)或 12 人(3 行×4,星启 04);与脸库识别名一致,
                行 1 = 节点一队伍,以此类推。队伍须避开带警告标记的角色
                (命途/养成警告,如当期试用角色)——此类角色可落位,但「前往
                挑战」校验不通过(点击无反应)。
            buff_slots: 每行装配的终焉公理增益序号(1 基;增益名称随期轮换,
                按卡片位置选择)。2 项 = 双节点,3 项 = 星启。默认全 1。
        """
        SrOperation.__init__(self, ctx, op_name='末日幻影 挑战')
        self.fill_op = TlAsTeamFillOp(ctx, team_names)
        self.equip_op = TlAsAxiomEquipOp(ctx, buff_slots)
        self.battle_op = TlAsBattleOp(ctx)
        self._boss_info_clicks: dict[str, int] = {
            '按钮-前往编队': 0, '按钮-下一步': 0}  #: 首领信息页各翻页按钮的已点次数(键 = 区域名)
        self._medal_close_clicks: int = 0  #: 勋章页「区域-面板外空白点击」的已点次数

    @operation_node(name='进入编队屏', is_start_node=True, node_max_retry_times=10)
    def _enter_team(self) -> OperationRoundResult:
        """从选关屏进编队屏;已在编队屏则直接通过。

        选关屏入口按钮随难度状态变形:未通关难度 = 中央「前往挑战」大按钮;
        已通关难度 = 节点分数卡下的「重新挑战」(两态同屏,前者消失)。
        没挑战过的难度点「前往挑战」先到首领信息页,返回 BOSS_INFO 交给「首领信息翻页」。
        首领简报横幅可见 = 挑战已发起(编队满员态进编队屏游戏会自动弹简报),
        返回 BANNER_UP 直连战斗推进,跳过填充/装配。节点画面(左栏「查看详情」)
        可见 = 挑战进行中,返回 BATTLE_ONGOING 直连战斗推进。"""
        screen = self.last_screenshot
        if (self.round_by_find_area(screen, _TEAM_SCREEN, '标题-末日幻影行').is_success
                and self.round_by_find_area(screen, _TEAM_SCREEN, '标题-编队行').is_success):
            # 难度与目标人数匹配校验(星启 04 三行/双节点 01-03 两行,由
            # read_team_nodes 锚行数实读)——不匹配在填充防御处显式失败
            return self.round_success()
        if self.check_and_update_current_screen(
                screen, screen_name_list=[_BOSS_INFO_SCREEN]) == _BOSS_INFO_SCREEN:
            return self.round_success('BOSS_INFO', wait=0)
        if self.round_by_find_area(screen, _BANNER_SCREEN, '提示-点击空白处关闭').is_success:
            return self.round_success('BANNER_UP')
        if self.round_by_find_area(screen, _NODE_SCREEN, '面板-查看详情').is_success:
            return self.round_success('BATTLE_ONGOING')
        if self.round_by_find_area(
                screen, _SELECT_SCREEN, '按钮-更换编队确认').is_success:
            self.ctx.controller.click(
                get_area_center_point(self.ctx, _SELECT_SCREEN, '按钮-更换编队确认'),
                press_time=0.15)
            return self.round_retry('确认更换编队弹窗', wait=2.5)
        if self.round_by_find_area(screen, _SELECT_SCREEN, '按钮-更换编队').is_success:
            self.ctx.controller.click(
                get_area_center_point(self.ctx, _SELECT_SCREEN, '按钮-更换编队'),
                press_time=0.15)
            return self.round_retry('选关屏点更换编队', wait=2.5)
        if self.round_by_find_area(screen, _SELECT_SCREEN, '按钮-重新挑战').is_success:
            self.ctx.controller.click(
                get_area_center_point(self.ctx, _SELECT_SCREEN, '按钮-重新挑战'),
                press_time=0.15)
            return self.round_retry('选关屏点重新挑战', wait=2.5)
        if self.round_by_find_area(screen, _SELECT_SCREEN, '按钮-前往挑战').is_success:
            self.ctx.controller.click(
                get_area_center_point(self.ctx, _SELECT_SCREEN, '按钮-前往挑战'),
                press_time=0.15)
            return self.round_retry('选关屏点前往挑战', wait=2.5)
        return self.round_retry('画面异常(既非选关屏也非编队屏)', wait=1.5)

    @node_from(from_name='进入编队屏', status='BOSS_INFO')
    @operation_node(name='首领信息翻页', node_max_retry_times=8)
    def _turn_boss_info(self) -> OperationRoundResult:
        """翻首领信息页到编队屏:先认编队屏(唯一的成功出口),再认出首领信息页才找按钮点;
        两个翻页按钮各数各的(星启两页「下一步」共用一个计数),点完一律留在本节点。"""
        screen = self.last_screenshot
        if self.check_and_update_current_screen(
                screen, screen_name_list=[_TEAM_SCREEN]) == _TEAM_SCREEN:
            return self.round_success(wait=2)
        # 编队屏右下的「前往挑战」落在「按钮-前往编队」的矩形里,不先认出首领信息页会误点
        if self.check_and_update_current_screen(
                screen, screen_name_list=[_BOSS_INFO_SCREEN]) != _BOSS_INFO_SCREEN:
            return self.round_retry('没认出末日幻影-首领信息，不点翻页按钮', wait=1.5)
        for area_name in ('按钮-前往编队', '按钮-下一步'):
            if self.round_by_find_area(screen, _BOSS_INFO_SCREEN, area_name).is_success:
                return self._click_boss_info_button(screen, area_name)
        return self.round_retry('首领信息页上没找到翻页按钮', wait=1.5)

    def _click_boss_info_button(
        self, screen: MatLike, area_name: str,
    ) -> OperationRoundResult:
        """点首领信息页的一个翻页按钮:先查这个按钮的连点上限,没到才点;
        点击成功返回等待并计数,到没到编队屏由节点开头验。"""
        clicked = self._boss_info_clicks[area_name]
        if clicked >= _BOSS_INFO_CLICK_LIMIT:
            return self.round_fail(
                f'点了 {clicked} 次 {area_name}，'
                f'{_TEAM_SCREEN} 的标题-末日幻影行、标题-编队行没有同时出现')
        result = self.round_by_find_and_click_area(
            screen, _BOSS_INFO_SCREEN, area_name,
            pre_delay=0.5, success_wait=0, retry_wait=2,
        )
        if result.is_success:
            self._boss_info_clicks[area_name] = clicked + 1
            return self.round_wait(f'已点 {area_name}({clicked + 1})', wait=2)
        return result

    @node_from(from_name='进入编队屏')
    @node_from(from_name='首领信息翻页')
    @operation_node(name='编队选人', node_max_retry_times=8)
    def _fill(self) -> OperationRoundResult:
        """组合 :class:`TlAsTeamFillOp`(清空 + 填 8 人,落位回验驱动)。"""
        op_result = self.fill_op.execute()
        return self.round_by_op_result(op_result)

    @node_from(from_name='编队选人')
    @operation_node(name='终焉公理装配', node_max_retry_times=8)
    def _equip(self) -> OperationRoundResult:
        """组合 :class:`TlAsAxiomEquipOp`(两行圆圈 → 弹窗选卡 → 装配效果)。"""
        op_result = self.equip_op.execute()
        return self.round_by_op_result(op_result)

    @node_from(from_name='终焉公理装配')
    @operation_node(name='前往挑战', node_max_retry_times=10)
    def _start(self) -> OperationRoundResult:
        """点「前往挑战」→ 到达验证:首领简报横幅或节点画面出现。

        简报横幅不点击会在数秒内自动关闭进入节点画面,两种到达态都认;
        修改已挑战编队会先弹「更换编队确认」(与选关屏同名弹窗同构)。"""
        screen = self.last_screenshot
        if self.round_by_find_area(screen, _BANNER_SCREEN, '文本-首领特性').is_success:
            return self.round_success()
        if self.round_by_find_area(screen, _NODE_SCREEN, '面板-查看详情').is_success:
            return self.round_success()
        if self.round_by_find_area(
                screen, _SELECT_SCREEN, '按钮-更换编队确认').is_success:
            self.ctx.controller.click(
                get_area_center_point(self.ctx, _SELECT_SCREEN, '按钮-更换编队确认'),
                press_time=0.15)
            return self.round_retry('确认更换编队弹窗', wait=2.5)
        if self.round_by_find_area(screen, _TEAM_SCREEN, '按钮-前往挑战').is_success:
            # 点击位 = 编队屏实测点击区(area「点击-前往挑战」);其文本识别区
            # 偏宽,中心与实测点击位不同,点击区独立建档
            self.ctx.controller.click(
                get_area_center_point(self.ctx, _TEAM_SCREEN, '点击-前往挑战'),
                press_time=0.15)
            return self.round_retry('点击前往挑战', wait=2.5)
        return self.round_retry('画面异常(不在编队屏也未见简报)', wait=1.5)

    @node_from(from_name='前往挑战')
    @node_from(from_name='进入编队屏', status='BANNER_UP')
    @node_from(from_name='进入编队屏', status='BATTLE_ONGOING')
    @operation_node(name='战斗推进', node_max_retry_times=8)
    def _battle(self) -> OperationRoundResult:
        """组合 :class:`TlAsBattleOp`(简报 → 秘技开战 → 战斗 → 结算推进)。"""
        op_result = self.battle_op.execute()
        return self.round_by_op_result(op_result)

    @node_from(from_name='战斗推进', status=TlAsBattleOp.STATUS_DONE)
    @operation_node(name='返回选关', node_max_retry_times=12)
    def _click_back(self) -> OperationRoundResult:
        """最终结算点「返回末日幻影」已在战斗推进内点击;本节点处理限时通关
        勋章说明页与快速通关奖励弹窗 → 选关屏。

        星启模式首次通关后,战斗推进点「返回末日幻影」时游戏先弹「限时通关
        勋章」说明页盖在最终结算页上:认出它就点面板外空白关闭(三步统一写法,
        到达证据 = 勋章页的识别标志消失,连点上限见 _MEDAL_CLOSE_CLICK_LIMIT),
        关掉后下层是最终结算页,继续等「返回末日幻影」。3 星通关最高难度时
        游戏弹「快速通关」补发前置难度奖励(确认 + 一层「点击空白处关闭」
        提示),两步都处理后到达选关屏。"""
        screen = self.last_screenshot
        if self.round_by_find_area(
                screen, _MEDAL_SCREEN, '文本-获得限时通关勋章').is_success:
            if self._medal_close_clicks >= _MEDAL_CLOSE_CLICK_LIMIT:
                return self.round_fail(
                    f'点了 {self._medal_close_clicks} 次 区域-面板外空白点击，'
                    f'{_MEDAL_SCREEN} 的 文本-获得限时通关勋章 仍在')
            clicked = self.ctx.controller.click(
                get_area_center_point(self.ctx, _MEDAL_SCREEN, '区域-面板外空白点击'),
                press_time=0.15)
            if not clicked:
                return self.round_retry('点击勋章页空白失败', wait=1.5)
            self._medal_close_clicks += 1
            return self.round_wait(
                f'关闭限时通关勋章页({self._medal_close_clicks})', wait=2)
        if self.round_by_find_area(screen, _SELECT_SCREEN, '标题-末日幻影行').is_success:
            return self.round_success(TlApocalypticShadowChallengeOp.STATUS_SUCCESS)
        if self.round_by_find_area(
                screen, _SELECT_SCREEN, 'AFTER_BATTLE_QUICK_PASS_CONFIRM').is_success:
            self.ctx.controller.click(
                get_area_center_point(
                    self.ctx, _SELECT_SCREEN, 'AFTER_BATTLE_QUICK_PASS_CONFIRM'),
                press_time=0.15)
            return self.round_wait('领取快速通关奖励', wait=2)
        click = self.round_by_find_and_click_area(
            screen, _RESULT_SCREEN, '按钮-返回末日幻影', success_wait=2)
        if click.is_success:
            return self.round_wait('返回末日幻影中', wait=2)
        return self.round_retry('等待返回按钮', wait=1.5)


def __debug():
    ctx = SrContext()
    ctx.init_by_config()
    ctx.run_context.start_running()
    op = TlApocalypticShadowChallengeOp(
        ctx,
        ['姬子•启行', '瓦尔特', '知更鸟', '丹恒•腾荒', '黄泉', '卡芙卡', '黑天鹅', '灵砂'],
        (3, 3),
    )
    op.execute()


if __name__ == '__main__':
    __debug()
