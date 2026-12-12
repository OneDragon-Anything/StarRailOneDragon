"""MCP 配置修改工具:通用入口 + app_id 路由到领域方法(写穿 ctx + 校验前置)。

返回体方法论(P6/P15):校验/引用失败走 ConfigError 异常通道(文案带可用值/提示);
成功返回体只含增量信息(新增项 id / 变更后结构),入参回显(success/app_id/
list_field/key)与用法引导句(note→outputSchema 字段描述)不进返回体。

SR 适配:照搬自上游 backend(``6a577983``)。``_inject_category_options`` 依赖上游的
``compendium_service``(SR 无),且仅服务于已剔除的 charge_plan/notorious_hunt 路由 ——
SR 版改为 no-op(早返),待 SR 接入 category 类配置时再补。
"""
from collections.abc import Callable
from typing import Annotated

from pydantic import Field

from sr_od.backend.backend_context import SrBackendContext
from sr_od.backend.config_router import (
    _build_list_fields,
    _build_set_fields,
    _ro_item_fields_for,
    all_entries,
    get_entry,
)
from sr_od.backend.schemas import ConfigListOut, ConfigReadOut, ConfigSchemaOut


class ConfigError(Exception):
    """配置读写校验失败(app_id 不支持 / 操作不支持 / 字段或下标非法 / 项不存在)。

    文案带可用值或下一步提示;失败走异常通道,不占成功返回结构。
    """

    pass


def _require_entry(app_id: str, op: str | None = None):
    """按 app_id 取路由 entry;不存在或不支持该操作时 raise ConfigError。"""
    entry = get_entry(app_id)
    if entry is None:
        raise ConfigError(f'不支持的 app_id: {app_id}(可用清单用 list_app_configs 查)')
    if op is not None and op not in entry.supported_ops:
        raise ConfigError(f'{app_id} 不支持 {op}')
    return entry


def _require_list_field(entry, list_field: str) -> None:
    """校验 list_field 与 entry 的项类型匹配。"""
    expected = 'plan_list' if entry.item_kind == 'dataclass' else 'app_list'
    if list_field != expected:
        raise ConfigError(f'list_field 应为 {expected},实际 {list_field}')


