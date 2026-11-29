"""货币战争交互 overlay 生命周期注册表(单一枚举点)。

每个 overlay 一条 :class:`OverlaySpec` 声明(识别标志/语义类/退场动作/派发序),
五个消费面(P0 清场 / director bail / cw_loop 派发 / 退出恢复链 /
UPPER_SCREENS 帧态门派生段)按字段派生消费,消灭「新增画面要手工同步多处」的
结构性缺口(病灶;设计单一源 = 设计收束终版五条定案)。

**切换状态**:注册表 + 一致性断言就绪;
B 面(director bail 扫描,cw_screen_prep 事件 overlay 检测)已切换为消费
``derive_decision()``;A 面(P0 清场)已切换为消费 ``derive_clearable()``
(桥接点 = ``cw_screen_prep.ENTRY_OVERLAY_CLOSE``,派生映射,消费循环
未变;2026-09-03 gate 清尾批随消费方迁址——gate 模块已停用);其余消费面
(cw_loop 分支 / 退出链)尚未切换。全部切换完成前,
本表对未切换面是「声明 + 测试守卫」,不是运行时唯一判定源。

C1 红线(机器化于测试仓 ``test_cw_overlay_registry.py``):
``semantic='decision'`` ⇒ ``closable is False``——关闭即丢决策内容的交互
overlay(选卡/选择类,曾实证遭遇节点被清场误关,C1 事故)禁止进清场派生集。

**桶归属 = kernel(共享声明表,零包内依赖)**:UPPER_SCREENS 帧态门拼装在
kernel(``cw_obs_core``),包布局矩阵禁 kernel→obs 边(kernel 只许依 data);
本表是纯声明(dataclass + 字符串常量,无任何包内 import),落 kernel 使
kernel 消费面合法,obs/app 消费面(obs→kernel / app→kernel)同样合法。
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
#: 退场动作:按 ESC
CLOSE_ACTION_ESC: str = 'esc'
#: 退场动作:交专属 handler 消化(decision 类常态)
CLOSE_ACTION_HANDLE: str = 'handle'

#: 恢复/退局面动作:派 handler 消化
RECOVERY_HANDLE: str = 'handle'
#: 恢复/退局面动作:按 ESC
RECOVERY_ESC: str = 'esc'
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
    # 识别标志 area 名(五消费面统一走此识别标志,禁各自再写)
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
    # 'close_area' | 'point' | 'esc' | 'handle'(CLOSE_ACTION_* 常量)
    close_action: str = CLOSE_ACTION_AREA
    # close_action='close_area' 时必填(清场/退局链共用)
    close_area: str = ''
    # close_action='point' 时必填(1080p 界内,一致性测试校验)
    close_point: tuple[int, int] | None = None
    # ── 派发与计数 ──
    # C 面派发优先序(全表唯一,一致性测试断言;非 C 面消费的 gate/退局-only
    # 条目排在所有分支条目之后)
    dispatch_priority: int = 0
    # 恢复/退局面动作:'esc'|'back_button'|'handle'|'close'(RECOVERY_* 常量)
    recovery_exit: str = RECOVERY_CLOSE
    # director bail 同因键后缀('事件overlay:' 前缀由消费方拼;decision 类
    # 必填且全表唯一,一致性测试断言)
    bail_tag: str = ''
    # 未建档条目 = False(实机建档后置 True
    # 并补 screen_name/anchor_area 终值);False 条目不参与任何派生
    # (UPPER_SCREENS/清场集/bail 扫描集),一致性测试豁免其建档断言
    active: bool = True


#: 注册表(唯一枚举点)。声明序 = UPPER_SCREENS 派生段顺序(与迁移前常量
#: 逐位一致);C 面派发序用 dispatch_priority 字段表达,与声明序无关。
OVERLAY_REGISTRY: tuple[OverlaySpec, ...] = (
    # ── decision(9 条;= 现 director bail 清单成员,C1 红线 closable=False)──
    OverlaySpec(
        screen_name='货币战争-列车同行',
        anchor_area='标识-选择伙伴',
        semantic=SEMANTIC_DECISION,
        handler_id='CwScreenPartner',
        close_action=CLOSE_ACTION_HANDLE,
        dispatch_priority=2,
        recovery_exit=RECOVERY_HANDLE,
        bail_tag='partner',
    ),
    OverlaySpec(
        screen_name='货币战争-祈愿试炼',
        anchor_area='标识-祈愿试炼',
        semantic=SEMANTIC_DECISION,
        handler_id='CwScreenWishTrial',
        close_action=CLOSE_ACTION_HANDLE,
        # 派发序:必须在道具详情(19,未激活)之前——祈愿选项名含「聘用书」,
        # 曾被道具详情分支截胡(实机死循环已实测确认);序提前后负条件即不需要
        dispatch_priority=11,
        recovery_exit=RECOVERY_HANDLE,
        bail_tag='wish_trial',
    ),
    OverlaySpec(
        screen_name='货币战争-遭遇节点',
        anchor_area='标识-遭遇节点',
        semantic=SEMANTIC_DECISION,
        handler_id='CwScreenEncounter',
        close_action=CLOSE_ACTION_HANDLE,
        dispatch_priority=4,
        # 退局面(2026-09-13 退局调度器架构):退出 op 不再内联处理本画面,
        # 处理单一源 = CwScreenEncounter(loop 分发);本表 recovery_exit 是
        # 本表恢复链自身的出口声明,与退出 op 解耦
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
        # 退局面(2026-09-13):本画面由 loop 分发 CwScreenInvestEnv 处理,
        # 退出 op 不再内联(处理单一源在画面 op)
        recovery_exit=RECOVERY_BACK_BUTTON,
        bail_tag='invest_env',
    ),
    OverlaySpec(
        screen_name='货币战争-盛会之星',
        anchor_area='标识-盛会之星',
        semantic=SEMANTIC_DECISION,
        handler_id='CwScreenMegastar',
        close_action=CLOSE_ACTION_HANDLE,
        dispatch_priority=3,
        # ⚠️ 待办更新(2026-09-13 退局调度器架构):旧「退出 op 盛会之星分支
        # 直点门图标」已删——本画面由 loop 分发 CwScreenMegastar 处理(选候选
        # +确认)。recovery_exit=esc 与实际恢复出口(点候选+确认离开)不符的
        # 元数据修正仍按原待办待 D 面统一切换时一并重推
        recovery_exit=RECOVERY_ESC,
        bail_tag='megastar',
    ),
    # display/system 交替段(声明序对齐 UPPER_SCREENS 派生段)
    # 展示型奖励总览:环入口可一键关(清场派生集成员,A 面消费)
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
        # P2/P3 开局位面简报(三 boss+词缀+下一步),身份分发最前消化(全屏 OCR
        # 密集屏,头部 find_area 优先命中绕开全屏 OCR 依赖)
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
        # 退局链现状 = 点「放弃并结算」(按钮域动作);D 面切换时按按钮域
        # 载荷精确化,先以点关闭钮作恢复口径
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
    # 武装箱弹窗:四选一选卡有专属 handler(CwScreenArmoryBox),但**也是现清场表成员**——
    # 环入口清它 = 现行生产行为;语义归 system(非 decision)保两维现状:
    # bail 扫描集(= decision 条目)不加成员、清场派生集不减成员。
    # 「关闭即丢一次开箱选择」的取舍与补给同型,见补给条注释。
    # 识别标志 = 族名「武装箱」(非品名):单档泛化覆盖 简易/特权(进阶同款
    # 直达)弹窗族——LCS 判定分母 = 登记文本长度,text='武装箱' 对「简易武装箱」
    # 与「特权武装箱」标题均满配命中;品名识别标志对异品名标题只余巧合命中,禁回退。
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
        # 不进清场派生集(非 closable,零行为前提);现役关屏 = 分发画面 op
        # CwScreenRefreshOddsPopup 点建档 area「货币战争-商店刷新概率表/
        # 按钮-关闭概率表」(× 按钮,VLM 实测定位;坐标单一真相源 =
        # screen_info,cw_loop 分发分支零本条载荷消费)
        close_action=CLOSE_ACTION_POINT,
        # 退出恢复链预留载荷(恢复链消费面未切注册表 = 模块头「声明 + 测试守卫」;
        # RECOVERY_CLOSE = 复用 close_action 载荷离屏):现零运行时消费,
        # 值 = 上述建档 area 中心,非独立第二源
        close_point=(1501, 263),
        dispatch_priority=10,
        recovery_exit=RECOVERY_CLOSE,
    ),
    # 星徽详情浮窗:纯展示(点星徽弹详情)。对局内消费 = 阶段一身份分发
    # (判据 = 建档双 id_mark 组合 AND 全命中;cw_loop 星徽详情分支)——
    # 本条 OverlaySpec 是分类/清场表成员(单识别标志=变体帧同样漏,如实申报);
    # 入口链守卫 = AND(防御面);op 内 entry_ok = 双重依据其一(OR,接管面
    # 比分发宽,变体帧经兜底重判后的自愈面)。原「分发 OR/守卫 AND 有意
    # 分叉」的调和前提在分发并入建档组合 AND 后失效(以本注为准)。
    OverlaySpec(
        screen_name='货币战争-星徽详情',
        anchor_area='标识-套组标题',
        semantic=SEMANTIC_DISPLAY,
        close_area='按钮-关闭',
        dispatch_priority=17,
        recovery_exit=RECOVERY_CLOSE,
    ),
    # 星徽秘典弹窗:decision 化(设计定案 5)——有选卡价值(CwScreenBookcard 阵营匹配选卡),
    # 「关闭即丢决策内容」;closable=False ⇒ 不在清场派生集(环入口不再
    # 一键关,改由 CwScreenBookcard 选卡消化)。
    # handler_id:CwScreenBookcard(原待办 HandleStarTome 已清——秘典实现
    # 经命名迁移落 CwScreenBookcard,注册表与身份分发同源)。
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
    # 补给:节点级选卡(CwScreenSupplyNode 生命周期 owner)。语义 decision ⇒
    # C1 红线 closable=False ⇒ 不在清场派生集——补给 modal 不被环入口
    # 「返回备战界面」一键离场,改走 bail → CwScreenSupplyNode 消化(与星徽
    # 秘典同型「严格不劣」论证:少丢一次补给选择;CwScreenSupplyNode._in_node
    # = 标识-补给阶段 area 命中,覆盖非节点期弹出场景)。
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
    # 难度确认:开局难度确认弹窗,长尾——无 cw_loop 消费分支、无专属
    # handler(设计定案未单独裁决);声明为 system + 推进按钮载荷待办,
    # 待出现消费需求时再定语义/接 handler
    OverlaySpec(
        screen_name='货币战争-难度确认',
        anchor_area='标识-当前难度职级',
        semantic=SEMANTIC_SYSTEM,
        close_area='按钮-开始对局',
        dispatch_priority=18,
        recovery_exit=RECOVERY_HANDLE,
    ),
    # 商店卡牌详情弹窗(实机事故建档,2026-09-08):奖励节点采晶矿误触
    # 开的角色 offer 购买页(商店刷新概率表/星徽详情之后同族第三例)。语义
    # display(买不买归商店域——本屏分发分支只点 X 关闭返回主循环重新判定,店开时商店
    # 访问路径接管购买,关闭不丢决策内容);closable=False ⇒ 不进清场
    # 派生集(弹窗有主 = 阶段一身份行「货币战争-商店卡牌详情」分发
    # CwScreenShopCardDetailPopup,点 X 关闭返回主循环重新判定,落地判定 = op 内
    # 落地复查与观察侧对账,非动作层验效——零验证批(用户裁定:动作层不做效果验证,判效归下一帧观察);禁清场旁路双owner)。
    # 双重依据表达本屏分发判据(购买 ∧ 角色详情,双 id_mark 同帧全中才派发);
    # close_area 按钮-关闭 = cw_lobby_close 同族模板。
    OverlaySpec(
        screen_name='货币战争-商店卡牌详情',
        anchor_area='按钮-购买',
        anchor_area_alt='按钮-角色详情',
        semantic=SEMANTIC_DISPLAY,
        close_area='按钮-关闭',
        dispatch_priority=21,
        recovery_exit=RECOVERY_CLOSE,
    ),
    # 备战-奇遇介绍浮层:进入备战时压在备战界面上的展示型浮层(本局奇遇的伙伴
    # 与效果说明,点空白关闭,无选择分支)。备战两识别标志(购买经验/出战)不被
    # 它盖住 → 外循环穿透判定照样派发备战决策环;本条不进分发、不设 handler,
    # 只声明 closable:环入口清场段(cw_screen_prep._clear_entry_overlays)在
    # heavy 观察前点「按钮-空白继续」拿干净备战帧。
    # 不声明的后果 = 全量观察落在浮层帧上:浮层自身内容(左侧图形块/右侧说明文)
    # 落进后排 y 带点亮 CV 槽位签名探针,后排布局误判,占用/装备/身份行连环
    # 污染——读数链的识别标志位门拦不住(该门假设「遮挡 = 信号变弱」,本浮层是
    # 加对比度的面板);清场是治本位,读数链不另设浮层清单。
    # 识别标志 = 该屏唯一 id_mark;关闭区是纯定位区(text/template 皆空 = 恒点
    # 区域中心),画面级前置判定由本条识别标志承担。误命中防线 = 画面身份语料
    # 两向验证(test_id_mark 全量批:别家帧对本屏识别标志零碰撞)。
    # semantic=display ⇒ 不进 bail 扫描集;关闭无损失(同「积分奖励」先例)。
    # recovery_exit 为恢复链声明(该消费面未切注册表,现零运行时消费)。
    OverlaySpec(
        screen_name='货币战争-备战-奇遇介绍',
        anchor_area='读区-奇遇标题',
        semantic=SEMANTIC_DISPLAY,
        closable=True,
        close_area='按钮-空白继续',
        dispatch_priority=23,
        recovery_exit=RECOVERY_CLOSE,
    ),
    # 奇兽花园选择面板(招聘/道具使用两种形态,身份锚 = 两面板共有的「选择奇美拉」)。
    # 面板由游戏按档位/能量弹出;常态弹出时机 = 备战访问中途(拖成员上场触发档位),
    # 该入口只有本表的 decision 条目能接:Obs(in_place) 重观察扫到 → CwObsOverlayBail
    # → 备战访问零点击交回 → 主循环阶段一按身份派发 CwScreenChimeraSelect。
    # 道具使用面板同锚:画面 op 观察节点具名 fail 零点击交回(bot 不处置)。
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
    # 梦境交织共舞弹窗(强制模态:无关闭钮,选不满 2 名确认灰置;确认 = 推进型,C1 红线
    # closable=False)。双 id_mark「标题文本 ∧ 副标题文本」双锚——bail 扫描面单锚生效
    # (现状口径,``read_prep_frame_light`` 只判 anchor_area),防误派依赖「标题文本」矩形
    # 位于顶部标题区、不落左侧羁绊面板的同名四字;双锚完整生效面 = 阶段一身份分发。
    # 弹窗在备战访问中途弹出(上新成员触发重弹)时,Obs(in_place) 重观察扫到 →
    # CwObsOverlayBail → 备战访问零点击交回 → 主循环阶段一按身份派发
    # CwScreenDreamInterweaveSelect。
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
    # 机心巧匠改装弹窗(强制模态:无关闭钮,未选红条在场、确认不可点;确认 = 推进型,
    # C1 红线 closable=False)。双 id_mark「标题文本 ∧ 副标题文本」双锚——bail 扫描面
    # 单锚生效(现状口径,``read_prep_frame_light`` 只判 anchor_area),防误派依赖
    # 「标题文本」矩形位于顶部标题区、不落左侧羁绊面板的同名四字;双锚完整生效面 =
    # 阶段一身份分发。商店展开时弹窗帧与「开商店」档共命中(商店 id_mark 全在弹窗
    # 盖不住的顶底),身份判定由模态集先判消歧(CW_MODAL_FIRST_SCREENS)。
    # 弹窗在备战访问中途弹出(克拉拉类改装触发)时,Obs(in_place) 重观察扫到 →
    # CwObsOverlayBail → 备战访问零点击交回 → 主循环阶段一按身份派发
    # CwScreenMachinistModuleSelect。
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
    # ── 未激活条目(active=False,待实机建档)──
    # 道具详情弹窗(聘用书类 modal):现 cw_loop 0e3 裸 OCR 分支;建档后
    # screen_name/anchor_area 取建档终值(id_mark 用独有标题行),判定坍缩
    # 为单 area 识别标志。派发序必须在祈愿试炼(11)之后(祈愿选项名含「聘用书」)。
    OverlaySpec(
        screen_name='货币战争-道具详情弹窗',
        anchor_area='',
        semantic=SEMANTIC_DISPLAY,
        close_action=CLOSE_ACTION_POINT,
        # × 位置 VLM 定位(cw_loop 0e3 现值)
        close_point=(1862, 65),
        dispatch_priority=19,
        recovery_exit=RECOVERY_CLOSE,
        active=False,
    ),
    # 消耗品详情浮层:「拖动到」只出现在消耗品详情 modal(天然独有
    # id_mark 候选),建档后单识别标志并入。
    # ⚠️ 待办(ESC 清零批元数据):下方 esc 双声明描述的旧消耗品 ESC 分支
    # 已删除——现关层行为 = 分发 CwScreenConsumableOverlay 点同族「道具详情
    # 弹窗/按钮-关闭」×(× 同位 (1862,65))。条目未建档保持 inactive;
    # 建档批按该实作改声明并清 esc 值。
    OverlaySpec(
        screen_name='货币战争-消耗品详情浮层',
        anchor_area='',
        semantic=SEMANTIC_DISPLAY,
        close_action=CLOSE_ACTION_ESC,
        dispatch_priority=20,
        recovery_exit=RECOVERY_ESC,
        active=False,
    ),
)

#: handler 收拢待办集(当前为空集;机制保留:新 handler_id
#: 先挂此集豁免 import 断言,收拢落地后移除(集合必须 ⊆ registry 引用集)。
PENDING_HANDLER_IDS: frozenset[str] = frozenset()


def derive_upper_screens() -> tuple[str, ...]:
    """UPPER_SCREENS 派生段:registry 全量激活条目(声明序)。

    帧态门消费方(cw_obs_core.is_prep_like_frame 逐屏判定)再拼
    ``UPPER_SCREENS_NON_OVERLAY`` 残余段成完整常量;新 overlay 建档 +
    一条激活 spec 即自动获得帧态门排除。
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
