"""官方 wiki（米游社）详情接口与 BWIKI 页面的取数与本地缓存。

查询链路的最底层：上层查询模块经本模块拿官方详情与 BWIKI 页面，本模块负责按需取数、
进程内与磁盘两层缓存、取数失败时回退旧数据。取不到又没有任何旧缓存的条目，在
STALE_RETRY_SECONDS 之内不再发请求，直接报错。

失败分两类，分界线只有一条：等一等可能会好的失败回退旧缓存，改代码才会好的失败直接
报错。BWIKI 页面地址回 HTTP 404 不算失败：数据源里没有这项数据，抛
WikiPageNotFoundError 给上层当「没有这一页」处理。
"""

import contextlib
import json
import os
import threading
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import requests

from one_dragon.utils.log_utils import log

DETAIL_URL = (
    'https://act-api-takumi-static.mihoyo.com/common/blackboard/sr_wiki/v1/'
    'content/info?app_sn=sr_wiki&content_id={content_id}&lang=zh-cn'
)

BWIKI_BASE_URL = 'https://wiki.biligame.com/sr/'

DEFAULT_HEADERS: dict[str, str] = {
    'User-Agent': (
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
        '(KHTML, like Gecko) Chrome/131.0 Safari/537.36'
    ),
}
"""每个请求都带的请求头。线上实测只带 User-Agent 就能用。"""

MIN_REQUEST_INTERVAL_SECONDS = 1.0
"""两次请求之间的最小间隔（秒）。两个数据源共用一个取数器，取偏保守的一秒。"""

REQUEST_TIMEOUT_SECONDS = (3, 8)
"""requests 的超时：(连接 3 秒, 读 8 秒)。读超时按相邻两次收到数据算，慢速滴流的响应不受它约束。"""

CACHE_TTL_SECONDS = 24 * 60 * 60
"""缓存多久之内算新鲜，秒。官方详情与 BWIKI 页面用同一个时长。"""

STALE_RETRY_SECONDS = 600
"""回退到旧数据后隔多久再试，秒；也用在取不到又没有旧缓存的条目上，隔多久才再发请求。"""

CONTENT_JSON = 'json'
CONTENT_HTML = 'html'
"""内容类型：官方详情是 json，BWIKI 页面是 html。取数回调与缓存还原按它分流。"""

FetchFn = Callable[[str, str], tuple[object, bytes]]
"""取数回调：(地址, 内容类型) → (解析后的对象, 响应体的原始字节)。"""


class WikiRequestError(Exception):
    """这一次没取到数据：连接失败、超时、HTTP 429 / 5xx、响应体不是约定的格式、
    BWIKI 返回的内容不是维基页面等，等一等可能会好。

    取数器抛出的实例只带原因；「取不到米游社官方 wiki 的数据」这类类别前缀由
    WikiClient 在向外抛出时统一加。
    """


class WikiStructureError(Exception):
    """接口或页面和约定对不上（四道校验不过、HTTP 429 以外的 4xx 等），要改代码才会好。

    取数器与校验函数抛出的实例只带原因；「米游社官方 wiki 的接口对不上」这类
    类别前缀由 WikiClient 在向外抛出时统一加。
    """


class WikiPageNotFoundError(WikiStructureError):
    """BWIKI 页面地址回 HTTP 404，也就是页面上没有这个标题。

    上层把它当成「BWIKI 上没有这一页」：那一块给空、打告警，其余照常，不回退。
    """


def _wrap_request_error(kind: str, reason: str) -> WikiRequestError:
    """给「这次没取到」类失败加类别前缀，分出数据源。只在客户端向外抛出时用。"""
    if kind == CONTENT_JSON:
        return WikiRequestError(f'取不到米游社官方 wiki 的数据：{reason}。请稍后重试')
    return WikiRequestError(f'取不到 BWIKI 的数据：{reason}。请稍后重试')


