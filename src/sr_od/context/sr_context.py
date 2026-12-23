import time
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING

from one_dragon.base.operation.application.plugin_info import PluginSource
from one_dragon.base.operation.one_dragon_context import OneDragonContext
from one_dragon.utils import i18_utils, os_utils
from one_dragon.utils.log_utils import log
from sr_od.application.assignments.assignments_run_record import AssignmentsRunRecord
from sr_od.application.buy_xianzhou_parcel.buy_xianzhou_parcel_run_record import (
    BuyXianZhouParcelRunRecord,
)
from sr_od.application.daily_training.daily_training_run_record import (
    DailyTrainingRunRecord,
)
from sr_od.application.echo_of_war.echo_of_war_config import EchoOfWarConfig
from sr_od.application.echo_of_war.echo_of_war_run_record import EchoOfWarRunRecord
from sr_od.application.email.email_run_record import EmailRunRecord
from sr_od.application.memory_crystal_shard.memory_crystal_shard_run_record import (
    MemoryCrystalShardRunRecord,
)
from sr_od.application.nameless_honor.nameless_honor_run_record import (
    NamelessHonorRunRecord,
)
from sr_od.application.relic_salvage.relic_salvage_config import RelicSalvageConfig
from sr_od.application.relic_salvage.relic_salvage_run_record import (
    RelicSalvageRunRecord,
)
from sr_od.application.sim_universe.sim_uni_challenge_config import (
    SimUniChallengeConfig,
    SimUniChallengeConfigData,
)
from sr_od.application.sim_universe.sim_uni_config import SimUniConfig
from sr_od.application.sim_universe.sim_uni_route_data import SimUniRouteData
from sr_od.application.sim_universe.sim_uni_run_record import SimUniRunRecord
from sr_od.application.support_character.support_character_run_record import (
    SupportCharacterRunRecord,
)
from sr_od.application.trailblaze_power.trailblaze_power_config import (
    TrailblazePowerConfig,
)
from sr_od.application.trailblaze_power.trailblaze_power_run_record import (
    TrailblazePowerRunRecord,
)
from sr_od.application.trick_snack.trick_snack_config import TrickSnackConfig
from sr_od.application.trick_snack.trick_snack_record import TrickSnackRunRecord
from sr_od.application.world_patrol.world_patrol_config import WorldPatrolConfig
from sr_od.application.world_patrol.world_patrol_route_data import WorldPatrolRouteData
from sr_od.application.world_patrol.world_patrol_run_record import WorldPatrolRunRecord
from sr_od.context.context_pos_info import ContextPosInfo
from sr_od.context.preheat_context import SrPreheatContext
from sr_od.context.sr_pc_controller import SrPcController
from sr_od.interastral_peace_guide.guide_data import SrGuideData
from sr_od.screen_state.yolo_screen_detector import YoloScreenDetector
from sr_od.services.character.character_def import (
    TECHNIQUE_ATTACK,
    TECHNIQUE_BUFF,
    TECHNIQUE_BUFF_ATTACK,
    TECHNIQUE_BUFF_ATTACK_DISAPPEAR,
    Character,
)
from sr_od.sr_map.sr_map_data import SrMapData

if TYPE_CHECKING:
    from sr_od.application.currency_war.strategies.impl.cw_strategy import (
        CurrencyWarMatch,
    )
    from sr_od.application.div_uni.div_uni_strategy_config import DivUniStrategyConfig
    from sr_od.services.character.character_service import CharacterService
    from sr_od.services.currency_war.currency_war_service import CurrencyWarService
    from sr_od.services.div_uni.div_uni_service import DivUniService
    from sr_od.services.light_cone.light_cone_service import LightConeService
    from sr_od.services.material.material_service import MaterialService
    from sr_od.services.relic.relic_service import RelicService
    from sr_od.services.wiki_client import WikiClient


