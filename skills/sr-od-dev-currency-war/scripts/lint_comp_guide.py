"""阵容攻略的写法检查:对着写法规范里不用判断、看字面就能查的规矩,把攻略文件过一遍,列出哪一行违反了哪条。

为什么要脚本:这类规矩(不该出现的词、表的栏数、标题、篇首)靠写的人记是靠不住的,漏了也没人知道。
交给脚本,「写阵容攻略的流程」里「核对」那一步先跑它。
要判断的规矩它不查:一句话换成别的阵容还成不成立、影响大不大,这些仍然对着规范自己过。

用法:
    uv run python skills/sr-od-dev-currency-war/scripts/lint_comp_guide.py            # 查全部攻略
    uv run python skills/sr-od-dev-currency-war/scripts/lint_comp_guide.py <文件> ...  # 只查这几篇

输出每条「文件:行号: 说明」,最后报每篇几条;有一条不过,退出码就是 1。

查什么(规矩的单一源 = 玩家 skill 的 design/阵容攻略怎么写.md,这里只是它的机器读法):
    1. 不该出现的词(第 5.3 节「每句话怎么写」):俗称、也叫、又叫、外号、帖、作者、实测、考证、样本、
       证据、来历、原文来自、查不到;必读文档里有正式叫法的用词只能用正式叫法(「简易装备」,不写「基础装备」「基础件」)
    2. 六章的标题和先后(第 1.6 节「固定结构」)
    3. 篇首(第 1.6 节、第 1.8 节):版本基准、使用占比(只写占比,不带帖数)、目录(照抄各章标题)三行;「依据」这类多出来的行
    4. 第 3 章的小节标题只能是七种;主角光环不在这里,在最后一章(第 2.4 节)
    5. 站位表三行两栏:前台、后台、两边都能站(第 2.4 节)
    6. 最后一章的表(第 3.3 节):四栏,只有投资环境、投资策略、主角光环、敌方词缀四种,「关系」只用规定的写法
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

COMPS_DIR = Path(__file__).resolve().parents[2] / 'sr-od-currency-war' / 'references' / 'comps'

FORBIDDEN_WORDS: tuple[str, ...] = (
    '俗称', '也叫', '又叫', '外号', '帖', '作者', '实测', '考证', '样本', '证据', '来历', '原文来自', '查不到',
    '基础装备', '基础件',
)

# 六章的标题。第 2 章的标题写实际的套数。
CHAPTER_TITLES: tuple[re.Pattern[str], ...] = (
    re.compile(r'## 1\. 构筑思路$'),
    re.compile(r'## 2\. 终局组合（[一两三]套）$'),
    re.compile(r'## 3\. 这一局怎么打$'),
    re.compile(r'## 4\. 对这个阵容有特殊好处的星徽$'),
    re.compile(r'## 5\. 手动战斗的可提升点$'),
    re.compile(r'## 6\. 对这个阵容有利、有害的东西$'),
)

# 第 3 章的小节标题。第二个是「<角色的名字>追到 3 星」或者「<角色的名字>不用追 3 星」。
SECTION3_TITLES: tuple[re.Pattern[str], ...] = (
    re.compile(r'^各阶段上谁$'),
    re.compile(r'^.+?(追到 3 星|不用追 3 星)$'),
    re.compile(r'^商店要到几级$'),
    re.compile(r'^站位$'),
    re.compile(r'^队友的星级$'),
    re.compile(r'^装备先给谁$'),
    re.compile(r'^羁绊凑到几档$'),
)

# 第 3 章「这一局怎么打」在 CHAPTER_TITLES 里的下标;它的小节标题和站位表都按这个下标找。
CHAPTER_PLAY = 2

POSITION_ROWS: tuple[str, ...] = ('前台', '后台', '两边都能站')

TABLE_HEADER: tuple[str, ...] = ('种类', '名字', '关系', '原因')
RELATION_OPTION: tuple[str, ...] = ('没有它就不建议玩这个阵容', '有它更强', '有它别玩', '有它变弱')
RELATION_AFFIX: tuple[str, ...] = ('有它别玩', '有它变弱', '有它更强')
# 表里允许的「种类」和它对应的「关系」写法。
TABLE_KINDS: dict[str, tuple[str, ...]] = {
    '投资环境': RELATION_OPTION,
    '投资策略': RELATION_OPTION,
    '主角光环': RELATION_OPTION,
    '敌方词缀': RELATION_AFFIX,
}

SHARE_LINE = re.compile(r'^>?\s*使用占比[：:].+约 ?\d+(?:\.\d+)?%。$')


class Section:
    """一级章节(「## 」开头的行)。line 是标题所在行号(1 基),start、end 是正文行号范围(1 基、左闭右开)。"""

    def __init__(self, line: int, title: str, start: int, end: int) -> None:
        self.line: int = line
        self.title: str = title
        self.start: int = start
        self.end: int = end


def strip_quote(line: str) -> str:
    """去掉引用块的前缀「> 」,篇首三行有的攻略写在引用块里。"""
    return line[2:] if line.startswith('> ') else line.lstrip('>').lstrip()


def cells_of(line: str) -> list[str]:
    """表的一行切成格子,两头的竖线不算。"""
    return [cell.strip() for cell in line.strip().strip('|').split('|')]


def is_separator(line: str) -> bool:
    """表的第二行(「| --- | --- |」)。"""
    parts = cells_of(line)
    return bool(parts) and all(re.fullmatch(r'-+', part) for part in parts)


def split_sections(lines: list[str]) -> list[Section]:
    """按一级章节切开。行号都是 1 基。"""
    heads: list[tuple[int, str]] = [(i + 1, text) for i, text in enumerate(lines) if text.startswith('## ')]
    sections: list[Section] = []
    for idx, (line, title) in enumerate(heads):
        end = heads[idx + 1][0] - 1 if idx + 1 < len(heads) else len(lines)
        sections.append(Section(line, title, line + 1, end + 1))
    return sections


def check_forbidden_words(lines: list[str]) -> list[tuple[int, str]]:
    """篇首「使用占比」那一行不查:规范给它的写法本身就带着「攻略帖」三个字。"""
    out: list[tuple[int, str]] = []
    for i, text in enumerate(lines, start=1):
        if strip_quote(text).startswith('使用占比'):
            continue
        for word in FORBIDDEN_WORDS:
            if word in text:
                out.append((i, f'出现了不该写的词「{word}」'))
    return out


def check_chapters(sections: list[Section]) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for idx, pattern in enumerate(CHAPTER_TITLES):
        if idx >= len(sections):
            out.append((1, f'缺第 {idx + 1} 章'))
        elif not pattern.fullmatch(sections[idx].title):
            out.append((sections[idx].line, f'第 {idx + 1} 章的标题不对:「{sections[idx].title}」'))
    if len(sections) > len(CHAPTER_TITLES):
        extra = sections[len(CHAPTER_TITLES)]
        out.append((extra.line, f'第 {len(CHAPTER_TITLES)} 章后面多了一章「{extra.title}」'))
    return out


def check_front_matter(lines: list[str], sections: list[Section]) -> list[tuple[int, str]]:
    """篇首 = 第一个一级章节以前。只留版本基准、使用占比、目录三行,目录照抄各章标题。"""
    out: list[tuple[int, str]] = []
    end = sections[0].line - 1 if sections else len(lines)
    head: list[tuple[int, str]] = [(i + 1, strip_quote(text)) for i, text in enumerate(lines[:end])]
    head = [(i, text) for i, text in head if text.strip() and not text.startswith('# ')]
    if not any(text.startswith('版本基准') for _, text in head):
        out.append((1, '篇首缺「版本基准」一行'))
    share = [(i, text) for i, text in head if text.startswith('使用占比')]
    if not share:
        out.append((1, '篇首缺「使用占比」一行'))
    else:
        line, text = share[0]
        if not SHARE_LINE.fullmatch(text):
            out.append((line, '「使用占比」只写占比,写成「使用占比:…的约 X%。」'))
        elif '篇' in text:
            out.append((line, '「使用占比」不写篇数、帖数'))
    # 目录照抄各章标题,只把「1. 」写成「1 」。
    expected = ' / '.join(re.sub(r'^## (\d+)\. ', r'\1 ', sec.title) for sec in sections)
    toc = [(i, text) for i, text in head if text.startswith('目录')]
    if not toc:
        out.append((1, '篇首缺「目录」一行'))
    elif re.sub(r'^目录[：:]', '', toc[0][1]) != expected:
        out.append((toc[0][0], f'「目录」要照抄各章标题,用「 / 」连成一行,现在是「{toc[0][1]}」'))
    for i, text in head:
        if text.startswith('依据'):
            out.append((i, '篇首多了一行「依据」:篇首只留版本基准、使用占比、目录三行'))
    return out


def check_section3(lines: list[str], sections: list[Section]) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    if len(sections) <= CHAPTER_PLAY:
        return out
    sec = sections[CHAPTER_PLAY]
    for i in range(sec.start, sec.end):
        text = lines[i - 1]
        if not text.startswith('### 3.'):
            continue
        title = text[len('### 3.'):].strip()
        title = re.sub(r'^\d+\s*', '', title)
        if not any(pattern.fullmatch(title) for pattern in SECTION3_TITLES):
            out.append((i, f'第 3 章的小节标题只能是七种,现在是「{title}」'))
    return out


def check_position_table(lines: list[str], sections: list[Section]) -> list[tuple[int, str]]:
    """站位表:两栏,正文正好三行,先后是前台、后台、两边都能站。"""
    out: list[tuple[int, str]] = []
    if len(sections) <= CHAPTER_PLAY:
        return out
    sec = sections[CHAPTER_PLAY]
    heads = [i for i in range(sec.start, sec.end) if lines[i - 1].startswith('### 3.') and lines[i - 1].endswith('站位')]
    if not heads:
        out.append((sec.line, '第 3 章缺「站位」小节'))
        return out
    start = heads[0] + 1
    end = sec.end
    later = [i for i in range(start, end) if lines[i - 1].startswith('### ')]
    if later:
        end = later[0]
    rows = [(i, cells_of(lines[i - 1])) for i in range(start, end) if lines[i - 1].strip().startswith('|')]
    if not rows:
        out.append((start, '「站位」小节里没有表'))
        return out
    header = rows[0][1]
    if header != ['站位', '角色']:
        out.append((rows[0][0], f'站位表的表头应是「站位 | 角色」,现在是「{header}」'))
    body = [(i, cells) for i, cells in rows[1:] if not is_separator(lines[i - 1])]
    got = [cells[0] if cells else '' for _, cells in body]
    if got != list(POSITION_ROWS):
        out.append((body[0][0] if body else start, f'站位表的正文应是三行「{POSITION_ROWS}」,现在是「{got}」'))
    for i, cells in body:
        if len(cells) != 2:
            out.append((i, f'站位表两栏,这一行有 {len(cells)} 栏'))
    return out


def check_last_table(lines: list[str], sections: list[Section]) -> list[tuple[int, str]]:
    """最后一章的表:四栏、四种、「关系」按规定。"""
    out: list[tuple[int, str]] = []
    if len(sections) < len(CHAPTER_TITLES):
        return out
    sec = sections[-1]
    rows = [(i, cells_of(lines[i - 1])) for i in range(sec.start, sec.end) if lines[i - 1].strip().startswith('|')]
    if not rows:
        out.append((sec.line, '最后一章没有表'))
        return out
    header = rows[0][1]
    if header != list(TABLE_HEADER):
        out.append((rows[0][0], f'最后一章的表头应是「{TABLE_HEADER}」,现在是「{header}」(四栏,没有「时期」)'))
    for i, cells in rows[1:]:
        if is_separator(lines[i - 1]):
            continue
        if len(cells) != len(TABLE_HEADER):
            out.append((i, f'最后一章的表四栏,这一行有 {len(cells)} 栏'))
            continue
        kind, _, relation, _ = cells
        allowed = TABLE_KINDS.get(kind)
        if allowed is None:
            out.append((i, f'最后一章的表只收投资环境、投资策略、主角光环、敌方词缀,这一行是「{kind}」'))
        elif relation not in allowed:
            out.append((i, f'「关系」一栏的「{relation}」不是规定的写法(「{kind}」只能写:{allowed})'))
    return out


def lint_lines(lines: list[str]) -> list[tuple[int, str]]:
    """一篇攻略的全部检查,结果按行号排。"""
    sections = split_sections(lines)
    found: list[tuple[int, str]] = []
    found += check_forbidden_words(lines)
    found += check_chapters(sections)
    found += check_front_matter(lines, sections)
    found += check_section3(lines, sections)
    found += check_position_table(lines, sections)
    found += check_last_table(lines, sections)
    return sorted(found)


def lint_file(path: Path) -> list[tuple[int, str]]:
    return lint_lines(path.read_text(encoding='utf-8').splitlines())


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    paths = [Path(arg) for arg in argv[1:]] or sorted(COMPS_DIR.glob('*.md'))
    total = 0
    for path in paths:
        found = lint_file(path)
        for line, message in found:
            print(f'{path.name}:{line}: {message}')
        print(f'{path.name}: {len(found)} 条')
        total += len(found)
    print(f'一共 {len(paths)} 篇,{total} 条')
    return 1 if total else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
