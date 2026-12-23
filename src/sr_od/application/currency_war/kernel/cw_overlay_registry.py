"""货币战争交互 overlay 生命周期注册表(单一枚举点):每个 overlay 一条 OverlaySpec 声明
(识别标志/语义类/退场动作/派发序),P0 清场 / director bail / cw_loop 派发 / 退出恢复链 /
UPPER_SCREENS 帧态门按字段派生消费。切换状态:bail 扫描与 P0 清场已切换消费派生函数,
cw_loop 分支与退出链未切——切换完成前本表对未切面只是「声明 + 测试守卫」。
C1 红线(test_cw_overlay_registry.py 断言):semantic='decision' ⇒ closable=False,禁进清场派生集。
"""
from __future__ import annotations

from dataclasses import dataclass

#: 语义类:decision = 有专属 handler 的交互 overlay(选卡/选择即推进,关闭即丢决策内容)
SEMANTIC_DECISION: str = 'decision'
#: 语义类:display = 展示型弹窗(无决策内容,关闭即走)
SEMANTIC_DISPLAY: str = 'display'
#: 语义类:system = 流程性弹窗(确认/提示/节点状态容器)
SEMANTIC_SYSTEM: str = 'system'

#: 退场动作:点 close_area 按钮(清场/退局链共用载荷)
CLOSE_ACTION_AREA: str = 'close_area'
#: 退场动作:点裸坐标(close_point 载荷,1080p)
CLOSE_ACTION_POINT: str = 'point'
#: 退场动作:交专属 handler 消化(decision 类常态)
CLOSE_ACTION_HANDLE: str = 'handle'

#: 恢复/退局面动作:派 handler 消化
RECOVERY_HANDLE: str = 'handle'
#: 恢复/退局面动作:点返回按钮(close_area 载荷)
RECOVERY_BACK_BUTTON: str = 'back_button'
#: 恢复/退局面动作:复用 close_action 载荷(close_area 或 point)离屏
RECOVERY_CLOSE: str = 'close'


@dataclass(frozen=True)
class OverlaySpec:
    """单个交互 overlay 的生命周期声明(识别/语义/退场/派发)。"""

    # ── 识别 ──
    # 键;必须已建档于 assets/game_data/screen_info(与 screen_info 同键空间)
    screen_name: str
    # 识别标志 area 名(声明用:登记主识别标志是哪一块);运行时在场判定不走它——
    # bail 扫描与外循环身份分发都按画面档的全部识别标志认画面
    anchor_area: str
    # ── 语义 ──
    # 'decision' | 'display' | 'system'(SEMANTIC_* 常量)
    semantic: str
    # 第二识别标志(可选;双重依据防误派;非空 = 同帧双命中才派发)
    anchor_area_alt: str = ''
    # 专属 handler 类名;decision 恒非空;'' = 无(清场/兜底消化)
    handler_id: str = ''
    # 可清场否;decision 恒 False(C1 红线,一致性测试断言)
    closable: bool = False
    # ── 退场动作 ──
    # 'close_area' | 'point' | 'handle'(CLOSE_ACTION_* 常量)
    close_action: str = CLOSE_ACTION_AREA
    # close_action='close_area' 时必填(清场/退局链共用)
    close_area: str = ''
    # close_action='point' 时必填(1080p 界内,一致性测试校验)
    close_point: tuple[int, int] | None = None
    # ── 派发与计数 ──
    # cw_loop 派发优先序(全表唯一,一致性测试断言;非 cw_loop 消费的 gate/退局-only 条目排在所有分支条目之后)
    dispatch_priority: int = 0
    # 恢复/退局面动作:'back_button'|'handle'|'close'(RECOVERY_* 常量)
    recovery_exit: str = RECOVERY_CLOSE
    # director bail 同因键后缀(「事件overlay:」前缀由消费方拼;decision 类必填且全表唯一,一致性测试断言)
    bail_tag: str = ''
    # False = 实机未建档(建档后置 True 并补 screen_name/anchor_area 终值);False 条目不参与任何派生
    # (UPPER_SCREENS/清场集/bail 扫描集),一致性测试豁免其建档断言
    active: bool = True


