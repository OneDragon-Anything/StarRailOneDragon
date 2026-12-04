"""λ_death 分层表(PL 键位面键):键 = 难度带(2)×血带(3)×位面(P1/P2+)×节点类型(4),共 48 格
(非空 38/空格 10);板面/bench 维不入键。数值为实机语料的死亡危险率校准估计,含逐格消费
标签与空格回退处置。启动必载:import 时即加载,加载失败或格值 None = 损坏守卫 + 报警,
不作合法缺省。新增决策消费约束:区间敞口比较 + 保守端 + 单调约束,禁边际引用、禁闸门。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from one_dragon.utils.log_utils import log

if TYPE_CHECKING:
    pass
#: 表工件路径(与本模块同目录 data/ 下;启动必载)
_TABLE_PATH: Path = Path(__file__).parent / 'data' / 'lambda_death_pl_v33.json'

# : 濒死带边界
HP_BAND_NEAR_DEATH: int = 15
#: 难度带分界(难度带定界数据分布驱动:(103,108)/(108,132))
DIFFICULTY_BAND_BOUND: int = 108


@dataclass(frozen=True)
class LambdaCell:
    """λ3 表单格(3 轮窗累积危险率的单调 PAV 估计 + cluster bootstrap CI)。
    label 取值:可消费/仅方向/禁用/空格(空格 = 表内第四态,≠域外≠损坏);fallback = 表侧回退处置文案。
    """

    n: int
    mono: float | None
    ci_lo: float | None
    ci_hi: float | None
    label: str
    fallback: str = ''


class LambdaTableCorruptError(RuntimeError):
    """λ 表损坏守卫:启动必载失败/格值缺失时抛出并报警。判据侧捕获后按「缺输入 = 最保守
    信号面」处置(动作面降 signal-only);本模块只负责守卫与报警,不替判据定行为。
    """


def _load_table() -> dict[str, LambdaCell]:
    """启动必载 + 损坏守卫:import 期执行,失败即一次性 ``[cw!][lambda]`` 报警并置损坏态。
    损坏态 = 空 dict 而非抛错:抛错会打断整个包 import(表损坏与核不存在两态不可辨),
    查表返回 None(与域外同判)。
    """
    global _ALARM_FIRED
    try:
        raw = json.loads(_TABLE_PATH.read_text(encoding='utf-8'))
        cells: dict[str, LambdaCell] = {}
        for key, c in raw['cells'].items():
            if c['label'] in ('可消费', '仅方向'):
                # 可消费格必须有完整 CI 端点——缺任一端=损坏(禁伪精度格混入消费)
                if c['ci_lo'] is None or c['ci_hi'] is None or c['mono'] is None:
                    raise ValueError(f'consumable cell missing CI: {key}')
            cells[key] = LambdaCell(
                n=c['n'], mono=c['mono'], ci_lo=c['ci_lo'], ci_hi=c['ci_hi'],
                label=c['label'], fallback=c.get('fallback', ''))
        if len(cells) != 48:
            raise ValueError(f'expect 48 cells, got {len(cells)}')
        return cells
    except Exception as e:  # noqa: BLE001 - 损坏守卫须兜住一切载入失败形态
        _ALARM_FIRED = True
        log.error('[cw!][lambda] λ_death PL 键主表(v3.3)启动必载失败=%s;'
                  '查表将恒返 None(域外同判),判据侧按缺输入最保守信号面处置', e)
        return {}


#: 损坏报警探针(True=本次进程内已发过损坏报警;测试断言用,生产行为不变)
_ALARM_FIRED: bool = False

#: 启动必载的表;损坏态=空 dict + 报警,见 _load_table)
_LAMBDA_TABLE: dict[str, LambdaCell] = _load_table()


def table_loaded() -> bool:
    """表健康探针:启动必载成功且非损坏态(测试/遥测消费)。"""
    return bool(_LAMBDA_TABLE) and not _ALARM_FIRED


def difficulty_band(difficulty_value: int | None) -> str | None:
    """难度 → 难度带(D0/D1):局内敌方难度读数真值优先,公式 interim 兜底。真值缺失(None)
    时返回 None 交由键查询落域外,不在本函数静默兜底——interim 公式系数系【推·语料拟合】
    量(随语料分布漂移),禁在此产假真值。
    """
    if difficulty_value is None:
        return None
    return 'D0' if difficulty_value < DIFFICULTY_BAND_BOUND else 'D1'


def cell(key: str | None) -> LambdaCell | None:
    """键 → 表格(查表唯一入口;None=域外/空键/损坏态,三态同判 )。"""
    if key is None or not _LAMBDA_TABLE:
        return None
    return _LAMBDA_TABLE.get(key)


__all__ = [
    'DIFFICULTY_BAND_BOUND', 'HP_BAND_NEAR_DEATH',
    'LambdaCell', 'LambdaTableCorruptError', 'cell', 'difficulty_band',
    'table_loaded',
]
