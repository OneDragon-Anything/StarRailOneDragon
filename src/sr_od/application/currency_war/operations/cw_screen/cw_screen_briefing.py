"""货币战争 简报 op(开局序列第一步):观察敌人词缀/位面序 boss/敌人难度(落状态容器 enemy_affixes/plane_bosses)
+ 词缀效果采集(best-effort)+ 点「下一步」,完成承诺固定时长 BRIEFING_SETTLE_S。
观察 node = 画面身份门「标识-本场对局首领」+ 调 observe_briefing_screen(三读数:读到非空恒覆写/读空跳过写);
首领名归一失败/词缀纠名失败 = 失败零写零上报返回主循环,词缀失败那一路效果点采先照跑(采集名用原样名字,新词缀靠它进名单)。
成功后点词缀采效果(点采对注册表比对幂等,一致即跳过);决策动作 node = 顶部落地复查(标识不在 = 已离开 → success)后点「下一步」。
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

    SCREEN_NAME: ClassVar[str] = '货币战争-简报'
    MARK_AREA: ClassVar[str] = '标识-本场对局首领'

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-简报(开局序列)')
        # 「下一步」已发待落地复查标志:决策动作 node 顶部复查,标识不在 = 已离开简报 → success;
        # 标识在 = 点击未落地 → 重点
        self._click_pending: bool = False

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """画面身份门 + 调底层函数一次(认一遍 + 上报)→ 成功后点词缀采效果;门 miss = round_fail 交编排壳按步分流。
        三读数每次进简报屏都重读(一局内恒定,重读成本 = 区域 OCR,还能自愈首次误读);
        词缀效果点采对注册表幂等,失败不阻塞推进(best-effort;write_affix_effects 本轮内存不生效,下轮 import 生效)。"""
        screen = self.last_screenshot
        if not self.round_by_find_area(
                screen, CwScreenBriefing.SCREEN_NAME, CwScreenBriefing.MARK_AREA,
                crop_first=False).is_success:
            return self.round_fail('非简报屏')
        obs = cw_sim_ports.sim_or_live_observation(
            CwScreenBriefing.SCREEN_NAME, self._observe_live)
        if isinstance(obs, OperationRoundResult):
            return obs
        return self.round_success(wait=0)

    def _observe_live(self) -> 'CwScreenBriefingObs | OperationRoundResult':
        """live 观察读链:调底层函数一次,成功以后点词缀采效果(sim 生成器产物不走本链)。
        读数都取自没点过词缀的画面(效果浮层弹出来以后不读数)。首领名归一/词缀纠名失败 = round_fail 零写零上报,
        词缀失败那一路效果点采先照跑(采集名用原样名字,新词缀靠它进名单,下一轮纠名精确命中)。"""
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
            # 词缀效果采集(best-effort):采集名必须用纠名后的规范名——tooltip 标题按它才找得到,
            # 误读名不会被当成新名写进名单;纠名失败用原样名字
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
        上轮已发而标识不在 = 已离开简报 → success 返回主循环;标识在 = 点击未落地 → 重点。
        循环推进用 round_wait 不烧节点重试预算(不收敛 = 策略实现 bug,无防御上限)。"""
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
        # 点「下一步」后不读屏判是否已转移:由下一轮重入的标识观察裁决,
        # success 的返回等待 = BRIEFING_SETTLE_S
        self._click_pending = True
        return self.round_wait('点「下一步」已发,重入观察裁决')

    def _collect_affix_effects(self, affixes_pos: dict[str, Point]) -> dict[str, str]:
        """固定采集:每词缀点采 OCR 效果 → 跟注册表文件(affix_effects_data.py,经 load_affix_effects_from_file)比,
        新名/不一致 → 存 tooltip 截图(affix_shots/<词缀>.png)+ 收集写回注册表;一致 → 跳过。
        tooltip 机制:点词缀弹效果 tooltip(词缀条上方,切换不关旧)。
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
                continue  # 注册表已有且效果一致,跳过不重采
            save_affix_screenshot(_shot, name)  # 截图文件名 = 词缀名
            updates[name] = _effect
            log.info('[cw-briefing] 词缀 %s 与注册表不一致/新名(注册:%r 采到:%r)→ 截图 + 收集',
                     name, _registered.get(name, ''), _effect)
        return updates
