"""差分宇宙数据域 service:读 ``assets/game_data/div_uni/`` 下的五个 JSON(祝福/奇物/方程/面具/事件)。

构造时不读文件,各类数据在第一次访问时才读、构建后只读。数据的来源、字段口径、
重新生成的办法见 skills/sr-od-dev-div-uni/SKILL.md 的「游戏数据」一节。
"""
from functools import cached_property
from pathlib import Path

from one_dragon.utils import str_utils
from sr_od.services.game_data_loader import load_game_data

_FUZZY_CUTOFF = 0.6


class DivUniService:
    """差分宇宙的游戏数据(祝福/奇物/方程/面具/事件)的读取与查询。不持有上下文;构造时不读文件。

    条目是数据文件里的原样 dict,字段口径见生成脚本
    skills/sr-od-dev-div-uni/scripts/build_div_uni_data.py 的文件头。
    """

    def __init__(self, data_dir: Path | None = None) -> None:
        self._data_dir = data_dir

    def _load(self, filename: str, entries_key: str) -> list[dict]:
        raw = load_game_data('div_uni', filename, data_dir=self._data_dir)
        return raw[entries_key]

    # ===== 只读视图 =====

    @cached_property
    def blessings(self) -> list[dict]:
        """全部祝福(数据文件内按 命途 → 星级降序 → 名称 排序)。"""
        return self._load('blessing.json', 'blessings')

    @cached_property
    def curios(self) -> list[dict]:
        """全部奇物,含加权奇物(category 区分;数据文件内按 类别 → 星级降序 → 名称 排序)。"""
        return self._load('curio.json', 'curios')

    @cached_property
    def equations(self) -> list[dict]:
        """全部方程(各赛季各一条)。"""
        return self._load('equation.json', 'equations')

    @cached_property
    def masks(self) -> list[dict]:
        """全部面具(页面行序)。"""
        return self._load('mask.json', 'masks')

    @cached_property
    def events(self) -> list[dict]:
        """全部事件(数据文件内按名称排序;选项是平铺列表,不带轮次)。"""
        return self._load('event.json', 'events')

    # ===== 按名称查(精确 + 相似) =====

    def _get_by_name(self, entries: list[dict], name: str, fuzzy: bool) -> dict | None:
        """按名称取条目。fuzzy=False 只精确命中;True 时未精确命中再按相似度兜底(OCR 脏字)。"""
        if not name:
            return None
        for entry in entries:
            if entry['name'] == name:
                return entry
        if not fuzzy:
            return None
        names = [entry['name'] for entry in entries]
        idx = str_utils.find_best_match_by_difflib(name, names, cutoff=_FUZZY_CUTOFF)
        return entries[idx] if idx is not None else None

    def get_blessing(self, name: str, fuzzy: bool = False) -> dict | None:
        """按名称取祝福;查不到返回 None。"""
        return self._get_by_name(self.blessings, name, fuzzy)

    def get_curio(self, name: str, fuzzy: bool = False) -> dict | None:
        """按名称取奇物;查不到返回 None。"""
        return self._get_by_name(self.curios, name, fuzzy)

    def get_equation(self, name: str, fuzzy: bool = False) -> dict | None:
        """按名称取方程;查不到返回 None。"""
        return self._get_by_name(self.equations, name, fuzzy)

    def get_mask(self, name: str, fuzzy: bool = False) -> dict | None:
        """按名称取面具;查不到返回 None。"""
        return self._get_by_name(self.masks, name, fuzzy)

    def get_event(self, name: str, fuzzy: bool = False) -> dict | None:
        """按名称取事件;查不到返回 None。"""
        return self._get_by_name(self.events, name, fuzzy)

    # ===== 按编号查 =====

    def _get_by_id(self, entries: list[dict], entry_id: int) -> dict | None:
        for entry in entries:
            if entry['id'] == entry_id:
                return entry
        return None

    def get_blessing_by_id(self, entry_id: int) -> dict | None:
        """按编号取祝福;查不到返回 None。"""
        return self._get_by_id(self.blessings, entry_id)

    def get_curio_by_id(self, entry_id: int) -> dict | None:
        """按编号取奇物;查不到返回 None。"""
        return self._get_by_id(self.curios, entry_id)

    # ===== 筛选 =====

    def find_blessings(self, path: str | None = None, rarity: int | None = None) -> list[dict]:
        """按命途 / 星级筛祝福;参数为 None 表示该项不限。"""
        return [e for e in self.blessings
                if (path is None or e['path'] == path)
                and (rarity is None or e['rarity'] == rarity)]

    def find_curios(self, category: str | None = None, rarity: int | None = None) -> list[dict]:
        """按类别(普通 / 加权) / 星级筛奇物;参数为 None 表示该项不限。"""
        return [e for e in self.curios
                if (category is None or e['category'] == category)
                and (rarity is None or e['rarity'] == rarity)]
