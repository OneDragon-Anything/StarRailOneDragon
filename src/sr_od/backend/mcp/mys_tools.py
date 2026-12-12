"""米游社账号 MCP 工具组（账号四工具 + 遗器评估工具）+ 访问控制器
（``MysAccessController``）。

设计出处：docs/develop/sr_od/backend/mys.md「MCP 工具（register_mys_tools）」
节（装配/状态机/并发语义/工具信封语义/知情声明原文/凭据红线/统一信封三键；
``mys_get_roster_detail`` 信封语义与 ``mys_get_characters`` 完全一致，复用
同一状态机与信封文案；评估工具 ``mys_evaluate_relic_substats`` 计算在
``relic_eval_tools`` 纯模块，本文件只做注册与缺省名册自拉——非 success
信封原样透传）。职责分界（docs/develop/one_dragon/mys/README.md）：验证的
「单轮」在 ``one_dragon.mys.mys_client``，验证的「循环」在本控制器——持有
verifier、attempt 计数上限、每轮重开验证页。

并发语义（契约定死，控制器锁串行化入口）：
- awaiting_ticket 期二次 ``mys_login``：不重复登录——新账密即收即弃（不存储
  不加密），返回现存 ``verification_required`` 信封 + 现存 URL；
- awaiting_ticket 期 ``mys_get_characters`` 与 ``mys_get_roster_detail``：
  返回 ``verification_required``
  信封（附现存 URL），不裸打请求；
- awaiting_ticket 期 ``mys_logout``：执行登出 + 状态回 idle + verifier 关闭，
  此后的迟到票据被状态闸丢弃（显式登出后任何迟到验证结果不得静默重建会话）；
- 迟到票据双重防护：回传处理入口先查状态 == awaiting_ticket，再把
  ``payload.session_id`` 与控制器当前 challenge 再比对一道（T-3 评审强制判据
  ——verifier 层 409 配对校验之外的第二道闸，双保险）；
- ``wait_ticket`` 超时不改状态：该路径属阻塞式消费（GUI/CLI），MCP 走
  ``on_ticket`` 回调，本控制器不调用 ``wait_ticket``，无此路径；
- MCP server 重启：verifier 端口死亡，用户重新 ``mys_login`` 即新建 verifier
  （会话已落盘且未标记过期 → ``already_logged_in``；已标记过期 → 跳过判定
  走正常登录，成功后整体覆盖、标记随覆盖消失）。

会话过期处置：``mys_get_characters`` 与
``mys_get_roster_detail`` 收到 ``MysSessionExpired`` →
``store.mark_expired()``（**不清任何文件**，重登失败时
旧数据原样保留）→ 信封 ``session_expired``；清除仅发生于用户显式登出或登录
成功整体覆盖。

信封脱敏（验收判据）：任何信封的 message/data 不含 cookie/token/
密码——信封内容只有固定文案、验证页 URL、角色列表与角色明细（明细载荷经
``character_to_dict`` 序列化，冻结字段集不含任何凭据字段）；异常文本只透传
``MysApiError`` 的 retcode 与服务端 message（client 层已保证不含本机凭据）。

MCPServer 工具入参日志核查结论（实读 mcp 2.0.0 源码）：
框架层不记录工具入参——调用链 ``ToolManager.call_tool`` → ``Tool.run`` 全程
无携带 arguments 的日志语句（仅重名注册 warning / 资源与 prompt 异常日志）；
lowlevel server 仅记录初始化 debug 与请求类型名（``type(req).__name__``）。
故无需框架层脱敏；本模块亦不在任何日志输出账密（密码只在 ``client.login``
调用栈内存）。
"""

import threading
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from one_dragon.mys.aigis_verifier import AigisVerifier
from one_dragon.mys.mys_client import AigisChallenge, MysClient
from one_dragon.mys.mys_device import DeviceIdentity
from one_dragon.mys.mys_http import HttpSend, RequestsHttpSend
from one_dragon.mys.mys_session import MysApiError, MysSessionExpired, SessionStore
from one_dragon.utils import os_utils
from sr_od.backend.backend_context import SrBackendContext
from sr_od.backend.mcp.relic_eval_tools import evaluate
from sr_od.mys.sr_mys_client import SrMysClient, character_to_dict

#: 控制器状态（idle / awaiting_ticket 两态）
STATE_IDLE: str = 'idle'
STATE_AWAITING_TICKET: str = 'awaiting_ticket'

