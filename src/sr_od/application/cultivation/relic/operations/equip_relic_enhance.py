"""背包-遗器选中件 → 强化 operation(遗器养成线,与 EquipRelicOp/EquipLightConeOp 同族)。
入口 = 选中件底部按钮:未满级「强化」、满级「重掷」(按钮位互斥,满级件无强化入口)。max 档自动置入一次填满;强化界面没有「每次+3」独立置入控件,plus3 档不可用(需逐槽置入改造),机制口径见 skills/sr-od-game-coach/references/mechanics/relic-enhancement.md。
前置:背包-遗器界面且目标件已选中(前置导航 = SelectBagRelicOp);起点不符显式失败。
⚠️ 真实消耗:经验材料(自动置入按「4星及以下」筛选填入)+ 信用点(满强化 11 万+/件),发起前自行确认消耗可接受。
"""

import re
import time

from cv2.typing import MatLike

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation

_BAG_RELIC_SCREEN: str = '背包-遗器'
_ENHANCE_SCREEN: str = '遗器强化'
_RESULT_SCREEN: str = '遗器强化结果'

# 强化执行动画+结果横幅的稳定等待(等级提升横幅含词条对比动画)
_ENHANCE_SETTLE_SEC: float = 4.0
# 强化后等级连读的重试间隔(结果动画期内单次 OCR 可能读空)
_LEVEL_RETRY_SEC: float = 0.8
# 满级等级(收尾核验的 MAX_LEVEL 等级闸门)
_MAX_LEVEL: int = 15
# 等级读数的「+N」解析(N 1-15)
_LEVEL_RE = re.compile(r'\+\s*(\d{1,2})')


