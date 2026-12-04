"""策略版本戳:「跑这局的代码版本」的取值源,在 recorder 写局终 summary 时点取值
(装配端只透传 runs 行里的戳,不重算;旧行无字段 = 版本未知)。
- ``code_commit``:主仓 git 短哈希(best-effort;非 git 环境/离线打包 = '')。
- ``registry_fingerprint``:决策注册表(cw_registry.DEFAULT_REGISTRY)内容指纹,
  asdict → JSON(sort_keys、set 排序)→ sha256 前 12 位;含未提交改动,不追 git 历史。
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from sr_od.application.currency_war.kernel.cw_registry import DEFAULT_REGISTRY


def _find_repo_root() -> Path:
    """仓库根定位:向上找含 ``pyproject.toml`` 的最近祖先,不依赖 cwd。
    找不到(非标准 checkout)退回 src 层 parents[4];此退路下 git 大概率失败,
    code_commit 按 best-effort 返回 '',不会串仓版本。
    """
    module_path = Path(__file__).resolve()
    for cand in module_path.parents:
        if (cand / 'pyproject.toml').is_file():
            return cand
    # 兜底:telemetry → currency_war → application → sr_od → src
    return module_path.parents[4]


#: 仓库根(模块相对定位,见 _find_repo_root;禁用 cwd 依赖——server/GUI
#: 的工作目录不可信)
_REPO_ROOT: Path = _find_repo_root()


def code_commit() -> str:
    """当前 checkout 的 git 短哈希(best-effort;失败/非 git = '')。"""
    try:
        r = subprocess.run(
            ['git', 'rev-parse', '--short', 'HEAD'],
            cwd=str(_REPO_ROOT), capture_output=True, text=True, timeout=5)
        if r.returncode == 0:
            return str(r.stdout).strip()
    except Exception:   # noqa: BLE001  观测 best-effort:版本戳失败不阻塞采集
        pass
    return ''


def _normalize(o: Any) -> Any:
    """递归规范化为可稳定 JSON 化的结构:dict 键 str 化(注册表有 tuple 键的映射)、
    dict/set 排序输出、dataclass 转 dict。dataclass 必须在此转:asdict 对 set
    字段只做整体 deepcopy 不递归成员,集合装数据类时不转会再次炸。
    """
    if is_dataclass(o) and not isinstance(o, type):
        return _normalize(asdict(o))
    if isinstance(o, dict):
        return {str(k): _normalize(v) for k, v in sorted(
            ((str(k), v) for k, v in o.items()), key=lambda kv: kv[0])}
    if isinstance(o, (set, frozenset)):
        # 规范化后集合元素可能是 dict/混合类型,原生 sorted 直接比较会 TypeError;
        # 先试原生排序(纯标量集合),不可比再退 JSON 串排序键(恒全序)。
        elems = [_normalize(x) for x in o]
        try:
            return sorted(elems)
        except TypeError:
            return sorted(elems, key=lambda x: json.dumps(
                x, sort_keys=True, ensure_ascii=False, default=repr))
    if isinstance(o, (list, tuple)):
        return [_normalize(x) for x in o]
    return o


def registry_fingerprint() -> str:
    """决策注册表内容指纹(sha256 前 12 位;注册表值变更即变)。
    终 dumps 挂 default=repr:_normalize 不识别的对象序列化为 repr 而非 TypeError
    ——调用点在局终写档且无异常保护,这里炸 = runs 行整行丢失。
    """
    payload = json.dumps(_normalize(asdict(DEFAULT_REGISTRY)),
                         sort_keys=True, ensure_ascii=False, default=repr)
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()[:12]
