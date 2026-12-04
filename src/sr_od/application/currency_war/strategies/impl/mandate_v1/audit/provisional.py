"""未标定项 fail-closed 开关注册表:静态登记未标定清单 + 后补槽位,每项一个 Optional 槽位。
缺省 None = 对应判据分支 fail-closed;槽位随消费面停用即撤槽,现状以 _SLOTS 为准。
标定值只能经本模块 inject 显式注入(带 CI 对象),禁散落各判据文件——「注入即开闸」事故的结构性防线。
V̄ 拟合族类型级封印:V_BAR 槽 get 恒返 None 且 inject 拒绝,永不作闸门;V_gap 不在封印清单(标定后合法消费)。
"""
from __future__ import annotations

# 遭遇选档判据的标定注入面在策略层 encounter_pick.apply_calibration(fill 双键),
# 与本模块槽位物理隔离,互不可见。
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class CalibValue:
    """标定注入值(带 CI;端点选择随消费位走,注入不预取端)。
    injected_form=True = 注入形态(非生产开闸口径)。"""

    value: float
    ci_lo: float | None = None
    ci_hi: float | None = None
    injected_form: bool = False


@dataclass(frozen=True)
class _Slot:
    nmf_ref: str          # 未标定清单条目号或后补出处
    sealed: bool = False  # 类型级封印(V̄ 拟合族)


# : 槽位登记表(键 = 符号名;消费面停用即撤槽,登记后补)。
_SLOTS: dict[str, _Slot] = {
    # —— 未标定清单快照的存活槽;零槽位由 statefn/lambda_death.py λ 表承载 ——
    'U_X': _Slot('#1 u_x/H_x 使用概率/需要时距;分槽/带序逐格(R17-4)'),
    'RHO_IMPUTE': _Slot('#4 ρ 摊派口径(A7);均匀摊保守首版'),
    'NBAR_ESTIMATOR': _Slot('#5 n̄ 估计器(实估,误差二阶 A3)'),
    'T_SEARCH_A': _Slot('#6 A/T_search 组成(活跃窗口付费份额确定性查表)'),
    'LAMBDA_S_EQUIP': _Slot('#7 λ_s 装备来源流/partner 到位率(只有序/支配可消费)'),
    'V_FURNACE': _Slot('#8 v_F/v_B 炉/死库存价值(sim 唯一标定通道)'),
    'C_FRAME_Q': _Slot('#9 c_frame/q(P34-b;q plaza 先验只撑量级)'),
    'DELTA_P_WIN': _Slot('#10 Δp(d→胜率换算;P43 只供外差项)'),
    # —— 类型级封印族(V̄ 拟合族永不作闸门)——
    'V_BAR': _Slot('#13 V̄ 刷新价值门量;比较项不授权,禁作闸门', sealed=True),
    'P3_LENGTH_STAT': _Slot('P3 长度统计量(R41-3【拟·语料统计】;通关语料出现前不可填)'),
}

#: 槽位值存储(缺省全 None = fail-closed)
_VALUES: dict[str, CalibValue | None] = dict.fromkeys(_SLOTS)


def get(name: str) -> CalibValue | None:
    """槽位读。None = fail-closed:对应判据分支不评估/不产追加动作,绝不向骨架层渗漏为否决。
    封印族(V̄)恒 None。"""
    slot = _SLOTS.get(name)
    if slot is None:
        raise KeyError(f'unknown provisional slot: {name}')
    if slot.sealed:
        return None
    return _VALUES[name]


def is_none(name: str) -> bool:
    """None 期探针(θ_unavailable 等分键记数的判定入参,R24-2)。"""
    return get(name) is None


# ===== 槽位值域守卫 =====
# inject 是唯一开闸通道,值域防线只能在通道本体做写入前校验(防绕行);
# 守卫只覆盖 value(CI 端点不入守卫),未登记槽位保持既有语义、不装假守卫。

# : 守卫登记表(键 = 槽位名;随各槽标定逐个登记;
# : 现役空表 = 全部槽位无值域守卫)。
_VALUE_GUARDS: dict[str, Callable[[CalibValue], str | None]] = {
}


def inject(name: str, value: CalibValue) -> None:
    """显式注入(唯一开闸通道;封印族拒绝;值域守卫槽越域即拒)。
    测试注入后须 ``reset`` 复原,防 session 内残留开闸状态(测试纪律:
    改全局态必须复原)。"""
    slot = _SLOTS.get(name)
    if slot is None:
        raise KeyError(f'unknown provisional slot: {name}')
    if slot.sealed:
        raise ValueError(f'slot {name} 系类型级封印族(R10-2),禁注入')
    guard = _VALUE_GUARDS.get(name)
    if guard is not None:
        violation = guard(value)
        if violation:
            raise ValueError(
                f'槽位 {name} 值域守卫拒绝注入:{violation}(T-214/)')
    _VALUES[name] = value


def reset(name: str | None = None) -> None:
    """复位(测试隔离/重注入前的清场)。"""
    if name is None:
        for k in _VALUES:
            _VALUES[k] = None
    else:
        _VALUES[name] = None


def slot_names() -> tuple[str, ...]:
    """登记槽位名全集(审计/静态断言消费)。"""
    return tuple(_SLOTS)


__all__ = ['CalibValue', 'get', 'inject', 'is_none', 'reset', 'slot_names']
