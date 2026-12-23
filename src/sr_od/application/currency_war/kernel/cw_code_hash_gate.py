"""起局前置码哈希结构闸:比对「当前工作树文件内容」与「git HEAD 内容」,工作树 ≠ HEAD 即拒绝起局。
以 sys.modules 中 currency_war 前缀已加载模块的文件集合近似「server 实际使用的码面」;
延迟加载模块起局时刻不在 sys.modules(实测覆盖 ≈43% 包文件),闸是纪律防线不是完备机制。
可经 CurrencyWarConfig.code_hash_gate 配置关闭(缺省开)。
git 不可用(含 git 二进制缺失)按 fail-closed 拦截:git 缺失 = 起局被拒,git 是起局硬依赖。
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from one_dragon.utils.file_utils import get_project_root

# 闸适用范围:currency_war 应用模块前缀(sys.modules 过滤用)
MODULE_PREFIX: str = 'sr_od.application.currency_war'

# 豁免条目 = 仓库根相对的完整路径,非后缀匹配(endswith 会让同尾缀路径静默漏扫)
DEFAULT_EXEMPTION_PATHS: tuple[str, ...] = ()

# 不一致类别
_KIND_MODIFIED = 'modified'  # 在 HEAD 中但工作树内容不同
_KIND_UNTRACKED = 'untracked'  # HEAD 中不存在(新文件)
_KIND_MISSING_ON_DISK = 'missing_on_disk'  # 已加载但盘上已被删(码只存在于进程内存)


@dataclass
class GateResult:
    """闸判定结果。ok=True 放行;False 时 mismatches 列出不一致码面。"""

    ok: bool
    scanned: int = 0
    mismatches: list[dict[str, str]] = field(default_factory=list)
    reason: str = ''


def collect_currency_war_module_files() -> list[Path]:
    """从 sys.modules 收集 currency_war 前缀已加载模块的文件集合(去重稳定序)。"""
    files: set[Path] = set()
    for name, mod in list(sys.modules.items()):
        if not name.startswith(MODULE_PREFIX):
            continue
        f = getattr(mod, '__file__', None)
        if f:
            files.add(Path(f).resolve())
    return sorted(files)


def default_head_reader(repo_root: Path, rel: str) -> bytes | None:
    """读 git HEAD 中 rel 路径的原始内容;不在 HEAD 返回 None;git 故障(含 git 二进制缺失)统一抛 RuntimeError。"""
    try:
        # LC_ALL=C 固定 git 报文为英文:下面的 untracked 判据按英文报文子串匹配,
        # 非英文 locale 会失配,合法新文件会被硬拦
        _env = dict(os.environ)
        _env['LC_ALL'] = 'C'
        proc = subprocess.run(
            ['git', '-C', str(repo_root), 'show', f'HEAD:{rel}'],
            capture_output=True,
            env=_env,
        )
    except OSError as e:
        raise RuntimeError(f'git 不可用:{e}') from e
    if proc.returncode == 0:
        return proc.stdout
    # untracked 判定:git 对「HEAD 中无此路径」的报文有两种形态,公共子串
    # "in 'HEAD'" 同判;只有 rc=128 且报文指认 HEAD 内缺失才算新文件,
    # 其余返回码按 git 故障抛 RuntimeError 拦截(闸宁可错拦不放行)
    if proc.returncode == 128 and b"in 'HEAD'" in (proc.stderr or b''):
        return None
    raise RuntimeError(f'git show HEAD:{rel} 失败 rc={proc.returncode}: {(proc.stderr or b"")[:200]!r}')


def check_workspace_matches_head(
    module_files: list[Path] | None = None,
    repo_root: Path | None = None,
    head_reader: Callable[[Path, str], bytes | None] | None = None,
    exemption_paths: tuple[str, ...] = DEFAULT_EXEMPTION_PATHS,
) -> GateResult:
    """比对工作树内容与 git HEAD;不一致=拒绝起局。

    参数均可注入以便测试:module_files=None 时从 sys.modules 收集;
    repo_root=None 时取项目根;head_reader=None 时用真实 git。
    """
    root = repo_root if repo_root is not None else get_project_root()
    reader = head_reader if head_reader is not None else default_head_reader
    files = module_files if module_files is not None else collect_currency_war_module_files()

    mismatches: list[dict[str, str]] = []
    scanned = 0
    for f in files:
        try:
            rel = f.relative_to(root).as_posix()
        except ValueError:
            # 模块文件不在项目根下(安装态/缓存路径):不在「工作树 vs HEAD」比对范围,跳过但计入已扫
            scanned += 1
            continue
        if rel in exemption_paths:
            continue
        scanned += 1
        try:
            head = reader(root, rel)
        except (RuntimeError, OSError) as e:
            # 自定义 reader 抛的文件系统级异常同样按 git 不可用处理——无法比对就拦,不放行
            return GateResult(ok=False, scanned=scanned,
                              reason=f'git 不可用无法比对(fail-closed):{e}')
        try:
            disk_sha = _sha(_normalize_eol(f.read_bytes()))
        except OSError:
            # 盘上被删:进程内存是唯一副本,盘上已没有即将运行的码,按不一致拦
            mismatches.append({'path': rel, 'kind': _KIND_MISSING_ON_DISK})
            continue
        if head is None:
            mismatches.append({'path': rel, 'kind': _KIND_UNTRACKED})
        elif _sha(_normalize_eol(head)) != disk_sha:
            mismatches.append({'path': rel, 'kind': _KIND_MODIFIED})
    if mismatches:
        return GateResult(ok=False, scanned=scanned, mismatches=mismatches,
                          reason=f'工作树与 HEAD 不一致 {len(mismatches)} 个文件')
    return GateResult(ok=True, scanned=scanned)


def _normalize_eol(b: bytes) -> bytes:
    """CRLF→LF 归一后再哈希:Windows checkout(core.autocrlf)下盘上 CRLF、HEAD blob LF 是稳态而非编辑,
    raw 字节比对会对洁净树全量假阳性。纯换行差异不算改动,换行之外的任何字节差照拦。
    """
    return b.replace(b'\r\n', b'\n')


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()