#: 注册表(唯一枚举点)。声明序 = UPPER_SCREENS 派生段顺序;cw_loop 派发序用
#: dispatch_priority 字段表达,与声明序无关。
OVERLAY_REGISTRY: tuple[OverlaySpec, ...] = (
    # ── decision(C1 红线 closable=False)──
    OverlaySpec(
        screen_name='货币战争-遭遇节点',
        anchor_area='标识-遭遇节点',
        semantic=SEMANTIC_DECISION,
        handler_id='CwScreenEncounter',
        close_action=CLOSE_ACTION_HANDLE,
        dispatch_priority=4,
        # recovery_exit = 本表恢复链自身的出口声明,与退出 op 解耦
        recovery_exit=RECOVERY_BACK_BUTTON,
        bail_tag='encounter',
    ),
    OverlaySpec(
        screen_name='货币战争-投资策略',
        anchor_area='标识-请选择投资策略',
        semantic=SEMANTIC_DECISION,
        handler_id='CwScreenInvestStrategy',
        close_action=CLOSE_ACTION_HANDLE,
        dispatch_priority=6,
        recovery_exit=RECOVERY_HANDLE,
        bail_tag='invest_strategy',
    ),
    OverlaySpec(
        screen_name='货币战争-投资环境',
        anchor_area='标识-投资环境',
        semantic=SEMANTIC_DECISION,
        handler_id='CwScreenInvestEnv',
        close_action=CLOSE_ACTION_HANDLE,
        dispatch_priority=7,
        recovery_exit=RECOVERY_BACK_BUTTON,
        bail_tag='invest_env',
    ),
    # display/system 交替段(声明序对齐 UPPER_SCREENS 派生段)
    # 展示型奖励总览:环入口可一键关(清场派生集成员)
    OverlaySpec(
        screen_name='货币战争-积分奖励',
        anchor_area='标识-积分奖励',
        semantic=SEMANTIC_DISPLAY,
        closable=True,
        close_area='按钮-关闭',
        dispatch_priority=15,
        recovery_exit=RECOVERY_CLOSE,
    ),
    OverlaySpec(
        screen_name='货币战争-简报',
        anchor_area='标识-本场对局首领',
        semantic=SEMANTIC_SYSTEM,
        handler_id='CwScreenBriefing',
        close_action=CLOSE_ACTION_HANDLE,
        # P2/P3 开局位面简报(三 boss+词缀+下一步);全屏 OCR 密集屏,身份分发最前消化,
        # 头部 find_area 优先命中绕开全屏 OCR 依赖
        dispatch_priority=1,
        recovery_exit=RECOVERY_CLOSE,
    ),
    # 中断挑战弹窗:流程性(退局/挂起语义),环入口可一键关
    OverlaySpec(
        screen_name='货币战争-中断挑战弹窗',
        anchor_area='标识-中断挑战',
        semantic=SEMANTIC_SYSTEM,
        closable=True,
        close_area='按钮-关闭',
        dispatch_priority=16,
        # 退局链现状 = 点「放弃并结算」(按钮域动作);恢复口径暂以点关闭钮
        recovery_exit=RECOVERY_CLOSE,
    ),
    OverlaySpec(
        screen_name='货币战争-未达上限警告',
        anchor_area='标识-未达上限警告',
        semantic=SEMANTIC_SYSTEM,
        handler_id='CwScreenDeployNotFull',
        close_action=CLOSE_ACTION_HANDLE,
        dispatch_priority=5,
        recovery_exit=RECOVERY_HANDLE,
    ),
    OverlaySpec(
        screen_name='货币战争-提示-前台无角色',
        anchor_area='标识-无角色提示',
        semantic=SEMANTIC_SYSTEM,
        close_area='按钮-确认',
        dispatch_priority=14,
        recovery_exit=RECOVERY_CLOSE,
    ),
    # 有专属 handler(CwScreenArmoryBox)但仍是清场派生集成员,环入口一键关 = 现行生产行为;语义归 system:
    # bail 扫描集不加成员、清场派生集不减成员;「关闭即丢一次开箱选择」取舍与补给同型,见补给条注释。
    # 识别标志 = 族名「武装箱」(非品名):text='武装箱' 对「简易武装箱」「特权武装箱」标题均满配命中(LCS 分母 = 登记文本长度),禁回退品名。
    OverlaySpec(
        screen_name='货币战争-武装箱弹窗',
        anchor_area='标识-武装箱',
        semantic=SEMANTIC_SYSTEM,
        handler_id='CwScreenArmoryBox',
        closable=True,
        close_area='按钮-关闭',
        dispatch_priority=9,
        recovery_exit=RECOVERY_HANDLE,
    ),
    OverlaySpec(
        screen_name='货币战争-商店刷新概率表',
        anchor_area='标识-刷新概率表',
        semantic=SEMANTIC_DISPLAY,
        # 不进清场派生集(非 closable);现役关屏 = 画面 op CwScreenRefreshOddsPopup
        # 点建档 area「按钮-关闭概率表」,坐标真相在 screen_info,本条载荷零运行时消费
        close_action=CLOSE_ACTION_POINT,
        # 恢复链预留载荷(恢复链消费面未切注册表):现零运行时消费,值 = 上述建档 area 中心,非独立第二源
        close_point=(1501, 263),
        dispatch_priority=10,
        recovery_exit=RECOVERY_CLOSE,
    ),
    # 纯展示(点星徽弹详情)。对局内消费 = 阶段一身份分发(建档双 id_mark AND 全命中);
    # 本条单识别标志,变体帧同样漏;op 内 entry_ok = 双重依据其一(OR),接管面比分发宽,
    # 变体帧经兜底重判自愈。
    OverlaySpec(
        screen_name='货币战争-星徽详情',
        anchor_area='标识-套组标题',
        semantic=SEMANTIC_DISPLAY,
        close_area='按钮-关闭',
        dispatch_priority=17,
        recovery_exit=RECOVERY_CLOSE,
    ),
    # 星徽秘典:有选卡价值(CwScreenBookcard 阵营匹配选卡),关闭即丢决策内容;
    # closable=False ⇒ 不在清场派生集,环入口不再一键关,由 CwScreenBookcard 选卡消化
    OverlaySpec(
        screen_name='货币战争-星徽秘典弹窗',
        anchor_area='标识-星徽秘典',
        semantic=SEMANTIC_DECISION,
        handler_id='CwScreenBookcard',
        close_action=CLOSE_ACTION_HANDLE,
        dispatch_priority=12,
        recovery_exit=RECOVERY_HANDLE,
        bail_tag='star_tome',
    ),
    OverlaySpec(
        screen_name='货币战争-备战-专家邀请函',
        anchor_area='标识-专家邀请函',
        semantic=SEMANTIC_DECISION,
        handler_id='CwScreenExpertInvite',
        close_action=CLOSE_ACTION_HANDLE,
        dispatch_priority=13,
        recovery_exit=RECOVERY_HANDLE,
        bail_tag='bookcard',
    ),
    # 补给:节点级选卡。decision ⇒ closable=False ⇒ 不在清场派生集——环入口不一键关,
    # 改走 bail → CwScreenSupplyNode 消化(一键关会丢一次补给选择)
    OverlaySpec(
        screen_name='货币战争-补给',
        anchor_area='标识-补给阶段',
        semantic=SEMANTIC_DECISION,
        handler_id='CwScreenSupplyNode',
        close_action=CLOSE_ACTION_HANDLE,
        dispatch_priority=8,
        recovery_exit=RECOVERY_HANDLE,
        bail_tag='supply',
    ),
    # 难度确认:开局难度确认弹窗,长尾——无 cw_loop 消费分支、无专属 handler;
    # 声明为 system + 推进按钮载荷,待出现消费需求再定语义/接 handler
    OverlaySpec(
        screen_name='货币战争-难度确认',
        anchor_area='标识-当前难度职级',
        semantic=SEMANTIC_SYSTEM,
        close_area='按钮-开始对局',
        dispatch_priority=18,
        recovery_exit=RECOVERY_HANDLE,
    ),
    # 奖励节点采晶矿误触开的角色 offer 购买页。语义 display:买不买归商店域,分发分支只点 X
    # 关闭回主循环重判,关闭不丢决策内容;closable=False ⇒ 不进清场派生集(有主:身份分发 CwScreenShopCardDetailPopup)。
    # 双重依据 = 购买 ∧ 角色详情双 id_mark 同帧全中才派发;close_area 按钮-关闭与 cw_others/lobby_close 同族模板。
    OverlaySpec(
        screen_name='货币战争-商店卡牌详情',
        anchor_area='按钮-购买',
        anchor_area_alt='按钮-角色详情',
        semantic=SEMANTIC_DISPLAY,
        close_area='按钮-关闭',
        dispatch_priority=21,
        recovery_exit=RECOVERY_CLOSE,
    ),
    # 备战入口压在备战界面上的展示浮层(本局奇遇说明,点空白关闭):不进分发、无 handler,只声明
    # closable——环入口清场段在 heavy 观察前点「按钮-空白继续」拿干净备战帧;不清场则浮层内容
    # 污染后排槽位签名探针(读数链标志门拦不住——它假设遮挡 = 信号变弱,本浮层是加对比度面板),清场是治本位。
    OverlaySpec(
        screen_name='货币战争-备战-奇遇介绍',
        anchor_area='读区-奇遇标题',
        semantic=SEMANTIC_DISPLAY,
        closable=True,
        close_area='按钮-空白继续',
        dispatch_priority=23,
        recovery_exit=RECOVERY_CLOSE,
    ),
    # 奇兽花园选择面板(招聘/道具使用两形态,身份锚 = 共有「选择奇美拉」);常态弹出时机 =
    # 备战访问中途(拖成员上场触发档位):重观察扫到 → bail 零点击交回 → 阶段一派发 CwScreenChimeraSelect
    OverlaySpec(
        screen_name='货币战争-备战-奇兽花园选择',
        anchor_area='标识-选择奇美拉',
        semantic=SEMANTIC_DECISION,
        handler_id='CwScreenChimeraSelect',
        close_action=CLOSE_ACTION_HANDLE,
        dispatch_priority=24,
        recovery_exit=RECOVERY_HANDLE,
        bail_tag='chimera_select',
    ),
    # 强制模态:无关闭钮,选不满 2 名确认灰置;确认 = 推进型,closable=False。
    # 双 id_mark「标题文本 ∧ 副标题文本」(标题矩形在顶部标题区,不落左侧羁绊面板的同名四字);
    # 备战访问中途弹出(上新成员触发重弹)→ bail 零点击交回 → 阶段一派发 CwScreenDreamInterweaveSelect
    OverlaySpec(
        screen_name='货币战争-备战-梦境交织共舞',
        anchor_area='标题文本',
        anchor_area_alt='副标题文本',
        semantic=SEMANTIC_DECISION,
        handler_id='CwScreenDreamInterweaveSelect',
        close_action=CLOSE_ACTION_HANDLE,
        dispatch_priority=22,
        recovery_exit=RECOVERY_HANDLE,
        bail_tag='dream_dance',
    ),
    # 强制模态:无关闭钮,未选红条确认不可点;确认 = 推进型,closable=False。双 id_mark「标题文本 ∧ 副标题文本」。
    # 弹窗盖住商店右下「刷新」圆钮,与商店画面档不共命中(模态集先判 CW_MODAL_FIRST_SCREENS 是第二道保险);
    # 备战访问中途弹出(克拉拉类改装触发)→ bail 零点击交回 → 阶段一派发 CwScreenMachinistModuleSelect
    OverlaySpec(
        screen_name='货币战争-备战-机心巧匠改装',
        anchor_area='标题文本',
        anchor_area_alt='副标题文本',
        semantic=SEMANTIC_DECISION,
        handler_id='CwScreenMachinistModuleSelect',
        close_action=CLOSE_ACTION_HANDLE,
        dispatch_priority=25,
        recovery_exit=RECOVERY_HANDLE,
        bail_tag='machinist_module',
    ),
    # 主角光环替换确认(目标角色已有光环时弹出;强制模态):确认 = 推进型(本位面主角绑定生效),
    # 挂专属处理 op、不可清场,不填关闭区域(填了恢复链会去点「确认」以外的位置);
    # 背景光环标题区被弹窗完全模糊不可命中,不与主角光环选择画面共命中,无需 decision 模态条目
    OverlaySpec(
        screen_name='货币战争-主角光环选择-替换确认',
        anchor_area='标识-替换确认文案',
        semantic=SEMANTIC_SYSTEM,
        handler_id='CwScreenAuraReplaceConfirm',
        close_action=CLOSE_ACTION_HANDLE,
        dispatch_priority=19,
        recovery_exit=RECOVERY_HANDLE,
    ),
)