#: 验证重试上限（验证循环：最多重复解题 3 次）
MAX_VERIFY_ATTEMPTS: int = 3

#: 数据接口风控（1034）专属文案（mys_get_characters 错误分支原文）
RISK_CONTROL_1034_MESSAGE: str = '数据接口触发风控验证，本版本未实现该验证链，请稍后重试或反馈'

#: 会话过期信封文案（mys_get_characters 原文语义）
SESSION_EXPIRED_MESSAGE: str = '数据已过期，请重新登录（mys_login）；本机数据不受影响'

#: 验证引导文案（mys_login verification_required 信封原文）
VERIFICATION_REQUIRED_MESSAGE: str = (
    '请在浏览器打开以下地址完成人机验证；若被要求再次验证请重复解题（最多 3 次），'
    '完成后用 mys_get_characters 验证登录结果'
)


def _envelope(status: str, message: str | None = None, data: object = None) -> dict:
    """统一信封：三键齐全，data 默认 None。"""
    return {'status': status, 'message': message, 'data': data}


class MysAccessController:
    """米游社账号访问控制器：装配链持有者 + 验证循环状态机。

    每个账号实例各一个控制器，由 ``_get_controller`` 按需装配并持有（进程级
    生命周期）；测试直接构造并注入假 http_send 与假 verifier 工厂（零真实副作用）。
    """

    def __init__(
        self,
        session_dir: Path,
        http_send: HttpSend,
        verifier_factory: Callable[[], AigisVerifier],
    ) -> None:
        """装配链：session_dir → SessionStore →
        DeviceIdentity → MysClient；verifier 工厂在每次进入验证轮时调用一次
        （verifier close 后实例不可复用，重开验证须新实例——aigis_verifier
        生命周期约定）。

        三参必填无默认：requests 真实实装与 webbrowser 打开回调由运行入口
        （模块级单例装配）传入，测试注入假实现——缺任一参数构造即失败。

        Args:
            session_dir: 实例 mys 会话目录（``config/<实例>/mys``）。
            http_send: HTTP 发送实装，同一实例贯穿 DeviceIdentity 与
                MysClient（装配断言判据：同实例）。
            verifier_factory: 每轮验证新建验证页宿主的工厂。
        """
        self._store: SessionStore = SessionStore(session_dir, threading.Lock())
        self._device: DeviceIdentity = DeviceIdentity(self._store, http_send)
        self._client: MysClient = MysClient(self._store, self._device, http_send)
        self._sr_client: SrMysClient = SrMysClient(self._client, self._store)
        self._verifier_factory: Callable[[], AigisVerifier] = verifier_factory
        # 控制器锁：三工具入口与票据回传回调全部经它串行化；
        # SessionStore 内部另有同实例锁，两层锁保护对象不同（状态机 / 落盘）
        self._lock: threading.Lock = threading.Lock()
        self._state: str = STATE_IDLE
        self._verifier: AigisVerifier | None = None
        self._verify_url: str | None = None
        self._current_challenge: AigisChallenge | None = None
        self._attempt: int = 0
        # 验证循环超限/失败时留档的错误，在用户下次调用时以 error 信封体现一次；None = 无留档错误
        self._last_error: str | None = None

    @property
    def store(self) -> SessionStore:
        """装配链中的会话存储（装配断言与诊断用）。"""
        return self._store

    @property
    def client(self) -> MysClient:
        """装配链中的通用客户端（装配断言与诊断用）。"""
        return self._client

    @property
    def device(self) -> DeviceIdentity:
        """装配链中的设备身份（装配断言与诊断用）。"""
        return self._device

    # ---- 三工具业务入口（返回统一信封，不抛业务异常）----

    def login(
        self,
        username: str | None,
        password: str | None,
        credential_fallback: Callable[[], tuple[str, str]] | None = None,
    ) -> dict:
        """登录入口（状态机 idle 分支 + awaiting 复用分支）。

        已登录判定（契约定死）：会话存在且 cookies 非空且未标记
        过期 → ``already_logged_in``；不主动探测官方接口。已标记过期则跳过
        判定走正常登录（成功后 ``save_session_full`` 整体覆盖，标记随覆盖
        消失）。awaiting_ticket 期新账密即收即弃，复用现存验证信封。
        登录失败（-3208/-3235/其它）不清任何落盘文件。

        Args:
            username/password: 显式账密；任一缺省时在真正发起登录前经
                ``credential_fallback`` 补齐——补齐放在 awaiting / 已登录
                分支之后，验证等待期的二次调用不读配置也不会被拦。
            credential_fallback: 账密缺省来源（工具层注入：读当前激活实例
                游戏账号配置），返回 (account, password) 原始值（可为空串）；
                None = 无来源。补齐后仍缺任一 → ``error``。
        """
        with self._lock:
            if self._last_error is not None:
                error = self._last_error
                self._last_error = None
                return _envelope('error', error)
            if self._state == STATE_AWAITING_TICKET:
                # 二次登录：新账密即收即弃（不存储不加密），复用现存信封与 URL
                return _envelope(
                    'verification_required', VERIFICATION_REQUIRED_MESSAGE, {'url': self._verify_url}
                )
            if self._is_logged_in():
                return _envelope('already_logged_in', '已存在有效登录会话，无需重复登录')
            if (username is None or password is None) and credential_fallback is not None:
                fallback_account, fallback_password = credential_fallback()
                if username is None:
                    username = fallback_account
                if password is None:
                    password = fallback_password
            if not username or not password:
                return _envelope(
                    'error',
                    '缺少账号或密码：未显式传入且配置里没有可用的账密；'
                    '先在游戏账号设置里填写，或调用时直接传 username/password',
                )
            try:
                result = self._client.login(username, password)
            except MysApiError as e:
                detail = e.message if e.message else '无服务端文案'
                return _envelope('error', f'登录失败(retcode={e.code}): {detail}')
            if result.status == 'ok':
                return _envelope('success', '登录成功')
            self._enter_verification(result.challenge)
            return _envelope(
                'verification_required', VERIFICATION_REQUIRED_MESSAGE, {'url': self._verify_url}
            )

    def logout(self) -> dict:
        """登出入口（幂等）：清会话（session.json + role.json，保留
        device.json 设备锚）+ awaiting 期取消验证轮 + 清留档错误。"""
        with self._lock:
            if self._state == STATE_AWAITING_TICKET:
                self._reset_verification()
            self._client.logout()
            self._last_error = None
            return _envelope('success', '已登出，本机登录会话与角色定位缓存已清除')

    def get_characters(self) -> dict:
        """角色列表入口：awaiting 期不裸打请求；``MysSessionExpired`` → 打
        过期标记（不清任何文件）+ ``session_expired``；1034 → 专属文案；
        其余业务错误 → ``error`` 透传 retcode。"""
        with self._lock:
            if self._last_error is not None:
                error = self._last_error
                self._last_error = None
                return _envelope('error', error)
            if self._state == STATE_AWAITING_TICKET:
                return _envelope(
                    'verification_required', VERIFICATION_REQUIRED_MESSAGE, {'url': self._verify_url}
                )
            try:
                characters = self._sr_client.get_characters()
            except MysSessionExpired:
                # 过期处置：只打标记不清任何文件
                self._store.mark_expired()
                return _envelope('session_expired', SESSION_EXPIRED_MESSAGE)
            except MysApiError as e:
                if e.code == 1034:
                    return _envelope('error', RISK_CONTROL_1034_MESSAGE)
                detail = e.message if e.message else '无服务端文案'
                return _envelope('error', f'获取角色列表失败(retcode={e.code}): {detail}')
            except ValueError as e:
                # 请求目标非法（白名单外主机等），在发请求前被拒
                return _envelope('error', f'获取角色列表失败: {e}')
            return _envelope('success', f'共获取 {len(characters)} 名角色',
                             [character_to_dict(c) for c in characters])

    def get_roster_detail(self, names: list[str] | None = None) -> dict:
        """角色名册明细入口（``mys_get_roster_detail`` 业务语义；信封逐态与
        ``get_characters`` 完全一致，仅成功载荷换明细）：
        awaiting 期不裸打请求；``MysSessionExpired`` → 打过期标记（不清任何
        文件）+ ``session_expired``；1034 → 专属文案；其余业务错误 →
        ``error`` 透传 retcode；成功载荷经 ``character_to_dict`` 序列化
        ``CharacterDetail`` 冻结字段集（不含任何凭据字段）。
        ``names`` 非空时按角色中文名过滤载荷（接口单次回全量，过滤在本地做；
        缺省/空列表照旧回全量），点名未命中的角色在 message 里列出，
        不改变 success 状态。"""
        with self._lock:
            if self._last_error is not None:
                error = self._last_error
                self._last_error = None
                return _envelope('error', error)
            if self._state == STATE_AWAITING_TICKET:
                return _envelope(
                    'verification_required', VERIFICATION_REQUIRED_MESSAGE, {'url': self._verify_url}
                )
            try:
                details = self._sr_client.get_characters_detail()
            except MysSessionExpired:
                # 过期处置：只打标记不清任何文件
                self._store.mark_expired()
                return _envelope('session_expired', SESSION_EXPIRED_MESSAGE)
            except MysApiError as e:
                if e.code == 1034:
                    return _envelope('error', RISK_CONTROL_1034_MESSAGE)
                detail = e.message if e.message else '无服务端文案'
                return _envelope('error', f'获取角色明细失败(retcode={e.code}): {detail}')
            except ValueError as e:
                # 请求目标非法（白名单外主机等），在发请求前被拒
                return _envelope('error', f'获取角色明细失败: {e}')
            if names:
                found = {d.name for d in details}
                details = [d for d in details if d.name in set(names)]
                missing = [n for n in dict.fromkeys(names) if n not in found]
                message = f'共获取 {len(details)} 名角色明细（按名过滤）'
                if missing:
                    message += f'，{len(missing)} 名未在名册中找到：{"、".join(missing)}'
            else:
                message = f'共获取 {len(details)} 名角色明细'
            return _envelope('success', message, [character_to_dict(d) for d in details])

    # ---- 状态机内部（调用方须持控制器锁）----

    def _is_logged_in(self) -> bool:
        """已登录判定（契约定死）：cookies 非空且未标记过期。"""
        return bool(self._store.load_cookies()) and not self._store.is_expired()

    def _enter_verification(self, challenge: AigisChallenge) -> None:
        """进入验证轮：新建 verifier（本轮首个挑战；后续换题复用同实例——
        同端口语义）挂载挑战、注册回传回调，状态置 awaiting_ticket。"""
        self._verifier = self._verifier_factory()
        self._verifier.on_ticket = self._on_ticket
        self._current_challenge = challenge
        self._attempt = 1
        self._state = STATE_AWAITING_TICKET
        self._verify_url = self._verifier.start(challenge)

    def _on_ticket(self, payload: dict) -> None:
        """验证页回传处理（verifier 服务线程内调用，持控制器锁串行化）。

        迟到票据双重防护：① 状态闸——非 awaiting_ticket（含已登出/已取消/
        已超限复位）一律丢弃；② 配对闸——payload.session_id 与控制器当前
        challenge 再比对一道（verifier 层 409 之外的第二道闸，T-3 评审强制
        判据）。取消回传 → 状态复位 + verifier 关闭；票据 → 单轮收尾
        （complete_verification）后按结果推进或放弃。
        """
        with self._lock:
            if self._state != STATE_AWAITING_TICKET:
                return
            challenge = self._current_challenge
            if challenge is None or payload.get('session_id') != challenge.session_id:
                return
            if payload.get('cancelled') is True:
                self._reset_verification()
                return
            ticket = payload.get('ticket')
            if not isinstance(ticket, dict):
                return  # 契约外回传（verifier 层已 400 拦截，此处兜底丢弃）
            try:
                result = self._client.complete_verification(challenge, ticket)
            except MysApiError as e:
                detail = e.message if e.message else '无服务端文案'
                self._reset_verification()
                self._last_error = f'人机验证失败(retcode={e.code}): {detail}'
                return
            if result.status == 'ok':
                # 会话已由 client 整体覆盖落盘（save_session_full），本轮收尾
                self._reset_verification()
                return
            new_challenge = result.challenge
            if new_challenge is not None and self._attempt < MAX_VERIFY_ATTEMPTS:
                # 未达上限：同端口换题继续（verifier.start 更新 pending 并
                # 自动开浏览器），用户再解一次
                self._attempt += 1
                self._current_challenge = new_challenge
                self._verify_url = self._verifier.start(new_challenge)
                return
            self._reset_verification()
            self._last_error = (
                f'人机验证连续 {MAX_VERIFY_ATTEMPTS} 次未通过，已停止；可重新发起 mys_login 重试'
            )

    def _reset_verification(self) -> None:
        """验证轮收尾（调用方须持锁）：状态回 idle、关闭 verifier、清轮内
        状态。取消/验证成功/超限/异常四条路径共用。"""
        self._state = STATE_IDLE
        verifier = self._verifier
        self._verifier = None
        self._verify_url = None
        self._current_challenge = None
        self._attempt = 0
        if verifier is not None:
            verifier.close()


