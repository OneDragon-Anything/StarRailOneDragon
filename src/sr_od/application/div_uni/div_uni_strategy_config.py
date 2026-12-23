"""差分宇宙的策略配置:自动化按用户的取舍选东西(事件选项、祝福、奇物、
方程的优先顺序,进什么商店、买不买名单外的,按什么楼层类型挑下一站)。

一份配置一个文件、文件名就是配置名(可用中文),目录 ``config/div_uni/strategy/``。
出厂预设是 ``<名字>.sample.yml``,只读、随软件更新;用户复制一份出来(去掉
``.sample``)再改,改动不会被软件更新冲掉。配置本体是全局的(不跟账号),
「当前用哪一份」按账号记在 :class:`sr_od.application.div_uni.div_uni_config.DivUniConfig`;
操作单元经上下文的 ``ctx.div_uni_strategy_config`` 拿当前生效的那份,用
``to_strategy()`` 转成纯数据交给 ``div_uni_strategy.py`` 的策略函数。
黑名单(curio_blacklist)里的奇物:选奇物页不选、商店不买、铸造站不装配;
后两样等对应功能接入,名单先存起来。
"""
from pathlib import Path

from one_dragon.base.config.yaml_config import YamlConfig
from one_dragon.base.config.yaml_operator import YamlOperator
from one_dragon.utils import os_utils
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.obs.recognizers.div_uni_station_card_read import (
    REGION_TYPES,
)
from sr_od.application.div_uni.operations.run.div_uni_strategy import (
    DivUniStrategy,
    EventOptionEntry,
    similar_both_way,
)

#: 商店种类优先级里允许出现的取值
ALLOWED_SHOP_TYPES: list[str] = ['祝福商店', '奇物商店', '方程商店']

#: 楼层类型优先级的默认顺序:战斗、精英打完门就醒;事件站机器人做得完,排在
#: 它们后面;财富、商店、空白、休整一进门门就醒,排在其后;奖励、铸造要把站里
#: 的事做完门才醒,更后;储蓄间没进去过、异常有难打的战斗,再后;冒险的挑战
#: 机器人做不好还干等倒计时,最后
DEFAULT_LEVEL_TYPE_PRIORITY: list[str] = [
    '战斗', '精英', '事件', '财富', '商店', '空白', '休整',
    '奖励', '铸造', '储蓄间', '异常', '冒险',
]

#: 配置名里不能出现的字符:Windows 文件名非法字符加路径分隔符
_FORBIDDEN_NAME_CHARS: str = '\\/:*?"<>|'


def _check_module_name(name: str) -> None:
    """配置名(= 文件名)的三种校验,不对抛 ValueError:去首尾空白后不能是空的、
    不能含文件名非法字符、不能以 .sample 结尾(会被框架当成出厂预设)。"""
    if not name.strip():
        raise ValueError('名字不能是空的')
    for char in _FORBIDDEN_NAME_CHARS:
        if char in name:
            raise ValueError(
                f'名字里不能有 {_FORBIDDEN_NAME_CHARS} 这些字符（它是文件名）')
    if name.endswith('.sample'):
        raise ValueError('名字不能以 .sample 结尾')


def validate_div_uni_strategy_data(data: dict) -> None:
    """校验策略配置的十个字段(键缺省按默认值口径),不对抛 ValueError。

    :param data: 十个字段的键值(允许缺键,按字段默认值校验)
    """
    _check_event_option_priority(data.get(
        'event_option_priority', {'prefer': [], 'avoid': []}))
    _check_shop_type_priority(data.get('shop_type_priority', ['祝福商店']))
    _check_level_type_priority(data.get(
        'level_type_priority', DEFAULT_LEVEL_TYPE_PRIORITY))
    _check_name_list('curio_blacklist', data.get('curio_blacklist', []))
    _check_name_list('bless_priority', data.get('bless_priority', []))
    _check_name_list('curio_priority', data.get('curio_priority', []))
    _check_name_list('equation_priority', data.get('equation_priority', []))
    _check_buy_switch('bless_buy_priority_only', data.get('bless_buy_priority_only', True))
    _check_buy_switch('curio_buy_priority_only', data.get('curio_buy_priority_only', True))
    _check_buy_switch('equation_buy_priority_only', data.get('equation_buy_priority_only', True))

    blacklist_set = set(data.get('curio_blacklist', []))
    overlap = [name for name in data.get('curio_priority', []) if name in blacklist_set]
    if overlap:
        raise ValueError(
            f'curio_blacklist 与 curio_priority 不能是同一个奇物:{"、".join(overlap)}')


