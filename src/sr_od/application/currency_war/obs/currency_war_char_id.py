"""货币战争角色识别:SIFT 特征匹配模板库(纯 CV,无 ctx/screen_info 依赖,可离线测)。
生产库 = assets/template/cw_character_avatar:官方立绘库(plaza big_icon 烘焙,中文规范名 key,含变体目录),
由 skills/sr-od-dev-currency-war/scripts/gen_plaza_chars.py 生成;avatar_id = 模板目录名,
规范名映射在 cw_identity_obs.resolve_char_name(中文 key 直接返,英文 id 走映射)。
匹配要点:min_inliers + ambiguity_ratio 过滤低置信,空槽/非角色自然落 None;原尺寸认不出的小裁片放大重比一遍(见 identify_character);部署 op 模板由调用方传入,离线测试用 load_avatar_templates 加载。
"""
from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np
from cv2.typing import MatLike

from one_dragon.utils.file_utils import get_project_root

# SIFT 检测器(与 one_dragon.utils.cv2_utils.feature_detector 同源)
_SIFT = cv2.SIFT_create()  # type: ignore[attr-defined]  # cv2 stubs 不含 SIFT(实际存在,opencv-python>=4.4 内置)
_MATCHER = cv2.BFMatcher()

#: 共享 SIFT 对象的锁,同一时刻只一个线程用它(逐模板匹配和 RANSAC 不在锁里)。
#: 认角色现在单线程,锁不构成等待;留着是为以后拆多线程时不用重新排查谁在用这个对象。
_SIFT_LOCK = threading.Lock()


def sift_detect(gray: MatLike, mask: MatLike | None = None) -> tuple[tuple, MatLike | None]:
    """带锁调共享 SIFT 对象的 ``detectAndCompute`` → ``(关键点, 描述子)``;没有特征时描述子为 None。
    通道口径:输入 ``gray`` 单通道灰度图、``mask`` 单通道掩码(只在掩码区提特征,可空),不产出图像。
    凡是用 ``_SIFT`` 提特征的地方都走这里,不直接调 ``_SIFT.detectAndCompute``。
    """
    with _SIFT_LOCK:
        return _SIFT.detectAndCompute(gray, mask)

AvatarTemplates = dict[str, tuple[MatLike, tuple, np.ndarray]]
"""{char_id: (gray, keypoints, descriptors)}"""


#: 带透明通道的 4 通道 PNG 模板压平背景灰度(游戏棋盘角色卡底色约 35 级深灰,
#: 压平到同亮度底色可使人物轮廓边缘梯度方向与游戏卡片一致,实测内点显著高于亮灰底)。
_RGBA_BG_GRAY: int = 35


