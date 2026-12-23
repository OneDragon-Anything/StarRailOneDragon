import re
from typing import ClassVar

from cv2.typing import MatLike

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.operations.run.div_uni_run_utils import read_area_text
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation

#: 结算页画面名
SETTLE_SCREEN: str = '差分宇宙-结算'
#: 奖励行所在的读数区(画面档纯定位区):「获得解锁材料」「获得拟合值」
#: 两行标签和数值都在这个范围里
AREA_REWARD_BLOCK: str = '读数-获得奖励'
#: 宇宙碎片总数的读数区(画面档纯定位区)
AREA_SHARD: str = '读数-宇宙碎片'
#: 确认退出提示框画面名(结算页点「返回主界面」后可能弹出)
EXIT_CONFIRM_SCREEN: str = '差分宇宙-确认退出'
#: 提示框正文整句(id_mark):「当前尚未拥有存档，是否确认退出？」
AREA_EXIT_CONFIRM_TEXT: str = '文本-确认退出'
#: 提示框的确认按钮
AREA_EXIT_CONFIRM_BTN: str = '按钮-确认'
#: 大世界-普通的标志锚，与 DivUniTemporarilyLeave 的 world_flag 同源
WORLD_FLAG: tuple[str, str] = ('大世界-普通', '右上图标-背包')


def _number_after(text: str, label: str) -> str | None:
    """读数文本里 label 后面最先出现的数字串;label 或数字没读到返回 None。"""
    idx = text.find(label)
    if idx < 0:
        return None
    matched = re.search(r'\d+', text[idx + len(label):])
    return matched.group(0) if matched else None


