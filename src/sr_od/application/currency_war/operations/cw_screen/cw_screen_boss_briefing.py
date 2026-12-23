"""货币战争 BOSS 简报 op:识别阵营徽记模板「标识-阵营徽记」(「强敌」片段判别兜底)
→ 点空白推进 → 直接返回主循环重新判定。游戏行为 = 点掉后回备战并自动弹商店
(例外:战斗中崩溃重进的局商店被游戏侧锁死只能出战,见 economy.md「恢复局商店锁死」)。
本分支必须先于阶段二的备战认领(CwOperation.current_prep_screen):boss 简报帧横幅遮挡观察,误落备战分支会反复空转。
观察 node = 横幅门 + 读屏(sim 后端走生成器产物,否则调 observe_boss_briefing_screen);决策动作 node = 点空白一次即 success。
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING, ClassVar

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.kernel.cw_obs_core import area_center
from sr_od.application.currency_war.kernel.cw_screen_report.boss_briefing import (
    CwScreenBossBriefingObs,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.operations.cw_screen.cw_screen_boss_briefing_observer import (
    observe_boss_briefing_screen,
)
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

if TYPE_CHECKING:
    from sr_od.application.currency_war.kernel.cw_strategy_session import (
        StrategySession,
    )

# ===== boss 简报两画面判别 =====
# 用「强敌」片段判别而不用交互文案:boss 简报与位面过渡共享「点击空白处继续」文案,共享文案不作判据
# 三处共用本判别(op 内兜底/CwScreenBattleWait 完成白名单/loop 位面过渡身份分支),改判别面须三处同步

#: 「强敌」判别片段,双形态:简体「强敌」+繁首「強敌」,OCR 输出随渲染波动。
#: 勿改回全词「强敌来袭」:「来袭」二字可误读。
BOSS_BRIEFING_TOKENS: tuple[str, ...] = ('强敌', '強敌')


def is_boss_briefing_texts(texts: list[str]) -> bool:
    """全帧 OCR 文本 → 是否 boss 简报画面(纯函数;判别单一源)。"""
    return any(tok in (t or '') for t in texts for tok in BOSS_BRIEFING_TOKENS)


def read_ocr_texts(ctx, screen) -> list[str]:
    """全帧 OCR 文本(共享判别用;同帧多次读由 ocr_service 按 image 缓存)。"""
    return [r.data for r in ctx.ocr_service.get_ocr_result_list(
        image=screen, rect=None, color_range=None, crop_first=False)]


class CwScreenBossBriefing(CwOperation):
    """BOSS 简报:识别「强敌来袭」→ 点空白 → 返回主循环重新判定。
    起点:货币战争-BOSS 简报出现;终点:已点空白推进,画面离开(返回主循环)。"""

    SCREEN_NAME: ClassVar[str] = '货币战争-BOSS简报'
    # 横幅识别标志用阵营徽记模板(二值化匹配,免疫 OCR 误读);标题 OCR 会被误读,不能作识别标志
    MARK_AREA: ClassVar[str] = '标识-阵营徽记'
    PROMPT_AREA: ClassVar[str] = '提示-点击空白处继续'
    BLANK_AREA: ClassVar[str] = '区域-空白点击'

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-BOSS简报')
        # 观察结果(观察 node 产物;门早退轮不装载)。
        self._obs: CwScreenBossBriefingObs | None = None

    @operation_node(name='观察', is_start_node=True)
    def observe(self) -> OperationRoundResult:
        """横幅门:徽记模板 miss → 「强敌」片段判别兜底(判别面三处共用,禁顺手复制);
        不在 = 已推进 → 早退 success 返回主循环重新判定。
        在 → obs 装载 + report(boss 类型直定,目标 = 现 hist;match/gs 缺席跳过)。"""
        screen = self.last_screenshot
        banner_hit = self.round_by_find_area(
            screen, CwScreenBossBriefing.SCREEN_NAME, CwScreenBossBriefing.MARK_AREA,
            crop_first=False).is_success
        if not banner_hit:
            # 模板命中后仍做片段判别兜底:横幅动画相位可能致模板 miss,按全帧 OCR 文本再判一次
            banner_hit = is_boss_briefing_texts(read_ocr_texts(self.ctx, screen))
        if not banner_hit:
            # 横幅已退 = 点空白已生效推进 → 直接失败返回主循环重判。
            log.info('[cw-flow-boss] 横幅已退(点空白已生效)→ 交回外循环重判')
            return self.round_success('BOSS 简报推进完成,交回外循环重判')
        obs = cw_sim_ports.sim_or_live_observation(
            CwScreenBossBriefing.SCREEN_NAME, self._observe_live)
        self._obs = obs
        return self.round_success(wait=0)

    def _session(self) -> StrategySession | None:
        match = getattr(self.ctx, 'cw_match', None)
        return getattr(match, 'session', None)

    def _observe_live(self) -> CwScreenBossBriefingObs:
        """live 观察读链:调底层函数 ``observe_boss_briefing_screen`` 一次(首领节点直定 + 环境发放检查);
        sim 生成器产物不走本链。"""
        result = observe_boss_briefing_screen(
            self.ctx, self.last_screenshot, session=self._session())
        return result.briefing

    @node_from(from_name='观察')
    @operation_node(name='决策动作', node_max_retry_times=8)
    def act(self) -> OperationRoundResult:
        """点空白推进体:读「区域-空白点击」center(缺失 → fail 留存证据缺建档)
        → 点空白 → success 结束本次访问(横幅退场由外循环重派后的下一次入口门判定)。"""
        blank = area_center(self.ctx, CwScreenBossBriefing.BLANK_AREA,
                            CwScreenBossBriefing.SCREEN_NAME)
        if blank is None:
            return self.round_fail('BOSS 简报缺「区域-空白点击」建档')
        log.info('[cw-flow-boss] 强敌来袭横幅命中 → 点空白 (%s,%s)', blank.x, blank.y)
        # 防吞点击(mouse_move 先,overlay 族同款)
        if cw_sim_ports.mechanical_io_allowed():
            self.ctx.controller.mouse_move(blank)
            self.ctx.controller.click(blank)
        else:
            # sim 模式下本点击必须走 click_answer 端口:直连点击会让 sim 状态副本零反应、横幅永驻,
            # 外循环重派风暴;本屏推进通道只有这个点击源
            cw_sim_ports.click_answer(
                self, CwScreenBossBriefing.SCREEN_NAME,
                CwScreenBossBriefing.BLANK_AREA, None, None)
        time.sleep(1.0)   # click 异步落地 + 横幅退场动画
        return self.round_success('点空白已发,交回外循环重判')
