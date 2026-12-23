"""官方 wiki 词条与 BWIKI 页面的解析函数，全部是纯函数，只依赖标准库。

官方详情按「模块名 + 组件标识」找组件（character_rich 在光锥推荐等三个模块里也出现，
不能按位置取第一个）；「模块或组件不存在」返回 None，不算结构异常；其余结构异常
（解码失败、类型不符、取不到键）一律转成 WikiParseError，不让 KeyError、TypeError、
json.JSONDecodeError 之类漏出去。两个网页解析沿用正则，不换 HTML 解析器。
"""
import json
import re

_TAG_RE = re.compile(r'<[^>]+>')
_EIDOLON_NAME_RE = re.compile(r'【([1-6])】([^<]+)')

_STAGE_NAME_RE = re.compile(r'^\d+级晋阶$')

_TABLE_RE = re.compile(r'<table.*?</table>', re.S)
_TR_RE = re.compile(r'<tr.*?</tr>', re.S)
_TH_RE = re.compile(r'<th>(.*?)</th>', re.S)
_TD_RE = re.compile(r'<td.*?</td>', re.S)
_TAG_WS_RE = re.compile(r'<[^>]+>|\s+')
_CHUNK_TITLE_RE = re.compile(r'title="([^"]+)"')
_CHUNK_AMOUNT_RE = re.compile(r'<div>([\d,]+)</div>')
_BWIKI_ANCHOR_RE = re.compile(r'id="技能晋阶材料"')
_IMG_ALT_RE = re.compile(r'alt="([^"]+)"')


class WikiParseError(Exception):
    """官方 wiki 词条解析不了的异常；文案自带「米游社官方 wiki 词条解析不了：」开头。"""


def strip_html(html: str) -> str:
    """HTML → 纯文本（剥标签 + 转行，去空行）。表格单元格/标题边界转换行——
    星魂 richText 的名称与效果分属相邻 td，不转行会粘连成一段无法分段。"""
    text = html.replace('</p>', '\n').replace('<br>', '\n').replace('<br/>', '\n').replace('<br />', '\n')
    for boundary in ('</h3>', '</td>', '</tr>'):
        text = text.replace(boundary, '\n')
    text = _TAG_RE.sub('', text)
    lines = [line.strip() for line in text.splitlines()]
    return '\n'.join(line for line in lines if line)


def detail_title(detail: dict) -> str:
    """官方详情的词条标题（data.content.title，去首尾空白）。"""
    return str(((detail.get('data') or {}).get('content') or {}).get('title') or '').strip()


def detail_avatar_id(detail: dict) -> int | None:
    """官方详情里的游戏内部角色编号（`data.content.rpg_new_tmp_content.base.userInfo.avatarId`，从详情顶层算起）；空、"0"、转不了都是 None。"""
    rpg = ((detail.get('data') or {}).get('content') or {}).get('rpg_new_tmp_content')
    base = ((rpg or {}).get('base') or {}).get('userInfo') or {}
    raw = base.get('avatarId')
    try:
        value = int(str(raw))
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def detail_is_shell(detail: dict) -> bool:
    """没有 rpg_new_tmp_content、或它的 modules 不是非空列表时为真（词条还没做完的空壳）。"""
    rpg = ((detail.get('data') or {}).get('content') or {}).get('rpg_new_tmp_content')
    if not isinstance(rpg, dict):
        return True
    modules = rpg.get('modules')
    return not (isinstance(modules, list) and modules)


def trace_is_forward(detail: dict) -> bool:
    """行迹模块名以「角色行迹」开头、又不等于「角色行迹」时为真（前瞻词条的标记）。"""
    rpg = ((detail.get('data') or {}).get('content') or {}).get('rpg_new_tmp_content')
    for module in (rpg or {}).get('modules') or []:
        name = module.get('name') if isinstance(module, dict) else None
        if isinstance(name, str) and name.startswith('角色行迹') and name != '角色行迹':
            return True
    return False


def _modules(detail: dict) -> list:
    rpg = ((detail.get('data') or {}).get('content') or {}).get('rpg_new_tmp_content')
    return (rpg or {}).get('modules') or []


def _structure_error(detail: dict, where: str) -> WikiParseError:
    title = detail_title(detail)
    return WikiParseError(
        f'米游社官方 wiki 词条解析不了：词条「{title}」的结构和约定对不上（{where}）')


def _find_component(detail: dict, module_name: str, component_id: str) -> dict | None:
    """在官方详情里按模块名与组件标识找组件并解码 data；找不到返回 None。"""
    try:
        for module in _modules(detail):
            if not isinstance(module, dict) or module.get('name') != module_name:
                continue
            for comp in module.get('components') or []:
                if not isinstance(comp, dict) or comp.get('componentId') != component_id:
                    continue
                data_text = comp.get('data')
                if not isinstance(data_text, str):
                    raise _structure_error(detail, f'「{module_name}」组件的 data 不是字符串')
                try:
                    payload = json.loads(data_text)
                except ValueError as exc:
                    raise _structure_error(
                        detail, f'「{module_name}」组件的 data 不是合法 JSON') from exc
                if not isinstance(payload, dict):
                    raise _structure_error(
                        detail, f'「{module_name}」组件的 data 解码后不是对象')
                return payload
        return None
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise _structure_error(detail, f'「{module_name}」模块或组件的结构') from exc


