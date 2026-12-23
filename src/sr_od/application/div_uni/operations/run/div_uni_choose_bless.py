from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.obs.recognizers.div_uni_choose_common import (
    card_option,
    read_bless_cards,
)
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    BLESS_SCREEN,
)
from sr_od.application.div_uni.operations.run.div_uni_strategy import (
    CLICK_CHECK_WAIT_SECONDS,
    FADE_IN_WAIT_SECONDS,
    MAX_CARD_CLICKS,
    MAX_CONFIRM_WAITS,
    START_MAX_WAITS,
    DivUniStrategy,
    cards_log_text,
    pick_bless,
    unknown_priority_names,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation

if TYPE_CHECKING:
    from sr_od.application.div_uni.obs.recognizers.div_uni_choose_common import (
        CardRead,
    )


class DivUniChooseBless(SrOperation):
    """在差分宇宙「选择祝福」页挑一张祝福、点确认,亮色「确认」消失就结束。
    起点:差分宇宙-选择祝福;终点:亮色「确认」消失——连着的下一页在返回
    那一刻画面可能已经是下一页(还没选卡),由调用方认出画面后再发起一次;
    本 op 不判落点、不关说明弹窗。挑卡:读本页各卡名、对差分宇宙祝福数据
    表,按当前生效的差分宇宙策略配置(ctx.div_uni_strategy_config,用时现查
    配置目录)里的「祝福优先级」名单挑——名单里的按名单先后排前面(名单写
    祝福全名,和数据表 name 一致),名单里没有的(含没对上数据表的)排在
    名单里有的后面,它们之间星级高的优先、同星级取左起第一张;配置拿不到
    (目录里一份配置都没有)或名单是空的,就按这条原规则挑;名单里有数据表
    对不上的名字记一条警告、那些条目不生效(一次运行每种名单最多记一条)。
    点卡前先等 2 秒页面淡入(动画没完时游戏不接受点击);点卡后等 1.5 秒看
    「确认」亮没亮,没亮就是没选中,重新读卡再重点,一页最多点 3 次;进页面
    时已有卡被选中的不挑卡、直接点确认。起点认不出本页时连等 3 轮(每轮
    1 秒)再失败,等待期间不点任何东西。
    副作用:祝福选定即生效,不可逆(不消耗资源)。
    返回数据(经运行结果 data):{'options': 本页读到的各选项(与画面识别器
    返回的同一形态;没读卡的收场是 None), 'chosen_slot': 选中的序号,左起
    第几张从 1 起(没挑卡是 None)}。
    耗时:一页约 7 秒(进页先等 2 秒淡入),读卡时间另计(几张卡名裁片的
    文字识别)。经项目服务发起:可以用等结果的方式(block=true);要稳妥就
    用不等结果的方式发起,再用 get_run_status 取状态。
    """

    #: 失败收场状态:起点连等封顶仍认不出本页
    STATUS_WRONG_START: ClassVar[str] = '起点不对,应在选择祝福画面'
    #: 选卡成功状态:已有卡被选中(本 op 挑的或进来就有的),去确认
    STATUS_SELECTED: ClassVar[str] = '已选中'
    #: 成功收场状态:进来时这一页正在消失,什么都没点
    STATUS_PAGE_GONE: ClassVar[str] = '本页已离开,没挑卡'

    def __init__(self, ctx: SrContext):
        """
        :param ctx: 上下文
        """
        SrOperation.__init__(self, ctx, op_name='差分宇宙 选择祝福')
        # 循环节点的计数器在构造时初始化、节点里累加(框架每轮重跑整个节点函数)
        self._start_waits: int = 0  # 起点判定连等未认出本页的轮数
        self._confirm_waits: int = 0  # 确认节点为等页面切换的连续轮数
        self._fadein_waited: bool = False  # 本页是否已等过淡入(第一次点卡前先等)
        self._click_count: int = 0  # 本页已点卡的次数
        self._cards: list[CardRead] | None = None  # 上一轮读到的各卡;没读卡是 None
        self._chosen_slot: int | None = None  # 上一轮挑中的卡序号(左起第几张,1 起)
        # 已记过「名单对不上数据表」警告的名单种类(一次运行每种名单最多一条)
        self._warned_priority_kinds: set[str] = set()

    def _current_strategy(self) -> DivUniStrategy | None:
        """当前生效的策略数据(纯数据);配置拿不到(目录里一份配置都没有)
        返回 None,挑卡照原规则。一次挑卡只读一次(属性现查配置目录)。"""
        config = self.ctx.div_uni_strategy_config
        return None if config is None else config.to_strategy()

    def _warn_unknown_priority_names(self, kind: str, priority: list[str],
                                     table_names: list[str]) -> None:
        """优先级名单里的名字在数据表里对不上时记一条警告(对不上的条目
        挑卡时不生效);一种名单一次运行最多记一条。"""
        if not priority or kind in self._warned_priority_kinds:
            return
        unknown = unknown_priority_names(priority, table_names)
        if unknown:
            self._warned_priority_kinds.add(kind)
            log.warning('%s %s里有数据表对不上的名字,这些条目挑卡不生效:%s',
                        self.display_name, kind, '、'.join(unknown))

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=[BLESS_SCREEN])
        if screen_name == BLESS_SCREEN:
            return self.round_success(status='在选择祝福')
        self._start_waits += 1
        if self._start_waits > START_MAX_WAITS:
            return self.round_fail(status=DivUniChooseBless.STATUS_WRONG_START)
        return self.round_wait(status='起点还没认出本页,再看一轮', wait=1)

    @node_from(from_name='起点判定')
    @operation_node(name='选卡', node_max_retry_times=10)
    def choose_card(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 先判亮色「确认」:亮 = 有卡被选中,直接去确认;走不到这一步(确认
        # 没亮)才点卡,这时没有已选中的卡,重点不会取消别人的选择
        if self.round_by_find_area(screen, BLESS_SCREEN, '按钮-确认-可点').is_success:
            if self._click_count == 0:
                log.info('%s 进来时已有卡被选中,本 op 没挑卡', self.display_name)
            return self.round_success(status=DivUniChooseBless.STATUS_SELECTED)
        if not self._fadein_waited:
            # 每页第一次点卡前先等淡入:动画没完时游戏不接受点击,读卡也不全
            self._fadein_waited = True
            return self.round_wait(status='刚进这一页,先等页面淡入',
                                   wait=FADE_IN_WAIT_SECONDS)
        # 读卡(挑卡的依据,也是返回数据的来源):读到 None 时再认本页独有的
        # 标题区分「页正在消失」和「卡没找到」——派早了是调用方的事,不算错
        reads = read_bless_cards(self.ctx, screen)
        if reads is None:
            if self.round_by_find_area(
                    screen, BLESS_SCREEN, '标题-选择祝福').is_success:
                return self.round_retry(status='没找到祝福卡', wait=1)
            return self.round_success(
                status=DivUniChooseBless.STATUS_PAGE_GONE,
                data={'options': None, 'chosen_slot': None})
        if self._click_count >= MAX_CARD_CLICKS:
            # 走到这一步时点卡次数大于 0,上一轮一定挑过、存过序号
            return self.round_fail(
                status=f'第 {self._chosen_slot} 张卡点了 {self._click_count} 次,'
                       f'「确认」仍未变亮')
        strategy = self._current_strategy()
        if strategy is not None:
            self._warn_unknown_priority_names(
                '祝福优先级', strategy.bless_priority,
                [entry['name'] for entry in self.ctx.div_uni_service.blessings])
        chosen = pick_bless(reads, strategy)
        log.info('%s 本页读到 %d 张卡:%s,挑第 %d 张', self.display_name,
                 len(reads), cards_log_text(reads), chosen.slot)
        self._cards = reads
        self._chosen_slot = chosen.slot
        # 卡的点击位置是现找的,不在画面档里;点卡自己的中心
        self.ctx.controller.click(Point(chosen.card.click_x, chosen.card.click_y))
        self._click_count += 1
        return self.round_wait(
            status=(f'本页找到 {len(reads)} 张卡,第 {self._click_count} 次点'
                    f'第 {chosen.slot} 张,等「确认」变亮'),
            wait=CLICK_CHECK_WAIT_SECONDS)

    @node_from(from_name='选卡', status=STATUS_SELECTED)
    @operation_node(name='确认', node_max_retry_times=10)
    def confirm_page(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # until_not(亮确认消失)在换页动画期间恒不满足,round_wait 无界,连等封顶兜底
        self._confirm_waits += 1
        if self._confirm_waits > MAX_CONFIRM_WAITS:
            return self.round_fail(
                status=f'点确认后页面未切换,连续等待 {self._confirm_waits} 轮')
        result = self.round_by_find_and_click_area(
            screen, BLESS_SCREEN, '按钮-确认',
            until_not_find_all=[(BLESS_SCREEN, '按钮-确认-可点')],
            pre_delay=0.3, success_wait=1, retry_wait=1)
        if result.is_success:
            self._confirm_waits = 0
            return self._round_done_with_data()
        return result

    def _round_done_with_data(self) -> OperationRoundResult:
        """确认生效后的成功收场:状态按本 op 有没有点过卡二选一,带本页
        读到的选项和选中序号(没挑卡的收场两项都是 None,与识别器「没读到」
        的口径一致)。"""
        if self._click_count > 0:
            chosen_name = self._cards[self._chosen_slot - 1].name
            if chosen_name:
                status = f'已选第 {self._chosen_slot} 张「{chosen_name}」,已确认'
            else:
                status = f'已选第 {self._chosen_slot} 张,已确认'
            chosen_slot = self._chosen_slot
        else:
            status = '发起时已有卡被选中,已确认'
            chosen_slot = None
        options = None if self._cards is None else [
            card_option(read, 'path', 'blessing') for read in self._cards]
        return self.round_success(
            status=status, data={'options': options, 'chosen_slot': chosen_slot})