class TeamInfo:

    def __init__(self,
                 character_list: list[Character] | None = None,
                 current_active: int = 0):
        """
        当前组队信息
        """
        self.character_list: list[Character] = character_list
        self.current_active: int = current_active  # 当前使用的是第几个角色

    @property
    def is_attack_technique(self) -> bool:
        """
        当前角色使用的秘技是否攻击类型
        :return:
        """
        if self.character_list is None or len(self.character_list) == 0:
            return False
        if self.current_active < 0 or self.current_active >= len(self.character_list):
            return False
        if self.character_list[self.current_active] is None:
            return False
        return self.character_list[self.current_active].technique_type in [TECHNIQUE_ATTACK]

    @property
    def is_buff_technique(self) -> bool:
        """
        当前角色使用的秘技是否buff类型
        :return:
        """
        if self.character_list is None or len(self.character_list) == 0:
            return False
        if self.current_active < 0 or self.current_active >= len(self.character_list):
            return False
        if self.character_list[self.current_active] is None:
            return False
        return self.character_list[self.current_active].technique_type in [
            TECHNIQUE_BUFF,
            TECHNIQUE_BUFF_ATTACK,
            TECHNIQUE_BUFF_ATTACK_DISAPPEAR,
        ]

    @property
    def is_buff_attack_disappear_technique(self) -> bool:
        """
        当前角色使用的秘技是否buff攻击后重置
        :return:
        """
        if self.character_list is None or len(self.character_list) == 0:
            return False
        if self.current_active < 0 or self.current_active >= len(self.character_list):
            return False
        if self.character_list[self.current_active] is None:
            return False
        return self.character_list[self.current_active].technique_type  == TECHNIQUE_BUFF_ATTACK_DISAPPEAR

    def update_character_list(self, new_character_list: list[Character]):
        self.character_list = new_character_list

    def same_as_current(self, new_character_list: list[Character]):
        """
        是否跟当前配队一致
        :param new_character_list:
        :return:
        """
        if self.character_list is None and new_character_list is None:
            return True
        elif self.character_list is None or new_character_list is None or self.character_list is not None and len(self.character_list) != len(new_character_list):
            return False
        else:
            for i in range(len(self.character_list)):
                if self.character_list[i] is None and new_character_list[i] is None:
                    return True
                elif self.character_list[i] is None or new_character_list[i] is None or self.character_list[i].id != new_character_list[i].id:
                    return False
            return True

    @property
    def is_first_feixiao(self) -> bool:
        return (
                self.character_list is not None
                and len(self.character_list) > 0
                and self.character_list[0] is not None
                and self.character_list[0].id == 'feixiao'
        )

    def get_buff_lasting_seconds(self, num: int) -> float:
        """
        获取BUFF持续时间
        :param num: 第几个角色 从1开始
        """
        if self.character_list is None:  # 随便设一个默认值兜底
            return 20
        idx = num - 1
        if idx < 0 or idx >= len(self.character_list) or self.character_list[idx] is None:
            return 20
        return self.character_list[idx].buff_lasting_seconds


class SimUniInfo:

    def __init__(self):
        """
        模拟宇宙信息
        """
        self.world_num: int = 0  # 当前第几世界


class DetectInfo:

    def __init__(self):
        """
        用于目标检测的一些信息
        """
        self.view_down: bool = False  # 当前视角是否已经下移 形成俯视角度


#: 识别结果缓存最多留几条。星铁判画面和画面分析靠复用同一次整张识别，
#: 中间夹着的先裁剪查询会把它挤出缓存，所以比框架的默认值大。
_OCR_CACHE_MAX_SIZE: int = 32