# ---- 控制器装配（按账号实例各一份；运行入口，测试不经过此路径）----

#: 账号实例下标 → 该实例的控制器。键是账号实例下标（下标 N 对应配置目录
#: ``config/0N``，即 ``SrContext.current_instance_idx``），调用时现读。
_controllers: dict[int, MysAccessController] = {}
_controller_build_lock = threading.Lock()


def _open_verify_page(url: str) -> None:
    """打开系统浏览器（webbrowser.open 返回 bool，包装为 None 语义）。"""
    webbrowser.open(url)


def _default_verifier_factory() -> AigisVerifier:
    """真实验证页工厂：open_browser 接 webbrowser.open（运行入口注入真实现；
    设计出处 = docs/develop/one_dragon/mys/README.md aigis_verifier 行）。"""
    return AigisVerifier(open_browser=_open_verify_page)


def resolve_instance_mys_dir(instance_idx: int) -> Path:
    """实例 mys 会话目录：``config/<实例两位序号>/mys``（与 YamlConfig 实例
    配置同一套目录约定：``f'{idx:02d}'`` 等价于该模块的 ``'%02d' % idx`` 拼法，
    见 one_dragon.base.config.yaml_config）。"""
    return Path(os_utils.get_path_under_work_dir('config', f'{instance_idx:02d}', 'mys'))