class EquipRelicEnhanceOp(SrOperation):
    """把背包中已选中的遗器强化到满级/目标等级。
    起点:背包-遗器(目标件已选中);终点:背包-遗器(强化完成)。
    副作用:消耗遗器经验材料与信用点。

    成功口径(三样齐才成功,由收尾核验把关):终态等级达标(满级 15 或
    target_level,且强化后等级读数可读、不低于强化前)→ 关闭点击已发出
    → 回到背包-遗器且目标件仍选中(底部强化/重掷按钮)。任一不满足即
    失败,失败文案带真因。

    结果状态:MAX_LEVEL(强化至满级)/ REACHED_TARGET(达 target_level 停) /
    ALREADY_MAX(起点已是满级件)。
    """

    def __init__(self, ctx: SrContext,
                 auto_insert: str = 'max',
                 target_level: int | None = None):
        """
        :param ctx: 上下文
        :param auto_insert: 自动置入档位——'max' = 一键填满(默认,实测直通满级);
        'plus3' = 每次+3 档(强化界面无该独立置入控件,当前显式失败,候逐槽置入
        改造);'off' = 不自动置入(手动放材料交互未实机摸底,当前显式失败)。
        注解用 str 而非 Literal:MCP run_operation 参数反射按注解判 JSON 可序列化,
        Literal 判 false 会导致该参数经 MCP 传值被整体拒收。
        :param target_level: 目标等级 1-15;None = 拉满,到达即停(REACHED_TARGET)
        ——plus3 档 + 分次调 target 可实现逐节点验收(到 +3 看词条,歪了不再续)。
        """
        if auto_insert not in ('off', 'plus3', 'max'):
            raise ValueError(f'auto_insert {auto_insert!r} 不在 off/plus3/max')
        if target_level is not None and not 1 <= target_level <= 15:
            raise ValueError(f'target_level {target_level} 超出 1-15')
        self.auto_insert: str = auto_insert
        self.target_level: int | None = target_level
        self._enhanced_to: int | None = None  #: 强化执行后的等级读数(报告与收尾核验用)
        self._stat_baseline: list[str] | None = None  #: 强化前词条行基线(变化对比用)
        self._level_before: int | None = None  #: 强化前等级读数(与 _enhanced_to 比,验证确有提升)
        self._finish_status: str | None = None  #: 收尾挂起状态(MAX_LEVEL/REACHED_TARGET);判定命中时写入、回背包重入轮核验后清账
        SrOperation.__init__(
            self, ctx,
            op_name=gt('遗器强化')
            + (f'(至+{target_level})' if target_level is not None else '')
            + ('' if auto_insert == 'max' else f'({auto_insert})'),
            node_max_retry_times=16)

    def _read_level(self) -> int | None:
        """强化页右上角「+N」等级读数(读区-等级经验裁剪 OCR)。"""
        screen = self.screenshot()
        area = self.ctx.screen_loader.get_area(_ENHANCE_SCREEN, '读区-等级经验')
        results = self.ctx.ocr_service.get_ocr_result_list(
            image=screen, rect=area.pc_rect, crop_first=True)
        for r in results:
            m = _LEVEL_RE.search(str(r.data or ''))
            if m:
                level = int(m.group(1))
                if 0 <= level <= 15:
                    return level
        return None

    def _read_level_with_retry(self) -> int | None:
        """强化后等级读数:结果动画期内单次 OCR 可能读空,连读 3 次。"""
        for i in range(3):
            level = self._read_level()
            if level is not None:
                return level
            if i < 2:
                time.sleep(_LEVEL_RETRY_SEC)
        return None

    def _read_stat_lines(self) -> list[str]:
        """强化页右侧词条区 OCR 原始行(解析器候实机校准,先原样保留文本行)。行
        形态如「攻击力 6.9%」(主词条)、「速度 6②」(副词条带强化次数圈标)、
        「生命值 (+3可激活) 38」(未激活第 4 词条);当前只用于强化前后行级对比。"""
        screen = self.screenshot()
        area = self.ctx.screen_loader.get_area(_ENHANCE_SCREEN, '读区-词条列表')
        results = self.ctx.ocr_service.get_ocr_result_list(
            image=screen, rect=area.pc_rect, crop_first=True)
        # 按 y 排序聚行(OCR 输出无序),同 y(±10px)合并为一条词条行
        rows: list[tuple[int, str]] = []
        for r in sorted(results, key=lambda item: item.rect.y1):
            text = str(r.data or '').strip()
            if not text:
                continue
            cy = (r.rect.y1 + r.rect.y2) // 2
            if rows and abs(cy - rows[-1][0]) <= 10:
                rows[-1] = (rows[-1][0], rows[-1][1] + ' ' + text)
            else:
                rows.append((cy, text))
        return [text for _cy, text in rows]

    #------------------- 节点图 -------------------#

    @operation_node(name='入口核对', is_start_node=True, node_max_retry_times=5)
    def check_entry(self) -> OperationRoundResult:
        """入口核对:须在背包-遗器且选中件可强化(底部按钮分流)。"""
        screen = self.last_screenshot
        if not self.round_by_find_area(screen, _BAG_RELIC_SCREEN, '二级标题-遗器').is_success:
            return self.round_fail('不在背包-遗器界面(前置:打开背包并切遗器页签)')
        if self.round_by_find_area(screen, _BAG_RELIC_SCREEN, '按钮-强化').is_success:
            return self.round_success(status='CAN_ENHANCE')
        if self.round_by_find_area(screen, _BAG_RELIC_SCREEN, '按钮-重掷').is_success:
            return self.round_success(status='ALREADY_MAX')
        return self.round_fail('未选中遗器件(底部无强化/重掷按钮):先由调用方选中目标件')

    @node_from(from_name='入口核对', status='ALREADY_MAX')
    @operation_node(name='已满级收尾')
    def already_max(self) -> OperationRoundResult:
        """起点已是满级件:直接成功。"""
        return self.round_success(status='ALREADY_MAX')

    @node_from(from_name='入口核对', status='CAN_ENHANCE')
    @operation_node(name='打开强化页', node_max_retry_times=6)
    def open_enhance(self) -> OperationRoundResult:
        """背包底部点「强化」→ 强化页(until=双锚:标题+规则说明)。"""
        screen = self.last_screenshot
        return self.round_by_find_and_click_area(
            screen, _BAG_RELIC_SCREEN, '按钮-强化',
            until_find_all=[
                (_ENHANCE_SCREEN, '标题-遗器详情'),
                (_ENHANCE_SCREEN, '标识-规则说明'),
            ],
            pre_delay=0.5, success_wait=1.5, retry_wait=2,
        )

    @node_from(from_name='打开强化页')
    @operation_node(name='强化循环', node_max_retry_times=16)
    def enhance_loop(self) -> OperationRoundResult:
        """flat loop:收尾核验 → 结果横幅 → 满级/达标判定 → 置入+强化执行
        (每轮分类见方法体内 ⓪-③ 编号注释)。max 档自动置入一次填满,循环
        通常 1-2 轮;轮次预算兜底异常。"""
        screen = self.last_screenshot

        # ⓪ 收尾核验:关闭点击已发出(WAIT 重入轮),回背包后在这里核验成败
        if self._finish_status is not None:
            return self._verify_finish(screen)

        # ① 结果横幅:点空白处关闭 → 回强化页
        if self.round_by_find_area(screen, _RESULT_SCREEN, '标题-等级提升').is_success:
            result = self.round_by_find_and_click_area(
                screen, _RESULT_SCREEN, '按钮-点击空白处关闭',
                until_find_all=[
                    (_ENHANCE_SCREEN, '标题-遗器详情'),
                    (_ENHANCE_SCREEN, '标识-规则说明'),
                ],
                pre_delay=0.5, success_wait=1.5, retry_wait=2,
            )
            if result.is_success:
                return self.round_retry('结果横幅已关,重入循环', wait=1)
            return result

        # ② 满级判定:底部按钮位变灰字提示 → 关页收尾(成败由 ⓪ 核验)
        if self.round_by_find_area(screen, _ENHANCE_SCREEN, '读区-满级提示').is_success:
            return self._start_finish(screen, 'MAX_LEVEL')

        # ②b target 达标判定(满级判定后、置入执行前——每轮裸页态检查)
        if self.target_level is not None:
            level = self._read_level()
            if level is not None and level >= self.target_level:
                return self._start_finish(screen, 'REACHED_TARGET', level=level)

        # ③ 强化页裸露:置入 → 执行
        if not self.round_by_find_area(screen, _ENHANCE_SCREEN, '标识-规则说明').is_success:
            return self.round_fail('不在强化页且无满级提示(画面状态未知)')

        if self.auto_insert == 'off':
            return self.round_fail('off 档(手动放材料)交互未实机摸底,暂不可自动化')
        if self.auto_insert == 'plus3':
            return self.round_fail('plus3 档不可用:强化界面无「每次+3」独立'
                                   '置入档位控件(实机确认),候逐槽置入改造')

        if self._stat_baseline is None:
            self._stat_baseline = self._read_stat_lines()
            self._level_before = self._read_level()
            log.info('遗器强化: 词条基线 %s 行(等级 +%s)',
                     len(self._stat_baseline), self._level_before)

        result = self.round_by_find_and_click_area(
            screen, _ENHANCE_SCREEN, '按钮-自动置入',
            until_find_all=[(_ENHANCE_SCREEN, '按钮-强化')],
            pre_delay=0.3, success_wait=0.8, retry_wait=1.5,
        )
        if not result.is_success:
            return result
        screen = self.last_screenshot
        return self.round_by_find_and_click_area(
            screen, _ENHANCE_SCREEN, '按钮-强化',
            until_find_all=[(_RESULT_SCREEN, '标题-等级提升')],
            pre_delay=0.3, success_wait=_ENHANCE_SETTLE_SEC, retry_wait=2.5,
        )

    def _start_finish(self, screen: MatLike, status: str,
                      level: int | None = None) -> OperationRoundResult:
        """终态判定命中:读强化后等级(读不到不算成功,见 ⓪ 核验)+ 词条日志,
        点关闭回背包。点击轮返回 WAIT,重入轮由 ⓪ 收尾核验给出成败——
        本分支不得直接返回点击结果:WAIT 重入会重跑本节点分类,背包帧上
        会误落 ③「不在强化页」(实机 2026-12-09 强化成功却报失败的根因)。"""
        if level is None:
            level = self._read_level_with_retry()
        self._enhanced_to = level
        self._log_stat_report(status)
        self._finish_status = status
        return self.round_by_find_and_click_area(
            screen, _ENHANCE_SCREEN, '按钮-关闭',
            until_find_all=[(_BAG_RELIC_SCREEN, '二级标题-遗器')],
            pre_delay=0.5, success_wait=1.5, retry_wait=2,
        )

    def _verify_finish(self, screen: MatLike) -> OperationRoundResult:
        """收尾核验(点击轮 WAIT 后的重入轮;成功三闸门,任一不满足即失败且
        文案带真因):①终态等级达标(读数可读、满级=15 / 达标≥target、且
        不低于强化前);②回到背包-遗器;③目标件仍选中(底部强化/重掷按钮)。
        等级闸门不依赖画面,直接判失败;画面闸门遇过渡帧会 round_retry 等稳
        (节点重试预算兜底),耗尽即以最后一条真因失败。"""
        status = self._finish_status
        if self._enhanced_to is None:
            return self.round_fail(f'{status} 判定后读不到强化后等级'
                                   f'(读区-等级经验无 +N 读数),不确认强化生效')
        if status == 'MAX_LEVEL' and self._enhanced_to != _MAX_LEVEL:
            return self.round_fail(f'满级提示命中但等级读数 +{self._enhanced_to}'
                                   f' 非 +{_MAX_LEVEL},不确认强化到满级')
        if status == 'REACHED_TARGET':
            if self.target_level is None or self._enhanced_to < self.target_level:
                return self.round_fail(f'达标判定但等级读数 +{self._enhanced_to}'
                                       f' 未达目标 +{self.target_level}')
        if self._level_before is not None and self._enhanced_to <= self._level_before:
            return self.round_fail(f'强化前后等级未提升'
                                   f'(+{self._level_before} → +{self._enhanced_to})')
        if not self.round_by_find_area(screen, _BAG_RELIC_SCREEN, '二级标题-遗器').is_success:
            if self.round_by_find_area(screen, _RESULT_SCREEN, '标题-等级提升').is_success:
                return self.round_retry('收尾点击未生效:结果横幅未关闭,未回到背包-遗器', wait=1)
            if (self.round_by_find_area(screen, _ENHANCE_SCREEN, '标题-遗器详情').is_success
                    or self.round_by_find_area(screen, _ENHANCE_SCREEN, '标识-规则说明').is_success):
                return self.round_retry('收尾点击未生效:仍在强化页,未回到背包-遗器', wait=1)
            return self.round_retry('收尾后画面未知:未回到背包-遗器', wait=1)
        if not (self.round_by_find_area(screen, _BAG_RELIC_SCREEN, '按钮-强化').is_success
                or self.round_by_find_area(screen, _BAG_RELIC_SCREEN, '按钮-重掷').is_success):
            return self.round_retry('已回背包-遗器但目标件未选中(底部无强化/重掷按钮)', wait=1)
        return self.round_success(status=status)

    def _log_stat_report(self, status: str) -> None:
        """收尾日志:终态等级 + 词条行对比基线(变化行 = 可读的强化效果证据)。
        终态等级用 _enhanced_to(收尾判定时已连读),此处不再重读。"""
        final_stats = self._read_stat_lines()
        changed = [line for line in final_stats
                   if self._stat_baseline is None or line not in self._stat_baseline]
        log.info('遗器强化: %s(等级 +%s),词条基线 %s 行 → 终态 %s 行,变化行 %s',
                 status, self._enhanced_to,
                 len(self._stat_baseline) if self._stat_baseline is not None else '?',
                 len(final_stats), changed)