def _wrap_structure_error(kind: str, reason: str) -> WikiStructureError:
    """给「接口对不上」类失败加类别前缀，分出数据源。只在客户端向外抛出时用。"""
    if kind == CONTENT_JSON:
        return WikiStructureError(
            f'米游社官方 wiki 的接口对不上：{reason}。只有个别角色查不了，'
            f'请检查 assets/game_data/character/characters.json 里这个角色的 '
            f'wiki_content_id；所有角色都查不了，要等一条龙更新后才能查询，'
            f'请把这句话转给维护者'
        )
    return WikiStructureError(
        f'BWIKI 的页面对不上：{reason}。要等一条龙更新后才能查询，请把这句话转给维护者'
    )


def _wrap_page_not_found_error(reason: str) -> WikiPageNotFoundError:
    """给「页面上没有这个标题」加类别前缀。只在客户端向外抛出时用。"""
    return WikiPageNotFoundError(f'BWIKI 上没有这个页面：{reason}')


def validate_character_detail(body: object, content_id: int) -> str | None:
    """官方详情响应的四道校验。任何一道不过返回原因，全过返回 None。

    四道都只会因为接口变了或名单登记的词条编号错了才不过，所以归「接口对不上」。

    Args:
        body: 官方详情接口的响应（已解析成对象）。
        content_id: 请求时用的词条编号。

    Returns:
        None 表示四道全过；否则返回失败原因（带实测到的取值）。
    """
    if not isinstance(body, dict):
        return '响应不是一个 JSON 对象'
    retcode = body.get('retcode')
    if retcode != 0:
        return f'返回码不是 0：retcode={retcode} message={body.get("message")!r}'
    data = body.get('data')
    content = data.get('content') if isinstance(data, dict) else None
    if not isinstance(content, dict):
        return '响应里没有 data.content'
    if content.get('id') != content_id:
        return (
            f'词条编号不符：data.content.id 是 {content.get("id")!r}，'
            f'请求的是 {content_id}'
        )
    return None


def _check_detail_body(body: object, content_id: int) -> None:
    """把详情响应的四道校验结果转成异常：校验不过抛 WikiStructureError，只带原因。"""
    reason = validate_character_detail(body, content_id)
    if reason is not None:
        raise WikiStructureError(f'词条编号 {content_id} 校验不过：{reason}')


def _check_nothing(body: object) -> None:
    """BWIKI 页面的磁盘读回不做内容校验：能写进磁盘的，写之前都过了真取数器那道认标记。"""