def load_avatar_templates(avatar_dir: Path) -> AvatarTemplates:
    """加载目录下所有角色头像模板,预计算 SIFT 关键点/描述子;每角色目录 raw.png(主模板)+ 可选变体 raw_*.png(键带 #k 后缀,识别返回时剥离)。
    4 通道 BGRA PNG:透明区按 alpha 压平到深灰卡底(_RGBA_BG_GRAY)再转灰度,未配 mask*.png 时自动用 alpha>128 作 SIFT 掩码;
    3 通道 BGR PNG:有同尺寸 mask*.png 则在掩码区提特征,无则全图。
    """
    templates: AvatarTemplates = {}
    for child in sorted(avatar_dir.iterdir()):
        if not child.is_dir():
            continue
        variant_idx = 0
        for raw in sorted(child.glob('raw*.png')):
            if raw.stem != 'raw' and (not raw.name.startswith('raw_') or 'bak' in raw.stem):
                continue   # raw_bak*.png 等备份文件不进库;变体=raw_*.png
            img = cv2.imdecode(np.fromfile(str(raw), dtype=np.uint8), cv2.IMREAD_UNCHANGED)
            if img is None:
                continue
            alpha_mask: MatLike | None = None
            if img.ndim == 3 and img.shape[2] == 4:
                bgr = img[:, :, :3].astype(np.float32)
                alpha = img[:, :, 3]
                a = alpha[:, :, None].astype(np.float32) / 255.0
                comp = (bgr * a + _RGBA_BG_GRAY * (1.0 - a)).astype(np.uint8)
                gray = cv2.cvtColor(comp, cv2.COLOR_BGR2GRAY)
                alpha_mask = np.where(alpha > 128, 255, 0).astype(np.uint8)
            elif img.ndim == 3:
                gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            else:
                gray = img
            mask_file = (child / 'mask.png' if raw.stem == 'raw'
                         else child / f'mask_{raw.stem.removeprefix("raw_")}.png')
            if not mask_file.is_file():
                mask_file = child / 'mask.png'   # 变体无专属掩码 → 退主档掩码(形状仍须匹配)
            mask = alpha_mask
            if mask_file.is_file():
                m = cv2.imdecode(np.fromfile(str(mask_file), dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
                if m is not None and m.shape == gray.shape:
                    mask = m
            kp, desc = sift_detect(gray, mask)
            key = child.name if variant_idx == 0 else f'{child.name}#{variant_idx}'
            templates[key] = (gray, kp, desc)
            variant_idx += 1
    return templates


def _ratio_good(tdesc, sdesc, knn: float = 0.75) -> list:
    """ratio test 通过的 good 匹配(免 RANSAC;两阶段第一阶段)。"""
    matches = _MATCHER.knnMatch(tdesc, sdesc, k=2)
    good: list = []
    for t in matches:
        if len(t) < 2:
            continue
        m, n = t
        if m.distance < knn * n.distance:
            good.append(m)
    return good


def _ransac_homography(skp, tkp, good: list) -> tuple[int, MatLike | None, list[int]]:
    """good 匹配的 RANSAC:返 (内点数, homography,内点在 good 中的下标表,下标表供核内内点计数)。
    匹配不足 4 个时降级:内点数 = good 数、homography 为 None、下标表 = 全量下标。
    """
    if len(good) < 4:
        return len(good), None, list(range(len(good)))
    tp = np.float32([tkp[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
    sp = np.float32([skp[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
    h_mat, mask = cv2.findHomography(tp, sp, cv2.RANSAC, 5.0)
    if mask is None:
        return len(good), h_mat, list(range(len(good)))
    idxs = [i for i, v in enumerate(mask.ravel()) if v == 1]
    return len(idxs), h_mat, idxs


def _ransac_inliers(skp, tkp, good: list) -> int:
    """good 匹配的 RANSAC 内点数(mask None → good 数,同旧语义)。"""
    return _ransac_homography(skp, tkp, good)[0]


def ransac_locate_x(tkp, skp, good: list, tmpl_gray: MatLike, x_off: int = 0) -> float | None:
    """SIFT 单点定位:good 匹配的 homography 把模板中心投影到场景 → 场景 x 坐标;部分可见也能定位(homography 拟合整体变换,不依赖模板完整在画)。
    定位失败(匹配不足 / homography 奇异)→ None;``x_off`` = band 在全图中的 x 偏移(band 裁切定位用)。
    """
    if len(good) < 8:
        return None
    tp = np.float32([tkp[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
    sp = np.float32([skp[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
    h_mat, _ = cv2.findHomography(tp, sp, cv2.RANSAC, 5.0)
    if h_mat is None:
        return None
    th, tw = tmpl_gray.shape[:2]
    p = h_mat @ np.array([tw / 2.0, th / 2.0, 1.0])
    if abs(p[2]) < 1e-6:
        return None
    return float(p[0] / p[2]) + x_off


def identify_hypotheses(slot_img: MatLike, templates: AvatarTemplates,
                        min_good: int = 4,
                        core_range: tuple[float, float] | None = None,
                        ) -> list[tuple[str, int, float, int]]:
    """全库匹配假设列表 [(模板键, 内点, 投影模板中心 x, 核内内点)](无决策,全扫描;不设 min_inliers/歧义比、不做两阶段剪枝)。
    全扫描是调用方做位置裁决的前提:被剪枝者可能是「邻卡渗漏高内点」假设,剪掉就丢了它的几何证据。
    slot_img = 槽位裁片(RGB);core_range = 裁片坐标系 (x1, x2),核内内点 = 场景点 x 落在该区间的 RANSAC 内点数
    (渗漏/噪声假设中心可能蹭进核,但证据大多落核外——裁决计核内内点做双保险)。return 按内点降序;homography 奇异/模板退化者不进列表。
    """
    gray = cv2.cvtColor(slot_img, cv2.COLOR_RGB2GRAY)
    skp, sdesc = sift_detect(gray)
    if sdesc is None or len(skp) < 4:
        return []
    out: list[tuple[str, int, float, int]] = []
    for cid, (tg, tkp, tdesc) in templates.items():
        if tdesc is None or len(tkp) < 4:
            continue
        good = _ratio_good(tdesc, sdesc)
        if len(good) < min_good:
            continue
        inl, h_mat, inl_idxs = _ransac_homography(skp, tkp, good)
        if h_mat is None:
            continue
        # 退化 homography 守卫:RANSAC 可能把一片模板点映射到单个场景点,此时内点数与投影中心都是伪值;
        # 内点场景坐标去重后不足 _HYP_MIN_UNIQUE_INLIERS 个 → 无几何证据,丢弃。
        scene_pts = {(round(float(skp[good[i].trainIdx].pt[0])),
                      round(float(skp[good[i].trainIdx].pt[1])))
                     for i in inl_idxs}
        if len(scene_pts) < _HYP_MIN_UNIQUE_INLIERS:
            continue
        p = h_mat @ np.array([tg.shape[1] / 2.0, tg.shape[0] / 2.0, 1.0])
        if abs(p[2]) < 1e-6:
            continue
        if core_range is not None:
            inl_core = sum(1 for i in inl_idxs
                           if core_range[0] <= skp[good[i].trainIdx].pt[0] <= core_range[1])
        else:
            inl_core = inl
        out.append((cid, inl, float(p[0] / p[2]), inl_core))
    out.sort(key=lambda t: -t[1])
    return out


#: 假设退化守卫阈值:真假设内点散布整卡(几十个不同点),聚拢型伪假设仅 3 个唯一点,8 = 保守中值。
_HYP_MIN_UNIQUE_INLIERS: int = 8


def _inliers(skp, sdesc, tkp, tdesc, knn: float = 0.75) -> int:
    """SIFT + ratio test + RANSAC 内点数(越大越匹配;<4 good 直接返回)。
    identify_character 已不走此函数;保留作离线诊断参考。
    """
    if sdesc is None or tdesc is None or len(skp) < 4 or len(tkp) < 4:
        return 0
    good = _ratio_good(tdesc, sdesc, knn)
    return _ransac_inliers(skp, tkp, good)


#: 原尺寸认不出时,把裁片放大这么多倍再对全库比一遍。备战席小卡约 114×131,刃原尺寸只有 12~14 个内点,
#: 和第二名(约 9)分不开;放大 2 倍后 40 个,第二名 ≤ 8。
_UPSCALE_FACTOR: float = 2.0

#: 放大重比的最少内点。放大后内点数整体变大(真身约为原尺寸的 1~3 倍),不能沿用调用方的 min_inliers。
#: 实机帧:刃放大后 40;空槽、物品槽放大后 ≤ 7。取 30 居中。
_UPSCALE_MIN_INLIERS: int = 30

#: 裁片短边(像素)不到这个数才放大重比:放大是给分辨率不够的小裁片准备的,大裁片原尺寸就认得出。
#: 画面档里的小裁片(备战席、主角光环中央主角槽、溢出角色槽)短边 95~116;商店牌(短边 190)、
#: 开拓商店商品卡(220)是大裁片,原尺寸认不出的放大后也认不出。
_UPSCALE_MAX_SHORT_SIDE: int = 150


def _score_all(gray: MatLike, templates: AvatarTemplates,
               ambiguity_ratio: float) -> list[tuple[str, int]]:
    """灰度裁片对全库评分 → [(模板键, 分数)](identify_character 的单遍比对,不裁决);``ambiguity_ratio`` 只用于剪枝。
    通道口径:输入 ``gray`` 单通道灰度图,不产出图像。
    """
    skp, sdesc = sift_detect(gray)
    if sdesc is None or len(skp) < 4:
        return []
    # 两阶段惰性 RANSAC:阶段1 全模板 ratio-test good 数(免 RANSAC),阶段2 按 good 降序做 RANSAC,
    # 剪枝 g ≤ best/ambiguity_ratio(内点 ≤ good,被剪者不可能超 best 或在歧义时占第二,决策与全扫一致);
    # 剪枝槽记录的 g 只是上界,不参与决策;ratio≤1 时不剪(阈值退化会破等价,防御)。
    goods: list[tuple[str, list]] = []
    for cid, (_g, tkp, tdesc) in templates.items():
        if tdesc is None or len(tkp) < 4:
            goods.append((cid, []))
            continue
        goods.append((cid, _ratio_good(tdesc, sdesc)))
    goods.sort(key=lambda t: -len(t[1]))
    scores: list[tuple[str, int]] = []
    best: int = 0
    _prune_ok = ambiguity_ratio > 1.0
    for cid, good in goods:
        g = len(good)
        if g < 4:
            scores.append((cid, g))
            continue
        if _prune_ok and best > 0 and g <= best / ambiguity_ratio:
            scores.append((cid, g))   # upper bound;决策不可达(见上)
            continue
        inl = _ransac_inliers(skp, templates[cid][1], good)
        scores.append((cid, inl))
        if inl > best:
            best = inl
    return scores


def identify_character(
    slot_img: MatLike,
    templates: AvatarTemplates,
    min_inliers: int = 10,
    ambiguity_ratio: float = 1.5,
    return_key: bool = False,
    allow_upscale: bool | Callable[[], bool] = True,
) -> tuple[str | None, int]:
    """识别槽内角色。slot_img = 槽位裁图(RGB,sr_od 框架截图约定);templates = load_avatar_templates 结果(op 集成由 ctx.ih 预加载传入)。
    min_inliers = 最低内点数,低于判 unknown(配饰角色/非角色会落这);ambiguity_ratio = best 需 ≥ ratio × second 才算非歧义。
    return_key=True 命中返回原始模板键(可带 #k 变体后缀),False(默认)返回剥离后规范名——部署排靠它区分命中源(官方 art 在棋盘背景有假阳带,现场变体才可靠)。
    return (char_id or None, best_inliers);None = 未知/歧义/低于阈值。歧义 top2 恰为已知同型异色对时按 slot 色相仲裁(见 _hue_arbitrate)。
    原尺寸认不出、且裁片短边不到 ``_UPSCALE_MAX_SHORT_SIDE`` 像素时,把裁片放大 ``_UPSCALE_FACTOR`` 倍再对全库比一遍
    (第二遍最少内点 = ``_UPSCALE_MIN_INLIERS``);``allow_upscale`` = 原尺寸认不出时要不要放大重比:False = 只按原尺寸比
    (调用方已知这一格另有识别路径时用),传函数 = 走到这一步才问(判定本身有开销时用)。
    返回的内点数恒为原尺寸那一遍的分数——两遍的内点尺度不同,调用方拿分数做相邻去重时要同一把尺。
    """
    gray = cv2.cvtColor(slot_img, cv2.COLOR_RGB2GRAY)   # sr_od screen 是 RGB(screencapper BGRA2RGB;D-52 装备侧同类修,本处补)
    scores = _score_all(gray, templates, ambiguity_ratio)
    if not scores:
        return None, 0   # 原尺寸提不出特征点 = 空槽/纯色,放大后也不会有可认的内容
    result = _resolve_best(scores, slot_img, min_inliers, ambiguity_ratio, return_key)
    if result[0] is not None or min(slot_img.shape[:2]) >= _UPSCALE_MAX_SHORT_SIDE:
        return result
    if not (allow_upscale() if callable(allow_upscale) else allow_upscale):
        return result
    big = cv2.resize(slot_img, None, fx=_UPSCALE_FACTOR, fy=_UPSCALE_FACTOR, interpolation=cv2.INTER_CUBIC)
    scores = _score_all(cv2.cvtColor(big, cv2.COLOR_RGB2GRAY), templates, ambiguity_ratio)
    hit = _resolve_best(scores, slot_img, _UPSCALE_MIN_INLIERS, ambiguity_ratio, return_key)
    return (hit[0], result[1]) if hit[0] is not None else result


def _resolve_best(scores: list[tuple[str, int]], slot_img: MatLike,
                  min_inliers: int, ambiguity_ratio: float,
                  return_key: bool) -> tuple[str | None, int]:
    """分数表 → 决策(阈值/歧义比/色相仲裁),identify_character 的决策尾段。
    scores = [(模板键, 分数)],内部降序排序,调用方无需预排;slot_img = 裁片(RGB,色相仲裁用)。
    return (模板键 or None, best 分数);None = 未知/歧义/低于阈值。
    """
    scores.sort(key=lambda t: -t[1])
    if not scores:
        return None, 0
    best_id, best = scores[0]
    second_id, second = (scores[1] if len(scores) > 1 else ('', 0))
    if best < min_inliers:
        return None, best
    # 变体模板键(#k 后缀)剥离:同一角色的多 art 模板互不构成「歧义」——
    # 同 cid 变体在 top2 时取高者即最终答案(变体机制)。
    _base = best_id.split('#')[0]
    if second > 0 and best < ambiguity_ratio * second:
        if second_id.split('#')[0] != _base:
            # r75 色相仲裁:top2 是已知同型异色对 → 色相差定夺
            arb = _hue_arbitrate(slot_img, _base, second_id.split('#')[0])
            if arb is not None:
                return arb, best
            return None, best
    return (best_id if return_key else _base), best


#: 同型异色对(冷色成员,暖色成员)——歧义时按 slot 色相偏向哪边仲裁(r75 狸猫兄弟)
_RED_HUE_PAIRS: dict[frozenset[str], str] = {
    frozenset({'狸小虎', '狸小龙'}): '狸小虎',   # 值 = 冷色(蓝)成员名
}


def _hue_arbitrate(slot_img: MatLike, a: str, b: str) -> str | None:
    """歧义 top2 恰为已知色相对时,按 slot 色相(B−R 均值差)返回胜者;非已知对 → None。
    阈值 +10:实测蓝狸 B−R ≈ +26、红狸 ≈ −1~−3,两侧带间隔充分。
    """
    pair = _RED_HUE_PAIRS.get(frozenset({a, b}))
    if pair is None:
        return None
    diff = float(slot_img[:, :, 2].mean()) - float(slot_img[:, :, 0].mean())
    return pair if diff > 10.0 else (b if pair == a else a)


if __name__ == '__main__':
    """离线自测:对备战截图的填充槽(bench-1/2/5)识别,验证模块。"""
    import sys

    repo = get_project_root()  # src/sr_od/application/currency_war -> repo
    screen_path = sys.argv[1] if len(sys.argv) > 1 else str(
        repo / '.debug' / 'sr_od_mcp' / 'screenshot' / 'screenshot_20260802_121926_271794.png'
    )
    avatar_dir = repo / 'assets' / 'template' / 'cw_character_avatar'  # 官方立绘库(plaza big_icon 烘焙),与 deploy_bench 生产路径一致   # noqa: E501
    # 填充的备战槽(GT 坐标,峰高证实有角色)
    slots = {
        'bench-1': (382, 845, 495, 979),
        'bench-2': (507, 844, 620, 978),
        'bench-5': (882, 846, 995, 980),
    }
    from one_dragon.utils import cv2_utils

    screen = cv2_utils.read_image(screen_path)   # RGB(与生产截图同约定;cv2.imread 返 BGR 勿直用)
    templates = load_avatar_templates(avatar_dir)
    print(f'模板 {len(templates)} 个;截图 {screen_path}')
    for name, (x1, y1, x2, y2) in slots.items():
        cid, score = identify_character(screen[y1:y2, x1:x2], templates)
        print(f'  {name}: -> {cid} (inliers={score})')
