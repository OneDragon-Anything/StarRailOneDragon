from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING

from one_dragon.base.screen.template_loader import TemplateLoader
from one_dragon.utils.log_utils import log
from sr_od.services import wiki_parser
from sr_od.services.game_data_loader import load_game_data
from sr_od.services.light_cone.light_cone_def import (
    LightConeAscension,
    LightConeDef,
    LightConeStage,
)

if TYPE_CHECKING:
    import numpy as np

    from sr_od.services.light_cone.light_cone_templates import LightConeTemplate
    from sr_od.services.wiki_client import WikiClient

_LIGHT_CONES_FILE = ('light_cone', 'light_cones.json')


class LightConeService:
    """光锥名单、晋阶查询与识别模板。

    名单与模板视图来自仓库文件；晋阶材料表按需向 BWIKI 取数，两层缓存在取数客户端里。
    构造时不读文件、不发请求：名单与模板视图在第一次访问时才读。不传 wiki_client 时
    名单与模板照常能用，查晋阶的方法抛 ValueError；template_loader 传 None 时模板视图
    （card_faces、tm_prep_tpls、superimpose_tpls）不可用，访问会报 ValueError；
    读角标头像图片的 icon_tpls、icon_feats、icon_hists 不需要它。
    """

    def __init__(
        self,
        template_loader: TemplateLoader | None = None,
        data_dir: Path | None = None,
        wiki_client: 'WikiClient | None' = None,
    ) -> None:
        self.template_loader: TemplateLoader | None = template_loader
        self.data_dir: Path | None = data_dir
        self.wiki_client: WikiClient | None = wiki_client
        """官方 wiki 取数客户端；None = 没传入，查晋阶的方法抛 ValueError。"""

    @cached_property
    def light_cones(self) -> tuple[LightConeDef, ...]:
        return tuple(LightConeDef(**item) for item in load_game_data(*_LIGHT_CONES_FILE, data_dir=self.data_dir))

    @cached_property
    def by_name(self) -> dict[str, LightConeDef]:
        """光锥中文名 → 定义。"""
        return {cone.name: cone for cone in self.light_cones}

    def resolve_light_cone(self, name: str) -> LightConeDef | None:
        """光锥名 → 定义（miss 返回 None，不抛异常）。"""
        return self.by_name.get(name)

    def _require_wiki_client(self) -> 'WikiClient':
        if self.wiki_client is None:
            raise ValueError('查养成详情需要取数客户端：构造 CharacterService（或 LightConeService）时传入 wiki_client')
        return self.wiki_client

    def get_ascension(self, cn_name: str) -> LightConeAscension | None:
        """光锥中文名 → 晋阶材料表。名单里没有这把光锥返回 None；BWIKI 上没有这一页、
        或页面里没有带材料的晋阶段时返回 None 并打一条告警。"""
        from sr_od.services.wiki_client import WikiPageNotFoundError

        cone = self.resolve_light_cone(cn_name)
        if cone is None:
            return None
        try:
            page = self._require_wiki_client().get_bwiki_page(cone.name)
        except WikiPageNotFoundError:
            log.warning(f'BWIKI 上没有「{cone.name}」这个页面，光锥晋阶按没有处理')
            return None
        stages = wiki_parser.parse_bwiki_cone_ascension(page)
        if stages is None:
            log.warning(f'BWIKI 页面「{cone.name}」里找不到晋阶材料表，光锥晋阶按没有处理')
            return None
        return LightConeAscension(
            cn_name, [LightConeStage(name, mats) for name, mats in stages.items()])

    def material_totals(self, cn_name: str) -> dict[str, int]:
        """光锥中文名 → 满晋阶材料总量；名单里没有这把光锥、BWIKI 上没有这一页或页面里没有晋阶表，都返回空 dict。"""
        ascension = self.get_ascension(cn_name)
        return ascension.total if ascension is not None else {}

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
