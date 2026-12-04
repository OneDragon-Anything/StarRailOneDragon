"""行迹面板升级 operation:起点 = 角色-行迹·面板态(agent 在树态点开目标技能面板后调本 op),
终点 = 关面板回树态;技能树节点选择归 agent,程序层不做选择。起跑闸:「简略描述」开关在场
+ 分类现读 == target 等值,不符显式失败(不设固定枚举)。闭环 = 升级循环 + 通用材料补全
(双形态「使用通用材料补全」/「材料合成」)+ 花萼券刷路线;补料优先级:通用补全 → 券刷 →
手动战斗(手动划出 op 边界,周本走 ChallengeEchoOfWarByName)。⚠️ farm_dungeon 真实消耗开拓力 10 + 券 1/次,调用方发起前必须向用户说明并获明确同意。
"""

import re
import time

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from sr_od.application.cultivation import upgrade_common
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation

_TRACE_SCREEN: str = '角色-行迹'
_FAST_FARM_DIALOG: str = upgrade_common.FAST_FARM_DIALOG_SCREEN
_FAST_FARM_RESULT: str = upgrade_common.FAST_FARM_RESULT_SCREEN
_RESOURCE_WINDOW_SCREEN: str = upgrade_common.RESOURCE_WINDOW_SCREEN
# 开拓力补充弹窗(全局模态,确认刷取被拦时游戏弹出;与光锥线共用画面档)
_POWER_REPLENISH_DIALOG: str = upgrade_common.POWER_DIALOG_SCREEN

# 升级执行后的稳定等待
_TRACE_SETTLE_SEC: float = 2.5
# 快速刷取消耗:行迹材料出自拟造花萼(赤);券耗随副本类型变化,勿复用角色晋阶线的 30+3
_FARM_TRAILBLAZE_PER: int = 10
_FARM_TICKET_PER: int = 1
# 券刷确认后的连刷轮询间隔(自动连刷时长由设置次数决定)
_FARM_POLL_SEC: float = 20.0
# 收尾关面板连等封顶:纯定位区点击 + until_not 无界等待的防线(超时限 60s)
_CLOSE_PANEL_MAX_ROUNDS: int = 5

# 本线接入参数:消耗常量取上方定义,spec 只作入参搬运;手动刷本划出 op 边界,副本锚表/读名屏序空置
_SPEC = upgrade_common.UpgradeLineSpec(
    log_prefix='行迹升级',
    stop_status='MATERIAL_CAPPED',
    ascend_screen=_TRACE_SCREEN,
    dungeon_title_areas=(),
    name_read_screens=(),
    reentry_hint='',
    trailblaze_per=_FARM_TRAILBLAZE_PER,
    ticket_per=_FARM_TICKET_PER,
)


