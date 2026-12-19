"""差分宇宙的账号级配置:记「当前用哪一份策略配置」。

策略配置本体是全局的(目录 ``config/div_uni/strategy/``,不跟账号);
不同账号练度不同、想用的流派可能不同,所以当前用哪一份按账号记在这里,
文件是 ``config/<账号>/div_uni.yml``。
"""
from one_dragon.base.config.yaml_config import YamlConfig


class DivUniConfig(YamlConfig):

    def __init__(self, instance_idx: int | None = None):
        YamlConfig.__init__(self, 'div_uni', instance_idx=instance_idx)

    @property
    def strategy(self) -> str:
        """当前用的策略配置名(即 ``config/div_uni/strategy/`` 里的文件名)。"""
        return self.get('strategy', '默认-通用')

    @strategy.setter
    def strategy(self, new_value: str) -> None:
        self.update('strategy', new_value)
