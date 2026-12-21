import time

from cv2.typing import MatLike

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.base.screen.screen_utils import get_match_screen_name
from one_dragon.utils import cv2_utils
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war import cw_screen_state
from sr_od.application.currency_war.operations.cw_entry.cw_entry_exit import (
    GIVEUP_CONFIRM_SCREEN,
    MODE_ONGOING_SCREEN,
    CwEntryExit,
)
from sr_od.application.currency_war.operations.cw_entry.cw_entry_start import (
    try_handle_train_supply_popup,
)
from sr_od.application.sim_universe import sim_uni_screen_state
from sr_od.application.sim_universe.operations.bless.sim_uni_choose_bless import (
    SimUniChooseBless,
)
from sr_od.application.sim_universe.operations.bless.sim_uni_drop_bless import (
    SimUniDropBless,
)
from sr_od.application.sim_universe.operations.curio.sim_uni_choose_curio import (
    SimUniChooseCurio,
    SimUniDropCurio,
)
from sr_od.application.sim_universe.operations.sim_uni_event import SimUniEvent
from sr_od.application.sim_universe.operations.sim_uni_exit import SimUniExit
from sr_od.context.sr_context import SrContext
from sr_od.operations.interact.talk_interact import TalkInteract
from sr_od.operations.sr_operation import SrOperation
from sr_od.screen_state import common_screen_state

# NPC 对话态脱困用的「告别」类选项词表(LCS 高阈值匹配,防同屏其他选项误配)。
NPC_DIALOG_FAREWELL_WORDS: list[str] = ['告别', '离开', '再见']
NPC_DIALOG_FAREWELL_LCS: float = 0.7


