"""货币战争策略发现管理器(StrategyManager + StrategyInfo):约定式文件扫描 + 双源 + 去重 + 热重载,
省掉 factory 间接层(元数据全类属性,cls() 无参实例化)。
两个来源:BUILTIN = strategies/ 顶层注册壳(忽略 impl/ 子包),THIRD_PARTY =
plugins/currency_war_strategies/<子目录>/(不能直接放根)。
约定:扫描所有 .py 无后缀过滤、一个文件只注册一个策略、STRATEGY_ID 重复报错;discover 收尾强制注册 mandate_v1。
"""
from __future__ import annotations

import random
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING

from one_dragon.base.operation.application.plugin_info import PluginSource
from one_dragon.utils.log_utils import log
from one_dragon.utils.plugin_module_loader import (
    ensure_sys_path,
    import_module_from_file,
    resolve_module_name,
)
from sr_od.application.currency_war.kernel.cw_strategy_session import StrategySession
from sr_od.application.currency_war.strategies.impl.cw_strategy import CwStrategy

if TYPE_CHECKING:
    from sr_od.context.sr_context import SrContext


def establish_new_match(ctx: SrContext, config, opened_via: str) -> bool:
    """进对局时建立 match 对象(返回 True=本次新建,已有 → False 幂等直过)。
    三段式顺序:先铸 run → 建容器 → 职级就地吸收;run 必须先铸——状态容器构造即写开局种子行,
    行归属取写入时点的当前 run 号,铸晚了种子行会挂进上一个 run。opened_via 取值口径见 Match.opened_via 注。
    """
    if getattr(ctx, 'cw_match', None) is not None:
        return False

    from sr_od.application.currency_war.strategies.impl.cw_strategy import (
        CurrencyWarMatch,
    )
    # 每局全新创建 = session + 状态容器单例 + 策略器构造注入 cls(gs, config)。
    # 布局未知态计数在新局起点顺带复位。
    _session = StrategySession()
    if config.strategy_seed is not None:
        _session.rng = random.Random(config.strategy_seed)
    try:
        from sr_od.application.currency_war.kernel.cw_vocab import (
            reset_layout_unknown_state,
        )
        reset_layout_unknown_state()
    except Exception:   # noqa: BLE001  复位 best-effort,不阻 match 对象建立
        pass
    from sr_od.application.currency_war.kernel.cw_game_state import game_state_of
    from sr_od.application.currency_war.telemetry import state as _telemetry_state
    # ===== 铸/认领 run =====
    # 新 session 恒 ≠ 上次铸造的 token → 恒铸新段(一容器一 run);difficulty 在吸收段取走 ctx 前先捕获。
    # created_run_id 恒非 None(loop handle_init 重建判据的比对基准)。
    _run_difficulty = getattr(ctx, 'cw_selected_difficulty', None) or ''
    _created_run_id = _telemetry_state.ensure_run_started(
        owner=_session, difficulty=_run_difficulty)
    # ===== 建容器 =====
    # game_state_of 惰性新建局状态容器单例并注入 run 归属读取函数(kernel 禁依 telemetry,
    # 依赖倒置 = 建立点参数);sim/测试不经本函数(直建 session),缺省 None = 不装配口径不受影响。
    _gs = game_state_of(_session, run_id_provider=_telemetry_state.current_run_id)
    # 策略器构造注入:实例持 gs 只读引用,不跨局。
    _strategy = StrategyManager(
        ctx, ctx.currency_war_strategy_plugin_dirs).instantiate(
        config.strategy_id, _gs, config)
    # 状态同源挂接:session 键位状态与策略器实例状态是同一对象——
    # 旧读法 state_of(session) 与新读法 self.state 等价,可渐进迁移。
    _session.strategy_state = _strategy.state
    # gs 宿主挂接由 CwStrategy.state setter 内建,构造即挂 gs.strategy_state。
    # opened_via = 开局方式事实,建立时一次写入。
    ctx.cw_match = CurrencyWarMatch(_strategy, _session, _gs,
                                    performance=getattr(_session, 'performance', None),
                                    opened_via=opened_via)
    ctx.cw_match.created_run_id = _created_run_id
    # ===== 职级就地吸收 =====
    # 难度确认屏先于本调用读存 ctx;简报词缀/boss 读数在本调用之后才产生,由 run loop 统一吸收。
    # 容器已建而难度未读的形态(首个新局信号早于难度确认屏)由 loop handle_init 兜底吸收。
    if getattr(ctx, 'cw_selected_difficulty', None):
        from sr_od.application.currency_war.kernel.cw_game_state import (
            ChannelSig,
        )
        _gs.write_logic(_gs.selected_difficulty, ctx.cw_selected_difficulty,
                        produced_by='ensure_match_container',
                        sig=ChannelSig(family='logic_action', actor='CwLoop',
                                       screen='', mode='compute'))
        ctx.cw_selected_difficulty = None
    log.info('[cw-entry] match 状态容器已建立(进对局前移点,strategy=%s,'
             'opened_via=%s,run=%s)', config.strategy_id, opened_via,
             ctx.cw_match.created_run_id)
    return True