def make_add_config_item(backend: SrBackendContext) -> Callable:
    """构造 ``add_config_item`` tool。"""
    async def add_config_item(
        app_id: Annotated[str, Field(description="app 配置 id,如 standalone_app")],
        list_field: Annotated[str, Field(description="列表字段名(plan_list/app_list)")],
        item_dict: Annotated[dict, Field(description="列表项 dict(经 from_dict 反序列化)")],
        idx: Annotated[int | None, Field(description="插入下标(0 基):插到现有第 idx 项之前;None=尾部追加。列表有序的场景(如开拓力计划按顺序执行)用 idx 控制执行顺位")] = None,
        group_id: Annotated[str | None, Field(description="组 id;None=默认组")] = None,
    ) -> str:
        """往配置的列表里加一项(如 standalone_app 的应用列表)。操作类(会改配置文件)。作用于当前激活实例;换账号用 switch_instance。

        通用入口,按 app_id 路由到该 config 的领域方法,写入前校验,不合法拒绝。
        idx 控制有序列表的插入位置(缺省尾部追加)。增删改配置前建议先调
        describe_config 查字段结构、合法值与只读项;当前配置值用 get_config 读。

        Returns:
            一句确认文字。它写明往哪个配置(app_id)的哪个列表(list_field)新增了一项,并给出新增项的标识。标识的含义随 app_id 变。
            app_id 是 standalone_app(独立应用列表)时:标识是新增的应用 ID,就是 item_dict 里 app_id 的值。它不是这一项在列表里的位置。
            app_id 是 trailblaze_power(开拓力计划)时:标识是新增项在计划列表(plan_list)里的下标,从 0 开始数。之后在它前面增删条目,这个下标会变。再用之前,用 get_config 重新读计划列表确认。
            标识只用于调用 delete_config_item 时传入 item_id;这两个配置不支持更新,确认文字括号里的 update 提示对它们不适用。
            程序界面要是开着,它内存里另有一份配置,不知道这次写入,界面上看到的还是原来的值。程序界面之后保存这份配置的话,会把它内存里的那份配置整份写回文件,这次的改动就被盖掉了。
            盖掉之后,MCP 服务内存里的那份没有变,还是这次改动之后的样子,get_config 读到的也是它。每次开始运行一条龙或独立应用(run_one_dragon、run_standalone_app)之前,MCP 服务会把全部配置重新加载。在那之后,get_config 读到的才是程序界面写回去的那份配置。
        """
        ctx = backend.ctx
        entry = _require_entry(app_id, 'add')
        _require_list_field(entry, list_field)
        if idx is not None and idx < 0:
            raise ConfigError(f'idx 应为非负下标(0 基),实际 {idx}')
        backend.align_active_instance()
        config = entry.get_config(ctx, group_id)
        item = entry.item_from_dict(item_dict)
        err = entry.validate_item(ctx, item)
        if err:
            raise ConfigError(err)
        entry.add(config, item, idx)
        new_id: str | None = None
        if hasattr(config, 'plan_list') and config.plan_list:
            # 按 entry.id_kind 取项标识;项无该属性时(如开拓力计划项无 plan_id,
            # id_kind=idx)回退列表下标 —— 直接取 .plan_id 会让已成功的 add 被误报为失败。
            # 指定 idx 插入时新项就在 idx 处(越界已由 config 层校验),不能用尾下标
            new_id = getattr(config.plan_list[-1], entry.id_kind, None)
            if new_id is None and entry.id_kind == 'idx':
                new_id = str(idx if idx is not None else len(config.plan_list) - 1)
        elif entry.id_kind == 'app_id' and isinstance(item, str):
            new_id = item
        return f'已新增 {app_id}/{list_field} 项,标识 id={new_id}(delete/update 用该 id 定位)'
    return add_config_item


def make_delete_config_item(backend: SrBackendContext) -> Callable:
    """构造 ``delete_config_item`` tool。"""
    async def delete_config_item(
        app_id: Annotated[str, Field(description="app 配置 id,如 standalone_app")],
        list_field: Annotated[str, Field(description="列表字段名")],
        item_id: Annotated[str, Field(description="项标识:standalone_app/_group 用 app_id;dataclass 路由用 plan_id 或下标(见 list_app_configs 的 id_kind)")],
        group_id: Annotated[str | None, Field(description="组 id;None=默认组")] = None,
    ) -> str:
        """从配置的列表里删一项。操作类(会改配置文件)。作用于当前激活实例;换账号用 switch_instance。

        增删改配置前建议先调 describe_config 查字段结构;项标识的取值口径
        (id_kind)用 list_app_configs 查。不是所有配置都支持删除,哪些支持看
        list_app_configs 返回的 supported_ops。历战余响(echo_of_war)的条目是固定的,
        不支持删除;要改其中一项的内容,用 update_config_item。

        删掉的项没有撤销功能。只有 standalone_app 和 trailblaze_power 删掉的项,可以用
        add_config_item 按原来的内容和位置重新加回来。

        Returns:
            一句确认文字。它写明在哪个配置(app_id)的哪个列表(list_field)里删了项,并写出被删项的标识。标识就是这次调用传入的 item_id,原样写出。它的含义随 app_id 变。
            app_id 是 standalone_app(独立应用列表)时:标识是应用的 ID,不是它在列表里的位置。列表里这个应用 ID 出现几次,这一次就删掉几项。
            app_id 是 _group(一条龙应用组)时:标识是应用的 ID。删掉的是这个应用在一条龙应用组里保存的记录,也就是它是否启用、在一条龙里排第几位。删掉后它不再参与一条龙运行。应用本身没有被移除。这两样记录没有工具能恢复:add_config_item 不支持 _group,也没有工具能改应用是否启用或排列顺序。想让这个应用回到一条龙,只能由使用者在程序界面上重新启用、重新排位置。
            app_id 是 trailblaze_power(开拓力计划)时:标识是被删那一项在计划列表(plan_list)里的下标,从 0 开始数。确认文字只写下标,不写删掉的是哪个关卡。这次删掉一项,排在它后面的各项会往前挪一位,下标各减 1。所以之前读到的下标可能已经指向别的项。删之前用 get_config 重新读计划列表,确认下标对应的是要删的那一项。
            程序界面要是开着,它内存里另有一份配置,不知道这次写入,界面上看到的还是原来的值。程序界面之后保存这份配置的话,会把它内存里的那份配置整份写回文件,这次的改动就被盖掉了。
            盖掉之后,MCP 服务内存里的那份没有变,还是这次改动之后的样子,get_config 读到的也是它。每次开始运行一条龙或独立应用(run_one_dragon、run_standalone_app)之前,MCP 服务会把全部配置重新加载。在那之后,get_config 读到的才是程序界面写回去的那份配置。
        """
        ctx = backend.ctx
        entry = _require_entry(app_id, 'delete')
        _require_list_field(entry, list_field)
        backend.align_active_instance()
        config = entry.get_config(ctx, group_id)
        deleted = entry.delete(config, item_id)
        if not deleted:
            raise ConfigError(f'未找到 id={item_id}')
        return f'已删除 {app_id}/{list_field} 项 id={item_id}'
    return delete_config_item


