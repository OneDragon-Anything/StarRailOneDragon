"""MCP 查询类工具的自解释文本渲染层。

约定（od-dev-write-backend skill §2.5 的扩展）：
- MCP 层面向 agent 消费：查询类工具直接返回自解释 markdown 文本，不保留
  JSON 形态。text 返回没有 schema 兜底，输出里每个数据必须由文本自身回答
  「是什么、哪个工具的哪个参数消费它」——与工具清单无关的数据不输出；
- 数据 ↔ 工具的关系说明按「一次一行」收拢在输出头部，明细行只留该行特有
  的信息，缺省值与样板语义不逐行重复；
- backend 方法保持结构化返回（框架内部消费不变），渲染只发生在 MCP 工具层；
  渲染层只处理成功数据，失败走异常通道（ScreenInfoError），不进渲染层；
- 每个工具配一个 ``render_xxx(result: dict) -> str``：输入是该工具结构化
  返回的纯数据 dict。
"""

#: 建档缺省识别阈值（``ScreenArea`` 构造缺省 / ``upsert_screen_area`` 入参缺省）：
#: 明细行不重复标注，收拢到输出头部说明；None 视同缺省
_DEFAULT_LCS_PERCENT = 0.5
_DEFAULT_TEMPLATE_THRESHOLD = 0.7


def _one_line(value: object) -> str:
    """值 → 单行文本：None/空 → 空串，换行折空格（游戏文案可能带换行）。"""
    if value is None:
        return ''
    return str(value).replace('\n', ' ')


def _render_area_line(area: dict) -> str:
    """单个 area → 一行自描述文本（不含行首 ``- ``），``区域名:属性段,…`` 形态。

    属性段序：id_mark（命中才标）、识别方式（OCR 找文案 / 模板比对路径，
    非缺省阈值就地标注 / 纯定位）、点击坐标（1080p 区域矩形 + 中心）、
    goto 跳转目标。区域名的语义与各段的全局解释由输出头部的关系说明承载。
    """
    parts: list[str] = []
    if area.get('id_mark'):
        parts.append('id_mark')
    text = _one_line(area.get('text'))
    template_id = _one_line(area.get('template_id'))
    if text:
        label = f'OCR 找「{text}」'
        lcs = area.get('lcs_percent')
        if lcs is not None and lcs != _DEFAULT_LCS_PERCENT:
            label += f'(相似度 {lcs})'
        parts.append(label)
    elif template_id:
        sub_dir = _one_line(area.get('template_sub_dir'))
        label = '模板比对 ' + (f'{sub_dir}/{template_id}' if sub_dir else template_id)
        threshold = area.get('template_match_threshold')
        if threshold is not None and threshold != _DEFAULT_TEMPLATE_THRESHOLD:
            label += f'(阈值 {threshold})'
        parts.append(label)
    else:
        parts.append('纯定位')
    rect: list[int] = area.get('pc_rect') or []
    if len(rect) == 4:
        center = ((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2)
        parts.append(f'区域[{rect[0]},{rect[1]},{rect[2]},{rect[3]}] 中心({center[0]},{center[1]})')
    goto: list[str] = area.get('goto_list') or []
    if goto:
        parts.append('点击后→' + '、'.join(goto))
    return f'{_one_line(area.get("area_name"))}:' + '，'.join(parts)


def render_screen_detail(result: dict) -> str:
    """``get_screen_detail`` 结构化返回 → 自解释 markdown。

    首行画面档概要；其后的关系说明行把输出数据与消费它的 MCP 工具一一挂钩
    （画面名 → ``goto_screen`` 目标与 ``get_screen_detail`` / ``upsert_screen_area``
    入参、区域中心 → ``click_game`` 坐标、识别配置 → ``analyze_screen`` 命中
    依据、可达名单 → ``goto_screen`` 目标），只在有内容时输出；最后每个区域
    一行（见 ``_render_area_line``），区域顺序保持建档原序。渲染层只处理
    成功数据——失败走异常通道（ScreenInfoError），不进本函数。
    """
    screen_name = result.get('screen_name')
    neighbors: list[str] = result.get('goto_neighbors') or []
    lines: list[str] = [
        f"# 画面档:{screen_name} · {result.get('area_count')} 个区域",
        '',
        f'- 「{screen_name}」是画面名:调用工具要填画面名时都填它，'
        'goto_screen 拿它当目标画面，'
        'get_screen_detail、upsert_screen_area、delete_screen_area、delete_screen 拿它找画面',
    ]

    coord_line = ('- 坐标都在统一的 1920×1080 坐标系里:「区域[左,上,右,下]」是建档时给区域划定的位置框，'
                  '对应 upsert_screen_area 的 pc_rect；'
                  '「中心(x,y)」是位置框的正中点，可以直接当 click_game 的 x、y')
    if result.get('pc_alt'):
        coord_line += '；本画面 pc_alt=true，在这个画面上点击要先按住 Alt 键，调 click_game 时 pc_alt 传 true'
    lines.append(coord_line)

    lines.append(
        '- 识别方式写的是 analyze_screen 怎么认这个区域；带 id_mark 的行是标志区域，'
        '标志区域全部在画面上找到，这个画面才算被认出(analyze_screen 返回的 is_precise 为 true 靠它)；'
        '「纯定位」是这个区域既没有期望文字也没有图标模板，analyze_screen 不认它，一条龙直接点它的中心')
    lines.append(
        f'- 相似度和阈值只在不是默认值时才写出来:文字区域的相似度默认 {_DEFAULT_LCS_PERCENT}，'
        f'图标区域的阈值默认 {_DEFAULT_TEMPLATE_THRESHOLD}，没写就是默认值')
    if neighbors:
        lines.append(
            f'- 能走到的画面(从这个画面沿着各区域的跳转清单一路点过去能到的画面，'
            f'可以要点好几次才到；共 {len(neighbors)} 个，名字都是画面名，可以当 goto_screen 的目标):'
            f'{"、".join(neighbors)}')
    lines.append('')

    areas: list[dict] = result.get('areas') or []
    if not areas:
        lines.append('(这个画面还没有任何区域)')
        return '\n'.join(lines)
    for area in areas:
        lines.append('- ' + _render_area_line(area))
    return '\n'.join(lines)
