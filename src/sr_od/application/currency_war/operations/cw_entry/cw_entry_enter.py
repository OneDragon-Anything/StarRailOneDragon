from typing import ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_obs_core import CW_BLANK_CLICK_RECT
from sr_od.application.currency_war.operations.cw_entry.cw_entry_start import (
    try_handle_entry_popups,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.context.sr_context import SrContext
from sr_od.interastral_peace_guide.guid_choose_tab import GuideChooseTab
from sr_od.interastral_peace_guide.open_guide import GuideOpen


class CwEntryEnter(CwOperation):
    """从大世界进入「货币战争」大厅。
    起点:大世界;终点:货币战争大厅(弹窗守卫自动处理沿途一次性弹窗)。
    路径:打开指南(星际和平指南)→ 旷宇纷争 TAB → (货币战争分类默认选中)→ 前往参与
    → 关一次性弹窗(「点击空白处关闭」类 / 版本公告轮播,见 wait_lobby)→ 货币战争大厅。
    repo guide_data / screen_info 尚无货币战争,故 TAB 用现有「星际和平指南-TAB-旷宇纷争」area,
    其余用 OCR 点击(非 GuideTransport)。
    """

    LOBBY_SCREEN: ClassVar[str] = '货币战争-大厅'

    STATUS_AT_LOBBY: ClassVar[str] = '已在货币战争大厅'

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='进入货币战争')

    @operation_node(name='打开指南', is_start_node=True)
    def open_guide(self) -> OperationRoundResult:
        op = GuideOpen(self.ctx)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='打开指南')
    @operation_node(name='选择旷宇纷争TAB')
    def choose_tab(self) -> OperationRoundResult:
        tab = self.ctx.guide_data.best_match_tab_by_name('旷宇纷争')
        if tab is None:
            return self.round_fail(status='指南数据无「旷宇纷争」TAB')
        op = GuideChooseTab(self.ctx, tab)
        return self.round_by_op_result(op.execute())

    @node_from(from_name='选择旷宇纷争TAB')
    @operation_node(name='前往参与')
    def enter(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # success_wait 给点击落地 + 跳转加载留时间
        result = self.round_by_ocr_and_click(screen, '前往参与', retry_wait=1, success_wait=2)
        if result.is_success:
            return result
        # 「前往参与」不在画面 ≠ 失败:可能已传送到入口/加载中,交 wait_lobby 分流
        # (它含指南页重点击/按 F/弹窗消化/大厅成功全部分支,到不了由其节点预算兜底)。
        log.info('[cw-entry] 「前往参与」不在画面(可能已传送/加载中)→ 交等待大厅节点分流')
        return self.round_success(status='前往参与不在画面,交下游分流')

    @node_from(from_name='前往参与')
    @operation_node(name='关闭弹窗并等待大厅', node_max_retry_times=30)
    def wait_lobby(self) -> OperationRoundResult:
        screen = self.last_screenshot

        # 入口链弹窗守卫(序位见 cw_entry_start.ENTRY_POPUP_GUARDS):弹窗可盖在
        # 指南页/入口任意一帧,不先接住则下方各分支全部落空,节点预算耗尽。
        popup = try_handle_entry_popups(self, screen)
        if popup is not None:
            return popup

        # 到达大厅判定:左上角玩法名标题「货币战争」area(大厅独有锚)。
        # 不用赛季名作锚——赛季名每赛季必漂移,玩法名跨赛季稳定。
        # 不用「开始「货币战争」」——会与旷宇纷争页「货币战争」分类文本 LCS 误匹配。
        if self.round_by_find_area(screen, CwEntryEnter.LOBBY_SCREEN, '标识-玩法名').is_success:
            log.info('[cw-entry] 到达货币战争大厅')
            return self.round_success(CwEntryEnter.STATUS_AT_LOBBY)

        # 传送确认框(地图点传送后偶发「是否传送至附近」):点确认。
        # ⚠️ 须先于地图传送分支:确认框文案含「传送」二字,顺序颠倒会在
        # 确认框上误点句中「传送」词(非按钮)。
        if self.round_by_ocr(screen, '传送至附近', lcs_percent=0.7).is_success:
            log.info('[cw-entry] 传送确认框 → 确认')
            self.round_by_ocr_and_click(screen, '确认', success_wait=4,
                                        retry_wait=1)
            # round_retry 非 success:传送落地只是中转,终点仍是大厅
            return self.round_retry('已确认传送', wait=4)

        # 任务面板「前往」后的传送地图(导航/大地图):点「传送」传到任务点,
        # 落地后由下方 F 分支进大厅。
        # ⚠️ 须先于下方任务面板分支:地图帧也有「停止追踪」,顺序颠倒会误入任务面板分支空转。
        if self.round_by_ocr(screen, '传送', lcs_percent=0.7).is_success:
            log.info('[cw-entry] 传送地图 → 点「传送」')
            self.round_by_ocr_and_click(screen, '传送', success_wait=4,
                                        retry_wait=2)
            # 用 round_retry 不用 success:传送只是中转,success 会提前结束整个 op,F 分支跑不到。
            return self.round_retry('已点传送,等待落地', wait=5)

        # 新手关未完成时,旷宇纷争页「前往参与」改为弹出任务面板(不再直接传送)。
        # 面板含「货币战争」字样且无「前往参与」,不接住会误触下方 F 分支死循环(面板不响应 F)。
        # 锚 =「停止追踪」(与地图右下按钮共有,故本分支必须排在地图分支之后)。
        if self.round_by_ocr(screen, '停止追踪', lcs_percent=0.7).is_success:
            log.info('[cw-entry] v4.7 新手任务面板 → 点「前往」走地图传送链')
            # 纯定位点 area 中心:按钮文案随追踪态在 前往/开始追踪 间切换,
            # find_and_click 按建档文本匹配会恒 miss;面板已由「停止追踪」锚确认,
            # 不靠按钮文案复核。
            self.round_by_click_area('任务', '按钮-开始追踪',
                                     pre_delay=0.3, success_wait=3)
            return self.round_retry('任务面板已点前往', wait=2)

        # 仍在指南页(上个节点点击没落地)→ 重点击「前往参与」;不接住则无分支命中死循环重试。
        # lcs_percent=0.7 的依据:任务追踪文本「请前往匹诺康尼…」与「前往参与」
        # 在默认阈值假阳性,0.7 拒该假阳性且容忍按钮一字形变。
        if self.round_by_ocr(screen, '前往参与', lcs_percent=0.7).is_success:
            return self.round_by_ocr_and_click(screen, '前往参与', success_wait=2)

        # 「点击空白处关闭」类弹窗(如新内容解禁)→ 点空白;lcs 0.8 拒
        # 「点击空白处继续」互串(5/7≈0.71 过默认),容忍 1 字误读(6/7≈0.86)
        if self.round_by_ocr(screen, '点击空白处关闭',
                             lcs_percent=0.8).is_success:
            self.ctx.controller.click(CW_BLANK_CLICK_RECT.center)
            return self.round_retry(wait=1)

        # 游戏级版本公告弹窗可盖在入口流程任意画面(待机自动弹出):第 2 页点「关闭」,第 1 页点右箭头翻页,
        # round_retry 逐帧重识别,点掉后由上方各分支接管。
        # 项目禁键输入,公告关闭全程走 screen_info 点击,不用 ESC。
        if self.round_by_find_area(screen, '版本公告轮播', '标识-贪饕侵蚀').is_success:
            if self.round_by_find_area(screen, '版本公告轮播', '按钮-关闭').is_success:
                self.round_by_find_and_click_area(screen, '版本公告轮播', '按钮-关闭')
            else:
                self.round_by_click_area('版本公告轮播', '按钮-下一页')
            return self.round_retry('版本公告轮播', wait=1)

        # 「前往参与」把角色传送到朝露公馆入口附近(大世界旷野),需按 F(交互)进货币战争大厅。
        # 判定:画面有「货币战争」(入口交互提示)且不在指南页(无「前往参与」)→ 按 F。
        # lcs_percent=0.7 同上(防「请前往匹诺康尼…」任务追踪假阳性饿死本分支)。
        if (self.round_by_ocr(screen, '货币战争', lcs_percent=0.7).is_success
                and not self.round_by_ocr(screen, '前往参与', lcs_percent=0.7).is_success):
            log.info('[cw-entry] 朝露公馆入口(传送后)→ 按 F(交互)进货币战争大厅')
            self.ctx.controller.btn_tap(self.ctx.controller.game_config.key_interact)
            return self.round_retry(wait=2)

        # 加载中或未知态 → 继续等
        return self.round_retry(wait=1)
