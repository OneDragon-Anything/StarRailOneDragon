"""开拓商店画面观察上报(kernel 纯数据)。

观察面 = 一帧的读数(开拓力余额、商品池四槽、帕姆王进度),识别在 ``obs/cw_trainshop_obs``。
report 摄入点 = ``operations/cw_screen/cw_screen_train_shop_observer.py``(MCP 的画面观察器
在开拓商店画面上写状态的入口)。bot 不用开拓商店(主循环只收起面板),不走这里。
适用范围边界:买商品、刷新是动作,它们上报零写——真值归下一帧观察覆盖。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_game_state import (
    ChannelSig,
    GameState,
    _validate_sig,
)

if TYPE_CHECKING:
    from sr_od.application.currency_war.obs.cw_trainshop_obs import (
        TrainShopFrameReading,
    )

#: 商品卡进状态容器的键 = 读数 ``TrainShopCard`` 去掉 ``slot``(外层已有,不存两份)
#: 与 ``x``(坐标不存:点击点由动作 op 按画面档「商品卡-N」直算)。
CARD_KEYS: tuple[str, ...] = ('name', 'faction', 'cost', 'star', 'trial', 'item_type')

#: 三个字段写入时的来源注记。
_EVIDENCE: str = 'train_shop_frame'


def train_shop_cards_of(panel: dict) -> list[dict] | None:
    """面板读数里的商品池 → 状态容器与给 agent 的读数共用的形状。

    返回 ``None`` = 这一帧的面板不是四张商品卡的形态(展示卡态 / 认不出形态)。
    元素 ``{slot, kind, card}``:``slot`` 1 到 4,画面物理槽序(左→右,= 画面档「商品卡-N」
    的 N);``kind`` = content 商品 / refresh「全部刷新」/ unknown 认不出;``card`` 只留
    :data:`CARD_KEYS` 六个键,认不出的槽是 ``None``。
    """
    cards = panel.get('shop_cards')
    if not isinstance(cards, list):
        return None
    out: list[dict] = []
    for slot_no, entry in enumerate(cards, 1):
        card = entry.get('card') if isinstance(entry, dict) else None
        out.append({
            'slot': slot_no,
            'kind': entry.get('kind') if isinstance(entry, dict) else 'unknown',
            'card': ({k: card.get(k) for k in CARD_KEYS}
                     if isinstance(card, dict) else None),
        })
    return out


def report_screen_train_shop_obs(gs: GameState, reading: TrainShopFrameReading, *,
                                 sig: ChannelSig) -> None:
    """开拓商店画面观察上报:余额、商品池、累计消费进度写进状态容器(唯一写端)。

    - ``train_shop_balance`` / ``train_shop_spent``:读到才写,读不到不写(字段有过正式值
      以后失读不清成 None,沿用旧值);``train_shop_spent`` 取帕姆王进度「N/500」的 N。
    - ``train_shop_cards``:面板是四张商品卡的形态(读数 ``mode == 'slots'``)→ 整表覆盖写;
      展示卡态、认不出形态 → 置 None(画面上没有商品池是结构事实,走
      :meth:`GameState.leave_screen`)。

    每帧直接覆盖旧值:这三个字段没有逻辑写端,不存在「推算与实读对不上」的失配。
    """
    _validate_sig(sig, ('obs',))
    if reading.balance is not None:
        gs.observe(gs.train_shop_balance, int(reading.balance),
                   evidence=_EVIDENCE, sig=sig)
    cards = (train_shop_cards_of(reading.panel)
             if reading.panel.get('mode') == 'slots' else None)
    if cards is not None:
        gs.observe(gs.train_shop_cards, cards, evidence=_EVIDENCE, sig=sig)
    else:
        gs.leave_screen(gs.train_shop_cards, sig)
    if reading.pam_progress is not None:
        gs.observe(gs.train_shop_spent, int(reading.pam_progress[0]),
                   evidence=_EVIDENCE, sig=sig)
