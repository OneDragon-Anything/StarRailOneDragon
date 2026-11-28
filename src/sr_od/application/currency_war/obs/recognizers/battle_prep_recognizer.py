"""货币战争**备战画面**额外识别器(per-screen recognizer)。

``analyze_screen`` 精准命中「货币战争-备战」后,框架按 ``screen_name`` 查表调用本识别器,把备战画面的
结构化领域事实(金币 / 阶段 / 血量 / 连胜 / 部署数 / 阵营在场人数)塞进返回的 ``extras``,供智能体 /
HTTP 消费方直接读用,不必自己 OCR / 看图。

**并发安全(关键)**:本 ``recognize`` 必须是**纯读** —— 不写 ``self.``、不写任何模块全局、不读写
``cw_match.session``。原因:``analyze_screen`` 不查运行槽,可在某 CW operation **运行期间**被调用
(有运行在跑时它只取识别结果,不移鼠标光标、不写对局状态);若本识别器写了 operation 也在用的
可变状态,会互相污染。故:
- gold / hp / streak / deploy 复用 ``cw_observation`` 的**纯 reader**(它们不写全局 / session);
- board 不读画面:按本帧读出的上阵行用 ``cw_bond_equips._recount_board`` 现算(纯函数;键的说明见 ``PREP_EXTRAS_DOC`` 的 ``board`` 一项);
- **phase 不复用 ``read_phase_round``**(它成功时写模块全局 ``_last_phase_round`` 的 last-known-good 兜底,
  会与 operation 竞争污染兜底值)→ 本模块自写 ``_read_phase_round_pure``(只 OCR + 共享解析纯函数
  ``parse_phase_round_text``,不缓存不写全局,读不到返 None);
- **不复用 ``read_game_state``**(它读写 ``cw_match.session.last_level_obs`` / ``tracked_deployed``,是 session 状态)。

**角色身份 + 星级 + 装备(前后台 / 备战席)**:用 ``cw_identity_obs.read_deployed_rows`` / ``read_bench_view``
(纯 CV SIFT,**纯读** —— 只裁槽位 + SIFT + 直产状态容器形状,不写 session / 全局,可安全并发;它们
经 ``resolve_back_slots`` 会触到后排格数写端 ``cw_back_layout._observe_back_layout_to_container``,
``analyze_screen`` 的识别器段包在只读识别标记里,该写端看到标记就跳过,见
``sr_od/context/frame_source.py``)产
``front_line`` / ``back_line``(前排/后排 Unit 行)与 ``bench``(class:`BenchView` 备战席状态容器
视图,占槽物品 kind 识别期细分)。立绘库经
``ensure_portrait_templates`` **幂等加载缓存**(只读资源,并发安全,同 ``ensure_equip_tm_templates``);
库缺失→三字段 None。装备经 ``read_row_equipped`` 读 below-avatar icon,按 slot 注入 Unit.equips
(frozen replace 新构造;备战席无 below icon→bench unit equips 恒 [])。

**左侧上下文入口的浮动面板(``rail_shop`` / ``moon_game`` / ``elation_banner``)**:备战画面左侧的上下文入口面板
(开拓银轨商店横幅 / 幻月游戏面板 / 欢愉横幅)竖向堆叠,y 位置随羁绊面板布局浮动,谁压在谁上面、
谁在不在场都随局变 → 每块面板以**左段静态图案**作在场识别锚(带内 TM 匹配,纯 CV 核心
:func:`find_rail_shop_train` / :func:`find_moon_game_panel` / :func:`find_elation_banner`;搜索域 = 画面档「标识-银轨商店
列车图案」/「标识-幻月游戏面板图案」/「标识-欢愉横幅图案」带状 pc_rect,带内全搜而非定点),面板上的文字读数
(等级 / 打开商店 / 余额 / 胶囊)**一律按锚相对偏移带**取(:func:`anchor_relative_rect`,
偏移常量住 :data:`_RAIL_BANNER_OFF` 一族):固定绝对带只在一种堆叠布局下成立,面板被
另一块顶到别的 y 就读错位。

**银轨商店入口(``rail_shop``)**:「在场性 + 在场定位 + 开店点击点 + 余额 + 胶囊在场性」。
开店点击点 = 横幅「打开商店」文本 OCR 锚中心(:func:`parse_rail_shop_banner`,横幅 = 入口
按钮区,点文本即开面板;菱形徽记锚定羁绊面板行位置浮动,不可当点击锚)—— 用户现场指导
定谳:识别对列车图案做模板匹配、开店点「打开商店」文本,别点菱形徽记。横幅文字带
**先裁后 OCR 且 x 下限排除列车图案**(含图案的宽带全图/先裁路径均漏检余额小字行「×N」、
窄带两行全读出,余额读数的生面前提)。三子状态(备战 /
商店面板开启 / 消费回备战)备战态横幅在场;商店未开张(开拓银轨 <2)不在场。商店
面板开启态横幅被面板盖住 → TM/OCR 无锚 → present=False/None(正确降级;该画面
不产 extras,识别面无消费)。胶囊 buyable 只回报胶囊在场性(游戏内触发语义未收敛:
现假设 = 商品池刚刷新出余额可负担的新商品,已实测否定「恒定可负担指示」,
待采样收敛 —— 见 ``PREP_EXTRAS_DOC``),False 态不产出(「确无胶囊」与「OCR 失读」
不可区分,统一 None)。列车图案纯 CV 核心与横幅/胶囊解析纯函数离线可测;锚相对带的
端到端 OCR 读数在存档帧上回归(两者都在测试仓 ``test_battle_prep_recognizer.py``)。
开拓商店浮层的**收店**点击仍锚
菱形徽记(画面档「标识-银轨商店徽记」,浮层态徽记在场而横幅被盖,唯一稳定锚;
见 ``cw_toggle_shop_panel``)。

**幻月游戏面板(``moon_game``)**:阵营羁绊「幻月游戏」的左侧面板 —— 面板图案锚命中 →
present + 锚中心 + 「等级 N/M」读数;读不到的字段 None(不伪造)。**只覆盖已采样的
【愿力】规则面板**:该羁绊每局规则有愿力 / 经验 / 唱名三种(玩家 skill
``mechanics/幻月游戏.md``),另两种规则下的面板图形与读数没有样本、未建模板 —— 那两种
规则下面板在场也读成 present=False,不代表面板缺席。

⚠️ **可靠性标注**:立绘库 ``cw_character_avatar``(官方 plaza 烘焙)实测可用 —— D-22
(手采库时代)有角色槽 6/6 命中空槽不误;切 plaza 库时 A/B 交叉核对持平(14 vs 15,一致 13);实机对局实证:
plaza 烘焙立绘库经备战执行面身份链 live 验证通过(该执行面已停用)。消费方据该字段时仍知其 SIFT 来源(非 OCR),供智能体交叉验证而非盲信
(证据链见 ``currency_war_char_id`` docstring)。
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, replace
from typing import TYPE_CHECKING

import cv2
import numpy as np

from one_dragon.base.geometry.rectangle import Rect
from one_dragon.base.screen.screen_recognizer import ScreenRecognizer
from one_dragon.utils import cv2_utils
from one_dragon.utils.file_utils import get_project_root
from one_dragon.utils.log_utils import log
from sr_od.application.currency_war.data.cw_equipment_data import get_equip
from sr_od.application.currency_war.kernel.cw_bond_equips import _recount_board
from sr_od.application.currency_war.kernel.cw_game_state import BenchView, Unit
from sr_od.application.currency_war.kernel.cw_obs_core import (
    A_PHASE,
    SCREEN_NAME,
    _area_rect,
    _ocr,
)
from sr_od.application.currency_war.obs.cw_aura_cursor import (
    read_front_aura_slot,
)
from sr_od.application.currency_war.obs.cw_equipment import (
    ensure_equip_sift_templates,
    ensure_equip_tm_templates,
    read_equips_cached,
)
from sr_od.application.currency_war.obs.cw_identity_obs import (
    ensure_portrait_templates,
    read_armory_boxes,
    read_bench_view,
    read_deployed_rows,
    read_ore_sights,
    read_row_equipped,
)
from sr_od.application.currency_war.obs.cw_observation import (
    parse_phase_round_text,
    phase_blob_from_tokens,
    phase_round_in_range,
    read_deploy_cap,
    read_deployed_count,
    read_gold,
    read_hp_opt,  # r317:模块级(monkeypatch 打桩按模块属性)
    read_level,
    read_level_up_cost,
    read_streak,
)
from sr_od.application.currency_war.obs.cw_synthesis_overlay_obs import (
    CANCEL_TEMPLATE_DIR,
    OK_TEMPLATE_DIR,
    STATE_ABSENT,
    STATE_PRESENT,
    read_synthesis_overlay,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.screen.screen_info import ScreenInfo
    from sr_od.context.sr_context import SrContext


def _read_phase_round_pure(ctx: SrContext, screen: MatLike) -> tuple[int, int] | None:
    """位面 + 轮次(**纯读**):顶栏「X-Y」(如 "1-3" = 位面1 第3轮);读不到 → None。

    与 ``cw_observation.read_phase_round`` 共享解析纯函数
    (func:`cw_observation.parse_phase_round_text` +
    :func:`cw_observation.phase_round_in_range`,同正则同值域单一源;
    工具态 ``round_caps`` 恒 None → cap 回退默认长度
    P1=9,「1-10」断言对本工具面不作要求,修饰局真值由场字段/台账
    承载),但**去掉**模块全局 ``_last_phase_round`` 的写 / 读
    (并发安全:recognizer 不得与运行中 operation 竞争该全局)。
    与流程侧同一口径:读数只认带短横线的完整「X-Y」或「第X位面」,不做数字回退;
    记号进拼接前经 ``cw_observation.phase_blob_from_tokens`` 剔除杂散小记号。
    读不到时返 None(不伪造 (1,1) 兜底)。

    Args:
        ctx: 运行上下文(经 ``cw_obs_core._area_rect`` / ``_ocr`` 读 ``区域-阶段`` area)。
        screen: 备战画面截图。

    Returns:
        ``(plane, round_num)``;OCR 读不到/值域外返 None。
    """
    blob = phase_blob_from_tokens(_ocr(ctx, screen, _area_rect(ctx, A_PHASE)))
    cand = parse_phase_round_text(blob)
    if cand is not None and phase_round_in_range(cand):
        return cand
    return None


@dataclass
class _BattlePrepState:
    """备战画面领域事实(组装后 ``asdict()`` 转 dict 回传;类型化单一真相源)。

    字段类型对齐各 reader 的返回类型(gold/hp 有安全默认故非 Optional;phase/deploy/streak 读不到为 None)。
    bench 复用状态容器形状(BenchView);front_line/back_line = 全槽显式数组(元素
    :func:`_deploy_slot_dict` 形态,kind/slot/unit——同构先例 BenchSlot,空槽显式;
    用户裁定 2026-11-28),不另建模型;阵营不入形状(消费点经注册表按 char_id 派生)。
    """

    gold: int                       # 当前金币(read_gold,读不到→0,安全保守)
    phase: tuple[int, int] | None   # (位面,轮次);读不到→None(不伪造)
    hp: int | None                   # 小队剩余血量(read_hp_opt,读不到→None;r317 同源 director)
    streak: int | None              # 连胜/连败 magnitude(read_streak,读不到→None)
    deploy_count: int | None        # 团队规模占用数(read_deployed_count;常规=上阵单位数,占 2 光环持有者在场=单位数+1;读不到→None)
    deploy_cap: int | None          # deploy cap 真值(read_deploy_cap,读不到→None)
    team_size_over_cap: bool | None  # 团队规模超限态(= deploy_count > deploy_cap;任一 None→None;单帧口径,双帧采信门在 flow 层读链/出战守卫)
    level: int                      # 团队规模等级(read_level,Lv.N;cap>level=钻石/宝钻加成)
    bench_overflow: bool            # 「备战席已满」告警横幅在场(OCR;True=有未安置单位,出战被游戏忽略——flow 层 overflow_warning 同源口径)
    board: dict[str, int] | None   # 上阵羁绊计数(本帧读出的上阵行经 _recount_board 现算;上阵行没读→None;商店开着时整键省略)
    front_line: list[dict] | None  # 前排全槽显式数组(恒 4 元素,元素 {kind,slot,unit};SIFT 身份 + read_star 星级 + read_row_equipped 装备按槽注入;templates 未加载→None)
    back_line: list[dict] | None   # 后排全槽显式数组(N 元素 = select_back_layout 布局档位数;布局未知→None;同 front_line 元素形态)
    bench: BenchView | None        # 备战席状态容器视图(read_bench_view SIFT 直产;slots=9 槽 BenchSlot,占位物品 kind 细分;备战席无 below icon→unit equips 恒 [];空读→None)
    owned_equips: list[dict] | None      # 右侧 owned 装备栏(read_equips_cached 逐格分类;元素 {name,category,cx,cy,inliers};category 工具/特殊=消耗品,其余简易/进阶/...=装备;空→None;templates 未加载→None)
    armory_boxes: list[dict] | None      # 备战栏武装箱槽位(read_armory_boxes TM 三模板分型;元素 {slot,name,cx,cy};晶矿开箱掉箱占席,点「开启」腾槽;空→None;首见机制)
    aura_slot: int | None                # 前排主角光环光标槽位(read_front_aura_slot 带内 TM;光环归属可视标记,1 基前排物理槽;未命中→None)
    reward_ores: list[dict] | None    # 奖励面板晶矿(read_ore_sights 多尺度模板匹配;元素 {color,cx,cy,r};color gold/blue/gray;采晶矿开启入账,角色/箱占席;空→None;首见机制)
    rail_shop: dict | None           # 银轨商店入口域(_read_rail_shop;{present,cx,cy,open_cx,open_cy,balance,buyable};模板/画面档缺失→None 整键;两态都返回,见 PREP_EXTRAS_DOC)
    moon_game: dict | None           # 幻月游戏面板域(_read_moon_game;{present,cx,cy,level};模板/画面档缺失→None 整键;只覆盖已采样的【愿力】规则面板,见 PREP_EXTRAS_DOC)
    elation_banner: dict | None      # 欢愉横幅域(_read_elation_banner;{present,cx,cy};模板/画面档缺失→None 整键;两态都返回,见 PREP_EXTRAS_DOC)
    synthesis_overlay: dict | None   # 合成确认浮层读数(read_synthesis_overlay;{ok_xy,cancel_xy,panel_rect,inputs,product};不在场→None;开商店画面与读不准的帧整键省略,见 PREP_EXTRAS_DOC)


def _deploy_slot_dict(slot: int, unit: Unit | None) -> dict:
    """上阵行单槽 extras 元素 → ``{kind, slot, unit}``(全槽显式数组的元素构造单一源)。

    - ``slot`` = [索引定义] 排内 1 基画面槽号(前排 1..4 / 后排 1..布局档位数,
      坐标系 = 画面物理槽位;写入端 = read_prep_extras 全槽数组构造,恒在场);
    - ``unit`` = Unit 经 ``asdict``(char_id/star/equips/uid)或 None;
    - ``kind`` = 'unit'/'empty'(同构先例 BenchSlot.kind;空槽 unit=None 显式在场)。
    """
    return {'kind': ('unit' if unit is not None else 'empty'),
            'slot': int(slot),
            'unit': (asdict(unit) if unit is not None else None)}


def _read_xp_progress(ctx: SrContext, screen: MatLike) -> tuple[int, int] | None:
    """经验面板「N/M」进度(纯读):N=当前档已攒经验,M=升下一级所需;读不到 → None。

    v4.7 实测样本:Lv.4 档「2/6」、Lv.5 档「0/16」(数值随档位增长)。
    area = ``文本-升级所需经验``;读不到 / 解析失败返 None(不伪造)。
    """
    rect = _area_rect(ctx, '文本-升级所需经验')
    if rect is None:
        return None
    blob = ''.join(r.data for r in _ocr(ctx, screen, rect))
    m = re.search(r'(\d+)\s*/\s*(\d+)', blob)
    if m is None:
        return None
    return int(m.group(1)), int(m.group(2))


# ===== 左侧上下文入口浮动面板:锚相对读数(rail_shop / moon_game)=====

# 列车图案 TM 匹配阈值(与画面档「标识-银轨商店列车图案」template_match_threshold
# 同口径),配合多尺度扫描(:data:`_BANNER_TM_SCALES`)使用。分离度(带
# (325,250,500,480),多尺度口径,存档帧族 + 欢愉横幅插入局实测):备战态命中
# 0.86-0.99;商店未开张帧(开拓银轨<2)最高 0.26;开拓商店面板开启帧 0.53(面板
# 盖住横幅、仅左缘窄条露出——该画面不产 extras,识别面无消费,阈值仍留 0.17 余量)。
# 标定与回归:测试仓 test_battle_prep_recognizer.py。
_RAIL_TRAIN_TM_THR: float = 0.7

# 左侧横幅/面板图案 TM 多尺度扫描档:图案渲染尺度有局间微变(列车图案跨局曾因
# 约 2% 尺度差掉 0.16 分;欢愉横幅插入局固定尺度实测掉到 0.68 < 阈值、1.04 档恢复
# 0.88),固定单尺度压线不可靠 → 带内全搜 + 多尺度取最高分。扫描序 = 元组序,
# 同分取先到档;当前消费方 = 列车图案 / 欢愉横幅图案(幻月面板仍单尺度,其分离度
# 标定是单尺度口径,切换需重标,见 :data:`_MOON_PANEL_TM_THR` 注释)。
_BANNER_TM_SCALES: tuple[float, ...] = (0.94, 0.96, 0.98, 1.0, 1.02, 1.04, 1.06)

# 幻月面板图案 TM 匹配阈值(与画面档「标识-幻月游戏面板图案」template_match_threshold
# 同口径)。分离度(搜索带 (325,170,530,480) 备战族存档帧实测):面板在场帧命中 1.0;
# 面板不在场的存档帧带内最高 0.412。余量取法同列车图案:图案渲染尺度有局间微变
# (列车图案跨局因约 2% 尺度差掉过 0.16 分),阈值压在 0.7 给尺度差留头。
# 标定与回归:测试仓 test_battle_prep_recognizer.py。
_MOON_PANEL_TM_THR: float = 0.7

# 锚相对偏移带 (dx1, dy1, dx2, dy2):OCR 搜索框 = [ax+dx1, ay+dy1, ax+dx2, ay+dy2],
# (ax, ay) = 面板左段图案的模板匹配中心(1080p 绝对坐标,执行期现读)。
# 标定口径:各文字行外接框相对锚中心的偏移,在「横幅单独在场」(存档帧 rail_badge_*_r4)
# 与「幻月面板压在横幅上方」(存档帧 幻月愿力面板-银轨横幅同屏)两种堆叠布局下一致
# (差 ≤2px),故偏移写死、搜索框跟锚走;两种布局之外的堆叠(如幻月面板在横幅下方)
# 未采样,靠锚相对自然覆盖但无回归帧。

# 横幅「打开商店 ×N」OCR 搜索带,相对**列车图案锚中心**;**先裁后 OCR**(crop_first=
# True:全图识别路径漏检小字行,先裁路径可读——余额读数的生面前提;弃 OCR 缓存,
# 本域每帧恰一次横幅 OCR,可接受)。四界都落在相邻元素之间:dx1 = +80 在列车图案
# 右缘(+64 ~ +73)与「打开商店」行左缘(+89)之间——含图案的宽带实测漏检余额小字行;
# dx2 = +200 在「打开商店」行右缘(+180)之外;dy1 = -32 在上方幻月面板「等级」行底
# (-40)与「打开商店」行顶(-23)之间;dy2 = +35 在「×N」行底(+25)与下方「有商品
# 可购买」胶囊顶(+41)之间。
_RAIL_BANNER_OFF: tuple[int, int, int, int] = (80, -32, 200, 35)

# 「有商品可购买」胶囊条 OCR 搜索带,相对**列车图案锚中心**。胶囊紧贴横幅下方(实测
# 胶囊顶在横幅下沿之下 3~10 像素),横幅浮到哪胶囊跟到哪。dx1 = -45 / dx2 = +140 罩住
# 胶囊文字行 x -35 ~ +122 并留余量;dy1 = +36 让横幅自己的「×N」行(底 +25)不进带;
# dy2 = +80 在胶囊行底(+71)之外。
_RAIL_CAPSULE_OFF: tuple[int, int, int, int] = (-45, 36, 140, 80)

# 幻月面板「等级 N/M」OCR 过滤带,相对**幻月面板图案锚中心**;走全图 OCR 缓存按带过滤
# (crop_first=False,零额外识别),不先裁:先裁路径上该行细笔画的数字会掉(实测紧带先裁
# 把一行拆成「等级」「0/18」、首位数字丢失,读出看似合法的错值),全图路径整行读出。
# 四界只做过滤用:dx1 = +60 在面板图案右缘(+52)与文字行左缘(+70)之间;
# dx2 = +185 在文字行右缘(+169)之外;dy1 = +4 / dy2 = +42 罩住文字行 y +15 ~ +35,
# dy2 同时停在压在其下的横幅上沿(+44)之前,横幅「打开商店」行不进带。
# 只有「幻月面板压在横幅上方」一种布局的单帧样本。
_MOON_LEVEL_OFF: tuple[int, int, int, int] = (60, 4, 185, 42)

# 欢愉横幅图案 TM 匹配阈值(与画面档「标识-欢愉横幅图案」template_match_threshold
# 同口径;多尺度口径同 :data:`_BANNER_TM_SCALES`)。分离度(搜索带 (325,170,530,480),
# RGB 双侧灰,存档帧族 + 欢愉在场帧实测):在场帧命中 1.0;不在场帧最高 0.523
# (含幻月面板 / 列车图案同带的各布局帧)。阈值余量取法同列车图案。
# 标定与回归:测试仓 test_battle_prep_recognizer.py。
_ELATION_BANNER_TM_THR: float = 0.7

_rail_train_gray: MatLike | None = None
_rail_train_loaded: bool = False


def _get_rail_train_gray() -> MatLike | None:
    """加载银轨商店横幅列车图案 TM 模板灰度图(模块级缓存,幂等,缺文件 → None)。

    模板 = 实帧裁片 128×62 列车图案(assets/template/cw_rail_shop_train/
    cw_rail_shop_train/raw.webp,与画面档「标识-银轨商店列车图案」template_id 同源)。加载手法同
    func:`cw_identity_obs._get_bookcard_gray`(并发安全:模块级只读模板缓存)。
    """
    global _rail_train_gray, _rail_train_loaded
    if not _rail_train_loaded:
        _rail_train_loaded = True
        p = (get_project_root() / 'assets' / 'template'
             / 'cw_rail_shop_train' / 'cw_rail_shop_train' / 'raw.webp')
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR) if p.is_file() else None
        _rail_train_gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None else None
    return _rail_train_gray


_moon_panel_gray: MatLike | None = None
_moon_panel_loaded: bool = False


def _get_moon_panel_gray() -> MatLike | None:
    """加载幻月面板图案 TM 模板灰度图(模块级缓存,幂等,缺文件 → None)。

    模板 = 实帧裁片 104×52 面板左段小生物图案(assets/template/cw_moon_game_panel/
    cw_moon_game_panel/raw.webp,与画面档「标识-幻月游戏面板图案」template_id 同源)。
    读入走 ``cv2_utils.read_image``(RGB 口径),与传入的画面帧同口径转灰度。
    缓存写法同 :func:`_get_rail_train_gray`(并发安全:模块级只读模板缓存)。
    """
    global _moon_panel_gray, _moon_panel_loaded
    if not _moon_panel_loaded:
        _moon_panel_loaded = True
        p = (get_project_root() / 'assets' / 'template'
             / 'cw_moon_game_panel' / 'cw_moon_game_panel' / 'raw.webp')
        img = cv2_utils.read_image(str(p))
        _moon_panel_gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY) if img is not None else None
    return _moon_panel_gray


_elation_banner_gray: MatLike | None = None
_elation_banner_loaded: bool = False


def _get_elation_banner_gray() -> MatLike | None:
    """加载欢愉横幅图案 TM 模板灰度图(模块级缓存,幂等,缺文件 → None)。

    模板 = 实帧裁片 118×54 红面具脸图案(assets/template/cw_elation_banner/
    cw_elation_banner/raw.webp,与画面档「标识-欢愉横幅图案」template_id 同源)。
    读入走 ``cv2_utils.read_image``(RGB 口径),与传入的画面帧同口径转灰度。
    缓存写法同 :func:`_get_moon_panel_gray`(并发安全:模块级只读模板缓存)。
    """
    global _elation_banner_gray, _elation_banner_loaded
    if not _elation_banner_loaded:
        _elation_banner_loaded = True
        p = (get_project_root() / 'assets' / 'template'
             / 'cw_elation_banner' / 'cw_elation_banner' / 'raw.webp')
        img = cv2_utils.read_image(str(p))
        _elation_banner_gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY) if img is not None else None
    return _elation_banner_gray


def anchor_relative_rect(ax: int, ay: int,
                         off: tuple[int, int, int, int]) -> Rect:
    """锚中心 + 相对偏移 → OCR 搜索框(1080p 绝对坐标;纯函数,离线可测)。

    Args:
        ax: 锚中心 x(1080p 绝对坐标;锚 = 面板左段图案的模板匹配中心,执行期现读)。
        ay: 锚中心 y(坐标系同 ax)。
        off: (dx1, dy1, dx2, dy2),搜索框 = [ax+dx1, ay+dy1, ax+dx2, ay+dy2]。

    Returns:
        搜索框;四边夹到 1080p 画面内(搜索框越界时先裁路径会裁出错区域)。
    """
    return Rect(max(0, ax + off[0]), max(0, ay + off[1]),
                min(1920, ax + off[2]), min(1080, ay + off[3]))


def find_tm_multiscale(crop: MatLike, tm: MatLike,
                       scales: tuple[float, ...]) -> tuple[float, int, int] | None:
    """带内裁片 × 模板多尺度 TM 全搜 → ``(score, cx, cy)``(crop 内坐标系)| None。

    纯函数,离线可测;分数取全档最高,同分取先扫描到档(= ``scales`` 元组序)。
    ``cx/cy`` = 命中档模板中心在 crop 内的坐标;1.0 档直接用原模板(等尺寸
    resize 是恒等变换);全档都裁不下(裁片小于该档模板)→ None。
    """
    best: tuple[float, int, int] | None = None
    for s in scales:
        if s == 1.0:
            t = tm
        else:
            t = cv2.resize(tm, (max(8, int(tm.shape[1] * s)),
                                max(8, int(tm.shape[0] * s))),
                           interpolation=cv2.INTER_AREA)
        if crop.shape[0] < t.shape[0] or crop.shape[1] < t.shape[1]:
            continue
        _, max_val, _, max_loc = cv2.minMaxLoc(
            cv2.matchTemplate(crop, t, cv2.TM_CCOEFF_NORMED))
        if best is None or max_val > best[0]:
            best = (max_val, max_loc[0] + t.shape[1] // 2, max_loc[1] + t.shape[0] // 2)
    return best


def find_rail_shop_train(screen: MatLike, rect: Rect) -> tuple[float, int, int] | None:
    """纯 CV 核心:列车图案带内多尺度 TM 匹配 → ``(score, cx, cy)`` | None(离线可测,无 ctx 依赖)。

    横幅(入口按钮区)左段的列车图案 = 静态渲染图形,作**在场识别锚**;横幅 y 随局
    浮动 → 识别必须带内全搜而非定点(搜索域 = 画面档「标识-银轨商店列车图案」带状
    pc_rect),图案渲染尺度局间微变 → 多尺度扫描(:data:`_BANNER_TM_SCALES`)取
    最高分。命中判定 score ≥ ``_RAIL_TRAIN_TM_THR``(与画面档阈值同口径);
    cx/cy = 匹配中心(1080p 绝对坐标,**在场定位用,不是点击点**——开店点击 =
    「打开商店」文本锚,见 :func:`parse_rail_shop_banner`;菱形徽记锚定羁绊面板行、
    位置浮动,不可当开店锚);同时是横幅文字带 / 胶囊带锚相对偏移的基准点
    (:func:`anchor_relative_rect`)。
    灰度转换与模板加载同 func:`cw_identity_obs.find_bookcards` 手法
    (模板与画面同权重转灰度,相对匹配一致)。
    """
    tm = _get_rail_train_gray()
    if tm is None:
        return None
    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    crop = gray[rect.y1:rect.y2, rect.x1:rect.x2]
    best = find_tm_multiscale(crop, tm, _BANNER_TM_SCALES)
    if best is None or best[0] < _RAIL_TRAIN_TM_THR:
        return None
    return (best[0], rect.x1 + best[1], rect.y1 + best[2])


def find_moon_game_panel(screen: MatLike, rect: Rect) -> tuple[float, int, int] | None:
    """纯 CV 核心:幻月面板图案带内 TM 匹配 → ``(score, cx, cy)`` | None(离线可测,无 ctx 依赖)。

    通道口径:输入 ``screen`` 为 RGB 三通道帧(框架截图口径),不产出图像。
    面板左段的小生物图案 = 静态渲染图形,作**在场识别锚**;面板 y 随羁绊面板布局
    浮动 → 带内全搜而非定点(搜索域 = 画面档「标识-幻月游戏面板图案」带状 pc_rect)。
    命中判定 score ≥ ``_MOON_PANEL_TM_THR``(与画面档阈值同口径);
    cx/cy = 匹配中心(1080p 绝对坐标,**在场定位用,不是点击点**;面板的点击行为
    未建档),同时是「等级」文字带锚相对偏移的基准点(:func:`anchor_relative_rect`)。
    模板与画面同按 RGB 转灰度(:func:`_get_moon_panel_gray`),两侧权重一致。
    """
    tm = _get_moon_panel_gray()
    if tm is None:
        return None
    gray = cv2.cvtColor(screen, cv2.COLOR_RGB2GRAY)
    crop = gray[rect.y1:rect.y2, rect.x1:rect.x2]
    if crop.shape[0] < tm.shape[0] or crop.shape[1] < tm.shape[1]:
        return None
    _, max_val, _, max_loc = cv2.minMaxLoc(
        cv2.matchTemplate(crop, tm, cv2.TM_CCOEFF_NORMED))
    if max_val < _MOON_PANEL_TM_THR:
        return None
    return (max_val, rect.x1 + max_loc[0] + tm.shape[1] // 2,
            rect.y1 + max_loc[1] + tm.shape[0] // 2)


def parse_rail_shop_banner(results: list) -> tuple[int | None, int | None, int | None]:
    """横幅带 OCR 结果 → ``(balance, open_cx, open_cy)``(纯函数,离线可测)。

    ``results`` 元素需有 ``data`` 与 ``center`` 属性(框架 :class:`OcrMatchResult`
    即满足;单测以同属性对象构造)。锚 = 「打开商店」文本条目:

    - ``open_cx/open_cy`` = 锚条目 bbox 中心(1080p 绝对坐标)= **开店点击点**
      (横幅 = 入口按钮区,点文本即开面板);
    - ``balance`` = 锚条目自带数字;两行渲染(「打开商店」/「×N」分行)时取锚后
      第一条数字。

    无锚(横幅不在场;商店面板开启态横幅被面板盖住)→ ``(None, None, None)``
    (正确降级,不伪造);锚在场但数字缺失 → ``(None, open_cx, open_cy)``
    (点击点与余额独立降级)。
    """
    for i, r in enumerate(results):
        if '打开商店' not in (r.data or ''):
            continue
        c = r.center
        m = re.search(r'\d+', r.data)
        if m is not None:
            return int(m.group()), c.x, c.y
        for r2 in results[i + 1:]:
            m = re.search(r'\d+', r2.data or '')
            if m is not None:
                return int(m.group()), c.x, c.y
        return None, c.x, c.y
    return None, None, None


def _parse_rail_shop_buyable(texts: list[str]) -> bool | None:
    """胶囊带 OCR 文本 → 「有商品可购买」胶囊在场性:True = 读到;None = 带内未读到。

    ⚠️ 游戏语义未收敛 —— 本字段只管如实回报胶囊在场性,现假设 = 商品池刚刷新出
    余额可负担的新商品;已实测否定「恒定可负担指示」口径(同局多帧在场/缺席与
    余额-可负担性不相关),待采样收敛,消费方勿当「现在买得起」用。
    False 不产出 —— 「确无胶囊」与「OCR 失读」在带内 OCR 层面不可区分,
    统一返 None 交消费方按「未知」处理(宁缺勿造,同 phase 读不到→None 口径)。
    """
    for t in texts:
        if '有商品可购买' in t:
            return True
    return None


def parse_moon_game_level(texts: list[str]) -> tuple[int, int] | None:
    """幻月面板「等级」文字带 OCR 文本 → ``(N, M)``(纯函数,离线可测);读不到 → None。

    ``texts`` = 锚相对「等级」带过滤出的全图 OCR 文本(带内唯一文本源即「等级N/M」一行)。
    只认「数字/数字」形态的条目,取第一条;没有 → None(不伪造、不拿单个数字顶替)。
    """
    for t in texts:
        m = re.search(r'(\d+)\s*/\s*(\d+)', t or '')
        if m is not None:
            return int(m.group(1)), int(m.group(2))
    return None


def _read_rail_shop(ctx: SrContext, screen: MatLike) -> dict | None:
    """银轨商店入口域(纯读)→ dict {present, cx, cy, open_cx, open_cy, balance, buyable} | None。

    - 模板 / 画面档缺失 → None(整键,同「templates 未加载→None」惯例);
    - 列车图案未命中(present=False)→ 其余字段恒 None:横幅与胶囊是入口在场态
      的配套指示(商店未开张时一并缺席),入口不在场短路两次 OCR,
      也避免「present=False 但 balance 有值」的矛盾态;
    - 横幅文字带 / 胶囊带按列车图案锚中心取锚相对偏移带
      (:data:`_RAIL_BANNER_OFF` / :data:`_RAIL_CAPSULE_OFF`),横幅浮到哪读到哪;
    - balance/open_cx/open_cy:商店面板开启态横幅被面板盖住 → 带内 OCR 无锚 →
      None(正确降级);
    - 列车图案纯 CV 核心与横幅/胶囊解析纯函数离线可测;锚相对带的端到端 OCR 读数
      在存档帧上回归(测试仓 ``test_battle_prep_recognizer.py``)。
    """
    if _get_rail_train_gray() is None:
        return None
    train_rect = _area_rect(ctx, '标识-银轨商店列车图案')
    if train_rect is None:
        return None
    hit = find_rail_shop_train(screen, train_rect)
    if hit is None:
        return {'present': False, 'cx': None, 'cy': None,
                'open_cx': None, 'open_cy': None,
                'balance': None, 'buyable': None}
    _, cx, cy = hit
    balance, open_cx, open_cy = parse_rail_shop_banner(
        _ocr(ctx, screen, anchor_relative_rect(cx, cy, _RAIL_BANNER_OFF), crop_first=True))
    buyable = _parse_rail_shop_buyable(
        [r.data or '' for r in _ocr(ctx, screen, anchor_relative_rect(cx, cy, _RAIL_CAPSULE_OFF))])
    return {'present': True, 'cx': cx, 'cy': cy,
            'open_cx': open_cx, 'open_cy': open_cy,
            'balance': balance, 'buyable': buyable}


def _read_moon_game(ctx: SrContext, screen: MatLike) -> dict | None:
    """幻月游戏面板域(纯读)→ dict {present, cx, cy, level} | None。

    - 模板 / 画面档缺失 → None(整键,同 :func:`_read_rail_shop` 惯例);
    - 面板图案未命中(present=False)→ 其余字段恒 None(入口不在场短路 OCR);
    - level:「等级 N/M」文字带按面板图案锚中心取锚相对偏移带
      (:data:`_MOON_LEVEL_OFF`);OCR 读不到 → None —— 锚在场与读数独立降级,
      不拿锚在场顶替读数。
    """
    if _get_moon_panel_gray() is None:
        return None
    panel_rect = _area_rect(ctx, '标识-幻月游戏面板图案')
    if panel_rect is None:
        return None
    hit = find_moon_game_panel(screen, panel_rect)
    if hit is None:
        return {'present': False, 'cx': None, 'cy': None, 'level': None}
    _, cx, cy = hit
    level = parse_moon_game_level(
        [r.data or '' for r in _ocr(ctx, screen, anchor_relative_rect(cx, cy, _MOON_LEVEL_OFF))])
    return {'present': True, 'cx': cx, 'cy': cy, 'level': level}


def find_elation_banner(screen: MatLike, rect: Rect) -> tuple[float, int, int] | None:
    """纯 CV 核心:欢愉横幅图案带内多尺度 TM 匹配 → ``(score, cx, cy)`` | None(离线可测,无 ctx 依赖)。

    通道口径:输入 ``screen`` 为 RGB 三通道帧(框架截图口径),不产出图像。
    横幅左段的红面具脸图案 = 静态渲染图形,作**在场识别锚**;横幅 y 随左栏横幅堆
    浮动(幻月面板 / 银轨横幅在不在场决定它的落点)→ 带内全搜而非定点(搜索域 =
    画面档「标识-欢愉横幅图案」带状 pc_rect,与幻月面板图案同带),图案渲染尺度
    局间微变 → 多尺度扫描(:data:`_BANNER_TM_SCALES`)取最高分。
    命中判定 score ≥ ``_ELATION_BANNER_TM_THR``(与画面档阈值同口径);
    cx/cy = 匹配中心(1080p 绝对坐标,**在场定位用,不是点击点**;横幅的点击行为
    未建档)。模板与画面同按 RGB 转灰度(:func:`_get_elation_banner_gray`),
    两侧权重一致。
    """
    tm = _get_elation_banner_gray()
    if tm is None:
        return None
    gray = cv2.cvtColor(screen, cv2.COLOR_RGB2GRAY)
    crop = gray[rect.y1:rect.y2, rect.x1:rect.x2]
    best = find_tm_multiscale(crop, tm, _BANNER_TM_SCALES)
    if best is None or best[0] < _ELATION_BANNER_TM_THR:
        return None
    return (best[0], rect.x1 + best[1], rect.y1 + best[2])


def _read_elation_banner(ctx: SrContext, screen: MatLike) -> dict | None:
    """欢愉横幅域(纯读)→ dict {present, cx, cy} | None。

    - 模板 / 画面档缺失 → None(整键,同 :func:`_read_rail_shop` 惯例);
    - 图案未命中(present=False)→ 其余字段恒 None(横幅不在场短路);
    - 出现条件(用户口述,待实机复核):激活羁绊「欢愉」(3 档)后,横幅出现在
      左栏横幅堆中部(幻月面板之下、开拓银轨横幅之上)。
    """
    if _get_elation_banner_gray() is None:
        return None
    rect = _area_rect(ctx, '标识-欢愉横幅图案')
    if rect is None:
        return None
    hit = find_elation_banner(screen, rect)
    if hit is None:
        return {'present': False, 'cx': None, 'cy': None}
    _, cx, cy = hit
    return {'present': True, 'cx': cx, 'cy': cy}


def read_prep_extras(ctx: SrContext, image: MatLike,
                     full_read: bool = True) -> dict:
    """备战画面领域事实读取(**备战 / 备战-开商店两识别器共用**)。

    并发安全同模块 docstring:纯读(不写 self. / 全局 / session);
    装备立绘模板经 ensure_* 幂等加载。读不到的字段 None(不伪造)。

    :param full_read: 是否做完整读(含部署行/血量/晶矿/右侧装备栏)。开商店画面传
        False——商店牌行盖住部署计数与血量、面板遮挡使立绘与晶矿识别
        不可靠(实机:行读恒缺/残缺,晶矿检出全是商品图标误报),这些字段
        **整键省略**(键不出现,与「读到空」区分;用户裁定:不识别的字段
        不该出现在返回里),要完整读数用备战画面(收店后);跳过还省 SIFT 开销。
        右侧装备栏与合成确认浮层在商店开着时**不读**(用户裁定:商店开的
        画面不识别右侧装备),同样整键省略。

    Returns:
        dict(full_read=True 时键集 = ``PREP_EXTRAS_DOC`` 的例外只有一处:
        合成确认浮层的按钮候选配不成对或有歧义时 ``synthesis_overlay`` 省略;
        开商店画面省略 front_line/back_line/deploy_count/deploy_cap/
        team_size_over_cap/hp/reward_ores/owned_equips 等遮挡不可靠键,
        开商店识别器在此基础上叠加 shop_cards / refresh_probs)。
    """
    omit_keys = frozenset() if full_read else frozenset({
        'front_line', 'back_line', 'board', 'deploy_count', 'deploy_cap',
        'team_size_over_cap',
        'hp', 'reward_ores', 'owned_equips', 'aura_slot', 'synthesis_overlay',
    })
    # 装备(slot_idx → 装备名;先读,再注入 Unit.equips)。备战栏 below 不读(未上阵无 icon,机制恒空,
    # 读只产假 MISS 噪声 — 某模板 val 0.55-0.56,shot miss_slot5 实证无 icon)。
    phase0 = _read_phase_round_pure(ctx, image)
    level0 = read_level(ctx, image, phase0[0], phase0[1]) if phase0 else read_level(ctx, image, 0, 0)
    front_equips: dict = {}
    back_equips: dict = {}
    _back_n = None
    if full_read:
        # 后排装备槽按 cap 差公式选档(口述「后台格数=6+(cap−level)」;
        # 旧 level 驱动已废)。已建档 6/7/8/9 直读,>9 域外保守 8 格超集(覆盖式保留证据在 select_back_layout)。
        from sr_od.application.currency_war.obs.cw_back_layout import (
            select_back_layout as _sel_bl,
        )
        _back_n, _back_pfx = _sel_bl(ctx, image, level=level0)
    templates = ensure_portrait_templates(ctx)  # 幂等加载缓存(并发安全,同 ensure_equip_tm_templates);bench 读也依赖
    equip_grays = ensure_equip_tm_templates(ctx)
    if full_read and equip_grays is not None:
        front_equips = read_row_equipped(ctx, image, equip_grays, '前排', 4)
        # 布局未知态(15 号稿 §3.2④,select_back_layout 返 (None,''))→ 后排
        # equips 空 dict(纯读面,跳过即正确;JSONL 保留证据在 resolve 侧)。
        back_equips = (read_row_equipped(ctx, image, equip_grays, _back_pfx, _back_n)
                       if _back_n else {})
    # 角色直产状态容器形状(read_deployed_rows 已按排分域);只补 equips
    #(按 slot 对齐注入;Unit frozen → replace 新构造)。
    front_line: list[dict] | None = None
    back_line: list[dict] | None = None
    board: dict[str, int] | None = None
    bench: BenchView | None = None
    if full_read and templates is not None:
        front_hits, back_hits = read_deployed_rows(ctx, image, templates, level=level0)
        # extras 行 = 全槽显式数组(用户裁定 2026-11-28;同构先例 = BenchSlot
        # kind/slot/unit):Unit 槽位不存(kernel 设计,位置由子表下标派生),
        # extras 行此前是压缩 list,有缺口的排「列表下标 ≠ 画面槽号」(实机:
        # 佩佩占后排槽 7 = 旧形态列表第 4 位,歧义);空槽显式 kind='empty'
        # 后下标即槽号。状态容器 DeployedView(Unit|None 全槽)不动——已核实
        # 状态写入不走 extras 行,本形态只属观察读出面。
        front_units = {s: replace(u, equips=front_equips.get(s, []))
                       for s, u in front_hits}
        back_units = {s: replace(u, equips=back_equips.get(s, []))
                      for s, u in back_hits}
        front_line = [_deploy_slot_dict(s, front_units.get(s)) for s in range(1, 5)]
        # 后排档位数 = select_back_layout 布局选档产物;布局未知态(_back_n
        # None)整键 None 维持现状,不硬编数组。
        if _back_n:
            back_line = [_deploy_slot_dict(s, back_units.get(s))
                         for s in range(1, _back_n + 1)]
        # 羁绊计数 = 这一帧读出的上阵行现算(全项目唯一算法,与状态容器的 board 同源;
        # 输入是不截断的前排 + 后排,装备按槽注入后的行,装备授予的羁绊才计得进去;
        # 从识别 hit 元组现算,不从包装后数组过滤凑数,单位集合与旧实现完全一致)。
        # 前排空、后排有时照常算:判「读没读」用上面的条件,不看行是不是 None。
        board = _recount_board(list(front_units.values()) + list(back_units.values()))
    if templates is not None:
        _bv = read_bench_view(ctx, image, templates)
        # 备战席无 below icon → unit equips 保持 [];空读(零占用)→ None
        bench = (_bv if (_bv is not None
                         and any(s.kind != 'empty' for s in _bv.slots)) else None)
    # owned 装备栏(右侧 区域-道具装备,read_equips_cached 逐格分类:先认「装备追踪中」标签选网格;
    # 装备+消耗品混排,返名+位置,category 区分装备 vs 消耗品)
    # 前置契约:本 reader 仅在备战族画面识别命中后生成 extras,
    # 输入帧已是干净备战(非干净不识别的判定在外层建档识别),read_equips_cached 无画面守卫。
    # 商店开着时不读(full_read=False):用户裁定商店开的画面不识别右侧装备,与同函数里
    # 部署行装备的既有写法一致。owned_equips 保持 None,该键由下方省略集删掉——返回的
    # 键集与各键取值不变,变的只是不再做这次读取。
    sift_templates = ensure_equip_sift_templates(ctx)
    owned_equips: list[dict] | None = None
    if full_read and sift_templates is not None:
        _owned: list[dict] = []
        for eq_name, eq_pos, eq_inliers in read_equips_cached(ctx, image, sift_templates):
            eq_info = get_equip(eq_name)
            _owned.append({
                'name': eq_name,
                'category': eq_info.category if eq_info is not None else '',
                'cx': eq_pos[0],
                'cy': eq_pos[1],
                'inliers': eq_inliers,
            })
        owned_equips = _owned or None
    # 合成确认浮层(备战画面的子态,位置在右侧装备栏内):商店开着时不识别
    # (full_read=False),该键进上方省略集。识别是纯读;入参缺失(按钮模板或
    # 搜索矩形取不到)时 read_synthesis_overlay 抛异常而不是判「不在场」,由后端
    # 入口兜成 extras=None——判成不在场的话,调用方会以为可以照常点击。
    synthesis_overlay: dict | None = None
    overlay_unreadable = False
    if full_read:
        _overlay = read_synthesis_overlay(
            image,
            ctx.template_loader.get_template(OK_TEMPLATE_DIR, OK_TEMPLATE_DIR),
            ctx.template_loader.get_template(CANCEL_TEMPLATE_DIR, CANCEL_TEMPLATE_DIR),
            _area_rect(ctx, '区域-道具装备'),
            equip_grays)
        if _overlay.state == STATE_PRESENT:
            synthesis_overlay = _overlay.reading
        elif _overlay.state != STATE_ABSENT:
            # 有按钮候选但配不成对 / 歧义:读不出可靠的浮层框。该键省略而不是给
            # null——null 等于告诉调用方「无浮层」。
            overlay_unreadable = True
            log.warning(f'[cw] 合成确认浮层读不准,extras 省略该键: {_overlay.candidates_detail()}')
    phase = phase0
    level = level0
    #cap>level(宝钻/钻石叠加)不再只是经济信息——它直接编码
    # 后排扩展量(口述公式 6+(cap−level)),布局选档已在函数头消费。
    # r317:read_hp 裸调用迁 read_hp_opt
    # (miss→None;与 director 同源——消掉「MCP 报 100 而
    # director gated=26」双真相)。extras 序列化 None→
    # 合法 null(backend json.dumps 预校验);extras_doc
    # 文案同步「读不到→None」。(模块级 import。)
    # 告警横幅在场 = 溢出态(有未安置单位,出战被游戏忽略;flow 层 overflow_warning
    # 同源口径,识别面 = 画面档「告警-备战席已满」OCR 区)。横幅在 y 512-555,
    # 商店牌行(y≤330)盖不住 → 备战/开商店两态都可读,不进省略清单。
    _ov_rect = _area_rect(ctx, '告警-备战席已满', '货币战争-备战')
    bench_overflow = False
    if _ov_rect is not None:
        for _r in _ocr(ctx, image, _ov_rect):
            if '备战席已满' in (_r.data or ''):
                bench_overflow = True
                break
    # 「X/Y」单读产两值(同一管线,省一次重复识别);超限键 = 占用数 > 上限
    # (任一失读 → None 不猜;单帧口径——超限态是持续态,双帧采信门在 flow 层
    # 读链 cw_observation.read_paddle_pair_confirmed / 出战守卫)。
    _paddle_x, _paddle_cap = ((read_deployed_count(ctx, image),
                               read_deploy_cap(ctx, image))
                              if full_read else (None, None))
    state = _BattlePrepState(
        bench_overflow=bench_overflow,
        gold=read_gold(ctx, image),
        phase=phase,
        hp=(None if not full_read else read_hp_opt(ctx, image)),
        streak=read_streak(ctx, image),
        deploy_count=_paddle_x,
        deploy_cap=_paddle_cap,
        team_size_over_cap=(None if _paddle_x is None or _paddle_cap is None
                            else _paddle_x > _paddle_cap),
        level=level,
        board=board,
        front_line=front_line,
        back_line=back_line,
        bench=bench,
        owned_equips=owned_equips,
        armory_boxes=([
            {'slot': idx, 'name': name, 'cx': p.x, 'cy': p.y}
            for idx, p, name in read_armory_boxes(ctx, image)
        ] or None),
        # 光环光标槽位:商店开态整键省略(同 front_line 口径,牌行盖住
        # 前排卡不可靠),full_read 才读(画面 op 观察写端同源单一实现)。
        aura_slot=(read_front_aura_slot(ctx, image) if full_read else None),
        reward_ores=([
            {'color': c, 'cx': p.x, 'cy': p.y, 'r': r} for c, p, r in read_ore_sights(ctx, image)
        ] or None) if full_read else None,
        rail_shop=_read_rail_shop(ctx, image),
        moon_game=_read_moon_game(ctx, image),
        elation_banner=_read_elation_banner(ctx, image),
        synthesis_overlay=synthesis_overlay,
    )
    data = asdict(state)
    if omit_keys:
        # 开商店画面:不可靠字段**整键省略**(不是 null)——键缺席 = 「本画面不提供」,
        # 与「读了但没读到」的语义区分开(用户裁定:不识别的字段不该出现在返回里)。
        for k in omit_keys:
            data.pop(k, None)
    if overlay_unreadable:
        # 同一个口径:本帧给不出这个读数 → 键不出现
        data.pop('synthesis_overlay', None)
    data['xp_progress'] = _read_xp_progress(ctx, image)
    data['levelup_cost'] = read_level_up_cost(ctx, image)
    return data


#: 备战族 extras 字段说明(单一源;备战识别器直接引用,开商店识别器以
#: ``{**PREP_EXTRAS_DOC, ...}`` 叠加商店域字段——键集与 read_prep_extras
#: 返回 dict 一致,加/改字段时同步)。
PREP_EXTRAS_DOC: dict[str, str] = {
    'gold': '当前金币(int;读不到→0,安全保守默认)',
    'phase': '(位面, 轮次) 二元组,如 [1,3] = 位面1 第3轮;读不到→None(不伪造)',
    'hp': '小队剩余血量(int|None;读不到→None 与 director 同源;r317)。开商店画面整键省略(计数被商店牌行盖住,收店后用备战画面取)',
    'streak': '连胜/连败 magnitude(int;读不到→None)',
    'bench_overflow': '「备战席已满」告警横幅在场(bool,OCR 直读)。True = 有未安置单位,出战会被游戏忽略(锁定)——先卖角色腾位再出战;与 flow 层 overflow_warning 同源口径;横幅在商店态也可见,两态都返回',
    'deploy_count': '团队规模占用数(int;读不到→None):常规 = 上阵单位数;带「占用2团队规模」主角光环'
                    '(如高傲巨人)且持有者在上场时 = 单位数 + 1。开商店画面整键省略(遮挡不可靠,收店后用备战画面取)'
                    '(商店牌行盖住计数,遮挡不可靠;完整读数收店后用备战画面取)',
    'deploy_cap': '部署上限真值(int;>level 表示钻石/财富宝钻加成 +1 团队槽;读不到→None)。'
                  '开商店画面整键省略(遮挡不可靠,收店后用备战画面取)(同 deploy_count)',
    'team_size_over_cap': '团队规模超限态(bool|None;= deploy_count > deploy_cap)。True = 游戏红色计数告警态:'
                          '主角光环持有者额外占用把规模顶过上限(实机样本:选「高傲巨人」后 6/5,场上仍 5 个单位),'
                          '此时点「出战」被游戏静默拒绝(无横幅无弹窗、按钮仍亮)——先让占用 ≤ 上限(撤/卖场上单位或升上限)再出战;'
                          '卖备战席角色无效(备战席不计规模)。单帧口径;任一读数 None → None。开商店画面整键省略(同 deploy_count)',
    'level': '团队规模等级 Lv.N(int;cap>level=钻石/宝钻加成)',
    'board': '上阵羁绊计数 {羁绊名: 单位数}(按本帧读出的 front_line / back_line 现算,'
             '全项目唯一算法;按上场人数数、不看星级;含后排全部格)。'
             '与 front_line 同进退:开商店画面整键省略(不读上阵行);头像模板未加载→None。'
             '两种值不全的形态:布局未知(后排格数没认出来)时只读得到前排,board 不含后排;'
             '装备模板未加载时上阵行的 equips 为空,board 不含装备授予的羁绊。'
             '供智能体交叉验证而非盲信',
    'front_line': '前排全槽显式数组(恒 4 元素,下标 = 排内画面槽号-1;元素 {kind,slot,unit}:'
                  'kind∈unit/empty,slot=排内 1 基画面槽号,unit=Unit dict {char_id,star,equips,uid}'
                  '或 null——空槽 kind=empty + unit=null 显式在场,无「列表下标 ≠ 槽号」歧义)。'
                  'SIFT 立绘识别,供智能体交叉验证而非盲信(证据链见 currency_war_char_id);'
                  'templates 未加载→None;开商店画面整键省略(遮挡不可靠,收店后用备战画面取)'
                  '(遮挡不可靠,完整读数收店后用备战画面取)',
    'back_line': '后排全槽显式数组(N 元素 = 后排布局档位数 6..9,下标 = 排内画面槽号-1;'
                 '元素同 front_line;布局未知帧整键 None 不硬编;templates 未加载→None;'
                 '开商店画面整键省略(遮挡不可靠,收店后用备战画面取))',
    'bench': '备战席状态容器视图 dict(BenchView:slots=9 元素 BenchSlot dict'
             '{kind: unit/supply_box/tome/bookcard/empty, unit: Unit dict 或 null}'
             '+ capacity=9;unit 槽元素 = char_id/star/equips/slot,备战席无 below icon→equips 恒 [];'
             '占位物品槽 kind 识别期细分;空读→None)',
    'owned_equips': '右侧 owned 装备栏 list(read_equips_cached 逐格分类;元素 {name,category,cx,cy,inliers};'
                    '开商店画面不读右侧装备栏、整键省略(用户裁定:商店开的画面不识别右侧装备,'
                    '完整读数收店后取);'
                    'category 工具/特殊=消耗品,其余简易/进阶/特权/星徽/白昼/命运/骇客=装备;'
                    'cx/cy=1080p 原图绝对坐标(点该坐标开对应物品详情);空→None;templates 未加载→None)',
    'armory_boxes': '备战栏武装箱 list(read_armory_boxes TM 三模板分型;元素 {slot,name,cx,cy},'
                    'name∈简易武装箱/特权武装箱/阿哈·简易武装箱(同槽多模板交叉核对高分者赢;'
                    '进阶箱无实拍样本暂不被识别,出现即落停机钩子留证),cx/cy=槽 rect 几何中心'
                    '(slot = 备战栏物理槽位 1 基;开箱点击坐标另走建档「武装箱开启位-N」直查,'
                    '本坐标供交叉定位);奖励球(晶矿)开启可能掉箱占 1 备战席槽;空→None',
    'aura_slot': '前排主角光环光标槽位(int|None;备战前排头顶蓝色雪花光标 = 主角光环归属可视标记,'
                 '带内 TM 匹配命中槽映射 1 基前排物理槽;未命中→None〔无光环/主角在后排未采样形态〕;'
                 '开商店画面整键省略(同 front_line 口径)。与 game state aura_slot 同源单一实现'
                 '(obs/cw_aura_cursor),选择记账(CwScreenAuraSelect 落账)互证',
    'reward_ores': '奖励面板晶矿 list(read_ore_sights 多尺度模板匹配;元素 {color,cx,cy,r},'
                      'color=gold/blue/gray,cx/cy=采晶矿坐标;通关奖励节点后出现;席满点不动(先开箱腾席);空→None;开商店画面整键省略(晶矿在商店画面不可见,检出全是商品图标误报)',
    'rail_shop': '左侧开拓银轨商店入口域 dict {present, cx, cy, open_cx, open_cy, balance, buyable}'
                 '(横幅列车图案带内 TM 匹配 ≥0.7 定位锚;横幅文字带 / 胶囊带按**锚相对偏移**取、带内 OCR;'
                 '两态都返回,不进开商店省略清单)。'
                 'present=列车图案在场(商店开张指示:开拓银轨≥2 开张;银轨<2 商店未开张→False);'
                 'cx/cy=列车图案匹配中心(1080p 绝对坐标,**在场定位用,不是点击点**;不在场→None);'
                 'open_cx/open_cy=横幅「打开商店」文本 OCR 锚中心(**开店点击点**:横幅 = 入口按钮区,'
                 '点文本即开面板;菱形徽记锚定羁绊面板行、位置浮动,别当开店点击目标;OCR 无锚→None,'
                 '此时无可靠开店点击点);balance=「×N」开拓力余额(横幅文字带 = 锚相对带,先裁后 OCR 且'
                 '左界排除列车图案——含图案宽带实测漏检小字行;商店面板开启态横幅被面板盖住→None 正确降级;'
                 '入口不在场→None);'
                 'buyable=「有商品可购买」黄胶囊条在场性(胶囊带 = 锚相对带;OCR 到→True,带内未读到→None;'
                 '⚠️ 游戏语义未收敛:现假设=商品池刚刷新出余额可负担的新商品,已实测否定「恒定可负担指示」'
                 '(同局多帧在场/缺席与余额-可负担性不相关),待采样收敛,勿当「现在买得起」用;'
                 'False 不产出:「确无胶囊」与「OCR 失读」不可区分,消费方按「未知」处理)。'
                 '模板/画面档缺失→整键 None。面板 y 随羁绊面板布局浮动:图案锚带内全搜,文字带跟锚走'
                 '(偏移按「横幅单独在场」「幻月面板压在横幅上方」两种布局标定,两布局下读数位置一致;'
                 '其他堆叠布局未采样)',
    'moon_game': '左侧幻月游戏面板域 dict {present, cx, cy, level}(面板左段图案带内 TM 匹配 ≥0.7 定位锚;'
                 '「等级」文字带按锚相对偏移取、带内 OCR;两态都返回,不进开商店省略清单)。'
                 'present=面板图案在场(羁绊「幻月游戏」激活时左侧出现的面板;不在场→False;'
                 '⚠️ 只覆盖已采样的【愿力】规则面板——【经验】【唱名】规则下面板图形无样本、未建模板,'
                 '那两种规则下面板在场也读 False,不是面板缺席);'
                 'cx/cy=面板图案匹配中心(1080p 绝对坐标,在场定位用,不是点击点;不在场→None);'
                 'level=面板「等级 N/M」读数 [N, M](原样取自 OCR 文本「等级N/M」;OCR 读不到→None;'
                 '⚠️ 游戏口径未经现场确认:渲染上该读数的首位数字与其后数字之间字距约为普通字距两倍,'
                 '可能实为「等级 + 进度」两段读数(例:读成 10/18 的帧也可能是在显示等级 1 与 0/18),'
                 '消费方先看图确认再用)。偏移只按「幻月面板压在横幅上方」一种布局的单帧标定。'
                 '模板/画面档缺失→整键 None',
    'elation_banner': '左侧欢愉横幅域 dict {present, cx, cy}(横幅左段红面具脸图案带内 TM 匹配 ≥0.7 定位锚,'
                      '多尺度扫描取最高分;两态都返回,不进开商店省略清单)。'
                      'present=欢愉横幅在场(出现条件 = 用户口述:激活羁绊「欢愉」(3 档)后出现,'
                      '位于左栏横幅堆中部——幻月游戏面板之下、开拓银轨横幅之上;未激活→False;待实机复核);'
                      'cx/cy=图案匹配中心(1080p 绝对坐标,在场定位用,不是点击点;不在场→None)。'
                      '横幅 y 随横幅堆浮动:图案锚带内全搜(搜索带与幻月面板图案同域),'
                      '布局样本仅「幻月面板 + 欢愉横幅 + 银轨横幅」三块同屏一局。'
                      '模板/画面档缺失→整键 None',
    'synthesis_overlay': '合成确认浮层(备战画面的子态:把一件装备拖到另一件装备上弹出的确认条)'
                         '读数 dict {ok_xy, cancel_xy, panel_rect, inputs, product}:'
                         'ok_xy / cancel_xy = ✓ / ✕ 按钮中心(1080p 绝对坐标,确认 / 取消的点击点);'
                         'panel_rect = 浮层外接范围 [x1,y1,x2,y2];inputs = 两件原料 [{name,conf,cx,cy}],'
                         'product = 产物预览 {name,conf,cx,cy}(cx/cy = 装备格中心;name = 装备图标模板名,'
                         '未识别→None,只是参考读数;conf = 模板匹配最高分)。'
                         '不在场→None(= 无浮层)。**键不出现 = 本帧没提供这个读数**,两种情况:'
                         '一是商店面板展开着(商店开着时不读右侧装备栏,要这个读数先收起商店);'
                         '二是浮层的按钮候选配不成对或有歧义(这种形态框架接不住,先人工看画面)。'
                         '浮层在场期间一切点击 / 拖拽都会被它拦住,排查点击 / 拖拽失效时先看这个字段',
    'xp_progress': '经验面板「N/M」进度 [已攒, 升级所需](读不到→None)',
    'levelup_cost': '购买经验按钮价格(int 金币;读不到→None)',
}


class BattlePrepRecognizer(ScreenRecognizer):
    """货币战争备战画面额外识别器(首个 per-screen recognizer 消费者)。"""

    screen_name: str = SCREEN_NAME   # '货币战争-备战'

    # extras 字段说明(随analyze 响应平级返回 extras_doc;键集与 read_prep_extras 返回一致)
    extras_doc: dict[str, str] = PREP_EXTRAS_DOC

    def recognize(
        self,
        ctx: SrContext,
        image: MatLike,
        screen_info: ScreenInfo,   # noqa: ARG002  命中画面 ScreenInfo;本识别器经 cw_obs_core 读 area,暂未直接用
    ) -> dict | None:
        """读备战画面的经济 / 阵营领域事实 → dict(纯读,见模块 docstring 并发安全说明)。

        Args:
            ctx: 运行上下文。
            image: 备战画面截图(analyze 已截,复用)。
            screen_info: 命中画面的 ScreenInfo(经 ``cw_obs_core._area_rect`` 读 area pc_rect)。

        Returns:
            领域事实 dict(读取主体 = 模块级 :func:`read_prep_extras`,
            与「货币战争-备战-开商店」识别器共用单一实现)。
        """
        return read_prep_extras(ctx, image)
