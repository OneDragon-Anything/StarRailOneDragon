"""货币战争 简报 op(开局序列第一步)。

简报观察(敌人词缀/位面序 boss/敌人难度)+ 词缀效果采集(best-effort)
+ 点「下一步」,完成承诺 = 固定时长(BRIEFING_SETTLE_S,识别标志命中后 ~1s)。

下游链路(不变):状态容器 ``enemy_affixes`` → 线分词缀分量(cw_affinity_table
吃怕表,统一阵容评分迭代起);
``plane_bosses``(位面序真值,字段语义 = cw_game_state 对应字段注释)
→ 线分 boss 分量。

形态(画面 op 两段式:观察 node → 决策动作 node,直继承 SrOperation):
观察 node = 画面身份门(id_mark「标识-本场对局首领」,miss = round_fail
返回主循环重新判定)+ 调底层函数 ``observe_briefing_screen`` 一次(同目录
cw_screen_briefing_observer.py:认一遍 + 上报——三读数落状态容器,统一写语义:读到非空恒覆写 /
读空跳过写;词缀登记进效果账本。``analyze_screen`` 在简报画面上调的也是它,识别只有那一段)。
首领名归一失败 / 词缀名纠名失败 = 这一轮失败,零写零上报返回主循环重新观察;词缀失败
那一路效果点采先照跑(采集名用原样名字,新词缀靠它进名单,下一轮纠名就精确命中)。成功以后
点词缀采效果(依赖 OCR 逐词缀点采,摸帧逻辑不进 kernel;点哪里取自认一遍的读数、点采名用
纠名后的规范名;每次进简报屏都重读重采,点采对注册表比对自身幂等,一致即跳过,无重复收集)。决策动作 node = 落地复查顶部(「下一步」
已发 → 标识不在 = 已离开简报 → success 返回主循环(wait=BRIEFING_SETTLE_S);标识在 =
点击未落地 → 重点)→ 点「下一步」+ 置位 → round_wait 循环推进(不烧节点重试预算;
不收敛 = 策略实现 bug 响亮暴露,无防御上限)。装了模拟后端时观察结果由它出(读屏点经
``sim_or_live_observation`` 改道),不走上面的实机读链;行为支撑 = 画面 op、底层函数、读法
各自的测试 + 入口链上的接线测试(测试面 = sr-od-test 的
operations/cw_screen/test_cw_screen_briefing.py、test_cw_screen_briefing_observer.py、
operations/test_cw_entry_start.py)。
"""
import contextlib
import time
from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult

