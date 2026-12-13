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
            description="查询词,按优先级匹配,对上就返回:①和某一件的件名完全相等(如「翁瓦克的诞生之岛」),返回它所属的套装;"
                        "件名只认完全相等;②和套装官方全名完全相等(如「生命的翁瓦克」);"
                        "③模糊:查询词是某个套装名的一部分,或者某个套装名是查询词的一部分(如「翁瓦克」),"
                        "只对套装名做,只有一个就返回它,有多个返回候选。查询词首尾的空白会被去掉")],
    ) -> dict:
        """观察类(只读,不操作游戏、不改任何设置;数据来自一条龙自带的遗器数据文件,不需要联网;不需要登录与游戏在线)。按名字查询崩坏:星穹铁道遗器套装的静态定义(套装效果/单件列表/单件描述/获取途径/图标路径)。

        与 ``mys_get_roster_detail`` 分工：本工具查**游戏静态数据**（全部套装）；
        查**账号实际穿戴的遗器词条**走后者。

        查询词匹配策略见参数说明,按优先级命中即返回。

        Returns:
            status: 只有 success、ambiguous、not_found 三种。

            status 是 success 时:data 是查到的套装的资料;查询词是件名时,返回的是这件所属的整个套装。其中:
                set_name: 套装的官方全名。名字里的符号照官方写法,当 query 传入时要原样照抄。
                kind: 套装类别的编号:cavern 是隧洞遗器,ornament 是位面饰品。
                kind_cn: 套装类别的中文名。隧洞遗器一套 4 件,部位是头部、手部、躯干、脚部;位面饰品一套 2 件,部位是位面球、连结绳。
                obtain: 套装的获取途径,写的是能刷到这个套装的副本或玩法。
                effects: 套装效果,按集齐的件数分:2 是集齐 2 件的效果,4 是集齐 4 件的效果。位面饰品只有集齐 2 件的效果,没有 4 件的。
                pieces: 这个套装的全部单件,按部位编号从小到大排列。每项有:
                    pos: 这一件的部位编号:1 是头部,2 是手部,3 是躯干,4 是脚部,5 是位面球,6 是连结绳。
                    pos_cn: 部位的中文名。
                    name: 件名。全部套装的件名互不重复,把件名当 query 传入,查到的就是它所属的套装。件名里的标点符号是名字的一部分,当 query 传入时要原样照抄。
                    desc: 这一件的描述文字。
                    icon: 这一件的图标图片的文件路径,是从一条龙项目文件夹算起的相对路径,不是网址;使用者的环境里没有一条龙的项目文件时,读不到这张图。路径是按固定规则拼出来的,本工具不检查这张图在不在。为 null 表示这个套装的英文代号还没有登记,同一套装的单件会一起为 null。
                match: 这次是按哪种方式对上套装的。piece_exact 是查询词和某一件的件名完全相等;set_exact 是查询词和套装官方全名完全相等;fuzzy 是没有完全相等的,只是查询词是某个套装名的一部分,或者某个套装名是查询词的一部分,并且这样的套装只有一个。模糊只对套装名做,件名要写全才查得到。fuzzy 查到的不一定是要查的套装,要拿 set_name 核对。
                matched_piece: match 是 piece_exact 时,是对上的那一件的件名;其余情况是 null。

            status 是 ambiguous 时:查询词和多个套装名有包含关系,本工具不替使用者选,data 里只有候选名单。其中:
                candidates: 候选套装的官方全名,按文字顺序排,和匹配程度无关。从中挑出要查的那个,原样当 query 再查。

            status 是 not_found 时:有两种情况。一是查询词去掉首尾的空白后是空的。二是没有对上任何套装:查询词不等于任何一件的件名,也和任何套装名都没有包含关系。这只说明一条龙的遗器数据文件里没有对得上的套装,不代表游戏里没有这个套装。数据里只收官方全名和件名,不收玩家常用的简称,拿简称查也可能查不到。
        """
        return lookup_relic(query)
