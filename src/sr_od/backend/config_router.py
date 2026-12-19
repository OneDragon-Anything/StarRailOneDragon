"""Config 修改路由表:app_id → 领域方法 / 校验 / 写穿取 config / describe schema。

通用 MCP 入口(set/add/update/delete/describe_config_item)按 app_id 路由到各 config 的领域方法,
**不裸写 data**(覆写 save() 的 config 会丢写)。handler 写穿 ctx 内同一缓存实例
(经 run_context.get_config 等),写入前校验,不合法拒绝。

SR 适配说明:照搬自上游 backend(``6a577983``)。上游的 ``charge_plan`` / ``notorious_hunt``
路由依赖其专属模块(``ChargePlanItem`` / ``NotoriousHuntConfig`` / ``compendium_service``),
SR 无对应实现 —— 已剔除。SR 已接入 ``trailblaze_power``(体力计划,``@dataclass`` 风格项 +
领域方法 ``TrailblazePowerConfig.add_plan_item``);后续同类配置在此补对应 RouterEntry。
"""
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any

from one_dragon.base.config.config_item import ConfigItem
from one_dragon.base.operation.application import application_const
from sr_od.application.apocalyptic_shadow import apocalyptic_shadow_const
from sr_od.application.echo_of_war.echo_of_war_config import (
    get_war_mission_list,
)
from sr_od.application.monthly_embers_exchange import (
    monthly_embers_exchange_const,
)
from sr_od.application.monthly_synthesize import (
    monthly_synthesize_const,
)
from sr_od.application.trailblaze_power.trailblaze_power_config import (
    FastTicketEnum,
    TrailblazePowerPlanItem,
)

if TYPE_CHECKING:
    from sr_od.context.sr_context import SrContext


# === RouterEntry ===

@dataclass
class RouterEntry:
    """单个 app config 的路由条目。

    各 callable 延迟 import(避免循环);无循环依赖的(如 trailblaze_power)直接模块级 import。
    field_schema / item_schema 集中声明(不散落 config 类)。
    """

    app_id: str
    description: str
    item_from_dict: Callable[[dict], object]
    # 读取函数按服务进程当前作用的账号实例取配置:账号相关工具不接实例参数,
    # 适配器在调用前已把服务进程对齐到当前激活实例(backend.align_active_instance)。
    get_config: Callable[['SrContext', str | None], object]
    validate_item: Callable[['SrContext', object], str | None]
    # add=插入条目(idx=插入下标,None=尾部);列表有序的 config 位置即执行顺位。
    # add 必填显式传,不支持传 None(以 supported_ops 为准,handler 检查)。
    add: Callable[[object, object, int | None], None] | None
    delete: Callable[[object, str], bool]
    id_kind: str  # 'plan_id' / 'idx' / 'app_id' / 'mission_id'
    item_kind: str = 'dataclass'  # 'dataclass' / 'str' / 'dict'
    supported_ops: tuple[str, ...] = ('get', 'set', 'add', 'delete', 'describe')
    field_schema: dict[str, dict] | None = None
    item_schema: list[dict] | None = None
    # update=按 item_id 原位替换条目(全量补齐型列表的正确语义,顺序天然不变);
    # 放尾位(dataclass 带默认字段须靠后)。None = 不支持,以 supported_ops 为准,handler 检查。
    update: Callable[[object, str, object], bool] | None = None


# === Enum 反射 helper ===

def _enum_options(enum_cls: type[Enum]) -> list[dict]:
    """从 Enum 类反射 options: [{label, value}]。value = ConfigItem.value(智能体传这个)。"""
    return [
        {'label': m.value.label, 'value': m.value.value}
        for m in enum_cls
        if isinstance(m.value, ConfigItem)
    ]


# === describe schema 组装 helper ===

