"""自定义 operation 运行入口的底层能力:扫描 / op_id 解析 / args 校验。

本模块仅做纯反射(扫描 + ``inspect.signature``),不实例化任何 operation
(``SrOperation.__init__`` 会构造 ``OpenAndEnterGame`` 等有副作用的依赖)。
供 ``list_operations`` / ``describe_operation`` / ``run_operation`` 复用。

详见设计 spec §4.4(扫描根 operations/、三重过滤、op_id 拆分、纯反射)。
"""
import builtins
import contextlib
import difflib
import importlib
import inspect
import json
import sys
import types
import typing
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from one_dragon.utils import os_utils
from sr_od.backend.schemas import (
    OperationInfo,
    OperationListResult,
    OperationParam,
)

if TYPE_CHECKING:
    from typing import Any

    from sr_od.context.sr_context import SrContext


# 扫描根：sr_od.operations = 通用 op；sr_od.application = 各 app 的 tools/ 工具 op
# app 的 Application 子类被 _ABSTRACT_BASES 过滤只收 bare Operation；新增 tools/ 自动被发现
_SCAN_ROOTS: list[str] = [
    'sr_od.operations',
    'sr_od.application',
]
# 显式排除的抽象/中间基类(已按 SR 业务裁剪,去掉上游专属基类)
_ABSTRACT_BASES: set[str] = {
    'Operation', 'Application', 'SrOperation', 'SrApplication',
    'OneDragonApp', 'GroupApplication',
}
# JSON 可序列化的标量/容器类型
_JSON_SCALAR_TYPES: tuple[type, ...] = (str, int, float, bool, list, dict, tuple)

# 扫描结果缓存(refresh=True 强制重扫)
_CACHE: OperationListResult | None = None


def _is_runnable_op(module_name: str, cls: object) -> bool:
    """三重过滤:issubclass(Operation) + 排除 Application/基类 + __module__ 守卫 + *Base 兜底。

    Args:
        module_name: 当前扫描的模块名(用于 ``__module__`` 守卫,排除 import 进来的类)。
        cls: 待判定的对象。

    Returns:
        是否为可运行的裸 operation(非 Application 子类、非抽象基类)。
    """
    from one_dragon.base.operation.application_base import Application
    from one_dragon.base.operation.operation import Operation

    if not inspect.isclass(cls) or not issubclass(cls, Operation):
        return False
    # __module__ 守卫:排除 from ... import SomeOp re-export 与基类
    if getattr(cls, '__module__', None) != module_name:
        return False
    # 口径是 issubclass(Operation),必须显式排除 Application 子类
    if issubclass(cls, Application):
        return False
    if cls.__name__ in _ABSTRACT_BASES:
        return False
    return not cls.__name__.endswith('Base')


def _iter_py_modules(pkg: str) -> Iterator[str]:
    """遍历扫描根包下所有 .py(跳过 ``__init__.py``),产出 dotted module path。

    Args:
        pkg: 扫描根包名(如 ``sr_od.operations``)。
    """
    src_root = Path(os_utils.get_work_dir()) / 'src'
    pkg_dir = src_root.joinpath(*pkg.split('.'))
    if not pkg_dir.is_dir():
        return
    for f in pkg_dir.rglob('*.py'):
        if f.name == '__init__.py':
            continue
        rel = f.relative_to(pkg_dir).with_suffix('')
        module = f'{pkg}.{".".join(rel.parts)}'
        yield module


def _annotation_display(annotation: 'Any') -> str:
    """把类型注解转成可读字符串(``str`` → ``'str'``、``ChargePlanItem`` → ``'ChargePlanItem'``)。

    要靠 ``__type__`` 选分支的联合类型(两个及以上「数据类 + from_dict」分支)列出各分支的
    类名——``str(annotation)`` 对它只会显示别名或带模块路径的长串,调用方看不出有哪些类可选。
    """
    if annotation is inspect.Parameter.empty:
        return 'Any'
    if isinstance(annotation, type):
        return annotation.__name__
    tagged = _tagged_union_branches(annotation)
    if tagged:
        return _tagged_union_display(tagged)
    return str(annotation)


