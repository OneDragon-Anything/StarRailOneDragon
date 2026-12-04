"""决策框架 v2 注册表:评分表 / 剪枝 / 标签优先与互斥 / 过滤链 / 约束清单 / 完备性审计表全部集中在此,
``DecisionV2Registry`` 可整体注入(A/B:两套注册表各跑一分支,sim 配对对照)。
禁止隐式排序、禁止散落硬编码。kernel 与 decision_v2 必须共享同一 registry 实例
(A/B 注入契约:同一调用链全部接缝传同一实例,拆开会造双实例破契约)。
数值部分已标定:refresh 族/目标件持有基线四参按实机标定,其余仍为骨架初值。
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class DecisionV2Registry:
    """决策框架 v2 全部可调参数与显式注册结构(单一注入点)。"""

    # ===== 层1:候选生成 =====
    # : 买候选标签优先序(单卡只取首个命中标签;顺序即裁决)
    buy_tag_priority: tuple[str, ...] = (
        'line_carry', 'line_opportunistic', 'bridge_core',
        'engine_seed', 'plugin', 'pair', 'copy', 'copy_press',
        'bond_fallback', 'carry_gate',
    )
    # : 3合1 合成候选只是标记位,不占标签序:第三张副本买入即合成(Candidate.merge=True,覆盖全部目标类买入)
    # : 卖候选标签优先序(off_target 最先;free_bench=腾位让位)
    sell_tag_priority: tuple[str, ...] = (
        'off_target', 'for_gold', 'free_bench',
    )
    # : 部署候选 top-K;排序键与 cw_deploy_logic.select_deployments 同源(点火首键+桶序),不另造排序
    deploy_top_k: int = 3
    deploy_sort_key: str = 'cw_deploy_logic_fence'
    #: 卖候选上限(bench 每件都生成,但执行轮内采纳上限——防整板清仓)
    sell_top_k: int = 2
    # : 同名副本上限:按 (名,星) 分星计数,各星 ≤2 存续,同星第 3 份买入即合成;
    # : 计数 = 全局面同名同星副本数,2★ 成件计 1 份不折算 1★
    copies_cap: int = 3
    # : copy_swap 守卫对目标件的豁免开关;False = 守卫直通无豁免(回退通道)
    copy_swap_target_exempt: bool = True
    # : 非正分门 merge 完成豁免:True = 非正分门对 merge=True 买候选放行进约束链
    # : (第三张副本买入即合成 2★,板面差分对其零增量,非正分拒是测量伪影;豁免≠必买,
    # : 金地板/copies_cap/bench 容量/息账照常覆盖;仅覆盖 CwActionBuyCardParam,synthesize 不覆盖;False = 回退非正分拒)
    merge_completion_exempt: bool = True
    # : 凑档降级的成本带上限(1-2 费 = P1 过渡带)
    bond_fallback_max_cost: int = 2
    # : 降级触发回合门(r1-r2 无战斗,买件纯付息损)
    bond_fallback_min_round: int = 3
    #: carry_gate 腾位买的轮界(r≤7;r8-r9 终局段买入不影响结算)
    carry_gate_max_round: int = 7

    # ===== 层4:补偿趟 =====
    # : 补偿覆盖的买侧标签(含 carry_gate:非核心目标件+bench 满+早期轮);不为非目标件变现。
    # : pair/copy/bond_fallback 凑数类与 refresh/levelup 不覆盖(refresh 的补偿走 S2 报警,不经本标签集)
    remedy_buy_tags: frozenset[str] = frozenset({
        'line_carry', 'line_opportunistic', 'bridge_core',
        'engine_seed', 'plugin', 'carry_gate',
    })
    #: 补偿受益候选的分数下沿(被拒分 ≤ 此值不为它补偿——只救高价值买)
    remedy_min_score: float = 0.5
    #: 报警升级态 refresh 金不足是否纳入补偿(S2 残余;默认开)
    remedy_alarm_refresh: bool = True

    # ===== S5:统一卖件弱序 =====
    # : 再遇窗口表(费级→再遇期望轮数);1费 11 / 5费 120 为实测基准,
    # : 2-4费为基准点间的拟合经验值,标定走 sim 校准域;消费方 = sell_priority_key
    remeet_window_rounds: dict[int, int] = field(default_factory=lambda: {
        1: 11, 2: 25, 3: 40, 4: 60, 5: 120})
    # : 费级终局贯穿率(E→F 留存),推断近似:源头为逐角色值、费级非严格单调,
    # : 此处取费级趋势近似(高费件终局留存低);sim 校准域
    through_rate: dict[int, float] = field(default_factory=lambda: {
        1: 0.20, 2: 0.20, 3: 0.15, 4: 0.12, 5: 0.10})
    # : 卖分缩放权重常数(S5 评分侧):w = 本值 × (1+min_loss)/(1+loss),封顶 1.0;
    # : 1 = 不缩放(回退均一 bias)
    sell_key_weight_scale: float = 1.0

    # ===== 层2:硬过滤链 =====
    # : 覆盖态严格优先序:应急 > 模式(人口落后由人口位升级通道+概率等级窗+EV
    # : 总账涌现,兜底局由 form_score 承接;位面人口基线 {5,7,9} 是阵容无关的粗糙代理)
    filter_chain_order: tuple[str, ...] = ('emergency', 'mode')
    # : 各层放行标签集(候选标签仅作过滤域标记,不携带优先级)。应急集 =
    # : 战力买+卖弱件(for_gold)+升级(levelup);pair/copy/bond_fallback/synthesize
    # : 在应急态仍滤出(应急集保持窄)
    emergency_tags: frozenset[str] = frozenset({
        'line_carry', 'line_opportunistic', 'bridge_core',
        'engine_seed', 'plugin', 'carry_gate', 'off_target',
        'free_bench', 'deploy', 'for_gold', 'levelup',
    })
    economy_tags: frozenset[str] = frozenset({
        'line_carry', 'line_opportunistic', 'bridge_core',
        'engine_seed', 'plugin', 'pair', 'copy', 'copy_press',
        'carry_gate',
        'bond_fallback', 'off_target', 'for_gold', 'free_bench',
        'levelup', 'refresh', 'deploy',
    })
    # : war 标签集,含 refresh——war 模式不滤 refresh,D 是一等花钱通道
    # : (授权仍由 V_D 批口径评分+interest_rule EV 门覆盖,标签集只管在场)
    war_tags: frozenset[str] = frozenset({
        'line_carry', 'line_opportunistic', 'bridge_core',
        'engine_seed', 'plugin', 'pair', 'copy', 'copy_press',
        'bond_fallback',
        'carry_gate', 'off_target', 'for_gold', 'free_bench',
        'levelup', 'deploy', 'refresh',
    })
    # : P1 末窗支出降格总开关:True = 预算不足局把定向投资授权降格为减损保板;
    # : False = 回退基准(A/B 对照分支)
    p1_exit_downgrade_enabled: bool = True

    # ===== 概率校准的刷新预算 =====
    # : 塌缩带归零线 ω:refresh_prob(当前级,目标费)/refresh_prob(峰值级,目标费)
    # : < ω → 该帧刷新预算归零;比值由 cw_shop_odds.REFRESH_PROB 表逐帧导出,
    # : 禁第二概率口径(标定字段,网格 {0.05,0.1,0.2} 多分支同过取最小者)
    omega_collapse_ratio: float = 0.1
    # : 有望帧帽真分位 q:帽 = ⌈−ln(1−q)·E_find⌉;E_find 来自
    # : cw_shop_odds.expected_refreshes_for_card(level,目标费,target_star=2,owned=j);
    # : 实际绑定面 = E_find=0 帧(帽归零 = 搜索价值归零)
    refresh_find_quantile: float = 0.8

    # ===== 血预算停手·终止分支(P1 止损转支出) =====
    # : 总开关:True = 守钱局面存活概率上界 S0≤ε 时释放当轮转化路径,恒接入;
    # : False = 回退基准(A/B 对照分支)
    terminal_release_enabled: bool = True
    # : 守钱局面存活概率上界释放阈 ε:S0 = Π 单发穿透场条件胜率 ≤ ε → 终止分支
    # : 触发。默认 0.03 = 诚实带 [0.03,0.10] 的下沿档。适用范围 P1 only
    # : (谓词内 state.plane==1 硬门),不消费 p2_cond_loss_table/p_win_p2_by_rung
    terminal_survival_eps: float = 0.03

    # ===== 成型停手纪律 =====
    # : 停手语义恒接入调用。本值 = 停手覆盖轮全局下界,实际覆盖轮 =
    # : max(锁定线 typical_form_round, 此值);用下界而非固定轮,避免固化
    # : 「早成型阵容多买两轮」偏差
    formed_stop_min_round: int = 7
    # 等级不作为独立门槛:等级通过上场完整性进入 form_ok 判定

    # ===== 相位观测与授权 =====
    # 兜底门判据 = 板面真收敛到 ≥2 过渡体系(非分数可达性);form_score 降级纯遥测观测,不进判据
    # : 兜底局(意向未锁)form_ok 的轮数下限:即使两体系早凑齐,r5 前板面人口/星级仍薄,保守留 FORM(地板 20 允许买牌强化,不亏)
    phase_fallback_min_round: int = 5
    # : 兜底局 form_ok 的有效体系数下限:有效体系数 = ``_engines_count``
    # : (deployed 口径)+ hp_charge_stack 型全局累积角色豁免(上场 2★ 计 1)。
    # : 取 2 = 四体系两两组合才算过渡成型,单体系点火≠成型
    phase_fallback_min_engines: int = 2
    # : boss 跌破利息档窗 node_type 缺读兜底轮:boss 窗主判据 = 节点图
    # : node_type ∈ boss_round_node_types,本值仅缺读兜底(P1 末节点恒为 boss,r≥9)
    boss_window_fallback_round: int = 9

    # ===== 层3:板面查表评分 =====
    # : 剩余战斗节点估计的缺省兜底:plane_node_table 缺失/裸 session 时退此值;
    # : 有表时由 ev.battles_left_plane 逐轮推导(层3 score_state 的 power 视界仍用本值)
    battles_left_est: float = 5.0
    # : 利息封顶档(50 金息律,5 金/轮)
    interest_cap: int = 5
    #: 息 EV 折算轮数(消费面现状见 ev 层)
    interest_rounds: float = 5.0
    #: 档位分数部分(recipe 档 → 小数 rung 的插值系数;未标定)
    rung_frac_per_recipe_tier: float = 0.3
    # : 买侧 C_interest 的回档折中视界:跨利息档 C = 档数 × min(R跨位面, 此值);
    # : 3.0 = 回档账下界(破档后 1-2 轮回档,息损 1-3 金)与平面 R 上界(≈20-23)的
    # : 折中;只覆盖买侧 CwActionBuyCardParam,刷新/升级保持平面 R 上界不动
    interest_recovery_rounds: float = 3.0
    # ===== P2 段 V_D 修法(常数归本层,可 A/B 注入) =====
    # : P2 段 V_D 口径总开关:False = 回修法前行为(A/B 基线分支);P1 分支
    # : 与开关无关,逐位不动
    vd_p2_enabled: bool = True
    # : P1 收益侧战斗期望掉血 = 条件败局伤害线性拟合的截距
    # : (败局伤害 = 截距 + 斜率 × 成型档,遥测拟合)。语义 = 「打了但输了」的
    # : 伤害期望,与 V_D 收益式的 Δwin_rate 相乘不双计(无条件均值会双计)
    vd_p1_loss_intercept: float = 11.32
    #: 同上**斜率**(每级成型档;遥测拟合,负号=成型越高败局伤害越低;
    #: rung 域 0-3,越界钳制在消费函数)
    vd_p1_loss_slope_rung: float = -0.37
    # : 连胜 EV 地板(discipline._streak_floor)的条件败局伤害拟合表
    # : (encounter/boss;battle 复用 vd_p1_loss_*,不立第二份)。口径 = 「打了但输了」
    # : 的期望,与胜率相乘不双计,误用无条件均值会系统性低估;boss 斜率 CI 含 0 → 退常数
    streak_floor_loss_damage: dict[str, tuple[float, float]] = field(
        default_factory=lambda: {
            'encounter': (24.32, -4.53),
            'boss': (26.71, 0.0),
        })
    # : 连胜 EV 地板胜率表(节点类型 × 成型档),取注入后值 p_injected
    # : (语料实测 + plaza 先验只进 rung≥2、share≤0.25);键域 0-2(消费侧成型档封顶 2)
    streak_floor_win_rate: dict[str, dict[int, float]] = field(
        default_factory=lambda: {
            'battle': {0: 0.009, 1: 0.356, 2: 0.315},
            'encounter': {0: 0.038, 1: 0.026, 2: 0.264},
            'boss': {0: 0.077, 1: 0.027, 2: 0.187},
        })
    # : P2 掉血期望,条件败局伤害口径(与 Δwin_rate 相乘不双计;=「打了但输了」
    # : 的期望)。取语料上沿(删失剔除 hp≤1 死亡行 → 低估方向),量级未标定,
    # : 只作「P2 掉血更贵 → 找件账方向上调」的方向修正,不得以「P2 胜率≈0」论证抬升
    vd_p2_loss: float = 20.05
    #: P2 穿 50 段回档轮上界(P2 收入 13-19/轮 → 回档 ≤2.31 轮;
    #: C_dec 的 Δinterest × min(R,此值))
    vd_p2_recovery_rounds: float = 2.31
    # : 富余金流动性影子价 ρ:纯富余段 C_dec 下界 = 0 后的期权项上界,起步 0
    vd_p2_liquidity_rho: float = 0.0
    # : 板深单位值(板深 = 可上阵件数,板面形态维之一,非单卡拆分;骨架占位未标定)
    depth_unit_value: float = 2.0
    #: 追级 EV 单位值(层2 查表项「追级 EV」:等级→部署
    #: cap→板深的期权价值;小数等级=level+xp 进度比,单击经验
    #: 即分数性推进;未标定)
    level_unit_value: float = 1.0
    # : 目标件持有进度项:持有域内 ∈ 当前目标集的件数 / 基线,封顶计值
    # : (集合隶属计数,非单卡边际拆分)——防 cap 饱和时买入恒 0 分被非正分拒。
    # : base 已标定 = 9
    target_hold_value: float = 3.0
    target_hold_base: int = 9
    # : 目标件持有进度项天花板系数:targets = min(此系数, n/base) ×
    # : target_hold_value,顶格不再 = 满形态;0.8 为网格标定值(1.0 无单独增益)
    target_hold_cap_frac: float = 0.8
    # : 引擎分数进度项单位值(每满进度引擎;对小数进度余量暴露,与 rung 整数档
    # : 互补不双计,0 = 关闭)。依据 = 档位边际(e0→e1 +1.4 / e1→e2 +1.6 金/轮),
    # : 买进度件是正期望期权暴露;标定 1.0,2.0/4.0 过冲会让进度件挤掉目标件买入
    engine_frac_unit: float = 1.0
    # : 核心升星价值项单位值(过渡核心 2★):持有域内 star≥2 且 ∈ 目标集
    # : (意向目标 ∪ 引擎件)的件数 × 此值,deployed 全额、bench 折减——
    # : 修升星投资被系统性低估(engines 封顶后换阵卖 2★ ≈0 分);0 = 关闭
    core_star_unit: float = 3.0
    # : 3合1 中间进度项单位值 = 目标件第 2 份 1★ 的期权暴露(core_star 只覆盖
    # : star≥2,第 2 份买入在各评分维零增量会被非正分拒)。每名只计第 2 份
    # : (第 3 份 merge 后由 core_star 承接,不双计);deployed ×1.0 / 纯 bench 折减,0 = 关闭
    merge_progress_unit: float = 3.0
    off_target_sell_bias: float = 0.5
    # ===== 成型补充偏置 =====
    # : 未成型(引擎<2)+ 引擎件候选在跌破利息档窗(r≥5 P1,非应急)时,
    # : 把 0/小负分买入顶成正分;只顶 val ∈ [-interest_rounds, +0.5]
    # : (emergency 息崖与深负分不被翻越),0 = 关闭
    forming_bias: float = 5.0
    #: 成型补充偏置的顶分上沿(原分 > 此值不加偏置——不叠加已正分买入,
    #: 防「高单位下进度件挤掉目标件」过冲)
    forming_bias_val_max: float = 0.5
    # ===== 体系集中度(候选层配方亲和) =====
    # : engine_seed 板面配方亲和过滤开关:True = 板面已有未成型体系时,新体系
    # : 引擎件不生成候选(散买断,空窗/成型可开新);False = 全引擎件见即买
    engine_affinity_enabled: bool = True
    # ===== 买侧通道锁定目标约束 =====
    # : 锁定帧(cw_intention.locked_buy_scope 非 None)时,off_lock_buy_tags 覆盖的
    # : 买通道候选中「目标件 ∉ 锁定目标体系集」者层3评分减 off_lock_buy_penalty
    # : (降级非禁绝,板面差分显著为正仍可过;填充通道不硬禁)
    buy_lock_constraint_enabled: bool = True
    # : 约束覆盖的买标签:line_opportunistic / bond_fallback 两通道
    off_lock_buy_tags: frozenset[str] = frozenset({
        'line_opportunistic', 'bond_fallback',
    })
    #: 非目标件降级分(设计推断,sim 校准;量级=target_hold_value 同阶,
    #: 让非目标件在同轮竞争中让位目标件,且与形成偏置(forming_bias)
    #: 同阶以抵消其对新体系引擎件的顶分)
    off_lock_buy_penalty: float = 3.0
    # : 末轮围栏:位面末轮 boss 窗(discipline.plane_last_battle 口径)时,
    # : line_opportunistic 的非目标件直接拒——末轮买入无恢复轮次;
    # : 目标件+填充(bond_fallback)不覆盖
    off_lock_final_fence_enabled: bool = True
    # ===== evolve 换人事务锁定目标件保护 =====
    # : 锁定帧(cw_intention.locked_faction_scope 非 None)时,演进提案中
    # : 「目标体系 ∉ 锁定体系集」者在最优选择序(_best_option)减
    # : evolve_off_lock_penalty(降级非禁换——禁换会伤,全部机会均 off-lock 时照选最优)
    evolve_lock_constraint_enabled: bool = True
    #: off-lock 演进提案降级分(与 off_lock_buy_penalty 同阶设计:
    #: 让非锁定线提案在同轮竞争中让位锁定线;量级=一档
    #: _TIER_WEIGHT 的 3 倍,跨档压制单档优势)
    evolve_off_lock_penalty: float = 3.0
    # ===== 成型后引擎丢失修法(两件独立 A/B 通道) =====
    # : 件1·引擎下界守卫:True 时 execute_replacement 若事务净效果使过渡引擎数
    # : (cw_battle_calib._engines_count 口径)从 ≥2 跌破 2,被拆体系的 deployed
    # : 贡献件获新线同级留场资格(「换人可以,拆引擎不行」;只保「不卖」不保「在场」,末轮无回场窗)
    evolve_engine_guard_enabled: bool = True
    # : 件2·末轮演进冻结:True 时位面末窗(剩 ≤1 轮;位面轮数 = 节点序列场字段
    # : 现值长度,默认 P1=9/P2=7)的演进换档(undeploy/sell 非空的拆板事务)
    # : 冻结不发出,纯加深(deploy-only)与填位照旧——末轮换档无回场窗
    evolve_final_freeze_enabled: bool = True
    # ===== 引擎补完守卫 =====
    # ===== 补完缺口 owned 口径 =====
    # : 补完事务缺口判定的 owned 计数口径,True = distinct 名单数:同名副本是
    # : 3合1 升星素材非配方件,board 同名唯一 → 副本永远不可上,逐件计数会造出
    # : 「永远填不满的幻影缺口」;False = 全羁绊逐件计数(首版口径)
    engine_complete_distinct_owned: bool = True
    # ===== 补完保护集分级 =====
    # : 触发 = 补完事务 undeploy 常规候选枯竭(deployed 全保护)且缺口体系
    # : 连续被选 ≥4 轮。按分级序降级换人:G0 非引擎锁定线件 → G1 未成型
    # : 引擎件 → G2 已成型引擎件/pair 成员/希儿系贡献件恒不可动;False = 不硬拆
    engine_complete_grade_down: bool = True
    # ===== P1 早期新件买入门(双条件窗:缺件密度 × 利息档口径) =====
    # : True 时 arbiter.gold_floor 对满足窗的 CwActionBuyCardParam 放行
    # : 「买入后同利息档」的购买(窗语义见 discipline.p1_early_gate_open 与
    # : arbiter 的逐笔利息档/单轮上限检查);False = FORM 地板照旧全拒(A/B 基线分支)
    p1_early_gate_enabled: bool = True
    # : 窗的缺件密度门槛:配方对方向未持有 distinct 对成员数 ≥ 此值才开窗。
    # : 现行无行为消费点(读端已随旧决策栈退役,配置项保留);取 6 =
    # : 「板面远未覆盖配方对」的语义守卫
    p1_early_min_missing: int = 6
    # : 单轮放行笔数上限(防 r1 扫店:同利息档口径下连买 1费可达 2-9 笔);
    # : 取 1 = 「目标件刷新出现 = 唯一最高优先级,只买它」;
    # : 每轮增量支出 ≤3 金,息损上界 = 档内 0
    p1_early_round_cap: int = 1
    # ===== 稳态 CwActionLevelUpParam 多击组 =====
    # : True = arbiter 末段在进轮 cap 满 ∧ bench 有方向件时发 [CwActionLevelUpParam]*clicks_to_next_level
    # : 整组,每轮至多一组;False = 仅在轮内 deploy_cap 拒绝触发补偿时发出。只适用 P2+(P1 由补偿分支覆盖)。
    levelup_multihit_enabled: bool = True
    # ===== P2 核心件首件同档买入门 =====
    # : True 时 P2 段(plane≥2)意向核心(v3_core_names)的首件(working 现持无同名)
    # : 在 gold_floor 拒绝前放行买入;单轮至多 1 笔,不走定向刷新。
    p2_core_firstpiece_enabled: bool = True

    # ===== press 通道:目标外同名副本压牌库购买(5 参数) =====
    # : 全通道总闸:True = press 分支+candidates 守卫豁免分支+三相位地板前置分支+检查器发出同步开;
    # : False = 通道整体不评估,现行为零漂移。默认开。
    press_channel_enabled: bool = True
    # : band 推导质量线,仅 lv≥7 中后段生效;守卫参数非行为旋钮。
    press_band_cum_threshold: float = 0.50
    # : press 通道开域上界:lv≤此值 ∧ plane==1 才生效;带自洽闸参照系 press_band(此值)={1,2}。
    press_channel_max_level: int = 6
    # : press 候选逐轮采纳笔数上限:单轮至多一笔压牌库副本(轮键计数,同 p1_early_round_cap)。
    press_copy_round_cap: int = 1
    # : 同档/1费豁免分支(三相位共用前置)逐轮放行笔数上限;取 2 因该分支覆盖方向内候选+press 候选两股。
    press_exempt_round_cap: int = 2


    # ===== 末窗星级定向授权 =====
    # : P1 末窗承接缺口 gap>=1 时对同名副本买入给定向授权:candidates 层放行副本候选生成
    # : (r410 守卫+方向门)+ arbiter 非正分门放行副本;地板族/copies_cap/r408 同轮守卫/bench 容量照常覆盖。

    # ===== M-A 定向刷新授权窗 =====
    # : P1 末窗缺口 gap>0 且存在追名 peak≥2 的目标件(某名 star 加权在手副本 ∈[2,3),距 3合1
    # : 只差最后一张)时,向刷新开放有界预算;只覆盖刷新维,买候选走既有路径不动;copies_cap/r408/bench 照常覆盖。
    directed_refresh_per_round: int = 2
    # : 每局刷新总上限(非绑定的声明性约束):预算放行的每次刷新照付刷价,金账户由 simulate 真值扣减。
    # : 想加量调 directed_refresh_per_round 或授权窗宽度,不是本值。
    directed_refresh_game_cap: int = 6

    # ===== 未成型期姿态:泄息通道(release)与换线判据参数 =====
    # : boss 税分位基准组 {P50, P75, P90}:sim 批网格标定接口,非运行时值。
    boss_tax_anchor_group: tuple[float, float, float] = (32.0, 34.0, 36.0)
    # : 边际战力代理 Δhp·普通战(轮内去均值,hp/场;语料 166 局 5→6 人实测);弱信号非单调,只作敏感度分支。
    delta_hp_normal: float = 1.96
    # : 边际战力代理 Δhp·boss 层(裸差分,hp/场;P1 boss 全在 r9 轮次混杂极小)。
    delta_hp_boss: float = 4.30

    # ===== P2 生存批:换线存活轮数门 =====
    # : P2 节点损血表:节点型→无条件期望损血(正数);本表不进任何行为公式——
    # : 决策层与阈值层一律吃 p2_cond_loss_table,本表只是标定基准。node_type 缺读兜底=normal,reward 零损。
    p2_node_loss_table: dict[str, float] = field(default_factory=lambda: {
        'normal': 10.16, 'encounter': 12.00, 'boss': 15.50, 'reward': 0.0})
    # : P2 条件败面损血档:输了战斗这一条件下的期望伤害;两态决策层损血幅度唯一源
    # : (E[损血|板强]=(1−p_win(rung))·本表);reward 零损档同上表。
    p2_cond_loss_table: dict[str, float] = field(default_factory=lambda: {
        'normal': 12.77, 'encounter': 13.33, 'boss': 15.50, 'reward': 0.0})
    # : P2 损血标定家族版本号:任一 P2 损血标定值/消费口径变动必须递增并随批重锁;
    # : 披露面只有本字段(sim 台账 manifest 不承载)。
    p2_loss_calib_version: int = 1
    # : 定向刷新存在性名集的「高费强件」费用下界(只覆盖刷新存在性名集,买侧名单不覆盖;
    # : 消费点 = filters._refreshable_names);依据 = sim 实证高费高星战力优势。
    directed_refresh_high_cost_floor: int = 4
    # : C4 两态口径 p_win 表:成型度 rung(0-2 钳制)→P2 战斗条件胜率;值出处 = sim Δ池分支
    # : 分 rung 胜占比实测(k3 桶折叠并入 k2);rung 采样坐标 = cw_battle_calib._settle_rung
    # : (board 全集+星徽,deployed 域,0-4 钳到 0-2)。只有 sim 档样本:低档 p_win 偏低估,门偏紧。
    p_win_p2_by_rung: dict[int, float] = field(default_factory=lambda: {
        0: 0.016, 1: 0.413, 2: 0.657})

    # : R3 撤销出口①证据组 A:核心可达却连续 N_req 轮未现的容忍概率 ε;N_req 闭式 =
    # : ⌈ln ε/ln(1−q)⌉(q = 单轮出现率,构件同再遇窗口);ε=5% =「可达却连续缺席」压到
    # : 二十分之一以下才构成断供证据。消费点 = cw_intention.core_miss_n_required / _revoke_alt_evidence。
    revoke_miss_tolerance_eps: float = 0.05
    # : R3 撤销出口①证据组 B:异线资产厚度下限,厚度口径 = _asset_thickness(终局件星级当量);
    # : 取值 = 随机厚度基线曲线 f0(a) 的 5% 分位点。现行值 5.0 按旧口径测得,口径变更后未重测;
    # : 新口径下 5 的通过率低于名义 5%,门槛偏严=保守,继续服役。
    revoke_evidence_min_thickness: float = 5.0

    # ===== DirectorV2 备战循环 =====
    # : 无开关:接入调用即唯一生产路径,回退 = git revert。

    # ===== 层4:预算仲裁(约束清单) =====
    # : 执行约束名序:仲裁器按序施加,filters/arbiter 按名映射实现。
    constraints: tuple[str, ...] = (
        'gold_floor',          # 金≥地板(地板按覆盖态分派)
        'interest_rule',  # 利息档保持/满息结余
        'bench_capacity',      # bench 9 槽(含本轮已采纳买)
        'copies_cap',          # 同名星级加权 ≤3 份
        'same_round_mutex',    # 同轮已买禁卖/已卖禁买(r408 族)
        'boss_levelup_ban',  # 升级 EV 总账门(名字带 boss 但对全部节点生效)
        'deploy_cap',          # 上阵数 ≤ max_units
    )
    #: 地板表(金≥地板;覆盖态分派——审计表 gold 行的消费值)
    war_floor: int = 30           # 战力模式地板(计划内补强非 panic)
    rebirth_floor: int = 20  # 应急保留重生基数
    # : 利息线覆盖通道,纪律视图专用非标定旋钮:None=用派生利息线;ALL IN 窗注入 0(唯一清零路径)。
    # : A/B 常量注入面只留 interest_cap 一个旋钮。
    interest_floor_override: int | None = None
    # : boss 轮判定(node_type='boss';P1 r9 兜底同样适用)。
    boss_round_node_types: frozenset[str] = frozenset({'boss'})
    #: CwActionLevelUpParam 等级上限(封顶 10)
    level_max: int = 10
    #: bench 槽容量(游戏常数 9)
    bench_capacity: int = 9

    # ===== 词缀消费面三开关 =====
    # 词条语义出处见 cw_comps.STRONG_ENV_MECHS / RUST_AFFIX_NAME 注释。
    # : H1 = 环境判据最小生效轮(位面内轮次,1-based;防位面切换首帧词缀误判的观察期),默认 1。
    line_env_lock_min_round: int = 1
    # : H2②:库藏生锈在场(cw_comps.RUST_AFFIX_NAME ∈ enemy_affixes)时豁免 opening/过渡 hold——
    # : 每件滞留 = 敌 +3%伤/-4%减伤(competitors.md:45),滞留代价随件数单调上升,压倒攒件机会成本。
    rust_wear_release_enabled: bool = True
    # : H3:opening hold(P1 r≤2)收窄——仅当前节点非战斗类才 hold
    # : (node_type ∈ opening_hold_battle_nodes → 不 hold);node_type 缺失(None)维持 hold(保守降级)。
    opening_hold_battle_gate_enabled: bool = True
    # : H3 战斗类节点型名单(来源 = 备战帧节点型顶部标签 OCR 词表);
    # : 不确认是否战斗的类型不入集 = 维持 hold(保守侧,不猜)。
    opening_hold_battle_nodes: frozenset[str] = frozenset(
        {'战斗', 'boss', '遭遇', '精英'})
    # : H2① 数据层:库藏生锈每件滞留的敌方增益份额与计件上限;语义出处 = competitors.md:45
    # : (敌伤 +3%/敌减伤 −4%,最多 10 件,游戏内实采)。只承载账面,无行为分支——
    # : 现有动作空间无翻转点,行为分支不合入;重评触发器 = 证明测试 test_cw_w607_h2o_verdict 翻红。
    rust_hoard_damage_share: float = 0.03
    rust_hoard_penalty_cap: int = 10


    # ===== 完备性审计表 =====
    # : 资源维 × 回合态维矩阵;每格 = constraints 内的约束名,或 ('none',显式声明原因);
    # : 禁止空格(检查项 decision_v2_arbiter_matrix 校验无空格 + 约束名存在)。
    audit_matrix: dict[tuple[str, str], tuple[str, ...] | tuple[str, str]] = field(
        default_factory=lambda: {
            # (资源维,回合态维) → (约束名...) 或 ('none',原因)
            ('gold', 'boss'): ('gold_floor', 'interest_rule'),
            ('gold', 'emergency'): ('gold_floor',),
            ('gold', 'mode'): ('gold_floor', 'interest_rule'),
            ('bench', 'boss'): ('bench_capacity',),
            ('bench', 'emergency'): ('bench_capacity',),
            ('bench', 'mode'): ('bench_capacity',),
            ('slot', 'boss'): ('boss_levelup_ban',),
            ('slot', 'emergency'): ('bench_capacity',),
            ('slot', 'mode'): ('deploy_cap',),
            ('round_mutex', 'boss'): ('same_round_mutex',),
            ('round_mutex', 'emergency'): ('same_round_mutex',),
            ('round_mutex', 'mode'): ('same_round_mutex',),
        })
    #: 审计表两维的显式枚举(新增动作类型/资源维时审计表强制过检)
    audit_resource_dims: tuple[str, ...] = ('gold', 'bench', 'slot', 'round_mutex')
    audit_round_state_dims: tuple[str, ...] = ('boss', 'emergency', 'mode')

    def interest_floor(self) -> int:
        """利息线单一源:派生 = interest_cap × 10(恒等式:满息平台 = 封顶档 × 10 金)。
        覆盖通道 = ``interest_floor_override``(仅纪律视图 ALL IN 清零,非标定旋钮)。
        """
        if self.interest_floor_override is not None:
            return self.interest_floor_override
        return self.interest_cap * 10


# : 默认注册表;A/B 时构造改动副本注入 DecisionV2Strategy。
DEFAULT_REGISTRY = DecisionV2Registry()