def _build_set_fields(
    config: object, field_schema: dict[str, dict] | None, ro_fields: set[str] | None,
) -> list[dict]:
    """组装 set_fields(可改字段:name + type + value + options + desc)。

    从 field_schema 声明取 type/enum/desc;从 config.data 取当前值。
    只读字段(_RO_FIELDS)排除。
    """
    if field_schema is None:
        return []
    ro = ro_fields or set()
    result: list[dict] = []
    for name, meta in field_schema.items():
        if name in ro:
            continue
        field: dict[str, Any] = {
            'name': name,
            'type': meta.get('type', 'str'),
            'value': getattr(config, name, None) if not isinstance(getattr(config, name, None), property) else config.data.get(name),  # type: ignore[attr-defined]
            'desc': meta.get('desc', ''),
        }
        if meta.get('type') == 'enum' and 'enum_cls' in meta:
            field['options'] = _enum_options(meta['enum_cls'])
        elif 'options_source' in meta:
            field['note'] = f"合法值来源: {meta['options_source']}"
        result.append(field)
    return result


def _build_list_fields(
    entry: 'RouterEntry', ro_item_fields: list[str] | None,
) -> list[dict]:
    """组装 list_fields(item 结构 + add_example)。

    item_schema 优先(提供 enum/options/applicability/note);反射补 name+default。
    add_example 过滤 ro_item_fields。enum_cls 展开为 options。
    """
    if entry.item_schema is None:
        return []

    # 深拷贝 item_schema 并展开 enum_cls → options
    expanded_fields: list[dict] = []
    for f in entry.item_schema:
        ef = dict(f)
        if 'enum_cls' in ef:
            enum_cls = ef.pop('enum_cls')
            if isinstance(enum_cls, type) and issubclass(enum_cls, Enum):
                ef['options'] = _enum_options(enum_cls)
            elif isinstance(enum_cls, str):
                ef['options_source'] = enum_cls  # '从 compendium 取' 等描述
        expanded_fields.append(ef)

    # add_example: 从 expanded_fields 构造最小 dict(过滤 ro)
    ro = set(ro_item_fields or [])
    example: dict[str, Any] = {}
    for f in expanded_fields:
        if f['name'] in ro:
            continue
        if f.get('required') or 'default' in f:
            example[f['name']] = f.get('default', '')

    return [{
        'name': 'plan_list' if entry.item_kind == 'dataclass' else 'app_list',
        'id_kind': entry.id_kind,
        'id_source': (
            f"get_config 读 list.{entry.id_kind}(add 时自动生成,不要传)" if entry.id_kind == 'plan_id'
            else "get_config 读 data 里该列表的下标(0 基,顺序即下标);delete 时传 str(idx)" if entry.id_kind == 'idx'
            else f"get_config 读 list.{entry.id_kind};update 按它定位要改的条目" if entry.id_kind == 'mission_id'
            else "get_config 读 list"
        ),
        'item_kind': entry.item_kind,
        'item_fields': expanded_fields,
        'note': '未列字段(tab_name 等)由 dataclass 默认值自动补,add 时可不传',
        'ro_item_fields': ro_item_fields or [],
        'add_example': example,
        'validate_hint': _validate_hint_for(entry.app_id),
    }]


def _validate_hint_for(app_id: str) -> str:
    """各 config 的校验提示。"""
    hints = {
        'standalone_app': 'app_id 必须已注册(is_app_registered)',
        '_group': 'app_id 必须已注册;add 不支持(app 由注册注入)',
        'trailblaze_power': 'mission_id 须能被指南数据解析(get_mission_by_unique_id);plan_times≥0(0=该项不排产);0≤run_times≤plan_times',
        'echo_of_war': 'mission_id 须属于历战余响分类(周本全量);plan_times≥0(0=该项不排产,急刷单项时其余项置 0);0≤run_times≤plan_times',
    }
    return hints.get(app_id, '')


def _ro_item_fields_for(app_id: str) -> list[str]:
    """各 config 的 item 级只读字段(add 时不需要/不能传的字段)。"""
    # trailblaze_power:计划项全部字段均可显式传入,无自动生成标识 —— 无只读项。
    return []


# === standalone_app helpers ===

def _standalone_app_get_config(
    ctx: 'SrContext', group_id: str | None,
) -> object:
    return ctx.standalone_app_config


def _standalone_app_item_from_dict(data: dict) -> str:
    return data.get('app_id', '')