def find_traces(detail: dict) -> list[dict] | None:
    """官方详情 → 行迹列表（每条 {tag, name, max_level, max_values, desc}，tableData 末行
    是满级）；没有「角色行迹」模块或 trace_graph 组件时 None。"""
    payload = _find_component(detail, '角色行迹', 'trace_graph')
    if payload is None:
        return None
    try:
        points = payload.get('points')
        if not isinstance(points, list):
            raise _structure_error(detail, '行迹组件的 points 不是列表')
        traces: list[dict] = []
        for point in points:
            if not (point.get('tag') or '').strip() and not (point.get('name') or '').strip():
                continue  # wiki 表格空行/装饰点，无语义
            table = point.get('tableData') or {}
            if not isinstance(table, dict):
                raise _structure_error(detail, '行迹表格的 tableData 不是字典')
            rows = table.get('rows') or []
            max_level = ''
            max_values: list[str] = []
            if isinstance(rows, list) and rows:
                last_row = rows[-1]  # 末行 = 满级（表按等级升序）
                if isinstance(last_row, list) and last_row:
                    max_level = str(last_row[0]) if last_row[0] is not None else ''
                    max_values = [str(v) for v in last_row[1:]]
            desc_parts = []
            for sub in point.get('subList') or []:
                if not isinstance(sub, dict):
                    continue
                desc = strip_html(sub.get('subDesc') or '')
                if desc:
                    desc_parts.append(desc)
            traces.append({
                'tag': point.get('tag') or '',
                'name': point.get('name') or '',
                'max_level': max_level,
                'max_values': max_values,
                'desc': '\n'.join(desc_parts),
            })
        return traces
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise _structure_error(detail, '「角色行迹」组件的数据') from exc


def find_eidolons(detail: dict) -> list[dict] | None:
    """官方详情 → 星魂列表（每条 {pos, name, desc}，pos 是 1 到 6）；
    没有「角色星魂」模块或 character_rich 组件时 None。"""
    payload = _find_component(detail, '角色星魂', 'character_rich')
    if payload is None:
        return None
    try:
        text = strip_html(payload.get('richText') or '')
        eidolons: list[dict] = []
        current: dict | None = None
        for line in text.splitlines():
            m = _EIDOLON_NAME_RE.search(line)
            if m:
                if current is not None:
                    eidolons.append(current)
                current = {'pos': int(m.group(1)), 'name': m.group(2).strip(), 'desc': ''}
                rest = line[m.end():].strip()
                if rest:
                    current['desc'] = rest
            elif current is not None:
                current['desc'] = (current['desc'] + '\n' + line).strip()
        if current is not None:
            eidolons.append(current)
        return eidolons
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise _structure_error(detail, '「角色星魂」组件的数据') from exc


def find_ascension(detail: dict) -> dict[str, dict[str, int]] | None:
    """官方详情 → 段名到「材料名到数量」（段名形如「30级晋阶」）；没有「角色晋阶」组件、
    或没有任何带材料的段时 None。"""
    payload = _find_component(detail, '角色晋阶', 'role_ascension')
    if payload is None:
        return None
    try:
        stages: dict[str, dict[str, int]] = {}
        for tab in payload.get('list') or []:
            name = str(tab.get('tabName') or '').strip()
            if not _STAGE_NAME_RE.match(name):
                continue  # 总量表/纯属性表跳过，只留分段
            mats: dict[str, int] = {}
            for mat in tab.get('materials') or []:
                mat_name = str(mat.get('title') or '').strip()
                amount_raw = str(mat.get('amount') or '0').replace(',', '')
                if not mat_name:
                    continue
                try:
                    mats[mat_name] = int(amount_raw)
                except ValueError:
                    continue
            if mats:
                stages[name] = mats
        return stages or None
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise _structure_error(detail, '「角色晋阶」组件的数据') from exc


def parse_bwiki_trace_materials(html: str) -> list[str]:
    """BWIKI 角色页 → 「技能晋阶材料」主表的材料名列表（img alt，保序去重）；
    找不到表时是空列表。"""
    anchors = [m.start() for m in _BWIKI_ANCHOR_RE.finditer(html)]
    if not anchors:
        return []
    seg = html[anchors[-1]: anchors[-1] + 30000]
    tables = _TABLE_RE.findall(seg)
    if not tables:
        return []
    names: list[str] = []
    for m in _IMG_ALT_RE.finditer(tables[0]):
        name = m.group(1).strip()
        if name and '.png' not in name and name not in names:
            names.append(name)
    return names


def parse_bwiki_cone_ascension(html: str) -> dict[str, dict[str, int]] | None:
    """BWIKI 光锥页 → 段名到「材料名到数量」（只看含 cailiaoxiao 的表）；页里
    没有任何带材料的段时 None。"""
    stages: dict[str, dict[str, int]] = {}
    for table in _TABLE_RE.findall(html):
        if 'cailiaoxiao' not in table:
            continue
        pending_stages: list[str] = []
        for row in _TR_RE.findall(table):
            ths = _TH_RE.findall(row)
            if ths:
                pending_stages = [_TAG_WS_RE.sub('', t) for t in ths]
                continue
            cells = _TD_RE.findall(row)
            # 容错取短边：个别行阶段格/材料格错位时宁缺勿错
            for stage, cell in zip(pending_stages, cells, strict=False):
                if stage == '总计':
                    continue  # 表尾汇总行不是晋阶段，计入会让总量翻倍
                mats: dict[str, int] = {}
                for chunk in cell.split('class="cailiaoxiao"')[1:]:
                    tm = _CHUNK_TITLE_RE.search(chunk)
                    cm = _CHUNK_AMOUNT_RE.search(chunk)
                    if tm and cm:
                        mats[tm.group(1)] = int(cm.group(1).replace(',', ''))
                if mats:
                    stages[stage] = mats
    return stages or None
