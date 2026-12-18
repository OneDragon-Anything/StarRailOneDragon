"""字段投影完备性审计注册面:把全部 GameState Field 域字段按「游戏侧变更是否会造成 observe 失配」
分类申报。四态:write_end = 变更都有投影写端;absorb_rule = 有吸收规则承接无写端变更;
observation_only = 有观察读端零逻辑写端;process_only = 无观察读端——后两态结构上不可失配。
维护:新增字段必须在 PROJECTION_AUDIT 登记行(缺失 = 完备性测试红),行内容禁运行时改写。
"""
from __future__ import annotations

from dataclasses import dataclass

#: 审计状态枚举(语义见模块 docstring;禁扩静默,新状态须先过架构裁决)。
AUDIT_WRITE_END: str = 'write_end'
AUDIT_ABSORB_RULE: str = 'absorb_rule'
AUDIT_OBSERVATION_ONLY: str = 'observation_only'
AUDIT_PROCESS_ONLY: str = 'process_only'
AUDIT_STATUSES: tuple[str, ...] = (
    AUDIT_WRITE_END, AUDIT_ABSORB_RULE, AUDIT_OBSERVATION_ONLY,
    AUDIT_PROCESS_ONLY)


@dataclass(frozen=True)
class ProjectionAuditRow:
    """一个状态容器字段的投影完备性申报行。
    - status:四态之一(AUDIT_STATUSES);
    - basis:一行依据(写端机制名 / 吸收规则符号名 / 不可失配的结构理由),写机制名不写会话局部指代。
    """

    status: str
    basis: str


