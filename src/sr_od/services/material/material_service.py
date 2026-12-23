from functools import cached_property
from pathlib import Path

from sr_od.services.game_data_loader import load_game_data

_DROPS_FILE = ('material', 'dungeon_drops.json')


class MaterialService:
    """材料域的数据：三张记着「材料从哪里来」的表，都来自 assets/game_data/material/dungeon_drops.json。

    构造时不读文件，视图在第一次访问时才读、构建后只读。这个域没有识别模板。
    """

    def __init__(self, data_dir: Path | None = None) -> None:
        self.data_dir: Path | None = data_dir

    @cached_property
    def _raw(self) -> dict:
        return load_game_data(*_DROPS_FILE, data_dir=self.data_dir)

    @cached_property
    def dungeon_drops(self) -> dict[str, list[str]]:
        """指南分类名 → 该分类副本能产出的材料名。"""
        return self._raw['drops']

    @cached_property
    def extra_sources(self) -> dict[str, list[str]]:
        """材料名 → 副本以外的来源说明。"""
        return self._raw['extra_sources']

    @cached_property
    def missions(self) -> dict[str, list[dict[str, str]]]:
        """材料名 → 能刷到它的具体关卡，每项有 category、mission、region。"""
        return self._raw['missions']

    def find_dungeon_by_material(self, material_name: str) -> list[str]:
        """材料名 → 可刷取该材料的副本分类名列表(按 dungeon_drops 反查)。

        :param material_name: 材料中文名(与数据文件内名称一致)
        :return: 指南分类名列表(如 ['拟造花萼（赤）','凝滞虚影']);空 = 表内无可刷副本
        """
        return [category for category, drops in self.dungeon_drops.items()
                if material_name in drops]

    def find_missions_by_material(self, material_name: str) -> list[dict[str, str]]:
        """材料名 → 可刷取该材料的具体副本实例列表({category,mission,region})。

        比分类级 find_dungeon_by_material 细一层:mission/region 与指南关卡
        mission_name/region_name 同名对齐,可经指南数据定位具体关卡并规划刷本;
        仅来源串带【区域】/boss 名的材料有条目,其余返回空列表(用分类级兜底)。
        """
        return self.missions.get(material_name, [])
