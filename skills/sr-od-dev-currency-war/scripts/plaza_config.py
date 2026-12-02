"""plaza 官方配置快照的公共取数(同目录各生成器共用)。

``latest_config`` 是「缓存目录里哪份 config 最新」的唯一实现——版本号必须按
数值比较,禁文件名字符串排序(``v4.10`` 词序小于 ``v4.7`` 的陷阱,
gen_equip_registry 重跑实证过)。生成器消费版本号一律经本模块取 config,
不各自再写 glob + sorted。
"""
from __future__ import annotations

import re
from pathlib import Path

_CONFIG_NAME_RE = re.compile(r"config_v(\d+(?:\.\d+)*)\.json")


def latest_config(plaza_dir: Path) -> Path:
    """plaza 缓存目录里版本最新的 ``config_v*.json``(按数值版序取最大)。"""
    candidates: list[tuple[tuple[int, ...], Path]] = []
    for p in plaza_dir.glob("config_v*.json"):
        m = _CONFIG_NAME_RE.fullmatch(p.name)
        if m:
            candidates.append((tuple(int(x) for x in m.group(1).split(".")), p))
    if not candidates:
        raise FileNotFoundError(f"{plaza_dir} 下无 config_v*.json 快照,先跑 plaza_fetch.py config")
    return max(candidates, key=lambda pair: pair[0])[1]