#: 全字段审计表,键 = GameState Field 域字段名(完备性测试:
#: GameState 全部 Field 域 ⊆ 本表,本表键 ⊆ Field 域)。分组注释与表行同序。
PROJECTION_AUDIT: dict[str, ProjectionAuditRow] = {
    # —— 节点族(观察覆盖,派生规则写端)——
    'node': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='派生规则四条分支(备战解析/弹窗/位面过渡/BOSS简报)write_logic + 两帧确认门'
              ';商店查链目标 = 生效序与镜像最新者'
              '(_shop_panel_type_target,20260918-reconcile 第 11 例)+ '
              '类型直定倒退免疫(镜像序领先丢弃留证);观察每帧覆盖'),
    'node_path': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='链写端 = 备战帧链读 + maybe_emit_chain_diff 两帧确认;'
              '基线开局写定'),
    'node_path_baseline': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='开局写定恒稳,整局不被链读覆盖'),
    # —— 单位域(可失配面核心;吸收规则族)——
    # 星级读数 = 席位单元属性(非独立状态容器字段),识别层单帧抖动的吸收规则 =
    # star_two_frame_gate(槽位锚定 + 两帧一致才采新;logic_rand 基线直采不入门,其余基线生效)。
    'deployed': ProjectionAuditRow(
        status=AUDIT_ABSORB_RULE,
        basis='deploy/sell/swap 投影写端(单字段视图整值替换,'
              '状态容器合并)'
              ' + 行内纯重排采新'
              '(deploy_slot_reorder,20260918-reconcile 第5例收尾;'
              '吸收口径 = 子表内单元级多重集相等,换排不吸收)'
              ' + 星级抖动门采新(star_two_frame_gate,槽位锚定+两帧一致)'
              ';星级抖动门对 logic_rand 以外的基线(observation / carried /'
              ' logic)生效(logic_rand 基线直采)'
              ' + 未知格吸收(unknown_slot_masked:观察值的未知格按推算值同一格'
              '填上后相等,或落在推算值的格数之外;logic_with_unknown_mismatch:推算值自带未知格,差异只留证据)'
              ';角色左上角件(corner_equip)没认出沿用现账(对账层续接,读屏只认部分骇客改件)'),
    'bench': ProjectionAuditRow(
        status=AUDIT_ABSORB_RULE,
        basis='buy/sell/deploy/swap 投影写端 + 星级抖动门采新'
              '(star_two_frame_gate,槽位锚定+两帧一致)。已知缺口:投资卡'
              '随机授予现无写端无吸收(申报表族 2026-09-19 拆除待重设计),'
              '命中照真失配停'
              ';星级抖动门对 logic_rand 以外的基线(observation / carried /'
              ' logic)生效(logic_rand 基线直采)'
              ' + 未知格吸收(unknown_slot_masked:观察值的未知格按推算值同一格'
              '填上后相等,或落在推算值的格数之外;logic_with_unknown_mismatch:推算值自带未知格,差异只留证据)'),
    'back_layout': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='识别口径真值(三信号裁决 = cw_back_layout,观察侧写),'
              '零逻辑写端'),
    'tracked_account_observed': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='观察状态簿记(接管失效/reconcile 锚定写),无 OCR 读端'),
    # —— 经济与成长 ——
    'gold': ProjectionAuditRow(
        status=AUDIT_ABSORB_RULE,
        basis='buy/sell/levelup/refresh 投影 + 结算真值收尾 '
              '(settle_truth:边界收入随结算入账,boundary_income_credited 留证)。'
              '晶矿随机金走逻辑随机态,写端申报:生成写 = ore_reward_attach'
              '(挂接入口,含 rekey 重挂),兑现写 = collect_ore 上报'
              '(logic_rand_outcome 行收尾;正本 = flow/projection_contract.md §2);'
              '投资卡随机授予仍无写端(申报表族 2026-09-19 拆除待重设计),'
              '命中照真失配停'),
    'level': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='买经验上报升档直写(f810f2454 投影补 level 域)+ prep 分支'
              '推进(xp_apply_clicks 单一源)+ 观察覆盖'),
    'xp': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='买经验上报/prep 分支推进(xp_apply_clicks)+ 观察覆盖'),
    'streak': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='纯观察读面(结算带符号 vs 备战 magnitude 双源留证),'
              '零逻辑写端'),
    'pending_loss': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='败态登记暂存金额(战斗结算失败分支写,轮首收入败补支消费即清;'
              'sim 写端 = sim/cw_sim_backend;实机写端候结算屏败局观察)'),
    'shop_locked': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='整店锁(字段先行占位:动作词表无锁通道,首版恒解锁;'
              '实机写端候实机补档)'),
    'diamond_count': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='宝钻计数(UI 可见;补给带钻选项授予写端 = sim 后端;'
              '实机写端候实机补档)'),
    'hp': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='结算覆盖 apply_settlement_cover(唯一真值入口)+ 宝物加血'
              '投影(EffectLedgerBridge)+ 词缀域写尾回调先验重算'
              '(write_prior,敌后破坏/退化两删除分支经 cw_opening_hp.'
              'on_enemy_affixes_logic_write,与开局先验同通道;mid-run '
              '〔节点窗在动〕跳写守卫住回调);写闸 §3.2.13'),
    'level_up_cost': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='识别真值(None=未读到禁兜底),零逻辑写端'),
    'deploy_cap': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='识别口径真值(双帧一致采信门),零逻辑写端'),
    'team_size_used': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='识别口径真值(「X/Y」的 X 团队规模占用数,超限读数双帧一致'
              '采信门 read_paddle_pair_confirmed),零逻辑写端'),
    # —— 主角光环(选中卡位 / 候选名单 / 主角槽 / 归属槽 / 光环名)——
    'aura_selected_slot': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='被选中的光环卡位读面(光束读区),观察上报唯一写端,零逻辑写端;'
              '画面附加域,离屏清场'),
    'aura_select_opts': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='主角光环选择屏候选名单读数(走观察标准化门,注册表 svc.spot_lights):'
              '观察上报函数唯一写端(经 logic 通道落地屏上读数,无规则推算写端);'
              '与 aura_selected_slot 同一次观察同帧同源写'),
    'aura_protagonist': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='中央主角槽显示角色名读数(观察每帧现读,确认前就可读;与确认点击后'
              '动作上报写的 chosen_aura/aura_slot 是两个阶段):观察上报函数唯一写端'
              '(经 logic 通道落地屏上读数,无规则推算写端)'),
    'aura_slot': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='写端 = 备战光标观察(obs/cw_aura_cursor,读前排四槽头顶带)+ 选主角光环'
              '动作上报 report_action_pick_aura_param(仅光环给前排角色时写)+ 取消替换'
              '回滚 rollback_pick_aura;识别域只到前排,光环给后排角色时观察纠正不到'),
    'chosen_aura': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='选主角光环动作上报 report_action_pick_aura_param(确认点击发出后'
              ' write_logic,位面重选覆盖)+ 取消替换回滚 rollback_pick_aura;'
              '零观察读端(备战屏无光环名识别)——观察覆盖逻辑态结构上不可达'),
    # —— 盗火行者「可转化」标记 ——
    'phainon_convert_ready': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='白厄卡片上部紫色标记读面(obs/cw_convert_marker),备战观察唯一写端,零逻辑写端'),
    # —— 局级事实(开局写定恒稳族)——
    'selected_difficulty': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='开局写定恒稳(cw_strategy_manager 职级写入)+ 观察覆盖'),
    'game_mode': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='标准/超频两屏无建档,写端接入调用前申报位(§3.1.2)'),
    'enemy_difficulty': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='非单调识别真值(§3.2.14),零逻辑写端'),
    # —— 局级观察面 ——
    'plane_bosses': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='位面 boss 名(简报读数/位面详情实采写门;开局写定恒稳族)'),
    'active_env': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='动作落地相获得链写(gain_invest_env)+ 观察覆盖'),
    'enemy_affixes': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='开局写定(简报/位面详情实采写门;位面详情写门随机态分支'
              '走 observe 覆盖转正,T-45)+ 获得链删除分支(敌后破坏失效'
              '删除 + 退化形态的只供策略算分的实现分支取尾删除,均经 _select_write 择道随机态)'
              '+ 观察覆盖'),
    'shop_refresh_cost': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='刷新费现场 OCR(live)+ sim 开店呈现写回(观察通道,'
              'kernel 渲染 world_shop_refresh_cost 现算;零逻辑写端)'),
    # 免费刷新剩余次数 = 状态容器字段 free_refresh_left(审计行见下方家族块);
    # 付费/全量两计数在效果账本 ActiveEffectInventory,不在本表
    'prev_node_spent': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='上节点花费位(§3.3.9,仅逻辑写)'),
    'free_refresh_left': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='商店免费刷新剩余次数(屏上「免费刷新 N」观察真值;观察写端'
              ' = 入口观察漏斗刷新钮三态锚定,免费态识别标志次数/付费域识别标志 0/判不出'
              '跳写)+ 动作扣减/发放登记 logic 直写(burst 桥/节点边界桥/'
              '合成事件分支三发放写端,后者宿主 = cw_effect_inventory;观察'
              '覆盖失配走 Field 既有安灯)'),
    'encounter_refresh_left': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='遭遇刷新剩余次数(屏上「剩余次数：N」观察真值;观察写端'
              ' = report_screen_encounter_obs 摄入,读缺跳写;§3.4.1)'
              ' + 观察覆盖'),
    'supply_refresh_left': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='补给刷新剩余次数(屏上「剩余次数：N」观察真值;观察写端'
              ' = report_screen_supply_node_obs 摄入,读缺跳写;sim 写端'
              ' = 补给节点入口初始 left 与刷新递减;§3.4.2)'
              ' + 观察覆盖'),
    'env_refresh_left': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='投资环境刷新剩余次数(屏上「剩余次数：N」观察真值;观察写端'
              ' = report_screen_invest_env_obs 摄入,读缺跳写;§3.4.3)'
              ' + 观察覆盖'),
    'strategy_refresh_left': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='投资策略逐卡刷新剩余次数(键 = 规范卡名;观察写端 = '
              'report_screen_invest_strategy_obs 摄入「刷新次数N」,读缺键'
              ' 跳写;§3.4.4) + 观察覆盖'),
    'active_strategies': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='动作落地获得链写(gain_invest_strategy:按名字去重追加)'
              ' + 观察覆盖(持卡列表)'),
    'unlocked_experts': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='本局已解锁专家顾问(获得链 advisor 道权威写:on_env_gained/'
              'on_strategy_gained/on_equipment_gained 解锁原语,只增去重;'
              '池派生消费 = cw_pool) + 专家邀请函通道申报行缺口'
              '(pick_expert_name_unobserved,候选名观察建档批接入调用);'
              '商店出现未登记专家 = 观察覆盖采新'),
    'pending_item_grants': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='定时道具发放队列(唯一逻辑写端 = 获得链:on_env_gained 登记'
              '入队 / discharge_due_item_grants 到点消费回写),队列 = 卡文'
              '推算知识,无观察读端'),
    'pending_strategy_offers': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='策略延时 offer 倒计时队列(唯一逻辑写端 = 获得链只登记不写状态的实现分支入队'
              ' / 节点边界 tick 递减 / sim 呈现分支弹除回写),队列 = 卡文'
              '推算知识,无观察读端;实机局呈现分支不接(不对称申报,'
              'pending_item_grants 同款)'),
    'pending_strategy_grants': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='策略延时发放倒计时队列(唯一逻辑写端 = 获得链只登记不写状态的实现分支入队'
              ' / 节点边界 tick 递减 / sim 发放分支弹除回写),队列 = 卡文'
              '推算知识,无观察读端;实机局发放分支不接(不对称申报,'
              'pending_strategy_offers 同款:发放物以 equips 观察首见'
              '入账)'),
    'pending_kechuan_leaves': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='佩佩客串离场倒计时队列(唯一逻辑写端 = 具名角色工厂发放刻'
              '入队 / 节点边界 tick 递减 / sim 节点窗收尾弹除回写),队列'
              ' = 卡文推算知识,无观察读端;实机局离场分支不接(不对称申报:'
              '实机离场由游戏自己执行,后台空间变化 = bench 观察覆盖'
              '吸收)'),
    'strategy_conditional_done': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='策略卡条件发放已发标记(幂等守卫「首次」,元素 = 规范卡名'
              '或复合键 first_buy_xp#<费用>,局内恒存随快照存续),无观察'
              '读端——发放登记事实非观察投影(同族行先例 = '
              'env_grants_done);逻辑写端十处 = '
              'cw_gain_chain.check_strategy_conditional_grants(tick 位'
              '检查分支,发放成功 placed 刻追加;拒落域不置一次性标志位自愈重试)+ sim '
              '到级金发放一次性标志位写(check_strategy_level_grants 决策、sim advance '
              '双点接入调用段 + _skip_battle 记账段镜像共三点写,producer '
              'strategy_level_grant)+ 策略卡到级'
              '装备发放分支(check_strategy_level_equip_grants 直写形态,live '
              '结算位 + sim advance 双点同链,producer '
              'strategy_level_equip_grant)+ 全都要族选卡事件消耗一次性标志位'
              '(check_strategy_take_all_supply 挂补给选定上报三 applied '
              '出口,事件消耗制每事件耗 1 格,计数键 take_all#<卡名>#<序号> '
              '前缀计数 < 配额(map 银 1/金 2),producer '
              'CwScreenSupplyNode 未选域发放写端家族值)+ 策略卡首购经验'
              '桶一次性标志位(check_strategy_first_buy_xp_grants 挂买牌上报尾段,'
              'evidence first_buy_xp#<费用>,先置一次性标志位后 sim 把结果写进状态副本 '
              'xp:first_buy:* at-most-once,producer '
              'strategy_first_buy_xp_grant)+ 策略卡购买翻星消耗一次性标志位'
              '(mark_strategy_buy_star_flip_consumed 挂买牌上报 applied '
              '后尾段,纯卡名键,evidence strategy_buy_star_flip:<卡名>,'
              '翻转在落位拍先于一次性标志位写 at-most-once,producer '
              'strategy_buy_star_flip_grant)+ 策略卡节点序列改写一次性标志位'
              '(check_strategy_node_rewrite 决策、sim 节点窗开插入位置写,'
              '纯卡名键,evidence node_seq:strategy,与场字段改写值同拍'
              '同组,producer SimBackend:strategy_node_rewrite)+ 策略卡'
              '首领完成固定集一次性标志位(check_strategy_boss_completion_grants '
              '结算位链尾,纯卡名键,「下个首领」恰一次,evidence '
              'strategy_boss_completion#<卡名>,全部 placed 才置一次性标志位拒置'
              '不置自愈)+ 策略卡装备到期消失一次性标志位(check_strategy_equip_'
              'expiry 节点窗收尾,fired 非空即封与移除集是否为空解耦,'
              'evidence strategy_equip_expiry:<卡名>,_select_write '
              'rand=False 承载)+ 策略卡首领通关价值金一次性标志位(check_strategy_'
              'boss_clear_gold 结算位链尾,纯卡名键,「下一个首领」恰一次,'
              'evidence sim:engine:strategy:boss_clear_value:p<位面>r<轮>'
              ',金笔 observe 与一次性标志位 write_logic 同窗两笔)+ 策略卡完胜判定'
              '改写配额一次性标志位(check_strategy_perfect_rescue 挂 settle_confirm '
              '分支,计数形键 perfect_rescue#<卡名>#<已耗序>,前缀计数 < '
              '配额放行(表载配额 3),瞬时位写与一次性标志位写同窗相邻,producer '
              'strategy_perfect_rescue)'),
    'strategy_hp_loss_accum': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='损血档位触发累积器(「每损失20点」按当前局全程累计实际'
              '损血,发放刻取模余数结转,周期型触发器无 done 一次性标志位),无观察'
              '读端——发放记账过程量(同族行先例 = env_grants_done/'
              'ore_declared_done);唯一逻辑写端 = cw_gain_chain.'
              'check_strategy_hp_loss_grants'),
    'forge_privilege_charges_left': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='刃锻特权化剩余生效次数(锻冶专家:刃次数账权威版本,Field 缺省'
              '承载开局 1 零置位分支;消费 = 穿报刃锻支 forge_privilege_'
              'consume 笔,充能 = 获得链计数钩子 forge_privilege_recharge'
              ' 笔),无观察读端——次数 = 卡文推算知识(同族行先例 = '
              'strategy_hp_loss_accum)'),
    'forge_privilege_gained_count': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='刃锻特权化装备获得计数器(锻冶专家:刃「每获得10件」扩次'
              '账,Field 缺省承载开局 0;唯一逻辑写端 = cw_gain_chain.'
              'gain_equipment 尾段 → cw_effect_inventory.'
              'record_forge_privilege_gain,计数写通道随获得写通道),'
              '无观察读端——计数过程量(strategy_hp_loss_accum 行同构)'),
    'strategy_char_grant_bindings': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='绑定型随机角色授予名字绑定域(键 = 卡规范名,值 = 获得时点'
              '采样掷得的绑定角色名;持续型值非「首次」布尔一次性标志位,与 '
              'strategy_conditional_done 分域),无观察读端——掷骰结果非'
              '画面可读面;唯一逻辑写端 = cw_gain_effects.'
              '_make_bound_char_grant_effect(采样后 sim 门控写,live 零写'
              ':live 掷骰是猜测且本域为复制发放分支唯一判据,假绑定静默存续'
              '不可接受);消费端 = cw_gain_chain.'
              'check_strategy_node_char_grants(持卡未绑定 fail-closed 零'
              '发放留证 gain_chain_strategy_char_bind_missing)'),
    'strategy_gold_next_nodes_left': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='分期金剩余发放数状态容器(键 = 卡规范名,值 = 该卡剩余「进入新'
              '节点」发金次数;每卡独立条目非聚合槽,双持姊妹卡各键并存,'
              '与 strategy_char_grant_bindings 同形),无观察读端——剩余'
              '剩余发放数 = 卡文推算知识,游戏 UI 无读面;唯一逻辑写端两处 = '
              'cw_sim_backend._on_invest_picked(拿卡落地拍初始化,值 = '
              '注册值 gold_next_nodes_count 直接赋值,重置语义 = 排除闸'
              '下防御性默认)与 _begin_node_window 收入段分期金发放分支(发金'
              '与递减同拍),均 sim 门控写,live 零写——live 分期发放由'
              '游戏自算自显,金整字段观察覆盖收尾'),
    'strategy_bond_battle_armed': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='策略卡羁绊条件战后发放武装标记(三态 None=未观察/False='
              '已消费/True=武装;触发-发放两拍制状态载体:结算拍评估「持卡'
              ' ∧ 战斗完成 ∧ 激活羁绊数 ≥ 表载阈值」置 True,下一节点窗'
              '拍采样交付后置 False),无观察读端——条件评估真值系 sim '
              '状态副本内部判定(板面激活数),live 无独立观察通道(装备入栏 '
              '= equips 观察覆盖);唯一逻辑写端两处 = cw_gain_chain.'
              'check_strategy_bond_battle_grants(武装)/ '
              'discharge_strategy_bond_battle_grants(消费),唯一调用点 '
              '= sim 结算分支与节点窗收尾分支'),
    'strategy_bond_tier_fired': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='策略卡羁绊档位条件发放已发档位一次性标志位(逐档「首次」簿记,元素 '
              "= '<卡名>#<档位>' 复合键,first_buy_xp#<费用> 复合键同款;"
              '降档再回不弹,祈愿首达档簿记先例),无观察读端——条件评估真值'
              '系 sim 状态副本内部判定(板面激活数),live 无独立观察通道(星徽'
              '入栏 = equips 观察覆盖,不对称申报同族先例);唯一逻辑写端 '
              '= cw_gain_chain.check_strategy_bond_tier_grants(发放落位'
              '刻逐档追加,拒落域不置一次性标志位重试自愈),唯一调用点 = sim 结算分支'),
    'strategy_grants_done': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='策略卡条件发放条目已发标记(「首次」簿记,元素 = '
              "'<卡名>#<效果条目键>' 复合键,效果条目键 = faction_count/next_reward_"
              'node/reward_ore/p2_boss 封闭集(单一源 = cw_gain_chain '
              'STRATEGY_GIFT_LEG_* 家族常量,随表扩展新条目新常量;晶矿/位面-boss '
              '两腿无 placement 载体,骑同域复合串一次性标志位形),无观察读端——条件评估真值'
              '(上阵羁绊计数/节点类型/位面-节点类型合取)系 sim 状态副本内部判定,live 无独立观察'
              '通道(角色落席/装备入栏 = bench/equips 观察覆盖,不对称申报'
              '同族先例);逻辑写端三函数 = cw_gain_chain.'
              'check_strategy_gift_grants(发放落位刻逐条目追加,角色 placed '
              '才置一次性标志位,拒落域不置一次性标志位重试自愈)/ '
              'check_strategy_reward_ore_grants(策略晶矿奖励入账拍追加)/ '
              'check_strategy_plane_boss_grants(位面 boss 窗发放刻追加),'
              '调用点 = sim 节点窗收尾区'),
    'round_fresh_buys': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='轮内新鲜买入账(record_fresh_buy 唯一入口函数),无 OCR 读端'),
    # —— 持久账本 ——
    'equips': ProjectionAuditRow(
        status=AUDIT_ABSORB_RULE,
        basis='sell 回收/穿戴扣减/桥直写 + 工具动作上报写端(cw_action_'
              'report/tool_use:消耗移除与效果同笔合并写,炉随机面 = '
              'logic_rand 采样链)+ 策略卡状态副本发放具名装备写端'
              '(获得链 gain_equipment 确定发放尾追:延时发放/条件发放'
              '两通道)+ 装备库存多重集纯重排采新(equip_inventory_reorder:'
              '账面序 = 动作序、实读序 = 置信降序天然不同源,Counter 严格'
              '相等排列差异采新;数量/名字真差不吸收)。已知缺口:投资卡随机装备授予现无写端无吸收'
              '(申报表族 2026-09-19 拆除待重设计,维持待其实现批消化),'
              '命中照真失配停'),
    'consumables': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='消耗品库存读面(§3.2.16),零逻辑写端'),
    'occupied_equips': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='已穿装备位置读面(装备域姊妹面,黑板帧退役时立域;写端单一源 = CwScreenPrep 观察'
              '装配点),零逻辑写端'),
    'owned_equip_xy': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='装备库存坐标伴随域(名 → 格心坐标列表,穿装/工具记账按坐标反查):'
              '观察写端三处(备战装配点观察 CwScreenPrep / MCP 直调刷新 '
              'CwEquipInventoryRefresh / sim 占位同步 _sync_owned_equip_xy_placeholders)'
              ',全走 gs.observe 禁 write_logic(写逻辑态会把伴随域写成逻辑态,'
              '破坏 observe-vs-logic 失配告警),零规则推算写端'),
    'owned_equip_cells': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='装备栏逐格伴随读数(占用格列表 {slot, name, 名义格心},认不出格名字空串):'
              '只有观察写端,与 owned_equip_xy 同一次读、同一个派生入口'
              '(obs/cw_observe_full._owned_equip_cells_of),写端同三处'
              '(备战装配点观察 / MCP 直调刷新 / sim 占位同步),'
              '全走 gs.observe 禁 write_logic,零规则推算写端'),
    'spheres': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='晶矿视觉域(§3.2.8,点击目标非席位居民),零逻辑写端'
              '(点击摘除 = write_logic_rand 随机态写,非 write_logic)'),
    # —— 晶矿附着奖励与声明通道(附着值走随机态独立域,不进 spheres 观察面)——
    'ore_rewards': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='附着奖励随机态域(键 = 矿身份最新观察坐标,容差配对轨迹'
              '继承),无观察写端——附着值是可能世界快照非画面真值,observe '
              '覆盖结构上不可达;写端 = cw_ore_channel 挂接入口(rekey/生成/'
              '清理,write_logic_rand)+ collect_ore 兑现摘除;读端 = '
              'collect_ore 兑现,策略禁读(契约 = cw_prep_actions 模块头/'
              'select_ore_clicks docstring,消费门不可信侧口径先例 = '
              'cw_hp_policy.hp_readable)'),
    'ore_declared_pending': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='声明待兑现队列(卡文推算登记非观察投影,游戏 UI 无'
              '「待发放列表」可读;同族行先例 = pending_item_grants),'
              '无观察读端;唯一逻辑写端 = cw_ore_channel(入队电平/'
              '消费移除/位面过渡过期)'),
    'ore_declared_done': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='声明已消费标记(幂等守卫第二分支,随快照存续),无观察读端;'
              '唯一逻辑写端 = cw_ore_channel(消费追加/位面过渡过期清理)'),
    'env_grants_done': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='环境条件发放已发标记(幂等守卫,元素 (env, 条件键),局内'
              '恒存随快照存续;键清单含纯具名 first_streak/refresh_threshold/'
              'interest_threshold/dot_confirm/battle_co_presence 与键值载荷 '
              'star_grant#<名>/'
              'boss#<位面>-<轮> 周期键/dot_anchor#<位面>-<轮> 纯登记锚键/'
              'dot_battle#<k> sim 进度键/ore_open#<阈值> 晶矿开启阈值键/'
              'deploy_lock_uid#<uid> 赠卡锁完胜作用域键/bond_tier_<档位> '
              '击破档位触发器),'
              '无观察'
              '读端——发放登记事实非观察投影(同族行先例 = ore_declared_'
              'done);逻辑写端 = cw_env_grants 触发函数族单一写端族 '
              '(check_env_streak_grants/check_env_refresh_grants/'
              'check_env_interest_grants/check_env_boss_grants/'
              'check_env_dot_grants/check_env_ore_open_grants/'
              'check_env_battle_grants'
              '(发放刻/证实刻追加,dot 三键与 battle_co_presence 见'
              ' cw_game_state env_grants_done 字段注释的条件键清单)'
              '/grant_env_bond_tier(羁绊档位发放刻追加,判定住 '
              'cw_faction_callbacks.check_env_bond_tier_grants,deployed '
              '写尾门外必查)'
              '+ cw_gain_chain.on_env_gained(随机装备绑定分支 star_grant#,'
              'placed 守卫下追加;持续伤害契约锚键分支 dot_anchor#,节点窗'
              '开才写;赠卡锁分支 deploy_lock_uid#,发放刻追加);'
              'check_env_merge_grants 零 done 写'
              '(合并升星事件携带事实,无一次性封账面,显式零写非枚举遗漏)'),
    'env_grant_deploy_locks': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='环境发放角色上场锁(实例粒度,元素 (char_id, uid, 解锁序位'
              ' NodePos),发放刻由发号计数器配对赋号,无观察读端——锁状态'
              ' = 模型推导非画面读面〔实机「备战席哪张被锁」识别未建,识别'
              '专项后补〕;逻辑写端 = cw_env_grants(check_env_battle_grants'
              ' 触发发放 + check_env_deploy_lock_perfect 完胜改写)+ '
              'cw_gain_chain(环境获得链赠卡分支)三个登记入口,消费端 = deploy_move/'
              'swap_deploy 上报入口锁守卫 deploy_lock_block_reason;比对'
              '自愈无主动清理,记录滞留至局终'),
    'pending_item_opens': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='状态副本发放域〔环境∪策略〕倒计时件开盒队列(环境首例 T-34 '
              '命运礼物、策略首例偶像经济,元素 (件名, 解锁序位 NodePos),'
              '无观察读端——队列 = 卡文推算知识,战利品区板件'
              '显示另建观察域 giftbox_sight〔旁路读数留证,本队列三写端与'
              '语义不受其影响〕;'
              '逻辑写端 = cw_gain_chain.on_env_gained / on_strategy_gained '
              '登记入队双道 + '
              'discharge_due_item_opens 到点弹除(sim 进节点收尾,实机'
              '不接)+ check_env_item_open_perfect 完胜回退三个登记入口,消费端'
              ' = 开盒原语单一;到点比对自愈无主动清理'),
    'giftbox_sight': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='惊喜盒板件 ⏳N 读数观察域(纯旁路证据):观察读端 = 备战观察 heavy '
              '段挂接入口(report_giftbox_sight_observed 单一写径,读到才'
              '整条替换写、读不到零写),零逻辑写端;模型状态副本里的值 = '
              'pending_item_opens 队列,本域不参与任何行为分支、运行时'
              '零比较零纠偏,与队列不一致 = 离线校准对账留证'),
    'env_grant_uid_seq': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='环境发放实例号发号计数器(发放刻单调发号上界,无观察读端'
              '——纯进程内发号器;逻辑写端 = cw_env_grants.'
              'check_env_battle_grants 发放刻 + cw_gain_chain.on_env_gained'
              ' 赠卡锁分支发放刻双口,配对消费 = 锁记录 uid'),
    'node_seq_by_plane': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='逐位面节点序列场字段(T-8;键 = 位面 1 基,值 = 节点类型序,'
              'None = 未注册回退默认表),无观察读端——序列由环境 desc 规则'
              '化确定可计算,观察对账走节点行 CV 读→live 台账独立通道(失配'
              '留证不自动改写);逻辑写端双写 = cw_gain_chain.gain_invest_env '
              "尾段(evidence='node_seq:env',注册即落全量)+ 策略卡条件改写"
              "(sim 节点窗开插入位置,evidence='node_seq:strategy',登记表 = "
              'cw_investments.STRATEGY_NODE_REWRITE_TRIGGERS,一局至多一次)'),
    # —— 交互状态 ——
    'prep_substate': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='分类子态四档(§3.2.17;恢复锁定档 = 会话推断,接管协议'
              ' §6.3 写),零对账冲突面'),
    'event_overlay': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='浮层双义读面(§3.6.1),零逻辑写端'),
    'synthesis_overlay': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='合成确认浮层读面(备战画面子态),零逻辑写端——确认/取消两个动作'
              '不写「已处理」,由下一帧观察覆盖'),
    'overflow_warning': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='观察 + 获得链逻辑双写端(cw_gain_chain 溢出落位,角色/占席'
              '道具同款)+ CwActionSellBenchParam 溢出分支 logic 直写 False'
              '(推算消亡,观察赢)'),
    'overflow_card': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='观察 + 获得链逻辑双写端(cw_gain_chain 溢出落位直写身份,'
              '角色 char_id/占席道具名两分,BENCH_ITEM_NAMES 判 kind)'
              ' + 溢出分支入位消费直写(§3.2.20)'),
    'chimera_garden': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='奇兽花园横幅读面(obs/cw_chimera_banner_obs,单画面观察读数),'
              '零逻辑写端——招聘动作不在此记账'),
    'chimera_opts': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='奇兽花园选择屏候选读数(整表覆盖,候选空读缺不写):观察上报函数唯一写端'
              '(经 logic 通道落地屏上读数,无规则推算写端)'),
    'chimera_panel_kind': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='奇兽花园选择屏面板类型读数(recruit/item):观察上报函数唯一写端'
              '(经 logic 通道落地屏上读数,无规则推算写端)'),
    'chimera_selected': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='奇兽花园选择屏已有选中卡读数:观察上报函数唯一写端'
              '(经 logic 通道落地屏上读数,无规则推算写端)'),
    'chimera_refresh_left': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='奇兽花园选择屏刷新剩余次数读数(None = 画面无刷新区):观察上报函数唯一写端'
              '(经 logic 通道落地屏上读数,无规则推算写端)'),
    # —— 画面附加域(payload 随画面重建)——
    'shop': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='CwActionBuyCardParam payload 投影(proj_buy_payload)+ 关店执行位离屏'
              '清场(CwActionCloseShopOp 自上报 report_action_close_shop_param'
              ' → leave_screen;sim 与实机同一动作 op)'
              ';刷后牌面 = 随机态采样 + 重观察覆盖'),
    'encounter': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='遭遇屏 OCR 读入逻辑写(每 visit 重建,等值覆盖)'),
    'supply': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='补给屏 payload 读面(随画面重建),零独立逻辑写端'),
    # —— 选择族 opts 槽(观察读面)——
    'invest_strategy_opts': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='选择族读面,零逻辑写端'),
    'invest_env_opts': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='选择族读面(环境选卡 OCR),零逻辑写端'),
    'planner_opts': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='选择族读面,零逻辑写端'),
    'star_tome_opts': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='选择族读面,零逻辑写端'),
    'box_card_names': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='选择族读面,零逻辑写端'),
    'star_tome_opts_xy': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='选项坐标伴随域(选择坐标观察上报):与同名名字域同一次观察'
              '同帧同源写,零逻辑写端'),
    'box_card_names_xy': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='选项坐标伴随域(选择坐标观察上报):与同名名字域同一次观察'
              '同帧同源写,零逻辑写端'),
    'supply_opts_xy': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='选项坐标伴随域(选择坐标观察上报):与名字域 supply 同一次观察'
              '同帧同源写,零逻辑写端'),
    'invest_env_opts_xy': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='选项坐标伴随域(选择坐标观察上报):与名字域 invest_env_opts 同一次'
              '观察同帧同源写,零逻辑写端'),
    'invest_strategy_opts_xy': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='选项坐标伴随域(选择坐标观察上报):与名字域 invest_strategy_opts '
              '同一次观察同帧同源写,零逻辑写端'),
    'invest_strategy_groups': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='投资策略候选的分组(画面分组形态:组标题「选择一个」「两个都带走」):与名字域 '
              'invest_strategy_opts 同一次观察同帧同源写,零逻辑写端'),
    'tea_break_opts': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='幕后茶歇选项名单读数:观察上报函数唯一写端(经 logic 通道落地屏上读数,'
              '无规则推算写端);与伴随域 tea_break_opts_xy 同一次观察同帧同源写'),
    'tea_break_opts_xy': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='选项坐标伴随域(选择坐标观察上报):与名字域 tea_break_opts 同一次观察'
              '同帧同源写,零逻辑写端'),
    'adventure_partner_name': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='茶歇对话伙伴角色名读数(对话页箭头在场时读):观察上报函数唯一写端'
              '(经 logic 通道落地屏上读数,无规则推算写端)'),
    'adventure_card_opts': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='茶歇对话选项卡名单读数(箭头不在场时读):观察上报函数唯一写端'
              '(经 logic 通道落地屏上读数,无规则推算写端);与伴随域 '
              'adventure_card_opts_xy 同一次观察同帧同源写'),
    'adventure_card_opts_xy': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='选项坐标伴随域(选择坐标观察上报):与名字域 adventure_card_opts '
              '同一次观察同帧同源写,零逻辑写端'),
    # —— 共舞 / 机心模组弹窗(观察上报唯一写端)——
    'dream_dance_opts': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='梦境交织共舞弹窗候选读数(候选空读缺不写):观察上报函数唯一写端'
              '(经 logic 通道落地屏上读数,无规则推算写端)'),
    'dream_dance_selected_slots': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='共舞弹窗带「已选择」标记候选槽位集(选择事实不自己攒账,下一帧重读标记):'
              '观察上报函数唯一写端(经 logic 通道落地屏上读数,无规则推算写端)'),
    'dream_dance_ready': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='共舞弹窗确认钮可点性读数(帧到即写):观察上报函数唯一写端'
              '(经 logic 通道落地屏上读数,无规则推算写端)'),
    'machinist_module_opts': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='机心巧匠改装弹窗候选读数(候选空读缺不写):观察上报函数唯一写端'
              '(经 logic 通道落地屏上读数,无规则推算写端)'),
    'machinist_module_selected_slot': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='机心模组弹窗已选候选槽位号(卡底白描边几何判定,选择事实不自己攒账,'
              '下一帧重读描边):观察上报函数唯一写端(经 logic 通道落地屏上读数,'
              '无规则推算写端)'),
    'machinist_module_ready': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='机心模组弹窗确认钮可点性读数(帧到即写):观察上报函数唯一写端'
              '(经 logic 通道落地屏上读数,无规则推算写端)'),
    # —— 开拓商店(bot 不用;买商品、刷新两个动作 op 上报零写)——
    'train_shop_balance': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='开拓力余额读面,观察上报唯一写端,零逻辑写端'),
    'train_shop_cards': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='开拓商店商品池四槽读面,观察上报唯一写端,零逻辑写端;'
              '画面附加域,离屏清场'),
    'train_shop_spent': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='本局累计消费进度读面,观察上报唯一写端,零逻辑写端'),
    'expert_invite': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='邀请函 payload 读面(§3.4 契约扩员),零逻辑写端'),
    # —— 事件屏选择结果(bot 决策事实)——
    'chosen_encounter': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='选择族读面 + 动作侧发射即写(遭遇扩围批:写端迁 '
              'cw_action_report/pick_encounter.py,发射即写;兑现后清)'),
    'encounter_reward_claimed': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='遭遇奖励兑现记录(结算兑现回调 claim_encounter_reward 写:'
              '双证判遭遇 + progress_delta>0 单判,兑现即清 chosen_encounter'
              ' 单次消费;遥测接入调用候批)'),
    'chosen_supply': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='补给选择结果(handler 写,无 chosen 观察读端)'),
    'unchosen_supply': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='补给未选列快照(画面 op 真选分支确认窗写,双消费即清 = '
              'check_strategy_supply_salvage(R-entry 打捞分支)+ '
              'check_strategy_take_all_supply(全都要族 R-choice 选卡'
              '时点,先到——选卡即清,打捞分支下一补给进入后到早退零写);'
              '无观察读端)'),
    'chosen_hack': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='骇入策划选择结果(handler 写,暂无画面建档)'),
    'chosen_expert': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='专家邀请选择写入 + 邀请屏 chosen 观察(§3.4)'),
    'chosen_tome': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='星徽秘典弹窗卡名(handler 写,无 chosen 观察读端)'),
    'chosen_equip': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='装备三选一结果(handler 写,暂无画面建档)'),
    'lv999_cost_tier': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='银狼LV.999 当前费用档(动作报告写:升费分支/上阵变费分支;'
              '读口 = cw_economy.effective_cost)'),
    'yingyue_cost_tier': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='飞光·映月策略赋予型景元当前费用档(纯逻辑态:拿卡拍初始写 '
              '= cw_gain_effects 组合行 tier 发放条目 + 升星拍 = cw_env_grants.'
              'check_env_merge_grants 合并升星入口;读口唯一 = cw_economy.'
              'effective_cost,与 lv999_cost_tier 角色互斥禁误并)'),
    # —— 结算 ——
    'settlement': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='结算覆盖链真值(apply_settlement_cover,消解后'
              ' hp 唯一真值入口)'),
    'hp_floor_triggered': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='hp 保底事件位(§3.5.3,纯观察登记无判据载体)'),
    'strategy_death_save_used': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='死亡救援一次性标志位(藏一手;救援发放刻置位局内恒存,一次性'
              '触发器「首次」簿记,None/False 均放行),无观察读端——救援'
              '事件 live 由游戏自算自显(一次性标志位 live 零写零消费,实机和模拟器两边不对称'
              '申报同族先例),唯一逻辑写端 = cw_gain_chain.'
              'take_strategy_death_save,唯一调用点 = sim 结算折算点'),
    'settlement_perfect_rescue': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='完胜判定改写瞬时位(都是这家伙的错!;本场结算判定三态 '
              'True=救援改写生效/False=判定不成立/None=未判定,每次 '
              'settle_confirm 分支内判定执行各重写,跨节点无语义非持久'
              '不落快照),无观察读端——判定是模型推算知识(live 判据输入 '
              '= 结算环与部署观察面);唯一逻辑写端 = cw_env_grants.'
              'check_strategy_perfect_rescue(挂 settle_confirm 分支'
              '改写先于消费,实机和模拟器两边写;sim 结构性休眠恒 False 零接入调用申报;'
              '消费端 = 两完胜判据行 hp 持平判定旁路,域规格 = cw_game_state '
              '字段注释 settlement_perfect_rescue 条)'),
    # —— 派生域与画面上下文 ——
    'prev_screen': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='实机 = 观察汇聚(observe_screen_context,R1 §3.1.4);'
              'sim = _announce_screen 状态容器广播(evidence screen: 前缀,'
              '值级豁免结算/大厅屏)'),
    'current_screen': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='实机 = 观察汇聚(observe_screen_context);'
              'sim = _announce_screen 状态容器广播(第二写点)'),
    'top_bar_raw': ProjectionAuditRow(
        status=AUDIT_OBSERVATION_ONLY,
        basis='顶栏原文观察层字段(用户终裁 2026-09-11 字段层次终极版:'
              '原文缺读不写禁猜),零逻辑写端'),
    'node_pos': ProjectionAuditRow(
        status=AUDIT_WRITE_END,
        basis='两态序键:锚定态 observe_node_anchor 直写 observation / '
              '推进态 report_node_advance 经推进原语写 logic(值 = '
              '(位面,轮) 元组键)'),
    # —— 回执与局终 ——
    'receipts': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='动作回执滚动窗(note_action_receipt 单点),无 OCR 读端'),
    'match_final': ProjectionAuditRow(
        status=AUDIT_PROCESS_ONLY,
        basis='局终行载荷(write_match_final 单点,段内幂等),无 OCR 读端'),
}


