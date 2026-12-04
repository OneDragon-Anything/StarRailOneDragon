"""货币战争 胜率模型 · 影子模式适配类(win_model M1)。
影子模式硬边界:predict 不接任何 sim 结算路径、不被结算分派器调用,
只把预测落 shadow_log 供离线交叉核对「模型预测 vs 实机结果」;模型本体 =
离线训练的 P1 域 killed 分类探针(LR+L2,joblib,存 .debug gitignored 区),
模型文件缺失时 available=False、predict 返回 None(不抛)。标签源 = outcomes.killed。
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sr_od.application.currency_war.data.cw_chars import get_char
from sr_od.application.currency_war.data.cw_traits_data import trait_by_name

from sr_od.application.currency_war.knowledge.cw_line_facts import _CORE_TRIO
from sr_od.application.currency_war.telemetry.cw_win_features import (
    features_from_deployed,
)


#: 模型产物目录(离线训练输出;gitignored,模型走运行时资产惯例不进 git)。
_MODEL_DIR = Path('.debug/temp/currency_war/cw_dev/win_model_v0')
_MODEL_PATH = _MODEL_DIR / 'w30_lr_killed.joblib'
_META_PATH = _MODEL_DIR / 'w30_meta.json'
_SHADOW_LOG = _MODEL_DIR / 'shadow_predictions.jsonl'

# : 引擎实体单一源:DOT 件池只收 ≤2 费过渡件(海瑟音4/黑天鹅5 这类终局件不进池),
# : 旧训练 meta 若仍列已下架的 seele 特征列,向量装配缺列按 0 兜底不炸。
_TRIO = tuple(sorted(_CORE_TRIO))
_DOT_POOL = tuple(sorted(
    m for m in trait_by_name['持续伤害'].members
    if (ch := get_char(m)) is not None and ch.cost <= 2))
_NODE_TYPES = ('普通战斗', '遭遇', 'boss')

# ── plaza 先验面样本权重 ──
# : 无 use 计数帖的基础权重(与遥测行权重同级,先验面最低话语权)。
PLAZA_BASE_WEIGHT: float = 1.0
# : 先验面份额:plaza 全量权重和归一到「等效遥测局数」的倍数,
# : =1.0 即先验面与遥测集同话语权,防生存者语料淹没遥测基准。
PLAZA_PRIOR_FACE_N: float = 1.0


def plaza_sample_weight(use: int) -> float:
    """单篇 plaza 帖 → 原始样本权重:use>0 时 = PLAZA_BASE_WEIGHT + ln(1+use)
    (对数压缩,防头部帖数千 use 直接作权重淹没遥测集);use<=0 取基础权重。
    返回原始权重,训练消费前必须经 plaza_prior_weights 归一,禁直接进 loss。
    """
    u = max(int(use), 0)
    if u <= 0:
        return PLAZA_BASE_WEIGHT
    import math
    return PLAZA_BASE_WEIGHT + math.log1p(u)


def plaza_post_features(post: Any) -> dict[str, Any]:
    """单篇 plaza 帖(PlazaPost)→ 胜率模型特征行:features_from_deployed 全量列
    + plaza 附加列(plaza_use/plaza_weight_raw/n_carry/n_labels/n_portals/n_augs)。
    缺字段兜底为 0;本函数不产标签:帖恒为赢家(生存者偏差),训练侧固定 y=1。
    """
    eq_map = dict(post.equips)
    deployed = [
        {'char_id': name, 'star': star, 'equips': list(eq_map.get(name, []))}
        for name, star, _cost, _pos, _is_carry in post.units
    ]
    base = features_from_deployed(deployed)
    feats = dict(_engine_columns(base))
    feats.update({
        'plaza_use': int(post.use),
        'plaza_weight_raw': plaza_sample_weight(post.use),
        'n_carry': len(post.carries),
        'n_labels': len(post.labels),
        'n_portals': len(post.portals),
        'n_augs': len(post.augs),
    })
    return feats


def _engine_columns(base: dict[str, Any]) -> dict[str, Any]:
    """基础特征 dict → 追加引擎覆盖度派生列(单一源,features 共用)。

    engine_trio/dot_pieces 实体出处见模块头「引擎实体单一源」注释。
    """
    bow: dict[str, int] = base['bow']
    th = {int(k): v for k, v in base['tier_hist'].items()}
    return {
        **base,
        'star2_plus': sum(v for k, v in base['star_hist'].items() if int(k) >= 2),
        'tier_sum': sum(k * v for k, v in th.items()),
        'n_tier1': th.get(1, 0),
        'n_tier2': th.get(2, 0),
        'engine_trio': sum(bow.get(c, 0) for c in _TRIO),
        'dot_pieces': sum(bow.get(c, 0) for c in _DOT_POOL),
    }


def plaza_prior_weights(feats_rows: list[dict[str, Any]],
                        n_telemetry: int) -> list[float]:
    """plaza 特征行集 → 归一后样本权重:全集线性缩放到
    PLAZA_PRIOR_FACE_N * n_telemetry,先验面与遥测集话语权比固定、
    内部相对排序不变;空集原样返回空表。
    """
    raw = [float(r.get('plaza_weight_raw', PLAZA_BASE_WEIGHT)) for r in feats_rows]
    total = sum(raw)
    if total <= 0 or not raw:
        return raw
    scale = PLAZA_PRIOR_FACE_N * max(int(n_telemetry), 1) / total
    return [w * scale for w in raw]


#: 概率再校准(Platt scaling)的 clip 下/上界:logit 变换前夹住概率,
#: 防 p=0/1 的 ±inf(遥测基准数据里均衡 LR 输出极端值的行会被 clip 而非爆掉)。
_PLATT_PROB_EPS: float = 1e-6


@dataclass(frozen=True)
class PlattCalibrator:
    """Platt 概率再校准:p → sigmoid(a·logit(p) + b)。
    参数只允许由 fit_platt_scaling 在带负样本的遥测基准数据上拟合,
    plaza 先验面(恒胜标签)禁入拟合;默认 a=1, b=0 = 恒等映射。
    """

    a: float = 1.0
    b: float = 0.0

    def apply(self, prob: float) -> float:
        """单点概率过校准;输入越界或非有限时原样返回(不做静默修正)。"""
        p = float(prob)
        if not (0.0 <= p <= 1.0) or not math.isfinite(p):
            return p
        if self.a == 1.0 and self.b == 0.0:
            return p  # 恒等短路:数值与语义双零漂移
        z = math.log(p / (1.0 - p)) if 0.0 < p < 1.0 else (
            -742.0 if p == 0.0 else 742.0)  # float64 logit 极限,防 overflow
        return 1.0 / (1.0 + math.exp(-max(min(self.a * z + self.b, 742.0),
                                          -742.0)))


def fit_platt_scaling(y_true: list[int], probs: list[float]) -> PlattCalibrator:
    """在遥测基准数据上拟合 Platt 校准参数(纯函数:只读入参,零 IO,零随机)。
    y_true 须含 0/1 两类、与 probs 等长;单类/退化输入原样返回恒等校准器
    (自动降级关闭,不抛);越界/非有限 probs 剔除后再拟合,生存者面禁入。
    """
    # strict=True:基准数据行数不齐是调用方错误,宁可炸不可静默截断负样本
    pairs = [(float(p), int(y)) for p, y in zip(probs, y_true, strict=True)
             if 0.0 <= float(p) <= 1.0 and math.isfinite(float(p))
             and int(y) in (0, 1)]
    if not pairs:
        return PlattCalibrator()
    ys = [y for _, y in pairs]
    if len(set(ys)) < 2:
        return PlattCalibrator()
    z = []
    for p, _ in pairs:
        pc = min(max(p, _PLATT_PROB_EPS), 1.0 - _PLATT_PROB_EPS)
        z.append(math.log(pc / (1.0 - pc)))
    # numpy/sklearn 延迟到用到处才 import:本模块会被影子功能以外的代码 import,
    # 顶部挂重依赖会连累所有调用方。
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    lr = LogisticRegression(penalty='l2', C=1e6, max_iter=2000, tol=1e-8,
                            solver='lbfgs')
    lr.fit(np.array(z).reshape(-1, 1), np.array(ys))
    return PlattCalibrator(a=float(lr.coef_[0][0]), b=float(lr.intercept_[0]))


@dataclass(frozen=True)
class WinModelVersion:
    """C7 版本指纹(接口形状冻结;标签源可替换位=label_source)。"""

    model_id: str
    feature_set: str
    trained_on: str
    label_source: str


class ShadowKilledModel:
    """P1 域 killed 分类探针的影子模式包装;仅限离线分析与漂移监控,不进结算路径。
    features(deployed) → 特征向量;predict(feats, node_type) → 预测并落 shadow_log。
    """

    def __init__(self) -> None:
        self.version = self._load_version()
        self._model: Any = None
        self._cols: list[str] | None = None

    @staticmethod
    def _load_version() -> WinModelVersion:
        if _META_PATH.exists():
            meta = json.loads(_META_PATH.read_text(encoding='utf-8'))
            return WinModelVersion(
                model_id=meta.get('model_id', 'unknown'),
                feature_set=f"fs1:{len(meta.get('feature_cols', []))}cols",
                trained_on=meta.get('trained_on', 'unknown'),
                label_source=meta.get('label_source', 'unknown'),
            )
        return WinModelVersion('unavailable', 'fs1', '', '')

    @property
    def available(self) -> bool:
        """模型文件是否就位(缺失=影子件静默降级,不影响任何调用方)。"""
        return _MODEL_PATH.exists() and _META_PATH.exists()

    def features(self, deployed: list[dict]) -> dict[str, Any]:
        """战前上场名单 → 特征向量:features_from_deployed 全量特征 + 引擎覆盖度
        派生列(engine_trio/dot_pieces 出处见模块头注释)。node_type 不在此,
        由 predict 单独传入。
        """
        base = features_from_deployed(deployed)
        return _engine_columns(base)

    def _vectorize(self, feats: dict[str, Any], node_type: str) -> list[float]:
        """特征 dict + node_type → 模型列序向量(round_num 缺省按 P1 均值 0)。"""
        assert self._cols is not None
        row = dict(feats)
        row['round_num'] = row.get('round_num', 0)
        for nt in _NODE_TYPES:
            row[f'nt_{nt}'] = 1 if node_type == nt else 0
        return [float(row.get(c, 0)) for c in self._cols]

    def predict(self, feats: dict[str, Any], node_type: str,
                calibrator: PlattCalibrator | None = None) -> dict[str, Any] | None:
        """影子预测:不生效、只记录——返回预测并落 shadow_log,不被 sim 结算分派器调用。
        返回 {'killed': bool, 'killed_prob': float} 供漂移监控交叉核对;无模型返回 None。
        calibrator 默认 None = 不校准(与未引入校准层前零漂移),传恒等 PlattCalibrator() 同样零漂移。
        """
        if not self.available:
            return None
        if self._model is None:
            import joblib
            self._model = joblib.load(_MODEL_PATH)
            meta = json.loads(_META_PATH.read_text(encoding='utf-8'))
            self._cols = meta['feature_cols']
        prob = float(self._model.predict_proba(
            [self._vectorize(feats, node_type)])[0][1])
        if calibrator is not None:
            prob = calibrator.apply(prob)
        out = {'killed': prob >= 0.5, 'killed_prob': prob,
               'model_id': self.version.model_id, 'node_type': node_type}
        _MODEL_DIR.mkdir(parents=True, exist_ok=True)
        with _SHADOW_LOG.open('a', encoding='utf-8') as f:
            f.write(json.dumps(out, ensure_ascii=False) + '\n')
        return out
