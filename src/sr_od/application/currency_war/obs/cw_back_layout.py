"""货币战争 **后排槽位布局**(双通道对账:公式 + CV 实测,
事故响应批 + 同日口述双通道指令修订)。

机制(用户口述权威,docs/game/currency_war/research/board_structure.md):
- **等级只定上场人数 cap,不定格子数**;正常恒 前台 4 格 + 后台 6 格;
- **后台格数 = 6 + (cap − level) + 召唤物占格**(口述公式 + 召唤物修正),**值域 {6..9},上限 9**
  (用户口述重申:平常 6,宝钻/召唤物最多 9):钻石/召唤物使
  cap 超过 level,差值即后台扩展量——diff 0 → 6 格基线;diff==1(钻石+1)
  → 7 格**已建档**(佩佩局交互已实测确认+覆盖拖测;几何=**整排居中
  重排** 中心 534..1386,screen_info ``后排7槽-1..7``;居中校正见
  :data:`_LAYOUT_PREFIX` 注);diff 2 → 8 格(393-1529 带,
  狸猫局交互实拍,screen_info ``后排8槽-1..8``);diff≥3 → 裁决值 9,
  9 档**已交互建档**(实机交互已实测确认:位面 1-3 lv4/cap7 局拖拽
  逐位落位吻合 + 槽 9 点击开浮窗,screen_info ``后排9槽-1..9``,
  几何 = 居中重排族带 321..1599;CV 判别通路见 :func:`cv_back_slots`)。
  **召唤物占格**(「多一格」的两个信号,有任一个就加 1):①角色信号——调用方认完
  前排,用 :func:`front_summon_extra` 算出、经 ``extra_slots`` 传进来;②画面信号——
  :func:`cv_plus_one` 看画面上「数字格数 + 1」那一档最外侧两格在不在,补上召唤者
  站后排的情况。丹恒·饮月在后台召唤的腾荒占后排一格,但**不进团队规模数字**——
  只看上限和等级会少算一格(等级 9、10/10 的局:公式 7、实际 8),7 格档坐标每格
  偏半张卡、后排认错。加在封顶之后、再封顶 9。
- **back_max 状态容器接入调用(语义裁决·闸门二)**:裁决值经
  :func:`_observe_back_layout_to_container` 随 ``resolve_back_slots``
  observe 进 ``GameState.back_layout``(决策视图 back_max 供数自此取
  状态容器动态真值;superset 标记判据见写端 docstring)。

**双通道对账**(口述指令追加,两通道都做):

1. **公式通道**:「6+(cap−level)+召唤物占格」(纯公式部分见
   :func:`back_slots_from_cap_diff`)——cap =
   ``read_deploy_cap_debounced``(paddle 直读 + 域防抖:域外重读一帧,
   仍域外拒信退基线,接入;显式传 cap 的调用方自担防抖),
   level = session 等级链(单调链防毒化)。
   「钻石局检测」由此消解(无需识别钻石图标,两 OCR 读数相减即扩展量)。
2. **CV 通道**::func:`cv_back_slots` 画面实测——后排 y 带槽位存在性签名
   (空槽暗框 vs 无格背景的灰度 std 判别,标定见 :data:`_CV_SLOT_STD_MIN`)。
3. **对账语义(三信号)**:一致 → 公式值;不一致 →
   信号梯——①公式(6+(cap−level),输入过 cap/level 防抖可信门);②CV 占用
   态门三态探针(func:`cv_back_slots`,full/slice/none 已治端点占用误高估);
   ③占用一致性仲裁(func:`_occupancy_consistency_arbitrate`:paddle X −
   前排占用 = 后排期望人数,逐候选档读中心占用取最一致者;期望基准独立性
   边界见 ``_expected_back_population`` docstring)。裁决序:一致采公式;
   冲突 ∧ paddle 可读 → 信号③仲裁;冲突 ∧ paddle 不可得 → 信号②结构证据
   (cv>formula 采 CV,cv<formula 采公式——门后 CV 低读为下界不否决推导);
   CV 不可判/未建档 → 各自既有语义(公式兜底 / 防抖+8 格超集保留证据)。
   ``obs_conflict('back_layout_channel_conflict')`` 保留证据(带两值,便于判读)。
4. 7 格档已建档(佩佩局,用户口述真值 + 点击面板/拖拽交互已实测确认 +
   246 覆盖拖测)→ diff==1 直读 7 格;9 格档已交互建档(见机制节)→
   diff≥3 直读 9。**未建档新档位**(>9 域外/CV 新观察)→ 8 格超集运行
   (读全扩展带;拖到不存在格被游戏拒 = 廉价失败方向)+ 保留证据钩子
   (``cw_identity_obs.read_deployed_rows``,n_raw 未建档时 obs_conflict
   保留证据+去重截图引导人工经 MCP 采集,7/9 格即按此流程
   闭合后钩子自然静默)。

旧 level 驱动模型(「level≥7→8 格」)**归因错误**(其实证局狸猫局
本身带召唤物=cap 差,不是 level)——level 只进 cap 板满门,
不进布局选档。run 26(lv8 无召唤物局)按 8 格坐标拖不存在的 7/8 号格 +
幻影空位把部署卡死在 bench = 崩坏根因①。

**复核结论(关键实拍 3 帧全部落在本模块公式上)**:
「lv6/lv7 → 7 格待采」假设 **死档确认,7 槽 levels 集 = ∅**(7 格档由
cap 差驱动,diff==1,与 level 无关;已落地,本复核补实拍证据):
2a55bb42(lv6 cap6 diff0)后排实画 **6 格**、9d64caf0(lv6 cap8 diff2)
实画 **8 格**、5dd027ab(lv7 cap7 diff0)实画 **6 格**——三帧无一落
「level 驱动 7 格」预测,全部与 6+(cap−level) 自洽。37fa3b88(1-1)
7 格实拍 + 空槽暗框实测中心 676/960/1244 与已登记 后排7槽 坐标**逐位
吻合(校正数 = 0)**,系统单位狸猫实测 x=1402 vs 7 档右心 1386 差 16px
≤ 40 容差——审计记录的「~40px 偏差」对象是**当时运行选档(8 档右心
1458)**,属选档瞬时不一致(自检按设计保留证据),非 7 档坐标错。

**后台 9 格档(已交互建档)**:用户口述真值确认 9 格
可达(宝钻/召唤物扩展封顶 9),e4972b43(cap13 lv8)实拍后台 **9 格**,
几何与居中重排族自洽(暗框/占位 std 剖面峰落 392..1528、pitch 142)。
坐标档 = screen_info ``后排9槽-1..9``(rect = ``[321+142*(i-1),600,
463+142*(i-1),739]``,i=1..9),登记凭据 = 实机交互已实测确认
(位面 1-3 lv4/cap7 局:拖拽落位与预测 rect 逐位吻合 + 槽 9 点击开
浮窗——布局/坐标建档唯一终审;实拍帧入库 sr-od-test
``screens/货币战争-备战/后排9槽-cap7lv4*``,4 组 = 首帧/拖拽验证态/
恢复静止态/浮窗遮挡态)。CV 通道 9 格判别 = 外缘探针独有几何签名 +
内缘端点复核(标定分布见 :data:`_CV_OUTER_XS` 注)。

单一真相源 = screen_info(6 槽 = ``后排-1..6``;7 槽 = ``后排7槽-1..7``;
8 槽 = ``后排8槽-1..8``;9 槽 = ``后排9槽-1..9``)。
旧 10/11 档是循环论证幻影,禁再登记;曾被观察成 7 格的
6 格实拍帧经 CV 复核两端扩展位均为背景(旧 7 槽观察同属幻影,实为 6 格)。
系统单位恒最右模型与布局自检(``cw_identity_obs.check_system_unit_layout``)
保留作交叉验证。CV 通道与该自检同为 1080p 原生坐标(项目基准,同款假设)。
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

#: 槽数 → screen_info 布局前缀(6 槽 = 基线「后排-N」;7 槽 = 「后排7槽-N」;
#: 8 槽 = 「后排8槽-N」;9 槽 = 「后排9槽-N」)。各族几何 = **整排居中重排**
#: (排中心恒 960,pitch 142),带随档对称扩展:
#: 6 格 604..1316 / 7 格 534..1386 / 8 格 464..1458 / 9 格 392..1528(中心)、
#: 321..1599(格带缘)——四档各自居中,不共享列位。**旧记「7 格=6 格右扩一格,
#: 佩佩中心 1458」错位 +71px**(点击面板交互已实测确认——点真
#: 中心 534/1390 开详情,点旧记中心 604/746/1458 全无响应;占用台座扫峰
#: 左缘 -70 校正后全落 534/818/1102/1386;万敌 246 覆盖拖测逐位验证)。
#: ⚠️ 10/11 档是循环论证幻影,禁登记;9 格 = 后台物理上限
#: (用户口述真值),已交互建档(见下)。
_LAYOUT_PREFIX: dict[int, str] = {
    6: '后排',
    7: '后排7槽',
    8: '后排8槽',
    9: '后排9槽',
}

#: 基线后台格数(口述:正常恒 前台 4 + 后台 6)
_BACK_SLOTS_BASE: int = 6

#: 公式裁决值域上界(cap 差域 = {0..3} → 格数值域 {6..9})。**上限 9 = 用户
#: 口述真值**(重申确认,board_structure.md 量化公式节;宝钻/召唤
#: 物扩展下后台最多 9 格)。上限实拍实证(e4972b43:lv8 cap13 diff=5,后台真值 9 格,
#: 与「线性外推 11」矛盾、与封顶 9 吻合);diff>2 的公式形状(召唤物修正项
#: 与否,0)仍待实机,**封顶 9 即用户确认的保守终态**。注意与
#: ``cw_observation.DEPLOY_CAP_MAX_DIFF``(cap 采信域,域外走双帧一致门)
#: 语义务异:那边管「cap 读数信不信」,这边管「格数裁决值封到几」。
#: 裁决值与坐标档分离的残余适用面 = 未来新档(>9):坐标选档退 8 格超集
#: (``resolve_back_slots`` 的 ``n = n_raw if n_raw in _LAYOUT_PREFIX else 8``);
#: 9 档已交互建档直读(见 :data:`_LAYOUT_PREFIX` 注)。
_CAP_DIFF_MAX: int = 3

#: 后排 y 带(所有布局共用;槽 rect 高约 600-739)
_BACK_Y1, _BACK_Y2 = 600, 739

# 冲突留证节流(每个来源 300 秒)与选档日志去重(值不变不重复打)
_CONFLICT_NOTE_THROTTLE_S: float = 300.0
_channel_conflict_ts: dict[str, float] = {}
_last_sel_log: tuple | None = None

# ===== 布局未知态与冻结(15 号稿 §3.2④)=====
# 依据:三信号双弃权(公式弃权 ∧ CV None)时「不固定选任何档」——diff=0 退 6
# 档是把「不知道」当「无扩展」(15 号稿 §3.2① 对现行行为的定性)。缺省语义
# 读写分级:单帧未知=跳过后排依赖操作;连续未知=读类退 6 档基线继续读、
# 写类(后排部署/tracked 后排写入)冻结止损(依据=读写代价不对称:重读廉价/
# 毒化传播贵,非「真值=6」分布先验;fail_closed_side 声明见注册面)。

#: 连续未知帧冻结阈值(B3):与防抖门同 N=3,复用 house 先例节奏,
#: 显式不立第二旋钮;任一已知帧清零复位。
UNKNOWN_FREEZE_FRAMES: int = 3

#: 连续未知帧计数(模块级:读/写两侧消费面要看同一「连续」史;一次
#: resolve 判定全不可判计 1。测试/新局经 :func:`reset_layout_unknown_state`
#: 复位;测试纪律=被测生产路径含模块级全局时 setup 必须一并复位)。
_unknown_streak: int = 0


def reset_layout_unknown_state() -> None:
    """复位连续未知帧计数(测试隔离/新局复位入口;生产=任一已知帧自动清零)。"""
    global _unknown_streak
    _unknown_streak = 0


# 复位入口注册到 kernel 槽(审查C4:策略 create_session 新局起点经
# kernel.cw_vocab.reset_layout_unknown_state 槽式转发复位;import 期注册
# 保证「先 create_session 后首读」顺序下槽已就位;obs→kernel 合法向)。
try:
    from sr_od.application.currency_war.kernel import cw_vocab as _cws
    _cws._layout_unknown_reset = reset_layout_unknown_state
except Exception:   # noqa: BLE001  注册 best-effort(缺省关)
    _cws = None

# ===== CV 通道:槽位存在性签名(双通道件2) =====

#: 识别标志位(606/1031):帧可用性检查——三档几何下探针窗都落在格带上
#: (6/8 格盖格心,7 格跨 1/2 号格交界),真备战帧必有槽签名;任一识别标志
#: std < 6 = overlay 遮挡/非备战态/非 1080p → 整体不可判返 None。
_CV_ANCHOR_XS: tuple[int, ...] = (606, 1031)
#: 裁切半宽(槽 rect 宽 142 的半径,同既有槽建模)
_CV_HALF: int = 71
#: 槽存在判据(右端 1458 与识别标志位通用):裁切灰度 std ≥ 本值。标定(探针,
#: sr-od-test 6 帧 6 格态 ×2 端扩展位 = 12 个背景样本 std ≤ 2.9;空槽暗框
#: std ≥ 10.5,占位立绘 50-67):阈值 6.0 = 背景上限 2.9 的 2.07×、空槽
#: 下限 10.5 的 0.57×,双向余量均 >1.7×。
_CV_SLOT_STD_MIN: float = 6.0
#: **左端探针(x=464)三值判据**。
#:
#: 背景:左端探针固定在 x=464(**8 格档 1 号格的中心**,探针位不随档挪动),
#: 裁 464±71 = [393,535] 窗算灰度 std(有格子/立绘 → 高,纯背景 → 近 0)。
#: 三档**居中重排**后,同一个 [393,535] 窗在三种局里盖到的东西
#: 完全不同:
#:
#: :``6 格``:真 1 号格在 [533,675],窗全在排外背景            → std ≤ 2.9
#: :``7 格``:真 1 号格在 [463,605],窗只盖它的**左半** [463,535] → std 26-44
#: :          (72/142px;随格上立绘大小浮动)
#: :``8 格``:真 1 号格在 [393,535],窗正好**盖满整格**          → 有人 62.5-148
#: :          / 空槽只有暗框 38.8
#:
#: 致命重叠:**7 格的「左半片」(26-44)与 8 格的「空槽暗框」(38.8)在
#: [26,48] 区间撞车**——std 单值分不开 7 格和 8 格。故三值:
#: ≥48 → 左端格存在(8 格);≤12 → 无左端格(6 格);[12,48] → **不可判,
#: cv_back_slots 返 None 退公式**(7/8 由公式通道 diff=cap−level 定,见
#: :func:`cv_back_slots`)。
#: (旧解释「羁绊面板渗入」已作废:羁绊面板最右只到 x=258,渗不到 464——
#: 该 26-44 信号就是 7 格真 1 号格的左半片。)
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


#: 探针三态(布局档对账批:CV 端点探针占用态门,15 号稿后续批;审查C1
#: 修订:半窗判据与整窗判据分离 + 擦线保守带恢复)。每探针测「整窗 std +
#: 左/右半窗 std」,判定:
#: - none:整窗 < ``_CV_SLOT_STD_MIN``(6.0)——纯背景(6 格帧整窗实测
#:   2.1-2.9);
#: - 不可判(None):整窗 ∈ [6.0, 12.0) 擦线保守带——背景纹理擦线帧不猜
#:   退公式;
#: - full:整窗 ≥ 12 ∧ 半窗对称(max/min < 2.5)——整格存在(立绘/暗框
#:   占满探针窗;8 格档实测对称比 1.0-1.2,含空槽暗框帧 P3 局 1.0);
#: - slice:整窗 ≥ 12 ∧ 半窗不对称(max/min ≥ 2.5)——**邻档端点格切片**
#:   (居中重排几何下 7 格档端点格只与探针窗重叠 72px;7 格真帧实测
#:   不对称比 5.3-30.8)。
#: 标定分布(6 真值帧):整窗 6 格 2.1-2.9 / 7 格 26.2-51.0 / 8 格 38.8-65.6;
#: 对称比 6 格 1.0-1.4 / 8 格 1.0-1.2 / 7 格 5.3-30.8。C1 三点闭环:
#: ①背景半窗擦线不再触发 none→slice(slice 需整窗 ≥12 且不对称,对称擦线
#: 帧落不可判带);②切片帧不对称比 ≥2.5 恒非 full(full 需对称 <2.5),
#: 端点高估不可复现;③不可判带以整窗 [6,12) 恢复。
_PROBE_FULL: str = 'full'
_PROBE_SLICE: str = 'slice'
_PROBE_NONE: str = 'none'
#: full/slice 的半窗**对称比**分界(不对称比 max/min):8 格对称比实测上限
#: 1.2 与 7 格切片比实测下限 5.3 的对数中点≈2.5(分布带取值,有双侧标定
#: 依据,非人为定的行为旋钮)。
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


#: **外缘探针(x=357/1564)——9 格档独有几何签名**(窗 ±71 同 :data:`_CV_HALF`;
#: 标定 = sr-od-test ``screens/货币战争-备战/后排9槽-cap7lv4*`` 4 帧实拍 ×
#: 既有 6/7/8 档 fixture 全量 + 开商店族 10 帧负例纯读扫描
#: 交互已实测确认帧族)。
#:
#: 机理(居中重排族带随档对称扩展,格带缘 6/7/8/9 = 604..1316/463..1457/
#: 393..1529/321..1599):357 窗=[286,428]——6/7 格全排外背景(none);
#: 8 格左半窗全排外(l=2.4-2.5 恒定)、右半盖 1 号格左缘 35px(r≈35-47
#: 暗框/立绘)→ slice 恒定;9 格左半窗含 1 号格 [321,428] 共 107px 格带
#: (l=23.5-23.7)→ full(4 实拍帧 asym 2.4-2.5)。1564 窗=[1493,1635]
#: 对称同构:8 格右半恒纯平(r=2.3)→ slice;9 格含 9 号格 [1493,1599]
#: 106px(l=46.1/r=42.1 → full;浮窗遮挡态 l=20.7/r=18.0 仍对称 full)。
#: **8 格误判 9 由几何排除**:8 格下两窗各有一半窗全排外(std≈2.4 恒定),
#: 永不 full。
#:
#: 致命假阳与复核门:**开商店族 10 帧**(shop_open/刷新/锁定等备战画面带
#: 右侧面板扩展)外缘同样 (full,full) 且识别标志位门拦不住(识别标志 std 15.5-41.4
#: 全 PASS)——外缘单凭不可判 9。分离凭据 = 内缘端点(464/1458):9 格
#: 4 真帧全部至少一端 full(槽 8/9 或 1/2 相邻占用签名;实测首帧
#: (full,full)/拖拽态 (None,full)/静止态与浮窗态 (slice,full));开商店
#: 族内缘全无 full(8 帧 (None,None) + preview 帧 (None,slice))。故
#: **判 9 = 外缘双 full ∧ 内缘任一 full,复核不过 → 弃权 None 退公式**
#: (误判方向单向封死:弃权只可能少判,公式通道 diff≥3 封顶 9 兜底)。
#:
#: 边界申报(占用态覆盖面):4 实拍帧中 -b(拖拽态)槽 1 空置 = **左 1 空
#: 置有实测**——357 窗整窗 std 12.2(空槽暗框弱签名,紧贴 12 擦线弃权带
#: 上沿)、半窗 (12.5, 6.4) 对称 → full 判据仍成立,但余量极薄;空左格帧
#: 若渲染再淡一点整窗即落 [6,12) 弃权带 → 不判 9 退公式(保守方向,公式
#: 通道 diff≥3 封顶 9 兜底,无误判)。**右 9 空置无实拍样本**:外推依据 =
#: 空槽暗框为对称结构(1564 窗格带侧半窗 106px 远宽于 357 窗左半的 36px,
#: 整窗余量预计显著高于 357 侧),full 判据预计不变;实机空右格 9 格帧
#: 到手后补标。8 格误判 9 由几何排除(其外缘半窗恒纯平,永不 full)。
_CV_OUTER_XS: tuple[int, ...] = (357, 1564)


def cv_back_slots(screen) -> int | None:
    """CV 通道:实测当前帧后台格数(双通道件2;占用态门三态探针
    + 外缘 9 格判别)→ 6/7/8/9 | None(不可判)。

    方法:识别标志位门(606/1031)→ 外缘探针(357/1564,见 :data:`_CV_OUTER_XS`
    标定注)→ 内缘探针(464/1458,即 8 格档 1/8 号格中心),各探针按
    :func:`_probe_state` 判 full/slice/none 三态,判定序:

    1. 识别标志位任一无槽签名 → 整帧不可判(overlay 遮挡/非备战态/非 1080p)
       → None(调用方退公式通道);
    2. 外缘 (full, full) → 9 格独有几何候选,内缘任一 full(板面结构
       复核,开商店族假阳内缘全无 full)→ **9**;复核不过 → None
       弃权退公式(不猜);
    3. 其余(外缘非双 full,6/7/8 档全部如此)按内缘组合:
       - (full, full) → 8:两端**整格**存在,只有 8 格档几何能给出;
       - (slice, slice) → 7:两端都是**切片签名** = 7 格档端点格被占(左端
         右切片 + 右端左切片,居中重排几何专属);实机停机局实证:真板 7 格
         旧整窗判据把切片 std 顶过阈值误读 8 → 8 格 rect 裁切错位 → SIFT
         漏认 4/6 后排;
       - (none, none) → 6:两端纯背景;
       - 其余组合(full+none / full+slice / slice+none)= 未覆盖形态(如
         端点空槽的暗框半窗分布未标定),保守不可判返 None 退公式(不猜)。

    判定序 9 先于 8:9 格满占用帧内缘 (full,full) 与 8 格同签名(端探针
    在 9 格居中重排下饱和于 8 的已知限制),不先查外缘会把 9 格读成 8。

    阈值面:判据共四处,单一源=``_PROBE_*`` 常量块注释(含各值标定分布)——
    ``_CV_SLOT_STD_MIN``(整窗 none 门,沿用);``_PROBE_AMBIG_WHOLE_MAX``
    (整窗擦线保守带上界,等价恢复旧 12 下界不可判带);``_PROBE_ASYMM_SPLIT``
    (full/slice 半窗对称比分界,8 格上限 1.2 与 7 格下限 5.3 的对数中点);
    半窗纯平判据内联 ``lo ≤ 0.5``(单半窗有内容、另半窗纯平=极端切片;
    0.5 为灰度 uint8 噪声底,非行为旋钮)。
    四档几何(居中重排,排中心恒 960,互不共享列位)见模块 docstring。
    纯读 best-effort,异常 → None 不抛。
    """
    try:
        anchors = [_cv_slot_std(screen, x) for x in _CV_ANCHOR_XS]
        if any(a is None or a < _CV_SLOT_STD_MIN for a in anchors):
            return None
        inner = (_probe_state(screen, 464), _probe_state(screen, 1458))
        outer = tuple(_probe_state(screen, x) for x in _CV_OUTER_XS)
        if outer == (_PROBE_FULL, _PROBE_FULL):
            # 9 格档(独有几何;标定与假阳复核门见 _CV_OUTER_XS 注):
            # 内缘任一 full = 真板面结构(相邻端点占用),否则开商店族假阳。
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
#: 认卡:两半纹理取小 ≥ 本值。标定(测试仓 ``screens/货币战争-备战/`` 这个版本数字
#: 读得出的画面):有卡最弱 68.1、没格最强 30.5——阈值 48 两侧余量 1.4 / 1.6 倍。
_PLUS_ONE_CARD_HALF_MIN: float = 48.0
#: 认台座:两侧边线取小 ≥ 本值。空台座最弱 26.7、没格最强 5.9(旧版本锁定态画面
#: 背景更亮更蓝,升到 8)——阈值 17 两侧余量 1.6 / 2.1 倍。台座偏暗,整窗 std 探针
#: (``_probe_state``)在排尾空台座上落进擦线带判不了,边框才是台座稳定的签名。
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
    """第 ``n`` 格档第 1 格、第 ``n`` 格的格心 x(左、右);``n`` 不在已建档的档里 → None。

    坐标取画面档(``后排N槽-1``、``后排N槽-N`` 的矩形中心)。读不到——画面档里没这个
    区域,或上下文没有画面档加载器(测试里的最小上下文对象;读法直接取
    ``ctx.screen_loader``,没有这个属性会抛)——退 :data:`_PLUS_ONE_ROW_CENTRE_X` 注里
    那套居中公式。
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
    """口述公式:后台格数 = 6 + (cap − level)(纯函数,布局选档锁的测试面);
    **裁决值域 {6..9}**(上限 9 = 用户口述真值,机制权威版本
    board_structure.md 量化公式节;e4972b43 diff=5 实拍 9 格吻合封顶)。

    - diff < 0(cap<level 读错族,cw_screen_prep 另有 obs_conflict 保留证据)按 0;
    - diff > 3(域外)按 3 封顶(= 9 格上限)——diff>2 的公式形状(召唤物
      修正项与否,0 张力)待实机,封顶 9 即用户确认的保守
      终态(见 :data:`_CAP_DIFF_MAX` 注);
    - 裁决值即坐标档:9 档已交互建档(实机已实测确认,见
      :data:`_LAYOUT_PREFIX` 注),diff≥3 直读 9;残余分离面 = 未来新档
      (>9),由调用侧 :func:`resolve_back_slots`(运行值 ``n``:未建档 →
      8 格超集)退 **8 格超集**(扩展带读全不丢系统单位;拖到不存在的位被
      游戏拒 = 廉价失败方向;保留证据钩子按 n_raw 未建档触发)。diff==1 →
      7 格已建档直读(佩佩局)。
    """
    d = 0 if diff < 0 else min(diff, _CAP_DIFF_MAX)
    return _BACK_SLOTS_BASE + d


