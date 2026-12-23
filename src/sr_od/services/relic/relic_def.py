from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class SrRelicPieceDef:
    """套装单件定义（快照 pieces[].{name, pos} 固化 + desc 增量）。

    pos 坐标系：装备部位号——隧洞 1=头部 2=手部 3=躯干 4=脚部、
    位面 5=位面球 6=连结绳（与 sr_codes.RELIC_POS_CN 同源）；
    取值时机 = 生成期快照（固化于数据文件，恒稳）。
    """

    name: str
    pos: int
    desc: str = ''
    """单件描述（官方 wiki 原文透传，纯展示文本；识别不依赖）。"""


@dataclass(frozen=True)
class RelicSetDef:
    """套装定义(快照 sets[] 固化 + obtain 增量)。id: 套装英文 id = 官方英文名归一化(小写仅字母数字,符号全剥,
    与 sr_od.services.light_cone.light_cone_def.LightConeDef.id 同规);数据源 = 国际服 wiki(en-us),未收录的套装留空串(宁缺勿错),同步后回填。
    set_name: 官方套装全名(社区简称不入表);kind: 'cavern'=隧洞遗器(4 件套,2/4 件效果)、'ornament'=位面饰品
    (2 件套,仅 2 件效果,effects 无 '4' 键);pieces: 全部件定义(pos 见 SrRelicPieceDef);effects: 套装效果文案,
    键 '2'/'4'(官方 wiki 原文透传,不清洗富文本);obtain: 套装获取途径(官方 wiki 原文透传;纯展示)。
    """

    id: str
    set_name: str
    kind: Literal['cavern', 'ornament']
    pieces: tuple[SrRelicPieceDef, ...]
    effects: Mapping[str, str]
    obtain: str = ''


#: 部位号 → 部位英文官方术语(小写仅字母数字);pos 坐标系同 SrRelicPieceDef(隧洞 1-4 / 位面 5-6)
#: 原文 = 国际服 wiki 词条 Set 块 pos 字段;识别模板 template_id 公式用:f'{RelicSetDef.id}_{RELIC_POS_EN[pos]}'
RELIC_POS_EN: dict[int, str] = {
    1: 'head',
    2: 'hands',
    3: 'body',
    4: 'feet',
    5: 'planarsphere',
    6: 'linkrope',
}