def _check_event_option_priority(priority: object) -> None:
    """事件选项优先级的四种校验(结构、条目、重复、同事件相近标题跨档位)。"""
    if (not isinstance(priority, dict)
            or set(priority.keys()) != {'prefer', 'avoid'}):
        raise ValueError(
            f'event_option_priority 必须正好有 prefer、avoid 两个键,实际:{priority!r}')

    seen: dict[str, dict[tuple[str, str], int]] = {'prefer': {}, 'avoid': {}}
    for tier in ('prefer', 'avoid'):
        entries = priority[tier]
        if not isinstance(entries, list):
            raise ValueError(f'event_option_priority.{tier} 必须是名单,实际:{entries!r}')
        for idx, entry in enumerate(entries, start=1):
            if (not isinstance(entry, dict)
                    or set(entry.keys()) != {'event', 'option'}):
                raise ValueError(
                    f'event_option_priority.{tier} 第 {idx} 条 '
                    f'{entry!r} 必须正好带 event、option 两个键')
            event, option = entry['event'], entry['option']
            if (not isinstance(event, str) or not isinstance(option, str)
                    or not event.strip() or not option.strip()):
                raise ValueError(
                    f'event_option_priority.{tier} 第 {idx} 条 '
                    f'event={event!r} option={option!r} 不能是空串')
            key = (event, option)
            if key in seen[tier]:
                raise ValueError(
                    f'event_option_priority.{tier} 第 {idx} 条 '
                    f'(事件「{event}」选项「{option}」)在名单里重复,'
                    f'第 {seen[tier][key]} 条已是它')
            seen[tier][key] = idx

    for prefer_event, prefer_option in seen['prefer']:
        if (prefer_event, prefer_option) in seen['avoid']:
            raise ValueError(
                f'事件「{prefer_event}」选项「{prefer_option}」'
                f'同时出现在 prefer 和 avoid 里')

    # 同一事件里两条标题行两个方向都相近却分在两个档位:运行时分不出先后
    for (prefer_event, prefer_option), prefer_idx in seen['prefer'].items():
        for (avoid_event, avoid_option), avoid_idx in seen['avoid'].items():
            if prefer_event != avoid_event:
                continue
            if similar_both_way(prefer_option, avoid_option, 0.8):
                raise ValueError(
                    f'事件「{prefer_event}」prefer 第 {prefer_idx} 条「{prefer_option}」'
                    f'和 avoid 第 {avoid_idx} 条「{avoid_option}」标题行相近'
                    f'(两个方向都 ≥ 0.8)但档位不同,运行时分不出先后')


def _check_shop_type_priority(shop_types: object) -> None:
    """商店种类只能出现允许的三种、不重复;空名单合法(完全不买)。"""
    if not isinstance(shop_types, list):
        raise ValueError(f'shop_type_priority 必须是名单,实际:{shop_types!r}')
    seen: set[str] = set()
    for idx, shop_type in enumerate(shop_types, start=1):
        if shop_type not in ALLOWED_SHOP_TYPES:
            raise ValueError(
                f'shop_type_priority 第 {idx} 条 {shop_type!r} '
                f'只能是 {"、".join(ALLOWED_SHOP_TYPES)}')
        if shop_type in seen:
            raise ValueError(f'shop_type_priority 第 {idx} 条「{shop_type}」重复')
        seen.add(shop_type)


