"""货币战争配置。
策略层字段(faction/character/event 优先级等)= meta 层,版本依赖:游戏更新会改阵营/角色/事件,
最新数据以米游社百科或游戏内图鉴为准,默认值需随版本维护。
bot 运行时以实机观察为真值(角色身份与商店读画面,羁绊激活数按上阵单位算出、不读画面),本配置只做偏好/tiebreaker。
"""
from __future__ import annotations

from one_dragon.base.config.yaml_config import YamlConfig

# —— meta 默认值(手编,版本更新后需以米游社百科/游戏图鉴校准)——
# DEFAULT_* 不随羁绊注册表换版联动:引用已消失羁绊/角色的条目运行时永不命中,
# 但偏好仅作 tiebreaker(真值 = 实机 OCR),失配条目落空不炸。

# 成型快+稳的战力型阵营靠前(研究粗排:贝洛伯格/仙舟/盛会之星 > 巡海游侠/群攻 > 追击/狼狩)
DEFAULT_FACTION_PRIORITY: list[str] = [
    "贝洛伯格", "仙舟", "盛会之星", "昼之半神", "巡海游侠", "群攻", "追击", "狼狩",
]

# 万用核心角色(出现就抓,不限流派);费用以 cw_chars.CHARACTERS 为准
DEFAULT_CHARACTER_PRIORITY: list[str] = [
    # 5 费拼图(后期找)
    "昔涟", "云璃", "流萤",  # 流萤=5费(星核猎手/击破主 C)
    # 3-4 费核心辅助/主 C
    "星期日", "知更鸟", "白厄", "姬子·启行",  # 姬子·启行=3费
    # 1-2 费前期基石(易升 3 星、成型快)
    "阿格莱雅", "藿藿", "桑博", "艾丝妲", "风堇", "卡芙卡",  # 藿藿=1费 / 卡芙卡=2费 / 风堇=2费
]

# 枚举合法值(构造时校验,typo/大小写错静默落入默认)——现无枚举字段。

# boss 克制打分在 kernel/cw_affinity_table(BOSS_AFFINITY/STRONG_ENEMY_AFFINITY),不进配置。

# 游戏客观数据(如「净化身心克 DoT/减益」)不进配置,在 pick_common.AFFIX_COUNTERS_FACTIONS;
# 字段语义见 skills/sr-od-dev-currency-war/references/config.md。


class CurrencyWarConfig(YamlConfig):
    """货币战争配置(入口流程 + 策略偏好)。

    策略字段都是 meta 层(版本依赖),默认值见模块顶部常量;用户可在 GUI 改,
    或版本更新后以米游社百科/游戏图鉴校准。bot 决策以实机 OCR 为主、本配置为偏好。
    """

    def __init__(self, instance_idx: int | None = None):
        YamlConfig.__init__(self, 'currency_war', instance_idx=instance_idx)
        # —— 入口/匹配(预留)——
        # —— 策略偏好(meta,版本依赖)——
        self.faction_priority: list[str] = self.get('faction_priority', DEFAULT_FACTION_PRIORITY)
        self.character_priority: list[str] = self.get('character_priority', DEFAULT_CHARACTER_PRIORITY)
        # 用户转向轴(四类实体×三档):forbid 硬过滤、build_around 必含、priority 软加分;
        # 默认空 = 纯自适应。
        self.character_forbid: list[str] = self.get('character_forbid', [])
        self.character_build_around: list[str] = self.get('character_build_around', [])
        self.faction_forbid: list[str] = self.get('faction_forbid', [])
        # faction_build_around:必含阵营,多个 = 全部必含(all() 语义),与角色轴 any() 不同。
        self.faction_build_around: list[str] = self.get('faction_build_around', [])
        # 投资策略/环境轴(两屏选卡策略器消费:strategy_priority 软加分/strategy_forbid 集合排除)。
        self.strategy_priority: list[str] = self.get('strategy_priority', [])
        self.strategy_forbid: list[str] = self.get('strategy_forbid', [])
        self.env_priority: list[str] = self.get('env_priority', [])
        self.env_forbid: list[str] = self.get('env_forbid', [])
        # —— 开发/实验字段(不进 GUI,仅 yml 调试)——
        # strategy_seed 只种子化策略内部随机(None=真随机,固定 int=复现调试);游戏侧行局演化服务端决定,种子不到。
        # strategy_id 合法值仅 'mandate_v1'(构造期校验)。
        strategy_id: str = self.get('strategy_id', 'mandate_v1')
        if strategy_id != 'mandate_v1':
            raise ValueError(
                f"currency_war.yml strategy_id='{strategy_id}' 非法:"
                "decision_v2 栈已随统一迁移批 ② 删除,合法值=mandate_v1(存量 yml 请改)"
                "(新核 cw4);请把实例配置里的 strategy_id 改为合法值")
        self.strategy_id: str = strategy_id
        # ev_arm 实验开关:full=全开;skeleton_only=旁路 EV 动作发出面。开发/实验字段(不进 GUI,仅 yml 调试)。
        ev_arm: str = self.get('ev_arm', 'full')
        if ev_arm not in ('skeleton_only', 'full'):
            raise ValueError(
                f"currency_war.yml ev_arm='{ev_arm}' 非法:"
                "合法值=skeleton_only/full(仅 mandate_v1 消费)")
        self.ev_arm: str = ev_arm
        self.strategy_seed: int | None = self.get('strategy_seed', None)
        # 可控轮数:跑完 N 轮触发停点;debug=停备战屏留局采样,非 debug=交接弃局回大厅。
        # None=跑到对局结束。
        _mr = self.get('max_rounds', None)
        self.max_rounds: int | None = int(_mr) if _mr not in (None, '', 0) else None
        # 起局前置码哈希闸:工作树≠HEAD 拒绝起局,默认开(宁拦勿放);
        # 闸本体见 kernel/cw_code_hash_gate。
        self.code_hash_gate: bool = self.get('code_hash_gate', True)
        # journal 无开关常开,状态流水由装配段无条件武装 install_state_telemetry。

    def save(self) -> None:
        """持久化策略字段。"""
        self.data = {
            'faction_priority': self.faction_priority,
            'character_priority': self.character_priority,
            'character_forbid': self.character_forbid,
            'character_build_around': self.character_build_around,
            'faction_forbid': self.faction_forbid,
            'faction_build_around': self.faction_build_around,
            'strategy_priority': self.strategy_priority,
            'strategy_forbid': self.strategy_forbid,
            'env_priority': self.env_priority,
            'env_forbid': self.env_forbid,
            'strategy_id': self.strategy_id,
            'strategy_seed': self.strategy_seed,
            'ev_arm': self.ev_arm,
            # 必须持久化(含 None=显式清空),否则 GUI 保存会静默抹掉手写 yml 值。
            'max_rounds': self.max_rounds,
            # 必须持久化:缺了则 GUI 保存静默抹掉 yml 手写的关闭值,闸被悄悄重开。
            'code_hash_gate': self.code_hash_gate,
        }
        YamlConfig.save(self)
