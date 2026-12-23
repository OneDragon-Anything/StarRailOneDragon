"""全动作单一注册表:词表类 → 动作 op 类一张表;action_op_class_for = 实例 → op 类查询,
action_op_class_for_type = 词表类级查询(注册完备测试消费口),action_op_for = 构造 helper。
动作 op 继承 CwOperation,构造 (ctx, param) 或 (ctx, param, env),机械执行后直调自己的上报函数。
SellBench/LevelUp 两类为商店/备战双域共用词表,两行指向备战 op。
注册行顺序敏感:按行序 isinstance 首中即返,子类需独立 op 时其行必须插在父行之前。"""
from __future__ import annotations

from typing import TYPE_CHECKING

from sr_od.application.currency_war.kernel.cw_vocab import (
    Action,
    CwActionBuyCardParam,
    CwActionBuyTrainShopCardParam,
    CwActionCloseShopParam,
    CwActionCollectOreParam,
    CwActionFurnaceUseParam,
    CwActionLevelUpParam,
    CwActionLuckyTokenUseParam,
    CwActionMoveUnitParam,
    CwActionObsParam,
    CwActionOpenBookcardParam,
    CwActionOpenBoxParam,
    CwActionOpenShopParam,
    CwActionOpenTomeParam,
    CwActionPerfectProjectorUseParam,
    CwActionPickAuraParam,
    CwActionPickBoxCardParam,
    CwActionPickChimeraParam,
    CwActionPickEncounterParam,
    CwActionPickExpertInviteParam,
    CwActionPickHireLetterParam,
    CwActionPickInvestEnvParam,
    CwActionPickInvestStrategyParam,
    CwActionPickModuleParam,
    CwActionPickPlannerParam,
    CwActionPickStarTomeParam,
    CwActionPickSupplyParam,
    CwActionPrecisionWrenchUseParam,
    CwActionPrivilegeCardUseParam,
    CwActionRefreshChimeraParam,
    CwActionRefreshShopParam,
    CwActionRefreshTrainShopParam,
    CwActionSellBenchParam,
    CwActionSellDeployedParam,
    CwActionSetDancePartnersParam,
    CwActionStaffProjectorUseParam,
    CwActionStartBattleParam,
    CwActionSynthesisCancelParam,
    CwActionSynthesisConfirmParam,
    CwActionWearEquipParam,
    CwActionWrenchUseParam,
)
from sr_od.application.currency_war.operations.cw_op.cw_buy_card_action import (
    CwActionBuyCardOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_buy_train_shop_card_action import (
    CwActionBuyTrainShopCard,
)
from sr_od.application.currency_war.operations.cw_op.cw_close_shop_action import (
    CwActionCloseShopOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_collect_ore_action import (
    CwActionCollectOreOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_move_unit_action import (
    CwActionMoveUnitOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_obs_action import (
    CwActionObsOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_open_bookcard_action import (
    CwActionOpenBookcardOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_open_box_action import (
    CwActionOpenBoxOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_open_shop_action import (
    CwActionOpenShopOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_open_tome_action import (
    CwActionOpenTomeOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_pick_aura_action import (
    CwActionPickAura,
)
from sr_od.application.currency_war.operations.cw_op.cw_pick_box_card_action import (
    CwActionPickBoxCardOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_pick_chimera_action import (
    CwActionPickChimeraOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_pick_encounter_action import (
    CwActionPickEncounterOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_pick_expert_invite_action import (
    CwActionPickExpertInviteOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_pick_hire_letter_action import (
    CwActionPickHireLetter,
)
from sr_od.application.currency_war.operations.cw_op.cw_pick_invest_action import (
    CwActionPickInvestOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_pick_module_action import (
    CwActionPickModuleOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_pick_planner_action import (
    CwActionPickPlannerOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_pick_star_tome_action import (
    CwActionPickStarTomeOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_pick_supply_action import (
    CwActionPickSupplyOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_prep_level_up_action import (
    CwActionLevelUpOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_prep_sell_bench_action import (
    CwActionSellBenchOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_refresh_chimera_action import (
    CwActionRefreshChimera,
)
from sr_od.application.currency_war.operations.cw_op.cw_refresh_shop_action import (
    CwActionRefreshShopOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_refresh_train_shop_action import (
    CwActionRefreshTrainShop,
)
from sr_od.application.currency_war.operations.cw_op.cw_sell_deployed_action import (
    CwActionSellDeployedOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_set_dance_partners_action import (
    CwActionSetDancePartnersOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_start_battle_action import (
    CwActionStartBattleOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_synthesis_cancel_action import (
    CwActionSynthesisCancelOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_synthesis_confirm_action import (
    CwActionSynthesisConfirmOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_tool_use_action import (
    CwActionToolUseOp,
)
from sr_od.application.currency_war.operations.cw_op.cw_wear_equip_action import (
    CwActionWearEquipOp,
)
from sr_od.operations.sr_operation import SrOperation

if TYPE_CHECKING:
    from sr_od.context.sr_context import SrContext

# 商店族(行序敏感,见模块头「注册行顺序敏感」节)
_REGISTRY: dict[type, type[SrOperation]] = {
    CwActionBuyCardParam: CwActionBuyCardOp,
    CwActionRefreshShopParam: CwActionRefreshShopOp,
    CwActionCloseShopParam: CwActionCloseShopOp,
    # 备战族(CwActionSellBenchParam/CwActionLevelUpParam 两行 = 商店/备战双域共用词表,指向备战 op)
    CwActionSellBenchParam: CwActionSellBenchOp,
    CwActionLevelUpParam: CwActionLevelUpOp,
    CwActionSellDeployedParam: CwActionSellDeployedOp,
    # 统一拖动:全域移动四元组(唯一拖动承载)
    CwActionMoveUnitParam: CwActionMoveUnitOp,
    CwActionWearEquipParam: CwActionWearEquipOp,
    CwActionCollectOreParam: CwActionCollectOreOp,
    CwActionOpenBoxParam: CwActionOpenBoxOp,
    CwActionOpenTomeParam: CwActionOpenTomeOp,
    CwActionOpenBookcardParam: CwActionOpenBookcardOp,
    CwActionFurnaceUseParam: CwActionToolUseOp,
    CwActionPrivilegeCardUseParam: CwActionToolUseOp,
    CwActionWrenchUseParam: CwActionToolUseOp,
    CwActionPrecisionWrenchUseParam: CwActionToolUseOp,
    CwActionStaffProjectorUseParam: CwActionToolUseOp,
    CwActionPerfectProjectorUseParam: CwActionToolUseOp,
    CwActionLuckyTokenUseParam: CwActionToolUseOp,
    # 合成确认浮层处置(备战画面的子态;两行各指一类——确认与取消的收起等待不同)
    CwActionSynthesisConfirmParam: CwActionSynthesisConfirmOp,
    CwActionSynthesisCancelParam: CwActionSynthesisCancelOp,
    # 转场族
    CwActionStartBattleParam: CwActionStartBattleOp,   # 终结(返回主循环战斗分支)
    CwActionOpenShopParam: CwActionOpenShopOp,         # 终结(面板展开后本次访问结束)
    # 主角光环选择(画面 op CwScreenAuraSelect 或 agent 直接调,不经备战决策环)
    CwActionPickAuraParam: CwActionPickAura,
    # 开拓商店(agent 直接调;bot 不调,sim 不接;上报零写)
    CwActionBuyTrainShopCardParam: CwActionBuyTrainShopCard,
    CwActionRefreshTrainShopParam: CwActionRefreshTrainShop,
    # 观察族:环内重观察上报,不返回主循环;只在备战决策环可用
    # (其他域发出 = 宿主缺重观察能力,断言响亮暴露)
    CwActionObsParam: CwActionObsOp,
    # 事件线 pick 族(overlay act 段经工厂分派;kernel Pick 族返回值不进本表)
    CwActionPickEncounterParam: CwActionPickEncounterOp,
    CwActionPickSupplyParam: CwActionPickSupplyOp,
    CwActionPickChimeraParam: CwActionPickChimeraOp,   # 奇兽花园选择招聘面板(选中→确认)
    CwActionRefreshChimeraParam: CwActionRefreshChimera,   # 奇兽花园选择面板刷新(刷新即终结,画面 op CwScreenChimeraSelect 派发)
    CwActionPickModuleParam: CwActionPickModuleOp,   # 机心巧匠改装弹窗(单选→确认)
    CwActionSetDancePartnersParam: CwActionSetDancePartnersOp,   # 梦境交织共舞弹窗(多选确认,不属 pick 族)
    CwActionPickPlannerParam: CwActionPickPlannerOp,
    CwActionPickInvestEnvParam: CwActionPickInvestOp,  # 投资两屏两行同指一 op,上报按 param 类型分派
    CwActionPickInvestStrategyParam: CwActionPickInvestOp,
    CwActionPickStarTomeParam: CwActionPickStarTomeOp,   # pick-op-unify 并入(点卡即选)
    CwActionPickBoxCardParam: CwActionPickBoxCardOp,   # pick-op-unify 并入(点卡即选)
    CwActionPickExpertInviteParam: CwActionPickExpertInviteOp,   # pick-op-unify 并入(点卡即选)
    CwActionPickHireLetterParam: CwActionPickHireLetter,   # 聘用书选择弹窗选卡(点卡即选;点选不可逆,入口画面判定)
}


def action_op_class_for_type(action_type: type) -> type[SrOperation]:
    """词表类 → 动作 op 类(类级解析,不构造实例;注册完备测试消费口)。
    行序语义同 action_op_class_for:按行序 issubclass 首中;词表外类型断言响亮暴露,禁静默跳过。"""
    for cls, op_cls in _REGISTRY.items():
        if issubclass(action_type, cls):
            return op_cls
    raise AssertionError(
        f'[cw-action][registry] 动作词表外类型:{action_type.__name__}'
        '(:非法返回 = 策略器 bug,禁静默跳过)')


def action_op_class_for(action: Action) -> type[SrOperation]:
    """词表实例 → 动作 op 类(类级查询,不构造实例;按行序 isinstance 首中即返)。
    词表外类型断言响亮暴露(非法返回 = 策略器 bug,禁静默跳过)。"""
    for cls, op_cls in _REGISTRY.items():
        if isinstance(action, cls):
            return op_cls
    raise AssertionError(
        f'[cw-action][registry] 动作词表外类型:{type(action).__name__}'
        '(:非法返回 = 策略器 bug,禁静默跳过)')


def action_op_for(action: Action, ctx: SrContext,
                  env: object = None) -> SrOperation:
    """动作词表 → 动作 op 实例(注册表类级解析 + 组装;选择族两参构造 env=None,
    执行器/商店落地门传 env)。词表外类型断言响亮暴露。"""
    op_cls = action_op_class_for(action)
    if env is None:
        return op_cls(ctx, action)
    return op_cls(ctx, action, env)

