"""三升级 op(角色晋阶/光锥晋阶/行迹升级)共用 helper:helper 不持状态(状态归
op 账本属性),策略差异留各线 op。缝保留规则(测试锁前提):各线 op 私有方法
保留为委托缝,helper 一切依赖经首参 op 的属性访问、不经模块级函数,helper 间
禁止直调(一律经 op.<缝方法>(...) 委托)——否则测试的类级桩不生效。
消费方式:各线 op 模块实例化一份 UpgradeLineSpec 传入;本模块不含 Operation 子类。
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from one_dragon.base.operation import operation as _framework_operation
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils.log_utils import log
from sr_od.context.sr_context import SrContext
from sr_od.operations.select_character import normalize_cn_name
from sr_od.services.character.character_def import CHARACTER_PATH_LIST

_PATH_NAMES: frozenset[str] = frozenset(p.cn for p in CHARACTER_PATH_LIST)

# 滑条动画等待必须经 _framework_operation.time.sleep 调用期动态解析,不能裸 import:
# 测试 harness 的 fast_sleep 只替换框架基座模块与 op 类族模块的 time 属性,
# import 期预绑定函数对象会绕开替换,流程测试里滑条等待不会被短路。

# ---------------- 共享画面名常量(三线共用) ---------------- #

FAST_FARM_DIALOG_SCREEN: str = '快速刷取弹窗'
FAST_FARM_RESULT_SCREEN: str = '快速刷取结果弹窗'
RESOURCE_WINDOW_SCREEN: str = '培养资源窗口'
CHALLENGE_SCREEN: str = '挑战副本'
POWER_DIALOG_SCREEN: str = '开拓力补充弹窗'


@dataclass(frozen=True)
class UpgradeLineSpec:
    """单线接入参数(线私有值:画面名/日志前缀/判停词/锚表/消耗常量),
    每线 op 模块以模块常量实例化一份;三线消耗常量各自独立、勿互相复用。
    必填字段不设默认值,新线接入漏填构造期即报错。"""

    log_prefix: str
    """日志前缀(晋阶 / 光锥晋阶 / 行迹升级)。"""

    stop_status: str
    """材料判停返回词(char MATERIAL_CAPPED / LC LIGHT_CONE_CAPPED)。"""

    ascend_screen: str
    """养成界面画面名(角色-等级提升 / 光锥-等级提升 / 角色-行迹)。"""

    dungeon_title_areas: tuple[str, ...]
    """挑战副本画面副本类型标题锚表(编队双锚反证用;锚表内容=建档覆盖面,
    各线保留现状,扩充归补建档批次)。"""

    name_read_screens: tuple[str, ...]
    """读名区双屏迭代序(手动路线记名用;area 未建档的画面跳过不报错)。"""

    reentry_hint: str
    """读名失败指引文案(就地起跑形态;入口形态由调用点传 hint 覆盖)。"""

    trailblaze_per: int
    """每次刷取消耗开拓力(记账日志用,常量定义留各 op 模块)。"""

    ticket_per: int
    """每次刷取消耗快速刷取券(记账日志用)。"""

    farm_open_max_attempts: int = 4
    """开窗/面板钮漏检封顶(点击尝试次数;尝试发出即增,计数 ≥ 此值判停)。"""


class UpgradeFarmHost(Protocol):
    """helper 所需的 op 宿主面(结构化类型,三 op 隐式满足,不继承):声明 helper
    访问的全部成员——识别/回合接口、构造参数、账本状态与各委托缝私有方法。
    部分成员(手动路线相关)仅 char/LC 具备。"""

    ctx: SrContext
    last_screenshot: object
    farm_times_per_round: int
    farm_dungeon: bool
    use_fast_ticket: bool
    _farm_rounds: int
    _farm_draws: int
    _farm_times_set: int
    _farm_window_wait_rounds: int
    _farm_dialog_wait_rounds: int
    _capped: bool
    _stop_status: str
    _char_name: str | None

    def screenshot(self) -> object:
        """截取当前画面。"""
        ...

    def save_screenshot(self, prefix: str | None = None) -> str:
        """现场留证截图(判停路径取证用)。"""
        ...

    def round_by_find_area(self, screen: object, screen_name: str,
                           area_name: str) -> OperationRoundResult:
        """识别查询(命中/未命中/未配置 → 对应轮次结果)。"""
        ...

    def round_by_find_and_click_area(self, screen: object, screen_name: str,
                                     area_name: str, pre_delay: float = 0.3,
                                     success_wait: float | None = None,
                                     retry_wait: float | None = None,
                                     until_find_all: list[tuple[str, str]] | None = None,
                                     until_not_find_all: list[tuple[str, str]] | None = None,
                                     ) -> OperationRoundResult:
        """识别点击(带 until 时点击一次,锚验证在重入轮开头)。"""
        ...

    def round_success(self, status: str | None = None,
                      wait: float | None = None) -> OperationRoundResult:
        """成功轮次结果。"""
        ...

    def round_wait(self, status: str | None = None,
                   wait: float | None = None) -> OperationRoundResult:
        """等待轮次结果(原样重跑节点,不计重试)。"""
        ...

    def round_retry(self, status: str | None = None,
                    wait: float | None = None) -> OperationRoundResult:
        """重试轮次结果(计入重试预算)。"""
        ...

    def round_fail(self, status: str | None = None) -> OperationRoundResult:
        """失败轮次结果。"""
        ...

    def set_quick_restore_switch(self) -> OperationRoundResult:
        """调「快捷补充开拓力」开关缝(副本面板态共用前置,单元成败经宿主转轮次结果)。"""
        ...

    # -------- 委托缝私有方法(helper 经这些缝互调,禁直调兄弟 helper) -------- #

    def _set_farm_times(self, target: int) -> OperationRoundResult:
        """确认框次数设置缝(H2)。"""
        ...

    def _read_farm_times(self) -> int | None:
        """确认框次数读数缝(H2)。"""
        ...

    def _settle_farm_accounting(self) -> None:
        """事务式记账缝(H3)。"""
        ...

    def _read_character_name(self) -> str | None:
        """读名缝(H6)。"""
        ...

    def _guard_unnamed_manual_farm(self, *, hint: str | None = None
                                   ) -> OperationRoundResult | None:
        """记名防线缝(H6)。"""
        ...

    def _in_dungeon_state(self, screen: object) -> bool:
        """副本态判定缝(H8)。"""
        ...


# ---------------- H1 构造校验 ---------------- #

def validate_farm_params(farm_times_per_round: int, farm_rounds_max: int) -> None:
    """三线 __init__ 共用的 farm 参数校验;trace 的 target 非空校验是行迹线专有,留 trace 自持。"""
    if farm_times_per_round == 0 or farm_times_per_round < -1:
        raise ValueError(
            f'farm_times_per_round 须为正数或 -1(拉满), 得到 {farm_times_per_round}')
    if farm_rounds_max < 1:
        raise ValueError(f'farm_rounds_max 必须 >= 1, 得到 {farm_rounds_max}')


# ---------------- H2 确认框次数设置对 ---------------- #

def read_farm_times(op: UpgradeFarmHost) -> int | None:
    """确认框「刷取次数 N」OCR 取 N(选次数弹窗共用建档,三线同区名)。"""
    screen = op.screenshot()
    area = op.ctx.screen_loader.get_area(FAST_FARM_DIALOG_SCREEN, '读区-刷取次数')
    results = op.ctx.ocr_service.get_ocr_result_list(
        image=screen, rect=area.pc_rect, crop_first=True)
    for r in results:
        m = re.search(r'\d+', str(r.data or ''))
        if m:
            return int(m.group())
    return None


def set_farm_times(op: UpgradeFarmHost, spec: UpgradeLineSpec,
                   target: int) -> OperationRoundResult:
    """确认框内把次数设到 target(三线同一算法):target=-1 = 点「^」拉满(滑条
    上限随副本类型);正数 = OCR 现读后点「+」补差。实际设到的值写 op._farm_times_set
    (配置 -1 是拉满指令,真实消耗以读数为准);入口清判据位——设置失败不残留旧值,否则重入轮会跳过设次数直接确认。"""
    op._farm_times_set = 0
    if target == -1:
        max_area = op.ctx.screen_loader.get_area(
            FAST_FARM_DIALOG_SCREEN, '按钮-刷取次数拉满')
        op.ctx.controller.click(max_area.rect.center)
        _framework_operation.time.sleep(1)  # 滑条动画
        current = op._read_farm_times()
        if current is None:
            _framework_operation.time.sleep(1)
            current = op._read_farm_times()
        if current is None:
            return op.round_fail('拉满后无法读取刷取次数')
        op._farm_times_set = current
        log.info('%s: 刷取次数已拉满至 %d', spec.log_prefix, current)
        return op.round_success()
    plus_area = op.ctx.screen_loader.get_area(
        FAST_FARM_DIALOG_SCREEN, '按钮-刷取次数加')
    for _ in range(target + 3):  # 点数上界 = 目标+3(防 OCR 偏差死循环)
        current = op._read_farm_times()
        if current is None:
            return op.round_fail('无法读取确认框刷取次数')
        if current >= target:
            op._farm_times_set = current
            return op.round_success()
        op.ctx.controller.click(plus_area.rect.center)
        # 滑条动画:点击后立即复读会读到旧值再点,越过目标多耗开拓力
        _framework_operation.time.sleep(0.4)
    return op.round_fail(f'刷取次数未能设到 {target}')


# ---------------- H3 事务式记账 commit ---------------- #

def settle_farm_accounting(op: UpgradeFarmHost, spec: UpgradeLineSpec) -> None:
    """本轮券刷取记账(幂等):以 op._farm_times_set 非零为未记账判据,
    记账后归零——WAIT 重入轮不会重复计。_farm_draws 语义 = 券刷累计次数
    (确认框实际设到的值),与开拓力/券消耗记账共用口径。"""
    if op._farm_times_set == 0:
        return
    op._farm_rounds += 1
    op._farm_draws += op._farm_times_set
    log.info('%s: 第 %d 轮券刷取 %d 次(消耗开拓力 %d + 快速刷取券 %d,'
             '券免战斗开拓力照扣)',
             spec.log_prefix, op._farm_rounds, op._farm_times_set,
             op._farm_times_set * spec.trailblaze_per,
             op._farm_times_set * spec.ticket_per)
    op._farm_times_set = 0


# ---------------- H6 无名记名防线 ---------------- #

def _name_after_slash(text: str) -> str | None:
    """「命途/名字」取斜杠后段;全角「／」同样算斜杠(实测 OCR 两种都出过)。"""
    text = text.replace('／', '/')
    if '/' not in text:
        return None
    name = text.rsplit('/', maxsplit=1)[-1].strip()
    return name or None


def _match_known_character_name(text: str, characters: Sequence) -> str | None:
    """按角色名单认名字:整段等于名单名字,或等于「命途+名字」(拆开认出的行拼回去)。
    名字里的间隔号不参与比较(OCR 拆行后间隔号常常丢)。"""
    norm = _without_separators(normalize_cn_name(text))
    if not norm:
        return None
    for character in characters:
        name = _without_separators(normalize_cn_name(character.cn))
        if norm == name or (norm.endswith(name) and norm[:-len(name)] in _PATH_NAMES):
            return character.cn
    return None


def _without_separators(name: str) -> str:
    for sep in ('·', '•', '・'):
        name = name.replace(sep, '')
    return name


def read_character_name(op: UpgradeFarmHost,
                        spec: UpgradeLineSpec) -> str | None:
    """读名区 OCR 认角色名(屏序入 spec.name_read_screens,双屏迭代)。
    认法两式:带斜杠的「命途/名字」取斜杠后段(全角斜杠同样算);拆成两条、
    不带斜杠(光锥 TAB 实测「丰饶」「藿藿」两条)的,把同一行的字按位置拼起来
    再按角色名单认。area 未建档/读不出返回 None,该画面跳过不报错;两屏皆
    读不出由记名防线判停,不影响升级主流程。"""
    for screen_name in spec.name_read_screens:
        area = op.ctx.screen_loader.get_area(screen_name, '读名区-左上')
        if area is None:
            continue
        results = op.ctx.ocr_service.get_ocr_result_list(
            image=op.screenshot(), rect=area.pc_rect, crop_first=True)
        for r in results:
            name = _name_after_slash(str(r.data or '').strip())
            if name:
                return name
        for line_text in _group_ocr_lines(results):
            name = _match_known_character_name(line_text, op.ctx.character_service.characters)
            if name:
                return name
    return None


def _group_ocr_lines(results: Sequence) -> list[str]:
    """同一行的 OCR 框按横向位置拼成文本(按纵向中心差不超过半个框高分线)。"""
    boxes = [r for r in results if str(r.data or '').strip()]
    if not boxes:
        return []
    boxes.sort(key=lambda item: (item.y + item.h // 2, item.x))
    lines: list[list] = []
    for box in boxes:
        center_y = box.y + box.h // 2
        if lines and abs(center_y - (lines[-1][-1].y + lines[-1][-1].h // 2)) <= max(box.h, lines[-1][-1].h) // 2 + 2:
            lines[-1].append(box)
        else:
            lines.append([box])
    return [''.join(str(b.data or '').strip() for b in sorted(line, key=lambda item: item.x))
            for line in lines]


def guard_unnamed_manual_farm(op: UpgradeFarmHost, spec: UpgradeLineSpec, *,
                              hint: str | None = None
                              ) -> OperationRoundResult | None:
    """入口记名防线:读名写入 op._char_name,读名失败且授权手动刷取(farm_dungeon
    且非券路线)时 round_fail 拦截——手动刷取返回链凭记名在战后重选(角色详情
    不记忆上次角色),漏读会白烧一场开拓力,故消耗前拦截。券路线/未授权刷取返回 None。"""
    op._char_name = op._read_character_name()
    if op._char_name is None and op.farm_dungeon and not op.use_fast_ticket:
        return op.round_fail(hint if hint else spec.reentry_hint)
    return None


# ---------------- H7 等级读区(NN/MM 比例形态) ---------------- #

def read_level_ratio(op: UpgradeFarmHost, screen_name: str,
                     area_name: str) -> int | None:
    """画面 + area 内 OCR「NN/MM」取当前值(char 晋阶等级/LC 光锥等级
    同 regex 同构;trace「等级N」无比例形态不同构,留 trace 自持)。"""
    screen = op.screenshot()
    area = op.ctx.screen_loader.get_area(screen_name, area_name)
    results = op.ctx.ocr_service.get_ocr_result_list(
        image=screen, rect=area.pc_rect, crop_first=True)
    for r in results:
        m = re.search(r'(\d+)\s*/\s*\d+', str(r.data or ''))
        if m:
            return int(m.group(1))
    return None


# ---------------- H4 券确认节点骨架 ---------------- #

def confirm_ticket_farm_step(op: UpgradeFarmHost,
                             spec: UpgradeLineSpec) -> OperationRoundResult:
    """券确认刷取节点体,WAIT 重入幂等分类:补充弹窗在 = 确认被拦(POWER_BLOCKED,
    「确认」是星琼购开拓力,永不触碰);结果框在 = 记账 + RESULT_OPEN;确认框不在 =
    刷取进行中慢询;确认框在 = 未设次数先设次数再点确认,成功后记账(幂等判据 _farm_times_set)。"""
    screen = op.last_screenshot
    if op.round_by_find_area(screen, POWER_DIALOG_SCREEN,
                             '标题-开拓力补充弹窗').is_success:
        op._farm_times_set = 0  # 未成交未记账,本轮作废,不动历史账
        op._capped = True
        op._stop_status = 'POWER_CAPPED'
        log.info('%s: 确认已发出但被开拓力不足拦截,本轮未成交——'
                 '原路清场(可待开拓力恢复后续跑)', spec.log_prefix)
        return op.round_success(status='POWER_BLOCKED', wait=2)
    if op.round_by_find_area(screen, FAST_FARM_RESULT_SCREEN,
                             '按钮-关闭刷取结果').is_success:
        op._settle_farm_accounting()
        return op.round_success(status='RESULT_OPEN', wait=1.5)
    if not op.round_by_find_area(screen, FAST_FARM_DIALOG_SCREEN,
                                 '标题-快速刷取弹窗').is_success:
        return op.round_wait('刷取执行中,等结果框', wait=2)
    # 确认框在:次数未设则先设;已设(重入:确认点击未生效)跳过设次数
    # 只重发确认
    if op._farm_times_set == 0:
        set_result = op._set_farm_times(op.farm_times_per_round)
        if not set_result.is_success:
            return set_result
    result = op.round_by_find_and_click_area(
        screen, FAST_FARM_DIALOG_SCREEN, '按钮-确认快速刷取',
        until_find_all=[(FAST_FARM_RESULT_SCREEN, '按钮-关闭刷取结果')],
        pre_delay=0.5, success_wait=2, retry_wait=2,
    )
    if result.is_success:
        op._settle_farm_accounting()
    return result


# ---------------- H5 toast 门控开窗 ---------------- #

def no_farm_gap_toast_hit(op: UpgradeFarmHost, toast_screen: str,
                          attempts: int) -> bool:
    """「提示-无可刷缺口」toast 探测谓词,供行迹线链入口段复用(其余探测门内联实现
    自身查询,不经本函数)。attempts ≤1 放行探测:慢开窗时冗余二次点击被拒再弹的
    toast 不得误读为无可刷缺口,计数 ≥2 抑制。"""
    return attempts <= 1 and op.round_by_find_area(
        op.last_screenshot, toast_screen, '提示-无可刷缺口').is_success


def open_farm_window_step(op: UpgradeFarmHost,
                          spec: UpgradeLineSpec) -> OperationRoundResult:
    """打开资源窗口节点体:探测门(尝试计数 ≤1 时查「无可刷缺口」toast,命中判停)
    → 点击-until 资源窗口 → 成功复位计数;失败或封顶 → FARM_WINDOW_FAIL 判停。
    封顶按尝试发出计数:点击尝试后自增,计数 ≥ spec.farm_open_max_attempts 判停。"""
    screen = op.last_screenshot
    if op._farm_window_wait_rounds <= 1 and op.round_by_find_area(
            screen, spec.ascend_screen, '提示-无可刷缺口').is_success:
        op._farm_window_wait_rounds = 0
        op._capped = True
        op._stop_status = spec.stop_status
        op.save_screenshot(prefix='快速刷取无可刷缺口')
        log.info('%s: 无可刷缺口(游戏 toast 命中),判停收尾——'
                 '可改用 fill_generic 通用材料补全路线', spec.log_prefix)
        return op.round_success(status='FARM_WINDOW_FAIL', wait=1.5)
    result = op.round_by_find_and_click_area(
        screen, spec.ascend_screen, '按钮-快速刷取',
        until_find_all=[(RESOURCE_WINDOW_SCREEN, '标题-培养资源窗口')],
        pre_delay=0.5, success_wait=0.3, retry_wait=2,
    )
    if result.is_success:
        op._farm_window_wait_rounds = 0
        return result
    op._farm_window_wait_rounds += 1  # 尝试发出即增
    if result.is_fail or op._farm_window_wait_rounds >= spec.farm_open_max_attempts:
        op._farm_window_wait_rounds = 0
        op._capped = True
        op._stop_status = spec.stop_status
        if result.is_fail:
            log.info('%s: 资源窗口打开失败(%s),判停收尾——'
                     '可改用 fill_generic 通用材料补全路线',
                     spec.log_prefix, result.status)
        else:
            op.save_screenshot(prefix='打开资源窗口')
            log.info('%s: 资源窗口连续未打开(toast 漏检,兜底封顶),'
                     '现场已截图,判停收尾——可改用 '
                     'fill_generic 通用材料补全路线', spec.log_prefix)
        return op.round_success(status='FARM_WINDOW_FAIL', wait=1.5)
    return result


# ---------------- H8 副本态判定与副本刷取分流 ---------------- #

def is_dungeon_state(op: UpgradeFarmHost, spec: UpgradeLineSpec,
                     screen: object) -> bool:
    """副本画面判定:spec.dungeon_title_areas 任一副本类型标题在场(锚表内容 = 各线建档覆盖面,char 双锚 / LC 单锚)。"""
    return any(op.round_by_find_area(screen, CHALLENGE_SCREEN, area).is_success
               for area in spec.dungeon_title_areas)


def farm_in_dungeon_step(op: UpgradeFarmHost,
                         spec: UpgradeLineSpec) -> OperationRoundResult:
    """副本刷取分流节点体(券路 / 手动路)。副本面板态先经宿主调「快捷补充开拓力」
    开关成开(失败照失败转出,不再点刷取/挑战);编队、战斗态不调,照旧分流。
    ⚠️ 编队态判定必须双锚(「队伍标题在 +
    副本标题不在」):「挑战按钮」area 与编队画面「开始编队挑战」坐标重叠、文本相似,
    无副本态前置判定会在编队画面误点开新战斗、连环消耗资源。"""
    screen = op.last_screenshot
    if op._in_dungeon_state(screen):
        switch_result = op.set_quick_restore_switch()
        if not switch_result.is_success:
            return switch_result
    if op.use_fast_ticket:
        result = op.round_by_find_and_click_area(
            screen, CHALLENGE_SCREEN, '按钮-快速刷取副本',
            until_find_all=[(FAST_FARM_DIALOG_SCREEN, '标题-快速刷取弹窗')],
            pre_delay=0.5, success_wait=1.5, retry_wait=2,
        )
        if result.is_success:
            op._farm_dialog_wait_rounds = 0
            return op.round_success(status='USE_TICKET')
        # 确认框偶发不开:helper 的 WAIT 返回无重试上限,原样返回会无限
        # 自旋——连等超限 = 异常现场,留证后显式失败
        op._farm_dialog_wait_rounds += 1
        if op._farm_dialog_wait_rounds >= 4:
            op.save_screenshot(prefix='副本刷取分流')
            return op.round_fail('快速刷取确认框连续未打开,现场已截图')
        return result
    if not op._in_dungeon_state(screen):
        # 编队态:交手动战斗节点点开始挑战
        if op.round_by_find_area(screen, CHALLENGE_SCREEN, '队伍标题').is_success:
            return op.round_success(status='MANUAL_FIGHT')
        # 挑战按钮在但副本类型标题都读不到 = 副本类型未识别(未建档类型或标题 OCR
        # 持续失败):交手动路线会零消耗空转回环,故计重试(瞬时 OCR 失败可自愈),
        # 耗尽显式失败强制补档
        if op.round_by_find_area(screen, CHALLENGE_SCREEN, '挑战按钮').is_success:
            return op.round_retry('副本类型标题未识别(未建档类型/OCR 未读出),等重判', wait=2)
        # 战斗/结算态:交手动战斗节点分类(char 计场在离开编队态时发生,
        # LC 在点击时计——计场时机是策略差异,留各线 manual_fight 节点)
        return op.round_success(status='MANUAL_FIGHT')
    result = op.round_by_find_and_click_area(
        screen, CHALLENGE_SCREEN, '挑战按钮',
        until_find_all=[(CHALLENGE_SCREEN, '按钮-开始编队挑战')],
        pre_delay=0.5, success_wait=1.5, retry_wait=2,
    )
    if result.is_success:
        return op.round_success(status='MANUAL_FIGHT')
    return result


# ---------------- H9 开拓力守卫(单发拦截形状) ---------------- #

def guard_power_blocked(op: UpgradeFarmHost, spec: UpgradeLineSpec,
                        screen: object, *,
                        on_intercept: Callable[[], None] | None = None
                        ) -> OperationRoundResult | None:
    """手动路线开拓力守卫:「开拓力补充弹窗」在场 → on_intercept()(可注入回调,char
    传作废 _squad_clicked 旗标,LC 无需)→ 判停置位 + POWER_BLOCKED 交返回分类清场;
    弹窗不在返回 None。「确认」是星琼购开拓力,永不触碰。"""
    if not op.round_by_find_area(screen, POWER_DIALOG_SCREEN,
                                 '标题-开拓力补充弹窗').is_success:
        return None
    if on_intercept is not None:
        on_intercept()
    op._capped = True
    op._stop_status = 'POWER_CAPPED'
    log.info('%s: 手动路线开拓力不足判停,原路清场(可待开拓力恢复后续跑)',
             spec.log_prefix)
    return op.round_success(status='POWER_BLOCKED', wait=2)


# ---------------- H10 返回分类浮层清场 ---------------- #

@dataclass(frozen=True)
class OverlayLayer:
    """清场层表单层定义:探测锚 → 关闭控件 → until_not 验证 → 重入。"""

    probe_screen: str
    """探测画面名(弹窗/浮层自身画面档)。"""

    probe_area: str
    """探测锚 area(命中 = 该层浮层在场)。"""

    click_area: str
    """关闭控件 area(与探测锚可同区:点结果框自身的关闭钮)。"""

    until_not: tuple[tuple[str, str], ...]
    """点击生效验证锚(全部消失才算关闭成功)。"""

    success_log: str
    """关闭成功后重入分类的 round_retry 文案(测试断言依据)。"""

    settle_wait: float = 1.5
    """关闭成功后 round_retry 的 wait(重入轮节奏,现实现逐层标定:
    结果框/资源窗口 1s,其余 1.5s)。"""


def close_matching_overlay(op: UpgradeFarmHost,
                           layers: Sequence[OverlayLayer]
                           ) -> OperationRoundResult | None:
    """按层表顺序逐层探测,命中即点关闭控件(until_not 验证)+ round_retry 交回重判;
    全 MISS 返回 None 交调用方继续。层表顺序被剧本测试按逐查询序锁定,不能乱序;
    点击等待参数五层统一(0.5/1.5/1.5)。"""
    screen = op.last_screenshot
    for layer in layers:
        if op.round_by_find_area(
                screen, layer.probe_screen, layer.probe_area).is_success:
            result = op.round_by_find_and_click_area(
                screen, layer.probe_screen, layer.click_area,
                until_not_find_all=list(layer.until_not),
                pre_delay=0.5, success_wait=1.5, retry_wait=1.5,
            )
            if result.is_success:
                return op.round_retry(layer.success_log, wait=layer.settle_wait)
            return result
    return None
