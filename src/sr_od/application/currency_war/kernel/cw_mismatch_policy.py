"""统一观察对账·失配处置策略(豁免注册表 + 失配告警钩子槽)。失配处置三分流住观察写入口(cw_game_state 侧路由),本模块只承载其中两个声明式治理面。
豁免注册表:确证为游戏机制性结构差异、建模不可行的失配按「画面×字段×逻辑写端」逐条登记;豁免 ≠ 消失——豁免命中仍落 exempt_mismatch 台账行,只是无告警无停机。
失配告警钩子槽:生产装配 = 截图留存证据 + 停机 flag,装配点 = CurrencyWarApp.__init__ 一处,手动局的开局原语不装;缺省 None = 测试/sim 零副作用。
导入方向:本模块零依赖 cw_game_state(被其单向 import),禁反向。
权威版本指针 = skills/sr-od-dev-currency-war/references/game-state.md §6「对账与失配处置」。
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from one_dragon.utils.log_utils import log

#: 豁免条目的「不限维度」通配值;screen 维通配走注册表键 ('*', field),条目内 screen 值不参与匹配。
EXEMPT_ANY: str = '*'


@dataclass(frozen=True)
class ExemptEntry:
    """一条失配豁免申报(三维度全命中才豁免)。
    screen = 观察侧画面建档名(= 本次 observe 写入的 sig.screen;logic 族写入恒 None);通配走注册表 ('*', field) 键,条目内不写 '*'(会吞掉「买了没扣钱」类真失败)。
    field = 状态容器字段名(GameState 字段,如 'gold')。
    logic_evidence = 逻辑侧写端 evidence 前缀(EXEMPT_ANY = 不限写端;按写端前缀分流失配成因,不波及同字段其他写端)。
    reason = 持久索引(文件路径/符号名 或纯语义描述);条目为代码常量,变更走 review。
    """

    screen: str
    field: str
    logic_evidence: str
    reason: str


#: 失配豁免注册表(键 = (screen, field),值为条目元组——同画面同字段可并存多条不同写端前缀的豁免)。
#: 扩面 = 在此登记代码常量,禁运行时动态增删。
EXEMPT_REGISTRY: dict[tuple[str, str], tuple[ExemptEntry, ...]] = {}
# 高效决策(id 301701)窗末失配豁免:覆盖写端前缀盘点全集(effect_* 裸词含 @frame 变体,程序化盘点)。
# 禁硬编码计数,新写端入域时同步扩面。
EXEMPT_REGISTRY[('货币战争-备战-开商店', 'free_refresh_left')] = (
    ExemptEntry(screen='货币战争-备战-开商店',
                 field='free_refresh_left',
                 logic_evidence='proj_refresh_free_left',
                 reason='高效决策 50s 墙钟窗末游戏侧清零全部免费刷新(desc 明写);计数器模型无墙钟驱动维(墙钟驱动维待裁);窗末观察 0 对逻辑余量的覆盖 = 机制差异非推算 bug'),
    ExemptEntry(screen='货币战争-备战-开商店',
                 field='free_refresh_left',
                 logic_evidence='effect_burst',
                 reason='高效决策 50s 墙钟窗末游戏侧清零全部免费刷新(desc 明写);计数器模型无墙钟驱动维(墙钟驱动维待裁);窗末观察 0 对逻辑余量的覆盖 = 机制差异非推算 bug'),
    ExemptEntry(screen='货币战争-备战-开商店',
                 field='free_refresh_left',
                 logic_evidence='effect_node',
                 reason='高效决策 50s 墙钟窗末游戏侧清零全部免费刷新(desc 明写);计数器模型无墙钟驱动维(墙钟驱动维待裁);窗末观察 0 对逻辑余量的覆盖 = 机制差异非推算 bug'),
    ExemptEntry(screen='货币战争-备战-开商店',
                 field='free_refresh_left',
                 logic_evidence='effect_plane',
                 reason='高效决策 50s 墙钟窗末游戏侧清零全部免费刷新(desc 明写);计数器模型无墙钟驱动维(墙钟驱动维待裁);窗末观察 0 对逻辑余量的覆盖 = 机制差异非推算 bug'),
    ExemptEntry(screen='货币战争-备战-开商店',
                 field='free_refresh_left',
                 logic_evidence='effect_plane_refire',
                 reason='高效决策 50s 墙钟窗末游戏侧清零全部免费刷新(desc 明写);计数器模型无墙钟驱动维(墙钟驱动维待裁);窗末观察 0 对逻辑余量的覆盖 = 机制差异非推算 bug'),
    ExemptEntry(screen='货币战争-备战-开商店',
                 field='free_refresh_left',
                 logic_evidence='refresh_random_sample',
                 reason='高效决策 50s 墙钟窗末游戏侧清零全部免费刷新(desc 明写);计数器模型无墙钟驱动维(墙钟驱动维待裁);窗末观察 0 对逻辑余量的覆盖 = 机制差异非推算 bug'),
)


def lookup_mismatch_exempt(screen: str | None, field_name: str,
                           logic_evidence: str | None) -> ExemptEntry | None:
    """失配豁免查表(先精确桶 (screen, field_name)、后通配桶 ('*', field_name),两桶独立评估互不阻断——精确桶 evidence 不中不跳过通配桶)。
    桶内逐条比对 logic_evidence 前缀,首条全维命中即返回;logic_evidence 为 None 时仅 EXEMPT_ANY 条目可命中(禁把「无注记」当任意前缀)。
    :param screen: 观察侧 sig.screen(可为 None);:param field_name: 状态容器字段名;:param logic_evidence: 逻辑侧 Field.evidence(可为 None)。
    """
    buckets: tuple[tuple[str, str], ...] = (
        ((screen, field_name),) if screen is not None else ()) + \
        ((EXEMPT_ANY, field_name),)
    for key in buckets:
        for entry in EXEMPT_REGISTRY.get(key, ()):
            if entry.logic_evidence == EXEMPT_ANY or (
                    logic_evidence is not None
                    and logic_evidence.startswith(entry.logic_evidence)):
                return entry
    return None


#: 真失配告警钩子槽(缺省 None = 测试/sim 零副作用,只留存证据不停机)。
#: 生产装配点 = currency_war_app 的 CurrencyWarApp.__init__ 一处;手动局的开局原语不装(理由见模块说明)。
_ANDON_HOOK: Callable[[dict], None] | None = None


def set_reconcile_andon_hook(fn: Callable[[dict], None] | None) -> None:
    """接通/复位真失配告警钩子(None = 关,缺省态)。
    契约:真失配缺陷行落行后同步调用 fn(row),fn 异常不阻塞写路径(best-effort)。
    row = 缺陷行 dict,键 = ts / field / expected / actual / observed_evidence / screen / actor / group_id / logic_evidence。
    """
    global _ANDON_HOOK
    _ANDON_HOOK = fn


def fire_reconcile_andon(row: dict) -> None:
    """触发真失配告警(best-effort:钩子缺席/异常都不阻塞观察写链;
    由 cw_game_state 缺陷行落行后调用,本模块不自判触发时机)。"""
    hook = _ANDON_HOOK
    if hook is None:
        return
    try:
        hook(row)
    except Exception as e:  # noqa: BLE001  失配告警 best-effort,不毒化写入链
        log.debug(f'[cw-gs] reconcile andon skip: {e}')