def make_update_config_item(backend: SrBackendContext) -> Callable:
    """构造 ``update_config_item`` tool(按 item_id 原位替换列表项)。"""
    async def update_config_item(
        app_id: Annotated[str, Field(description="app 配置 id,如 trailblaze_power")],
        list_field: Annotated[str, Field(description="列表字段名(plan_list)")],
        item_id: Annotated[str, Field(description="项标识,按 list_app_configs 的 id_kind(如 echo_of_war 用 mission_id)")],
        item_dict: Annotated[dict, Field(description="替换后的列表项完整 dict(全字段覆盖,未传字段取默认值)")],
        group_id: Annotated[str | None, Field(description="组 id;None=默认组")] = None,
    ) -> str:
        """按项标识原位更新配置列表里的一项。操作类(会改配置文件)。作用于当前激活实例;换账号用 switch_instance。

        适用于「全量补齐型」列表(如历战余响计划:全部周本关卡常驻,只改次数不增删
        条目)——原位替换保持顺序,写入前校验,不合法拒绝。不是所有配置都支持更新,
        哪些支持看 list_app_configs 返回的 supported_ops;目前只有 echo_of_war
        (历战余响计划)支持。历战余响的条目是固定的,不支持增加和删除。
        standalone_app(独立应用列表)和 trailblaze_power(开拓力计划)支持增加和删除
        条目(add_config_item / delete_config_item),不支持更新;要改其中一项,先用
        delete_config_item 删掉,再用 add_config_item 按原来的位置加回来。改前建议先
        get_config 读现有条目、describe_config 查字段结构。

        Returns:
            一句确认文字。它写明在哪个配置(app_id)的哪个列表(list_field)里更新了项,并写出被更新项的标识。标识就是这次调用传入的 item_id,原样写出。
            app_id 是 echo_of_war(历战余响计划)时:标识是被更新那一项的关卡 id(mission_id),不是它在列表里的位置。确认文字只写关卡 id,不写改成了什么内容;要看更新后的内容,用 get_config 重新读。
            程序界面要是开着,它内存里另有一份配置,不知道这次写入,界面上看到的还是原来的值。程序界面之后保存这份配置的话,会把它内存里的那份配置整份写回文件,这次的改动就被盖掉了。
            盖掉之后,MCP 服务内存里的那份没有变,还是这次改动之后的样子,get_config 读到的也是它。每次开始运行一条龙或独立应用(run_one_dragon、run_standalone_app)之前,MCP 服务会把全部配置重新加载。在那之后,get_config 读到的才是程序界面写回去的那份配置。
        """
        ctx = backend.ctx
        entry = _require_entry(app_id, 'update')
        _require_list_field(entry, list_field)
        backend.align_active_instance()
        config = entry.get_config(ctx, group_id)
        item = entry.item_from_dict(item_dict)
        err = entry.validate_item(ctx, item)
        if err:
            raise ConfigError(err)
        updated = entry.update(config, item_id, item)
        if not updated:
            raise ConfigError(f'未找到 id={item_id}')
        return f'已更新 {app_id}/{list_field} 项 id={item_id}'
    return update_config_item


