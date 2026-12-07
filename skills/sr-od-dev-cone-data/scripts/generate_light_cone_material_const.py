"""生成光锥晋阶材料使用表(BWIKI 一览页快照 → assets/game_data/light_cone/light_cone_materials.json)。

数据源:BWIKI「光锥晋阶材料一览」页(https://wiki.biligame.com/sr/光锥晋阶材料一览),
表格为「材料 → 使用该材料的光锥清单」反查形态(命途材料表 + 敌方掉落材料表)。
输入 = 本地缓存的页面 HTML(.debug/temp/,EdgeOne 反爬下重拉需浏览器级请求)。

版本更新后重跑刷新(数据块禁手改)。
"""
import json
import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]  # 仓库根（scripts 上三级）
CACHE_HTML = PROJECT_ROOT / '.debug' / 'temp' / 'bwiki_lc_materials.html'
OUT_PATH = PROJECT_ROOT / 'assets' / 'game_data' / 'light_cone' / 'light_cone_materials.json'


def parse_reverse_table(html: str) -> dict[str, list[str]]:
    """解析一览页的全部表格 → {材料名: [光锥名(去重保序)]}。"""
    usage: dict[str, list[str]] = {}
    tables = re.findall(r'<table.*?</table>', html, re.S)
    for table in tables:
        for row in re.findall(r'<tr.*?</tr>', table, re.S):
            cells = re.findall(r'<t[dh].*?>(.*?)</t[dh]>', row, re.S)
            if len(cells) < 2:
                continue
            material_names = re.findall(r'title="([^"]+)"', cells[0])
            if not material_names:
                continue  # 表头行
            material = material_names[0].strip()
            cones: list[str] = []
            for title in re.findall(r'title="([^"]+)"', cells[1]):
                name = title.strip()
                if name and name != material and name not in cones:
                    cones.append(name)
            if cones:
                usage[material] = cones
    return usage


def main() -> None:
    html = CACHE_HTML.read_text(encoding='utf-8')
    usage = parse_reverse_table(html)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT_PATH, 'w', encoding='utf-8', newline='\n') as f:
        f.write(json.dumps(usage, ensure_ascii=False, indent=2) + '\n')
    print(f'已生成 {OUT_PATH} ({len(usage)} 种材料)')


if __name__ == '__main__':
    main()
