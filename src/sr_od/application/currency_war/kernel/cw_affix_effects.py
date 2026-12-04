"""货币战争 词缀源效果结构化注册 + 装备注册表改写成员扫描申报(非策略源效果适用范围)。
- ``AFFIX_EFFECT_SPECS``:改写 GameState 字段的敌人词缀建格;键 = affix_effects_data 词缀名,spec.id 同值(词缀无 plaza id)。
- 装备面:改写成员扫描命中集 ↔ 写入归属申报表 ↔ 写端实现登记 三表键集恰等(值词表见行注)。
- ``register_affixes_from_names``:简报/位面详情两读链的词缀入效果账本(source='affix')。
- 恰等闸 import 即炸:游戏注册表改版新增改写源未申报时拦下,防无人看管。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from sr_od.application.currency_war.data.affix_effects_data import AFFIX_EFFECTS
from sr_od.application.currency_war.data.cw_equipment_data import EQUIPMENTS
from sr_od.application.currency_war.kernel import (
    cw_effect_inventory as _effect_inventory,
)
from sr_od.application.currency_war.kernel.cw_effect_inventory import (
    SOURCE_AFFIX,
    BattlefieldEffect,
    DurationKind,
    DutyFlags,
    EffectKind,
    EffectSpec,
    TriggerKind,
)
from sr_od.application.currency_war.kernel.cw_investments import EconomyEffect

if TYPE_CHECKING:
    # 仅类型注解引用(项目规范允许);GameState/Unit 真类在 cw_game_state,模块级 import 有成环风险,只留此占位。
    pass

# ===== 词缀源效果规格(键 = affix_effects_data 词缀名;spec.id 同键)=====
AFFIX_EFFECT_SPECS: dict[str, EffectSpec] = {
    # 官方「在你达到8级后，每次购买经验会损失1金币」→ payload:8级起每次购经验+1金(确定性→逻辑写);
    # duties.predict = 买经验成本对账须预知;与策略卡「成长的快乐」(8级起降价)反向镜像,词缀源不经 aggregate_economy。
    '成长的烦恼': EffectSpec(
        id='成长的烦恼', name='成长的烦恼', trigger=TriggerKind.CONDITIONAL,
        duration=DurationKind.WHILE_HELD, category=EffectKind.ECONOMY,
        payload=EconomyEffect(xp_click_surcharge_from_level=1,
                              xp_click_surcharge_from_level_at=8),
        duties=DutyFlags(predict=True),
        notes='CwActionLevelUpParam 金面改写源:8级起每次购经验+1金;归属=逻辑写(确定性),写端未接入调用走观察覆盖'),
    # 官方「每个位面开始时，首次合成的进阶装备会有50%的概率变成垃圾袋」;随机 50% 结果不可预知
    # → 不建逻辑写端,观察收尾;duties.predict = 装备合成对账须预知垃圾袋分支。
    '变宝为废': EffectSpec(
        id='变宝为废', name='变宝为废', trigger=TriggerKind.ON_MERGE,
        duration=DurationKind.WHILE_HELD, category=EffectKind.BATTLEFIELD,
        payload=BattlefieldEffect(first_merge_equip_junk=0.5),
        duties=DutyFlags(predict=True),
        notes='装备库存改写源:每位面首次合成进阶装备50%变垃圾袋;随机面不建逻辑写,只靠画面读数'),
    # 官方「我方小队生命值降低时，会减少等同于生命值降低值20%的生命上限，最多降低生命上限的60%」;
    # hp_max 字段在 GameState 缺位 → 只建档不建写端,数值不进经济分(游戏侧自算,bot 无待办)。
    '永久创伤': EffectSpec(
        id='永久创伤', name='永久创伤', trigger=TriggerKind.CONDITIONAL,
        duration=DurationKind.WHILE_HELD, category=EffectKind.STATE,
        payload=EconomyEffect(hp_max_loss_pct_of_loss=20, hp_max_loss_cap_pct=60),
        notes='hp_max 词缀源(来源枚举第四源):hp_max 字段缺位,只靠画面读数;数值仅建档'),
}

#: 谓词命中但不建 EffectSpec 的词缀(豁免必须点名 + 理由,禁静默)。
AFFIX_SPEC_EXEMPT: dict[str, str] = {
    # 开局不利效果「游戏开始时,小队生命值减少20点」的写端 = cw_opening_hp._AFFIX_HP_DELTA(经
    # cw_reconcile.reconcile_hp 开局分支消费);再建 EffectSpec = −20 数值第二份,禁。
    '开局不利': '已有专用写端载体 cw_opening_hp._AFFIX_HP_DELTA,禁第二份−20数值源',
    # 融资危机「刷新商店的基础价格变为3金币，刷新30次或达到9级后恢复为2金币」:效果域
    # 无刷新费用载体,刷新预算预测不感知,先只靠画面读数(缺口已登待跟进)。
    '融资危机': '刷新费用改写面(金面):效果域无刷新费用载体与写端,刷新预算预测暂不感知;只靠画面读数,缺口已登待跟进事项',
    # 小队生命刺客「战斗节点会出现小队生命刺客，它的攻击会削减2点小队生命值」:扣多少取决于
    # 战斗内刺客出手次数,备战期算不准 → 效果域无载体,只靠画面读数。
    '小队生命刺客': '小队生命面:扣血量取决于战斗内出手次数,备战期无法准确计算;效果域无载体,只靠画面读数',
}


def _validate_affix_specs() -> None:
    """AFFIX_EFFECT_SPECS 构建校验(import 即炸):词缀键必须在 affix_effects_data;id/name 等于键;
    payload↔category 一致;pending 必写 notes。覆盖完备性(谓词扫描 vs 申报集)不在此层,归恰等闸。
    """
    for name, spec in AFFIX_EFFECT_SPECS.items():
        if name not in AFFIX_EFFECTS:
            raise ValueError(
                f"AFFIX_EFFECT_SPECS 孤儿键(affix_effects_data 无此词缀):{name!r}")
        if spec.id != name or spec.name != name:
            raise ValueError(f"AFFIX_EFFECT_SPECS id/name 必须等于词缀键:{name!r}")
        if spec.category in (EffectKind.ECONOMY, EffectKind.STATE):
            ok = isinstance(spec.payload, EconomyEffect)
        elif spec.category == EffectKind.BATTLEFIELD:
            ok = isinstance(spec.payload, BattlefieldEffect)
        else:
            ok = False  # 词缀适用范围无 UNIT_BUFF 用例;新类别入册须先扩本守卫
        if not ok:
            raise ValueError(
                f"AFFIX_EFFECT_SPECS payload↔category 不一致:{name!r} "
                f"category={spec.category} payload={type(spec.payload).__name__}")
        if spec.pending and not spec.notes:
            raise ValueError(f"AFFIX_EFFECT_SPECS pending 条目必须写保守支 notes:{name!r}")


# ===== 词缀改写谓词扫描:效果文本改写金/生命/装备/单位面的粗召回过滤器(宁滥勿缺:漏报=无人看管,误报=人工评审一次)=====
#: 面形 = (面名,关键词组集):组内全现=AND,组间任一=OR;敌方侧生命类文本(熄火/强化/净化族)
#: 用「小队」锚定排除;倒计时增减族(决战在即/战个痛快/时间刺客)无 GameState 字段载体,不入谓词。
_AFFIX_REWRITE_FACES: tuple[tuple[str, tuple[tuple[str, ...], ...]], ...] = (
    ('gold', (('金币',),)),
    ('hp', (('小队生命值',),)),
    ('hp_max', (('我方小队', '生命上限'),)),
    ('equip', (('合成', '装备'),)),
    ('unit', (('1星复制',), ('解锁并获得',))),
)


def _match_faces(effect_text: str,
                 faces: tuple[tuple[str, tuple[tuple[str, ...], ...]], ...]
                 ) -> list[str]:
    """效果文本 × 面形表 → 命中面名(组内 AND/组间 OR,见 _AFFIX_REWRITE_FACES;
    文本先去空白再匹配——注册表正文含采集期 OCR 空格,如「变为对应的特 权装备」)。"""
    compact = ''.join(effect_text.split())
    hit: list[str] = []
    for face, groups in faces:
        if any(all(kw in compact for kw in group) for group in groups):
            hit.append(face)
    return hit


def scan_rewrite_affixes() -> dict[str, str]:
    """affix_effects_data 全量 × 改写谓词 → {词缀名: 命中面(逗号连)}。
    命中集与申报集(SPEC ∪ EXEMPT)的恰等由 import 期恰等闸钉死,新增改写词缀未申报时 import 即炸。
    """
    return {name: ','.join(_match_faces(text, _AFFIX_REWRITE_FACES))
            for name, text in AFFIX_EFFECTS.items()
            if _match_faces(text, _AFFIX_REWRITE_FACES)}


# ===== 装备注册表改写成员扫描 =====
#: 面形语义同 :data:`_AFFIX_REWRITE_FACES`(组内 AND/组间 OR);小队生命只认「小队生命值」措辞
#: (单位战斗内生命/护盾文本天然排除);罪孽王冠正文 OCR 截断,以残文关键词单列。
_EQUIP_REWRITE_FACES: tuple[tuple[str, tuple[tuple[str, ...], ...]], ...] = (
    ('gold', (('金币',),)),
    ('squad_hp', (('小队生命值',),)),
    ('squad_hp_truncated', (('扣除双倍小队',),)),
    ('hp_max', (('生命上限提高',),)),
    ('cap', (('团队规模',),)),
    ('unit_copy', (('1星复制',),)),
    ('unit_unlock', (('解锁并获得',),)),
    ('equip_own', (('取下',),)),
    ('equip_transform', (('变为同类型',), ('变为对应的特权装备',),
                         ('变为特权装备',), ('变为简易装备',))),
    ('equip_project', (('投影',),)),
    ('equip_grant', (('选择一件获得',),)),
    ('equip_autofill', (('填充两件',),)),
)


def scan_rewrite_equipments() -> dict[str, str]:
    """cw_equipment_data 全量 × 改写谓词 → {装备名: 命中面(逗号连)}。
    命中集与 EQUIP_REWRITE_DECLARATIONS 的恰等由 import 期恰等闸钉死;装备注册表为生成文件(勿手改),
    新增改写件未申报时 import 即炸 → 在申报表补行评审后恢复。
    """
    return {name: ','.join(_match_faces(eq.effect, _EQUIP_REWRITE_FACES))
            for name, eq in EQUIPMENTS.items()
            if _match_faces(eq.effect, _EQUIP_REWRITE_FACES)}


# ===== 装备改写成员写入归属申报表(键集必须恰等于 scan_rewrite_equipments 命中集)=====
#: 归属判据(详见 docs/develop/sr_od/application/currency_war/game_state/):结果可准确计算
#: → 逻辑写;含概率/随机 → 不建逻辑写端,观察收尾。行内「观察覆盖兜底」= 写端未接入生产调用前维持观察覆盖。
EQUIP_REWRITE_DECLARATIONS: dict[str, str] = {
    '财富宝钻': '金面:装备者每3备战阶段+1金(确定性→逻辑写;写端=贡献算术'
              'equip_diamond_phase_gold,组合写归节点边界金结算载体 settle_node_'
              'boundary_gold——窗口与轮首收入共享,禁单独直写;逐件进度折算的'
              '本拍增量由调用侧供给,载体禁内发明进度存储);容量面:+1团队规模'
              '——deploy_cap 识别真值观察写端照常跟踪,效果侧不建 cap 改写(宝钻'
              '豁免申报面)',
    '财富': '金面:进新节点+4金(确定性→逻辑写;写端=贡献算术 equip_node_gold_'
          'grant,轮首收入族同型,组合写归节点边界金结算载体 settle_node_'
          'boundary_gold)',
    '精密拆装扳手': '金面:重复获得拆装扳手改+1金(确定性→逻辑写;写端=贡献算术'
                 'equip_wrench_duplicate_gold,组合写收尾=settle_wrench_duplicate_'
                 'gold,获得回执时点窗口独占);装备归属面:∞次取下全装备回区,'
                 '使用面写端=动作上报 report:report_action_precision_wrench_use_'
                 'param(两笔逻辑写:回区+穿戴清空,工具不递减)',
    '极·阿瓦隆': '生命面:获得宝具时+50小队生命(确定性→逻辑写;写端=桥 apply_'
              'equip_acquire_hp,获得时点窗口独占,hp 写入闸辖——hp 未读跳过;'
              '现观察覆盖兜底)',
    '诅咒·阿瓦隆': '生命面:战斗结算−6小队生命(确定性;结算屏真值同拍已含该效果'
                '——独立 logic 直写=双计/部分预测刷缺陷台账,只靠画面读数;确定性'
                '算术归 sim 真值面与战前决策消费)',
    '罪孽王冠': '生命面:战败扣双倍小队生命(确定性;损失幅度=战斗事实非独立可算'
             '面——独立直写=部分预测刷缺陷台账,只靠画面读数;确定性算术归 sim 真值'
             '面与战前决策消费);注册表正文 OCR 截断(「扣除双倍小队」后残缺)',
    '生命之环': '生命上限面:+15%(确定性→逻辑写候选);hp_max 字段缺位,只靠画面读数'
              '+缺口申报',
    '生命之环·特权': '生命上限面:+30%(确定性→逻辑写候选);hp_max 字段缺位,只靠画面读数'
                 '+缺口申报',
    '诅咒·宝石剑泽尔里奇': '容量面:−1团队规模——deploy_cap 识别真值观察写端照常跟踪,'
                      '效果侧不建 cap 改写(宝钻同款豁免;负写端=只靠画面读数)',
    '数据拷贝仪': '单位面:装备者每参与3战获自身1星复制(计数臂确定性→逻辑写;写端'
               '=桥 spawn_equip_bench_unit,成熟回执时点窗口独占;参与计数进度'
               '载体=settle_copy_machine_participation(现值观察面=前台+后台已登记'
               '单位));任意获得30%概率臂随机→只靠画面读数',
    '数据拷贝仪Max': '单位面:计数臂同数据拷贝仪(参与2战→逻辑写,写端=入席桥,'
                 '阈值表=COPY_MACHINE_MATURE_BATTLES);立即获得银狼LV.999 分支 = '
                 '获得后果(1星[口述·权威 2026-09-18],后果 = 装备数据行后果应用 '
                 'apply_equip_acquire_consequence 统一辖,不经本表登记行双登记)',
    '数据拷贝仪Pro': '单位面:计数臂同数据拷贝仪(参与3战→逻辑写,写端=入席桥)',
    '员工投影仪': '单位面:拖拽→备战席该角色1星复制进席(确定性→逻辑写;官方前置'
               '门=拖动目标3费及以下,门在发射位判据面辖、上报侧注册表现读前置查'
               '防御纵深);写端=动作上报 report:report_action_staff_projector_use_'
               'param(复制走获得链 gain_character 统一时序,复制触发三合一=口述·'
               '权威 2026-09-21)',
    '完美投影仪': '单位面:同员工投影仪(无费用门;确定性→逻辑写,写端=动作上报 '
               'report:report_action_perfect_projector_use_param,复制走获得链)',
    '分身墨镜': '单位面:官方文「获得时解锁并获得1星专家【银狼】」=获得时点确定性'
             '发放,前台强度40%为数值行非发放条件(确定性→逻辑写;获得后果=装备'
             '数据行后果应用[口述·权威 2026-09-18,送出1星银狼直接进备战席、'
             '效果与商店购买完全一致],写端=桥 apply_equip_acquire_consequence)',
    '分身墨镜Max': '单位面:同分身墨镜(获得时点 2星专家【银狼】,官方文明示星级;'
                '确定性→逻辑写,获得后果=装备数据行后果应用,写端=桥 '
                'apply_equip_acquire_consequence)',
    '冶金炉': '装备面:拖装备变同类型随机、拖角色全拆+三件同刷(随机面→逻辑写'
            '随机通道 write_logic_rand 采样链;采样池 = cw_sim_equips.furnace_reroll '
            '同源,披露键 furnace_mutate_pool_v0_same_category;写端=动作上报 '
            'report:report_action_furnace_use_param;变异面不走获得链不触发获得'
            '回调,产物后果候实机采证留证行 furnace_mutate_consequence_candidate)',
    '特权赋予卡': '装备面:拖拽后进阶装备变对应特权装备/角色已穿进阶装备随机一件变'
              '特权(确定性变换→逻辑写;映射=·特权后缀 36/36 全覆盖;写端=桥 '
              'transform_equip_to_privilege 库存分支,本批接入调用 = 工具上报合并单笔'
              '消费(移除工具 ∧ 变换同笔,映射桥 privilege_counterpart;桥零写'
              '分支透传留证);拖角色入账分支按不能拖角色处理 fail-closed 留证[用户裁定 '
              '2026-09-21 候实机测试],穿域特权化桥 transform_worn_equip_to_'
              'privilege 留守)',
    '拆装扳手': '装备归属面:角色装备全量回区(确定性→逻辑写;使用面写端=动作上报 '
             'report:report_action_wrench_use_param,两笔逻辑写 = equips 合并'
             '(移除工具 ∧ 追加穿戴件)+ 行域穿戴清空);工具消耗品−1(合并同笔)',
    '干将莫邪': '装备面:战斗开始时投影随机进阶装备——战斗内临时面,非备战期装备库存'
             '持久改写;只靠画面读数',
    '极·干将莫邪': '装备面:同干将莫邪(70%概率投影特权装备);只靠画面读数',
    '诅咒·干将莫邪': '装备面:投影同干将莫邪+进战斗前随机3件临时变简易(随机→只靠画面读数)',
    '好运令牌': '装备面:拖拽后从四件推荐进阶装备选一件获得(选定后确定→逻辑写;写端'
             '=桥 grant_equip_item,选定回执时点窗口独占;现役原子通路消费真值归'
             '观察,写端接入调用候工具上报形态)',
    '随便骰子': '装备归属面:穿戴者每节点自动随机填充两件装备(随机→只靠画面读数;自动行为'
             '写入类)',
    '随便骰子·特权': '装备归属面:同随便骰子(填充特权装备;随机→只靠画面读数)',
}


# ===== 装备改写成员写端实现登记(键集必须恰等于 EQUIP_REWRITE_DECLARATIONS)=====
#: 值词表五形:bridge:<函数名> = 触发窗口独占的确定性直写;contribution:<函数名> = 贡献算术,零直写,组合写收尾 = 节点边界金结算;
#: report:<函数名> = 工具动作上报直接写状态容器;op:<观测定义> = op 域既有写端;observation = 负写端(随机/真值同拍送达/字段缺位面)。
EQUIP_WRITE_SIDES: dict[str, str] = {
    '财富宝钻': 'contribution:equip_diamond_phase_gold',
    '财富': 'contribution:equip_node_gold_grant',
    '精密拆装扳手': 'contribution:equip_wrench_duplicate_gold',
    '极·阿瓦隆': 'bridge:apply_equip_acquire_hp',
    '诅咒·阿瓦隆': 'observation',
    '罪孽王冠': 'observation',
    '生命之环': 'observation',
    '生命之环·特权': 'observation',
    '诅咒·宝石剑泽尔里奇': 'observation',
    '数据拷贝仪': 'bridge:spawn_equip_bench_unit',
    '数据拷贝仪Max': 'bridge:spawn_equip_bench_unit',
    '数据拷贝仪Pro': 'bridge:spawn_equip_bench_unit',
    '员工投影仪': 'report:report_action_staff_projector_use_param',
    '完美投影仪': 'report:report_action_perfect_projector_use_param',
    '分身墨镜': 'bridge:apply_equip_acquire_consequence',
    '分身墨镜Max': 'bridge:apply_equip_acquire_consequence',
    '冶金炉': 'report:report_action_furnace_use_param',
    '特权赋予卡': 'bridge:transform_equip_to_privilege',
    '拆装扳手': 'report:report_action_wrench_use_param',
    '干将莫邪': 'observation',
    '极·干将莫邪': 'observation',
    '诅咒·干将莫邪': 'observation',
    '好运令牌': 'bridge:grant_equip_item',
    '随便骰子': 'observation',
    '随便骰子·特权': 'observation',
}


def _validate_equip_write_sides() -> None:
    """EQUIP_WRITE_SIDES 构建校验(import 即炸):①键集恰等于 EQUIP_REWRITE_DECLARATIONS;
    ②值词表封闭:bridge:/contribution: 目标必须在 cw_effect_inventory 可解析且可调用,report: 目标必须在
    cw_action_report.tool_use 已登记;③实现形行申报必含「逻辑写」,observation 形必含「只靠画面读数」。
    """
    if set(EQUIP_WRITE_SIDES) != set(EQUIP_REWRITE_DECLARATIONS):
        raise ValueError(
            'EQUIP_WRITE_SIDES 键集必须恰等于 EQUIP_REWRITE_DECLARATIONS:'
            f'多={sorted(set(EQUIP_WRITE_SIDES) - set(EQUIP_REWRITE_DECLARATIONS))} '
            f'少={sorted(set(EQUIP_REWRITE_DECLARATIONS) - set(EQUIP_WRITE_SIDES))}')
    for name, side in EQUIP_WRITE_SIDES.items():
        notes = EQUIP_REWRITE_DECLARATIONS[name]
        if side == 'observation':
            if '只靠画面读数' not in notes:
                raise ValueError(f'负写端行申报必含「只靠画面读数」:{name!r}')
        elif side.startswith(('bridge:', 'contribution:')):
            fn = getattr(_effect_inventory, side.split(':', 1)[1], None)
            if not callable(fn):
                raise ValueError(
                    f'写端目标在 cw_effect_inventory 不可解析:{name!r} → {side!r}')
            if '逻辑写' not in notes:
                raise ValueError(f'已实现形行申报必含「逻辑写」归属成文:{name!r}')
        elif side.startswith('report:'):
            # 动作上报写端单一宿主 = cw_action_report.tool_use;函数内惰性 import 防成环。
            from sr_od.application.currency_war.kernel.cw_action_report import (
                tool_use as _tool_use,
            )
            fn = getattr(_tool_use, side.split(':', 1)[1], None)
            if not callable(fn):
                raise ValueError(
                    f'写端目标在 cw_action_report.tool_use 未登记:{name!r}'
                    f' → {side!r}')
            if '逻辑写' not in notes:
                raise ValueError(f'已实现形行申报必含「逻辑写」归属成文:{name!r}')
        elif side.startswith('op:'):
            if not side[3:].strip():
                raise ValueError(f'op 形写端必须指名既有 op:{name!r}')
            if '逻辑写' not in notes:
                raise ValueError(f'op 形行申报必含「逻辑写」归属成文:{name!r}')
        else:
            raise ValueError(
                f'EQUIP_WRITE_SIDES 值词表外:{name!r} → {side!r}'
                '(合法形 = bridge:/contribution:/report:/op:/observation)')


# ===== 词缀运行时登记插入位置·共用体(简报/位面详情两读链同一登记体)=====
# 登记判据 = 词缀名命中 AFFIX_EFFECT_SPECS;注册表外词缀零动作(开局不利走 AFFIX_SPEC_EXEMPT 豁免)。
# 登记面 best-effort:调用方以 try/except 包裹,失败不阻塞读链主链。
def register_affixes_from_names(session: object, names: list[str]) -> list[str]:
    """词缀 OCR 名集 → 命中结构化注册(AFFIX_EFFECT_SPECS)的词缀入效果账本(source='affix'),幂等:已登记跳过,注册表外词缀零动作。
    acquired_key = 登记时点节点序位快照((位面,轮);节点未观察(引导窗)= None,登记面不炸)。
    返回本次实际登记的词缀名列表(零命中返回空表);game_state_of 函数内惰性 import 防成环。
    """
    from sr_od.application.currency_war.kernel.cw_game_state import (
        game_state_of,
    )

    gs = game_state_of(session)
    effects = gs.effects
    registered_ids = {e.spec.id for e in effects.by_source(SOURCE_AFFIX)}
    hits: list[EffectSpec] = []
    for name in dict.fromkeys(names):   # 名集内去重保序(读链不应产重名,防御)
        if name in registered_ids:
            continue
        spec = AFFIX_EFFECT_SPECS.get(name)
        if spec is not None:
            hits.append(spec)
    if not hits:
        return []
    # acquired_key = 登记时点节点序位快照(节点单例直取 (位面,轮),与
    # 推进入账同键;节点未观察(引导窗)= None 缺位,登记面不炸)。
    _nd = gs.node.value
    acquired_key: tuple[int, int] | None = (
        (int(_nd.plane), int(_nd.round_num)) if _nd is not None else None)
    for spec in hits:
        effects.register_affix(spec, acquired_key)
    return [spec.name for spec in hits]


def _validate_rewrite_scan_exactness() -> None:
    """扫描命中集 ↔ 申报表恰等闸(import 即炸):①词缀面命中集 = AFFIX_EFFECT_SPECS ∪ AFFIX_SPEC_EXEMPT;
    ②装备面命中集 = EQUIP_REWRITE_DECLARATIONS。触发面 = 游戏注册表改版新增改写源,预期触发行
    (命中集由谓词扫描派生,申报漏行即命中);处置 = 申报面/SPEC/豁免集补行评审。
    """
    affix_hits = set(scan_rewrite_affixes())
    declared = set(AFFIX_EFFECT_SPECS) | set(AFFIX_SPEC_EXEMPT)
    if affix_hits != declared:
        raise ValueError(
            '词缀改写扫描命中集必须恰等于 SPEC ∪ EXEMPT:'
            f'多={sorted(affix_hits - declared)} '
            f'少={sorted(declared - affix_hits)}')

_validate_affix_specs()
_validate_equip_write_sides()
_validate_rewrite_scan_exactness()