#: handler 收拢待办集(现空;新 handler_id 先挂此集豁免 import 断言,收拢落地后移除;
#: 集合必须 ⊆ registry 引用集)
PENDING_HANDLER_IDS: frozenset[str] = frozenset()


def derive_upper_screens() -> tuple[str, ...]:
    """UPPER_SCREENS 派生段:registry 全量激活条目(声明序)。帧态门消费方
    (cw_obs_core.is_prep_like_frame)再拼 ``UPPER_SCREENS_NON_OVERLAY`` 残余段成完整常量;
    新 overlay 建档 + 一条激活 spec 即自动获得帧态门排除。
    """
    return tuple(spec.screen_name for spec in OVERLAY_REGISTRY if spec.active)


def derive_clearable() -> tuple[OverlaySpec, ...]:
    """P0 清场派生集:激活且 closable 的条目(声明序;A 面消费)。"""
    return tuple(spec for spec in OVERLAY_REGISTRY
                 if spec.active and spec.closable)


def derive_decision() -> tuple[OverlaySpec, ...]:
    """director bail 扫描派生集:激活的 decision 条目(声明序;B 面消费)。"""
    return tuple(spec for spec in OVERLAY_REGISTRY
                 if spec.active and spec.semantic == SEMANTIC_DECISION)
