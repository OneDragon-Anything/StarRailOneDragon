"""决策回放 harness:对历史局的 GameState 真值帧重放商店决策(decide_shop_screen),验证策略改动动了哪些决策。
数据源 = state/journal.jsonl,按 (run, plane, round) 取每轮最后一次写入的 state 快照,经 restore_state_snapshot 恢复后走生产同路决策。
用法:uv run python -m sr_od.application.currency_war.sim.cw_replay
    [--run ID] [--rounds N] [--dir <状态流水目录>];不传 --run 回放全部 run,不传 --dir 读实时目录。
⚠️ 策略态不入流水,每轮全新 session,终局阵容锁定的延续性语义与实跑不可比;轮真值 = 该轮最后一次状态容器写入的快照(战斗/结算中间态不算独立轮)。
"""
from __future__ import annotations

import sys
from pathlib import Path

from sr_od.application.currency_war.kernel.cw_game_state import (
    GameState,
    game_state_of,
    gold_of,
    node_kind_of,
    restore_state_snapshot,
)
from sr_od.application.currency_war.kernel.cw_observe import DEFAULT_REPLAY_DIR
from sr_od.application.currency_war.kernel.cw_strategy_session import StrategySession
from sr_od.application.currency_war.telemetry.journal_query import (
    read_journal,
    round_state_snapshots,
)


class _Cfg:
    faction_priority: list[str] = ['仙舟', '列车同行', '持续伤害', '护盾', '治疗']


def _fmt(actions: list) -> str:
    parts = []
    for a in actions:
        t = type(a).__name__
        if t == 'CwActionBuyCardParam':
            # 买牌打槽号与牌名(牌名取提案时的 expect;参数只带槽位)
            parts.append(f"Buy(槽{a.slot} {a.expect})")
        elif t in ('CwActionLevelUpParam', 'CwActionLevelUpShopParam'):
            # 按类型名字符串分发:旧 journal 流水里有退役的 LevelUpShop 名,两名都认
            parts.append('LvUp')
        elif t == 'CwActionRefreshShopParam':
            parts.append('D')
        elif t == 'CwActionSellBenchParam':
            parts.append(f"Sell({a.slot})")
        else:
            parts.append(t)
    return ' '.join(parts) or '(空)'


def main() -> None:
    sys.stdout.reconfigure(encoding='utf-8')  # type: ignore[attr-defined]
    args = sys.argv[1:]
    run_id = ''
    rounds = 0
    replay_dir: Path | None = None
    i = 0
    while i < len(args):
        if args[i] == '--run':
            run_id = args[i + 1]
            i += 2
        elif args[i] == '--dir':
            replay_dir = Path(args[i + 1])
            i += 2
        elif args[i] == '--rounds':
            rounds = int(args[i + 1])
            i += 2
        else:
            i += 1

    # 回放只走 mandate_v1(与实机/sim 同源);journal 里 decision_v2 是历史档案别名,同路接受
    from sr_od.application.currency_war.strategies.impl.mandate_v1.bridge import (
        MandateV1Strategy,
    )
    rows = read_journal(replay_dir if replay_dir is not None else DEFAULT_REPLAY_DIR)
    snaps = round_state_snapshots(rows, run_id)
    if not run_id:
        runs = {k[0] for k in snaps}
        print(f'⚠ 未指定 --run:回放对象 = {len(runs)} 个 run 的轮键排序'
              '遍历(跨局非单局连续演化;单局判读请加 --run <run_id>)')
    elif not snaps:
        print(f'⚠ --run {run_id} 在状态流水无轮快照(id 不存在,'
              '或该段已被滚动清理——journal.retirement.jsonl 里可见)')
        return
    print(f'=== 决策回放(journal 源){run_id or "(全部 run)"} ===')

    for n_done, key in enumerate(sorted(snaps)):
        if rounds and n_done >= rounds:
            break
        rid, plane, rnd = key
        # 每轮全新创建 session(策略态不入流水,恢复不了;判读边界见模块 docstring),
        # 快照恢复进该 session 的状态容器后走生产同路决策。
        sess = StrategySession()
        _cfg = _Cfg()
        gs: GameState = game_state_of(sess)
        strat = MandateV1Strategy(gs, _cfg)
        sess.strategy_state = strat.state   # 状态同源接入(过渡桥)
        # (gs 宿主接入调用 = CwStrategy.state setter 内建,构造即挂。)
        restore_state_snapshot(gs, snaps[key])
        try:
            actions = strat.decide_shop_screen(sess, _cfg)
            plan = _fmt(actions)
        except Exception as e:
            plan = f'⚠ plan 异常: {type(e).__name__}: {e}'
        hp = gs.hp.value
        kind = node_kind_of(gs) or ''
        print(f'  p{plane}r{rnd} g={gold_of(gs)} hp={hp} node={kind}'
              f' [{rid}]: {plan}')


if __name__ == '__main__':
    main()