def _game_account_credentials(backend: SrBackendContext) -> tuple[str, str]:
    """读当前激活实例游戏账号配置的账密（``MysAccessController.login`` 的
    缺省来源）。返回原始值，可能为空串（B 服实例不存米哈游密码）；
    判空与报错由控制器统一处理。调用前提：``_get_controller`` 已对齐，
    实例级配置已刷新。"""
    game_account = backend.ctx.game_account_config
    return game_account.account, game_account.password


def _get_controller(backend: SrBackendContext) -> MysAccessController:
    """取当前激活账号实例的控制器，该实例第一次被调用时装配。

    - 先对齐（``backend.align_active_instance``）：米游社工具作用于当前激活实例，
      实例目录 = 对齐后当前实例的 config 目录；
    - 每个账号实例各一个控制器，由 ``_controllers`` 持有（进程级生命周期），
      会话目录随实例下标走；各实例的登录流程互不影响；
    - requests 真实实装（``RequestsHttpSend``）与 webbrowser 打开回调在此传入
      （运行入口职责）；
    - 注册期（create_mcp_server）不构建：既不让注册路径触碰文件系统，也让
      backend 为测试替身时零副作用。
    """
    backend.align_active_instance()
    instance_idx = backend.ctx.current_instance_idx
    with _controller_build_lock:
        controller = _controllers.get(instance_idx)
        if controller is None:
            controller = MysAccessController(
                session_dir=resolve_instance_mys_dir(instance_idx),
                http_send=RequestsHttpSend(),
                verifier_factory=_default_verifier_factory,
            )
            _controllers[instance_idx] = controller
        return controller