def make_get_config(backend: SrBackendContext) -> Callable:
    """构造 ``get_config`` tool(读配置字段/全 data)。"""
    async def get_config(
        app_id: Annotated[str, Field(description="app 配置 id,如 standalone_app")],
        key: Annotated[str | None, Field(description="字段名;None=返全 data")] = None,
        group_id: Annotated[str | None, Field(description="组 id;None=默认")] = None,
    ) -> ConfigReadOut:
        """读配置里的一个字段,或者读整份配置。观察类(只读,不改任何状态)。作用于当前激活实例;换账号用 switch_instance。

        字段结构与合法值用 describe_config 查;可用配置清单用 list_app_configs。
        读到的是 MCP 服务之前读进内存的那份配置,不是每次调用都重新读配置文件。
        用写配置的工具(set_config、add_config_item、update_config_item、
        delete_config_item)改过的值,马上就能读到。使用者在程序界面上改过的值,
        要等配置重新加载之后才读得到。重新加载有两种。一种是 MCP 服务每次开始运行
        一条龙或独立应用(run_one_dragon、run_standalone_app)之前,这时全部配置都会
        重新加载。另一种是启用的账号实例变了(switch_instance 工具切的,或者使用者
        在界面上切的):下一次读取会先切到新实例,独立应用列表(standalone_app)、
        开拓力计划(trailblaze_power)、历战余响计划(echo_of_war)这三份一定重新读;
        其余配置在这个服务进程里是按实例各留一份的,之前读过新实例的、之后没有全部
        重新加载过,读到的还是上一次读进来的值。

        Returns:
            value 和 data 每次都会返回,这次没用到的那一个固定是 null。
            没传 key 时(传 None 或空字符串都算),读的是整份配置,内容在 data 里:
                data: 这份配置里存下来的全部字段和值;有哪些字段随 app_id 变。里面可能有 describe_config 没列出的字段,这些字段写配置的工具改不了,只能在这里读到。没保存过的字段可能不在里面,这时程序用的是默认值。内容是空的,表示没有从配置文件里读到任何设置,程序全部按默认值运行。一条龙应用组(_group)的 app_list 是文件里保存过的记录,哪些应用会在一条龙里运行,以 list_applications 为准。
            传了 key 时,只读这一个字段,结果在 value 里:
                value: 这个字段存下来的值。key 只能写最外层的字段名,读不了列表里的某一项。是 null 有两种可能,本工具不区分,也不报错:这份配置里没有这个字段(字段名写错时就是这样),或者存的就是 null。null 不表示程序在用 null:没保存过的字段读出来就是 null,程序用的是默认值。可改字段的当前值,describe_config 里有。
        """
        ctx = backend.ctx
        entry = _require_entry(app_id)
        backend.align_active_instance()
        config = entry.get_config(ctx, group_id)
        if key:
            return ConfigReadOut(value=config.data.get(key))
        return ConfigReadOut(data=dict(config.data))
    return get_config