class SrContext(OneDragonContext):

    def __init__(self):
        OneDragonContext.__init__(self)
        self.ocr_service.max_cache_size = _OCR_CACHE_MAX_SIZE

        self.controller: SrPcController | None = None
        self.is_pc: bool = True
        self.record_coordinate: bool = True  # 记录坐标

        self.map_data: SrMapData = SrMapData()
        self.world_patrol_route_data: WorldPatrolRouteData = WorldPatrolRouteData(self.map_data)
        self.sim_uni_route_data: SimUniRouteData = SimUniRouteData(self.map_data)
        self.guide_data: SrGuideData = SrGuideData()

        self.pos_info: ContextPosInfo = ContextPosInfo()
        self.team_info: TeamInfo = TeamInfo()
        self.sim_uni_info = SimUniInfo()
        self.detect_info: DetectInfo = DetectInfo()

        # 货币战争对局运行时（策略插件）：CwLoop.__init__ 每局创建 CurrencyWarMatch 挂此，局终置 None 防跨局污染
        # None = 不在对局中；reload_instance_config 也重置
        self.cw_match: 'CurrencyWarMatch | None' = None  # noqa: UP037  字符串注解免运行时 import cw_strategy
        # 本局职级（A1..A8），难度确认屏读取后供策略层使用
        self.cw_selected_difficulty: str | None = None

        # 秘技相关
        self.technique_used: bool = False  # 新一轮战斗前是否已经使用秘技了
        self.last_use_tech_time: float = 0  # 上一次使用秘技的时间
        self.ban_technique: bool = False  # 禁用秘技 部分路线中途可能需要模拟按键 这时候不能有秘技影响移动速度

        # 共用配置
        from sr_od.config.model_config import ModelConfig
        self.model_config: ModelConfig = ModelConfig(self.repo_config)

        # 服务
        from one_dragon.base.cv_process.cv_service import CvService
        self.cv_service: CvService = CvService(self)
        self.yolo_detector: YoloScreenDetector = YoloScreenDetector(
            sim_uni_model_download_url=self.model_config.get_model_download_base_url('sim_uni'),
            world_patrol_model_download_url=self.model_config.get_model_download_base_url('world_patrol'),
            sim_uni_model_name=self.model_config.sim_uni,
            sim_uni_gpu=self.model_config.sim_uni_gpu,
            standard_resolution_h=self.project_config.screen_standard_height,
            standard_resolution_w=self.project_config.screen_standard_width
        )
        self.preheat_context = SrPreheatContext(self)

        # 实例独有的配置
        self.reload_instance_config()

    def register_application_factory(self) -> None:
        OneDragonContext.register_application_factory(self)
        self.app_group_manager.set_default_apps(self.run_context.default_group_apps)
        self.app_group_manager.clear_config_cache()

        from one_dragon.base.config.notify_config import NotifyConfig
        self.notify_config = NotifyConfig(self.current_instance_idx, self.run_context.notify_app_map)

    def refresh_application_registration(self) -> None:
        OneDragonContext.refresh_application_registration(self)

        from one_dragon.base.config.notify_config import NotifyConfig
        self.notify_config = NotifyConfig(self.current_instance_idx, self.run_context.notify_app_map)

    @cached_property
    def currency_war_strategy_plugin_dirs(self) -> list[tuple[Path, PluginSource]]:
        """货币战争策略插件目录（BUILTIN 内置 + THIRD_PARTY 参赛）。
        区别 ``application_plugin_dirs``：策略扫 ``currency_war/strategies`` + ``plugins/currency_war_strategies``，扫描规则也不同（无 ``*_factory`` 后缀，见 ``StrategyManager``）。
        目录不存在返回空。
        """
        from one_dragon.utils import file_utils
        dirs: list[tuple[Path, PluginSource]] = []
        builtin = Path(__file__).parent.parent / 'application' / 'currency_war' / 'strategies'
        if builtin.is_dir():
            dirs.append((builtin, PluginSource.BUILTIN))
        # THIRD_PARTY: <project_root>/plugins/currency_war_strategies(参赛者放子目录)
        src_dir = file_utils.find_src_dir(__file__)
        if src_dir is not None:
            third = src_dir.parent / 'plugins' / 'currency_war_strategies'
            if third.is_dir():
                dirs.append((third, PluginSource.THIRD_PARTY))
        return dirs

    @cached_property
    def wiki_client(self) -> 'WikiClient':
        """官方 wiki 取数客户端：官方详情与 BWIKI 页面的两层缓存在客户端里，磁盘缓存落 <工作目录>/.temp/game_data。
        与实例配置无关，不进 ``reload_instance_config()`` 重置。
        只拼缓存目录路径，不用 ``get_path_under_work_dir``：它会立刻建目录，与「写盘失败不影响本次返回」冲突。
        """
        from sr_od.services.wiki_client import RequestsFetcher, WikiClient
        return WikiClient(
            fetch=RequestsFetcher(),
            cache_dir=Path(os_utils.get_work_dir()) / '.temp' / 'game_data',
        )

    @cached_property
    def light_cone_service(self) -> 'LightConeService':
        """光锥域 service：名单与六个只读的识别模板视图来自仓库文件；晋阶表经 ``wiki_client`` 按需取数。
        与实例配置无关，不进 ``reload_instance_config()`` 重置；生命周期随 ctx。
        service 模块在体内惰性 import 避免顶部依赖环；返回注解用字符串，免运行时 import。
        """
        from sr_od.services.light_cone.light_cone_service import LightConeService
        return LightConeService(self.template_loader, wiki_client=self.wiki_client)

    @cached_property
    def relic_service(self) -> 'RelicService':
        """遗器域 service：数据文件的读取与查询 + 五个只读的识别模板视图（由盘上模板资产和数据视图确定性派生）。
        与实例配置无关，不进 ``reload_instance_config()`` 重置；生命周期随 ctx。
        service 模块在体内惰性 import 避免顶部依赖环；返回注解用字符串，免运行时 import。
        """
        from sr_od.services.relic.relic_service import RelicService
        return RelicService(self.template_loader)

    @cached_property
    def character_service(self) -> 'CharacterService':
        """角色域 service：名单与角色头像模板来自仓库文件；行迹、星魂、晋阶、行迹材料经 ``wiki_client`` 按需取数。
        与实例配置无关，不进 ``reload_instance_config()`` 重置；生命周期随 ctx。
        service 模块在体内惰性 import 避免顶部依赖环；返回注解用字符串，免运行时 import。
        """
        from sr_od.services.character.character_service import CharacterService
        return CharacterService(self.template_loader, wiki_client=self.wiki_client)

    @cached_property
    def material_service(self) -> 'MaterialService':
        """材料域 service：材料从哪来（副本产出、副本以外的来源、能刷到它的具体关卡）。
        与实例配置无关，不进 ``reload_instance_config()`` 重置；生命周期随 ctx。
        service 模块在体内惰性 import 避免顶部依赖环；返回注解用字符串，免运行时 import。
        """
        from sr_od.services.material.material_service import MaterialService
        return MaterialService()

    @cached_property
    def currency_war_service(self) -> 'CurrencyWarService':
        """货币战争域 service：assets/game_data/cw_* 下全部表数据的读取与查询（角色/装备/羁绊/投资/道具/敌情/plaza 语料）。
        与实例配置无关，不进 ``reload_instance_config()`` 重置；生命周期随 ctx。
        service 模块在体内惰性 import 避免顶部依赖环；返回注解用字符串，免运行时 import。
        """
        from sr_od.services.currency_war.currency_war_service import CurrencyWarService
        return CurrencyWarService()

    @cached_property
    def div_uni_service(self) -> 'DivUniService':
        """差分宇宙域 service：assets/game_data/div_uni 下的祝福/奇物/方程/面具数据的读取与查询。
        与实例配置无关，不进 ``reload_instance_config()`` 重置；生命周期随 ctx。
        service 模块在体内惰性 import 避免顶部依赖环；返回注解用字符串，免运行时 import。
        """
        from sr_od.services.div_uni.div_uni_service import DivUniService
        return DivUniService()

    def init_by_config(self) -> None:
        """
        根据配置进行初始化
        :return:
        """
        self.init()

    def init_controller(self) -> None:
        i18_utils.update_default_lang(self.game_config.lang)

        if self.controller is not None:
            self.controller.cleanup_after_app_shutdown()

        self.controller = SrPcController(
            game_config=self.game_config,
            screenshot_method=self.env_config.screenshot_method,
            standard_width=self.project_config.screen_standard_width,
            standard_height=self.project_config.screen_standard_height
        )
        self.controller.set_window_title(self._get_win_title())
        # 停机守卫：controller 输入入口在每次游戏输入前读此谓词，停机后抛 StopRunInterrupted
        # 挂谓词（lambda 延迟读属性）而非布尔值——布尔不可调用
        _run_context = self.run_context
        self.controller.stop_guard = lambda: _run_context.is_stop_interrupted

    def _get_win_title(self) -> str:
        if self.game_account_config.use_custom_win_title:
            return self.game_account_config.custom_win_title
        return self.game_config.win_title

    def load_instance_config(self) -> None:
        self.reload_instance_config()

    def reload_instance_config(self) -> None:
        OneDragonContext.reload_instance_config(self)

        # 切换实例后 所有信息都需要重置
        self.pos_info: ContextPosInfo = ContextPosInfo()
        self.team_info: TeamInfo = TeamInfo()
        self.sim_uni_info = SimUniInfo()
        self.detect_info: DetectInfo = DetectInfo()
        self.cw_match: 'CurrencyWarMatch | None' = None  # noqa: UP037  切实例清对局态(防跨账号/跨局污染)
        self.cw_selected_difficulty = None  # 同清(3.5.1)

        from sr_od.config.game_config import GameConfig
        self.game_config: GameConfig = GameConfig(self.current_instance_idx)
        from one_dragon.base.config.game_account_config import GameAccountConfig
        self.game_account_config: GameAccountConfig = GameAccountConfig(self.current_instance_idx)
        from one_dragon.base.config.notify_config import NotifyConfig
        self.notify_config: NotifyConfig = NotifyConfig(self.current_instance_idx, self.run_context.notify_app_map)

        game_refresh_hour_offset = self.game_account_config.game_refresh_hour_offset
        from sr_od.application.notify.notify_run_record import NotifyRunRecord
        self.notify_record: NotifyRunRecord = NotifyRunRecord(self.current_instance_idx, game_refresh_hour_offset)

        self.world_patrol_config: WorldPatrolConfig = WorldPatrolConfig(self.current_instance_idx)
        self.world_patrol_record: WorldPatrolRunRecord = WorldPatrolRunRecord(self.current_instance_idx, game_refresh_hour_offset)

        self.power_config: TrailblazePowerConfig = TrailblazePowerConfig(self.guide_data, self.current_instance_idx)
        self.power_record: TrailblazePowerRunRecord = TrailblazePowerRunRecord(self.power_config, self.current_instance_idx, game_refresh_hour_offset)

        self.echo_of_war_config: EchoOfWarConfig = EchoOfWarConfig(self.guide_data, self.current_instance_idx)
        self.echo_of_war_run_record: EchoOfWarRunRecord = EchoOfWarRunRecord(self.current_instance_idx, game_refresh_hour_offset)

        self.sim_uni_challenge_config_data: SimUniChallengeConfigData = SimUniChallengeConfigData()
        self.sim_uni_config: SimUniConfig = SimUniConfig(self.current_instance_idx)
        self.sim_uni_record: SimUniRunRecord = SimUniRunRecord(self.sim_uni_config, self.current_instance_idx, game_refresh_hour_offset)

        from sr_od.application.div_uni.div_uni_config import DivUniConfig
        self.div_uni_config: DivUniConfig = DivUniConfig(self.current_instance_idx)

        self.assignments_run_record: AssignmentsRunRecord = AssignmentsRunRecord(self.current_instance_idx, game_refresh_hour_offset)
        self.nameless_honor_run_record: NamelessHonorRunRecord = NamelessHonorRunRecord(self.current_instance_idx, game_refresh_hour_offset)
        self.daily_training_run_record: DailyTrainingRunRecord = DailyTrainingRunRecord(self.current_instance_idx, game_refresh_hour_offset)
        self.email_run_record: EmailRunRecord = EmailRunRecord(self.current_instance_idx, game_refresh_hour_offset)
        self.buy_xz_parcel_run_record: BuyXianZhouParcelRunRecord = BuyXianZhouParcelRunRecord(self.current_instance_idx, game_refresh_hour_offset)
        self.memory_crystal_shard_run_record: MemoryCrystalShardRunRecord = MemoryCrystalShardRunRecord(self.current_instance_idx, game_refresh_hour_offset)
        self.support_character_run_record: SupportCharacterRunRecord = SupportCharacterRunRecord(self.current_instance_idx, game_refresh_hour_offset)

        self.relic_salvage_config: RelicSalvageConfig = RelicSalvageConfig(self.current_instance_idx)
        self.relic_salvage_run_record: RelicSalvageRunRecord = RelicSalvageRunRecord(self.current_instance_idx, game_refresh_hour_offset)

        self.trick_snack_config: TrickSnackConfig = TrickSnackConfig(self.current_instance_idx)
        self.trick_snack_run_record: TrickSnackRunRecord = TrickSnackRunRecord(self.current_instance_idx, game_refresh_hour_offset)

    def on_switch_instance(self) -> None:
        self.init_controller()

    def _load_div_uni_strategy_config(self,
                                      configs: list['DivUniStrategyConfig'],
                                      ) -> 'DivUniStrategyConfig | None':
        """取当前生效的差分宇宙策略配置:按账号配置里记的名字找;找不到记
        警告、退回「默认-通用」;它也没有,取第一份出厂预设;连出厂预设都没有,
        取清单里第一份;一份都没有,返回 None。运行时才发现的外部输入,不报错。"""
        matched = next(
            (config for config in configs if config.module_name == self.div_uni_config.strategy),
            None)
        if matched is not None:
            return matched

        fallback = (next((config for config in configs
                         if config.is_sample and config.module_name == '默认-通用'), None)
                    or next((config for config in configs if config.is_sample), None)
                    or (configs[0] if configs else None))
        log.warning(
            '差分宇宙策略配置 %s 在 config/div_uni/strategy/ 里找不到,'
            '改用 %s', self.div_uni_config.strategy,
            fallback.module_name if fallback is not None else '(目录里没有任何配置)')
        return fallback

    @property
    def div_uni_strategy_config(self) -> 'DivUniStrategyConfig | None':
        """当前生效的差分宇宙策略配置,用时现取:界面改了策略内容或
        「当前用哪一份」后,下一次读取就是新那份,不用重启软件。"""
        from sr_od.application.div_uni.div_uni_strategy_config import (
            get_all_div_uni_strategy_configs,
        )
        return self._load_div_uni_strategy_config(get_all_div_uni_strategy_configs())

    @property
    def sim_uni_challenge_config(self) -> SimUniChallengeConfig | None:
        if self.sim_uni_info.world_num == 0 or self.sim_uni_config is None:
            return None
        else:
            return self.sim_uni_config.get_challenge_config(self.sim_uni_info.world_num)

    def init_for_world_patrol(self) -> None:
        self.ocr.init_model()
        self.preheat_context.preheat_for_world_patrol_async()
        self.yolo_detector.init_world_patrol_model(
            model_name=self.model_config.world_patrol,
            gpu=self.model_config.world_patrol_gpu
        )

    def init_for_sim_uni(self) -> None:
        self.ocr.init_model()
        self.preheat_context.preheat_for_world_patrol_async()  # 与锄大地共用大地图
        self.yolo_detector.init_sim_uni_model(
            model_name=self.model_config.sim_uni,
            gpu=self.model_config.sim_uni_gpu
        )

    def check_and_update_speed(self, world_patrol: bool) -> None:
        """
        根据当前1号位 判断移动速度
        """
        if world_patrol and self.is_fx_world_patrol_tech:
            self.controller.run_speed = 40
            self.controller.walk_speed = 30
        else:
            self.controller.run_speed = 30
            self.controller.walk_speed = 20

    @property
    def tech_used_in_lasting(self) -> bool:
        """
        考虑BUFF持续时间 判断是否使用了秘技
        """
        return self.technique_used and time.time() - self.last_use_tech_time <= self.team_info.get_buff_lasting_seconds(1)

    @property
    def is_fx_world_patrol_tech(self) -> bool:
        """
        锄大地场景 是否飞霄使用秘技
        :return:
        """
        if self.ban_technique:
            return False
        return self.team_info.is_first_feixiao and self.world_patrol_config.technique_fight

    @property
    def fx_had_used_tech(self) -> bool:
        """
        飞霄使用了秘技 = 上一次使用秘技到现在还没有超出持续时间
        :return:
        """
        if self.ban_technique:
            return True
        return self.team_info.is_first_feixiao and time.time() - self.last_use_tech_time <= self.team_info.get_buff_lasting_seconds(1)

    @property
    def world_patrol_fx_should_use_tech(self) -> bool:
        """
        锄大地场景 飞霄是否该继续使用秘技了
        :return:
        """
        if self.ban_technique:
            return False
        return self.is_fx_world_patrol_tech and time.time() - self.last_use_tech_time > self.team_info.get_buff_lasting_seconds(1)