def _check_level_type_priority(region_types: object) -> None:
    """楼层类型只能是站点卡卡面右下角的类型名(读卡面那份名单)、不重复;
    空名单合法(不按类型挑卡)。首领是固定站、不从站点卡里抽,写进名单
    不起作用,但允许写。"""
    if not isinstance(region_types, list):
        raise ValueError(f'level_type_priority 必须是名单,实际:{region_types!r}')
    seen: set[str] = set()
    for idx, region_type in enumerate(region_types, start=1):
        if region_type not in REGION_TYPES:
            raise ValueError(
                f'level_type_priority 第 {idx} 条 {region_type!r} '
                f'只能是 {"、".join(REGION_TYPES)}')
        if region_type in seen:
            raise ValueError(f'level_type_priority 第 {idx} 条「{region_type}」重复')
        seen.add(region_type)


def _check_name_list(prop: str, names: object) -> None:
    """名单字段的基本校验:是名单、条目不重复。"""
    if not isinstance(names, list):
        raise ValueError(f'{prop} 必须是名单,实际:{names!r}')
    seen: set[str] = set()
    for idx, name in enumerate(names, start=1):
        if not isinstance(name, str):
            raise ValueError(f'{prop} 第 {idx} 条 {name!r} 必须是文字')
        if name in seen:
            raise ValueError(f'{prop} 第 {idx} 条「{name}」重复')
        seen.add(name)


def _check_buy_switch(prop: str, value: object) -> None:
    """「只购买优先级」开关必须是真或假。"""
    if not isinstance(value, bool):
        raise ValueError(f'{prop} 必须是 true 或 false,实际:{value!r}')