def make_set_config(backend: SrBackendContext) -> Callable:
    """构造 ``set_config`` tool(写简单/enum 字段 + 校验只读)。"""
    async def set_config(
        app_id: Annotated[str, Field(description="app 配置 id,如 standalone_app")],
        key: Annotated[str, Field(description="字段名(如 active_app_id)")],
        value: Annotated[str | int | bool, Field(description="字段值")],
        group_id: Annotated[str | None, Field(description="组 id;None=默认")] = None,
    ) -> str:
        """写配置的简单字段(开关/下拉/输入)。操作类(会改配置文件)。作用于当前激活实例;换账号用 switch_instance。

        只读字段(运行态/身份)拒绝;写穿 ctx 缓存实例并落盘,enum 字段值不合法时
        错误附可用值列表。列表项的增/删/改用 add_config_item /
        delete_config_item / update_config_item;改前建议先调 describe_config
        查字段结构、合法值与只读项。

        Returns:
            一句确认文字。它写明在哪个配置(app_id)里设置了哪个字段(key),值是多少。
            确认文字里的值是按这次传入的值写的,不是从配置里重新读出来的。确认文字里的值不带引号,分不出存进去的是文字还是数字。配置里实际存了什么,以 get_config 读到的为准。
            字段是开关、传入的是文字时:只有 true 和 false 能通过检查(忽略首尾空格、不区分大小写)。它们会先变成开关的值再写入,所以确认文字里写的是 True 或 False。
            其余情况传入什么就写什么。传的是空字符串时,等号后面什么都没有。
            确认文字只说明值通过了工具的检查、已经写进配置,不代表这个值是合适的取值。输入字段(要自己填内容的那一种)填什么文字都接受,工具不检查它的内容。
            写入的值马上就能用 get_config 读到,不用等配置重新加载。
            程序界面要是开着,它内存里另有一份配置,不知道这次写入,界面上看到的还是原来的值。程序界面之后保存这份配置的话,会把它内存里的那份配置整份写回文件,这次的改动就被盖掉了。
            盖掉之后,MCP 服务内存里的那份没有变,还是这次改动之后的样子,get_config 读到的也是它。每次开始运行一条龙或独立应用(run_one_dragon、run_standalone_app)之前,MCP 服务会把全部配置重新加载。在那之后,get_config 读到的才是程序界面写回去的那份配置。
        """
        ctx = backend.ctx
        entry = _require_entry(app_id, 'set')
        backend.align_active_instance()
        config = entry.get_config(ctx, group_id)
        if hasattr(config, '_RO_FIELDS') and key in config._RO_FIELDS:
            raise ConfigError(f'{key} 是只读字段(运行态/身份),不可 set')
        if entry.field_schema and key not in entry.field_schema:
            raise ConfigError(f'{key} 不在 {app_id} 的可改字段中(可用: {list(entry.field_schema.keys())})')
        if entry.field_schema and key in entry.field_schema:
            field_meta = entry.field_schema[key]
            if field_meta.get('type') == 'enum' and 'enum_cls' in field_meta:
                valid_values = [m.value.value for m in field_meta['enum_cls']]
                if value not in valid_values:
                    raise ConfigError(f'{key} 值 {value} 不合法(可用: {valid_values})')
            # 布尔矫正:MCP 客户端可能把 JSON 布尔序列化成字符串落进 yaml
            # (实测 'false' 字符串在 Python 侧为真值,开关语义反转),按字段
            # 类型 coerce 回真布尔
            if field_meta.get('type') == 'bool' and isinstance(value, str):
                lowered = value.strip().lower()
                if lowered not in ('true', 'false'):
                    raise ConfigError(f'{key} 值 {value!r} 不是合法布尔(true/false)')
                value = lowered == 'true'
        config.update(key, value)
        config.save()
        return f'已设置 {app_id}.{key}={value}'
    return set_config