# 日志走框架 logger 'OneDragon'(裸模块 logger 无 handler,日志不可见)。
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_screen_report.briefing import (
    CwScreenBriefingObs,
)
from sr_od.application.currency_war.obs.cw_briefing_obs import (
    load_affix_effects_from_file,
    read_affix_effect,
    save_affix_screenshot,
    write_affix_effects,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen.cw_flow_const import (
    BRIEFING_SETTLE_S,
)
from sr_od.application.currency_war.operations.cw_screen.cw_screen_briefing_observer import (
    observe_briefing_screen,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )


class CwScreenBriefing(CwOperation):
    """简报:识别简报 → 读词缀/boss/难度(report 落状态容器)+ 词缀效果采集 → 点下一步(落地复查后返回主循环)。
    起点:货币战争-简报画面;终点:读完词缀/boss/难度并点下一步,画面离开(返回主循环)。"""

    #: screen_info 画面(currency_war_briefing.yml):id_mark 标识-本场对局首领
    #: + 按钮-下一步 + 区域-词缀行 + 区域-首领行。
    SCREEN_NAME: ClassVar[str] = '货币战争-简报'
    MARK_AREA: ClassVar[str] = '标识-本场对局首领'

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-简报(开局序列)')
        # 「下一步」已发待落地复查标志:落地复查住决策动作 node 顶部——
        # 标识不在 = 已离开简报(过渡完成)→ success 返回主循环;标识在 =
        # 点击未落地 → 重点。
        self._click_pending: bool = False

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """画面身份门 + 调底层函数一次(认一遍 + 上报)→ 成功后点词缀采效果。

        门 miss = round_fail 早退交编排壳按步分流(现役首闸同 status)。
        门 hit → 底层函数把这一帧的读数写进状态容器(sim 装配下换成生成器产物)。
        三读数每次进简报屏都重读(无已读跳过守卫——一局内恒定,重读成本 = 区域 OCR,
        自愈首次误读);词缀效果点采对注册表比对自身幂等;点采失败不阻塞推进
        (best-effort;write_affix_effects 本轮内存不生效,下轮 import 生效)。"""
        screen = self.last_screenshot
        if not self.round_by_find_area(
                screen, CwScreenBriefing.SCREEN_NAME, CwScreenBriefing.MARK_AREA,
                crop_first=False).is_success:
            return self.round_fail('非简报屏')
        # 读屏点改道(sim 统一金路径生成器):装了后端 → 生成器产物
        #(经同名 report 落状态容器);否则调底层函数。首领归一失败 = round_fail
        # 原样返回主循环。
        obs = cw_sim_ports.sim_or_live_observation(
            CwScreenBriefing.SCREEN_NAME, self._observe_live)
        if isinstance(obs, OperationRoundResult):
            return obs
        return self.round_success(wait=0)

    def _observe_live(self) -> 'CwScreenBriefingObs | OperationRoundResult':
        """live 观察读链:调底层函数一次,成功以后点词缀采效果(sim 生成器产物不走本链)。

        读数都取自没点过词缀的画面(效果浮层都弹出来以后不读数)。首领名归一失败 /
        词缀名纠名失败 = round_fail 早退(零写零上报),由调用 node 原样返回主循环;
        词缀失败那一路效果点采先照跑(采集名用原样名字——新词缀靠这一步进名单文件,
        下一轮重读纠名就精确命中)。"""
        result = observe_briefing_screen(
            self.ctx, self.last_screenshot, session=self._session())
        briefing = result.briefing
        if result.boss_name_unlisted:
            # 归一失败 = 观察失败:本轮早退,零写零上报(外循环重观察重读)。
            log.warning('简报首领 boss 名两段归一失败,观察失败交回重读(零写零上报): %s',
                        result.reading.bosses)
            return self.round_fail('boss 读数两段归一失败(①精确/②LCS 皆未中),零写零上报交回重观察')
        affixes_pos = result.reading.affixes_pos
        if affixes_pos:
            log.info('简报词缀读得(观察): %s', [n for n, _ in affixes_pos])
            # 词缀效果采集(随迁职责):每词缀点采 OCR 效果,与注册表比对,新名/不一致
            # → 截图 + 写回注册表(best-effort)。采集名 = 纠名后的规范名(tooltip 标题
            # 按它找才找得到,误读名也不会被当成新名写进名单);纠名失败时用原样名字。
            collect_names = (result.reading.affixes_canonical
                             if result.reading.affixes_canonical is not None
                             else [n for n, _ in affixes_pos])
            with contextlib.suppress(Exception):
                _updates = self._collect_affix_effects(
                    dict(zip(collect_names, (p for _, p in affixes_pos), strict=True)))
                if _updates:
                    write_affix_effects(_updates)
        if result.affix_name_unlisted:
            log.warning('简报词缀名纠名失败(有对不上名单的名字),观察失败交回重读(零写零上报): %s',
                        [n for n, _ in affixes_pos])
            return self.round_fail('词缀读数两段纠名失败(①精确/②LCS 皆未中),零写零上报交回重观察')
        if briefing is None:
            return self.round_fail('观察载荷缺失,零写零上报交回重观察')
        if result.reading.bosses:
            log.info('简报首领读得(位面序,两段转换归一后,观察): %s',
                     result.reading.bosses_canonical)
        else:
            # 空读也要可见(读空 = report 跳过写,与读得覆写可区分)。
            log.info('简报首领未读到(read_bosses 空:区域-首领行 OCR 无 4-8 字中文名)')
        if result.reading.enemy_difficulty is not None:
            log.info('简报敌人难度读得(观察): %s', result.reading.enemy_difficulty)
        return briefing

    def _session(self) -> 'StrategySession | None':
        match = getattr(self.ctx, 'cw_match', None)
        return getattr(match, 'session', None)

    @node_from(from_name='观察')
    @operation_node(name='决策动作', node_max_retry_times=10)
    def act(self) -> OperationRoundResult:
        """落地复查(顶部)→ 点「下一步」+ 置位 → round_wait。

        落地复查(观察驱动,零验证(用户裁定:动作层不做效果验证,判效归下一帧观察)形态):上轮「下一步」已发 → 标识不在
        = 已离开简报 → success 返回主循环;标识在 = 点击未落地 → 重点。循环推进
        = round_wait(不烧节点重试预算;不收敛 = 策略实现 bug 响亮暴露,
        无防御上限)。"""
        if self._click_pending:
            self._click_pending = False
            if not self.round_by_find_area(
                    self.last_screenshot, CwScreenBriefing.SCREEN_NAME,
                    CwScreenBriefing.MARK_AREA, crop_first=False).is_success:
                log.info('[cw-flow-briefing] 已离开简报(重入观察裁决,观察直写状态容器完成)')
                return self.round_success('已离开简报(重入观察裁决)',
                                          wait=BRIEFING_SETTLE_S)
        # 点「下一步」离开简报(下一画面由上层编排/入口链调度)。
        _click = self.round_by_find_and_click_area(
            self.last_screenshot, CwScreenBriefing.SCREEN_NAME, '按钮-下一步',
            success_wait=2, crop_first=False,
        )
        if not _click.is_success:
            return self.round_retry('未找到「下一步」按钮')
        # 机械部分完成即结束本次访问(零验证(用户裁定:动作层不做效果验证,判效归下一帧观察):不读屏判「是否已转移」——已离开与否由下一轮
        # 重入的标识观察裁决,裁决 success 的返回等待 = BRIEFING_SETTLE_S,
        # 识别标志命中后动画完结口径不变)。
        self._click_pending = True
        return self.round_wait('点「下一步」已发,重入观察裁决')

    def _collect_affix_effects(self, affixes_pos: dict[str, Point]) -> dict[str, str]:
        """固定采集:每词缀点采 OCR 效果 → 跟注册表文件(``affix_effects_data.py`` 最新)比,新名/不一致 → 截图 + 收集(写回注册表)。

        对比目标 = 注册表文件最新(``load_affix_effects_from_file``);没该词缀(新名)
        或效果不一致 → 存 tooltip 截图(``affix_shots/<词缀>.png``)+ 收集;一致 → 跳过。
        tooltip 机制(实机):点词缀弹效果 tooltip(词缀条上方,切换不关旧)。
        """
        _registered = load_affix_effects_from_file()       # 注册表文件最新(对比目标)
        updates: dict[str, str] = {}
        for name, center in affixes_pos.items():
            self.ctx.controller.click(center)
            time.sleep(1.2)  # MCP click 异步(~1s 落地)+ tooltip 弹出动画
            _shot = self.screenshot()
            _effect = read_affix_effect(self.ctx, _shot, name)
            if not _effect:
                log.info('[cw-briefing] 词缀 %s 效果未采到(OCR 失败)', name)
                continue
            if _effect == _registered.get(name, ''):
                continue  # 注册表有且采到一致 → 跳过(已准,不用对账)
            save_affix_screenshot(_shot, name)             # 存截图(对账,文件名=词缀名)
            updates[name] = _effect
            log.info('[cw-briefing] 词缀 %s 与注册表不一致/新名(注册:%r 采到:%r)→ 截图 + 收集',
                     name, _registered.get(name, ''), _effect)
        return updates