class DivUniStrategyConfig(YamlConfig):
    """差分宇宙的策略配置。构造时传配置名(即文件名);加载即校验,
    名单结构、商店种类、开关取值不对就抛 ``ValueError``,不悄悄跳过。
    名字在游戏数据表里对不上的条目不在加载时报错(数据表更新后老配置
    要还能打开),对不上的那条只是不生效。
    楼层类型优先级(level_type_priority):「选择下一站」按它挑站点卡,
    名单写站点卡卡面右下角的类型名、越靠前越优先;类型在名单里排得最靠前
    的卡优先,同类型取左起第一张,抽到的卡都不在名单里(或名单是空的)选
    左起第 1 张;配置里没写这个键时按出厂顺序(DEFAULT_LEVEL_TYPE_PRIORITY)。"""

    def __init__(self, module_name: str, is_mock: bool = False):
        YamlConfig.__init__(
            self,
            module_name,
            sub_dir=['div_uni', 'strategy'],
            is_mock=is_mock, sample=True, copy_from_sample=False,
        )

        self.old_module_name: str = self.module_name
        self.old_file_path: str | None = self.file_path

        if not isinstance(self.data, dict):
            raise ValueError(
                f'策略配置文件 {self.file_path} 的最外层必须是表(键值),'
                f'实际是 {type(self.data).__name__}')

        validate_div_uni_strategy_data(self.data)

    def copy_new(self) -> None:
        """复制成一份新配置:取目录里没用过的名字(原名-副本、原名-副本2……),
        立刻存盘,文件落在本盘上;复制出来的不再是出厂预设。"""
        self.module_name = self._next_copy_name(self.module_name)
        self.old_module_name = self.module_name
        self.remove_sample()
        self.old_file_path = self.file_path
        self.save()

    @staticmethod
    def _next_copy_name(source_name: str) -> str:
        """取一个目录里没被占用的复制名:原名-副本、原名-副本2、原名-副本3……"""
        dir_path = Path(os_utils.get_path_under_work_dir('config', 'div_uni', 'strategy'))
        base = f'{source_name}-副本'
        candidate = base
        idx = 2
        while ((dir_path / f'{candidate}.yml').exists()
                or (dir_path / f'{candidate}.sample.yml').exists()):
            candidate = f'{base}{idx}'
            idx += 1
        return candidate

    def remove_sample(self) -> None:
        """设置为不是 sample。"""
        self._sample = False
        self.file_path = self._get_yaml_file_path()

    def delete(self) -> None:
        """删除配置文件;出厂预设随软件更新、全用户共享,不能删。"""
        if self.is_sample:
            raise ValueError('出厂预设不能删,要改先复制一份')
        YamlOperator.delete(self)

    def update_module_name(self, value: str) -> None:
        """更新配置名称(= 改文件名:删旧文件、写新文件);名字为空、含文件名
        非法字符、以 .sample 结尾或目标名字已有配置时,报 ValueError,名字
        保持原样。"""
        _check_module_name(value)
        old_module_name = self.module_name
        self.module_name = value
        self._sample = False

        try:
            self.save()
        except ValueError:
            self.module_name = old_module_name
            raise

    def save(self) -> None:
        if self.old_module_name != self.module_name:
            new_file_path = self._get_yaml_file_path()
            # 改成已有配置的名字会把那份配置整份盖掉,先挡住
            if (new_file_path is not None and new_file_path != self.file_path
                    and Path(new_file_path).exists()):
                raise ValueError(
                    f'已经有一份叫「{self.module_name}」的配置,换个名字')
            # 旧路径是样本文件时不能删:样本随软件更新、全用户共享
            if (self.old_file_path is not None
                    and Path(self.old_file_path).exists()
                    and not self.old_file_path.endswith('.sample.yml')):
                Path(self.old_file_path).unlink()
            self.file_path = new_file_path

        self.old_module_name = self.module_name
        self.old_file_path = self.file_path
        YamlConfig.save(self)

    @property
    def event_option_priority(self) -> dict:
        """事件选项优先级:prefer、avoid 两个名单,每条 {event, option}。
        名单的先后就是优先次序;同一个事件有多条时按想要的先后排在同一个名单里。"""
        return self.get('event_option_priority', {'prefer': [], 'avoid': []})

    @event_option_priority.setter
    def event_option_priority(self, new_value: dict):
        self.update('event_option_priority', new_value)

    @property
    def shop_type_priority(self) -> list[str]:
        """商店种类优先级:进名单里有的商店;空名单 = 完全不买。"""
        return self.get('shop_type_priority', ['祝福商店'])

    @shop_type_priority.setter
    def shop_type_priority(self, new_value: list[str]):
        self.update('shop_type_priority', new_value)

    @property
    def level_type_priority(self) -> list[str]:
        """楼层类型优先级(站点卡卡面右下角的类型名):「选择下一站」按它
        挑卡,越靠前越优先;空名单 = 不按类型挑、选左起第 1 张。首领是
        固定站、不从站点卡里抽,写进名单不起作用。"""
        return self.get('level_type_priority', list(DEFAULT_LEVEL_TYPE_PRIORITY))

    @level_type_priority.setter
    def level_type_priority(self, new_value: list[str]):
        self.update('level_type_priority', new_value)

    @property
    def bless_priority(self) -> list[str]:
        """祝福优先级(祝福全名,和数据表 name 一致);名单里的排前面。"""
        return self.get('bless_priority', [])

    @bless_priority.setter
    def bless_priority(self, new_value: list[str]):
        self.update('bless_priority', new_value)

    @property
    def curio_priority(self) -> list[str]:
        """奇物优先级(奇物全名,和数据表 name 一致);名单里的排前面。"""
        return self.get('curio_priority', [])

    @curio_priority.setter
    def curio_priority(self, new_value: list[str]):
        self.update('curio_priority', new_value)

    @property
    def curio_blacklist(self) -> list[str]:
        """奇物黑名单(奇物全名):选奇物页不选、商店不买、铸造站不装配。"""
        return self.get('curio_blacklist', [])

    @curio_blacklist.setter
    def curio_blacklist(self, new_value: list[str]):
        self.update('curio_blacklist', new_value)

    @property
    def equation_priority(self) -> list[str]:
        """方程优先级(方程全名,和数据表 name 一致);名单里的排前面。"""
        return self.get('equation_priority', [])

    @equation_priority.setter
    def equation_priority(self, new_value: list[str]):
        self.update('equation_priority', new_value)

    @property
    def bless_buy_priority_only(self) -> bool:
        """祝福只购买优先级名单里的内容。"""
        return self.get('bless_buy_priority_only', True)

    @bless_buy_priority_only.setter
    def bless_buy_priority_only(self, new_value: bool):
        self.update('bless_buy_priority_only', new_value)

    @property
    def curio_buy_priority_only(self) -> bool:
        """奇物只购买优先级名单里的内容。"""
        return self.get('curio_buy_priority_only', True)

    @curio_buy_priority_only.setter
    def curio_buy_priority_only(self, new_value: bool):
        self.update('curio_buy_priority_only', new_value)

    @property
    def equation_buy_priority_only(self) -> bool:
        """方程只购买优先级名单里的内容。"""
        return self.get('equation_buy_priority_only', True)

    @equation_buy_priority_only.setter
    def equation_buy_priority_only(self, new_value: bool):
        self.update('equation_buy_priority_only', new_value)

    def to_strategy(self) -> DivUniStrategy:
        """转成策略函数用的纯数据。"""
        priority = self.event_option_priority
        return DivUniStrategy(
            event_option_priority={
                'prefer': [EventOptionEntry('prefer', entry['event'], entry['option'])
                           for entry in priority.get('prefer', [])],
                'avoid': [EventOptionEntry('avoid', entry['event'], entry['option'])
                          for entry in priority.get('avoid', [])],
            },
            shop_type_priority=list(self.shop_type_priority),
            level_type_priority=list(self.level_type_priority),
            bless_priority=list(self.bless_priority),
            curio_priority=list(self.curio_priority),
            curio_blacklist=list(self.curio_blacklist),
            equation_priority=list(self.equation_priority),
            bless_buy_priority_only=self.bless_buy_priority_only,
            curio_buy_priority_only=self.curio_buy_priority_only,
            equation_buy_priority_only=self.equation_buy_priority_only,
        )


