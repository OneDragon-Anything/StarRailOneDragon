from typing import ClassVar

from cv2.typing import MatLike

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.obs.recognizers.div_uni_station_card_read import (
    load_station_card_areas,
    read_station_card,
)
from sr_od.application.div_uni.operations.run.div_uni_notice_popup import (
    NoticePopupState,
    close_notice_popup,
)
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    CARD_SCREEN,
    StationCard,
    find_station_cards,
    is_in_explore,
)
from sr_od.application.div_uni.operations.run.div_uni_strategy import (
    pick_station_slot,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniChooseNextStation(SrOperation):
    """在「选择下一站」页点选一张站点卡、点「确定」,把游戏接着弹出的页面
    处理掉,等加载完,停在下一站的对局探索画面。
    确定后游戏可能先弹两种中间页再进下一站:「人才管理阶段」页(招聘阶段,
    固定三张区域卡,按 recruit_slot 点一张、点「确认」)、「选择站点卡」页
    (优化阶段,游戏已预选要删的区域,只点「确定」,不重新挑卡);随后弹的
    「获得站点卡」「失去站点卡」说明弹窗、进冒险站接着弹的「××挑战」
    挑战说明弹窗点空白关掉(弹窗可能连弹多层,逐层关完才进下一站)。
    起点:差分宇宙-选择下一站;终点:差分宇宙-探索。
    站点卡张数会变(见过 3 张、4 张,整组居中摆),点卡前现找每张卡的横向
    范围,不按张数建卡位。
    副作用:不可逆——确定以后就进了所选的区域,这一页没有关闭 / 返回按钮,
    按 ESC 也没反应。消耗:零——「重抽」换一批站点卡、扣一次重抽次数
    (实机两次都没扣宇宙碎片),本 op 永不点。
    follow_priority 开着时,点卡前现读各张卡的卡面(每张卡要做 2~3 次文字
    识别:类型名、基础等级固定读,等级带加号才再读加成;读一页用存档样本帧
    实测,4 张 0.35 秒、3 张 0.39 秒、1 张 0.10 秒,约每张 0.1 秒),按
    当前策略配置的「楼层类型优先级」挑一张:类型在名单里排得最靠前的优先,
    同类型取左起第一张;名单拿不到(当前策略配置是 None)、名单是空的、
    抽到的卡类型都不在名单里(类型读不出的卡当不在名单里),按参数 slot
    选。张数够不够按实际要点的序号查,抽到的张数比它少才失败「只抽到 M 张」
    (开着时抽到的卡比参数 slot 少不算失败,名单里挑得出就点)。
    开着时还传了 runnable_types(能走的类型名单,如一局传有层操作单元的那
    几种)时,先筛「能走的卡」:类型读得出、且类型在名单里的卡(类型读不出
    的卡不算能走的)。有能走的卡就只在能走的卡里按优先级挑,挑不出(能走的
    卡都不在「楼层类型优先级」名单里,或优先级名单是空的)取能走的卡里左起
    第一张,不回参数 slot——序号按全部卡数,回过去会点到走不了的层;能走的
    卡一张都没有、或名单是空的,照原办法挑。
    挑卡只做一次,已选过卡(「按钮-确定-可点」命中)不再挑。
    刚到页时卡面可能还没渲染完:读到 0 张按「页面没出齐」连等(每轮 0.5 秒、
    最多 6 轮),读到卡才点,0 张时绝不按序号点卡;连等封顶才失败。
    耗时约 15~30 秒(加载约 6 秒,遇中间页再加一次弹窗与加载);开着
    follow_priority 另加读卡面实测约 0.3~0.6 秒。

    :param slot: 选从左往右第几张站点卡,1~5;其它值构造时抛 ValueError。
        follow_priority 关着时就是点它,实际抽到的张数没有这么多时 op 失败,
        状态写明「只抽到 M 张」;开着时它只是挑不出来时的保底。
    :param recruit_slot: 确定后弹「人才管理阶段」页时点左起第几张区域卡,
        1~3(实机固定三张);其它值构造时抛 ValueError。没弹这页时用不到。
    :param follow_priority: 按策略配置的「楼层类型优先级」挑卡。
        默认 False,固定选参数 slot 那张。
    :param runnable_types: 能走的层类型名单(层类型中文名,如「战斗」)。
        默认 None 等于不筛,行为和以前一样;只在 follow_priority 开着时起作用。
    """

    STATUS_ALREADY_SELECTED: ClassVar[str] = '这页已选过卡'
    STATUS_CARD_SELECTED: ClassVar[str] = '已选站点卡'
    STATUS_RECONFIRM: ClassVar[str] = '确定没生效,再点一次'
    #: 确定后弹「人才管理阶段」页(招聘阶段)
    STATUS_TALENT_PAGE: ClassVar[str] = '停在人才管理阶段页'
    #: 确定后弹「选择站点卡」页(优化阶段,已预选)
    STATUS_CARD_OPTIMIZE: ClassVar[str] = '停在选择站点卡页'
    #: 成功收场状态:已进入下一站(对局探索画面)
    STATUS_ENTERED: ClassVar[str] = '已进入下一站'

    #: 现找卡前先判「按钮-确定-可点」:已经选过卡(比如上一次 op 在这一步
    #: 失败、人手动点了卡)就不用再点
    ALREADY_SELECTED_AREA: ClassVar[str] = '按钮-确定-可点'

    #: 读到 0 张站点卡按「页面没出齐」连等的封顶(轮,每轮等 0.5 秒约 3 秒):
    #: 页面过渡约 1 秒,留数倍余量;连等封顶才判失败,0 张时绝不按序号点卡
    MAX_EMPTY_CARD_WAITS: ClassVar[int] = 6
    #: 读到 0 张站点卡时的轮间等待(秒)
    EMPTY_CARD_ROUND_WAIT: ClassVar[float] = 0.5

    #: 选卡节点为等「确定」变亮的连等封顶(轮):点卡后「确定」变亮通常 1 秒内;
    #: 选区域节点等「确认」变亮的连等封顶同取这个值(点卡后变亮时长同级)
    MAX_SELECT_WAITS: ClassVar[int] = 10
    #: 判断去向的连等封顶(轮,每轮等 1.5 秒,约 22 秒):加载约 6 秒,留 3 倍
    MAX_LOAD_WAITS: ClassVar[int] = 15
    #: 关说明弹窗连点封顶(次):进下一站时见过连弹 3 层(信标已部署、获得站点卡
    #: 两层),留余量
    MAX_POPUP_CLICKS: ClassVar[int] = 10
    #: 确定重按封顶(次):按满没反应判失败
    MAX_RECONFIRM: ClassVar[int] = 3
    #: 选区域 / 确认优化阶段里「这一页消失」类 until 连等的封顶(轮):
    #: 页面切换动画 1~2 秒,留 5 倍
    MAX_PAGE_VANISH_WAITS: ClassVar[int] = 10

    #: 确定后可能弹的「人才管理阶段」页画面名
    TALENT_SCREEN: ClassVar[str] = '差分宇宙-人才管理阶段'

    def __init__(self, ctx: SrContext, slot: int = 1, recruit_slot: int = 1,
                 follow_priority: bool = False,
                 runnable_types: list[str] | None = None):
        """
        :param ctx: 上下文
        :param slot: 选从左往右第几张站点卡,1~5
        :param recruit_slot: 「人才管理阶段」页选左起第几张区域卡,1~3
        :param follow_priority: 按策略配置的「楼层类型优先级」挑卡
        :param runnable_types: 能走的层类型名单;None 或空等于不筛
        """
        if slot not in (1, 2, 3, 4, 5):
            raise ValueError(f'slot 只支持 1~5,收到 {slot}')
        if recruit_slot not in (1, 2, 3):
            raise ValueError(f'recruit_slot 只支持 1~3,收到 {recruit_slot}')
        # 开着 follow_priority 点的是挑出来的卡,名字写参数第几张会误导
        op_name = ('差分宇宙 选择下一站 按优先级' if follow_priority
                   else f'差分宇宙 选择下一站 第{slot}张')
        SrOperation.__init__(self, ctx, op_name=op_name)
        self.slot: int = slot  # 选从左往右第几张站点卡(1 起)
        self.recruit_slot: int = recruit_slot  # 人才管理阶段页选第几张区域卡(1 起)
        self.follow_priority: bool = follow_priority  # 按楼层类型优先级挑卡
        # 浅拷贝:防调用方事后改名单影响挑卡
        self.runnable_types: list[str] | None = (
            None if runnable_types is None else list(runnable_types))
        # follow_priority 挑中的卡(1 起);None = 还没挑(点卡前挑一次,
        # 挑不出用 slot 的值,挑完恒有值)
        self._chosen_slot: int | None = None
        # 循环节点的计数器在构造时初始化、节点里累加(框架每轮重跑整个节点函数)
        self._select_waits: int = 0  # 选卡节点为等「确定」变亮的连等轮数
        self._load_waits: int = 0  # 判断去向节点为等加载的连等轮数
        self._reconfirm_count: int = 0  # 确定已重按的次数
        self._recruit_waits: int = 0  # 选区域节点为等「确认」变亮的连等轮数
        self._region_vanish_waits: int = 0  # 选区域节点等人才管理阶段页消失的连等轮数
        self._optimize_vanish_waits: int = 0  # 确认优化阶段节点等选择站点卡页消失的连等轮数
        self._popup_state: NoticePopupState = NoticePopupState(
            max_clicks=DivUniChooseNextStation.MAX_POPUP_CLICKS)
        self._card_clicked: bool = False  # 已点过站点卡(此后只验证「确定」变亮,不重复点)
        self._empty_card_waits: int = 0  # 选卡节点读到 0 张站点卡的连等轮数
        self._region_clicked: bool = False  # 已点过区域卡(人才管理阶段页)
        self._region_confirmed: bool = False  # 已点过人才管理阶段页的「确认」

    @operation_node(name='起点判定', is_start_node=True)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=['差分宇宙-选择下一站'])
        if screen_name == '差分宇宙-选择下一站':
            return self.round_success()
        return self.round_fail(status='起点不对,应在差分宇宙-选择下一站页')

    @node_from(from_name='起点判定')
    @operation_node(name='选卡', node_max_retry_times=5)
    def choose_card(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 进页面先判「确定」可点:这页已经选过卡就不点,直接去确定
        if self.round_by_find_area(
                screen, '差分宇宙-选择下一站',
                DivUniChooseNextStation.ALREADY_SELECTED_AREA).is_success:
            self._select_waits = 0
            return self.round_success(status=DivUniChooseNextStation.STATUS_ALREADY_SELECTED)
        if self._card_clicked:
            # 已点过卡:只验证「确定」变亮,不重复点(再点已选中的卡会不会
            # 取消选中没验过,能不点就不点);连等封顶兜底
            self._select_waits += 1
            if self._select_waits > DivUniChooseNextStation.MAX_SELECT_WAITS:
                return self.round_fail(
                    status=f'点站点卡后「确定」未变亮,连续等待 {self._select_waits - 1} 轮')
            if self.round_by_find_area(
                    screen, '差分宇宙-选择下一站',
                    DivUniChooseNextStation.ALREADY_SELECTED_AREA).is_success:
                self._select_waits = 0
                return self.round_success(status=DivUniChooseNextStation.STATUS_CARD_SELECTED)
            return self.round_wait(status='已点站点卡,等「确定」变亮', wait=1)
        # 现找各张卡:站点卡张数会变,按卡带白底列投影分段,段中心是点击位置
        cards = find_station_cards(self.ctx, screen)
        if len(cards) == 0:
            # 刚到页时卡面可能还没渲染完:读到 0 张按「没出齐」等一下再读,
            # 不按序号点卡也不算失败;连等封顶才判失败
            self._empty_card_waits += 1
            if self._empty_card_waits > DivUniChooseNextStation.MAX_EMPTY_CARD_WAITS:
                return self.round_fail(
                    status='页面未出齐,'
                           f'连续 {self._empty_card_waits - 1} 轮读到 0 张站点卡')
            return self.round_wait(status='页面还没出齐,读到 0 张卡,再等一轮',
                                   wait=DivUniChooseNextStation.EMPTY_CARD_ROUND_WAIT)
        self._empty_card_waits = 0
        # follow_priority 开着:点卡前按楼层类型优先级挑一张,只挑一次
        # (节点每轮重跑整个函数,点完卡后的轮次走上面已点卡的验证分支);
        # 张数按实际要点的序号查,参数 slot 只是挑不出来时的保底
        if self.follow_priority and self._chosen_slot is None:
            self._chosen_slot = self._pick_by_priority(screen, cards)
        slot = self.slot if self._chosen_slot is None else self._chosen_slot
        if len(cards) < slot:
            return self.round_fail(
                status=f'只抽到 {len(cards)} 张站点卡,没有第 {slot} 张')
        card = cards[slot - 1]
        # 卡的点击位置是现找的,不在画面档里;点卡中心(区域-站点卡带纵坐标中点)
        self.ctx.controller.click(Point(card.click_x, card.click_y))
        self._card_clicked = True
        return self.round_wait(
            status=f'已点第 {slot} 张站点卡({card})', wait=0.5)

    def _pick_by_priority(self, screen: MatLike, cards: list[StationCard]) -> int:
        """按楼层类型优先级挑一张卡,返回左起第几张(1 起)。传了能走的类型
        名单(runnable_types 非空)时先筛「能走的卡」:类型读得出、且类型在
        名单里的卡;有能走的卡就只在能走的卡里按优先级挑,挑不出取能走的卡里
        左起第一张(不回参数 slot)。能走的卡一张都没有、或名单是空的,照
        原办法:全部卡按优先级挑,当前策略配置是 None、名单是空的、抽到的卡
        类型都不在名单里(类型读不出的卡当不在名单里),回参数 slot。"""
        strategy_config = self.ctx.div_uni_strategy_config
        priority = ([] if strategy_config is None
                    else list(strategy_config.level_type_priority))
        areas = load_station_card_areas(self.ctx)
        reads = [read_station_card(self.ctx, screen, idx, card, areas)
                 for idx, card in enumerate(cards, start=1)]
        brief = '、'.join(
            f"第{read['slot']}张{read['type'] or '类型读不出'}"
            f"(等级{read['level'] if read['level'] is not None else '读不出'})"
            for read in reads)
        runnable_types = self.runnable_types or []
        runnable_reads = ([read for read in reads
                           if read['type'] is not None
                           and read['type'] in runnable_types]
                          if runnable_types else [])
        if runnable_reads:
            picked = pick_station_slot(runnable_reads, priority)
            if picked is not None:
                picked_type = next(read['type'] for read in runnable_reads
                                   if read['slot'] == picked)
                log.info('差分宇宙楼层类型选卡: 能走[%s] 名单[%s] %s → '
                         '类型「%s」在名单里排第 %d,选第 %d 张',
                         '、'.join(runnable_types), '、'.join(priority), brief,
                         picked_type, priority.index(picked_type) + 1, picked)
                return picked
            first_slot = runnable_reads[0]['slot']
            log.info('差分宇宙楼层类型选卡: 能走[%s] 名单[%s] %s → '
                     '能走的卡都不在名单里,取能走的卡里左起第一张,选第 %d 张',
                     '、'.join(runnable_types), '、'.join(priority), brief, first_slot)
            return first_slot
        picked = pick_station_slot(reads, priority)
        if picked is None:
            if not priority:
                log.info('差分宇宙楼层类型选卡: 名单[%s] %s → '
                         '名单是空的(或拿不到策略配置),按参数选第 %d 张',
                         '、'.join(priority), brief, self.slot)
            else:
                log.info('差分宇宙楼层类型选卡: 名单[%s] %s → 都不在名单里,'
                         '按参数选第 %d 张', '、'.join(priority), brief, self.slot)
            return self.slot
        picked_type = next(read['type'] for read in reads if read['slot'] == picked)
        log.info('差分宇宙楼层类型选卡: 名单[%s] %s → 类型「%s」在名单里排第 %d,选第 %d 张',
                 '、'.join(priority), brief, picked_type,
                 priority.index(picked_type) + 1, picked)
        return picked

    @node_from(from_name='选卡')
    @node_from(from_name='判断去向', status=STATUS_RECONFIRM)
    @operation_node(name='确定')
    def confirm(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 点完交给「判断去向」验落点,不带 until;success_wait 给足加载前段
        return self.round_by_find_and_click_area(
            screen, '差分宇宙-选择下一站', '按钮-确定',
            pre_delay=0.3, success_wait=2, retry_wait=1)

    @node_from(from_name='确定')
    @node_from(from_name='选区域')
    @node_from(from_name='确认优化阶段')
    @operation_node(name='判断去向', node_max_retry_times=5)
    def check_where(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 说明弹窗(「获得站点卡」「失去站点卡」这类)最先判:弹窗盖在这一页上
        # 时,底下页面的标题有时还认得出,先判它会误当成确定没生效;公共关弹窗
        # 循环,关完落下来继续判
        popup_result = close_notice_popup(self, screen, self._popup_state)
        if not popup_result.is_success:
            return popup_result
        # 终点验证用 is_in_explore:只认「楼层类型」一处,场景的立体地名牌压住
        # 这一行时会误判成没进下一站,它兜底认左面板面具等级、方程名两行;
        # 仍不拿「大世界-普通」当证据(对局探索画面上大世界的标志也在)
        if is_in_explore(self.ctx, screen):
            return self.round_success(status=DivUniChooseNextStation.STATUS_ENTERED)
        # 确定后可能先弹两种中间页,处理完才进下一站;认出中间页算有进展,
        # 加载连等计数清零
        if self.check_and_update_current_screen(
                screen,
                screen_name_list=[DivUniChooseNextStation.TALENT_SCREEN],
        ) == DivUniChooseNextStation.TALENT_SCREEN:
            self._load_waits = 0
            # 选区域节点的阶段状态在进节点前归零(该节点可能被多次进入)
            self._region_clicked = False
            self._region_confirmed = False
            self._recruit_waits = 0
            self._region_vanish_waits = 0
            return self.round_success(status=DivUniChooseNextStation.STATUS_TALENT_PAGE)
        if self.round_by_find_area(
                screen, CARD_SCREEN, '标题-选择站点卡').is_success:
            self._load_waits = 0
            self._optimize_vanish_waits = 0
            return self.round_success(status=DivUniChooseNextStation.STATUS_CARD_OPTIMIZE)
        if self.round_by_find_area(
                screen, '差分宇宙-选择下一站', '标题-选择下一站').is_success:
            # 确定没生效:重按次数 +1,没满 3 次回「确定」
            self._reconfirm_count += 1
            if self._reconfirm_count >= DivUniChooseNextStation.MAX_RECONFIRM:
                return self.round_fail(
                    status=f'确定点了 {DivUniChooseNextStation.MAX_RECONFIRM} 次没反应')
            self._load_waits = 0
            return self.round_success(status=DivUniChooseNextStation.STATUS_RECONFIRM)
        # 加载中:自己数轮数的连续等待——round_wait 不花节点重试预算
        # (round_retry 会,重试预算 5 次约 11 秒,实机加载 10 轮上下根本
        # 等不到)
        self._load_waits += 1
        if self._load_waits > DivUniChooseNextStation.MAX_LOAD_WAITS:
            return self.round_fail(
                status=f'加载后没进下一站,连续等待 {self._load_waits - 1} 轮')
        return self.round_wait(status='加载中,未进下一站', wait=1.5)

    @node_from(from_name='判断去向', status=STATUS_TALENT_PAGE)
    @operation_node(name='选区域', node_max_retry_times=5)
    def choose_region(self) -> OperationRoundResult:
        screen = self.last_screenshot
        if not self._region_clicked:
            # 区域卡是纯定位区:框架对纯定位区不做匹配、恒点位置框正中;
            # 招聘页固定三张卡,不现找
            click_result = self.round_by_find_and_click_area(
                screen, DivUniChooseNextStation.TALENT_SCREEN,
                f'区域卡-{self.recruit_slot}', pre_delay=0.3, success_wait=0, retry_wait=1)
            if click_result.is_fail:  # 区域未配置等配置错误原样上抛
                return click_result
            self._region_clicked = True
            return self.round_wait(status=f'已点第 {self.recruit_slot} 张区域卡,等「确认」变亮',
                                   wait=0.5)
        if not self._region_confirmed:
            # 已点区域卡:只验证「确认」变亮,不重复点;连等封顶兜底
            self._recruit_waits += 1
            if self._recruit_waits > DivUniChooseNextStation.MAX_SELECT_WAITS:
                return self.round_fail(
                    status=f'点区域卡后「确认」未变亮,连续等待 {self._recruit_waits - 1} 轮')
            if not self.round_by_find_area(
                    screen, DivUniChooseNextStation.TALENT_SCREEN, '按钮-确认-可点').is_success:
                return self.round_wait(status='已点区域卡,等「确认」变亮', wait=0.5)
            self._region_confirmed = True
            self._recruit_waits = 0
        # 已点「确认」:每轮先验「这一页消失」(until,只带消失证据),未消失
        # 才再点;连等封顶兜底(until 的等待不计重试预算)
        self._region_vanish_waits += 1
        if self._region_vanish_waits > DivUniChooseNextStation.MAX_PAGE_VANISH_WAITS:
            return self.round_fail(
                status=f'点「确认」后人才管理阶段页未消失,连续等待 {self._region_vanish_waits - 1} 轮')
        result = self.round_by_find_and_click_area(
            screen, DivUniChooseNextStation.TALENT_SCREEN, '按钮-确认',
            until_not_find_all=[
                (DivUniChooseNextStation.TALENT_SCREEN, '标题-人才管理阶段'),
                (DivUniChooseNextStation.TALENT_SCREEN, '副标题-招聘阶段'),
            ],
            pre_delay=0.5, success_wait=2, retry_wait=1)
        if result.is_success:
            return self.round_success(status='已确认招聘区域')
        return result

    @node_from(from_name='判断去向', status=STATUS_CARD_OPTIMIZE)
    @operation_node(name='确认优化阶段', node_max_retry_times=5)
    def confirm_optimize(self) -> OperationRoundResult:
        screen = self.last_screenshot
        # 优化阶段页游戏已预选要删的区域,本 op 不重新挑卡,只点「确定」;
        # 每轮先验「这一页消失」(until,只带消失证据),未消失才再点;
        # 连等封顶兜底(until 的等待不计重试预算)
        self._optimize_vanish_waits += 1
        if self._optimize_vanish_waits > DivUniChooseNextStation.MAX_PAGE_VANISH_WAITS:
            return self.round_fail(
                status=f'点「确定」后选择站点卡页未消失,连续等待 {self._optimize_vanish_waits - 1} 轮')
        result = self.round_by_find_and_click_area(
            screen, CARD_SCREEN, '按钮-确定',
            until_not_find_all=[(CARD_SCREEN, '标题-选择站点卡')],
            pre_delay=0.5, success_wait=2, retry_wait=1)
        if result.is_success:
            return self.round_success(status='已确认优化阶段')
        return result
