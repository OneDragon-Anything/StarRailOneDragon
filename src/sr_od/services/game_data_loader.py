import json
from pathlib import Path
from typing import Any

from one_dragon.utils import os_utils


def load_game_data(*relative_parts: str, data_dir: Path | None = None) -> Any:
    """
    读一份放在 assets/game_data 下的游戏数据文件，返回解析后的对象。

    文件不存在时抛 FileNotFoundError，内容不是合法 JSON 时抛 ValueError。两种情况都不返回空数据。

    Args:
        relative_parts: 相对 assets/game_data 的路径，可以分段传，如 'light_cone', 'light_cones.json'
        data_dir: 数据根目录。不传时用工作目录下的 assets/game_data
    """
    # 不能用 os_utils.get_path_under_work_dir 拼这个路径：它会对每一级不存在的路径建目录，把文件名也建成目录。
    base_dir = Path(os_utils.get_work_dir()) / 'assets' / 'game_data' if data_dir is None else data_dir
    path = base_dir.joinpath(*relative_parts)
    with open(path, 'rb') as file:
        content = file.read()
    try:
        return json.loads(content)
    except ValueError as e:
        raise ValueError(f'游戏数据文件不是合法的 JSON: {path} ({e})') from e