def register_mys_tools(mcp: MCPServer, backend: SrBackendContext) -> None:
    """注册米游社账号工具组（账号四工具 + 遗器评估工具；由
    ``create_mcp_server`` 调用，与既有 register_prompts 模式一致）。工具函数
    只做信封透传：账号四工具的全部业务语义（状态机/验证循环/过期处置/脱敏）
    在 ``MysAccessController``，评估工具的计算在 ``relic_eval_tools``，行为
    测试分别以控制器与纯函数为对象。"""

    @mcp.tool(annotations=ToolAnnotations(title="登录米游社"))
    def mys_login(
        username: Annotated[str | None, Field(description="米游社账号（手机号或邮箱）；缺省时读当前激活实例游戏账号配置里保存的账号")] = None,
        password: Annotated[str | None, Field(description="米游社账号密码；缺省时读配置里保存的密码。仅显式传入时会进入大模型上下文，不落盘、不写日志")] = None,
    ) -> dict:
        """登录米游社账号（国服）。操作类(会向米游社发起登录请求，登录成功后把登录会话保存到本机文件；米游社要求人机验证时，会自动尝试打开系统浏览器)。账号密码可以都不传：默认使用当前激活实例的游戏账号配置（config/<实例>/game_account.yml 的 account/password）登录——密码不进入大模型上下文（B 服实例的游戏配置不存米哈游密码，只能显式传参）。也可以显式传入 username/password —— ⚠️ 知情说明：显式传入的密码会作为工具参数传入大模型上下文，存在泄露风险，是否继续由使用者自行决定。成功后仅落盘 cookie 会话（config/当前激活实例/mys/session.json），密码不落盘。

        作用于当前激活实例；换账号用 switch_instance。多账号：先切到目标账号实例再登录，
        各账号实例的登录流程互相独立。

        Returns:
            status: 只会是下面四种取值，没有别的。

            status 是 success 时:这次把登录做成了。
                data: 恒为 null。登录后拿到的登录凭证不放在返回里。

            status 是 already_logged_in 时:本机已经保存着一份登录会话，并且它没有被打上过期标记。所以这次没有向米游社发起登录，也没有向米游社核实这份会话现在还能不能用。这时传进来的账号密码不会被使用，现在登录着的仍是本机原来那个账号。要在同一个账号实例里换成别的米游社账号，先用 mys_logout 登出，再调用本工具。
                data: 恒为 null。

            status 是 verification_required 时:米游社要求先完成人机验证，登录还没有完成。验证等待期间再调用本工具，不会重新发起登录，这次传进来的账号密码不会被使用，返回的还是同一个验证页地址。
                data: 验证页地址。其中:
                    url: 本机的验证页地址。这个页面由本工具在本机临时提供，不是米游社网站的页面，本工具会自动尝试用系统浏览器打开它。浏览器有没有打开成功，从本工具的返回里看不出来。使用者在页面上完成验证后，登录会在后台自动继续，不需要再调用本工具。验证可能被要求重复解题，最多 3 次。验证有没有通过，本工具不会另行通知:之后调用 mys_get_characters 确认登录结果。

            status 是 error 时:这次没有登录成功，原因写在 message 里。本机已经保存的登录数据不会被改动或清除。账号和密码没有凑齐(没有传，配置里也没有填)时，也是这个状态，这时不会向米游社发登录请求。原因也可能是上一次人机验证没有通过(包括连续 3 次没通过):那次失败不会当场返回，而是记下来，等之后调用本工具或取米游社数据的工具时，才以这个状态返回，并且只返回这一次。返回它的那次调用没有发起登录。
                data: 恒为 null。
        """
        controller = _get_controller(backend)  # 先对齐（切实例并刷新实例级配置），账密缺省来源在其后读取才指向激活实例
        needs_fallback = username is None or password is None
        return controller.login(
            username,
            password,
            credential_fallback=(lambda: _game_account_credentials(backend)) if needs_fallback else None,
        )

    @mcp.tool(annotations=ToolAnnotations(destructive_hint=True, title="登出米游社"))
    def mys_logout() -> dict:
        """登出米游社账号：清除本机保存的登录会话与角色定位缓存。操作类(会删除本机保存的登录会话文件，不向米游社发任何请求)。作用于当前激活实例；换账号用 switch_instance。

        幂等。验证等待期间登出 = 取消验证：状态复位、验证页关闭，此后的迟到
        验证结果不会静默重建会话。设备锚（device.json）保留，不随登出轮换。

        Returns:
            status: 只会是 success，没有别的取值。没有登录会话时调用，返回的也是 success。所以从返回看不出调用前有没有登录会话。
            data: 恒为 null，本工具没有要返回的数据。
        """
        return _get_controller(backend).logout()

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title="获取角色列表"))
    def mys_get_characters() -> dict:
        """获取崩坏:星穹铁道角色列表（等级/稀有度/星魂数/命途/属性/光锥摘要）——账号练度概况查询：评估账号练度成色、配队选人、养成检查时用本工具就够了，要遗器、星魂、行迹这类明细用 mys_get_roster_detail。观察类(只读;不操作游戏，不改动任何设置;会联网向米游社取数据，登录过期时会在本机的登录会话文件里记一个过期标记)。作用于当前激活实例；换账号用 switch_instance。本工具不清除任何本机数据。

        Returns:
            status: 只会是下面四种取值，没有别的。

            status 是 success 时:这次取到了角色列表。
                data: 角色列表，每一项是一名角色，顺序就是米游社返回的顺序，本工具没有重新排序。空列表不是出错，只是米游社这次没有返回任何角色。列表属于当前激活实例登录的米游社账号名下的崩坏:星穹铁道国服游戏账号。同一个米游社账号绑定了多个游戏账号时，取米游社那边标为选用的那一个，没有标记的取第一个;取到哪一个会记在本机，之后的调用直接用记下的这一个，重新登录成功后才会重新取。从返回里看不出取的是哪一个游戏账号。每项有:
                    id: 角色的数字编号，是游戏内部的编号。character_lookup 按数字编号查角色用的就是它，可以直接把这里的值传给那个工具的 query 参数。
                    name: 角色的中文名。mys_get_roster_detail 的 names 参数按这个名字精确匹配，要用时照抄这里的名字。
                    level: 角色的等级。
                    rarity: 角色的稀有度，数值就是星数。
                    rank: 角色的星魂数。
                    element: 角色的属性，用英文标识表示。
                    base_type: 角色的命途，用数字编号表示。
                    equip: 这个角色当前装备着的光锥，只有下面四项;为 null 表示这个角色没有装备光锥。其中:
                        name: 光锥的名字，照米游社给的文字。要查这把光锥的效果，把它传给 cone_lookup 的 query 参数。
                        level: 光锥的等级。
                        rank: 光锥的叠影数。它和角色自己的 rank 名字相同、意思不同，角色的 rank 是星魂数。
                        rarity: 光锥的稀有度，数值就是星数。
                    element_cn: 角色属性的中文名。它不是米游社给的，是本工具按 element 在本机的对照表里查出来的。对照表里没有这个标识时(比如游戏新出了属性、对照表还没跟着更新)，值是「未知元素」加一个括号，括号里是那个英文标识;这不是游戏里的属性名，米游社给的原始标识看 element。
                    base_type_cn: 角色命途的中文名，来源同 element_cn，是本工具按 base_type 在本机的对照表里查出来的。对照表里没有这个编号时，值是「未知命途」加一个括号，括号里写着 bt= 和那个编号。

            status 是 verification_required 时:之前调用 mys_login 时米游社要求人机验证，使用者还没有完成，登录没有完成。这次调用没有向米游社取数据。使用者在验证页上完成验证后，登录会在后台自动继续;之后调用本工具确认结果:验证通过，本工具才向米游社取数据;验证没有通过，本工具返回 error，并且只返回那一次。使用者在验证页上取消验证时，这次登录作废，本工具不会提示这件事:之后调用本工具，从返回里看不出有过这次取消，登录还是没有完成，要重新调用 mys_login。
                data: 验证页地址。其中:
                    url: 本机验证页的地址，和 mys_login 返回 verification_required 时给的是同一个地址。这个页面由 mys_login 在本机临时提供，不是米游社网站的页面。调用本工具不会打开它;页面没有打开时，把这个地址交给使用者，让使用者在浏览器里打开。

            status 是 session_expired 时:登录已经过期，这次没有取到角色列表。可能是米游社这次明确说登录失效了，也可能是本机的登录会话之前就记了过期标记，这次根本没有向米游社发请求。过期标记记下之后，本工具不再向米游社发请求，一直返回这个状态，直到调用 mys_login 重新登录成功。
                data: 恒为 null。

            status 是 error 时:这次没有取到角色列表，原因写在 message 里。原因可能是上一次人机验证没有通过(包括连续 3 次没通过):那次失败不会当场返回，而是记下来，等之后调用本工具或其它取米游社数据的工具时，才以这个状态返回，并且只返回这一次;返回它的那次调用没有向米游社取数据。原因也可能是向米游社取数据没有成功，具体原因写在 message 里。其中米游社返回错误码 1034 时，是米游社要求先做风控验证:这种验证本版本没有实现，不会有验证页，只能稍后重试或反馈。
                data: 恒为 null。
        """
        return _get_controller(backend).get_characters()

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title="获取角色名册明细"))
    def mys_get_roster_detail(
        names: Annotated[list[str] | None, Field(description=(
            "角色中文名列表（与名册 name 精确匹配）；传了只返回点中角色的明细，"
            "不传或传空列表返回全部角色"))] = None,
    ) -> dict:
        """获取崩坏:星穹铁道全角色名册明细（每名角色的遗器六件套词条明细/位面饰品/星魂/行迹/属性面板，词条与面板属性均为中文名，含套装名与已激活套装效果）——账号练度全量明细：练度评估/缺口分析/毕业面板对照用这个全量入口（角色概况用 mys_get_characters 即可）。全量回包约 1MB，会被客户端截断（只能看到开头少数角色）：只要少数角色的明细（如实打前复查阵容练度、逐角色缺口分析）必须传 names 只取所需；点名未命中名册的角色在 message 里列出，不影响其余角色。会话过期时返回 session_expired 并提示重新登录，不清除任何本机数据。

        Returns:
            统一信封 ``{"status","message","data"}``：
            - ``success``：``data`` 为角色明细数组（传 names 时只含点中的角色，
              未点中的不出现），每项为轻口径十字段
              （id/name/level/rarity/rank/element/element_cn/base_type/
              base_type_cn/equip）加六组明细：relics（遗器六件套，每件含
              主/副词条 name_cn/value/times）、ornaments（位面饰品，与
              遗器同构）、ranks（星魂全量含解锁状态）、skills（行迹类型
              与分段文案）、properties（属性面板 base/add/final 字符串值）、
              set_effects（已激活套装效果聚合，无任何激活档为空列表）；
            - ``verification_required``：登录验证等待中，``data.url`` 为本机
              验证页地址（本次调用未发起数据请求）；
            - ``session_expired``：会话已过期，仅打标记提醒重新登录（mys_login），
              本机数据不受影响；
            - ``error``：接口业务失败；数据接口触发风控验证（1034）时返回
              专属提示（本版本未实现该验证链）。
        """
        return _get_controller(backend).get_roster_detail(names)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True, title="评估遗器有效词条"))
    def mys_evaluate_relic_substats(
        criteria: Annotated[list[dict], Field(description=(
            "每角色一条口径的列表，每条含：character_name（角色中文名，对名册精确匹配，"
            "重复出现返回 error）；effective_substats（有效词条清单，元素为词条标准名、"
            "词条别名或口径包名，如「暴击率」「大攻击」「双暴攻」，清单的补集一律视为无效）；"
            "main_stat_expectations（可选，部位中文名（躯干/脚部/位面球/连结绳）→ 可接受"
            "的主词条标准名数组，缺省则该角色跳过主词条核对）；stat_thresholds（可选，"
            "词条标准名或别名 → 毕业线数值，口径 = 主词条（若同名）与副词条的词条求和）。"
            "空列表返回 error"))],
        roster_data: Annotated[list[dict] | None, Field(description=(
            "mys_get_roster_detail 返回的 data（角色明细数组，可为按 names "
            "过滤后的子集）；缺省则本工具自动拉取"))] = None,
    ) -> dict:
        """评估遗器副词条的命中情况——按传入的每角色有效词条口径，对名册遗器明细做确定性计数：命中数/浪费分布/主词条核对/毕业线对照。口径由调用方提供（取自 sr-od-game-coach 角色档的「有效口径」行，可按阵容定位调整），本工具不内置任何默认口径；未传口径的角色不评估。`roster_data` 可传 `mys_get_roster_detail` 已拉取的结果避免重复请求；不传则工具自动拉取。

        Returns:
            统一信封 ``{"status","message","data"}``：
            - ``success``：``data`` 含 ``results``（角色名 → 评估结果：
              total_rolls/effective_hits/hit_ratio/hits_by_stat/
              wasted_rolls_by_stat/main_stat_check/threshold_report/
              weakest_piece/warnings/verdict）与 ``not_found``（传入口径但
              名册不存在的角色名）与 ``team_summary``（按命中占比升序的全队
              排序）；success message 模板「共评估 N 名角色，M 名未命中名册」。
            - ``session_expired`` / ``verification_required``：仅自拉名册
              路径，controller 状态原样透传（处理方式同
              ``mys_get_roster_detail``）。
            - ``error``：名册拉取业务失败（1034 等原样透传）；
              ``criteria`` 为空列表；``criteria`` 存在重复 ``character_name``
              （message 列出重复名）；``roster_data`` 结构非法（message
              提示应传 ``mys_get_roster_detail`` 返回的 ``data`` 字段内容
              ——角色明细数组）。
        """
        if roster_data is None:
            fetched = _get_controller(backend).get_roster_detail()
            if fetched.get('status') != 'success':
                return fetched
            roster_data = fetched.get('data')
        return evaluate(roster_data, criteria)