class DivUniEndAndSettle(SrOperation):
    """结束当前差分宇宙对局并结算:打开暂停菜单、点「结束并结算」、确认,
    读结算页的奖励读数(积分、拟合值、解锁材料、宇宙碎片),点「返回主界面」;
    通关结算页此时会弹「当前尚未拥有存档，是否确认退出？」提示,自动点
    「确认」,结算页上的「记录本次存档」永不点击。落点两种:差分宇宙入口
    (探索中断的局直接回,或确认退出后回)或大世界-普通(确认退出后直接回);
    成功状态带读到的奖励,形如「已回到差分宇宙入口(结算:拟合值 50,
    解锁材料 5,宇宙碎片 207)」或「已回到大世界(结算:…)」,哪项没读到就
    不写那项(没通关的局没有积分行,无奖励的局没有拟合值和解锁材料),
    都没读到写「结算:未读到奖励」。
    起点:差分宇宙-探索(对局探索)、差分宇宙-暂停菜单或差分宇宙-结算
    (通关结算页);终点:差分宇宙(入口)或大世界-普通。
    副作用:不可逆——本局进度清空,按当前进度结算奖励(拟合值、积分、解锁材料)。
    """

    STATUS_AT_PAUSE_MENU: ClassVar[str] = '在暂停菜单'
    STATUS_AT_EXPLORE: ClassVar[str] = '在对局探索'
    STATUS_AT_SETTLE: ClassVar[str] = '在结算页'
    STATUS_MENU_OPENED: ClassVar[str] = '已打开暂停菜单'
    STATUS_SETTLE_CLICKED: ClassVar[str] = '已点结束并结算'
    STATUS_CONFIRMED: ClassVar[str] = '已确认结算'
    STATUS_BACK_ENTRY: ClassVar[str] = '已回到差分宇宙入口'
    STATUS_BACK_WORLD: ClassVar[str] = '已回到大世界'

    #: 各跳连等封顶(轮):带 until 的点击锚一直等不到时,框架 round_wait 无界
    MAX_OPEN_MENU_WAITS: ClassVar[int] = 5  # 打开菜单通常 1 秒内
    MAX_SETTLE_WAITS: ClassVar[int] = 5  # 菜单点结算后弹窗通常 1 秒内
    # 点确认后等结算页的连等封顶(轮):单轮 1.5 秒、共约 18 秒;实测加载约 8 秒,
    # 按 15 秒左右留余量,且要大于本节点重试上限(10),连等才能与重试分开算
    MAX_CONFIRM_WAITS: ClassVar[int] = 12
    MAX_BACK_WAITS: ClassVar[int] = 10  # 返回主界面后整段尾巴(提示框/入口页/大世界)留余量

    def __init__(self, ctx: SrContext):
        SrOperation.__init__(self, ctx, op_name='差分宇宙 结束并结算')
        # 各点击节点的连等计数,推进到下一节点时由下一节点归零
        self._open_menu_waits: int = 0
        self._settle_waits: int = 0
        self._confirm_waits: int = 0
        self._back_waits: int = 0
        self._settle_summary: str | None = None  # 结算页奖励读数(第一次进点返回主界面节点时读)

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=['差分宇宙-暂停菜单', '差分宇宙-探索', SETTLE_SCREEN])
        if screen_name == '差分宇宙-暂停菜单':
            return self.round_success(status=DivUniEndAndSettle.STATUS_AT_PAUSE_MENU)
        if screen_name == '差分宇宙-探索':
            return self.round_success(status=DivUniEndAndSettle.STATUS_AT_EXPLORE)
        if screen_name == SETTLE_SCREEN:
            return self.round_success(status=DivUniEndAndSettle.STATUS_AT_SETTLE)
        return self.round_fail(status='起点不对,只支持对局探索画面、暂停菜单或通关结算页')

    @node_from(from_name='起点判定', status=STATUS_AT_EXPLORE)
    @operation_node(name='打开暂停菜单', node_max_retry_times=5)
    def open_pause_menu(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 框架的 until 等待不计重试预算,锚一直等不到会无限点,连等封顶兜底
        self._open_menu_waits += 1
        if self._open_menu_waits > DivUniEndAndSettle.MAX_OPEN_MENU_WAITS:
            return self.round_fail(
                status=f'点暂停菜单图标后菜单未打开,连续等待 {self._open_menu_waits} 轮')
        result = self.round_by_find_and_click_area(
            screen, '差分宇宙-探索', '按钮-暂停菜单',
            until_find_all=[('差分宇宙-暂停菜单', '菜单-暂离')],
            pre_delay=0.3, success_wait=1.5, retry_wait=1)
        if result.is_success:
            self._open_menu_waits = 0
            return self.round_success(status=DivUniEndAndSettle.STATUS_MENU_OPENED)
        return result

    @node_from(from_name='打开暂停菜单', status=STATUS_MENU_OPENED)
    @node_from(from_name='起点判定', status=STATUS_AT_PAUSE_MENU)
    @operation_node(name='点结束并结算', node_max_retry_times=5)
    def click_settle(self) -> OperationRoundResult:
        screen = self.last_screenshot
        self._settle_waits += 1
        if self._settle_waits > DivUniEndAndSettle.MAX_SETTLE_WAITS:
            return self.round_fail(
                status=f'点「结束并结算」后确认弹窗未出现,连续等待 {self._settle_waits} 轮')
        result = self.round_by_find_and_click_area(
            screen, '差分宇宙-暂停菜单', '菜单-结束并结算',
            until_find_all=[('差分宇宙-结束并结算确认', '文本-确定要结束进程吗')],
            pre_delay=0.3, success_wait=1.5, retry_wait=1)
        if result.is_success:
            self._settle_waits = 0
            return self.round_success(status=DivUniEndAndSettle.STATUS_SETTLE_CLICKED)
        return result

    @node_from(from_name='点结束并结算', status=STATUS_SETTLE_CLICKED)
    @operation_node(name='点确认', node_max_retry_times=10)
    def click_confirm(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 已点过确认:按钮随弹窗消失、结算页要数秒才出来,重试必落空——
        # 这里自己数轮数连等(round_wait 不计重试预算),不靠节点重试等加载
        if self.node_clicked:
            if self.round_by_find_area(screen, '差分宇宙-结算', '文本-分析报告').is_success:
                self._confirm_waits = 0
                return self.round_success(status=DivUniEndAndSettle.STATUS_CONFIRMED)
            self._confirm_waits += 1
            if self._confirm_waits > DivUniEndAndSettle.MAX_CONFIRM_WAITS:
                return self.round_fail(
                    status=f'确认后结算页未出现,连续等待 {self._confirm_waits} 轮')
            return self.round_wait(status='结算页加载中', wait=1.5)
        result = self.round_by_find_and_click_area(
            screen, '差分宇宙-结束并结算确认', '按钮-确认',
            pre_delay=0.3, success_wait=2, retry_wait=1)
        if result.is_success:
            # until 的成功等待已在点击函数里睡过(success_wait=2),这里不再补等
            return self.round_wait(status='已点确认,等结算页加载')
        return result

    @node_from(from_name='点确认', status=STATUS_CONFIRMED)
    @node_from(from_name='起点判定', status=STATUS_AT_SETTLE)
    @operation_node(name='点返回主界面', node_max_retry_times=10)
    def click_back(self) -> OperationRoundResult:
        screen = self.last_screenshot
        if self._settle_summary is None:
            # 第一次进本节点时读结算页奖励(重试重进不重读);点按钮以前读,
            # 返回主界面以后页面就没了
            self._settle_summary = self._read_settle_rewards(screen)
        # 连等封顶管整段尾巴:等提示框弹出、等入口页/大世界加载共用这份预算
        self._back_waits += 1
        if self._back_waits > DivUniEndAndSettle.MAX_BACK_WAITS:
            return self.round_fail(
                status=f'点「返回主界面」后未等到确认退出提示、入口页或大世界,'
                       f'连续等待 {self._back_waits} 轮')
        if self.node_clicked:
            return self._handle_after_back_click(screen)
        # 不带 until:落点有两种(入口页/确认退出提示),单锚会盯错边,下一轮分支判
        result = self.round_by_find_and_click_area(
            screen, SETTLE_SCREEN, '按钮-返回主界面',
            pre_delay=0.3, success_wait=2, retry_wait=1)
        if result.is_success:
            return self.round_wait(status='已点返回主界面,等下一画面', wait=1.5)
        return result

    def _handle_after_back_click(self, screen: MatLike) -> OperationRoundResult:
        """点完「返回主界面」的分支:提示框则确认退出,入口页/大世界则收尾,都没有=加载中。"""
        if self.round_by_find_area(screen, EXIT_CONFIRM_SCREEN, AREA_EXIT_CONFIRM_TEXT).is_success:
            # until_not:提示框消失才算点成;框还在时每轮重点「确认」,封顶走 _back_waits
            return self.round_by_find_and_click_area(
                screen, EXIT_CONFIRM_SCREEN, AREA_EXIT_CONFIRM_BTN,
                until_not_find_all=[(EXIT_CONFIRM_SCREEN, AREA_EXIT_CONFIRM_TEXT)],
                pre_delay=0.3, success_wait=2, retry_wait=1)
        if self.round_by_find_area(screen, '差分宇宙', '标题-差分宇宙').is_success:
            self._back_waits = 0
            return self.round_success(
                status=f'{DivUniEndAndSettle.STATUS_BACK_ENTRY}({self._settle_summary})',
                wait=1.5)
        if self.round_by_find_area(screen, WORLD_FLAG[0], WORLD_FLAG[1]).is_success:
            self._back_waits = 0
            return self.round_success(
                status=f'{DivUniEndAndSettle.STATUS_BACK_WORLD}({self._settle_summary})',
                wait=1.5)
        return self.round_wait(status='等入口页或大世界加载', wait=1.5)

    def _read_settle_rewards(self, screen: MatLike) -> str:
        """读结算页的奖励读数,拼「结算:…」文案;哪项没读到就不写那项,
        都没读到写「结算:未读到奖励」(无奖励的局奖励行不在)。"""
        reward_text = read_area_text(self.ctx, screen, SETTLE_SCREEN, AREA_REWARD_BLOCK)
        shard_text = read_area_text(self.ctx, screen, SETTLE_SCREEN, AREA_SHARD)
        log.info('%s 结算页读数:奖励区「%s」宇宙碎片「%s」',
                 self.display_name, reward_text, shard_text)
        items: list[str] = []
        score = _number_after(reward_text, '积分')
        if score is not None:
            items.append(f'积分 {score}')
        fit_value = _number_after(reward_text, '获得拟合值')
        if fit_value is not None:
            items.append(f'拟合值 {fit_value}')
        material = _number_after(reward_text, '获得解锁材料')
        if material is not None:
            items.append(f'解锁材料 {material}')
        shard_matched = re.search(r'\d+', shard_text)
        if shard_matched is not None:
            items.append(f'宇宙碎片 {shard_matched.group(0)}')
        if len(items) == 0:
            return '结算:未读到奖励'
        return '结算:' + ','.join(items)
