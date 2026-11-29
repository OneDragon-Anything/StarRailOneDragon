"""货币战争 位面情报采集 op(位面详情屏纯识别,6 node 管线)。

职责:在「货币战争-位面详情」屏恒全采三位面情报:
- **三位面 boss**:每识别 node 点该位面卡 → 认一遍这一帧(节点条 + 详情条;读法在
  ``obs/cw_plane_detail_obs.read_plane_detail_frame``,和 ``analyze_screen`` 读这个画面是同一份)→
  点节点条最右一格(位置先验「首领 = 位面最后节点」)→ 再认一遍 → 详情条类型名标签验「首领」→
  大图标 SIFT 交叉核对 cw_boss_avatar 模板库(锁态小图 SIFT 特征坍缩认不出,
  大图标增熵破局)。**boss 节点多种渲染态**:图鉴头像态(SIFT 命中)与
  变体渲染(节点=金色纹章图案等)——大图标 SIFT 未命中 = 模板库缺该
  公司/该渲染(图鉴 20 公司外的新赛季公司属此因;深渊育种科技已实机
  补采,其余变体仍缺口),属**识别能力缺口** 非「游戏侧不透露身份」,
  证据帧 = sr-od-test/screens/货币战争-位面详情/位面详情-纹章风头像-
  run30.png。各态统一走同一失败语义:**识别
  失败 = node 重试,耗尽 = op fail 响亮暴露,无 None/占位/降级分支**
  (把识别失败降级为 None 违反对账真值纪律;模板库未覆盖的 boss,
  含该 boss 的对局接管会响亮失败,属预期失败暴露);
- **敌人词缀**:位面详情词缀横条随采(位面1 同帧读一次,词缀不随位面卡
  切换变;空 = 无词缀,上报走幂等门);
- **位面节点带**/难度参考值:节点序列随采存(上报 node 统一落账);难度
  参考值每个识别 node 同帧顺带读(上报 node 逐位面落账;生产难度主源 =
  备战画面敌方难度读数两级管线不变)。

入口/出口契约:
- 入口:已在位面详情屏(前提;开/关转场归编排 op CwEntryPlaneIntel,
  本 op 不开屏不关屏)。入口 node 内置门:非位面详情屏 = round_fail +
  存证截图(调用时机错误,不进重试空转);
- 出口:留在位面详情屏(关闭归编排 op);上报经
  :func:`report_screen_plane_intel_obs` 写门落状态容器(唯一一份写门住
  kernel 屏文件),台账/难度/词缀登记走 session 通道(上报 node 簇,
  best-effort 不阻塞上报主链)。

节点图(6 node,@node_from 显式边):识别位面1 → 点开位面2 → 识别位面2
→ 点开位面3 → 识别位面3 → 上报。点开节点带转移证据(查看位面联动:
查看态白环命中位优先、当前位面金环兜底,命中位 = 目标位面——环的
渲染语义见画面档,信号不依赖 OCR 参数);识别失败重试预算:识别 node = 3、
点开 node = 2,耗尽 = op fail(瞬时噪声由框架重试覆盖)。

坐标全走 screen_info area;首领节点的圆心从节点条读数里取(节点数随位面/投资策略变,不硬编码)。

sim 形态:读法经 ``cw_sim_ports.sim_or_live_plane_intel_view`` 改道(后端状态副本直出一份和认一遍
同形的读数:正在看的位面/节点条/词缀/详情条标签/首领名,真值零识别直出);位面卡/首领节点两处
直连点击在 sim 改走 ``click_answer`` 点击源。实机读链 = 认一遍本身(未装后端 = 分支不触)。
"""
import contextlib
import logging
import time
from typing import ClassVar

from cv2.typing import MatLike

