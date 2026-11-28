"""货币战争**投资环境画面**额外识别器(per-screen recognizer)。

``analyze_screen`` 精准命中「货币战争-投资环境」后,框架按 ``screen_name`` 查表调用本识别器,把当前
**3 选 1 候选环境名**(画面左→右卡位序)+ **整组刷新剩余次数**塞进返回的 ``extras``,供智能体 /
HTTP 消费方直接读用,不必自己 OCR / 看图。环境名与刷新余量是「选哪个环境 / 刷不刷」决策的核心输入。

**并发安全(关键)**:本 ``recognize`` 必须是**纯读** —— 不写 ``self.``、不写模块全局、不读写
``cw_match.session``(同 ``briefing_recognizer``)。故:

- ``env_names`` 经 ``cw_obs_core._area_rect`` 取 ``读区-环境名横带`` area + ``_ocr`` OCR +
  正则筛选 + center.x 排序(area 横带罩三张候选卡的卡名行,现有 ``读区-环境名`` 只对准中间卡)。
- ``refresh_left`` 复用 ``cw_node_obs.read_invest_refresh_counts``(kind='env')—— **纯 OCR + 正则**
  (area/兜底 rect + 正则滤取,不写任何 session / 全局),可安全复用。

**OCR 原名透传(刻意不产标准注册名)**:bot 链路对候选名有观察标准化门
(``CwScreenInvestEnv._standardize_options``:形变归一 + LCS 兜底 + 歧义拒判,失败即重观察),
识别器 extras 沿 ``InvestStrategyRecognizer`` 先例透传 OCR 原名,不做标准化——标准化失败是
「重观察重读」语义,extras 静默丢弃/猜名都会掩盖识别质量问题;消费方需要标准名时可自行对照
``INVESTMENT_ENVS`` 注册表。
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

from one_dragon.base.screen.screen_recognizer import ScreenRecognizer
from sr_od.application.currency_war.kernel.cw_obs_core import _area_rect, _ocr
from sr_od.application.currency_war.obs.cw_node_obs import read_invest_refresh_counts

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.screen.screen_info import ScreenInfo
    from sr_od.context.sr_context import SrContext

# 投资环境屏 screen_info(currency_war_invest_env.yml)
INVEST_ENV_SCREEN: str = '货币战争-投资环境'
A_ENV_NAMES_BAND: str = '读区-环境名横带'   # 三张候选卡卡名行横带(与投资环境 yml 的 area 名一致)

# 环境名筛选:环境名中文为主、长度合理(昼之半神概念股7 / 特邀专家:银狼7);滤纯数字/符号噪声
_NAME_MIN, _NAME_MAX = 2, 8


@dataclass
class _InvestEnvState:
    """投资环境画面领域事实(组装后 ``asdict()`` 转 dict 回传;类型化单一真相源)。

    字段类型对齐各 reader 返回(读不到均不伪造)。
    """

    env_names: list[str]          # 3 张候选环境卡名(OCR 原名,画面左→右卡位序;读不到→[])
    refresh_left: int | None      # 整组刷新剩余次数(屏上「剩余次数:N」直读;读不到→None)


class InvestEnvRecognizer(ScreenRecognizer):
    """货币战争投资环境画面额外识别器。"""

    screen_name: str = INVEST_ENV_SCREEN   # '货币战争-投资环境'

    # extras 字段说明(随analyze 响应平级返回 extras_doc;键集与 _InvestEnvState 一致)
    extras_doc: dict[str, str] = {
        'env_names': '3 张候选环境卡名 list(OCR 原名未标准化,按画面左→右卡位序;'
                     'bot 链路经观察标准化门归一到 INVESTMENT_ENVS 注册名;读不到→[],不伪造)',
        'refresh_left': '整组刷新剩余次数 int(屏上「剩余次数:N」计数,全局一份非逐卡;'
                        '0 = 尽;读不到→None,不伪造)',
    }

    def recognize(
        self,
        ctx: SrContext,
        image: MatLike,
        screen_info: ScreenInfo,   # noqa: ARG002  命中画面 ScreenInfo;经 cw_obs_core 读 area,暂未直接用
    ) -> dict | None:
        """读投资环境画面的候选环境名 / 刷新余量 → dict(纯读,见模块 docstring 并发安全说明)。

        Args:
            ctx: 运行上下文。
            image: 投资环境画面截图(analyze 已截,复用)。
            screen_info: 命中画面的 ScreenInfo。

        Returns:
            ``_InvestEnvState`` 的 dict 视图(``env_names`` / ``refresh_left``);
            字段含义见 ``_InvestEnvState``。
        """
        rect = _area_rect(ctx, A_ENV_NAMES_BAND, INVEST_ENV_SCREEN)
        hits: list[tuple[str, float]] = []
        for r in _ocr(ctx, image, rect):
            name = (r.data or '').strip()
            # 中文为主、长度合理、滤纯数字/符号噪声(环境名必有中文)
            if (_NAME_MIN <= len(name) <= _NAME_MAX
                    and re.search(r'[一-鿿]', name)):
                hits.append((name, r.center.x))
        # OCR 引擎返回序无排序保证;卡位序 = 画面左→右(center.x 升序),同先例
        # read_affixes_with_pos 的位置域序口径(等值 x 稳定排序保持 OCR 序)。
        hits.sort(key=lambda t: t[1])
        counts = read_invest_refresh_counts(ctx, image, 'env')
        return asdict(_InvestEnvState(
            env_names=[name for name, _ in hits],
            refresh_left=(counts[0][0] if counts else None),
        ))