def _standalone_app_validate_item(ctx: 'SrContext', item: str) -> str | None:
    if not ctx.run_context.is_app_registered(item):
        return f'app_id {item} 未注册(不在应用列表)'
    return None


def _standalone_app_add(config: object, item: str, idx: int | None = None) -> None:
    # 独立应用列表同样有序(一条龙组执行顺序);越界切片天然落到尾部(handler 已挡负数)
    if idx is None:
        config.app_list = config.app_list + [item]  # type: ignore[attr-defined]
    else:
        config.app_list = config.app_list[:idx] + [item] + config.app_list[idx:]  # type: ignore[attr-defined]


def _standalone_app_delete(config: object, item: str) -> bool:
    old_len = len(config.app_list)  # type: ignore[attr-defined]
    config.app_list = [a for a in config.app_list if a != item]  # type: ignore[attr-defined]
    return len(config.app_list) < old_len  # type: ignore[attr-defined]


# === _group helpers ===

def _group_get_config(
    ctx: 'SrContext', group_id: str | None,
) -> object:
    return ctx.app_group_manager.get_one_dragon_group_config(ctx.current_instance_idx)


def _group_validate_item(ctx: 'SrContext', item: str) -> str | None:
    if not ctx.run_context.is_app_registered(item):
        return f'app_id {item} 未注册(不在应用列表)'
    return None


def _group_delete(config: object, app_id: str) -> bool:
    for item in config._all_apps:  # type: ignore[attr-defined]
        if item.app_id == app_id:  # type: ignore[attr-defined]
            config.remove_app(app_id)  # type: ignore[attr-defined]
            return True
    return False


# === trailblaze_power helpers(体力计划) ===

def _trailblaze_power_get_config(
    ctx: 'SrContext', group_id: str | None,
) -> object:
    # 当前实例写穿 ctx 缓存实例 —— 一条龙开拓力 app 用的就是 ctx.power_config,
    # 经此写入的计划对下一次 run 立即生效,无需重启。
    return ctx.power_config


def _trailblaze_power_item_from_dict(data: dict) -> object:
    # mission 关联不在本步做(需 ctx,由 add_plan_item 统一处理,与 init_plan_list 同源)
    return TrailblazePowerPlanItem(
        mission_id=data.get('mission_id', ''),
        team_num=data.get('team_num', 0),
        support=data.get('support', 'none'),
        plan_times=data.get('plan_times', 0),
        run_times=data.get('run_times', 0),
        diff=data.get('diff', 0),
        file_num=data.get('file_num', 0),
        team_name=data.get('team_name', ''),
    )


def _trailblaze_power_validate_item(ctx: 'SrContext', item: object) -> str | None:
    # mission_id 可解析性由 add_plan_item 校验(需 guide_data),这里只做数值边界,提前拦截明显的坏参数。
    # plan_times=0 是合法语义 = 该项不排产(周本急刷单项时其余项置 0 禁用);
    # run_times ≤ plan_times 保证「run_times < plan_times 为未完成」的跳过判定不被破坏。
    if not item.mission_id:  # type: ignore[attr-defined]
        return 'mission_id 不能为空'
    if item.plan_times < 0:  # type: ignore[attr-defined]
        return f'plan_times 不能为负,实际 {item.plan_times}'  # type: ignore[attr-defined]
    if item.run_times < 0 or item.run_times > item.plan_times:  # type: ignore[attr-defined]
        return (f'run_times 须在 0~plan_times 内,'
                f'实际 run_times={item.run_times}, plan_times={item.plan_times}')  # type: ignore[attr-defined]
    return None


def _trailblaze_power_add(config: object, item: object, idx: int | None = None) -> None:
    # add_plan_item 内部校验 mission 可解析与插入位置越界,失败抛 ValueError(工具异常通道透传);
    # 一条龙按 plan_list 顺序执行,插入位置 = 执行顺位
    config.add_plan_item(item, idx)  # type: ignore[attr-defined]