from one_dragon.base.geometry.point import Point
from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from sr_od.application.currency_war.kernel.cw_game_state import (
    gs_of_ctx,
)
from sr_od.application.currency_war.kernel.cw_node_schedule import NODE_KINDS
from sr_od.application.currency_war.kernel.cw_screen_report.plane_intel import (
    CwScreenPlaneIntelObs,
    report_screen_plane_intel_obs,
)
from sr_od.application.currency_war.obs.cw_plane_detail_obs import (
    PlaneDetailFrameReading,
    read_plane_detail_frame,
    read_viewing_plane,
)
from sr_od.application.currency_war.operations.cw_operation_base import CwOperation
from sr_od.application.currency_war.sim import cw_sim_ports
from sr_od.context.sr_context import SrContext

_log = logging.getLogger(__name__)

#: 位面详情屏(画面档 currency_war_plane_detail.yml)
_PD_SCREEN: str = '货币战争-位面详情'
#: 三张位面卡 area(点位面卡中心切换查看位面;节点带随查看位面切换)
_PLANE_CARD_AREAS: tuple[str, ...] = ('按钮-位面卡1', '按钮-位面卡2', '按钮-位面卡3')

#: 节点条读数里的图标名 → 节点台账用的词(台账词汇表 = ``cw_node_schedule.NODE_KINDS``)。
#: 表外的图标名(幕后茶歇和四种没核实名字的图标、unknown)台账里没有对应的词,写空。
_LEDGER_KIND_BY_ICON: dict[str, str] = {kind: kind for kind in NODE_KINDS}

# 用户定值等待(切卡动画短):点位面卡/首领节点后等动画落定再读。
_PLANE_SWITCH_WAIT_S: float = 2.0
_BOSS_CLICK_WAIT_S: float = 1.5