def make_describe_config(backend: SrBackendContext) -> Callable:
    """构造 ``describe_config`` tool(返回结构化 schema,智能体一看就懂)。"""
    async def describe_config(
        app_id: Annotated[str, Field(description="app 配置 id,如 standalone_app")],
        category: Annotated[str | None, Field(description="可选:查特定 category 的 mission_type 合法值(SR 暂无 category 路由,保留参数)")] = None,
        group_id: Annotated[str | None, Field(description="组 id;None=默认")] = None,
    ) -> ConfigSchemaOut:
        """描述配置结构(可改字段 / 只读字段 / 列表项结构 / 加项示例)。观察类(只读,不改任何状态)。作用于当前激活实例;换账号用 switch_instance。

        写配置的工具要传什么,照这里给的结构来填:改字段(set_config)看 set_fields;
        加项、删项、改项用的列表名、项的标识和项的内容,看 list_fields。
        完整的配置内容(包括列表里现在有哪些项)用 get_config 读。不知道有哪些 app_id
        时,先 list_app_configs。
        一份配置支持哪些操作,以 list_app_configs 返回的 supported_ops 为准。
        set_fields 和 list_fields 里有内容,不表示对应的操作可用;不支持的操作,
        调用会被拒绝。
        返回的内容里,只有 set_fields 里的 value 会随配置内容变。它读的是 MCP 服务
        之前读进内存的那份配置,不是每次调用都重新读配置文件。用写配置的工具改过的
        值,马上就能读到。使用者在程序界面上改过的值,要等配置重新加载之后才读得到;
        什么时候重新加载,和 get_config 一样,见 get_config 的说明。其余内容不随配置
        内容变。

        Returns:
            description: 这份配置的用途说明。
            set_fields: 可以用 set_config 改的字段。空列表表示这份配置没有可以用 set_config 改的字段。每项有:
                name: 字段名。调用 set_config 时原样填进 key。
                type: 这个字段是开关还是文字。目前只有两种:bool 是开关,str 是要自己填内容的文字。
                value: 这个字段现在的值,也就是程序正在用的值。没保存过的字段,这里写的是默认值,不是 null。
                desc: 这个字段是干什么的。
                note: 不是每个字段都有。能填什么值要到别处去查的字段才带它,它写明到哪里查。
            ro_fields: 不允许用 set_config 改的字段名,传了会被拒绝。它们不会出现在 set_fields 里。目前所有配置都没有这种字段,这个列表恒为空。
            list_fields: 这份配置里的列表的结构,加项、删项、改项都照它来。空列表表示这份配置没有列表项;不为空时只有一项。每项有:
                name: 这个列表在配置里的字段名。调用 add_config_item、delete_config_item、update_config_item 时原样填进 list_field。
                id_kind: 用什么来指认列表里的一项。app_id 是用应用 ID,idx 是用下标(从 0 开始数),mission_id 是用关卡 id。调用 delete_config_item 和 update_config_item 时,item_id 按它来填。
                id_source: 固定提示,写明这些标识用 get_config 读配置的哪里能拿到。
                item_kind: 列表里的一项在程序里是什么形态。str 表示一项就是一个应用 ID;dict 和 dataclass 表示一项里有多个字段。传参不受它影响:传给 add_config_item 和 update_config_item 的 item_dict,照样按 item_fields 和 add_example 拼。
                item_fields: 列表里的一项有哪些字段。每项有:
                    name: 字段名。拼 item_dict 时用它做键。
                    type: 这个字段要填数字、开关还是文字。int 是数字,bool 是开关,str 是文字。
                    required: 是 true 表示这个字段必须自己填。是 false 或者没有这一项,都表示可以不传。
                    default: 这个字段不传时程序用的值。只有声明了默认值的字段才带这一项。
                    note: 这个字段是什么、怎么填。
                note: 对所有配置都一样的一句提示:item_fields 没列出的字段可以不传。
                ro_item_fields: 加项时不需要传的字段名。它们不会出现在 add_example 里。目前所有配置都没有这种字段,这个列表恒为空。
                add_example: 加一项或改一项时 item_dict 的样例。键是字段名:必填的字段和有默认值的可选字段都在里面。值是这个字段不传时程序用的默认值。必填又没有默认值的字段,值是空字符串,那只是占位,要换成真实的内容。没出现在里面的字段都可以不传。
                validate_hint: 加项或改项时工具会检查什么。检查不通过,那次调用会失败,失败原因里会写明。没有要提醒的内容时是空字符串。
        """
        ctx = backend.ctx
        entry = _require_entry(app_id)
        backend.align_active_instance()
        config = entry.get_config(ctx, group_id)
        ro_fields: set[str] = set(getattr(config, '_RO_FIELDS', set()))

        # set_fields
        set_fields = _build_set_fields(config, entry.field_schema, ro_fields)

        # list_fields
        ro_item = _ro_item_fields_for(app_id)
        list_fields = _build_list_fields(entry, ro_item)

        # category 参数:查 mission_type 合法值(SR 当前无 category 路由,no-op)
        if category and list_fields:
            _inject_category_options(ctx, app_id, category, list_fields[0])

        return ConfigSchemaOut(
            description=entry.description,
            set_fields=set_fields,
            ro_fields=sorted(ro_fields),
            list_fields=list_fields,
        )
    return describe_config