def get_all_div_uni_strategy_configs(with_sample: bool = True) -> list[DivUniStrategyConfig]:
    """列出目录里全部策略配置(出厂预设和用户自己的都在)。

    同一个名字预设(.sample.yml)和用户文件(.yml)都在时,列用户那份。
    读取报错的单份跳过并记日志,不影响其余。
    """
    config_list: list[DivUniStrategyConfig] = []
    dir_path = os_utils.get_path_under_work_dir('config', 'div_uni', 'strategy')
    config_name_list = [p.name for p in Path(dir_path).iterdir()]
    user_names = {name[:-4] for name in config_name_list
                  if name.endswith('.yml') and not name.endswith('.sample.yml')}
    existed_module_set: set[str] = set()
    for config_name in config_name_list:
        if config_name.endswith('.sample.yml'):
            if not with_sample:
                continue
            module_name = config_name[:-11]
        elif config_name.endswith('.yml'):
            module_name = config_name[:-4]
        else:
            continue
        if not module_name or module_name in existed_module_set:
            continue
        if config_name.endswith('.sample.yml') and module_name in user_names:
            continue  # 同名的用户文件已在(或将在)清单里,列用户那份
        existed_module_set.add(module_name)
        try:
            config = DivUniStrategyConfig(module_name)
            config_list.append(config)
        except Exception as exc:
            log.error('配置文件读取错误 跳过 %s: %s', config_name, exc)
    return config_list