class RequestsFetcher:
    """两个数据源的真取数器：用 requests 会话发 GET，带限速，只发一次不重试。

    一把锁把「等间隔、发请求、读响应」整体串行化：上一根线程的请求结束前，下一根
    进不来。失败时有旧缓存兜底（见 WikiClient），所以这里不做重试。

    Args:
        sleep: 等待函数，默认 time.sleep；测试注入记录式的假实现。
        session: requests 会话，默认新建一个；测试注入假会话。
        monotonic: 算请求间隔用的单调时钟，默认 time.monotonic；测试注入一个不走的
            假时钟，「第二次请求前会等够间隔」的断言就不看机器快慢。
    """

    def __init__(
        self,
        sleep: Callable[[float], None] = time.sleep,
        session: requests.Session | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._sleep = sleep
        self._session = session if session is not None else requests.Session()
        self._monotonic = monotonic
        self._lock = threading.Lock()
        self._last_request_end: float | None = None

    def __call__(self, url: str, kind: str) -> tuple[object, bytes]:
        """发一次 GET，按内容类型把响应体解析成对象。

        Args:
            url: 要取的地址。
            kind: 内容类型，CONTENT_JSON 或 CONTENT_HTML。

        Returns:
            （解析后的响应对象，响应体的原始字节）。原始字节用来原样写进缓存。

        Raises:
            WikiRequestError: 连接失败、超时、HTTP 429 / 5xx、响应体不是约定的格式、
                BWIKI 返回的内容不是维基页面。429 不重试：遇到限流就停下、不重试轰炸。
            WikiStructureError: HTTP 429 以外的 4xx——这类重试也不会变好。
            WikiPageNotFoundError: BWIKI 页面地址（kind 是 html）回 HTTP 404，
                也就是页面上没有这个标题。
        """
        with self._lock:
            self._wait_for_interval()
            try:
                response = self._session.get(
                    url,
                    headers=dict(DEFAULT_HEADERS),
                    timeout=REQUEST_TIMEOUT_SECONDS,
                )
            except requests.RequestException as e:
                raise WikiRequestError(f'{type(e).__name__}: {e}') from e
            finally:
                self._last_request_end = self._monotonic()
            if response.status_code == 429 or response.status_code >= 500:
                raise WikiRequestError(f'HTTP {response.status_code}')
            if response.status_code >= 400:
                if kind == CONTENT_HTML and response.status_code == 404:
                    raise WikiPageNotFoundError(f'HTTP {response.status_code}')
                raise WikiStructureError(f'HTTP {response.status_code}')
            if kind == CONTENT_JSON:
                try:
                    body = response.json()
                except ValueError as e:
                    raise WikiRequestError(f'响应体不是 JSON（{e}）') from e
                return body, response.content
            try:
                text = response.content.decode('utf-8')
            except UnicodeDecodeError as e:
                raise WikiRequestError(f'响应体不是 UTF-8 文本（{e}）') from e
            if 'mw-parser-output' not in text or 'wgPageName' not in text:
                # 防 BWIKI 用 HTTP 200 回一个不是页面的内容（比如人机验证页）；
                # 两个标记是维基页面都有的，归「这次没取到」而不是「对不上」
                raise WikiRequestError('返回的内容不是维基页面')
            return text, response.content

    def _wait_for_interval(self) -> None:
        """距上一次请求结束不满最小间隔时，先睡够。按「上一次结束」计时，比按「上一次开始」更保守。"""
        if self._last_request_end is None:
            return
        wait = MIN_REQUEST_INTERVAL_SECONDS - (
            self._monotonic() - self._last_request_end
        )
        if wait > 0:
            self._sleep(wait)


@dataclass
class _CacheEntry:
    """进程内缓存的一条：取到的响应体、取数时间、回退标记与重试时间。"""

    data: object
    fetched_at: float
    """取数时间（Unix 时间戳）：新取的条目来自注入的时钟，读磁盘的条目来自文件的修改时间。"""
    is_stale: bool = False
    """是不是回退得来的旧数据。"""
    retry_at: float = 0.0
    """回退数据的重试时间（Unix 时间戳），仅 is_stale 时有效。"""


def _describe_age(seconds: float) -> str:
    """把秒数说成人读的「多久」，回退告警与失败重试的报错里写明是多久之前。"""
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f'{seconds} 秒'
    if seconds < 3600:
        return f'{seconds // 60} 分钟'
    if seconds < 86400:
        return f'{seconds // 3600} 小时 {seconds % 3600 // 60} 分钟'
    return f'{seconds // 86400} 天'


class WikiClient:
    """官方详情与 BWIKI 页面的取数客户端：进程内与磁盘两层缓存，取数失败时回退旧数据。

    Args:
        fetch: 真正发请求的函数，返回（解析后的响应对象，响应体的原始字节）。必传，
            没有默认的真实现——真实现由 SrContext 的装配处传入，测试注入假实现。
        cache_dir: 磁盘缓存目录，文件内容是响应体的原始字节，不重新序列化。
        now: 注入的时钟，返回当前的 Unix 时间戳，客户端用它判断缓存过没过期，也给
            新取到的数据盖取数时间；默认 time.time，测试注入一个可以拨的时钟。
    """

    def __init__(
        self,
        fetch: FetchFn,
        cache_dir: Path,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._fetch = fetch
        self._cache_dir = cache_dir
        self._now = now
        self._memory: dict[str, _CacheEntry] = {}
        self._failures: dict[str, float] = {}
        """缓存键 → 上一次取失败的时间（Unix 时间戳）。取不到又没有任何旧缓存的条目，
        STALE_RETRY_SECONDS 之内不再发请求；记录只在进程里，服务重启就清零。"""
        self._ignored_mtimes: dict[Path, float] = {}
        """删失败的缓存文件 → 删除失败那一刻的修改时间。读磁盘碰到同一个文件且修改时间
        没变就当作不存在（见 forget）。"""

    def get_character_detail(self, content_id: int) -> dict:
        """返回官方详情响应（已解析的对象）。返回的是缓存里的对象，调用方只读。

        Args:
            content_id: 官方词条的编号（名单里的 wiki_content_id）。
        """
        return self._get_body(
            cache_key=f'detail_{content_id}',
            url=DETAIL_URL.format(content_id=content_id),
            kind=CONTENT_JSON,
            check=lambda body: _check_detail_body(body, content_id),
        )

    def get_bwiki_page(self, title: str) -> str:
        """返回 BWIKI 页面的文本。返回的是缓存里的对象，调用方只读。

        Args:
            title: 页面标题（角色中文名或光锥中文名）。
        """
        return self._get_body(
            cache_key=f'bwiki_{title}',
            url=BWIKI_BASE_URL + urllib.parse.quote(title, safe=''),
            kind=CONTENT_HTML,
            check=_check_nothing,
        )

    def forget(self, cache_key: str) -> None:
        """忘掉一条缓存：删进程内那条与失败记录，删磁盘上的文件；删失败就把该文件
        当前的修改时间记进忽略清单，之后读磁盘碰到同一个文件且修改时间没变，就当作
        不存在。

        解析不了的详情不留在缓存里，不设等待时间，下一次查询这一条会重新取：分不清
        是词条坏了还是解析器要改，不删的话词条修好之后查到的还是坏数据。

        Args:
            cache_key: 缓存键，`detail_<词条编号>` 或 `bwiki_<页面标题>`。
        """
        self._memory.pop(cache_key, None)
        self._failures.pop(cache_key, None)
        path = self._path_of(cache_key)
        try:
            path.unlink()
        except FileNotFoundError:
            return
        except OSError:
            # 删失败：把文件当前的修改时间记进忽略清单；连修改时间都读不出就没有可记的
            with contextlib.suppress(OSError):
                self._ignored_mtimes[path] = path.stat().st_mtime

    def _path_of(self, cache_key: str) -> Path:
        """缓存键 → 磁盘缓存路径：`detail_` 开头配 .json，`bwiki_` 开头配 .html。"""
        ext = '.html' if cache_key.startswith('bwiki_') else '.json'
        return self._cache_dir / f'{cache_key}{ext}'

    def _get_body(
        self,
        cache_key: str,
        url: str,
        kind: str,
        check: Callable[[object], None],
    ) -> object:
        """按读取顺序拿一份响应体，官方详情与 BWIKI 页面共用同一条规则，顺序不能换。

        check 抛 WikiStructureError 表示这份响应校验不过：磁盘读到的按「没有缓存」
        处理，真取到的按「接口对不上」加类别前缀向外抛。
        """
        failed_at = self._failures.get(cache_key)
        if failed_at is not None:
            elapsed = self._now() - failed_at
            if elapsed < STALE_RETRY_SECONDS:
                raise _wrap_request_error(
                    kind,
                    f'{_describe_age(elapsed)}前取过，没取到，'
                    f'{STALE_RETRY_SECONDS}秒内不再重试',
                )
            # 到了时间的记录删掉，照常从头走
            self._failures.pop(cache_key, None)
        memory_entry = self._memory.get(cache_key)
        if memory_entry is not None and self._entry_usable(memory_entry):
            return memory_entry.data
        disk_entry = self._read_disk(cache_key, kind, check, allow_expired=False)
        if disk_entry is not None:
            self._memory[cache_key] = disk_entry
            return disk_entry.data
        started = time.monotonic()
        try:
            body, raw = self._fetch(url, kind)
        except WikiRequestError as e:
            return self._fallback(cache_key, kind, check, memory_entry, e)
        except WikiStructureError as e:
            # 接口对不上要改代码才会好，回退会把问题藏起来，所以不回退；
            # 页面不存在用它自己那一行的前缀
            if isinstance(e, WikiPageNotFoundError):
                raise _wrap_page_not_found_error(str(e)) from e
            raise _wrap_structure_error(kind, str(e)) from e
        try:
            check(body)
        except WikiStructureError as e:
            raise _wrap_structure_error(kind, str(e)) from e
        self._write_cache(self._path_of(cache_key), raw)
        self._memory[cache_key] = _CacheEntry(data=body, fetched_at=self._now())
        self._failures.pop(cache_key, None)
        source = '官方 wiki' if kind == CONTENT_JSON else 'BWIKI'
        log.info(f'向{source}取数：{url}，耗时 {time.monotonic() - started:.1f} 秒')
        return body

    def _entry_usable(self, entry: _CacheEntry) -> bool:
        """进程内这条还能不能继续用：新鲜的非回退数据，或者还没到重试时间的回退数据。"""
        now = self._now()
        if not entry.is_stale:
            # 过期指「现在减取数时间不小于 CACHE_TTL_SECONDS」
            return now - entry.fetched_at < CACHE_TTL_SECONDS
        return now < entry.retry_at

    def _read_disk(
        self,
        cache_key: str,
        kind: str,
        check: Callable[[object], None],
        *,
        allow_expired: bool,
    ) -> _CacheEntry | None:
        """读一个磁盘缓存文件；没有、读不出、校验不过或已过期（allow_expired=False 时）
        都返回 None。

        取数时间用文件的修改时间。修改时间比现在还晚的也算过期：这说明文件写完之后
        时钟被拨回去过，真实的取数时间无从知道，只能重取。回退（allow_expired=True）
        不受这条影响，过期的文件也读。
        """
        path = self._path_of(cache_key)
        if not path.is_file():
            return None
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return None
        # 删除失败时登记过的文件，修改时间没变就当作不存在（见 forget）
        if self._ignored_mtimes.get(path) == mtime:
            return None
        if not allow_expired:
            now = self._now()
            if mtime > now or now - mtime >= CACHE_TTL_SECONDS:
                return None
        try:
            raw = path.read_bytes()
            # BWIKI 页面不走 read_text：它会把 \r\n 换成 \n，读回的文本就和真取到的不一样了
            body = json.loads(raw) if kind == CONTENT_JSON else raw.decode('utf-8')
        except (ValueError, OSError):
            return None
        try:
            check(body)
        except WikiStructureError:
            return None
        return _CacheEntry(data=body, fetched_at=mtime)

    def _fallback(
        self,
        cache_key: str,
        kind: str,
        check: Callable[[object], None],
        memory_entry: _CacheEntry | None,
        error: WikiRequestError,
    ) -> object:
        """取数失败但有旧数据时的回退：先用进程里留着的那份，没有再看磁盘上的缓存
        文件（哪怕过期，要读出并校验通过）。回退数据标上标记并设重试时间，到点才会
        再取。没有旧数据可用：记下这一条的失败时间，加类别前缀后抛出。
        """
        entry = memory_entry
        if entry is None:
            entry = self._read_disk(cache_key, kind, check, allow_expired=True)
        if entry is None:
            self._failures[cache_key] = self._now()
            raise _wrap_request_error(kind, str(error)) from error
        entry.is_stale = True
        entry.retry_at = self._now() + STALE_RETRY_SECONDS
        self._memory[cache_key] = entry
        age = self._now() - entry.fetched_at
        if age > 0:
            detail = f'{_describe_age(age)}前取的本地缓存数据'
        else:
            # 年龄不大于 0 说明缓存文件的修改时间晚于当前时钟（时钟拨回过），说不出
            # 「多久以前」，用固定说法，不写与事实相反的「0 秒前」
            detail = (
                '本地缓存数据（缓存文件的修改时间晚于当前时钟，真实取数时间无法确定）'
            )
        source = '官方 wiki' if kind == CONTENT_JSON else 'BWIKI'
        log.warning(f'向{source}取数失败（{error}），改用{detail}')
        return entry.data

    def _write_cache(self, path: Path, raw: bytes) -> None:
        """把响应体的原始字节写进磁盘缓存；失败只打告警不影响本次返回，缓存只是锦上添花。

        先写同目录的随机后缀临时文件再 os.replace：中断时目标路径上要么是旧文件要么是
        完整的新文件，两根线程同时写同一份缓存也不会写进同一个临时文件。
        """
        tmp = path.with_name(f'{path.name}.{uuid4().hex}.tmp')
        try:
            self._cache_dir.mkdir(parents=True, exist_ok=True)
            tmp.write_bytes(raw)
            os.replace(tmp, path)
        except OSError as e:
            # 已经写出的临时文件删掉，删不掉就算了，别把临时文件留在缓存目录里
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)
            log.warning(f'写 wiki 缓存失败，不影响本次查询：{e}')