def _inject_category_options(
    ctx: object, app_id: str, category: str, list_field: dict,
) -> None:
    """对 list_fields[0].item_fields 里 mission_type_name 注入 category 的合法值。

    SR 适配:上游版按 charge_plan/notorious_hunt 调 ``ctx.compendium_service`` 取合法值;
    SR 无 compendium_service 且这两条路由已剔除 → 当前无 category 路由,no-op 早返。
    待 SR 接入 category 类配置(如关卡分类)时,在此补对应领域查询。
    """
    return


def make_list_app_configs(backend: SrBackendContext) -> Callable:
    """构造 ``list_app_configs`` tool(列出可改配置,首次发现入口)。"""
    async def list_app_configs() -> ConfigListOut:
        """列出可改配置的 app_id 清单。观察类(只读,不改任何状态)。

        不知道有哪些配置、app_id 该填什么时,先调它。
        清单是程序里固定写好的,不读配置文件。这份清单和账号无关,也不随配置内容变。
        能改的字段有哪些、列表项怎么填,用 describe_config 查。配置现在的内容用
        get_config 读。

        Returns:
            configs: 可改配置的清单,每项是一份配置。每项有:
                app_id: 这份配置的标识。调用其余配置工具时,原样填进它们的 app_id 参数。
                description: 这份配置的用途说明。里面提到某个操作,不表示这份配置支持它。支持哪些操作,只看 supported_ops。
                supported_ops: 这份配置支持哪些操作。get 是读配置(get_config),set 是改字段(set_config),add 是加列表项(add_config_item),delete 是删列表项(delete_config_item),update 是改列表项(update_config_item),describe 是查配置结构(describe_config)。名单里没有的操作,调用对应的工具会被拒绝。
                item_kind: 列表里的一项在程序里是什么形态。值是 str 表示一项就是一个应用 ID;值是 dict 和 dataclass 表示一项里有多个字段。加项、删项、改项时,它决定 list_field 填什么:dataclass 填 plan_list,其余填 app_list。
                id_kind: 用什么来指认列表里的一项。值是 app_id 表示用应用 ID,是 idx 表示用下标(从 0 开始数),是 mission_id 表示用关卡 id。调用 delete_config_item 和 update_config_item 时,item_id 按它来填。describe_config 返回的 list_fields 是空列表的配置,没有可以加、删、改的列表项;它们的 item_kind 和 id_kind 都只是占位,没有含义。
        """
        configs: list[dict] = []
        for app_id, entry in all_entries().items():
            configs.append({
                'app_id': app_id,
                'description': entry.description,
                'supported_ops': list(entry.supported_ops),
                'item_kind': entry.item_kind,
                'id_kind': entry.id_kind,
            })
        return ConfigListOut(configs=configs)
    return list_app_configs