def audit_missing_fields(field_names: list[str]) -> list[str]:
    """完备性测试半边:GameState Field 域中未在本表登记的字段名。"""
    return [f for f in field_names if f not in PROJECTION_AUDIT]


def audit_stale_keys(field_names: list[str]) -> list[str]:
    """完备性测试另半边:本表中已不存在的字段键(字段停用后残留)。"""
    return [k for k in PROJECTION_AUDIT if k not in set(field_names)]


def audit_bad_status_keys() -> list[str]:
    """状态枚举外的键(合法状态只有四态,可失配面必须落在 write_end/absorb_rule)。"""
    return [k for k, row in PROJECTION_AUDIT.items()
            if row.status not in AUDIT_STATUSES]


#: 已知停局家族各域必须保留的机制关键词(完备性抽检:
#: 各域收束机制名必须仍在其审计行 basis 里,防重构悄悄拔掉)
_STOP_FAMILY_MECHANISMS: dict[str, tuple[str, ...]] = {
    'bench': ('star_two_frame_gate',),
    'gold': ('settle_truth',),
    'deployed': ('deploy_slot_reorder', 'star_two_frame_gate'),
    'node': ('_shop_panel_type_target',),
}


def audit_family_mechanism_missing() -> list[str]:
    """抽检测试:停局家族字段的 basis 丢失机制关键词的键。"""
    out: list[str] = []
    for field_name, keys in _STOP_FAMILY_MECHANISMS.items():
        row = PROJECTION_AUDIT.get(field_name)
        if row is None:
            out.append(field_name)
            continue
        if any(k not in row.basis for k in keys):
            out.append(field_name)
    return out