def _trailblaze_power_delete(config: object, item_id: str) -> bool:
    # item_id = plan_list 下标(0 基,str 传入);越界返回 False(handler 报未找到)
    try:
        idx = int(item_id)
    except ValueError:
        raise ValueError(f'item_id 应为 plan_list 下标数字,实际 {item_id!r}') from None
    if idx < 0 or idx >= len(config.plan_list):  # type: ignore[attr-defined]
        return False
    config.delete_plan(idx)  # type: ignore[attr-defined]  # 内部 save 落盘
    return True


# === echo_of_war helpers(历战余响周本计划) ===

def _echo_of_war_get_config(
    ctx: 'SrContext', group_id: str | None,
) -> object:
    # 写穿 ctx 缓存实例(历战余响 app 用同一对象,改完即生效)
    return ctx.echo_of_war_config


def _echo_of_war_validate_item(ctx: 'SrContext', item: object) -> str | None:
    # 数值边界与开拓力计划同规则;加严:mission_id 必须属于历战余响分类
    # (全量补齐型列表,传花萼等其他分类关卡在 update 定位时必然找不到,
    # 这里提前给出可读的错误原因)
    err = _trailblaze_power_validate_item(ctx, item)
    if err:
        return err
    war_ids = {w.unique_id for w in get_war_mission_list(ctx.guide_data)}
    if item.mission_id not in war_ids:  # type: ignore[attr-defined]
        return (f'关卡 {item.mission_id} 不属于历战余响分类;'
                f'可用关卡经 get_config 读 data.plan_list[].mission_id 获取')
    return None


def _echo_of_war_update(config: object, item_id: str, item: object) -> bool:
    # update_plan_by_mission_id 内部校验 mission_id 一致性,不一致抛 ValueError;
    # 列表中无该 mission_id 返回 False(handler 报未找到)
    return config.update_plan_by_mission_id(item_id, item)  # type: ignore[attr-defined]


# === monthly_embers_exchange helpers(每月余烬兑换,field-only 三开关) ===

def _monthly_embers_exchange_get_config(
    ctx: 'SrContext', group_id: str | None,
) -> object:
    # 经 run_context 取 factory 缓存实例(与 app 运行/GUI 同一份,写立即生效);
    # 空 group 自行落默认(一条龙外调用时 current_group_id 为空,
    # 不能依赖 run_context 的空值回退)
    gid = group_id if group_id else application_const.DEFAULT_GROUP_ID
    return ctx.run_context.get_config(
        monthly_embers_exchange_const.APP_ID,
        instance_idx=ctx.current_instance_idx,
        group_id=gid,
    )


def _noop_item_from_dict(data: dict) -> object:
    # field-only 配置无列表项:add/update/delete 均不支持(supported_ops 限定),
    # 本占位仅满足 RouterEntry 必填字段,照 _group 条目的借用形态
    return data


def _monthly_synthesize_get_config(
    ctx: 'SrContext', group_id: str | None,
) -> object:
    # 经 run_context 取 factory 缓存实例(与 app 运行/GUI 同一份,写立即生效);
    # 空 group 自行落默认(同余烬兑换条目)
    gid = group_id if group_id else application_const.DEFAULT_GROUP_ID
    return ctx.run_context.get_config(
        monthly_synthesize_const.APP_ID,
        instance_idx=ctx.current_instance_idx,
        group_id=gid,
    )


def _apocalyptic_shadow_get_config(
    ctx: 'SrContext', group_id: str | None,
) -> object:
    # 经 run_context 取 factory 缓存实例(与 app 运行同一份,写立即生效);
    # 空 group 自行落默认(同月度两条目)
    gid = group_id if group_id else application_const.DEFAULT_GROUP_ID
    return ctx.run_context.get_config(
        apocalyptic_shadow_const.APP_ID,
        instance_idx=ctx.current_instance_idx,
        group_id=gid,
    )


# === ROUTES(含 field_schema + item_schema) ===

