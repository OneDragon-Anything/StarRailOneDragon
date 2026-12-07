from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING

from one_dragon.base.screen.template_loader import TemplateLoader
from one_dragon.utils.log_utils import log
from sr_od.services.game_data_loader import load_game_data
from sr_od.services.relic.relic_def import RelicSetDef, SrRelicPieceDef

if TYPE_CHECKING:
    import numpy as np

    from sr_od.services.relic.relic_templates import RelicTemplate

_RELIC_SETS_FILE = ('relic', 'relic_sets.json')


class RelicService:
    """遗器域的数据与识别模板。

    数据视图来自 assets/game_data/relic/relic_sets.json；模板视图由盘上模板资产和数据视图派生。
    构造时不读文件，每个视图在第一次访问时才读、构建后只读。
    template_loader 传 None 时，要读模板库的视图（card_faces、tm_prep_tpls）不可用，访问会报 ValueError；
    读角标头像图片的 icon_tpls、icon_feats、icon_hists 不需要它。
    """

    def __init__(self, template_loader: TemplateLoader | None = None, data_dir: Path | None = None) -> None:
        self.template_loader: TemplateLoader | None = template_loader
        self.data_dir: Path | None = data_dir

    @cached_property
    def relic_sets(self) -> tuple[RelicSetDef, ...]:
        return tuple(
            RelicSetDef(
                id=item['id'], set_name=item['set_name'], kind=item['kind'],
                pieces=tuple(SrRelicPieceDef(name=p['name'], pos=p['pos'], desc=p['desc']) for p in item['pieces']),
                effects=dict(item['effects']), obtain=item['obtain'],
            )
            for item in load_game_data(*_RELIC_SETS_FILE, data_dir=self.data_dir)
        )

    @cached_property
    def piece_to_set(self) -> dict[str, RelicSetDef]:
        """遗器件名 → 所属套装。件名键 ≠ 套装名键,与 by_set_name 两索引不可互查。"""
        return {piece.name: relic_set for relic_set in self.relic_sets for piece in relic_set.pieces}

    @cached_property
    def by_set_name(self) -> dict[str, RelicSetDef]:
        """套装名 → 定义。"""
        return {relic_set.set_name: relic_set for relic_set in self.relic_sets}

    def resolve_set_name(self, piece_name: str) -> str | None:
        """件名 → 套装名(miss 兜底不抛异常):新版本套装未入数据时返回 None 并 warning(前缀 sr_relic_sets:,由映射层落「未知套装」)。
        piece_name 传遗器/饰品件名(game_record 的 name 字段);命中返回官方套装全名,miss 返回 None。
        """
        relic_set = self.piece_to_set.get(piece_name)
        if relic_set is None:
            log.warning(f'sr_relic_sets: 件名「{piece_name}」查无套装（新版本套装未入数据文件），按未知套装兜底')
            return None
        return relic_set.set_name

    def resolve_set_kind(self, set_name: str) -> str | None:
        """套装名 → 类别('cavern'=隧洞 / 'ornament'=位面饰品),替换屏筛选弹窗按类别切 TAB 用。
        miss(新套装未入数据或名字拼错)返回 None,调用方显式失败,不猜类别;set_name 传官方套装全名。
        """
        relic_set = self.by_set_name.get(set_name)
        return relic_set.kind if relic_set is not None else None

    def build_set_effects(
        self,
        relic_piece_names: list[str],
        ornament_piece_names: list[str],
    ) -> list[dict]:
        """按套装分组统计佩戴件,产出已激活的套装效果条目列表;入参是件名字符串列表(非 SrRelic 对象,避免循环导入),
        分桶由调用方按部位负责(pos 1-4 遗器 / 5-6 饰品),本函数信任分桶不再校验 pos。只列已激活档(count=2 需佩戴≥2,
        count=4 需 ≥4 且该套 effects 带 '4' 键;快照 miss 的件名跳过),排序 piece_count 降序、set_name 升序,均未激活返回空列表。
        """
        worn: dict[str, list[str]] = {}  # set_name → 实际佩戴件名（入参出现顺序）
        for piece_name in (*relic_piece_names, *ornament_piece_names):
            relic_set = self.piece_to_set.get(piece_name)
            if relic_set is None:
                continue  # miss 告警由 resolve_set_name 负责，此处静默跳过
            worn.setdefault(relic_set.set_name, []).append(piece_name)

        entries: list[dict] = []
        for set_name, piece_names in worn.items():
            relic_set = self.by_set_name[set_name]
            piece_count = len(piece_names)
            activated: list[dict] = []
            desc_2 = relic_set.effects.get('2')
            if desc_2 is not None and piece_count >= 2:
                activated.append({'count': 2, 'desc': desc_2})
            desc_4 = relic_set.effects.get('4')
            if desc_4 is not None and piece_count >= 4:
                activated.append({'count': 4, 'desc': desc_4})
            if not activated:
                continue  # 一档都没激活（如饰品 1 件）不产出条目
            entries.append({
                'set_name': set_name,
                'kind': relic_set.kind,
                'piece_count': piece_count,
                'pieces': piece_names,
                'activated': activated,
            })
        entries.sort(key=lambda entry: (-entry['piece_count'], entry['set_name']))
        return entries

    @cached_property
    def card_faces(self) -> list['RelicTemplate']:
        """遗器模板库全量模板。"""
        from sr_od.services.relic.relic_templates import build_card_faces
        return build_card_faces(self._require_template_loader(), self.relic_sets)

    @cached_property
    def tm_prep_tpls(self) -> dict[str, list[tuple['np.ndarray', 'np.ndarray']]]:
        """遗器件名 → 按档位排好的 (RGB 模板, 前景 mask)。"""
        from sr_od.services.relic.relic_templates import build_tm_prep_tpls
        return build_tm_prep_tpls(self.card_faces)

    @cached_property
    def icon_tpls(self) -> dict[str, 'np.ndarray']:
        """角色代号 → 角标头像模板 RGB。"""
        from sr_od.services.relic.relic_templates import build_icon_tpls
        return build_icon_tpls()

    @cached_property
    def icon_feats(self) -> dict[str, dict[int, tuple[list, 'np.ndarray | None']]]:
        """角色代号 → 上采样倍率 → (关键点, 描述子)。"""
        from sr_od.services.relic.relic_templates import build_icon_feats
        return build_icon_feats(self.icon_tpls)

    @cached_property
    def icon_hists(self) -> dict[str, 'np.ndarray']:
        """角色代号 → 角标头像的 HSV 直方图。"""
        from sr_od.services.relic.relic_templates import build_icon_hists
        return build_icon_hists(self.icon_tpls)

    def _require_template_loader(self) -> TemplateLoader:
        if self.template_loader is None:
            raise ValueError('遗器模板视图需要模板加载器：构造 RelicService 时传入 template_loader')
        return self.template_loader