class UpgradeTraceOp(SrOperation):
    """把面板当前技能升到当前上限(起点=面板态,终点=关面板回树态)。

    结果状态:MAX_LEVEL(已达最大等级,含升满当前上限语义)/ MATERIAL_CAPPED
    (材料不足判停,日志带收尾等级)/ POWER_CAPPED(券刷确认被开拓力不足
    拦截判停,可恢复——开拓力随时间恢复,续跑即继续;日志带收尾等级)/
    不在目标技能面板(起跑校验或循环内画面异动 fail——前者零消耗直落,
    后者经收尾关面板回树态)。券刷记账以结果框为成功证据:确认点击不动
    账,结果框在场才落账。

    补料优先级:通用材料补全 → 快速刷取券 → 手动战斗——通用材料非稀缺优先消耗;券免战斗次之;
    手动战斗划出 op 边界。缺料可合成形态(「使用通用材料补全」钮在场)授权补全(fill_generic
    默认 True)时优先补全、不刷取——刷取会被游戏以无可刷缺口拒绝;未授权补全且 farm_dungeon
    预算内才转券刷,缺口不可刷由 toast 正判+连点封顶兜底判停;材料合成形态券刷无收益,不走券刷。
    **farm_dungeon 发起前调用方必须向用户说明消耗并获明确同意**。
    """

    def __init__(self, ctx: SrContext, target: str, fill_generic: bool = True,
                 farm_dungeon: bool = False,
                 farm_times_per_round: int = -1, farm_rounds_max: int = 1):
        """
        :param ctx: 上下文
        :param target: 面板技能分类名(普攻/战技/终结技/天赋/秘技/欢愉技…)
        ——与面板读区现读分类等值校验,不符显式失败;不设固定枚举
        :param fill_generic: 缺料时是否自动确认补全(默认 True;双形态
        「材料补全」/「材料合成」确认框一并支持)
        :param farm_dungeon: 缺料时走花萼券刷路线补料(仅券刷——手动刷本
        划出 op 边界)。**真实消耗开拓力 10 + 券 1/次**
        :param farm_times_per_round: 券刷确认框连刷次数。正数 = 设到目标;
        -1(默认)= 点「^」拉满
        :param farm_rounds_max: 券刷轮数预算(耗尽转通用材料补全/判停)。
        默认 1——多轮连刷缺口由调用方显式续跑
        """
        self.target: str = target.strip()
        if not self.target:
            raise ValueError('target(面板技能分类名)不能为空')
        upgrade_common.validate_farm_params(farm_times_per_round, farm_rounds_max)
        self.fill_generic: bool = fill_generic
        self.farm_dungeon: bool = farm_dungeon
        self.farm_times_per_round: int = farm_times_per_round
        self.farm_rounds_max: int = farm_rounds_max
        SrOperation.__init__(self, ctx, op_name=gt('行迹升级') + '-' + self.target,
                             node_max_retry_times=24)
        self._farm_rounds: int = 0  #: 已执行的券刷轮数(结果框轮 settle 时增长,预算控制)
        self._farm_draws: int = 0  #: 券刷累计次数(确认框实际设到的值,券/开拓力消耗记账口径,与 char/LC 同名同义)
        self._farm_times_set: int = 0  #: 券刷记账判据位:确认框已设次数且未记账(非零);settle 落账或守卫拦截作废时清零
        self._chain_farm_done: bool = False  #: 券刷链内状态机:确认已点=True(窗口分支据此关窗而非再点券钮)
        self._capped: bool = False  #: 券刷确认被开拓力不足拦截判停(True=链状态机进清场模式,只关不发起)
        self._farm_window_wait_rounds: int = 0  #: 面板钮连续点击尝试数(「尝试发出即增」口径;toast 探测门控与漏检兜底封顶用,窗口/弹窗出现即复位)
        self._final_status: str | None = None  #: 终态 status(收尾节点携带落账)
        self._close_rounds: int = 0  #: 收尾关面板连等计数(纯定位区无界等待防线)
        self._feedback_clicks: int = 0  #: 反馈遮罩期连续盲点计数(连续 6 轮无面板锚判画面异动)
        self._buttonless_rounds: int = 0  #: 升级循环按钮带全空连续计数(连续 3 轮=材料不足灰态判停;任一按钮命中复位)
        self._end_level: int | None = None  #: 收尾面板等级(日志对照)
        if farm_dungeon:
            log.info('行迹升级: farm_dungeon 已启用(每次消耗开拓力 %d + 券 %d)',
                     _FARM_TRAILBLAZE_PER, _FARM_TICKET_PER)

    #------------------- 识别辅助 -------------------#

    def _read_panel_level(self) -> int | None:
        """面板技能等级(读区-面板等级 OCR「等级N」取当前值)。"""
        screen = self.screenshot()
        area = self.ctx.screen_loader.get_area(_TRACE_SCREEN, '读区-面板等级')
        results = self.ctx.ocr_service.get_ocr_result_list(
            image=screen, rect=area.pc_rect, crop_first=True)
        for r in results:
            m = re.search(r'等级\s*(\d+)', str(r.data or ''))
            if m:
                return int(m.group(1))
        return None

    def _read_panel_category(self) -> str | None:
        """面板技能分类现读文本(读区-技能分类首个非空行,strip 后返回)。

        等值校验在调用方与 target 比较——不设白名单,新命途分类免改码。"""
        screen = self.screenshot()
        area = self.ctx.screen_loader.get_area(_TRACE_SCREEN, '读区-技能分类')
        results = self.ctx.ocr_service.get_ocr_result_list(
            image=screen, rect=area.pc_rect, crop_first=True)
        for r in results:
            text = str(r.data or '').strip()
            if text:
                return text
        return None

    def _panel_category_ok(self) -> bool:
        """面板分类现读 == target(normalize 后等值)。"""
        category = self._read_panel_category()
        return category is not None and category == self.target

    #------------------- 节点图 -------------------#

    @operation_node(name='入口校验', is_start_node=True, node_max_retry_times=3)
    def check_entry(self) -> OperationRoundResult:
        """起跑闸(零消耗):面板态双锚校验,不符拦住点错节点。"""
        screen = self.last_screenshot
        if not self.round_by_find_area(screen, _TRACE_SCREEN, '开关-简略描述').is_success:
            return self.round_fail('不在面板态(简略描述开关不在场):'
                                   'agent 先在树态点开目标技能面板再调本 op')
        if not self._panel_category_ok():
            # OCR 瞬时噪声复读一次(防误拦零消耗起跑)
            time.sleep(1)
            if not self._panel_category_ok():
                # 面板开着别的技能:置 fail 终态经收尾关面板回树态(树态是 agent 重新选点的前置)
                self._final_status = '不在目标技能面板'
                return self.round_success('CLOSE_PANEL')
        return self.round_success()

    @node_from(from_name='入口校验')
    @node_from(from_name='券刷链')
    @operation_node(name='升级循环', node_max_retry_times=30)
    def upgrade_loop(self) -> OperationRoundResult:
        """flat loop(面板态):补全确认弹窗 → 满级+分类校验 → 按钮三态 → 券刷路由 → 全缺判停。
        判停/完成置 _final_status 后转收尾关面板;循环内画面异动(面板不在/分类不符)同走收尾 fail。
        升级反馈 = 全屏「行迹提升 等级X»Y」横幅(点空白关闭),由 ② 面板锚 miss 分态兜住;执行后统一等 _TRACE_SETTLE_SEC 重入。"""
        screen = self.last_screenshot

        # ⓪ 材料补全确认弹窗(fill_generic 路线点出后弹,模态盖住面板;
        # 「材料补全」/「材料合成」两形态确认框同款)——优先处理
        if self.round_by_find_area(screen, _TRACE_SCREEN, '标题-材料补全弹窗').is_success:
            if self.fill_generic:
                self.ctx.controller.click(
                    self.ctx.screen_loader.get_area(_TRACE_SCREEN, '按钮-确认材料补全').rect.center)
                log.info('行迹升级: 确认材料补全(消耗通用材料合成替代缺口)')
                return self.round_retry('材料补全已确认,等界面刷新', wait=2.5)
            # fill_generic=False 不应到达(下方缺料分支已拦);防御 = 取消+判停
            self.ctx.controller.click(
                self.ctx.screen_loader.get_area(_TRACE_SCREEN, '按钮-取消材料补全').rect.center)
            self._final_status = 'MATERIAL_CAPPED'
            self._end_level = self._read_panel_level()
            return self.round_retry('取消材料补全,转收尾关面板', wait=1.5)

        # ① 满级锚 + 分类校验(锚命中后必须确认面板就是目标技能——别的
        # 满级技能面板会误报)
        if self.round_by_find_area(screen, _TRACE_SCREEN, '文本-已达最大等级').is_success:
            if not self._panel_category_ok():
                self._final_status = '不在目标技能面板'
                return self.round_success('CLOSE_PANEL')
            log.info('行迹升级: %s 已达最大等级', self.target)
            self._final_status = 'MAX_LEVEL'
            return self.round_success('CLOSE_PANEL')

        # ② 面板态判定:开关不在 = 升级反馈横幅/特效期(全屏遮罩,除遮罩自身外 OCR 全盲,
        # 遮罩版式随技能描述长度浮动不可建档)或画面真异动。盲点右下安全域空白直到面板锚回归
        # (遮罩语义 = 「点击空白处关闭」,面板态该点也是关面板位);连续 6 轮仍无锚 = 画面真异动,判失配交 agent
        if not self.round_by_find_area(screen, _TRACE_SCREEN, '开关-简略描述').is_success:
            self._feedback_clicks += 1
            if self._feedback_clicks >= 6:
                self._final_status = '不在目标技能面板'
                return self.round_success('CLOSE_PANEL')
            self.ctx.controller.click(
                self.ctx.screen_loader.get_area(_TRACE_SCREEN, '点击区-关面板空白').rect.center)
            return self.round_retry('面板锚未现,点空白回界面', wait=2)
        self._feedback_clicks = 0

        # ③ 分类校验:面板在但显示的不是 target(选中态残留/切换未生效)
        if not self._panel_category_ok():
            self._final_status = '不在目标技能面板'
            return self.round_success('CLOSE_PANEL')

        # ④ 升级执行(两按钮同位不同文,find 按 text 区分)
        if self.round_by_find_area(screen, _TRACE_SCREEN, '按钮-快速升级').is_success:
            self._buttonless_rounds = 0
            self.ctx.controller.click(
                self.ctx.screen_loader.get_area(_TRACE_SCREEN, '按钮-快速升级').rect.center)
            return self.round_retry('快速升级已执行', wait=_TRACE_SETTLE_SEC)

        # ⑤ 缺料可合成形态(「使用通用材料补全」钮在场 = 缺口可由合成覆盖),补全优先于券刷:
        # 此形态点面板「快速刷取」会被游戏以无可刷缺口拒绝;未授权补全且 farm 预算内才转券刷
        # (缺口不可刷由 toast 正判+连点封顶兜底);均不可用判停
        if self.round_by_find_area(screen, _TRACE_SCREEN, '按钮-通用材料补全').is_success:
            self._buttonless_rounds = 0
            if self.fill_generic:
                self.ctx.controller.click(
                    self.ctx.screen_loader.get_area(_TRACE_SCREEN, '按钮-通用材料补全').rect.center)
                return self.round_retry('已点通用材料补全,等确认弹窗', wait=1.5)
            if self.farm_dungeon and self._farm_rounds < self.farm_rounds_max:
                return self.round_success('NEED_FARM')
            self._final_status = 'MATERIAL_CAPPED'
            self._end_level = self._read_panel_level()
            log.info('行迹升级: 缺专属材料(farm_dungeon/fill_generic 均未授权),'
                     '判停于等级 %s', self._end_level)
            return self.round_success('CLOSE_PANEL')

        # ⑤b 材料合成形态(原料已足):券刷无收益,不走券刷——补全/判停两出口
        if self.round_by_find_area(screen, _TRACE_SCREEN, '按钮-材料合成').is_success:
            self._buttonless_rounds = 0
            if self.fill_generic:
                self.ctx.controller.click(
                    self.ctx.screen_loader.get_area(_TRACE_SCREEN, '按钮-材料合成').rect.center)
                return self.round_retry('已点材料合成,等确认弹窗', wait=1.5)
            self._final_status = 'MATERIAL_CAPPED'
            self._end_level = self._read_panel_level()
            log.info('行迹升级: 材料合成形态(券刷无收益)且 fill_generic 未授权,'
                     '判停于等级 %s', self._end_level)
            return self.round_success('CLOSE_PANEL')

        # ⑥ 无补全钮形态:仅剩券刷路线(缺可刷材料时「快速刷取」钮在场)
        if self.farm_dungeon and self._farm_rounds < self.farm_rounds_max \
                and self.round_by_find_area(screen, _TRACE_SCREEN, '按钮-快速刷取').is_success:
            return self.round_success('NEED_FARM')

        # ⑦ 两按钮都不命中 = 灰态或过渡态。灰态两形态正判:「可提升至」标记在场(普通面板禁用钮)/
        # 按钮位灰字「材料不足」(星神面板形态,「可提升至」不在场)——判停。
        # 剩余 = 按钮暂隐过渡态:连续 3 轮按钮带全空兜底判停,计数在 ④⑤⑤b 命中处复位
        if self.round_by_find_area(screen, _TRACE_SCREEN, '文本-可提升至').is_success:
            self._final_status = 'MATERIAL_CAPPED'
            self._end_level = self._read_panel_level()
            log.info('行迹升级: 按钮为禁用态(全缺),判停于等级 %s', self._end_level)
            return self.round_success('CLOSE_PANEL')
        if self.round_by_find_area(screen, _TRACE_SCREEN, '按钮-材料不足').is_success:
            self._buttonless_rounds = 0
            self._final_status = 'MATERIAL_CAPPED'
            self._end_level = self._read_panel_level()
            log.info('行迹升级: 按钮为「材料不足」灰态,判停于等级 %s', self._end_level)
            return self.round_success('CLOSE_PANEL')
        self._buttonless_rounds += 1
        if self._buttonless_rounds >= 3:
            self._final_status = 'MATERIAL_CAPPED'
            self._end_level = self._read_panel_level()
            log.info('行迹升级: 按钮带连续 %d 轮全空,判停于等级 %s',
                     self._buttonless_rounds, self._end_level)
            return self.round_success('CLOSE_PANEL')
        # 按钮暂隐过渡态:纯等待,不点空白——面板锚在场时点空白 = 关面板位,
        # 会把面板点掉后误判「不在目标技能面板」,灰态判停防线也永不收敛
        return self.round_retry('按钮暂隐,等待回归', wait=2)

    @node_from(from_name='升级循环', status='NEED_FARM')
    @operation_node(name='券刷链', timeout_seconds=300, node_max_retry_times=30)
    def farm_ticket_chain(self) -> OperationRoundResult:
        """花萼券刷链:面板「快速刷取」→ 培养资源窗口 → 花萼行券按钮(行锚+按钮双锚,防误点「进入」)
        → 快速刷取弹窗(设次数+确认)→ 结果框 = 领奖完成 = 唯一成功证据(settle 落账)→ 关窗回面板。
        开拓力守卫为探测首位(全局模态在场时其余锚全盲):命中 = 确认被拦未成交,点「取消」清场
        (「确认」= 星琼购开拓力,永不触碰),置 _capped 可恢复判停,禁止对 _farm_rounds 减法回滚;
        清场模式各态只关不发起,面板态转 CLOSE_PANEL 不回升级循环;连刷轮询慢询不计重试,上限 = 节点 timeout_seconds。"""
        screen = self.last_screenshot

        # ⓪ 开拓力守卫(探测序列首位,理由见 docstring):确认刷取被拦
        if self.round_by_find_area(screen, _POWER_REPLENISH_DIALOG,
                                   '标题-开拓力补充弹窗').is_success:
            result = self.round_by_find_and_click_area(
                screen, _POWER_REPLENISH_DIALOG, '按钮-取消',
                until_not_find_all=[(_POWER_REPLENISH_DIALOG, '标题-开拓力补充弹窗')],
                pre_delay=0.5, success_wait=1.5, retry_wait=1.5,
            )
            # 仅清判据位(本轮未成交未记账,不动历史账):禁止对 _farm_rounds 做减法——
            # 记账点在结果框轮 settle,守卫时本轮尚未 settle,天然零回滚
            self._farm_times_set = 0
            if not self._capped:
                self._capped = True
                self._final_status = 'POWER_CAPPED'
                log.info('行迹升级: 券刷确认被开拓力不足拦截,本轮未成交——'
                         '原路清场返回面板态后关面板(开拓力随时间恢复,续跑即继续)')
            if result.is_success:
                return self.round_retry('补充弹窗已取消,清场中', wait=1.5)
            return result

        # 快速刷取弹窗在:清场模式只点其取消(原路清场,不发起刷取);正常
        # 分未确认(设次数+确认)/连刷进行中(确认钮已消失慢询)
        if self.round_by_find_area(screen, _FAST_FARM_DIALOG, '标题-快速刷取弹窗').is_success:
            self._farm_window_wait_rounds = 0
            if self._capped:
                result = self.round_by_find_and_click_area(
                    screen, _FAST_FARM_DIALOG, '按钮-取消',
                    until_not_find_all=[(_FAST_FARM_DIALOG, '标题-快速刷取弹窗')],
                    pre_delay=0.5, success_wait=1.5, retry_wait=1.5,
                )
                if result.is_success:
                    return self.round_retry('选次数确认框已取消,清场中', wait=1.5)
                return result
            if self.round_by_find_area(
                    screen, _FAST_FARM_DIALOG, '按钮-确认快速刷取').is_success:
                # 幂等判据:判据位非零 = 已设未记账(确认未生效重入轮),
                # 跳过设次数只重发确认
                if self._farm_times_set == 0:
                    set_result = self._set_farm_times(self.farm_times_per_round)
                    if not set_result.is_success:
                        return set_result
                self.ctx.controller.click(
                    self.ctx.screen_loader.get_area(_FAST_FARM_DIALOG, '按钮-确认快速刷取').rect.center)
                # 事务式记账:确认点击不动账——置链状态位后慢询,账在结果框
                # 轮 settle;判据位保持非零(「已设未记账」),确认未生效重入
                # 轮据此跳过设次数只重发确认
                self._chain_farm_done = True
                return self.round_wait('连刷进行中', wait=_FARM_POLL_SEC)
            return self.round_wait('连刷进行中,慢询等待', wait=_FARM_POLL_SEC)

        # 结果框(领奖完成 = 确认点击生效的成功证据):settle 落账后关闭回
        # 资源窗口;清场模式轮判据位已零,settle 幂等无操作,行为等价「只关」
        if self.round_by_find_area(screen, _FAST_FARM_RESULT, '按钮-关闭刷取结果').is_success:
            self._farm_window_wait_rounds = 0
            self._settle_farm_accounting()
            self.ctx.controller.click(
                self.ctx.screen_loader.get_area(_FAST_FARM_RESULT, '按钮-关闭刷取结果').rect.center)
            return self.round_retry('刷取结果框已关,回资源窗口', wait=1.5)

        # 资源窗口:清场模式或确认已点 → 一律关窗回面板态(不得再点券钮发起新一轮刷取);
        # 正常且券未确认时行锚+券按钮双锚在场才点——防误点「进入」副本(进入按钮同行右侧,
        # 走到挑战画面是设计外链路)
        if self.round_by_find_area(screen, _RESOURCE_WINDOW_SCREEN, '标题-培养资源窗口').is_success:
            self._farm_window_wait_rounds = 0
            if self._capped or self._chain_farm_done:
                result = self.round_by_find_and_click_area(
                    screen, _RESOURCE_WINDOW_SCREEN, '按钮-关闭资源窗口',
                    until_not_find_all=[(_RESOURCE_WINDOW_SCREEN, '标题-培养资源窗口')],
                    pre_delay=0.5, success_wait=1.5, retry_wait=1.5,
                )
                if result.is_success:
                    return self.round_retry('资源窗口已关,回面板态', wait=1)
                return result
            if not self.round_by_find_area(
                    screen, _RESOURCE_WINDOW_SCREEN, '行锚-本周可领取奖励次数').is_success:
                return self.round_wait('资源窗口行锚未现,等加载', wait=1.5)
            self.ctx.controller.click(
                self.ctx.screen_loader.get_area(_RESOURCE_WINDOW_SCREEN, '按钮-花萼行券按钮').rect.center)
            return self.round_retry('已点花萼行券按钮,等快速刷取弹窗', wait=2)

        # 面板态两态(非清场):链内收口回落(_chain_farm_done=True)→ 复位交回升级循环重判;
        # 链入口(False,窗未开)→ 点面板「快速刷取」开窗,点前探无可刷缺口 toast 正判
        # (仅前两次点击后的轮探测,防慢开窗误读),命中即判停;漏检由连点封顶(spec.farm_open_max_attempts)兜底
        if self.round_by_find_area(screen, _TRACE_SCREEN, '开关-简略描述').is_success:
            if self._capped:
                # 清场模式面板态:不得回「回面板」交升级循环(判停后重入违反可恢复判停语义),返回 CLOSE_PANEL;
                # 已在面板态,读收尾等级一次供日志对照
                self._chain_farm_done = False
                self._farm_window_wait_rounds = 0
                if self._end_level is None:
                    self._end_level = self._read_panel_level()
                log.info('行迹升级: 开拓力不足判停(POWER_CAPPED)清场完成,'
                         '等级 %s,转收尾关面板', self._end_level)
                return self.round_success('CLOSE_PANEL', wait=1)
            if self._chain_farm_done:
                self._chain_farm_done = False
                self._farm_window_wait_rounds = 0
                return self.round_success('回面板', wait=1)
            if self._farm_window_wait_rounds >= _SPEC.farm_open_max_attempts:
                self._final_status = 'MATERIAL_CAPPED'
                self._end_level = self._read_panel_level()
                self.save_screenshot(prefix='行迹面板快速刷取')
                log.info('行迹升级: 面板快速刷取连续未开窗(toast 漏检,兜底封顶),'
                         '现场已截图,判停收口')
                return self.round_success('CLOSE_PANEL')
            if upgrade_common.no_farm_gap_toast_hit(self, _TRACE_SCREEN,
                                                    self._farm_window_wait_rounds):
                self._farm_window_wait_rounds = 0
                self._final_status = 'MATERIAL_CAPPED'
                self._end_level = self._read_panel_level()
                self.save_screenshot(prefix='行迹面板快速刷取')
                log.info('行迹升级: 无可刷缺口(游戏 toast 命中),判停收口')
                return self.round_success('CLOSE_PANEL')
            self.ctx.controller.click(
                self.ctx.screen_loader.get_area(_TRACE_SCREEN, '按钮-快速刷取').rect.center)
            self._farm_window_wait_rounds += 1
            return self.round_retry('已点面板快速刷取,等资源窗口', wait=1.5)

        return self.round_wait('券刷链过渡态,慢询等待', wait=_FARM_POLL_SEC)

    def _settle_farm_accounting(self) -> None:
        """本轮券刷记账(幂等):结果框「按钮-关闭刷取结果」在场 = 领奖完成
        = 确认点击生效的成功证据(单节点状态机本就逐轮探测结果框,无
        char/LC 的 helper success 第二记账点);以 _farm_times_set 非零为
        未记账判据,记账后归零,重入轮不重复计。"""
        upgrade_common.settle_farm_accounting(self, _SPEC)

    def _set_farm_times(self, target: int) -> OperationRoundResult:
        """确认框内把连刷次数设到目标:target=-1 = 点「^」拉满;正数 = OCR 读「刷取次数 N」现值 →
        点「+」补差值 → 达标即成。入口先清判据位(实际设到的值在成功路径写入):设置失败不得残留
        旧值,否则重入轮会拿旧判据跳过设次数直接确认。"""
        return upgrade_common.set_farm_times(self, _SPEC, target)

    def _read_farm_times(self) -> int | None:
        """确认框「刷取次数 N」OCR 取 N。"""
        return upgrade_common.read_farm_times(self)

    @node_from(from_name='入口校验', status='CLOSE_PANEL')
    @node_from(from_name='升级循环', status='CLOSE_PANEL')
    @node_from(from_name='券刷链', status='CLOSE_PANEL')  # 券刷链 toast 正判/连点封顶判停(缺此边会被兜底边静默接回升级循环)
    @operation_node(name='收尾关面板', timeout_seconds=60, node_max_retry_times=8)
    def close_panel(self) -> OperationRoundResult:
        """一切出口的必经:点空白关面板回树态,落 _final_status。
        空白区取右下安全域(面板态右下是升级/补全/刷取按钮带,误触升级 = 真实材料消耗;
        避让清单见画面档「点击区-关面板空白」)。防线 = 连等封顶 + 节点限 60s,未关闭显式失败。"""
        final = self._final_status if self._final_status else 'MAX_LEVEL'
        screen = self.last_screenshot
        if not self.round_by_find_area(screen, _TRACE_SCREEN, '开关-简略描述').is_success:
            # MISS = 面板已关(反馈遮罩由升级循环 ② 的盲点循环清理,到本节点
            # 时遮罩不应存在):落账
            log.info('行迹升级: 收尾完成,面板已关,终态 %s,等级 %s',
                     final, self._end_level)
            return self.round_success(final, wait=1)
        if self._close_rounds >= _CLOSE_PANEL_MAX_ROUNDS:
            return self.round_fail('面板连续未关闭(空白点击未生效),交调用方处置')
        self.ctx.controller.click(
            self.ctx.screen_loader.get_area(_TRACE_SCREEN, '点击区-关面板空白').rect.center)
        return self.round_retry('关闭面板,返回树态', wait=1.5)