def _build_routes() -> dict[str, RouterEntry]:
    """延迟构建 ROUTES(enum_cls 需要 import,避免模块级循环)。"""
    return {
        'standalone_app': RouterEntry(
            app_id='standalone_app',
            description='独立应用列表',
            item_from_dict=_standalone_app_item_from_dict,
            get_config=_standalone_app_get_config,
            validate_item=_standalone_app_validate_item,
            add=_standalone_app_add,
            delete=_standalone_app_delete,
            id_kind='app_id',
            item_kind='str',
            supported_ops=('get', 'set', 'add', 'delete', 'describe'),
            field_schema={
                'active_app_id': {'type': 'str', 'desc': '当前激活的独立应用', 'options_source': 'config.app_list(动态,先 get_config 读)'},
            },
            item_schema=[
                {'name': 'app_id', 'type': 'str', 'required': True, 'note': '必须已注册(is_app_registered)'},
            ],
        ),
        '_group': RouterEntry(
            app_id='_group',
            description='一条龙应用组',
            item_from_dict=_standalone_app_item_from_dict,
            get_config=_group_get_config,
            validate_item=_group_validate_item,
            add=None,  # _group 的 app 由注册注入,不支持 add(supported_ops 亦未含)
            delete=_group_delete,
            id_kind='app_id',
            item_kind='dict',
            supported_ops=('get', 'delete', 'describe'),
            item_schema=[
                {'name': 'app_id', 'type': 'str', 'required': True, 'note': '必须已注册'},
                {'name': 'enabled', 'type': 'bool', 'required': False, 'note': '经 set_app_enable 改,v1 无 MCP 入口'},
            ],
        ),
        'trailblaze_power': RouterEntry(
            app_id='trailblaze_power',
            description='开拓力体力计划:plan_list 计划项(mission_id/plan_times/run_times 等)+ loop 循环开关;'
                        '一条龙按 plan_list 顺序执行,add 的 idx 插入位置即执行顺位(默认尾部);'
                        'add/delete 写穿当前实例缓存,下一次一条龙 run 立即生效,无需重启;'
                        'quick_restore/use_fast_ticket/use_deep_immersifier 三个开关决定程序会不会'
                        '花后备开拓力、燃料、快速刷取券、深度沉浸器,改它们属于改用户的常驻配置;'
                        '程序会按「快捷补充开拓力」(quick_restore)这一项调游戏里的同名开关,调完不恢复;'
                        '配置里还有一项 plan_reset_dt(上次清零计划已运行次数的游戏刷新日),只由程序写,这里改不了',
            item_from_dict=_trailblaze_power_item_from_dict,
            get_config=_trailblaze_power_get_config,
            validate_item=_trailblaze_power_validate_item,
            add=_trailblaze_power_add,
            delete=_trailblaze_power_delete,
            id_kind='idx',
            item_kind='dataclass',
            supported_ops=('get', 'set', 'add', 'delete', 'describe'),
            field_schema={
                'quick_restore': {
                    'type': 'bool',
                    'desc': '快捷补充开拓力:和游戏里的同名开关一致。开着时开拓力不够游戏自己扣,'
                            '先后备开拓力、不够再扣燃料(不会用星琼),开着循环执行时会把它们'
                            '一直用到不够刷一次;关着时开拓力不够会弹「开拓力补充」窗口,'
                            '程序点取消,这一轮算开拓力不足。'
                            '程序进副本面板会把游戏里的开关按它调,调完不恢复',
                },
                'use_fast_ticket': {
                    'type': 'enum', 'enum_cls': FastTicketEnum,
                    'desc': '拟造花萼、凝滞虚影有快速刷取券就用券刷,不打战斗,开拓力照扣;'
                            '没有张数上限,券和养成线的快速刷取共用',
                },
                'use_deep_immersifier': {
                    'type': 'bool',
                    'desc': '位面饰品沉浸器(缺省开):开着时体力计划的饰品提取先用深度沉浸器走'
                            '「位面饰品快速提取」,不进副本,一次花 1 个深度沉浸器,不用开拓力和沉浸器,'
                            '没有存档也能提取;窗口里只有戏剧中人、虫虫来袭、鎏金追忆、西风丛中、'
                            '月下朱殷五个世界。关着时不走快速提取、不花深度沉浸器,但挡不住沉浸器——'
                            '账号有沉浸器时,挑战面板那条路游戏照样先用沉浸器',
                },
                'loop': {'type': 'bool',
                         'desc': '循环执行:开着时计划全部跑完从头再来,直到开拓力用尽'
                                 '(开着「快捷补充开拓力」时算上后备开拓力和燃料);'
                                 '关着时跑完一遍就停,到下一个游戏刷新日再从头开始'},
            },
            item_schema=[
                {'name': 'mission_id', 'type': 'str', 'required': True,
                 'note': '关卡唯一 id:「生存索引 {分类} {关卡} {区域}」;'
                         '材料→关卡反查用 MaterialService.find_missions_by_material 的三元组拼出;'
                         '「按养成目标」没有区域,写「生存索引 {类型} 按养成目标 None」或'
                         '「生存索引 {类型} 按养成目标」都可以,类型填拟造花萼（金）、拟造花萼（赤）、'
                         '凝滞虚影、侵蚀隧洞、饰品提取之一'},
                {'name': 'plan_times', 'type': 'int', 'required': True,
                 'note': '计划通关次数(缺口÷单次产量,向上取整);'
                         '「按养成目标」是打几次:每次打游戏培养目标页上属于本类型的行一次,'
                         '每次花的是本类型挑战一次的开拓力'},
                {'name': 'run_times', 'type': 'int', 'required': False, 'default': 0,
                 'note': '已完成次数;新计划传 0;「按养成目标」也是按次记,和别的计划项一样'},
                {'name': 'team_num', 'type': 'int', 'required': False, 'default': 0,
                 'note': '使用配队编号,0=游戏内当前配队'},
                {'name': 'support', 'type': 'str', 'required': False, 'default': 'none',
                 'note': '支援角色,"none"=不带支援'},
                {'name': 'diff', 'type': 'int', 'required': False, 'default': 0,
                 'note': '难度,0=自动选最高'},
            ],
        ),
        'echo_of_war': RouterEntry(
            app_id='echo_of_war',
            description='历战余响(周本)计划:plan_list 由全部周本关卡全量补齐,不支持增删条目 ——'
                        '改某关卡的挑战次数用 update(mission_id 定位,原位替换,顺序不变);'
                        'add/delete 写穿当前实例缓存,下一次一条龙 run 立即生效,无需重启;'
                        'prefer_cultivation_target 是「优先养成目标」开关(缺省开),用 set 改',
            item_from_dict=_trailblaze_power_item_from_dict,  # 条目结构与开拓力计划同型(复用 TrailblazePowerPlanItem)
            get_config=_echo_of_war_get_config,
            validate_item=_echo_of_war_validate_item,
            add=None,  # 全量补齐型列表:增删条目无意义(init_plan_list 会重排/还原)
            update=_echo_of_war_update,
            delete=None,
            id_kind='mission_id',
            item_kind='dataclass',
            supported_ops=('get', 'set', 'update', 'describe'),
            field_schema={
                'prefer_cultivation_target': {
                    'type': 'bool',
                    'desc': '优先养成目标:开着时先打游戏培养目标需要的周本(历战余响页签里排第一的那一行),'
                            '本周剩下的奖励次数都给它,配队和支援取那个周本在计划列表里的设置;'
                            '没设培养目标、页签没读出来时,照计划列表打;'
                            '那个周本不在指南数据里时也打,用游戏当前的配队、不带支援。关着时只按计划列表打',
                },
            },
            item_schema=[                {'name': 'mission_id', 'type': 'str', 'required': True,
                 'note': '周本关卡唯一 id:「生存索引 历战余响 {关卡} {区域}」;可用关卡先 get_config 读现有列表'},
                {'name': 'plan_times', 'type': 'int', 'required': True,
                 'note': '计划挑战次数(周本每周 3 次有额外奖励,超过也有基础奖励)'},
                {'name': 'run_times', 'type': 'int', 'required': False, 'default': 0,
                 'note': '本轮已完成次数;想重新挑战传 0'},
                {'name': 'team_num', 'type': 'int', 'required': False, 'default': 0,
                 'note': '使用配队编号,0=游戏内当前配队'},
                {'name': 'support', 'type': 'str', 'required': False, 'default': 'none',
                 'note': '支援角色,"none"=不带支援'},
                {'name': 'diff', 'type': 'int', 'required': False, 'default': 0,
                 'note': '难度,0=自动选最高'},
            ],
        ),
        'monthly_embers_exchange': RouterEntry(
            app_id='monthly_embers_exchange',
            description='每月余烬兑换:余烬兑换 tab 月限三件套(星轨专票/星轨通票/命运的足迹)的开关;'
                        '纯字段配置无列表项(set 直改字段,下一次 run 立即生效);'
                        '数量固定拉满不可配(用户裁定);'
                        '兑换顺序 exchange_order 为三件套全排列(get data 可读),'
                        '写入走 GUI 拖拽排序(排列语义与通用清单增删工具不匹配,不开放)',
            item_from_dict=_noop_item_from_dict,
            get_config=_monthly_embers_exchange_get_config,
            validate_item=lambda ctx, item: None,  # field-only:无列表项可校验
            add=None,
            delete=None,
            id_kind='app_id',  # field-only 占位(无列表项定位语义),照 _group 条目
            item_kind='dict',
            supported_ops=('get', 'set', 'describe'),
            field_schema={
                'special_pass_enabled': {'type': 'bool', 'desc': '兑换 星轨专票(90余烬/张,月限5) 开关'},
                'pass_enabled': {'type': 'bool', 'desc': '兑换 星轨通票(90余烬/张,月限额度动态) 开关'},
                'tracks_of_destiny_enabled': {'type': 'bool', 'desc': '兑换 命运的足迹(60余烬/张,月限1) 开关'},
            },
        ),
        'monthly_synthesize': RouterEntry(
            app_id='monthly_synthesize',
            description='每月合成:材料合成分类月限物品(当前仅自塑尘脂,残骸×800/个)的合成开关;'
                        '数量固定拉满不可配(用户裁定);'
                        '运行记录按自然月(MONTHLY),月内跑完不再跑,材料不足判失败日批补跑(用户裁定)',
            item_from_dict=_noop_item_from_dict,
            get_config=_monthly_synthesize_get_config,
            validate_item=lambda ctx, item: None,  # field-only:无列表项可校验
            add=None,
            delete=None,
            id_kind='app_id',  # field-only 占位(无列表项定位语义),照 _group 条目
            item_kind='dict',
            supported_ops=('get', 'set', 'describe'),
            field_schema={
                'self_modeling_resin_enabled': {'type': 'bool', 'desc': '合成 自塑尘脂(月限额度拉满) 开关'},
            },
        ),
        'apocalyptic_shadow': RouterEntry(
            app_id='apocalyptic_shadow',
            description='末日幻影一键挑战:随机选人占位策略(用户裁定 2026-11-16,先串流程);'
                        '纯字段配置无列表项(set 直改字段,下一次 run 立即生效);'
                        'character_pool 为列表字段,set_config 写不了 ——'
                        'get_config(key="character_pool") 可读,改池直接编辑'
                        'config/<实例>/one_dragon/apocalyptic_shadow.yml 后下一次 run 生效',
            item_from_dict=_noop_item_from_dict,
            get_config=_apocalyptic_shadow_get_config,
            validate_item=lambda ctx, item: None,  # field-only:无列表项可校验
            add=None,
            delete=None,
            id_kind='app_id',  # field-only 占位(无列表项定位语义),照 _group 条目
            item_kind='dict',
            supported_ops=('get', 'set', 'describe'),
            field_schema={
                'claim_rewards': {'type': 'bool', 'desc': '挑战成功后是否领取期次祭礼奖励(两 tab 一键全领)'},
            },
        ),
    }


_ROUTES: dict[str, RouterEntry] | None = None


def _routes() -> dict[str, RouterEntry]:
    """延迟初始化 ROUTES(避免模块级 import 循环)。"""
    global _ROUTES
    if _ROUTES is None:
        _ROUTES = _build_routes()
    return _ROUTES


def get_entry(app_id: str) -> RouterEntry | None:
    """按 app_id 取路由条目;未注册返 None(handler 拒绝)。"""
    return _routes().get(app_id)


def all_entries() -> dict[str, RouterEntry]:
    """返回全部路由(供 list_app_configs 遍历)。"""
    return _routes()
