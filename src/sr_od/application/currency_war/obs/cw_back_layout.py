"""货币战争后排槽位布局(双通道对账:公式 + CV 实测)。
机制:等级只定上场人数 cap,不定格子数;后台格数 = 6 + (cap − level) + 召唤物占格,值域 {6..9},上限 9。
召唤物占格两个信号,有任一个就加 1:①角色信号 front_summon_extra 经 extra_slots 传入;②画面信号 cv_plus_one(看「数字格数 + 1」那一档最外侧两格在不在)。
布局档(6/7/8/9 槽)单一真相源 = screen_info;未建档新档位按 8 格超集运行(读全扩展带)。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from cv2.typing import MatLike

from one_dragon.base.geometry.rectangle import Rect
from sr_od.context.frame_source import frame_is_live, frame_is_readonly

if TYPE_CHECKING:
    import numpy as np

    from sr_od.application.currency_war.kernel.cw_game_state import Unit
    from sr_od.context.sr_context import SrContext

# : 槽数 → screen_info 布局前缀(6 槽基线「后排-N」,7/8/9 槽「后排N槽-N」)。
# : 各族几何 = 整排居中重排(排中心恒 960,pitch 142),四档各自居中、不共享列位;
# : 10/11 档是循环论证幻影,禁登记;9 格 = 后台物理上限。
_LAYOUT_PREFIX: dict[int, str] = {
    6: '后排',
    7: '后排7槽',
    8: '后排8槽',
    9: '后排9槽',
}

# : 基线后台格数(正常恒 前台 4 + 后台 6)
_BACK_SLOTS_BASE: int = 6

# : 公式裁决值域上界:cap 差域 {0..3} → 格数值域 {6..9};上限 9 = 宝钻/召唤物扩展下后台最多 9 格。
# : 与 ``cw_observation.DEPLOY_CAP_MAX_DIFF`` 语义不同:那边管「cap 读数信不信」,这边管「格数裁决值封到几」。
_CAP_DIFF_MAX: int = 3

#: 后排 y 带(所有布局共用;槽 rect 高约 600-739)
_BACK_Y1, _BACK_Y2 = 600, 739

# 冲突留证节流(每个来源 300 秒)与选档日志去重(值不变不重复打)
_CONFLICT_NOTE_THROTTLE_S: float = 300.0
_channel_conflict_ts: dict[str, float] = {}
_last_sel_log: tuple | None = None

# ===== 布局未知态与冻结 =====
# 公式弃权 ∧ CV 不可判 = 双弃权 → 不固定选任何档(diff=0 退 6 档是把「不知道」当「无扩展」)。
# 读写分级:单帧未知=跳过后排依赖操作;连续未知=读类退 6 档基线继续读、写类冻结止损(重读廉价,毒化传播贵)。

# : 连续未知帧冻结阈值(与防抖门同 N=3,刻意共用一个旋钮);任一已知帧清零复位。
UNKNOWN_FREEZE_FRAMES: int = 3

# : 连续未知帧计数(模块级:读/写两侧要看同一「连续」史;一次 resolve 判定全不可判计 1;
# : 测试/新局经 :func:`reset_layout_unknown_state` 复位)。
_unknown_streak: int = 0


def reset_layout_unknown_state() -> None:
    """复位连续未知帧计数(测试隔离/新局复位入口;生产=任一已知帧自动清零)。"""
    global _unknown_streak
    _unknown_streak = 0


# 复位入口注册到 kernel 槽(kernel.cw_vocab 槽式转发,新局 create_session 起点经它复位;
# import 期注册保证「先 create_session 后首读」顺序下槽已就位)。
try:
    from sr_od.application.currency_war.kernel import cw_vocab as _cws
    _cws._layout_unknown_reset = reset_layout_unknown_state
except Exception:   # noqa: BLE001  注册 best-effort(缺省关)
    _cws = None

# ===== CV 通道:槽位存在性签名(双通道件2) =====

# : 识别标志位:帧可用性检查——三档几何下探针窗都落在格带上,真备战帧必有槽签名;
# : 任一 std < 6 = overlay 遮挡/非备战态/非 1080p → 整体不可判返 None。
_CV_ANCHOR_XS: tuple[int, ...] = (606, 1031)
#: 裁切半宽(槽 rect 宽 142 的半径,同既有槽建模)
_CV_HALF: int = 71
# : 槽存在判据(右端 1458 与识别标志位通用):裁切灰度 std ≥ 本值。
# : 标定:背景 std ≤ 2.9、空槽暗框 ≥ 10.5,阈值 6.0 双向余量均 >1.7×。
_CV_SLOT_STD_MIN: float = 6.0
# : 左端探针(x=464,8 格档 1 号格中心,探针位不随档挪动)三值判据,窗 [393,535]:
# : 6 格窗全排外背景(std ≤2.9)/ 7 格只盖 1 号格左半片(26-44)/ 8 格盖满整格(有人 62.5-148、空槽暗框 38.8)。
# : 7 格左半片与 8 格空槽暗框在 [26,48] 撞车,std 单值分不开 → ≥48 判 8 格、≤12 判 6 格、[12,48] 不可判退公式。
def _cv_band_std(screen, x1: int, x2: int) -> float | None:
    """y 带内 [x1,x2] 窗灰度 std(探针原语;越界 → None)。"""
    import cv2
    import numpy as np
    h, w = screen.shape[:2]
    if x1 < 0 or x2 > w or h < _BACK_Y2:
        return None
    crop = screen[_BACK_Y1:_BACK_Y2, x1:x2]
    g = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    return float(np.asarray(g, dtype=np.float32).std())


def _cv_slot_std(screen, cx: int) -> float | None:
    """候选位裁切灰度 std(槽框/立绘 → 高;无格背景 → 近 0);越界 → None。"""
    return _cv_band_std(screen, cx - _CV_HALF, cx + _CV_HALF)


# : 探针三态(每探针测整窗 std + 左/右半窗 std):整窗 <6.0 = none 纯背景;[6.0,12.0) 擦线保守带不可判(None)退公式;
# : 整窗 ≥12 ∧ 半窗对称(max/min <2.5)= full 整格存在;≥12 ∧ 不对称(≥2.5)= slice 邻档端点格切片(7 格档端点格只与窗重叠 72px)。
# : 标定(6 真值帧):整窗 6/7/8 格 = 2.1-2.9/26.2-51.0/38.8-65.6;对称比 6/8 格 1.0-1.4/1.0-1.2、7 格 5.3-30.8。
_PROBE_FULL: str = 'full'
_PROBE_SLICE: str = 'slice'
_PROBE_NONE: str = 'none'
# : full/slice 半窗对称比分界(max/min):8 格实测上限 1.2 与 7 格实测下限 5.3 的对数中点 ≈2.5。
_PROBE_ASYMM_SPLIT: float = 2.5
#: 探针整窗擦线保守带上界(整窗 ∈ [6.0,12.0) → 不可判退公式)。
_PROBE_AMBIG_WHOLE_MAX: float = 12.0


def _probe_state(screen, cx: int) -> str | None:
    """端点探针三态判定(占用态门;任一段 std 不可读 → None 不可判)。

    判定序 = none(整窗 <6)→ 擦线不可判(整窗 <12,保守 None)→
    按半窗不对称比分 full/slice(标定分布见常量块注释)。"""
    w1, w2 = cx - _CV_HALF, cx + _CV_HALF
    whole = _cv_band_std(screen, w1, w2)
    left = _cv_band_std(screen, w1, cx)
    right = _cv_band_std(screen, cx, w2)
    if None in (whole, left, right):
        return None
    if whole < _CV_SLOT_STD_MIN:
        return _PROBE_NONE
    if whole < _PROBE_AMBIG_WHOLE_MAX:
        return None   # 擦线保守带:背景纹理/弱信号不猜,退公式(保留证据在调用方)
    lo, hi = min(left, right), max(left, right)
    if lo <= 0.5:   # 0.5=纯平半窗(std 近零)与「有内容」的分界,哨兵帧实测纯平半窗 std≤0.3
        return _PROBE_SLICE   # 单半窗有内容、另半窗纯平 = 极端切片
    return (_PROBE_FULL if hi / lo < _PROBE_ASYMM_SPLIT
            else _PROBE_SLICE)


# : 外缘探针(x=357/1564,窗 ±71)= 9 格档独有几何签名:6/7 格双窗全排外(none)、8 格各有一半窗纯平(slice)、9 格含端格带(full)。
# : 致命假阳 = 开商店族(备战画面带右侧面板)外缘同样双 full 且识别标志门拦不住 → 判 9 = 外缘双 full ∧ 内缘(464/1458)任一 full,复核不过弃权 None 退公式。
# : 边界:左 1 空置实拍整窗 std 12.2 贴擦线带上沿、full 余量极薄;右 9 空置无实拍样本(按对称结构外推 full 不变);8 格误判 9 由几何排除。
_CV_OUTER_XS: tuple[int, ...] = (357, 1564)


def cv_back_slots(screen) -> int | None:
    """CV 通道:实测当前帧后台格数 → 6/7/8/9 | None(不可判,调用方退公式通道)。
    方法:识别标志位门(606/1031)→ 外缘探针(357/1564)→ 内缘探针(464/1458),各探针判 full/slice/none 三态:外缘双 full 须内缘任一 full 复核才判 9(复核不过 → None 弃权);内缘双 full → 8、双 slice → 7、双 none → 6;其余组合保守不可判退公式。
    判定序 9 先于 8:9 格满占用帧内缘 (full,full) 与 8 格同签名,不先查外缘会把 9 读成 8。纯读 best-effort,异常 → None 不抛。
    """
    try:
        anchors = [_cv_slot_std(screen, x) for x in _CV_ANCHOR_XS]
        if any(a is None or a < _CV_SLOT_STD_MIN for a in anchors):
            return None
        inner = (_probe_state(screen, 464), _probe_state(screen, 1458))
        outer = tuple(_probe_state(screen, x) for x in _CV_OUTER_XS)
        if outer == (_PROBE_FULL, _PROBE_FULL):
            # 9 格复核门:内缘任一 full = 真板面结构,否则为开商店族假阳(标定见 _CV_OUTER_XS 注)。
            if _PROBE_FULL in inner:
                return 9
            return None   # 外缘假阳(开商店族形态):弃权退公式
        if inner == (_PROBE_FULL, _PROBE_FULL):
            return 8
        if inner == (_PROBE_SLICE, _PROBE_SLICE):
            return 7
        if inner == (_PROBE_NONE, _PROBE_NONE):
            return 6
        return None   # 混合形态:未标定,保守不可判(退公式,保留证据在调用方)
    except Exception:   # noqa: BLE001  CV best-effort,失败退公式
        return None


# ===== 画面信号:「数字格数 + 1」那一格在不在(「多一格」的两个信号之一) =====

#: 单格位三态(画面信号的原子判定)。
_SLOT_CARD: str = 'card'
_SLOT_PEDESTAL: str = 'pedestal'
_SLOT_BLANK: str = 'blank'

#: 后排竖带 y∈[604,736):盖住卡片中段到台座底框,避开格子上方的标记和卡片下方的
#: 装备图标。特征的行范围 [6,126) 从竖带起点算(= 画面 y 610..729)。
_PLUS_ONE_Y1: int = 604
_PLUS_ONE_Y2: int = 736
_PLUS_ONE_ROW1: int = 6
_PLUS_ONE_ROW2: int = 126
#: 两半纹理窗 = 格心 ±[6,45),边线窗 = 格心 ∓[50,79)(左 [cx−78,cx−50)、右 [cx+51,cx+79)):
#: 按格宽 142(半宽 71)取 0.08~0.63 倍、0.70~1.10 倍。纹理窗只看格心两侧,邻格的卡压
#: 过来时只有一半重。
_PLUS_ONE_HALF_INNER: int = 6
_PLUS_ONE_HALF_OUTER: int = 45
_PLUS_ONE_EDGE_INNER: int = 50
_PLUS_ONE_EDGE_OUTER: int = 78
# : 认卡:两半纹理取小 ≥ 本值。标定(测试仓 screens/货币战争-备战/ 画面):有卡最弱 68.1、没格最强 30.5,阈值 48 两侧余量 1.4 / 1.6 倍。
_PLUS_ONE_CARD_HALF_MIN: float = 48.0
# : 认台座:两侧边线取小 ≥ 本值。标定:空台座最弱 26.7、没格最强 5.9(旧版本锁定态画面背景更亮更蓝,升到 8),阈值 17 两侧余量 1.6 / 2.1 倍。
# : 台座偏暗,整窗 std 探针(``_probe_state``)在排尾空台座上落进擦线带判不了,边框才是台座稳定的签名。
_PLUS_ONE_EDGE_MIN: float = 17.0
#: 居中重排族的排中心与半格距:上下文没有画面档时用它算格心。和画面档相差不超过
#: 1 像素(8 格档画面档是 464/1458、这里是 463/1457),特征的取值窗有 28~39 列宽,
#: 不改变判定。
_PLUS_ONE_ROW_CENTRE_X: int = 960
_PLUS_ONE_HALF_PITCH: int = 71

#: 「多一格」两个信号不一致的留证判词(每类按 ``_CONFLICT_NOTE_THROTTLE_S`` 节流)。
_PLUS_ONE_MISMATCH_VERDICT: dict[str, str] = {
    'front_without_slot': '前排召唤者在场、画面未见多出的那一格;按角色信号加 1——'
                          '核对前排是否认错人、排尾是否被挡',
    'split': '多出的那一格两端判断不一致;画面信号弃权,由角色信号决定',
}


def _slot_features(mag: np.ndarray, col: np.ndarray, cx: int) -> tuple[float, float]:
    """一个格心的两个特征:``(两半纹理取小, 两侧边线取小)``。

    ``mag`` = 后排竖带的梯度幅值(二维),``col`` = 它按行平均(每列一个数)。
    """
    r1, r2 = _PLUS_ONE_ROW1, _PLUS_ONE_ROW2
    half = min(float(mag[r1:r2, cx - _PLUS_ONE_HALF_OUTER:cx - _PLUS_ONE_HALF_INNER].mean()),
               float(mag[r1:r2, cx + _PLUS_ONE_HALF_INNER:cx + _PLUS_ONE_HALF_OUTER].mean()))
    edge = min(float(col[cx - _PLUS_ONE_EDGE_OUTER:cx - _PLUS_ONE_EDGE_INNER].max()),
               float(col[cx + _PLUS_ONE_EDGE_INNER + 1:cx + _PLUS_ONE_EDGE_OUTER + 1].max()))
    return half, edge


def slot_presence(half: float, edge: float) -> str:
    """单格位三态:两半纹理都重 → 卡;否则两侧边线明显 → 台座;否则无格。"""
    if half >= _PLUS_ONE_CARD_HALF_MIN:
        return _SLOT_CARD
    if edge >= _PLUS_ONE_EDGE_MIN:
        return _SLOT_PEDESTAL
    return _SLOT_BLANK


def _slot_states(screen: MatLike, xs: tuple[int, int]) -> tuple[str, str] | None:
    """两个格心各自的单格位判定 ``(左, 右)``;算不了 → None。

    在灰度图后排竖带上算 3×3 Sobel 梯度幅值。纯读 best-effort:画面不是图像、尺寸
    不对、下标越界一律 None,不抛。输入 ``screen`` 须是 RGB。
    """
    try:
        import cv2
        import numpy as np
        h, w = screen.shape[:2]
        if h < _PLUS_ONE_Y2 or w <= xs[1] + _PLUS_ONE_EDGE_OUTER:   # 竖带被截短、边线窗出界
            return None
        gray = cv2.cvtColor(screen[_PLUS_ONE_Y1:_PLUS_ONE_Y2], cv2.COLOR_RGB2GRAY)
        gray = gray.astype(np.float32)
        gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
        mag = np.sqrt(gx * gx + gy * gy)
        col = mag.mean(axis=0)
        return (slot_presence(*_slot_features(mag, col, xs[0])),
                slot_presence(*_slot_features(mag, col, xs[1])))
    except Exception:   # noqa: BLE001  纯读 best-effort,算不了就弃权
        return None


def _plus_one_of_states(states: tuple[str, str] | None) -> bool | None:
    """两侧判定 → 画面信号:都有格 True、都无格 False、一侧有格一侧没有或算不了 None。"""
    if states is None:
        return None
    blanks = states.count(_SLOT_BLANK)
    if blanks == 0:
        return True
    if blanks == 2:
        return False
    return None   # 一侧有格一侧没有:拖拽中的卡停在排尾外一格时正是这个形态,不猜


def cv_plus_one(screen: MatLike, xs: tuple[int, int]) -> bool | None:
    """画面信号:某一档最外侧两个格位在不在 → True / False / None。

    True = 两端都有格子(卡或空台座);False = 两端都是背景;None = 一侧有格一侧没有,
    或画面算不了。:func:`resolve_back_slots` 用它看「数字格数 + 1」那一档——召唤者
    站前排还是后排,都能看到多出来的那一格。约 2 毫秒。
    """
    return _plus_one_of_states(_slot_states(screen, xs))


def _plus_one_centres(ctx: SrContext, n: int) -> tuple[int, int] | None:
    """第 n 格档第 1 格、第 n 格的格心 x(左、右);n 不在已建档的档里 → None。
    坐标取画面档(后排N槽-1、后排N槽-N 的矩形中心);读不到(画面档缺区域,或上下文没有画面档加载器)退 _PLUS_ONE_ROW_CENTRE_X 注里的居中公式。
    """
    prefix = _LAYOUT_PREFIX.get(n)
    if prefix is None:
        return None
    try:
        rects = back_row_slot_rects_ctx(ctx, prefix)
    except Exception:   # noqa: BLE001  没有画面档加载器:退静态几何
        rects = []
    if len(rects) == n:
        return rects[0][1].center.x, rects[-1][1].center.x
    d = _PLUS_ONE_HALF_PITCH * (n - 1)
    return _PLUS_ONE_ROW_CENTRE_X - d, _PLUS_ONE_ROW_CENTRE_X + d


def _note_plus_one_mismatch(kind: str, screen: MatLike | None, front_extra: int,
                            pic: bool | None, base: int) -> None:
    """「多一格」两个信号不一致时留证据(每类 300 秒节流;best-effort 不抛)。

    前排没认出召唤者而画面看到多出一格时不调本函数:召唤者站后排时这就是常态,落在
    返回值的 ``pic_extra`` 和选档日志里。
    """
    import time as _time
    try:
        now = _time.monotonic()
        key = f'plus_one:{kind}'
        if now - _channel_conflict_ts.get(key, -1e9) < _CONFLICT_NOTE_THROTTLE_S:
            return
        _channel_conflict_ts[key] = now
        from sr_od.application.currency_war.kernel.cw_observe import obs_conflict
        obs_conflict('back_layout_plus_one', front_extra, pic, screen,
                     verdict=f'(数字格数 {base}){_PLUS_ONE_MISMATCH_VERDICT[kind]}',
                     source='resolve_back_slots', base=base)
    except Exception:   # noqa: BLE001
        pass


def _layout_prefixes() -> dict[int, str]:
    """screen_info 里实际存在哪些布局档(静态表;screen_info 变更走 CRUD 后同步登记)。"""
    return dict(_LAYOUT_PREFIX)


def back_slots_from_cap_diff(diff: int) -> int:
    """口述公式:后台格数 = 6 + (cap − level),纯函数;值域 {6..9},上限 9。
    diff < 0 按 0;diff > 3 按 3 封顶(= 9 格上限);diff==1 → 7 格、diff≥3 → 9 格均为已建档档直读。
    未建档新档(>9)不由本函数出:调用侧 resolve_back_slots 对未建档运行值退 8 格超集。
    """
    d = 0 if diff < 0 else min(diff, _CAP_DIFF_MAX)
    return _BACK_SLOTS_BASE + d


def note_channel_conflict(screen, formula_n: int, cv_n: int,
                          cap, level, source: str) -> None:
    """双通道不一致保留证据(节流 300 秒/源)。
    采 CV 值运行 + 留证两值(公式依赖的 cap/level OCR 读数可能错;CV 是画面真值)。best-effort 不抛。
    """
    import time as _time
    try:
        now = _time.monotonic()
        if now - _channel_conflict_ts.get(source, -1e9) < _CONFLICT_NOTE_THROTTLE_S:
            return
        _channel_conflict_ts[source] = now
        from sr_od.application.currency_war.kernel.cw_observe import obs_conflict
        obs_conflict(
            'back_layout_channel_conflict', formula_n, cv_n, screen,
            verdict=('采 CV 实测值(画面事实>推导,双通道对账);'
                     '公式值依赖的 cap/level OCR 读数疑有误——核对截图'
                     '「区域-部署数」X/Y 与等级,确认哪侧读错则修对应 reader;'
                     'CV 侧判据=槽位 std 签名,若画面被特效/overlay 污染也可能'
                     ' CV 错,复现 ≥3 次再排期'),
            source=source, cap=cap, level=level)
    except Exception:   # noqa: BLE001
        pass


def select_back_layout(ctx, screen, level: int | None = None,
                       cap: int | None = None,
                       level_trusted: bool | None = None,
                       extra_slots: int = 0) -> tuple[int | None, str]:
    """布局选档的窄口(只要格数和前缀)→ (槽数, 布局前缀);委托 resolve_back_slots,入参原样透传。
    主仓库没有调用方(备战识别入口要整份选档结果,直调 resolve_back_slots),留给只要格数和前缀的外部脚本。
    布局未知态(双弃权帧)→ (None, ''):消费方按读写分级跳过后排依赖操作(单帧)/冻结止损(连续),禁把空串前缀静默当 6 档基线用。
    """
    r = resolve_back_slots(ctx, screen, level=level, cap=cap,
                           level_trusted=level_trusted, extra_slots=extra_slots)
    return r['n'], r['prefix']


# : 「多一格」的角色信号名单:前排认出这些角色,后排就多算他们召唤的单位所占的格数(占后排格、不占团队规模数字)。
# : 另一个信号是画面信号(:func:`cv_plus_one`),两个有任一个就加;召唤者站后排时只有画面信号看得到。
# : 新增靠效果原文(羁绊/角色赋能写明「在后台区域召唤」)加实机确认,不靠推断。
_FRONT_SUMMON_EXTRA: dict[str, int] = {
    '丹恒·饮月': 1,
    # 双龙吟羁绊效果原文(丹恒·饮月在后台召唤腾荒);不占团队规模数字为实机确认
}


def front_summon_extra(front_hits: list[tuple[int, Unit]] | None) -> int:
    """前排命中对 → 「多一格」的角色信号(每个在名单上的角色各算各的,累加)。

    只看前排:调用方传的是前排命中对。名单见 :data:`_FRONT_SUMMON_EXTRA`;
    空列表、None、名单外的角色都是 0。召唤者站后排的情况由画面信号
    :func:`cv_plus_one` 补上。
    """
    return sum(_FRONT_SUMMON_EXTRA.get(u.char_id, 0) for _s, u in (front_hits or []))


def _cv_confirm_readings(ctx, screen, first_cv: int, formula_n: int) -> list[int | None]:
    """防抖重读:CV 读数产生「新格数」(≠公式值 且 ∉ 已建档档)时,隔 ~1s 重读 2 次,三次一致才按 CV 值行动;任一不一致 = 瞬态,退公式值。
    返回三次读数序列 [first, r2, r3](None = 该次不可读,视为不一致)。重读帧由 ctx 现截(测试 monkeypatch ctx.screenshot;不可截 = None,按不一致处理)。
    当前帧非实时帧(frame_is_live() 为假的历史图)返回 [first, None, None],与「重读不可得」同形且不睡那两段 1 秒(历史图没有「稍后再读」)。
    """
    readings = [first_cv]
    if not frame_is_live():
        return [first_cv, None, None]
    try:
        import time as _time
        for _ in range(2):
            _time.sleep(1.0)
            _scr = None
            try:
                if ctx is not None and hasattr(ctx, 'screenshot'):
                    _scr = ctx.screenshot()
            except Exception:   # noqa: BLE001  重截失败按不可读
                _scr = None
            readings.append(cv_back_slots(_scr) if _scr is not None else None)
    except Exception:   # noqa: BLE001  防抖 best-effort,失败退公式
        pass
    return readings


def _expected_back_population(ctx: SrContext, screen: MatLike,
                              paddle_x: int) -> int | None:
    """后排应有人数 = paddle X(前后排总数,游戏计数器真值)− 前排占用(槽中心 CV 现读);任一环读不到 → None(调用方不仲裁)。
    已知偏置:前排占用与候选档的中心占用同源(都是 CV 推断),系统性 CV 偏差会同向偏置仲裁(好在仲裁只在冲突帧触发、单帧不落盘);「占用 2」主角光环持有者上场时 paddle X = 单位数+1,期望后排偏置 +1。
    超限态本身由 flow 层出战守卫(read_paddle_pair_confirmed)独立把守,本式不改。"""
    try:
        from sr_od.application.currency_war.obs.currency_war_cv import (
            slot_occupied,
        )
        from sr_od.application.currency_war.obs.cw_identity_obs import _ctx_slots
        front = 0
        for _i, r in _ctx_slots(ctx, '前排', 4):
            if slot_occupied(screen, (r.x1 + r.x2) // 2, (r.y1 + r.y2) // 2):
                front += 1
        return paddle_x - front
    except Exception:   # noqa: BLE001  读失败 = 不仲裁(保旧规,声明边界)
        return None


def _occupancy_consistency_arbitrate(ctx: SrContext, screen: MatLike,
                                     candidates: list[int],
                                     expected_back: int | None) -> int | None:
    """占用一致性仲裁(纯读):逐候选档读槽中心占用数,|占用 − 期望后排| 最小且唯一者胜;并列/期望 None/档坐标缺档 → None(不仲裁)。
    标定:真板 7 格 6 人帧,7 档中心占用 6(=期望,差 0)、8 档差 2;与 7 档并列的 6 档场景由候选集限于公式∩CV 两档规避。"""
    if expected_back is None or expected_back < 0:
        return None
    from sr_od.application.currency_war.obs.currency_war_cv import slot_occupied
    scores: dict[int, int] = {}
    for n in dict.fromkeys(candidates):   # 去重保序
        prefix = _LAYOUT_PREFIX.get(n)
        if prefix is None:
            continue
        slots = back_row_slot_rects_ctx(ctx, prefix)
        if len(slots) != n:
            continue   # 档坐标缺档/不完整 → 该候选不可判
        occ = sum(1 for _i, r in slots
                  if slot_occupied(screen, (r.x1 + r.x2) // 2,
                                   (r.y1 + r.y2) // 2))
        scores[n] = abs(occ - expected_back)
    if not scores:
        return None
    best = min(scores.values())
    winners = [n for n, s in scores.items() if s == best]
    return winners[0] if len(winners) == 1 else None


def _observe_back_layout_to_container(ctx, n: int | None,
                                      n_raw: int | None) -> None:
    """三信号裁决值落 GameState.back_layout 状态容器(决策视图 back_max 供数)。
    不写的情形:n/n_raw 为 None(裁决未知帧,宁缺勿造)、无 session(离线/测试桩)、非实时帧(frame_is_live() 为假的历史图,旧图档位不属于正在跑的局)、只读识别段(frame_is_readonly() 为真,写状态归画面观察器段)。
    superset 标记:n_raw 未建档(运行值 = 8 格超集)时 evidence 补 superset,防超集近似被当精确值消费。
    best-effort:状态容器写失败不反噬选档主链。
    """
    if n is None or n_raw is None:
        return
    if not frame_is_live() or frame_is_readonly():
        return
    try:
        match = getattr(ctx, 'cw_match', None)
        session = getattr(match, 'session', None) if match is not None \
            else None
        if session is None:
            return
        from sr_od.application.currency_war.kernel.cw_game_state import (
            ChannelSig,
            game_state_of,
        )
        superset = n_raw is not None and n_raw not in _LAYOUT_PREFIX
        gs = game_state_of(session)
        gs.observe(gs.back_layout, int(n),
                   evidence='superset' if superset else None,
                   sig=ChannelSig(family='obs', actor='cw_back_layout',
                                  mode='read'))
    except Exception:   # noqa: BLE001  状态容器接入 best-effort,不阻塞选档
        pass


def resolve_back_slots(ctx: SrContext, screen: MatLike | None,
                       level: int | None = None,
                       cap: int | None = None,
                       level_trusted: bool | None = None,
                       extra_slots: int = 0) -> dict:
    """双通道对账全量解析(选档与钩子共用的判定源)→ dict:
    - formula_raw/formula_n:公式裁决值(值域 {6..9};公式弃权帧 = None);
    - cv_n:CV 实测格数(None = 不可判,语义 = 退公式);
    - cv_readings:防抖重读序列(仅 CV 读出新格数时非 None);
    - n_raw:对账后原始格数(不一致采 CV;未建档值保留原值供钩子判档;未知态帧 = None);
    - n/prefix:运行值(未建档档 → 8 格超集;未知态帧 → None/'');
    - cap/level/diff:读数快照;diff = cap − 等级,不带召唤物占格;
    - extra_slots:调用方传入的角色信号原值;pic_extra:画面信号 True/False/None(None 成因多样,返回值不区分,分辨靠选档日志和留证行);
    - unknown/frozen/unknown_streak:布局未知态三键——unknown = 本帧双弃权;frozen = 连续未知达 UNKNOWN_FREEZE_FRAMES(写类冻结止损);unknown_streak = 连续计数(任一已知帧清零)。
    level_trusted 三态:False = level 未过可信门 → 公式通道弃权(CV 也不可判 → 双弃权进未知态);None = 调用方未声明 → 维持 diff=0 退 6 档基线;True = observed,参与仲裁。
    :param extra_slots: 角色信号,调用方认完前排用 front_summon_extra 算出:召唤物占后排格、不进团队规模数字,公式只看上限和等级会少算一格;与画面信号 cv_plus_one 有任一个就加 1,加在封顶之后、再封顶 9;默认 0。上限/等级读不出、公式弃权、数字格数已是 9 这三种情况不看画面。
    对账:一致 → 公式值;CV 不符 → 采 CV 值(画面事实>推导)+ note_channel_conflict 留证两值;CV None → 公式值兜底。
    防抖:CV 读出未建档新格数(≠公式 且 ∉ 已建档档)单帧不行动——重读 2 次三次一致才采 CV 值;任一不一致 = 瞬态,退公式值 + 留证。
    """
    global _unknown_streak
    pic_extra: bool | None = None
    pic_states: tuple[str, str] | None = None
    try:
        if level is None or level <= 0:
            from sr_od.application.currency_war.obs.cw_identity_obs import (
                _session_level,
            )
            level = _session_level(ctx)
        if cap is None:
            # cap 瞬态误读(过渡帧旧值残影)会直接改 diff → 公式通道选错档,走域防抖读:
            # 域外重读一帧仍域外 → None → diff 按 0 退 6 格基线(失败安全侧);level 未知时域不可判,退直读。
            from sr_od.application.currency_war.obs.cw_observation import (
                read_deploy_cap_debounced,
            )
            cap = read_deploy_cap_debounced(ctx, screen, level)
    except Exception:   # noqa: BLE001  读源失败 → 退基线(失败安全侧)
        cap, level = None, None
    if level_trusted is False:
        # 公式输入净化:derived/启发式 level 不作裁决依据 → 公式弃权(不是退 6 档——diff=0 退 6 把「不知道」当「无扩展」)。
        diff = None
        formula_raw = None
        formula_n = None
    else:
        # 上限和等级缺一个就不看画面:差值按 0 兜底那条路径(「数字读不出时默认 6 格」)
        # 不在这里改,画面信号只管数字读得出的帧。
        numbers_ok = cap is not None and bool(level)
        diff = (cap - level) if numbers_ok else 0
        base = back_slots_from_cap_diff(diff)
        if screen is not None and numbers_ok and base < _BACK_SLOTS_BASE + _CAP_DIFF_MAX:
            xs = _plus_one_centres(ctx, base + 1)
            if xs is not None:
                pic_states = _slot_states(screen, xs)
                pic_extra = _plus_one_of_states(pic_states)
        # 裁决真值:纯公式封顶 9 以后再加「多一格」(两个信号取或)、再封顶 9
        # (值域仍 6..9;9 = 已建档档)。加在封顶之后:召唤物占格和「上限比等级多几」
        # 是两回事,不并进 diff。
        formula_raw = min(base + max(extra_slots, 1 if pic_extra is True else 0),
                          _BACK_SLOTS_BASE + _CAP_DIFF_MAX)
        formula_n = formula_raw    # 残余分离面 = 未来新档 >9:未建档 → 8 格超集
        if extra_slots > 0 and pic_extra is False:
            _note_plus_one_mismatch('front_without_slot', screen, extra_slots, pic_extra, base)
        elif pic_extra is None and pic_states is not None:
            _note_plus_one_mismatch('split', screen, extra_slots, pic_extra, base)
    cv_n = cv_back_slots(screen) if screen is not None else None
    cv_readings: list[int | None] | None = None
    _arb_n: int | None = None   # 冲突最终裁决档(None=无冲突/保 CV 旧规)
    if formula_n is None and cv_n is None:
        # 布局未知态:双弃权 → 不固定选任何档。连续计数按「一次判定全不可判计 1」,每帧 JSONL 保留证据不节流。
        _unknown_streak += 1
        _frozen = _unknown_streak >= UNKNOWN_FREEZE_FRAMES
        from one_dragon.utils.log_utils import log
        log.info('[cw][layout] 布局未知态:公式弃权(level_trusted=False)+ CV '
                 '不可判 → n=None(连续 %d/%d%s)',
                 _unknown_streak, UNKNOWN_FREEZE_FRAMES,
                 ',写类冻结' if _frozen else '')
        try:
            from sr_od.application.currency_war.kernel.cw_observe import (
                obs_conflict,
            )
            obs_conflict(
                'back_layout_unknown', None, f'streak={_unknown_streak}',
                screen,
                verdict=('布局未知态留证(双弃权,不固定选档;读写分级见'
                         ' 15 号稿 §3.2④)'),
                source='resolve_back_slots', cap=cap, level=level,
                frozen=_frozen)
        except Exception:   # noqa: BLE001
            pass
        return {'formula_raw': None, 'formula_n': None, 'cv_n': None,
                'cv_readings': None, 'arb_n': None, 'n_raw': None,
                'n': None, 'prefix': '', 'cap': cap, 'level': level,
                'diff': None, 'extra_slots': extra_slots, 'pic_extra': None,
                'unknown': True, 'frozen': _frozen,
                'unknown_streak': _unknown_streak}
    _unknown_streak = 0   # 已知帧清零复位(B3;= 干净裁决解冻)
    if formula_n is None:
        # 公式弃权 ∧ CV 单源可用:采 CV 实测(占用态门三态探针已给结构判据)。
        # 未建档读数同过三读防抖门(防单源幻影高档当帧生效);未确认 → CV 弃权进未知态。
        if cv_n not in _LAYOUT_PREFIX:
            cv_readings = _cv_confirm_readings(ctx, screen, cv_n, formula_n)
            if not (len(cv_readings) == 3
                    and all(r == cv_n for r in cv_readings)):
                cv_n = None   # 防抖未过 → CV 弃权(与公式双弃权 → 未知态)
        n_raw = cv_n
        n = n_raw if n_raw in _LAYOUT_PREFIX else 8   # 未建档 → 8 格超集
        from one_dragon.utils.log_utils import log
        log.info('[cw][layout] 公式弃权(level_trusted=False)→ CV 单源 %s 格',
                 cv_n)
    elif cv_n is not None and cv_n != formula_n:
        # 对账不一致:CV 实测优先(画面事实>推导)+ 保留证据两值
        note_channel_conflict(screen, formula_n, cv_n, cap, level,
                              'select_back_layout')
        if cv_n not in _LAYOUT_PREFIX:
            # 防抖:新格数读数(会触发 7 格采集/停机)单帧不行动——
            # 重读 2 次三次一致才采;任一不一致 = 瞬态自愈退公式 + 保留证据序列
            cv_readings = _cv_confirm_readings(ctx, screen, cv_n, formula_n)
            if not (len(cv_readings) == 3
                    and all(r == cv_n for r in cv_readings)):
                from one_dragon.utils.log_utils import log
                log.info('[cw][layout] CV 新格数 %s 防抖未过(重读序列 %s;'
                         '疑特效/粒子瞬态,W209h)→ 退公式值 %s',
                         cv_n, cv_readings, formula_n)
                try:
                    from sr_od.application.currency_war.kernel.cw_observe import (
                        obs_conflict,
                    )
                    obs_conflict(
                        'back_layout_cv_transient', cv_n, formula_n, screen,
                        verdict=('瞬态自愈-退公式值(W209h 防抖重读;'
                                 '重读序列见 ctx.cv_readings;阈值不动'
                                 '(6.0 标定有据),单帧擦线读数不行动)'),
                        source='select_back_layout', cap=cap, level=level)
                except Exception:   # noqa: BLE001
                    pass
                cv_n = None   # 退公式(下游 n_raw = 公式真值)
        # 占用一致性仲裁(三信号之信号③):期望后排 = paddle X(游戏计数器)− 前排占用;
        # 逐候选档读槽中心占用,|占用 − 期望| 最小者胜;并列/任一读数不可得 → 不仲裁走信号②退化梯。
        # 边界:cv_n 未建档时不仲裁——只能在两个已建档档之间选,静默收敛会跳过保留证据采集钩子。
        if cv_n is not None and cv_n != formula_n and cv_n in _LAYOUT_PREFIX:
            try:
                from sr_od.application.currency_war.obs.cw_observation import (
                    read_deployed_count,
                )
                _paddle_x = read_deployed_count(ctx, screen)
                if _paddle_x is not None:
                    _expected = _expected_back_population(ctx, screen, _paddle_x)
                    _arb_n = _occupancy_consistency_arbitrate(
                        ctx, screen, [formula_n, cv_n], _expected)
            except Exception:   # noqa: BLE001  仲裁 best-effort,失败保旧规
                _arb_n = None
            if _arb_n is not None and _arb_n != cv_n:
                from one_dragon.utils.log_utils import log
                log.info('[cw][layout] 通道冲突占用一致性仲裁: %d 格胜出'
                         '(公式 %s/cv %s;期望后排 %s 人)——CV 端点占用高估'
                         '嫌疑,采仲裁值', _arb_n, formula_n, cv_n, _expected)
            elif _arb_n is None:
                # 信号②退化梯(paddle 不可得):cv>formula = 两端整格结构证据(full,full)采 CV;
                # cv<formula = 下界读数(端点切片/失明非「无格」证据),不否决公式,采公式。
                if cv_n > formula_n:
                    from one_dragon.utils.log_utils import log
                    log.info('[cw][layout] 通道冲突(paddle 不可得):CV %s > '
                             '公式 %s,整格结构证据 → 采 CV', cv_n, formula_n)
                else:
                    from one_dragon.utils.log_utils import log
                    log.info('[cw][layout] 通道冲突(paddle 不可得):CV %s < '
                             '公式 %s,CV 为下界读数不否决公式 → 采公式',
                             cv_n, formula_n)
                    _arb_n = formula_n
        n_raw = (_arb_n if _arb_n is not None
                 else (cv_n if cv_n is not None else formula_raw))
    else:
        n_raw = formula_raw
    n = n_raw if n_raw in _LAYOUT_PREFIX else 8   # 未建档新档位 → 8 格超集(模块 docstring 条4)
    # 裁决值随写 GameState.back_layout:决策视图 back_max 供数自此取动态真值;值/superset 标记与跳过条件见 callee docstring。
    _observe_back_layout_to_container(ctx, n, n_raw)
    p = _layout_prefixes().get(n, _LAYOUT_PREFIX[_BACK_SLOTS_BASE])
    try:
        global _last_sel_log
        _key = (n, formula_n, cv_n, cap, level, extra_slots, pic_extra)
        if _key != _last_sel_log:
            _last_sel_log = _key
            from one_dragon.utils.log_utils import log
            log.info('[cw][layout] 后排选档: %d 格(公式 %s/cv %s;'
                     'cap=%s lv=%s diff=%s 召唤物占格=%s 画面多格=%s;双通道对账 )',
                     n, formula_n, cv_n, cap, level, diff, extra_slots, pic_extra)
    except Exception:   # noqa: BLE001
        pass
    return {'formula_raw': formula_raw, 'formula_n': formula_n, 'cv_n': cv_n,
            'cv_readings': cv_readings, 'arb_n': _arb_n,
            'n_raw': n_raw, 'n': n, 'prefix': p, 'cap': cap, 'level': level,
            'diff': diff, 'extra_slots': extra_slots, 'pic_extra': pic_extra,
            'unknown': False, 'frozen': False,
            'unknown_streak': 0}


def back_row_slot_rects_ctx(ctx, prefix: str) -> list[tuple[int, Rect]]:
    """按布局前缀从 screen_info 枚举 ``[(slot_idx, rect), ...]``(N 升序至断档)。

    前缀来自 :func:`select_back_layout`(双通道选档);空档 → [](调用方
    退 :func:`fallback_back_slots` 基线)。**别在 6 槽坐标上外插**。
    """
    from sr_od.application.currency_war.obs.cw_identity_obs import _area_rect
    out: list[tuple[int, Rect]] = []
    i = 1
    while True:
        rect = _area_rect(ctx, f'{prefix}-{i}')
        if rect is None:
            break
        out.append((i, rect))
        i += 1
    return out


def fallback_back_slots() -> list[tuple[int, Rect]]:
    """无 ctx/无档时的兜底:静态 6 槽基线(与 screen_info 基线一致的硬拷贝;仅测试用)。"""
    xs = (604, 746, 888, 1032, 1173, 1315)
    half = 71
    return [(i + 1, Rect(x - half, _BACK_Y1, x + half, _BACK_Y2)) for i, x in enumerate(xs)]