class BackToNormalWorldPlus(SrOperation):
    """增强版返回大世界:从任意画面(含模拟宇宙/差分宇宙/货币战争等玩法内、
    对话、各面板弹窗、公告)逐层退出,确保落回大世界——用于应用结束后保证
    下一个应用有干净的起点。
    起点:任意可控画面;终点:大世界。
    """

    def __init__(self, ctx: SrContext):
        """
        :param ctx: 上下文
        """
        SrOperation.__init__(self, ctx, op_name=gt('返回普通大世界'))

    @operation_node(name='画面识别', node_max_retry_times=20, is_start_node=True)
    def check_screen(self) -> OperationRoundResult:
        screen = self.last_screenshot

        # 覆盖层/面板类分支必须在全屏分支之前:半屏面板旁边露出大世界背景时,
        # 「角色图标」等全屏特征会误命中导致误报 SUCCESS。
        # 点「暂离」:保进度退出,下次模拟宇宙 app 从进度续跑。
        result = self.round_by_find_area(screen, '模拟宇宙', '菜单-暂离')
        if result.is_success:
            self.round_by_find_and_click_area(screen, '模拟宇宙', '菜单-暂离')
            return self.round_retry('模拟宇宙-退出确认面板', wait=2)

        # 先看看左上角是否退出按钮
        result = self.round_by_find_area(screen, '模拟宇宙', '大世界返回按钮')
        if result.is_success:
            # 判断是否在模拟宇宙内
            sim_uni_level_type = sim_uni_screen_state.get_level_type(self.ctx, screen)
            if sim_uni_level_type is not None:
                return self.sim_uni_exit(False)

            # 如果有返回按钮 又不是在模拟宇宙 则就是在逐光捡金内
            result = self.round_by_find_and_click_area(screen, '模拟宇宙', '大世界返回按钮')
            if result.is_success:
                return self.round_wait(wait=1)

            # 都不在的话 暂时不支持返回大世界
            return self.round_fail('未支持的副本画面')

        # 在可以移动的画面 - 普通大世界
        result = self.round_by_find_area(screen, '大世界', '角色图标')
        if result.is_success:  # 右上角有角色图标
            # 检测弹窗 "点击空白处关闭" 弹窗不会遮挡角色图标 需要先关闭
            result = self.round_by_find_and_click_area(screen, '大世界', '点击空白处关闭')
            if result.is_success:
                return self.round_wait(wait=1)
            return self.round_success()

        # 手机菜单
        result = self.round_by_find_area(screen, '菜单', '开拓等级')
        if result.is_success:
            self.round_by_click_area('菜单', '右上角返回')
            return self.round_wait(wait=1)

        # 模拟宇宙内的画面
        sim_uni_state = sim_uni_screen_state.get_sim_uni_screen_state(
            self.ctx, screen,
            event=True,
            bless=True,
            drop_bless=True,
            curio=True,
            drop_curio=True
        )
        if sim_uni_state is not None:
            # region 差分宇宙4.0
            if sim_uni_state == sim_uni_screen_state.ScreenState.SELECT_STATION.value:  # 选择站点卡
                self.ctx.controller.click(Point(160, 343))  # 第一个
                time.sleep(0.2)
                self.ctx.controller.click(Point(1626, 939))  # 确认
                return self.round_wait(sim_uni_state, wait=2)
            if sim_uni_state == sim_uni_screen_state.ScreenState.SELECT_NEXT_STATION.value:  # 选择下一站
                self.ctx.controller.click(Point(867, 589))  # 中间偏左
                time.sleep(0.1)
                self.ctx.controller.click(Point(701, 589))  # 第一个
                time.sleep(0.1)
                self.ctx.controller.click(Point(1152, 969))  # 确认
                return self.round_wait(sim_uni_state, wait=3)
            if sim_uni_state == sim_uni_screen_state.ScreenState.CHOOSE_WILL_POWER.value:  # 选择奇迹
                self.ctx.controller.click(Point(867, 589))  # 中间偏左
                time.sleep(0.1)
                self.ctx.controller.click(Point(475, 483))  # 第一个
                time.sleep(0.1)
                self.ctx.controller.click(Point(953, 969))  # 确认
                return self.round_wait(sim_uni_state, wait=1)
            if sim_uni_state == sim_uni_screen_state.ScreenState.AHA_MASK.value:  # 选择面具
                self.ctx.controller.click(Point(314, 914))  # 第一个
                time.sleep(1)
                self.ctx.controller.click(Point(1576, 982))  # 确认
                return self.round_wait(sim_uni_state, wait=1)
            # endregion

            if sim_uni_state == sim_uni_screen_state.ScreenState.SIM_BLESS.value:
                return self.sim_uni_choose_bless()

            if sim_uni_state == sim_uni_screen_state.ScreenState.SIM_DROP_BLESS.value:
                return self.sim_uni_drop_bless()

            if sim_uni_state == sim_uni_screen_state.ScreenState.SIM_CURIOS.value:
                return self.sim_uni_choose_curio()

            if sim_uni_state == sim_uni_screen_state.ScreenState.SIM_DROP_CURIOS.value:
                return self.sim_uni_drop_curio()

            if sim_uni_state == sim_uni_screen_state.ScreenState.SIM_EVENT.value:
                return self.sim_uni_event()

        # 对话框 - 逐光捡金 退出确认
        result = self.round_by_find_and_click_area(screen, '逐光捡金', '退出对话框确认')
        if result.is_success:
            return self.round_wait(wait=5)

        # 列车补给 - 点底部提示行领取
        if common_screen_state.is_express_supply(self.ctx, screen):
            common_screen_state.claim_express_supply(self.ctx)
            return self.round_wait(wait=2)

        # 战斗中 点击右上角后出现的画面 需要需要退出
        battle_exit_area_list = [
            ('模拟宇宙', '终止战斗并结算'),  # 模拟宇宙
        ]
        for area in battle_exit_area_list:
            result = self.round_by_find_and_click_area(screen, area[0], area[1])
            if result.is_success:
                return self.round_wait(result.status, wait=1)

        # 战斗结束后 出现的退出关卡
        result = self.round_by_find_and_click_area(screen, '战斗画面', '退出关卡按钮')
        if result.is_success:
            return self.round_wait(result.status, wait=2)

        # 大世界-战斗失败:app 异常退出遗留的战败结算屏,无右上角返回按钮,
        # 唯一交互是「点击空白区域继续」→ 回各副本的战前画面,
        # 由本链既有分支或右上角返回兜底继续。
        result = self.round_by_find_area(screen, '大世界-战斗失败', '标题-战斗失败')
        if result.is_success:
            self.round_by_find_and_click_area(screen, '大世界-战斗失败', '点击空白区域继续')
            return self.round_retry('大世界-战斗失败', wait=2)

        # 货币战争-大厅:全屏 UI 叠在大世界场景上,前序分支全不命中,id_mark 精确命中
        # 即识别本画面 → 点右上角关闭 X 回大世界;也覆盖上局结束的残留态(开始按钮
        # 不响应点击,只有关闭 X 是真退出)。必须走 area 点击,拒绝裸坐标(邻点会误开攻略页)。
        result = self.round_by_find_area(screen, '货币战争-大厅', '标识-玩法名')
        if result.is_success:
            # 锁光标恢复态加固:机器重启后恢复进本 UI 时光标处于锁定态,不带 Alt 的点击全部落空;
            # 框架点击走 area.pc_alt(yml 未设即 False),故命中后取 area 中心显式 pc_alt=True 点击;
            # 自由光标下 Alt+点击无害。
            close_area = self.ctx.screen_loader.get_area('货币战争-大厅', '按钮-关闭')
            if close_area is not None:
                self.ctx.controller.click(close_area.center, pc_alt=True)
            return self.round_retry('货币战争-大厅', wait=2)

        # 货币战争图鉴族(数据银行及子页):整屏 UI 上方分支全不可见,兜底的右上角返回与
        # 图鉴返回箭头仅坐标相邻不构成返回链,须在此显式接管。五页返回箭头同位同模板,
        # 每轮点一下退一级(子页→数据银行→大厅→大世界);箭头被浮层盖住时不盲点,落回后续分支。
        codex_screen = get_match_screen_name(
            self.ctx, screen,
            screen_name_list=list(cw_screen_state.CODEX_STATE_SCREENS))
        if codex_screen is not None and self.round_by_find_area(
                screen, codex_screen, '按钮-返回').is_success:
            log.info('[返回普通大世界] 命中货币战争图鉴页 %s → 点右上返回箭头退回上级', codex_screen)
            back_area = self.ctx.screen_loader.get_area(codex_screen, '按钮-返回')
            if back_area is not None:
                self.ctx.controller.click(back_area.center, pc_alt=True)
            return self.round_retry(codex_screen, wait=2)

        # 货币战争挂起对局入口两屏(模式选择-进行中/结束结算确认弹窗):上一 app 中途死在
        # 挂起入口画面时在此处置。两屏在 cw_screen_state 大厅态白名单内(非对局中画面),
        # 下方对局中委托分支对它们不可见,须屏级显式点名;命中即委托退出 op,挂起局一律放弃结算。
        pending_screen = get_match_screen_name(
            self.ctx, screen,
            screen_name_list=[MODE_ONGOING_SCREEN, GIVEUP_CONFIRM_SCREEN])
        if pending_screen is not None:
            log.info('[返回普通大世界] 命中货币战争挂起对局入口 %s → 委托退出对局 op',
                     pending_screen)
            return self.cw_exit()

        # 货币战争对局中画面:孤儿对局(上一 CW app 被 stop 后残留的对局画面)不被任何
        # 既有分支认识,落兜底点右上角返回无效(CW 画面无此控件)会卡死,识别到即委托
        # 退出 op(CwEntryExit:放弃+结算 3 页回大厅,支持备战/战斗中/事件 overlay/结算全入口)。
        cw_match_screen = cw_screen_state.get_in_match_screen_name(self.ctx, screen)
        if cw_match_screen is not None:
            log.info('[返回普通大世界] 命中货币战争对局画面 %s → 委托退出对局 op', cw_match_screen)
            return self.cw_exit()

        # 列车补给每日弹窗:盖在大厅/大世界之上,无 X 关闭钮,点中央徽章领取;
        # 被白名单排除在 cw_screen_state 对局中判定之外,须在此单独接,
        # 不接住则其余分支全不命中落兜底死循环。
        popup_result = try_handle_train_supply_popup(self, screen)
        if popup_result is not None:
            return popup_result

        # 版本周期内第一次进无名勋礼先落整屏购买推广页:点「开启无名勋礼」是查看/继续
        # 语义,不会付费 → 等级加速说明弹窗(点弹窗内「点击空白处关闭」提示位关闭,
        # 点弹窗外无效)→ 主面板 → 点右上角关闭回菜单页,由既有「菜单」分支接管。
        result = self.round_by_find_area(screen, '无名勋礼-购买推广页', '按钮-开启无名勋礼')
        if result.is_success:
            self.round_by_find_and_click_area(screen, '无名勋礼-购买推广页', '按钮-开启无名勋礼')
            return self.round_retry('无名勋礼-购买推广页', wait=2)

        result = self.round_by_find_area(screen, '无名勋礼-等级加速弹窗', '标识-等级加速')
        if result.is_success:
            self.round_by_find_and_click_area(screen, '无名勋礼-等级加速弹窗', '按钮-点击空白处关闭')
            return self.round_retry('无名勋礼-等级加速弹窗', wait=2)

        result = self.round_by_find_area(screen, '无名勋礼', '标识-无名勋礼')
        if result.is_success:
            self.round_by_find_and_click_area(screen, '无名勋礼', '按钮-关闭')
            return self.round_retry('无名勋礼', wait=2)

        # 游戏级版本公告轮播:待机自动弹出、盖在任意画面上(非任何 app 触发)。两页轮播,
        # 第 1 页无任何出口(只有右箭头翻页),第 2 页底部中央出「关闭」钮;子态区分 =
        # 「按钮-关闭」可见与否:可见点关闭,否则点右箭头翻页。
        if self.round_by_find_area(screen, '版本公告轮播', '标识-贪饕侵蚀').is_success:
            if self.round_by_find_area(screen, '版本公告轮播', '按钮-关闭').is_success:
                self.round_by_find_and_click_area(screen, '版本公告轮播', '按钮-关闭')
            else:
                # 右箭头为纯图形无文字,area 只建 pc_rect(no_method 定位区),
                # round_by_click_area 直接点 area 中心,不做识别。
                self.round_by_click_area('版本公告轮播', '按钮-下一页')
            return self.round_retry('版本公告轮播', wait=1)

        # 对话态守卫:登录落点等活动摊位 NPC 对话态时,右上角图标全被对话 UI 遮蔽,
        # 兜底点击坐标与对话的隐藏按钮重叠,一点就收掉对话 UI 且键盘输入被吞,后续判断全乱;
        # 故兜底之前先检测对话态走脱困序,不命中才落回兜底。
        dialog_result = self.check_npc_dialog(screen)
        if dialog_result is not None:
            return dialog_result

        # 兜底是任何未知态的最后出口,必须按最坏光标态点:机器重启恢复进未知 UI 时光标
        # 可能锁定,不带 Alt 的点击全部落空;框架 round_by_click_area 用 area.pc_alt(默认
        # False),故取 area 中心显式 pc_alt=True 点击;自由光标下 Alt+点击无害。
        fallback_area = self.ctx.screen_loader.get_area('菜单', '右上角返回')
        if fallback_area is not None:
            self.ctx.controller.click(fallback_area.center, pc_alt=True)
        # 兜底分支必须用 round_retry(计入 node_max_retry_times)而非 round_wait:框架中
        # WAIT 不消耗 retry 且任何非 RETRY 结果会把 retry 清零,兜底点击无法改变画面时
        # 会无限循环;正常连续退多级菜单不受影响(每退一级命中其他分支,retry 被清零)。
        return self.round_retry('右上角返回', wait=1)

    def check_npc_dialog(self, screen: MatLike) -> OperationRoundResult | None:
        """
        对话态守卫：检测是否处于 NPC 对话态，是则走脱困序（推进/告别），否则返回 None 落回兜底。
        坐标复用 TalkInteract 的既有已验证常量（交谈交互区 + 空白推进点击点）；逐帧反应式无跨轮状态。
        「交互区有字」是弱证据不单独构成对话态（该区域是普通画面右侧面板文字的常落区，会误判）。
        :param screen: 游戏画面
        :return: 命中告别选项时返回对应的 round 结果；否则 None
        """
        part = cv2_utils.crop_image_only(screen, TalkInteract.INTERACT_RECT)

        farewell_map = self.ctx.ocr.match_words(
            part, words=NPC_DIALOG_FAREWELL_WORDS, lcs_percent=NPC_DIALOG_FAREWELL_LCS,
        )
        if len(farewell_map) > 0:
            # 采集钩子(临时,对话态建档后整段删除):守卫首次实证命中时留截图样本,
            # 供 od-dev-screen-onboarding 离线核对选项词表/坐标。
            self.save_screenshot(prefix='npc_dialog_guard')
            log.info('[对话态守卫] 命中告别类选项 %s,点击退出对话', list(farewell_map.keys()))
            for r in farewell_map.values():
                to_click: Point = r.max.center + TalkInteract.INTERACT_RECT.left_top
                # 与 TalkInteract 同款:先移上去停留再点,提高选项选中稳定性
                self.ctx.controller.mouse_move(to_click)
                time.sleep(0.1)
                if self.ctx.controller.click(press_time=0.1, pc_alt=True):
                    return self.round_wait('对话态-告别', wait=1)

        # 无告别词:交互区文字不构成对话态证据(run 46 大厅误判根因),返回 None 落回原兜底。
        return None

    def cw_exit(self) -> OperationRoundResult:
        """委托货币战争退出对局 op。成功=已回货币战争大厅(该 op 的唯一成功出口)→ round_wait
        让下一轮逐帧重识别,由「货币战争-大厅」分支点右上角关闭 X 接管;失败(如对局画面
        不识别)→ round_retry 保留在分支内重试(计入节点 retry 预算,有界 FAIL 不永动)。
        """
        op = CwEntryExit(self.ctx)
        op_result = op.execute()
        if op_result.success:
            return self.round_wait(wait=1)
        else:
            return self.round_retry(wait=1)

    def sim_uni_exit(self, is_in_x: bool) -> OperationRoundResult:
        op = SimUniExit(self.ctx, is_in_x, temporarily_leave=True)
        op_result = op.execute()
        if op_result.success:
            return self.round_wait(wait=1)
        else:
            return self.round_retry(wait=1)

    def sim_uni_event(self) -> OperationRoundResult:
        op = SimUniEvent(self.ctx)
        op_result = op.execute()
        if op_result.success:
            return self.round_wait(wait=1)
        else:
            return self.round_retry(wait=1)

    def sim_uni_choose_bless(self) -> OperationRoundResult:
        op = SimUniChooseBless(self.ctx)
        op_result = op.execute()
        if op_result.success:
            return self.round_wait(wait=1)
        else:
            return self.round_retry(wait=1)

    def sim_uni_drop_bless(self) -> OperationRoundResult:
        op = SimUniDropBless(self.ctx)
        op_result = op.execute()
        if op_result.success:
            return self.round_wait(wait=1)
        else:
            return self.round_retry(wait=1)

    def sim_uni_choose_curio(self) -> OperationRoundResult:
        op = SimUniChooseCurio(self.ctx)
        op_result = op.execute()
        if op_result.success:
            return self.round_wait(wait=1)
        else:
            return self.round_retry(wait=1)

    def sim_uni_drop_curio(self) -> OperationRoundResult:
        op = SimUniDropCurio(self.ctx)
        op_result = op.execute()
        if op_result.success:
            return self.round_wait(wait=1)
        else:
            return self.round_retry(wait=1)


def __debug():
    ctx = SrContext()
    ctx.init_ocr()
    ctx.init_by_config()

    ctx.run_context.start_running()
    op = BackToNormalWorldPlus(ctx)
    op.execute()
    ctx.run_context.finish_running()


if __name__ == '__main__':
    __debug()