@dataclass
class StrategyInfo:
    """一个策略的元数据(GUI 下拉展示 + 调试定位;借鉴 ``PluginInfo`` 但加 ``file_path``)。"""
    strategy_id: str                                   # 唯一 id(去重键)
    name: str                                          # GUI 显示名(STRATEGY_NAME)
    author: str = ""                                   # 参赛者/作者
    version: str = "0.1"                               # 语义化版本
    description: str = ""                              # 一句话描述打法
    source: PluginSource = PluginSource.BUILTIN        # BUILTIN / THIRD_PARTY(扫描时定,非用户控)
    module_name: str = ""                              # dotted 模块名(调试/import 用)
    plugin_dir: Path | None = None                     # 策略所在目录(GUI 展示来源)
    file_path: Path | None = None                      # 策略文件路径(调试定位;PluginInfo 无,本设计新增)

    @property
    def is_third_party(self) -> bool:
        """是否第三方策略。"""
        return self.source == PluginSource.THIRD_PARTY


class StrategyManager:
    """货币战争策略发现管理器(扫描 / 加载 / 刷新 / 实例化)。
    发现逻辑为策略定制:无 _factory/_const 配对,元数据全类属性,cls() 无参实例化。
    """

    def __init__(self, ctx: SrContext, plugin_dirs: list[tuple[Path, PluginSource]]):
        """初始化。

        Args:
            ctx: SrContext(plugin_dirs 来源 + 未来 GUI 共用)。
            plugin_dirs: 策略目录列表,每项 (path, source)(来源 ``SrContext.currency_war_strategy_plugin_dirs``)。
        """
        self.ctx: SrContext = ctx
        self._plugin_dirs: list[tuple[Path, PluginSource]] = plugin_dirs
        self._infos: dict[str, StrategyInfo] = {}        # {strategy_id: StrategyInfo}
        self._classes: dict[str, type[CwStrategy]] = {}  # {strategy_id: 类}(实例化用,避免重复扫)
        self._scan_failures: list[tuple[Path, str]] = []  # 最近一次扫描失败记录
        self._added_sys_paths: set[str] = set()          # 跟踪已加到 sys.path 的路径(THIRD_PARTY 相对导入)
        self._discovered: bool = False

    @property
    def plugin_dirs(self) -> list[tuple[Path, PluginSource]]:
        """策略目录列表。"""
        return self._plugin_dirs

    @property
    def strategies(self) -> list[StrategyInfo]:
        """所有已发现策略(GUI 下拉用)。未发现则先 discover。"""
        self._ensure_discovered()
        return list(self._infos.values())

    @property
    def scan_failures(self) -> list[tuple[Path, str]]:
        """最近一次扫描失败记录。"""
        return self._scan_failures

    def _ensure_discovered(self) -> None:
        if not self._discovered:
            self.discover()

    def discover(self, reload_modules: bool = False) -> list[StrategyInfo]:
        """发现所有策略:扫描所有插件目录,自动发现并加载 ``CwStrategy`` 子类。

        清空旧信息后重扫;``STRATEGY_ID`` 重复抛错指明首注册位(对标 app 插件 ``APP_ID`` 唯一性)。
        """
        self._infos.clear()
        self._classes.clear()
        self._scan_failures.clear()

        for plugin_dir, source in self._plugin_dirs:
            if not plugin_dir.is_dir():
                continue
            self._scan_directory(plugin_dir, reload_modules, source)

        self._ensure_core_registered()
        self._discovered = True
        log.info(
            f"[cw-strategy] 发现 {len(self._infos)} 个策略, "
            f"{len(self._scan_failures)} 个失败: "
            f"{[info.strategy_id for info in self._infos.values()]}"
        )
        return list(self._infos.values())

    def _scan_directory(self, directory: Path, reload_modules: bool,
                        source: PluginSource) -> None:
        """扫描目录下所有 ``.py``,逐文件尝试加载策略(无后缀过滤,区别 app 插件)。
        BUILTIN 源忽略 ``impl/`` 子包:实现本体的策略类经顶层注册壳接入注册面,直接扫进来
        会与壳子类撞 ``STRATEGY_ID``(强校验报错),且实现包不可无参实例化。
        """
        for f in sorted(directory.rglob("*.py")):
            if source == PluginSource.BUILTIN and 'impl' in f.relative_to(
                    directory).parts:
                continue
            try:
                self._load_strategy_from_file(f, reload_modules, source, directory)
            except Exception as e:
                error_msg = f"{type(e).__name__}: {e}"
                self._scan_failures.append((f, error_msg))
                log.warning(f"[cw-strategy] 加载策略文件 {f} 失败: {error_msg}")

    def _ensure_core_registered(self) -> None:
        """强制注册活策略核 mandate_v1(不依赖扫描发现):壳文件缺失/扫描失败时注册面会静默少一个选项,
        到 config.strategy_id='mandate_v1' 实例化时才炸——discover 收尾直接 import 注册壳显式登记
        (已注册则幂等跳过)。
        """
        if 'mandate_v1' in self._infos:
            return
        import importlib
        module_name = ('sr_od.application.currency_war.strategies.'
                       'mandate_v1_strategy')
        module = importlib.import_module(module_name)
        file = Path(module.__file__)
        self._find_strategy_in_module(module, module_name, file,
                                      PluginSource.BUILTIN)

    def _load_strategy_from_file(self, file: Path, reload_modules: bool,
                                 source: PluginSource, base_dir: Path) -> None:
        """从文件加载策略类(统一 spec_from_file_location;THIRD_PARTY 加 plugins 到 sys.path 支持相对导入)。"""
        # 1. 解析 module_name + module_root
        result = resolve_module_name(file, source, base_dir)
        if result is None:
            raise ImportError(f"无法解析模块路径: {file}")
        module_name, module_root = result

        # 2. 第三方插件校验:必须放子目录(不能直接放 plugins 根)
        try:
            relative_path = file.relative_to(module_root)
        except ValueError as e:
            raise ImportError(f"无法计算相对路径: {file}") from e
        rel_parts = relative_path.parts
        if source == PluginSource.THIRD_PARTY and len(rel_parts) < 2:
            raise ImportError(
                f"第三方策略不能直接放在 plugins 根目录: {file.name},"
                f"请放在子目录中(如 plugins/currency_war_strategies/my_strategy/{file.name})"
            )

        # 3. THIRD_PARTY:加 plugins 目录到 sys.path(支持相对导入)
        if source == PluginSource.THIRD_PARTY:
            ensure_sys_path(module_root, self._added_sys_paths)

        # 4. 模块加载/重载
        if module_name in sys.modules:
            if reload_modules:
                unload_prefix = self._get_unload_prefix(module_name, source, rel_parts)
                if unload_prefix:
                    self._unload_modules(unload_prefix)
                module = import_module_from_file(file, module_name, module_root, reload=True)
            else:
                module = sys.modules[module_name]
        else:
            module = import_module_from_file(file, module_name, module_root)

        # 5. 查找并注册策略类(每文件最多一个真实策略)
        self._find_strategy_in_module(module, module_name, file, source)

    def _get_unload_prefix(self, module_name: str, source: PluginSource,
                           rel_parts: tuple[str, ...]) -> str | None:
        """热重载时卸载的模块前缀(同 ApplicationFactoryManager 语义)。"""
        if source == PluginSource.THIRD_PARTY:
            return rel_parts[0] if rel_parts else None
        parent, _, _ = module_name.rpartition('.')
        return parent or None

    def _unload_modules(self, pkg_name: str) -> None:
        """卸载某前缀的所有模块。"""
        modules_to_remove = [
            name for name in sys.modules if name == pkg_name or name.startswith(f"{pkg_name}.")
        ]
        for name in modules_to_remove:
            del sys.modules[name]
        log.debug(f"[cw-strategy] 卸载策略模块: {modules_to_remove}")

    def _find_strategy_in_module(self, module: ModuleType, module_name: str,
                                 file: Path, source: PluginSource) -> None:
        """在模块中查找 ``CwStrategy`` 子类并注册(每文件最多一个真实策略)。

        排除:``CwStrategy`` 基类本身、``_abstract=True`` 中间辅助 ABC、``__module__`` 不匹配(导入的基类)、
        无 ``STRATEGY_ID``(未设 id 的基类)。``STRATEGY_ID`` 重复抛错指明首注册位。
        """
        for attr_name in dir(module):
            attr = getattr(module, attr_name)
            if not (isinstance(attr, type) and issubclass(attr, CwStrategy) and attr is not CwStrategy):
                continue
            if getattr(attr, '_abstract', False):          # 中间辅助 ABC(如 RushBase),不注册
                continue
            if getattr(attr, '__module__', '') != module_name:  # 导入的基类,非本文件定义
                continue
            sid = getattr(attr, 'STRATEGY_ID', '')
            if not sid:                                     # 未设 id 的基类/桩,不注册
                continue
            if sid in self._infos:
                existing = self._infos[sid]
                raise ImportError(
                    f"重复的 STRATEGY_ID '{sid}',当前模块 {module_name},"
                    f"首次注册于 {existing.module_name}"
                )
            self._infos[sid] = StrategyInfo(
                strategy_id=sid,
                name=getattr(attr, 'STRATEGY_NAME', '') or sid,
                author=getattr(attr, 'AUTHOR', ''),
                version=getattr(attr, 'VERSION', '0.1'),
                description=getattr(attr, 'DESCRIPTION', ''),
                source=source,
                module_name=module_name,
                plugin_dir=file.parent,
                file_path=file,
            )
            self._classes[sid] = attr
            log.debug(f"[cw-strategy] 注册策略: {sid} ({attr_name}) source={source.value}")
            return                                          # 每文件最多一个真实策略

    def get_strategy_class(self, strategy_id: str) -> type[CwStrategy] | None:
        """按 id 取策略类(未发现先 discover)。无则 None。"""
        self._ensure_discovered()
        return self._classes.get(strategy_id)

    def instantiate(self, strategy_id: str, *args, **kwargs) -> CwStrategy:
        """按 id 实例化策略(透传构造参 ``cls(gs, config)``)。
        未注册 id → 显式报错,禁静默回退:回退会把配置拼错降级成「跑另一个栈」,
        值域错必须前置暴露(合法值域 = mandate_v1,config 构造期同校验)。
        """
        cls = self.get_strategy_class(strategy_id)
        if cls is None:
            raise ValueError(
                f"未注册的货币战争策略 strategy_id='{strategy_id}'"
                f"(合法值=mandate_v1;已注册:"
                f"{sorted(self._classes)};存量 yml 里的 'default' 已随"
                f"decision_v2 已随统一迁移批 ② 删除,请改为 mandate_v1)")
        return cls(*args, **kwargs)
