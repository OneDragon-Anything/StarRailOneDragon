from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING

from one_dragon.base.screen.template_loader import TemplateLoader
from sr_od.services.game_data_loader import load_game_data
from sr_od.services.light_cone.light_cone_def import (
    LightConeAscension,
    LightConeDef,
    LightConeStage,
)

if TYPE_CHECKING:
    import numpy as np

    from sr_od.services.light_cone.light_cone_templates import LightConeTemplate

_LIGHT_CONES_FILE = ('light_cone', 'light_cones.json')
_ASCENSION_FILE = ('light_cone', 'light_cone_ascension.json')
_MATERIALS_FILE = ('light_cone', 'light_cone_materials.json')


class LightConeService:
    """光锥域的数据与识别模板。

    数据视图来自 assets/game_data/light_cone 下的三份文件；模板视图由盘上模板资产和数据视图派生。
    构造时不读文件，每个视图在第一次访问时才读、构建后只读。
    template_loader 传 None 时，要读模板库的视图（card_faces、tm_prep_tpls、superimpose_tpls）不可用，访问会报 ValueError；
    读角标头像图片的 icon_tpls、icon_feats、icon_hists 不需要它。
    """

    def __init__(self, template_loader: TemplateLoader | None = None, data_dir: Path | None = None) -> None:
        self.template_loader: TemplateLoader | None = template_loader
        self.data_dir: Path | None = data_dir

    @cached_property
    def light_cones(self) -> tuple[LightConeDef, ...]:
        return tuple(LightConeDef(**item) for item in load_game_data(*_LIGHT_CONES_FILE, data_dir=self.data_dir))

    @cached_property
    def by_name(self) -> dict[str, LightConeDef]:
        """光锥中文名 → 定义。"""
        return {cone.name: cone for cone in self.light_cones}

    @cached_property
    def ascension_data(self) -> dict[str, dict[str, dict[str, int]]]:
        """光锥中文名 → 段名 → 材料名 → 数量。"""
        return load_game_data(*_ASCENSION_FILE, data_dir=self.data_dir)

    @cached_property
    def material_data(self) -> dict[str, list[str]]:
        """材料名 → 使用该材料晋阶的光锥名清单。
        晋阶材料的数量是全光锥统一的固定表(游戏机制),不在这份表里;数量以游戏内晋阶界面实读为准。
        """
        return load_game_data(*_MATERIALS_FILE, data_dir=self.data_dir)

    def resolve_light_cone(self, name: str) -> LightConeDef | None:
        """光锥名 → 定义（miss 返回 None，不抛异常）。"""
        return self.by_name.get(name)

    def get_ascension(self, cn_name: str) -> LightConeAscension | None:
        """光锥中文名 → 晋阶材料表;表内无该光锥返回 None。"""
        stages = self.ascension_data.get(cn_name)
        if stages is None:
            return None
        return LightConeAscension(
            cn_name, [LightConeStage(name, mats) for name, mats in stages.items()])

    def material_totals(self, cn_name: str) -> dict[str, int]:
        """光锥中文名 → 满晋阶材料总量;表内无该光锥返回空 dict。"""
        ascension = self.get_ascension(cn_name)
        return ascension.total if ascension is not None else {}

    def light_cones_for_material(self, material_name: str) -> list[str]:
        """材料名 → 使用该材料晋阶的光锥名清单;表外材料返回空列表。"""
        return self.material_data.get(material_name, [])

    def materials_for_light_cone(self, cone_name: str) -> list[str]:
        """光锥名 → 该光锥晋阶需要的特殊材料清单(经验书/信用点之外的专属类);
        表外光锥返回空列表。"""
        return [material for material, cones in self.material_data.items()
                if cone_name in cones]

    @cached_property
    def card_faces(self) -> list['LightConeTemplate']:
        """卡面库全量模板。"""
        from sr_od.services.light_cone.light_cone_templates import build_card_faces
        return build_card_faces(self._require_template_loader(), self.light_cones)

    @cached_property
    def tm_prep_tpls(self) -> dict[str, list[tuple['np.ndarray', 'np.ndarray']]]:
        """光锥名 → 按档位排好的 (RGB 模板, 前景 mask)。"""
        from sr_od.services.light_cone.light_cone_templates import build_tm_prep_tpls
        return build_tm_prep_tpls(self.card_faces)

    @cached_property
    def superimpose_tpls(self) -> dict[str, 'np.ndarray']:
        """模板 id → 归一灰度圆盘。"""
        from sr_od.services.light_cone.light_cone_templates import (
            build_superimpose_tpls,
        )
        return build_superimpose_tpls(self._require_template_loader())

    @cached_property
    def icon_tpls(self) -> dict[str, 'np.ndarray']:
        """角色代号 → 角标头像模板 RGB。"""
        from sr_od.services.light_cone.light_cone_templates import build_icon_tpls
        return build_icon_tpls()

    @cached_property
    def icon_feats(self) -> dict[str, dict[int, tuple[list, 'np.ndarray | None']]]:
        """角色代号 → 上采样倍率 → (关键点, 描述子)。"""
        from sr_od.services.light_cone.light_cone_templates import build_icon_feats
        return build_icon_feats(self.icon_tpls)

    @cached_property
    def icon_hists(self) -> dict[str, 'np.ndarray']:
        """角色代号 → 角标头像的 HSV 直方图。"""
        from sr_od.services.light_cone.light_cone_templates import build_icon_hists
        return build_icon_hists(self.icon_tpls)

    def _require_template_loader(self) -> TemplateLoader:
        if self.template_loader is None:
            raise ValueError('光锥模板视图需要模板加载器：构造 LightConeService 时传入 template_loader')
        return self.template_loader