#: 联合类型参数字典里标参数类名的键，按它选分支；与遥测 serialize_action 的 __type__ 同名同义
UNION_TYPE_TAG_KEY: str = '__type__'


def _resolve_annotations(cls: type) -> 'dict[str, Any]':
    """把 ``cls.__init__`` 的注解解析为真实类型,剔除 self/ctx 与 *args/**kwargs。

    ``from __future__ import annotations`` 下 ``inspect.signature`` 拿到的注解是字符串,
    字符串裸名匹配认不得 ``list[str]``/``dict[str, str]`` 等泛型写法 → 泛型列表参数被
    误判为不可序列化(2026-11-04 实测:``team_names: list[str]`` 被 run_operation 拒收)。
    故按定义模块命名空间求值还原;**逐参数求值**——单个参数求值失败(如注解引用仅
    TYPE_CHECKING 导入的前向引用名)只该参数回退字符串注解、由裸名匹配兜底,不影响
    其余参数的可序列化判定(整体求值一败俱败)。
    """
    try:
        sig = inspect.signature(cls.__init__)
    except (TypeError, ValueError):
        return {}
    module_ns = vars(sys.modules.get(cls.__module__, builtins))
    hints: dict[str, Any] = {}
    for p in sig.parameters.values():
        if p.name in ('self', 'ctx') or p.kind in (
                inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        ann = p.annotation
        if isinstance(ann, str):
            with contextlib.suppress(Exception):
                ann = eval(ann, module_ns)  # noqa: S307 注解求值,命名空间限定为定义模块
            # 求值失败保留字符串注解,由裸名匹配兜底
        hints[p.name] = ann
    return hints


def _annotation_json_serializable(annotation: 'Any') -> bool:
    """判断类型注解是否 JSON 可序列化(标量/list/dict/Optional/Union;自定义类 → False)。

    无注解按可序列化处理(调用方经 JSON 传值,运行时再校验)。
    """
    if annotation is inspect.Parameter.empty:
        return True
    if isinstance(annotation, str):
        # 字符串形式注解:仅匹配已知标量/容器名
        return annotation.strip() in ('str', 'int', 'float', 'bool', 'list', 'dict', 'tuple')
    origin = typing.get_origin(annotation)
    if origin is None:
        # 简单类型:标量/容器 → True;其它自定义类(ChargePlanItem 等) → False
        if isinstance(annotation, type):
            return issubclass(annotation, _JSON_SCALAR_TYPES) or annotation is type(None)
        return False
    # 泛型按元素级判定可传性：list[str] 等元素可传 → True；元素含不可传类型 → False
    # 元素级判定是防 dict 元素借容器通道静默直达 __init__
    if origin in (list, dict, tuple, set):
        args = [a for a in typing.get_args(annotation) if a is not Ellipsis]
        if not args:
            return True  # 未参数化容器
        return all(_annotation_json_serializable(a) for a in args)
    # Union 按 非 None 分支判定：None 分支不算可序列化证据，防 Optional[自定义类] 因能传 None 误判为可直传
    # 其值的规整归 coercible 判定
    if origin is types.UnionType or origin is typing.Union:
        non_none = [a for a in typing.get_args(annotation) if a is not type(None)]
        return any(_annotation_json_serializable(a) for a in non_none)
    return False


def _from_dict_type(tp: 'Any') -> 'type | None':
    """注解本身是 ``@dataclass`` + 可调用 ``from_dict`` 的类时返回该类,否则 None。"""
    if (isinstance(tp, type) and hasattr(tp, '__dataclass_fields__')
            and callable(getattr(tp, 'from_dict', None))):
        return tp
    return None


def _annotation_allows_none(annotation: 'Any') -> bool:
    """注解是否接受 None 值(仅 ``Optional``/``Union`` 含 None 分支时 True)。"""
    origin = typing.get_origin(annotation)
    return (origin is types.UnionType or origin is typing.Union) and type(None) in typing.get_args(annotation)


def _tagged_union_branches(annotation: 'Any') -> 'list[type]':
    """联合类型里要靠 ``__type__`` 选分支的那些:「数据类 + from_dict」分支有两个及以上
    时返回它们,否则空表(恰好一个时按书写顺序就能唯一定位,照旧不要求带键)。"""
    origin = typing.get_origin(annotation)
    if not (origin is types.UnionType or origin is typing.Union):
        return []
    branches = [_from_dict_type(a) for a in typing.get_args(annotation)]
    dataclasses = [b for b in branches if b is not None]
    return dataclasses if len(dataclasses) >= 2 else []


def _tagged_union_display(branches: 'list[type]') -> str:
    """多分支联合的可读形态(描述与校验报错共用):列出可选类名与传法。"""
    return f"dict(带 '{UNION_TYPE_TAG_KEY}' = {' | '.join(b.__name__ for b in branches)})"


def _coerce_tagged_union(branches: 'list[type]', value: dict) -> 'Any':
    """多分支联合按字典里的 ``__type__`` 选分支并规整(调用方保证值是 dict)。

    为什么不按字典内容选分支:必填字段组合相同的参数类靠内容分不开(同组合的类不止
    一个),选错分支不会报错、只会在后面缺字段时炸出误导性的 TypeError。所以类名必须由
    调用方写明;``__type__`` 只是选分支用的,不进 ``from_dict``。

    Raises:
        TypeError: 没带 ``__type__``,或名字不在这些分支里(文案列出可选类名)。
    """
    by_name = {b.__name__: b for b in branches}
    tag = value.get(UNION_TYPE_TAG_KEY)
    if not isinstance(tag, str) or tag not in by_name:
        raise TypeError(f'参数字典须带 {UNION_TYPE_TAG_KEY!r} 写明参数类名'
                        f'(可选: {" | ".join(by_name)})')
    payload = {k: v for k, v in value.items() if k != UNION_TYPE_TAG_KEY}
    return by_name[tag].from_dict(payload)


def _is_non_bool_int(value: 'Any') -> bool:
    """值是整数且不是 bool(bool 是 int 子类,不排除会让 true 借整数通道进 float 注解)。"""
    return isinstance(value, int) and not isinstance(value, bool)


def _coerce_value(annotation: 'Any', value: 'Any') -> 'tuple[bool, Any]':
    """把 JSON 值规整为注解形态(值→注解的**单一规整源**)。

    校验(``validate_args`` 干跑判可行性)与实例化前规整(``coerce_params``)共用
    本函数,两处行为永不漂移。可处理的形态(其余一律 ``(False, 原值)``):

    - 注解是 ``@dataclass``+``from_dict`` 且值为 dict → 实例;
    - ``Optional``/``Union``:按匹配的非 None 分支递归规整(None 值无需动作,
      匹配与否归校验的值匹配层);「数据类 + from_dict」分支有两个及以上时,
      dict 值必须带 ``__type__`` 写明参数类名,按它选分支(见
      :func:`_coerce_tagged_union`);
    - ``list[X]`` / ``dict[K, X]`` 且 X 为 dataclass+from_dict:值是 list/dict
      且元素全为 dict → 逐元素规整(元素规整只做 list 与 dict 的值,tuple/set
      的定长异构形态不做);
    - ``tuple``/``set`` 注解(裸或参数化)且值为 list → 纯容器转换(JSON 只有
      list,转换为对应容器)。
    - ``float`` 注解(含求值失败回退的裸名 ``'float'``)且值为整数且非 bool
      → 转成小数;转不动(``OverflowError``,如超大整数)→ ``(False, 原值)``,
      由构造函数自己的范围校验拒。

    Returns:
        ``(是否已规整, 规整后的值)``;未规整时值原样返回,由调用方处置
        (值本就匹配注解的放行、不匹配的拒)。
    """
    tp = _from_dict_type(annotation)
    if tp is not None:
        if isinstance(value, dict):
            return True, tp.from_dict(value)
        return False, value

    origin = typing.get_origin(annotation)
    if origin is types.UnionType or origin is typing.Union:
        if value is not None:
            tagged = _tagged_union_branches(annotation)
            if tagged and isinstance(value, dict):
                return True, _coerce_tagged_union(tagged, value)
            for branch in typing.get_args(annotation):
                if branch is type(None):
                    continue
                ok, coerced = _coerce_value(branch, value)
                if ok:
                    return True, coerced
        return False, value

    if annotation is tuple or origin is tuple:
        if isinstance(value, list):
            return True, tuple(value)
        return False, value
    if annotation is set or origin is set:
        if isinstance(value, list):
            return True, set(value)
        return False, value

    if origin is list or annotation is list:
        args = typing.get_args(annotation)
        if args:
            elem = args[0]
            if (_from_dict_type(elem) is not None and isinstance(value, list)
                    and all(isinstance(e, dict) for e in value)):
                return True, [_coerce_value(elem, e)[1] for e in value]
        return False, value
    if origin is dict or annotation is dict:
        args = typing.get_args(annotation)
        if len(args) == 2:
            elem = args[1]
            if (_from_dict_type(elem) is not None and isinstance(value, dict)
                    and all(isinstance(e, dict) for e in value.values())):
                return True, {k: _coerce_value(elem, e)[1] for k, e in value.items()}
        return False, value

    if annotation is float or (isinstance(annotation, str) and annotation.strip() == 'float'):
        if _is_non_bool_int(value):
            try:
                return True, float(value)
            except OverflowError:
                return False, value  # 超大整数转不成小数,原样留给构造函数的范围校验拒
        return False, value

    return False, value


def _annotation_coercible(annotation: 'Any') -> bool:
    """注解可否从 JSON 结构规整为实例(能力面与 ``_coerce_value`` 一致)。

    顶层 ``@dataclass``+``from_dict``、``Optional``/``Union`` 分支含之、
    ``list[X]`` 元素 / ``dict[K, X]`` 值为之一 → True。tuple/set 的纯容器
    转换不算 coercible(其参数 ``json_serializable`` 已为 True,走值匹配层)。
    """
    if _from_dict_type(annotation) is not None:
        return True
    origin = typing.get_origin(annotation)
    if origin is types.UnionType or origin is typing.Union:
        return any(
            a is not type(None) and _annotation_coercible(a)
            for a in typing.get_args(annotation)
        )
    if origin is list:
        args = typing.get_args(annotation)
        return len(args) == 1 and _annotation_coercible(args[0])
    if origin is dict:
        args = typing.get_args(annotation)
        return len(args) == 2 and _annotation_coercible(args[1])
    return False


def _coercible_expectation(annotation: 'Any') -> str:
    """coercible 注解的期望 JSON 值形态(校验错误信息给调用方的可读提示)。"""
    tp = _from_dict_type(annotation)
    if tp is not None:
        return f'dict({tp.__name__} 的字段)'
    origin = typing.get_origin(annotation)
    if origin is types.UnionType or origin is typing.Union:
        tagged = _tagged_union_branches(annotation)
        if tagged:
            inner = _tagged_union_display(tagged)
        else:
            args = typing.get_args(annotation)
            branches = [a for a in args if a is not type(None)]
            inner = _coercible_expectation(branches[0]) if branches else '?'
        if type(None) in typing.get_args(annotation):
            return f'{inner} 或 null'
        return inner
    if origin is list:
        args = typing.get_args(annotation)
        return f'list[{_coercible_expectation(args[0])}]' if args else 'list'
    if origin is dict:
        args = typing.get_args(annotation)
        if len(args) == 2:
            return f'dict[key, {_coercible_expectation(args[1])}]'
        return 'dict'
    return _annotation_display(annotation)


def _value_matches_annotation(value: 'Any', annotation: 'Any') -> bool:
    """轻量核对 JSON 值与注解是否相符(只拦「明确不符」,无法判定一律放行)。

    只处理能静态判定的形态:标量 / list / dict / Optional(None 或匹配任一非 None 分支)。
    Union 多分支、字符串注解、未参数化容器等无法可靠判定 → True 放行,交给 op 构造期校验。
    """
    if annotation is inspect.Parameter.empty:
        return True
    origin = typing.get_origin(annotation)
    if origin is types.UnionType or origin is typing.Union:
        args = typing.get_args(annotation)
        if value is None:
            return type(None) in args
        return any(
            a is not type(None) and _value_matches_annotation(value, a) for a in args
        )
    if value is None:
        return annotation is type(None)
    if isinstance(annotation, type):
        if annotation is bool:
            return isinstance(value, bool)   # bool 是 int 子类,必须先判
        if annotation in (str, int, float):
            if annotation is float:
                # float 容纳整数值(30 与 30.0 数值相同):整数且非 bool 放行
                return isinstance(value, float) or _is_non_bool_int(value)
            return isinstance(value, annotation)
        if annotation is list:
            return isinstance(value, list)
        if annotation is dict:
            return isinstance(value, dict)
        if annotation is tuple:
            # JSON 只有 list:tuple/set 注解接受 list 值(实例化前 coerce_params 转换)
            return isinstance(value, (tuple, list))
        if annotation is set:
            return isinstance(value, (set, frozenset, list))
    if origin is list:
        return isinstance(value, list)
    if origin is dict:
        return isinstance(value, dict)
    if origin is tuple:
        return isinstance(value, (tuple, list))
    if origin is set:
        return isinstance(value, (set, frozenset, list))
    if isinstance(annotation, str):
        # 字符串注解(求值失败回退):仅裸名可判
        name = annotation.strip()
        checks = {
            'str': str, 'int': int, 'float': float, 'bool': bool,
            'list': list, 'dict': dict, 'tuple': tuple,
        }
        if name in checks:
            expected = checks[name]
            if expected is bool:
                return isinstance(value, bool)
            if expected is float:
                # 与类型对象分支同规则:float 容纳整数值,整数且非 bool 放行
                return isinstance(value, float) or _is_non_bool_int(value)
            return isinstance(value, expected)
        return True
    return True


def coerce_params(cls: type, args: dict) -> dict:
    """实例化前,把各参数的 JSON 值规整为注解形态(单一源 = ``_coerce_value``)。

    覆盖 dataclass+from_dict 及其 Optional/Union 分支、list/dict 容器元素级
    规整、tuple/set 注解的 list 值转换、float 注解收整数转小数;不适用规整
    的参数原样保留。返回新 dict(不就地改调用方传入的 args)。可行性已由
    ``validate_args`` 干跑校验,此处按同一函数真跑,行为不漂移。
    """
    try:
        sig = inspect.signature(cls.__init__)
    except (TypeError, ValueError):
        return args
    hints = _resolve_annotations(cls)
    coerced = dict(args)
    for p in sig.parameters.values():
        if p.name in ('self', 'ctx'):
            continue
        if p.name not in coerced:
            continue
        annotation = hints.get(p.name, p.annotation)
        ok, value = _coerce_value(annotation, coerced[p.name])
        if ok:
            coerced[p.name] = value
    return coerced


def _reflect_params(cls: type) -> list[OperationParam]:
    """纯反射 ``cls.__init__`` 参数 schema(不实例化),剔除 self/ctx 与 *args/**kwargs。"""
    try:
        sig = inspect.signature(cls.__init__)
    except (TypeError, ValueError):
        return []
    hints = _resolve_annotations(cls)
    params: list[OperationParam] = []
    for p in sig.parameters.values():
        if p.name in ('self', 'ctx'):
            continue
        if p.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue  # 跳过 *args / **kwargs
        annotation = hints.get(p.name, p.annotation)
        required = p.default is inspect.Parameter.empty
        params.append(OperationParam(
            name=p.name,
            annotation=_annotation_display(annotation),
            required=required,
            default=None if required else repr(p.default),
            json_serializable=_annotation_json_serializable(annotation),
            coercible=_annotation_coercible(annotation),
        ))
    return params


def scan_operations(ctx: 'SrContext', refresh: bool = False) -> OperationListResult:
    """扫描 operation 承载包,返回可运行 operation 的反射信息。

    三重过滤(``__module__`` 守卫 + 显式抽象基类集 + ``*Base`` 兜底 + 排除 Application 子类);
    纯反射 ``__init__`` 参数(不实例化);单模块 import 失败容错(记 failures 不中断)。
    结果缓存,``refresh=True`` 强制重扫。

    Args:
        ctx: SrContext(扫描纯反射,占位;保持与其它 backend 接口一致)。
        refresh: 是否强制重新扫描(忽略缓存)。

    Returns:
        扫描结果(operations + failures)。
    """
    global _CACHE
    if _CACHE is not None and not refresh:
        return _CACHE

    operations: list[OperationInfo] = []
    failures: list[str] = []
    seen: set[str] = set()

    for pkg in _SCAN_ROOTS:
        for module in _iter_py_modules(pkg):
            try:
                mod = importlib.import_module(module)
            except Exception as e:  # noqa: BLE001 单模块失败不中断
                failures.append(f'{module}: {e}')
                continue
            for _name, attr in vars(mod).items():
                if not _is_runnable_op(module, attr):
                    continue
                cls: type = attr  # type: ignore[assignment]
                op_id = f'{module}.{cls.__name__}'
                if op_id in seen:
                    continue
                seen.add(op_id)
                operations.append(OperationInfo(
                    op_id=op_id,
                    class_name=cls.__name__,
                    module=module,
                    params=_reflect_params(cls),
                ))

    operations.sort(key=lambda o: o.op_id)
    result = OperationListResult(operations=operations, failures=failures)
    _CACHE = result
    return result


def compact_operation_list(result: OperationListResult, query: str = '') -> dict:
    """把扫描结果转成紧凑列表负载(定位符列表,不带参数 schema)。

    MCP ``list_operations`` 与 HTTP ``GET /game/operations`` 共用此函数,单源保证
    两适配器契约一致。紧凑化的原因:MCP 消费者是 LLM(上下文有限),全量参数
    schema(约 170 op / 80KB)必然截断,仅定位符列表约数 KB 可完整送达;参数详情
    由 ``describe_operation`` 按需补。

    列表元素是「可直接传给 ``describe_operation`` / ``run_operation`` 的定位符」:
    类名无同名冲突时返回类名短名,有冲突的类名返回完整 op_id——元素含不含点
    自可辨,两种形态都被下游接受,调用方无需区分。

    Args:
        result: ``scan_operations`` 的扫描结果。
        query: 子串过滤(大小写不敏感,首尾空白忽略),按完整 op_id 匹配——类名
            是其后缀,模块路径中的词也可作过滤关键字;空 = 全量。

    Returns:
        ``{total, count, operations[], failures[], hint}``:``total`` = 全量数,
        ``count`` = 过滤后返回数,``operations[]`` = 定位符列表(原 op_id 序),
        ``failures[]`` = 单模块 import 失败记录。
    """
    needle = query.strip().lower()
    name_counts = Counter(o.class_name for o in result.operations)
    op_ids = []
    for o in result.operations:
        if needle and needle not in o.op_id.lower():
            continue
        op_ids.append(o.class_name if name_counts[o.class_name] == 1 else o.op_id)
    return {
        'total': len(result.operations),
        'count': len(op_ids),
        'operations': op_ids,
        'failures': list(result.failures),
        'hint': '元素可直接传给 describe_operation / run_operation;无同名类时为类名短名,同名冲突时为完整 op_id',
    }


def resolve_op_class(op_id: str) -> type:
    """按 ``<dotted module path>.<ClassName>`` 解析出 operation 类。

    拆分(最后一个 ``.``)→ ``import_module`` + ``getattr`` → ``__module__`` 守卫
    (防 re-export)→ ``issubclass(cls, Operation)``。

    Args:
        op_id: 定位标识,如 ``sr_od.operations.move.move_directly.MoveDirectly``。

    Returns:
        解析出的 Operation 子类。

    Raises:
        ValueError: op_id 格式非法 / 模块无该类 / ``__module__`` 不匹配(re-export) /
            非 Operation 子类。
    """
    from one_dragon.base.operation.operation import Operation

    idx = op_id.rfind('.')
    if idx < 0:
        raise ValueError(f'op_id 格式非法(应含 module.ClassName): {op_id}')
    module_name = op_id[:idx]
    class_name = op_id[idx + 1:]

    try:
        mod = importlib.import_module(module_name)
    except Exception as e:  # noqa: BLE001
        raise ValueError(f'无法导入模块 {module_name}: {e}') from e

    cls = getattr(mod, class_name, None)
    if cls is None:
        raise ValueError(f'模块 {module_name} 无属性 {class_name}')
    if not inspect.isclass(cls):
        raise ValueError(f'{op_id} 不是类')
    if getattr(cls, '__module__', None) != module_name:
        raise ValueError(
            f'{op_id} 不指向定义模块(定义于 {getattr(cls, "__module__", "?")}),疑似 re-export'
        )
    if not issubclass(cls, Operation):
        raise ValueError(f'{op_id} 不是 Operation 子类')
    return cls


def match_short_name(name: str) -> list[OperationInfo] | None:
    """类名短名匹配:返回类名精确命中的扫描条目(0/1/N 个)。

    仅当 ``name`` 不含 ``.`` 时生效(短名形态);含 ``.`` 返回 None,调用方走
    完整 op_id 实时解析路径(``resolve_op_class``)。完整 op_id 不经扫描缓存是
    刻意的:缓存只在进程内、无刷新入口,新写的 op 类用完整 op_id 仍可实时命中,
    短名(依赖缓存)不改变该语义,只做纯增量。

    Args:
        name: 类名短名(大小写敏感,精确匹配)。

    Returns:
        命中的扫描条目列表;短名形态无命中为空列表;非短名形态(含 ``.``)为 None。
    """
    if '.' in name:
        return None
    result = scan_operations(None)
    return [o for o in result.operations if o.class_name == name]


def _short_name_not_found_error(name: str) -> ValueError:
    """短名未找到的报错(附 difflib 相似类名建议,降低传错名的试错轮次)。"""
    candidates = sorted({o.class_name for o in scan_operations(None).operations})
    near = difflib.get_close_matches(name, candidates, n=3, cutoff=0.4)
    hint = f',最接近的类名: {", ".join(near)}' if near else ''
    return ValueError(f'未找到类名 {name} 对应的 operation{hint};完整清单用 list_operations 查')


def resolve_unique_op(identifier: str) -> type:
    """run 入口的唯一解析:完整 op_id 或类名短名,短名多命中拒绝。

    Args:
        identifier: 完整 op_id(``<module>.<ClassName>``,实时解析)或类名短名
            (扫描缓存精确匹配)。

    Returns:
        唯一命中的 operation 类。

    Raises:
        ValueError: 短名多命中(歧义,报错列候选 op_id)/ 短名未找到(附相似类名) /
            op_id 形态解析失败(同 ``resolve_op_class``)。
    """
    shorts = match_short_name(identifier)
    if shorts is None:
        return resolve_op_class(identifier)
    if not shorts:
        raise _short_name_not_found_error(identifier)
    if len(shorts) > 1:
        ids = sorted(i.op_id for i in shorts)
        raise ValueError(
            f'类名 {identifier} 命中 {len(ids)} 个 operation,为避免误运行请用完整 op_id 指定: '
            + '; '.join(ids))
    return resolve_op_class(shorts[0].op_id)


def validate_args(cls: type, args: dict) -> str | None:
    """校验 ``cls(ctx, **args)`` 的参数:必填齐全 + 无复杂数据类参数 + 值可 JSON 序列化。

    Args:
        cls: 已解析的 operation 类。
        args: 调用方传入的参数字典(不含 ctx)。

    Returns:
        错误描述(校验失败)或 None(通过)。
    """
    try:
        sig = inspect.signature(cls.__init__)
    except (TypeError, ValueError) as e:
        return f'无法反射 __init__ 签名: {e}'

    hints = _resolve_annotations(cls)
    for p in sig.parameters.values():
        if p.name in ('self', 'ctx'):
            continue
        if p.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        annotation = hints.get(p.name, p.annotation)
        required = p.default is inspect.Parameter.empty
        if required and p.name not in args:
            return f'缺少必填参数: {p.name}'
        if p.name not in args:
            continue
        value = args[p.name]
        if not _annotation_json_serializable(annotation) and not _annotation_coercible(annotation):
            return f'参数 {p.name} 为不支持的数据类型({_annotation_display(annotation)}),请走 application'
        if _annotation_coercible(annotation):
            # 干跑规整判可行性（结果丢弃；实例化前 coerce_params 用同一函数真跑，判定不漂移）
            # 规整成功放行；失败且值也非注解接受形态（仅 Optional 的 None）→ 拒，错误信息带期望 JSON 形态
            # from_dict 自抛的错（缺必填字段、没带 __type__ 选分支）在此接成报错文案，不让它变成一次失败的运行
            try:
                ok, _ = _coerce_value(annotation, value)
            except (TypeError, ValueError) as e:
                return f'参数 {p.name} 的值规整失败: {e}'
            if not ok and not (value is None and _annotation_allows_none(annotation)):
                return (f'参数 {p.name} 的值与注解不符'
                        f'(期望 {_coercible_expectation(annotation)},得到 {type(value).__name__})')
            continue
        if not _value_matches_annotation(value, annotation):
            return (f'参数 {p.name} 的值类型与注解不符'
                    f'(期望 {_annotation_display(annotation)},得到 {type(value).__name__})')

    # 校验提供的值本身可 JSON 序列化(防御:调用方传入非 JSON 原生对象)
    for name, value in args.items():
        try:
            json.dumps(value)
        except (TypeError, ValueError):
            return f'参数 {name} 的值不可 JSON 序列化'

    return None


def _own_docstring(cls: type) -> str | None:
    """取本类自己写的 docstring(不含继承),无则 None;``cleandoc`` 清惯例缩进。"""
    raw = cls.__dict__.get('__doc__')
    if not raw:
        return None
    return inspect.cleandoc(raw)


def _describe_single(cls: type) -> dict:
    """单个 operation 类的参数 schema 反射描述(describe_operation 的单条主体)。"""
    params = _reflect_params(cls)
    # 所有必填参数 json_serializable 或 coercible(可从 dict 反序列化) → debuggable=True
    debuggable = all(
        p.json_serializable or p.coercible for p in params if p.required
    )
    return {
        'op_id': f'{cls.__module__}.{cls.__name__}',
        'class_name': cls.__name__,
        'module': cls.__module__,
        # op 的 docstring 整段透传给远程使用者（看不到源码，这里是 op 语义唯一来源）
        # 必须取 cls.__dict__ 而非 cls.__doc__：后者沿 MRO 继承，会把基类描述错安到未写 docstring 的 op 头上
        'docstring': _own_docstring(cls),
        'params': [
            {
                'name': p.name,
                'annotation': p.annotation,
                'required': p.required,
                'default': p.default,
                'json_serializable': p.json_serializable,
                'coercible': p.coercible,
            }
            for p in params
        ],
        'debuggable': debuggable,
    }


def describe_operation(ctx: 'SrContext', op_id: str) -> dict:
    """描述 operation 的反射参数 schema(纯反射,不实例化)。

    ``op_id`` 支持两种形态:完整 ``<module>.<ClassName>``(实时解析,契约不变)或
    类名短名(扫描缓存精确匹配)。短名命中多个同名类时返回 ``ambiguous`` 形态
    全部候选;命中唯一时返回单条描述(与旧契约同形,靠 ``ambiguous`` 键区分)。

    Args:
        ctx: SrContext(占位)。
        op_id: 完整 op_id 或类名短名。

    Returns:
        单命中: ``{op_id, class_name, module, docstring, params[], debuggable}``;
        ``docstring`` = 本类 docstring(未写为 None,不继承基类);``params[]``
        元素含 name/annotation/required/default/json_serializable/coercible。
        多命中: ``{ambiguous: True, count, matches[](每条同单命中结构), hint}``。

    Raises:
        ValueError: 短名未找到(附相似类名建议)/ op_id 形态解析失败。
    """
    shorts = match_short_name(op_id)
    if shorts is None:
        return _describe_single(resolve_op_class(op_id))
    if not shorts:
        raise _short_name_not_found_error(op_id)
    if len(shorts) > 1:
        return {
            'ambiguous': True,
            'count': len(shorts),
            'matches': [_describe_single(resolve_op_class(i.op_id)) for i in shorts],
            'hint': '命中多个同名类,用完整 op_id 精确指定',
        }
    return _describe_single(resolve_op_class(shorts[0].op_id))
