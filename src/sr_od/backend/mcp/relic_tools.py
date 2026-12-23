"""遗器套装查询 MCP 工具：按名称/件名查遗器定义（运行时入口）。

数据单一真相源是 ``assets/game_data/relic/relic_sets.json``,经 ``RelicService`` 读取——
本模块只是查询薄壳（无游戏依赖），agent 与日常查问经此获取遗器信息，
无需读源码。查询逻辑做成模块级纯函数 ``lookup_relic`` 便于独立测试。

匹配策略（按优先级，命中即返回）：
1. 件名精确命中（196 件名索引）→ 所属套装
2. 套装官方全名精确命中
3. 子串模糊（双向包含，如「翁瓦克」→「生命的翁瓦克」）——多命中返回
   候选列表不猜（社区简称不入数据表）
"""

from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from sr_od.services.relic.relic_def import RELIC_POS_EN, RelicSetDef
from sr_od.services.relic.relic_service import RelicService

_RELIC_SERVICE = RelicService()

_KIND_CN: dict[str, str] = {'cavern': '隧洞遗器', 'ornament': '位面饰品'}

_POS_CN: dict[int, str] = {1: '头部', 2: '手部', 3: '躯干', 4: '脚部', 5: '位面球', 6: '连结绳'}

#: 件名 → 套装定义索引（取自 RelicService.piece_to_set；数据文件加载后进程内恒稳）
_PIECE_INDEX: dict[str, RelicSetDef] = _RELIC_SERVICE.piece_to_set


def _icon_rel_path(relic_set: RelicSetDef, piece) -> str | None:
    """单件识别模板的规范库项目相对路径；空 id 套装（国际服未同步）返回 None。"""
    if not relic_set.id:
        return None
    return f'assets/template/relic_icon/{relic_set.id}_{RELIC_POS_EN[piece.pos]}/raw.webp'


def _set_to_data(relic_set: RelicSetDef, matched_piece: str | None, match: str) -> dict:
    """套装定义 → 工具返回的 data dict（含每件识别模板路径）。"""
    return {
        'set_name': relic_set.set_name,
        'kind': relic_set.kind,
        'kind_cn': _KIND_CN.get(relic_set.kind, relic_set.kind),
        'obtain': relic_set.obtain,
        'effects': dict(relic_set.effects),
        'pieces': [
            {
                'pos': piece.pos,
                'pos_cn': _POS_CN.get(piece.pos, f'未知部位({piece.pos})'),
                'name': piece.name,
                'desc': piece.desc,
                'icon': _icon_rel_path(relic_set, piece),
            }
            for piece in relic_set.pieces
        ],
        'match': match,
        'matched_piece': matched_piece,
    }


def lookup_relic(query: str) -> dict:
    """按套装名或件名查遗器定义（统一信封，匹配策略见模块 docstring）。

    Args:
        query: 查询词,首尾空白会被去掉:和某一件的件名完全相等、和套装官方全名完全相等,
            或者和套装名有包含关系（查询词包含套装名，或套装名包含查询词）。

    Returns:
        ``{"status","message","data"}``：``success`` 时 data 为套装资料（含件列表、
        图标路径、match 和 matched_piece）；``ambiguous`` 是和多个套装名有包含关系
        （data.candidates 为候选套装名列表）；``not_found`` 是查询词去掉首尾空白后
        为空，或者没对上任何套装。
    """
    text = query.strip()
    if not text:
        return {'status': 'not_found', 'message': '查询词为空', 'data': None}

    # 1. 件名精确
    hit = _PIECE_INDEX.get(text)
    if hit is not None:
        return {'status': 'success', 'message': None,
                'data': _set_to_data(hit, text, 'piece_exact')}

    # 2. 套装名精确
    hit = next((s for s in _RELIC_SERVICE.relic_sets if s.set_name == text), None)
    if hit is not None:
        return {'status': 'success', 'message': None, 'data': _set_to_data(hit, None, 'set_exact')}

    # 3. 子串模糊（双向包含）
    candidates = [s for s in _RELIC_SERVICE.relic_sets if text in s.set_name or s.set_name in text]
    if len(candidates) == 1:
        return {'status': 'success', 'message': None,
                'data': _set_to_data(candidates[0], None, 'fuzzy')}
    if len(candidates) > 1:
        return {'status': 'ambiguous', 'message': f'「{text}」匹配到 {len(candidates)} 个套装，请用官方全名精确查询',
                'data': {'candidates': sorted(s.set_name for s in candidates)}}
    return {'status': 'not_found', 'message': f'「{text}」查无套装/件名（可用套装名子串模糊查询）', 'data': None}


def register_relic_tools(mcp, backend) -> None:  # noqa: ANN001 backend 类型见 app.py 装配处
    """注册遗器查询工具（app.py 装配入口）。"""
    del backend  # 纯常量查询，无 backend 依赖；参数保持装配签名一致

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title="查询遗器套装"))
    def relic_lookup(
        query: Annotated[str, Field(
            description="查询词,按优先级匹配,对上就返回:①和某一件的件名完全相等(如「翁瓦克的诞生之岛」),"
                        "返回它所属的套装,件名只认完全相等;②和套装官方全名完全相等(如「生命的翁瓦克」);"
                        "③模糊:查询词和某个套装名互相包含(如「翁瓦克」),只对套装名做,唯一就返回,多个返回候选。"
                        "首尾空白会被去掉")],
    ) -> dict:
        """观察类(只读;数据来自一条龙自带的遗器数据文件,不需要联网;不需要登录与游戏在线)。按名字查询崩坏:星穹铁道遗器套装的静态定义。查账号实际穿戴的遗器词条走 mys_get_roster_detail。

        Returns:
            status: 结果状态,三种取值的含义见 character_lookup 的说明。

            status 是 success 时:data 是套装资料;查询词是件名时,返回的是这件所属的整个套装。set_name 和单件 name 重查时要原样照抄,标点是名字的一部分。其中:
                set_name: 套装的官方全名。
                kind: 套装类别的编号:cavern 是隧洞遗器,ornament 是位面饰品。
                kind_cn: 套装类别的中文名。
                obtain: 套装的获取途径(能刷到的副本或玩法)。
                effects: 套装效果,按集齐的件数分:2 是 2 件套的,4 是 4 件套的;位面饰品只有 2 件套的。
                pieces: 这个套装的全部单件。每项有:
                    pos: 部位编号:1 头部、2 手部、3 躯干、4 脚部、5 位面球、6 连结绳。
                    pos_cn: 部位的中文名。
                    name: 件名;全部套装的件名互不重复,当 query 传入查到所属套装。
                    desc: 这一件的描述文字。
                    icon: 这一件图标的文件路径,项目相对路径,不是网址;本工具不检查这张图在不在,环境里没有一条龙项目文件时读不到。null 表示这个套装没登记英文代号,同套装单件一起为 null。
                match: 按哪种方式对上的:piece_exact 件名完全相等,set_exact 套装名完全相等,fuzzy 双向包含模糊命中。fuzzy 不一定是要查的套装,拿 set_name 核对。
                matched_piece: match 是 piece_exact 时是对上的件名,其余为 null。

            status 是 ambiguous 时:查询词对上多个套装名。其中:
                candidates: 候选套装的官方全名,顺序和匹配程度无关。

            status 是 not_found 时:没对上任何套装。这只说明遗器数据文件里没有,不代表游戏里没有;数据只收官方全名和件名,玩家简称查不到。
        """
        return lookup_relic(query)