def note_channel_conflict(screen, formula_n: int, cv_n: int,
                          cap, level, source: str) -> None:
    """双通道不一致保留证据(节流 300s/源;对账语义件3)。

    采 CV 值运行 + 保留证据两值(公式依赖的 cap/level OCR 读数可能错;CV 是画面
    真值)。best-effort 不抛。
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
    """布局选档的窄口(只要格数和前缀)→ ``(槽数, 布局前缀)``。

    委托 :func:`resolve_back_slots`(对账语义、各参数含义、返回字段都见它);
    入参原样透传。主仓库里没有调用方:备战识别入口要整份选档结果,直调后者。
    留着给只要格数和前缀的外部脚本用。
    **布局未知态**(15 号稿 §3.2④,双弃权帧)→ ``(None, '')``——消费方
    按读写分级跳过后排依赖操作(单帧)/冻结止损(连续),禁把空串前缀
    静默当 6 档基线用(那正是本态要防的缺省化复发)。
    """
    r = resolve_back_slots(ctx, screen, level=level, cap=cap,
                           level_trusted=level_trusted, extra_slots=extra_slots)
    return r['n'], r['prefix']


#: 「多一格」的角色信号名单:前排认出这些角色,后排就多算他们召唤的单位所占的
#: 格数(占后排格、不占团队规模数字)。另一个信号是画面信号(:func:`cv_plus_one`),
#: 两个有任一个就加;召唤者站后排时只有画面信号看得到。
#: 新增靠效果原文(羁绊 / 角色赋能写明「在后台区域召唤」)加实机确认,不靠推断。
_FRONT_SUMMON_EXTRA: dict[str, int] = {
    '丹恒·饮月': 1,
    # 双龙吟羁绊原文「【丹恒•饮月】在后台区域召唤星级相同的【丹恒•腾荒】」
    # (data/cw_traits_data.py);不占团队规模数字 = 负责人实机确认。
}


def front_summon_extra(front_hits: list[tuple[int, Unit]] | None) -> int:
    """前排命中对 → 「多一格」的角色信号(每个在名单上的角色各算各的,累加)。

    只看前排:调用方传的是前排命中对。名单见 :data:`_FRONT_SUMMON_EXTRA`;
    空列表、None、名单外的角色都是 0。召唤者站后排的情况由画面信号
    :func:`cv_plus_one` 补上。
    """
    return sum(_FRONT_SUMMON_EXTRA.get(u.char_id, 0) for _s, u in (front_hits or []))


def _cv_confirm_readings(ctx, screen, first_cv: int, formula_n: int) -> list[int | None]:
    """防抖重读(run 27 停机事故:CV 瞬态假阳——
    特效/粒子把 1458 位单帧 std 顶到 6.5(阈值 6.0 擦线过,真槽 ≥10.5/
    背景 ≤2.9 之间无人带),公式 6 与 fixture 复测一致)。

    触发条件:CV 读数产生「新格数」(≠公式值 且 ∉ 已建档档 {6,8}——即会
    触发 7 格采集/停机的读数)。house 先例 = shop 未识别卡 r34:重读 2 帧
    仍 miss 才真停。本处:隔 ~1s 重读 2 次,**三次一致才按 CV 值行动**;
    任一不一致 = 瞬态自愈,退公式值。重读帧由 ``ctx`` 现截(生产)/测试
    monkeypatch ``ctx.screenshot``(不可截 = None,按不一致处理)。

    返回三次读数序列 ``[first, r2, r3]``(None = 该次不可读,视为不一致)
    ——保留证据/判读消费。

    当前帧非实时帧(``frame_is_live()`` 为假,即 ``SrBackendContext.analyze`` 读图路径传
    进来的历史图)时返回 ``[first, None, None]``——与「重读不可得」同形,调用方按既有
    「三次不一致 → 退公式值」语义处理;不睡那两段 1 秒(历史图没有「稍后再读」,
    生产上下文也没有 ``screenshot`` 属性,睡了也只是白睡)。
    """
    readings = [first_cv]
    if not frame_is_live():
        return [first_cv, None, None]
    try:
        import time as _time
        for _ in range(2):
            _time.sleep(1.0)   # 隔帧重读(~1s,同 r34 house 先例节奏)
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
    """后排应有人数 = paddle X(前后排总数,游戏计数器真值)− 前排占用
    (槽中心 CV 现读)。任一环读不到 → None(调用方不仲裁,保旧规)。

    **基准独立性边界(仲裁判档审计 P4)**:期望分母里的「前排占用」与候选
    档的中心占用读数**同源**(都是 ``slot_occupied`` CV 推断)——前排幻影
    占用(多检)会把期望后排压低 1 → 判档偏向占用数更低的档;前排漏检
    (少检)反向。即基准并非独立真值,系统性 CV 偏差会同向偏置仲裁。
    与既有防线的关系:①paddle X 本身独立于 CV(游戏计数器),是基准中
    唯一的非 CV 项;②仲裁只在公式/CV 冲突帧触发且需 paddle 可读,单帧
    偏置不落盘(下帧重判);③错判的下游有暴露(身份漏读 → deployed_align
    保留证据 / deployed_count_2src 分键);④15 号稿布局三信号(如身份反哺
    布局)实现后应以更强信号替代本判别器(见移交笔记)。
    **超限态偏置边界**:paddle X 是团队规模占用数,带「占用 2」主角光环且
    持有者在上场时 = 单位数 + 1,本式把额外占用算进期望后排(偏置 +1)。该
    路径只在公式/CV 通道冲突帧触发、单帧、并列即弃权退旧梯(best-effort),
    不改;超限态本身由 flow 层出战守卫(读链
    cw_observation.read_paddle_pair_confirmed)独立把守。"""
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
    """占用一致性仲裁(纯读):逐候选档读槽中心占用数,|占用 − 期望后排|
    最小且**唯一**者胜;并列/期望 None/档坐标缺档 → None(不仲裁)。

    标定(实机停机哨兵帧,真板 7 格 6 人):7 档中心占用 6(=期望,差 0)
    / 8 档中心占用 8(差 2)/ 6 档 6(与 7 档并列场景由候选集限于
    公式∩CV 两档规避;公式通道另有防抖与单调链防线)。"""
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
    """三信号裁决值落 GameState.back_layout 状态容器(back_max 语义裁决·闸门二
    写端接入调用;值源切换已定案(机制权威版本
    docs/game/currency_war/research/board_structure.md 量化公式节)。

    - **插入位置 = resolve_back_slots 收尾(三信号裁决单一源)**:部署拖拽/
      装备/备战识别/重定位读板等既有选档调用链的每次裁决都随写(执行器
      已在役,缺的只是落状态容器)——零新增读(CV/仲裁本就是裁决的副产品);
      决策层(kernel 视图 back_max 供数)自此可见动态真值;
    - 值 = 运行档 ``n``(已建档 6/7/8/9 直读;未来新档 >9 → 8 格超集
      运行)——**裁决值与坐标档分离的残余面 = 未建档新档**:状态容器记运行值,
      evidence 补 ``superset`` 标记(标记判据 = 裁决 raw 值未建档,与保留证据
      采集钩子同一条判据;设计权威版本 §3.2.7「域外一律按 8 格超集读全扩展带」
      同口径,防超集近似被当精确值消费;9 档已建档,直读无标记);
    - 裁决未知帧(n_raw=None:双弃权/防抖未过)不写——宁缺勿造,状态容器
      frozen 帧语义保持上一已知值,禁把兜底运行值当观察;
    - 无 session(离线/测试桩)、**非实时帧**(``frame_is_live()`` 为假,即
      ``SrBackendContext.analyze`` 读图路径传进来的历史图)也不写:一张旧图的
      档位不属于正在跑的那一局,写进去会污染该局的决策层后排格数上限供数;
    - **只读识别**(``frame_is_readonly()`` 为真,即 ``SrBackendContext.analyze`` 的
      识别器段正在处理这一帧)不写:识别器只读,写状态归画面观察器那一段。调用方
      声明这一次只读、或这一帧不干净观察器没写时,回执说的是「没写」——本写端在
      识别器段里照样写,就成了绕过回执的写。画面 op 与画面观察器的观察链不设
      这个标记,照常写。
    - best-effort:状态容器写失败不反噬选档主链(记录层故障不毒化决策链)。
    """
    if n is None or n_raw is None:
        # n_raw=None = 裁决未知帧(防抖未过的 CV 弃权子路径——对账冲突路径
        # 防抖失败会回退 formula_raw,不会出现 n_raw=None):兜底运行档 8
        # 禁以「无 superset 标记的精确值」形态入状态容器(宁缺勿造;上行
        # docstring 语义即此,守卫兑现)。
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
    """双通道对账全量解析(选档与钩子共用的单一判定源)→ dict:

    - ``formula_raw``/``formula_n``:公式裁决值(值域 {6..9},上限 9 =
      用户口述真值;9 档已建档直读,**残余分离面 = 未来新档 >9**:运行值
      退 8 格超集;公式弃权帧 = None);
    - ``cv_n``:CV 实测格数(None=不可判;防抖未通过时为 None 语义=退公式);
    - ``cv_readings``:防抖重读序列(仅新格数读数触发时非 None);
    - ``n_raw``:对账后原始格数(不一致采 CV;未建档值保留原值供钩子判档;
      未知态帧 = None);
    - ``n``/``prefix``:运行值(未建档档 → 8 格超集,已建档档直读;未知态
      帧 → ``None``/``''``,消费方按读写分级处置,④);
    - ``cap``/``level``/``diff``:读数快照(判读/保留证据);``diff`` = 上限 − 等级,
      不带召唤物占格;
    - ``extra_slots``:调用方传进来的角色信号原值(未知态那次也记,供留证判读);
    - ``pic_extra``:画面信号——「数字格数 + 1」那一档最外侧两格在不在
      (True / False / None)。``None`` 有几种成因(封顶 9、公式弃权、数字读不出、
      格心坐标拿不到、两端判断不一致、画面算不了),返回值不区分,分辨靠选档日志
      和留证行(只有两端不一致留证);
    - ``unknown``/``frozen``/``unknown_streak``:布局未知态三键)——unknown=本帧双弃权;frozen=连续未知达 ``UNKNOWN_FREEZE_FRAMES``
      (写类冻结止损);unknown_streak=当前连续计数(任一已知帧清零);
    - **状态容器接入调用(back_max 语义裁决·闸门二)**:已知帧裁决值随写
      ``GameState.back_layout``(值/superset 标记判据与跳过条件见
      :func:`_observe_back_layout_to_container`;零新增读,best-effort)。

    **公式输入净化(①消费端)**:``level_trusted`` 三态——
    ``False`` = level 为 derived/启发式(未过可信门)→ 公式通道**弃权**
    (n_raw 依 CV/仲裁;CV 也不可判 → 双弃权进未知态);``None`` = 调用方
    未声明 → 维持现行为(diff=0 退 6 档基线,零行为变更);``True`` =
    observed(参与仲裁,现行为)。可信位单一源 =
    ``cw_identity_obs._level_trusted``(状态容器 level Field.source)。

    :param extra_slots: 角色信号——调用方认完前排用 :func:`front_summon_extra` 算出。
        丹恒·饮月在后台召唤的腾荒占一格、不进团队规模数字,公式只看上限和等级会少算
        一格。另一个信号是画面信号 :func:`cv_plus_one`(看「数字格数 + 1」那一档
        最外侧两格在不在),两个有任一个就加 1;加在封顶之后、再封顶 9;默认 0。
        上限或等级读不出(差值按 0 兜底)、公式整条弃权、数字格数已是 9 这三种情况
        不看画面:前者是「数字读不出时默认 6 格」那条路径,本函数不改它的行为;
        后两者没有可加的底数。

    对账:一致 → 公式值;CV 实测存在且不符 → **CV 值**(画面事实>推导)+
    :func:`note_channel_conflict` 保留证据两值;CV None → 公式值兜底。
    **防抖(决策 11)**:CV 读出**未建档**新格数(≠公式 且 ∉ 已建档
    档 {6,7,8,9})单帧不行动——重读 2 次三次一致才采 CV 值;任一不一致 =
    瞬态,退公式值 + 保留证据(阈值不动,瞬态用重读解)。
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
            #cap 瞬态误读(过渡帧旧值残影,run 27 型)会直接改
            # diff → 公式通道选错档(格数类高危点);改走 read_deploy_cap_debounced
            # (域防抖:域外重读一帧,仍域外 → None → 下方 diff=0 退 6 格
            # 基线,失败安全侧;level 未知时域不可判,退原直读语义)。
            from sr_od.application.currency_war.obs.cw_observation import (
                read_deploy_cap_debounced,
            )
            cap = read_deploy_cap_debounced(ctx, screen, level)
    except Exception:   # noqa: BLE001  读源失败 → 退基线(失败安全侧)
        cap, level = None, None
    if level_trusted is False:
        #① 公式输入净化:derived/启发式 level 不作裁决依据 → 公式弃权
        # (不是退 6 档——现行 diff=0 → 6 把「不知道」当「无扩展」)。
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
        # 布局未知态):双弃权 → 不固定选任何档。连续计数按
        # 「一次判定全不可判计 1」(B3 换算规则),每帧 JSONL 保留证据不节流。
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
        # 公式弃权 ∧ CV 单源可用:采 CV 实测(布局类「实测>推导」,;
        # 占用态门三态探针已给结构判据,不存在「采信启发式」问题)。
        # 防护对齐(审查C2):未建档读数与双通道路径同过 三读门
        #(防单源幻影高档当帧生效);未确认 → CV 弃权进未知态。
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
        # 占用一致性仲裁 = 三信号之信号③(点修语义原样保留;布局档对账批
        # 升级为通用机制,实机停机局实证:真板 7 格、公式 7、CV 读 8 → 旧规
        # 「采 CV」→ 8 格 rect 裁切错位 → SIFT 漏认 4/6 后排 → 换阵卖出
        # 候选集残缺死锁)。判别器 = paddle X(游戏计数器,构造上真值)减
        # 前排占用 = 后排应有人数;逐候选档读槽中心占用,|占用 − 期望| 最小
        # 者胜。双档并列/任一读数不可得(paddle 失读/ctx 缺/front 失读)→
        # 不仲裁,走下方信号②退化梯。
        # 边界:cv_n 未建档(∉ _LAYOUT_PREFIX,走上方防抖/8 格超集语义)时
        # 不仲裁——仲裁只能在「两个已建档档」之间选,不得把未建档超集读数
        # 静默收敛回已建档档(那会跳过保留证据采集钩子)。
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
                # 信号②退化梯(paddle 不可得 → 信号③弃权):占用态门后 CV
                # 读数已无「N 档端点被占误高估」偏置——cv>formula = 两端整格
                # 存在的结构证据(full,full),采 CV;cv<formula = 下界读数
                # (端点切片/失明非「无格」证据),不否决有 cap/level 防抖
                # 背书的公式,采公式。双向不对称均有保留证据(上方
                # note_channel_conflict),复现即按帧交叉核对。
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
    # back_max 语义裁决·闸门二:裁决值落状态容器(视图 back_max 供数自此见
    # 动态真值;插入位置与值/superset 标记判据见写端 docstring)。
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