class CwScreenPlaneIntel(CwOperation):
    """位面详情纯识别(6 node 管线;中断恢复的对局补采识别本体,编排归
    起点:货币战争-位面详情画面(中断恢复补采);终点:识别完成上报状态容器(返回主循环)。
    CwEntryPlaneIntel)。"""

    SCREEN_NAME: ClassVar[str] = _PD_SCREEN

    def __init__(self, ctx: SrContext):
        CwOperation.__init__(self, ctx, op_name='货币战争-位面情报采集')
        # 三位面 boss 身份(3 槽保位;识别 node 只落非 None 值,失败即 op
        # 级响亮失败——到上报节点时三槽恒全有值,状态容器侧 None 槽语义 =
        # 简报源未读得,不由本 op 产生)。
        self._plane_bosses: list[str | None] = [None, None, None]
        self._affixes: list[str] = []     # 词缀横条(位面1 同帧读一次)
        # 位面节点序列采集面(键 = 位面号 1 基;值 = 槽类型序,下标 i =
        # 第 i+1 轮;上报 node 经台账口统一落账并回填 boss 位)。
        self._detail_seqs: dict[int, list[str | None]] = {}
        # 敌人难度参考值采集面(键 = 位面号 1 基;识别 node 同帧顺带读,
        # 上报 node 逐位面落账)。
        self._difficulty_refs: dict[int, int] = {}
        # 上报节点产物(统一形态观察类,挂实例属性供测试与留存证据)。
        self._obs: CwScreenPlaneIntelObs | None = None

    # ---- 内部工具 -------------------------------------------------------

    def _area_center(self, area_name: str, screen_name: str = _PD_SCREEN) -> Point | None:
        """screen_info area → 中心点(坐标单一源;无 area → None)。"""
        from sr_od.application.currency_war.kernel.cw_obs_core import _area_rect
        r = _area_rect(self.ctx, area_name, screen_name)
        if r is None:
            return None
        return Point((r.x1 + r.x2) // 2, (r.y1 + r.y2) // 2)

    def _pd_view(self) -> PlaneDetailFrameReading | None:
        """位面详情读数的 sim 改道口(``sim_or_live_plane_intel_view`` 一行封装):装了后端 =
        后端按状态副本直接给的读数(和认一遍同形);实机 = None(调用点判 None 走真读画面)。"""
        return cw_sim_ports.sim_or_live_plane_intel_view(lambda: None)

    def _read_frame(self, screen: MatLike) -> PlaneDetailFrameReading:
        """认一遍这一帧:装了模拟后端 = 后端直出;实机 = 真读画面。"""
        pd = self._pd_view()
        return pd if pd is not None else read_plane_detail_frame(self.ctx, screen)

    def _selected_plane_no(self, screen: MatLike) -> int | None:
        """当前查看位面号判据(1 基)| None(未联动)。判法在 ``read_viewing_plane``:
        查看态白环命中位优先,当前位面金环兜底;sim 改道 = 后端直出。

        点「已生效」必须验联动:点击可能没落,下一个识别节点会在错误位面上继续跑;两族环全 miss =
        未联动(过渡帧/动画中),由调用方按未联动处置。
        """
        pd = self._pd_view()
        if pd is not None:
            return pd.viewing_plane
        return read_viewing_plane(self.ctx, screen)

    def _select_plane(self, plane_no: int) -> OperationRoundResult | None:
        """点位面卡切换查看位面 + 转移证据(查看位面联动)。

        点「已生效」必须验联动:点击可能没落,下一个识别节点会在错误
        位面上继续跑。证据 = 查看位面判据命中位 == 目标位面(白环优先/
        金环兜底,见 :meth:`_selected_plane_no`);未联动 = round_retry
        (点开 node 重试账),None = 已切换继续。
        """
        card = self._area_center(_PLANE_CARD_AREAS[plane_no - 1])
        if card is None:
            return self.round_fail(
                f'位面卡 area 缺失:{_PLANE_CARD_AREAS[plane_no - 1]}')
        if cw_sim_ports.mechanical_io_allowed():
            self.ctx.controller.click(card)
        else:
            # sim:位面卡点击 = 后端点击源(切卡 → 详情条联动),必须过
            # click_answer 端口(sim/sim-design.md §6 直连旁路逐点 port 检查);
            # 联动证据由下方 _selected_plane_no 复查承接。
            cw_sim_ports.click_answer(
                self, _PD_SCREEN, _PLANE_CARD_AREAS[plane_no - 1], None, None)
        time.sleep(_PLANE_SWITCH_WAIT_S)
        screen = self.screenshot()
        if self._selected_plane_no(screen) == plane_no:
            return None
        return self.round_retry(
            f'位面{plane_no}卡已点但查看位面未联动(白环/金环判据无命中或位面不符),重重点')

    def _boss_node_center(self, nodes: list[dict] | None = None) -> Point | None:
        """节点条最右一格(首领,位置先验)的圆心;读数里的坐标已经是 1080p 绝对坐标。

        位置先验(最右=首领):点开以后的详情条标签验证承接先验失效(标签非首领
        → node 重试账)。
        """
        if not nodes:
            return None
        last = nodes[-1]
        return Point(int(last['cx']), int(last['cy']))

    def _recognize_current_plane(self, plane_no: int) -> OperationRoundResult:
        """单位面识别(现机制复用,识别 node 1/3/5 共用体)。

        流程:认一遍 → 点节点条最右一格(首领)→ 再认一遍 → 详情条标签验「首领」→
        大图标 SIFT。失败语义(响亮暴露,无 None/占位/降级分支):节点条读不出 /
        标签未读出 / 非首领 / SIFT 未命中 = round_retry(识别 node 重试账,
        耗尽 = op fail)。第一帧同帧顺带采集:词缀横条(仅位面1)、敌人难度
        参考值(逐位面)、节点序列采集面(上报 node 统一落账)。
        """
        screen = self.screenshot()
        reading = self._read_frame(screen)
        boss_pt = self._boss_node_center(reading.nodes)
        if boss_pt is None:
            return self.round_retry(f'位面{plane_no} 节点条未读出(过渡帧/渲染态)')
        if not self._affixes and plane_no == 1:
            # 采集名 = 纠名后的规范名(状态容器与效果账本都吃规范名);读到了但有纠不回
            # 名单的名字时本帧不采(半截名单会把对局状态里那份顶掉),下一轮补采重读。
            self._affixes = list(reading.affixes_canonical or [])
            if self._affixes:
                _log.info('[cw-plane-intel] 词缀随采(位面详情横条):%s',
                          self._affixes)
            elif reading.affixes:
                _log.info('[cw-plane-intel] 词缀纠名失败(有对不上名单的名字),本帧不采:%s',
                          reading.affixes)
        # 敌人难度参考值(同帧顺带;只存参考,生产难度主源 = 备战画面敌方难度读数
        # 两级管线不变;sim 未建模 = 读数里恒 None,本读只在实机有意义)。
        if reading.difficulty_ref is not None:
            self._difficulty_refs[plane_no] = reading.difficulty_ref
        # 节点序列采集面:该位面全节点预览序列随采随存(上报 node 统一落账
        # 并按位置先验回填 boss 位)。
        self._detail_seqs[plane_no] = [
            _LEDGER_KIND_BY_ICON.get(n['type']) for n in reading.nodes]
        if cw_sim_ports.mechanical_io_allowed():
            self.ctx.controller.click(boss_pt)
        else:
            # sim:首领节点点击 = 后端点击源(详情条「首领」标签呈现态),
            # 必须过 click_answer 端口(sim/sim-design.md §6 直连旁路逐点 port 检查)。
            cw_sim_ports.click_answer(
                self, _PD_SCREEN, '区域-节点条', None, None)
        time.sleep(_BOSS_CLICK_WAIT_S)
        self.screenshot()
        after = self._read_frame(self.last_screenshot)
        label = after.node_type_label
        if not label:
            return self.round_retry(
                f'位面{plane_no} 详情条类型名未读出(过渡帧/OCR失败)')
        if '首领' not in label.replace(' ', ''):
            return self.round_retry(
                f'位面{plane_no} 点到的非首领节点(标签={label}),位置先验失效兜底')
        name = after.boss_icon_name
        if name is None:
            return self.round_retry(
                f'位面{plane_no} 大图标 SIFT 未命中(模板库缺该风格或瞬态噪声)')
        self._plane_bosses[plane_no - 1] = name
        return self.round_success(f'位面{plane_no} boss={name}')

    # ---- 节点图(6 node 管线) -------------------------------------------

    @operation_node(name='识别位面1', is_start_node=True, node_max_retry_times=3)
    def recognize_plane_1(self) -> OperationRoundResult:
        """入口门(非位面详情屏 = 调用时机错误,存证后 fail 不空转)→
        选中位面卡1(进屏初始选中位面随接管时点变,恒点卡1 保证从
        位面1起采)→ 识别位面1。"""
        screen = self.last_screenshot
        if not self.round_by_find_area(
                screen, _PD_SCREEN, '标识-位面详情标题',
                crop_first=False).is_success:
            self.save_screenshot()   # 存证:调用者看 status 即知画面错在哪
            return self.round_fail(
                f'不在{_PD_SCREEN}(调用时机错误:编排 op 须先打开位面详情)')
        rs = self._select_plane(1)
        if rs is not None:
            return rs
        return self._recognize_current_plane(1)

    @node_from(from_name='识别位面1')
    @operation_node(name='点开位面2', node_max_retry_times=2)
    def open_plane_2(self) -> OperationRoundResult:
        """点开位面卡2(带转移证据:查看位面联动到卡2)。"""
        rs = self._select_plane(2)
        return rs if rs is not None else self.round_success('位面2已选中')

    @node_from(from_name='点开位面2')
    @operation_node(name='识别位面2', node_max_retry_times=3)
    def recognize_plane_2(self) -> OperationRoundResult:
        """识别位面2(同识别体)。"""
        return self._recognize_current_plane(2)

    @node_from(from_name='识别位面2')
    @operation_node(name='点开位面3', node_max_retry_times=2)
    def open_plane_3(self) -> OperationRoundResult:
        """点开位面卡3(带转移证据:查看位面联动到卡3)。"""
        rs = self._select_plane(3)
        return rs if rs is not None else self.round_success('位面3已选中')

    @node_from(from_name='点开位面3')
    @operation_node(name='识别位面3', node_max_retry_times=3)
    def recognize_plane_3(self) -> OperationRoundResult:
        """识别位面3(同识别体)。"""
        return self._recognize_current_plane(3)

    @node_from(from_name='识别位面3')
    @operation_node(name='上报')
    def report(self) -> OperationRoundResult:
        """整理观察数据上报:写门落状态容器(gs 通道)+ 台账/难度/词缀登记
        (session 通道,与写门同居本簇但分通道;异常口径 = best-effort,
        台账/登记异常不阻塞上报主链)。

        写门 = :func:`report_screen_plane_intel_obs`(唯一一份,住 kernel
        屏文件):boss 已有真值不覆写、词缀幂等门。session 缺席(不在对局)
        = 无处落真值,响亮 fail 不静默丢。
        """
        sess = getattr(getattr(self.ctx, 'cw_match', None), 'session', None)
        if sess is None:
            self.save_screenshot()
            return self.round_fail('上报时无对局 session(不在对局中),真值无处落')
        obs = CwScreenPlaneIntelObs(on_screen=True, screen=self.last_screenshot,
                                    plane_bosses=list(self._plane_bosses),
                                    enemy_affixes=list(self._affixes))
        self._obs = obs
        report_screen_plane_intel_obs(gs_of_ctx(self.ctx, sess), obs)
        # 节点序列台账落账(session 通道):详情条源 + boss 位按「首领 =
        # 位面最后节点」位置先验回填(回填依据 = 本 op 标签验证语义)。
        with contextlib.suppress(Exception):
            from sr_od.application.currency_war.kernel.cw_exec_state import (
                fill_boss_by_position,
                ledger_update_plane,
            )
            for _p, _seq in sorted(self._detail_seqs.items()):
                _changed = ledger_update_plane(
                    sess, _p, fill_boss_by_position(_seq), 'plane_detail')
                _log.info('[cw-plane-intel] 台账落账 p%d(%s)%s:%s',
                          _p, 'plane_detail',
                          '(有变更)' if _changed else '(无变更)',
                          fill_boss_by_position(_seq))
        # 敌人难度参考值逐位面落账(session 通道)。
        with contextlib.suppress(Exception):
            from sr_od.application.currency_war.kernel.cw_exec_state import (
                get_node_ledger,
            )
            _ledger = get_node_ledger(sess)
            if _ledger is not None:
                for _p, _dv in sorted(self._difficulty_refs.items()):
                    _ledger.difficulty_ref[_p] = _dv
                    _log.info('[cw-plane-intel] 位面%d 敌人难度参考=%d', _p, _dv)
        # 词缀效果账本登记(上报后登记;中断恢复的对局这是词缀登记唯一活源——
        # 简报侧登记插入位置在中断恢复的对局不运行)。命中结构化注册才入账本,登记
        # 体按已登记条目幂等(补采重跑不双登记;登记面纪律 =
        # 效果域词缀源同轨,skill effect-inventory.md §6)。
        if self._affixes:
            with contextlib.suppress(Exception):
                from sr_od.application.currency_war.kernel.cw_affix_effects import (
                    register_affixes_from_names,
                )
                _reg = register_affixes_from_names(sess, list(self._affixes))
                if _reg:
                    _log.info('[cw-plane-intel] 词缀效果账本登记: %s', _reg)
        return self.round_success(
            f'位面情报上报:boss={obs.plane_bosses} 词缀={obs.enemy_affixes}')
