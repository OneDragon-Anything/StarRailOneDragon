import math
from collections.abc import Callable
from typing import ClassVar

from cv2.typing import MatLike

from one_dragon.base.operation.operation_edge import node_from
from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils import str_utils
from one_dragon.utils.log_utils import log
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    ANGLE_DEPTH,
    EXPLORE_SCREEN,
    NEAR_DOOR_HALF_WIDTH_PX,
    SCAN_STEP_ANGLE,
    SCREEN_CENTER_X,
    DoorTarget,
    door_lateral_deviation,
    find_pink_door,
    is_against_door,
    is_door_bottom_shrinking,
    is_in_explore,
    read_area_text,
)
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation


class DivUniApproachDoor(SrOperation):
    """在对局探索画面走到粉色门「随意门」正前方,直到右下角出现
    「F 随意门」交互提示;做完停在对局探索画面、人站在门正前方。
    做法:没有交互提示时先往一个方向转镜头扫描找门板(每步 30 度转一圈,
    发起时门可能在搜索区外,背对门直走会越走越远),扫满一圈没看到再按
    当前朝向直走若干步(从出生点出发时朝向正对门,走到被门挡住提示就出);
    看到门板就对准它一步步走过去。看到门板(有进展)时扫描与直走计数清零,
    下一轮扫描从当时的朝向起重来(扫描目标按扫描起点记,不按出发朝向的
    绝对刻度——累计朝向转过一圈多也不会倒着转回去)。一次转向(扫描步、
    分轮补转)不超过 45 度:转镜头是开环的一次鼠标位移,要转的角度超过
    上限就分轮转,扫描步数不加、下一轮接着朝同一目标转。同一个门板
    框「看到、转过去丢了、又看到」到第 2 遍就不再朝它转:把看到它时的
    朝向记进放弃列表,接着扫描(斜着看的门在画面边上被截掉一半认得出、
    转到中间整条露出反而认不出,就是这种循环)。门板框高到占满搜索区高度
    是贴到门板上了:画面中心在门板框里、或贴着框时不转镜头只往前走——
    贴着门板转镜头转不动门板(人越近,转的角度里门板挪的越少);画面中心
    离框远是人偏在门板侧面,按偏差纠偏转向(框被搜索区边界截住时中心不能
    信,用没被截住的边减半个门宽还原门板中心),转不近就停手报失败;贴门
    阶段(转向与往前走)最多 8 轮。贴过门以后门板框不再占满高度、或看不到
    门板:门板还在画面里、画面中心在框里或贴着框时,撤贴门标记按没贴过门
    的走法重新对准走过去(纠偏转了一下框不再占满不是走过了门;贴门步数
    不清,撤后的往前走也计入它,重新贴上门走满 2 步照旧封顶);门板看不到、
    或画面中心离框远,上一轮往前走的是人走过了门,上一轮转的是镜头是人
    偏在门板侧面,连续 2 轮报失败,不再直走、不再扫描。
    起点:差分宇宙-探索;终点:差分宇宙-探索(右下角有「F 随意门」提示)。
    要从这一站的出生点发起(出生朝向正对门);打完仗人站在别处时先调
    DivUniReturnToSpawn 回出生点,再调本 op(出生朝向正对门,认门板与对准
    最稳)。事件做完以后人被挪到面朝门约 4 米处时,从原地发起也走得到
    (实机 6 次,门醒着;层操作单元 DivUniRunEventRegion 找过一轮画框以后
    就这么调);做完最后一个事件人站在原地没被挪走时,从原地发起也走得到
    (1 次)。人已经贴着门、或站在门边上时调本 op 也走得通:一上手找到
    门板就先判是不是贴着门(门板框高占满搜索区高度),贴着就不转镜头、
    只往前走,门醒着再走一两步提示就出,走满贴门步数仍无提示才报失败。
    「F 随意门」只在人物贴着门板正面时出现:离门 1.5~2 米、站在侧面或
    背面都不出。门的背面没有眼睛、把手在右,贴着背面提示永远不出。
    :param stop_check: 每轮动身(转向、往前走、扫描)前的检查回调,仅限
        代码内传入(MCP 传不了函数;编排方用,如 DivUniRunCombatRegion
        传认攻击框的检查)。参数是这一轮的截图,返回非空字符串 = 本 op
        立即以该字符串为状态成功收场(人停在原地、朝向不变,不转回出发
        朝向,不再做任何动作),返回 None = 照常走;不传时行为同没有回调。
        右下角有 F 提示的那一轮先判提示(是「随意门」就到位;是别的字就
        后退让开),不调回调,下一轮动身前再调。
    失败状态:
    - 失败时把镜头转回出发朝向,每轮转的角度不超过一次转向上限,一次转
      不满就分几轮转完,所以失败可能晚几轮才报出来;
    - 「走到门前超时…」:总轮数封顶(画面被别的窗口盖上、原地打转等);
    - 「不在对局探索画面…」:对局外的窗口盖了上来;
    - 「转了一圈没看到随意门」:转满一圈扫描加按朝向直走都没认出门板,
      可能这张图的光照下颜色不对,或门被挡住;
    - 「贴着门板走满 15 步也不出「随意门」提示,可能在门的背面」:一路
      对准门板走到贴住仍无提示,多半在门的背面;
    - 「贴到门板上,往前走满 2 步也不出「随意门」提示:门还睡着,或站在门
      的背面」:画面中心在门板框里(或贴着框)时只往前走、不转镜头,走满
      2 步仍无提示报这一条——人停在门板正面,门多半还睡着(这一站该做的
      事没做完),或站在门的背面;
    - 「贴着门板往前走时门板出了画面,人走过了门」:贴过门以后门板框不再
      占满搜索区高度、或看不到门板,上一轮往前走的连续 2 轮报这一条。
      随意门挡人:正对着门走、贴到门板上再往前走人不动;人没正对门时才会
      从门旁边走过去。贴着门板时门板框的上下两头被搜索区边界截断、所以
      占满高度;走过去以后门板回到远处,框变小或出画面,所以不再占满;
    - 「走到门跟前,人偏在门板侧面,没停在门板正面」:同上面那条「不再
      占满、看不到门板」的形态,但上一轮转的是镜头(人没走,门板不会自己
      出画面,是人偏在门板侧面);或画面中心离门板框远、纠偏转向转不近
      (连续 2 轮没靠近、或转满 4 轮)停手报这一条;
    - 「贴门阶段…满 8 轮…超时」:贴门以后转向与往前走加起来超过 8 轮仍无
      提示(贴门时门板框会跳,不让它一直转下去);
    - 「站到了别的交互点上(「X」),让不开」:后退横移让开 3 次仍踩在别的
      交互点上(门边常挨着「调查」这类交互点)。让开 = 后退 0.6 秒 + 横移,
      让开以后不前进也不再直走,直接扫描找门板;横移时长随次数加大
      (0.7、1.4、1.4 秒),前两次同一个方向、第三次才换方向防一侧是墙——
      左右交替会互相抵消,人还在原来的直线上,下次对准门走又踩进同一个
      交互点。
    消耗:零——只是走过去,不进门,人物位置变了。耗时约 1 分钟
    (封顶 80 轮、每轮约 1 秒,失败出口分轮转回最多再加 4 轮)。
    找门靠门板的粉色加形状(颜色函数 + 竖长的块,上下顶到搜索区边界的宽块
    也算):别的地图、别的光照下颜色可能不对,失败时看状态与存图,把截图
    交给建档的人调颜色范围。两片搜索区都没有结果时按顶条规则再找一次:
    门在正前方被人物挡住、只露出顶上一条时,顶条找得到(找到交整块的框、
    不按顶条区域裁)。
    到位只认「文本-交互对象」读到「随意门」;键帽后面是深色景物时模板
    认不出,文字读到也算到位。
    """

    #: 成功收场状态:已站在随意门正前方(出现 F 随意门提示)
    STATUS_AT_DOOR: ClassVar[str] = '已站在随意门正前方'
    #: 失败状态:贴门往前走以后门板出画面,人从门旁边走了过去
    STATUS_PAST_DOOR: ClassVar[str] = '贴着门板往前走时门板出了画面,人走过了门'
    #: 失败状态:人停在门板侧面没停在门板正面(上一轮转的是镜头,或纠偏转不近)
    STATUS_BESIDE_DOOR: ClassVar[str] = '走到门跟前,人偏在门板侧面,没停在门板正面'
    #: 失败状态的前半句:贴到门板上只往前走、走满贴门步数仍无「随意门」提示
    #: (完整失败状态 = 它 + ':门还睡着,或站在门的背面';层操作单元按它开头
    #: 匹配,拼自己的失败文字;句里的步数要和 MAX_AGAINST_DOOR_STEPS 一致)
    STATUS_AGAINST_NO_PROMPT: ClassVar[str] = (
        '贴到门板上,往前走满 2 步也不出「随意门」提示'
    )

    #: 「离开探索」连续这么多轮认不出对局探索(楼层文字与左面板两行都
    #: 认不出)才判画面被盖(对局外的窗口盖上来时它们都认不出,循环要停)
    LEFT_EXPLORE_ROUNDS: ClassVar[int] = 2
    #: 走到门前的总轮数封顶(每轮约 1 秒;扫描一圈 11 轮 + 直走 10 步 +
    #: 对准门连走 15 步都远走不满它,留足余量)
    MAX_WALK_ROUNDS: ClassVar[int] = 80
    #: 扫描累计封顶(步):出发朝向在扫描前已经看过,再往一个方向每步 30 度
    #: 转 11 步就把一圈看完;都看不到门板判失败
    MAX_SCAN_STEPS: ClassVar[int] = 11
    #: 扫满一圈没看到门板时按当前朝向直走的步数封顶:从出生点出发朝向正对
    #: 门,走到被门挡住提示就出;走满还没出回到扫描,由扫描封顶收场
    MAX_BLIND_STEPS: ClassVar[int] = 10
    #: 对准门板后连续往前走这么多步还没出提示:判可能在门的背面
    MAX_FORWARD_STEPS: ClassVar[int] = 15
    #: 站到别的交互点上,后退横移让开的封顶(次)
    MAX_SIDESTEPS: ClassVar[int] = 3
    #: 放弃过的朝向的屏蔽角(度):扫描停在与某次放弃朝向相差不足它的位置
    #: 时,认出的门板一律不算
    ABANDON_FACING_TOLERANCE_DEG: ClassVar[float] = 20.0
    #: 防镜头摆动:连续这么多次修正转向与上次方向相反,就不再转、直接往前走
    #: 一步(离门近时门板被窗框竖切两半,取最大块会在两半间来回摆)
    OPPOSITE_TURN_LIMIT: ClassVar[int] = 3
    #: 扫描与纠偏以外一次转向的角度上限(度):实机日志里对准门板的单次转向最大
    #: 34.0 度,取它再留十度余量——转镜头是开环的一次鼠标位移,一次转的
    #: 角度太大实际转不满(实机见过一次转 -266 度),超出就分轮转
    MAX_SINGLE_TURN_DEG: ClassVar[float] = 45.0
    #: 同一个门板框「看到、转过去丢了、又看到」到这个次数就放弃该朝向:
    #: 第一遍是真去找,第二遍确认它转不过去(实机一个门来回摆了 30 多遍)
    SAME_DOOR_RESIGHT_MAX: ClassVar[int] = 2
    #: 判「同一个门板框」的四边容差(像素):实机同一个门在反复重见里四边
    #: 相对首见最多漂 19 像素、相邻两次重见最多漂 9 像素,街对面装饰物的框
    #: 和门板框四条边最少也差 79 像素,取 30 同门并得住、装饰物并不进来
    SAME_BOX_TOLERANCE_PX: ClassVar[int] = 30
    #: 贴到门板上以后往前走的步数封顶:门板框刚占满高度时人离门还有 2 步多
    #: (门醒着时走到这一步再走 1 步提示就出),门挡人,贴到门板上再往前走
    #: 人不动,走满就报门睡着或站在门的背面
    MAX_AGAINST_DOOR_STEPS: ClassVar[int] = 2
    #: 画面中心在门板框里、或离框不超过这个像素(横向)算贴着门板正面,不转
    #: 镜头只往前走:人物挡住门板、只认到半块时框近边离画面中心 13~76 像素,
    #: 真偏在门板侧面时 160 像素以上(初值,样本少,按实机调)
    NEAR_BOX_GAP_PX: ClassVar[int] = 120
    #: 人偏在门板侧面时纠偏转向的轮数封顶(贴门转镜头转不动门板,不让它
    #: 一直转下去;初值,样本少,按实机调)
    MAX_BESIDE_DOOR_TURNS: ClassVar[int] = 4
    #: 人偏在门板侧面纠偏时,画面中心到门板框的距离一轮至少要缩短的比例
    #: (初值,样本少,按实机调)
    BESIDE_TURN_MIN_SHRINK_RATIO: ClassVar[float] = 0.2
    #: 人偏在门板侧面纠偏时,距离连续这么多轮没缩短够比例就停手报失败
    BESIDE_NO_SHRINK_ROUNDS: ClassVar[int] = 2
    #: 贴门阶段(转向与往前走)的总轮数封顶:贴门时门板框会跳(框被搜索区
    #: 边界截住时偏差按半宽还原,估计有误差),不让它一直转下去
    MAX_NEAR_DOOR_ROUNDS: ClassVar[int] = 8
    #: 贴过门以后连续这么多轮门板框不占满高度、或看不到门板,按上一轮动作
    #: 报「走过了门」或「人偏在门板侧面」(防一轮漏认;门挡人,人不动时
    #: 门板不会自己出画面)
    PAST_DOOR_ROUNDS: ClassVar[int] = 2

    #: 每轮动作的数值(往前走一步 0.5 秒;转完镜头等 0.5 秒;
    #: 让开别的交互点 = 后退 0.6 秒 + 横移,时长按下取)
    FORWARD_STEP_SECONDS: ClassVar[float] = 0.5
    TURN_SETTLE_WAIT: ClassVar[float] = 0.5
    SIDESTEP_BACK_SECONDS: ClassVar[float] = 0.6
    #: 让开的横移时长(秒),按让开的次数取下标 0/1/2:第 1 次 0.7、
    #: 第 2 次 1.4(方向同第 1 次)、第 3 次 1.4(换方向,防一侧是墙)
    SIDESTEP_SIDE_SECONDS: ClassVar[tuple[float, float, float]] = (0.7, 1.4, 1.4)

    def __init__(self, ctx: SrContext,
                 stop_check: Callable[[MatLike], str | None] | None = None):
        SrOperation.__init__(self, ctx, op_name='差分宇宙 走到随意门前')
        self._stop_check = stop_check  # 编排方注入的每轮动身前检查(类说明)
        # 循环节点的计数器在构造时初始化、节点里累加(框架每轮重跑整个节点函数)
        self._walk_rounds: int = 0  # 走到门前的总轮数
        self._miss_rounds: int = 0  # 连续认不出对局探索楼层类型的轮数
        self._scan_steps: int = 0  # 扫描转镜的累计步数
        self._scan_origin: float = 0.0  # 本轮扫描的起点朝向(度,相对出发朝向,右正左负;扫描计数清零时记成当时的累计朝向)
        self._blind_steps: int = 0  # 看不到门板时按当前朝向直走的累计步数
        self._forward_steps: int = 0  # 对准门后连续往前走的步数
        self._sidestep_steps: int = 0  # 已后退横移让开的次数(前两次同方向,第三次换方向)
        self._against_door_steps: int = 0  # 贴到门板上以后已往前走的步数(贴门计数,不让开时不复位)
        self._near_door: bool = False  # 这一局有没有贴过门(门板框占满高度见过一次就置真,让开时复位)
        self._near_door_released: bool = False  # 贴门标记撤过、还没重新贴上门(撤后的往前走计入贴门步数封顶)
        self._near_door_rounds: int = 0  # 贴门阶段转向与往前走加起来的轮数(让开时复位)
        self._past_door_rounds: int = 0  # 贴过门以后连续「框不占满或看不到门板」的轮数(贴门时复位)
        self._beside_turns: int = 0  # 偏在门板侧面纠偏已转镜头的轮数(靠回框近处后复位)
        self._beside_last_gap: int | None = None  # 上次纠偏转向那轮量到的画面中心到门板框距离(像素)
        self._beside_no_shrink_rounds: int = 0  # 纠偏转向后距离连续没缩短够比例的轮数
        self._last_near_action: str = 'walk'  # 贴门阶段上一轮动作('walk' 往前走 / 'turn' 转镜头),失败文字按它区分
        self._facing: float = 0.0  # 当前累计朝向(度,相对起点,右正左负)
        self._last_turn: float | None = None  # 上一次修正转向的角度(带符号)
        self._opposite_turns: int = 0  # 连续与上次方向相反的修正转向次数
        self._seen_door: DoorTarget | None = None  # 上一轮看到的门板,写日志用
        self._door_bottoms: list[int] = []  # 当前目标往前走时依次观测的门板下沿
        self._abandoned_facings: list[float] = []  # 判非门放弃过的朝向(度)
        self._last_sight: tuple[int, int, int, int] | None = None  # 上一次看到的门板框(判同一个框)
        self._resightings: int = 0  # 同一块门板框被「看到、转过去丢了、又看到」的次数(看到别的框时清零)
        self._sight_lost: bool = False  # 上一轮起没看到门板(重见只在丢过以后数,连续看到同一个框是正常走过去)
        self._pending_fail: str | None = None  # 失败出口里镜头还没转回出发朝向时要报的失败状态;没有待报的失败时是 None
        self._turn_back_left: float = 0.0  # 失败出口的镜头复位还剩多少度没转(带符号,右正左负;分轮续转期间每轮减去已转的,转完归零)

    @operation_node(name='起点判定', is_start_node=True, node_max_retry_times=3)
    def check_start(self) -> OperationRoundResult:
        screen = self.last_screenshot
        screen_name = self.check_and_update_current_screen(
            screen, screen_name_list=[EXPLORE_SCREEN])
        if screen_name == EXPLORE_SCREEN:
            return self.round_success(status='在对局探索')
        # 这张画面的标志线上有过连续几帧漏认的记录,用节点重试预算再看 3 轮
        return self.round_retry(status='起点不对或画面未认出,应在差分宇宙-探索画面,再看一轮', wait=1)

    @node_from(from_name='起点判定')
    @operation_node(name='走到门前')
    def walk_to_door(self) -> OperationRoundResult:
        if self._pending_fail is not None:
            # 失败出口的镜头复位还没转完:接着转剩下的,每轮不超过一次转向上限,
            # 转完才报记下的失败状态。放在总轮数计数与上限检查以前:续转的几轮
            # 不撞「走到门前超时」,不再存图换掉要报的状态;也不做对局探索检查、
            # 动身前检查——已经要失败了,不再做别的动作
            step = max(-DivUniApproachDoor.MAX_SINGLE_TURN_DEG,
                       min(DivUniApproachDoor.MAX_SINGLE_TURN_DEG, self._turn_back_left))
            self._turn_back_left -= step
            self._facing += step
            # 3D 场景转镜头没有屏上控件:按累计朝向的差值转回出发朝向(同 DivUniTurnView)
            self.ctx.controller.turn_by_angle(step)
            log.info('%s 镜头接着转回出发朝向(转 %.1f 度,还剩 %.1f 度)',
                     self.display_name, step, self._turn_back_left)
            if self._turn_back_left == 0:
                status = self._pending_fail
                self._pending_fail = None
                self._facing = 0.0
                return self.round_fail(status=status)
            return self.round_wait(status='失败收场前先把镜头转回出发朝向,下一轮接着转',
                                   wait=DivUniApproachDoor.TURN_SETTLE_WAIT)
        screen = self.last_screenshot
        self._walk_rounds += 1
        if self._walk_rounds > DivUniApproachDoor.MAX_WALK_ROUNDS:
            return self._fail_with_screenshot(
                f'走到门前超时,共 {DivUniApproachDoor.MAX_WALK_ROUNDS} 轮')
        # 每轮先确认还在对局探索:对局外的窗口盖上来时楼层文字与左面板两行
        # 都认不出,循环停下来失败,不会对着别的窗口一直转镜头
        if not is_in_explore(self.ctx, screen):
            self._miss_rounds += 1
            if self._miss_rounds >= DivUniApproachDoor.LEFT_EXPLORE_ROUNDS:
                return self._fail_with_screenshot('不在对局探索画面,可能弹出了别的窗口')
            return self.round_wait(status='画面离开对局探索,再确认一轮', wait=0.5)
        self._miss_rounds = 0

        # 在不在门前两条任一:键帽模板命中;或「文本-
        # 交互对象」读出「随意门」——键帽后面是深色景物时模板认不出。
        # 文字每轮只读一次,两个分支共用
        hint_found = self.round_by_find_area(
            screen, EXPLORE_SCREEN, '提示-交互键').is_success
        text = read_area_text(self.ctx, screen, EXPLORE_SCREEN, '文本-交互对象')
        if hint_found or str_utils.find_by_lcs(text, '随意门', percent=0.7):
            return self._handle_interact_hint(screen, text)
        if self._stop_check is not None:
            stop_status = self._stop_check(screen)
            if stop_status:
                log.info('%s 动身前检查回调拦下(%s),原地收场',
                         self.display_name, stop_status)
                return self.round_success(status=stop_status)
        return self._walk_towards_door(screen)

    def _handle_interact_hint(self, screen, text: str) -> OperationRoundResult:
        """有交互提示(键帽或文字认出):是随意门就到了,别的交互点后退横移让开。"""
        if str_utils.find_by_lcs(text, '随意门', percent=0.7):
            self._forward_steps = 0
            log.info('%s 出现随意门交互提示,到位', self.display_name)
            return self.round_success(status=DivUniApproachDoor.STATUS_AT_DOOR)
        if text == '':
            # 提示键帽在但文字没读到(识别偶发):再看一轮,总轮数封顶兜底
            return self.round_wait(status='交互提示文字未读到,再看一轮', wait=0.5)
        self._sidestep_steps += 1
        if self._sidestep_steps > DivUniApproachDoor.MAX_SIDESTEPS:
            return self._fail_with_screenshot(
                f'站到了别的交互点上(「{text}」),让不开')
        direction = 'a' if self._sidestep_steps <= 2 else 'd'
        side_seconds = DivUniApproachDoor.SIDESTEP_SIDE_SECONDS[self._sidestep_steps - 1]
        # 3D 场景后退、横移没有屏上控件,只能按方向键(模拟宇宙楼层移动同一做法);
        # 先退开当前交互点再横移,不再前进;让开后人退到门侧面,原「朝向正对
        # 门」的直走前提不成立,直走步数记满,下一轮看不到门板直接扫描;
        # 贴门阶段(贴过门记号、贴门步数、贴门轮数)一并复位,重新贴门从头数
        self.ctx.controller.move('s', DivUniApproachDoor.SIDESTEP_BACK_SECONDS)
        self.ctx.controller.move(direction, side_seconds)
        self._blind_steps = DivUniApproachDoor.MAX_BLIND_STEPS
        self._near_door = False
        self._near_door_released = False
        self._against_door_steps = 0
        self._near_door_rounds = 0
        self._past_door_rounds = 0
        self._reset_beside_door()
        self._last_near_action = 'walk'
        log.info('%s 交互提示是「%s」,后退横移让开第 %d 次(后退+横移%s %.1f 秒),接下来直接扫描找门',
                 self.display_name, text, self._sidestep_steps, direction, side_seconds)
        return self.round_wait(
            status=f'站到了别的交互点(「{text}」),后退横移让开第 {self._sidestep_steps} 次',
            wait=0.5)

    def _walk_towards_door(self, screen) -> OperationRoundResult:
        """没有交互提示:贴过门以后只按贴门走法走;没贴过门时,看不到门板
        先扫描、扫满一圈再直走,看到了对准走过去。"""
        door = find_pink_door(self.ctx, screen)
        self._seen_door = door
        if door is None:
            # 这轮没看到门板:重见的「丢」从这里算起(下一轮再看到同一块才算重见)
            self._sight_lost = True
        if self._near_door:
            # 贴过门以后门板框不占满高度、或看不到门板,是人偏了或走过了门:
            # 不直走、不扫描、不清贴门计数,按贴门走法收场
            return self._walk_against_door(door)
        if door is None:
            return self._scan_then_blind_walk('没看到门板')
        # 门板框高到占满搜索区(上下被边界截断)是贴到门板上了,进贴门
        # 走法:门醒着,往前一两步提示就出;门睡着或站在门的背面,走满
        # 步数报清楚原因
        if is_against_door(self.ctx, door):
            self._near_door = True
            self._near_door_released = False
            return self._walk_against_door(door)
        if self._update_resight(door):
            # 同一块门板框反复「看到、转过去丢了、又看到」:转过去它就变成
            # 认不出的窄条,放弃这个朝向,接着扫描(不清扫描计数,顺着往下走)
            self._abandoned_facings.append(self._facing)
            log.info('%s 同一个门板框%s转过去就丢第 %d 遍,放弃朝向 %.0f 度,接着扫描',
                     self.display_name, door, self._resightings, self._facing)
            return self._scan_next_step('这个朝向上的块转过去就丢,放弃')
        if self._is_facings_abandoned(self._facing):
            # 当前朝向刚判成不是门:不朝它直走,直接接着扫描
            return self._scan_next_step('门板在放弃过的朝向')
        # 有进展:扫描与直走计数清零,扫描序列由近及远、从当前朝向起重来
        # (起点记进 _scan_origin,累计朝向转过一圈多也不会倒着转回去)
        self._scan_steps = 0
        self._blind_steps = 0
        self._scan_origin = self._facing
        if not door.is_aligned:
            if self._should_skip_sway_turn(door.turn_angle):
                # 镜头在两块门板间来回摆:不再转,直接往前走
                self._opposite_turns = 0
                log.info('%s 修正转向连摆 %d 次,不再转,直接往前走',
                         self.display_name, DivUniApproachDoor.OPPOSITE_TURN_LIMIT)
                return self._step_forward(door)
            self._remember_turn(door.turn_angle)
            self._facing += door.turn_angle
            # 3D 场景对准没有屏上控件,按门板偏差换算的角度转镜头(同 DivUniTurnView)
            self.ctx.controller.turn_by_angle(door.turn_angle)
            log.info('%s 看到门板 %s 没对准,转 %.1f 度',
                     self.display_name, door, door.turn_angle)
            return self.round_wait(
                status=f'看到门板{door},偏差 {door.deviation_x:+d} 像素,转 {door.turn_angle:.1f} 度',
                wait=DivUniApproachDoor.TURN_SETTLE_WAIT)
        return self._step_forward(door)

    def _update_resight(self, door: DoorTarget) -> bool:
        """记「看到门板」的重见(私有):中间丢过一轮、再看到的框和上一次
        看到的四边相差都不超过 SAME_BOX_TOLERANCE_PX 才算同一块,重见数加 1;
        是别的框、或一直看到没丢过,重见数清零重记。返回重见数是否到
        SAME_DOOR_RESIGHT_MAX(该放弃这个朝向)。"""
        box = (door.x1, door.y1, door.x2, door.y2)
        same = (self._last_sight is not None
                and all(abs(box[i] - self._last_sight[i])
                        <= DivUniApproachDoor.SAME_BOX_TOLERANCE_PX
                        for i in range(4)))
        if same and self._sight_lost:
            self._resightings += 1
        elif not same:
            self._resightings = 0
            self._last_sight = box
        self._sight_lost = False
        return self._resightings >= DivUniApproachDoor.SAME_DOOR_RESIGHT_MAX

    def _walk_against_door(self, door: DoorTarget | None) -> OperationRoundResult:
        """贴到门板上(本轮或之前某轮门板框占满搜索区高度)的走法:框不占满
        或看不到门板时,门板还在画面里、画面中心在框里或贴着框就撤贴门标记
        重新对准走过去(不是走过了门),否则按上一轮动作报「走过了门」/
        「人偏在门板侧面」(连续 2 轮);框占满时画面中心在门板框里或贴着框
        就不转镜头只往前走(贴着门板转镜头转不动门板),离框远是人偏在门板
        侧面,纠偏转向转不近就停手报失败;贴门往前走满 2 步无提示报门睡着
        或站在门的背面;转向与往前走合计不超总轮数。"""
        if door is None or not is_against_door(self.ctx, door):
            if (door is not None
                    and self._door_center_gap(door)
                    <= DivUniApproachDoor.NEAR_BOX_GAP_PX):
                # 门板还在画面里、画面中心在框里或贴着框:不是走过了门(走过
                # 了门门板不可能还在画面正中),多半是纠偏转了一下、门板框不
                # 再占满高度。撤贴门标记,下一轮按没贴过门的走法重新对准走
                # 过去;贴门步数不清,撤后的往前走也计入它,封顶照旧
                self._near_door = False
                self._near_door_released = True
                self._past_door_rounds = 0
                log.info('%s 贴门以后门板框不再占满高度 %s,画面中心还在框近处,'
                         '撤贴门标记重新对准走过去', self.display_name, door)
                return self.round_wait(
                    status='贴门以后又看到整扇门,重新对准走过去', wait=0.3)
            self._past_door_rounds += 1
            if self._past_door_rounds >= DivUniApproachDoor.PAST_DOOR_ROUNDS:
                if self._last_near_action == 'turn':
                    # 转镜头那几轮人站着没走,门板不会自己出画面:是人偏在
                    # 门板侧面,不是走过了门
                    return self._fail_with_screenshot(
                        DivUniApproachDoor.STATUS_BESIDE_DOOR)
                return self._fail_with_screenshot(
                    DivUniApproachDoor.STATUS_PAST_DOOR)
            log.info('%s 贴过门以后%s,防一轮漏认,再看一轮',
                     self.display_name,
                     '没看到门板' if door is None else f'门板框不占满高度 {door}')
            return self.round_wait(
                status='贴过门以后门板出了画面,可能是走过了门或人偏在门板侧面,再确认一轮',
                wait=0.3)
        self._past_door_rounds = 0
        if self._against_door_steps >= DivUniApproachDoor.MAX_AGAINST_DOOR_STEPS:
            # 先看已经走了几步再决定走不走:走满还没提示直接报,不再往前
            return self._fail_with_screenshot(
                f'{DivUniApproachDoor.STATUS_AGAINST_NO_PROMPT}:门还睡着,或站在门的背面')
        deviation = door_lateral_deviation(door, NEAR_DOOR_HALF_WIDTH_PX)
        if self._near_door_rounds >= DivUniApproachDoor.MAX_NEAR_DOOR_ROUNDS:
            return self._fail_with_screenshot(
                f'贴门阶段转向与往前走满 {DivUniApproachDoor.MAX_NEAR_DOOR_ROUNDS} 轮'
                f'仍无「随意门」提示,超时')
        gap = self._door_center_gap(door)
        if gap <= DivUniApproachDoor.NEAR_BOX_GAP_PX:
            # 画面中心在门板框里、或贴着框(人物挡住门板、只认到半块):
            # 贴着门板转镜头转不动门板,不转只往前走
            self._reset_beside_door()
            return self._against_door_step(door, deviation)
        return self._turn_beside_door(door, deviation, gap)

    def _door_center_gap(self, door: DoorTarget) -> int:
        """画面中心到门板框近边的横向距离(像素,中心在框里时为 0)。"""
        if door.x1 <= SCREEN_CENTER_X <= door.x2:
            return 0
        if door.x1 > SCREEN_CENTER_X:
            return door.x1 - SCREEN_CENTER_X
        return SCREEN_CENTER_X - door.x2

    def _reset_beside_door(self) -> None:
        """回到门板正面(画面中心在框里或贴着框):偏侧纠偏的记账清零。"""
        self._beside_turns = 0
        self._beside_last_gap = None
        self._beside_no_shrink_rounds = 0

    def _turn_beside_door(self, door: DoorTarget,
                          deviation: int, gap: int) -> OperationRoundResult:
        """画面中心离门板框超过 NEAR_BOX_GAP_PX:人偏在门板侧面。按偏差纠偏
        转向;每轮看画面中心到门板框的距离,连续 2 轮没缩短够比例、或转满
        轮数还没靠近,停手报失败(贴着门板转镜头转不动门板)。"""
        if self._beside_last_gap is not None:
            if gap <= int(self._beside_last_gap
                          * (1 - DivUniApproachDoor.BESIDE_TURN_MIN_SHRINK_RATIO)):
                self._beside_no_shrink_rounds = 0
            else:
                self._beside_no_shrink_rounds += 1
                if self._beside_no_shrink_rounds >= DivUniApproachDoor.BESIDE_NO_SHRINK_ROUNDS:
                    return self._fail_with_screenshot(
                        DivUniApproachDoor.STATUS_BESIDE_DOOR)
        if self._beside_turns >= DivUniApproachDoor.MAX_BESIDE_DOOR_TURNS:
            return self._fail_with_screenshot(DivUniApproachDoor.STATUS_BESIDE_DOOR)
        turn_angle = math.degrees(math.atan(deviation / ANGLE_DEPTH))
        if self._should_skip_sway_turn(turn_angle):
            # 镜头在门板两边来回摆:不再转,直接往前走一步
            self._opposite_turns = 0
            log.info('%s 修正转向连摆 %d 次,不再转,直接往前走',
                     self.display_name, DivUniApproachDoor.OPPOSITE_TURN_LIMIT)
            return self._against_door_step(door, deviation)
        self._beside_last_gap = gap
        self._beside_turns += 1
        self._remember_turn(turn_angle)
        self._facing += turn_angle
        # 3D 场景对准没有屏上控件,按贴门偏差换算的角度转镜头(同 DivUniTurnView);
        # 转向那一轮不数贴门步数
        self.ctx.controller.turn_by_angle(turn_angle)
        self._near_door_rounds += 1
        self._last_near_action = 'turn'
        log.info('%s 贴到门板上%s,画面中心离框 %d 像素,人偏在门板侧面,'
                 '纠偏转 %.1f 度(第 %d 轮)',
                 self.display_name, door, gap, turn_angle, self._beside_turns)
        return self.round_wait(
            status=f'贴到门板上{door},画面中心离框 {gap} 像素,纠偏转 {turn_angle:.1f} 度',
            wait=DivUniApproachDoor.TURN_SETTLE_WAIT)

    def _against_door_step(self, door: DoorTarget, deviation: int) -> OperationRoundResult:
        """贴门往前走一步:不走 _step_forward 的 15 步计数与下沿观测,
        贴门步数单独记。"""
        self._against_door_steps += 1
        self._near_door_rounds += 1
        self._last_near_action = 'walk'
        # 3D 场景走路没有屏上控件,只能按住方向键(模拟宇宙楼层移动同一做法)
        self.ctx.controller.move('w', DivUniApproachDoor.FORWARD_STEP_SECONDS)
        log.info('%s 门板框占满高度,偏差 %+d 像素,往前走第 %d 步',
                 self.display_name, deviation, self._against_door_steps)
        return self.round_wait(
            status=f'贴到门板上{door},偏差 {deviation:+d} 像素,'
                   f'往前走第 {self._against_door_steps} 步',
            wait=0.3)

    def _scan_then_blind_walk(self, reason: str) -> OperationRoundResult:
        """看不到门板:先往一个方向每步 30 度转一圈扫描(发起时门可能在
        搜索区外,背对门直走会越走越远);扫满一圈没看到再按当前朝向直走
        (从出生点出发时朝向正对门,走到被门挡住 F 就出);直走满步回到
        扫描,由扫描封顶收场。"""
        if self._scan_steps < DivUniApproachDoor.MAX_SCAN_STEPS:
            return self._scan_next_step(reason)
        if self._blind_steps < DivUniApproachDoor.MAX_BLIND_STEPS:
            self._blind_steps += 1
            # 3D 场景走路没有屏上控件,只能按住方向键(模拟宇宙楼层移动同一做法)
            self.ctx.controller.move('w', DivUniApproachDoor.FORWARD_STEP_SECONDS)
            log.info('%s %s,扫满一圈没看到,按当前朝向直走第 %d 步',
                     self.display_name, reason, self._blind_steps)
            return self.round_wait(
                status=f'{reason},扫满一圈没看到门板,按当前朝向直走第 {self._blind_steps} 步',
                wait=0.3)
        return self._scan_next_step(reason)

    def _scan_next_step(self, reason: str) -> OperationRoundResult:
        """往一个方向转 30 度看下一步(扫描封顶时在这里判失败)。扫描目标 =
        扫描起点 + 30 × 已走步数(起点在扫描计数清零时记成当时的累计朝向)。
        一次要转的角度超过上限时只转上限、步数不加,下一轮接着朝同一目标转
        (转镜头是开环的一次鼠标位移,一次转的角度太大实际转不满)。"""
        target = self._scan_origin + SCAN_STEP_ANGLE * (self._scan_steps + 1)
        turn = target - self._facing
        if abs(turn) > DivUniApproachDoor.MAX_SINGLE_TURN_DEG:
            step = (DivUniApproachDoor.MAX_SINGLE_TURN_DEG if turn > 0
                    else -DivUniApproachDoor.MAX_SINGLE_TURN_DEG)
            self._facing += step
            # 3D 场景找目标没有屏上控件,只能鼠标相对移动转镜头(同模拟宇宙)
            self.ctx.controller.turn_by_angle(step)
            log.info('%s %s,转到 %.0f 度要一次转 %.1f 度,一次转不超过 %.0f 度,先转 %.1f 度',
                     self.display_name, reason, target, turn,
                     DivUniApproachDoor.MAX_SINGLE_TURN_DEG, step)
            return self.round_wait(
                status=f'{reason},扫描转到 {target:.0f} 度要一次转 {turn:.1f} 度,'
                       f'先转 {step:.1f} 度,下一轮接着转',
                wait=DivUniApproachDoor.TURN_SETTLE_WAIT)
        self._scan_steps += 1
        if self._scan_steps > DivUniApproachDoor.MAX_SCAN_STEPS:
            return self._fail_with_screenshot('转了一圈没看到随意门')
        self._facing = target
        # 3D 场景找目标没有屏上控件,只能鼠标相对移动转镜头(同模拟宇宙)
        self.ctx.controller.turn_by_angle(turn)
        log.info('%s %s,扫描第 %d 步转到 %.0f 度(转 %.0f)',
                 self.display_name, reason, self._scan_steps, target, turn)
        return self.round_wait(
            status=f'{reason},扫描第 {self._scan_steps} 步转到 {target:.0f} 度',
            wait=DivUniApproachDoor.TURN_SETTLE_WAIT)

    def _is_facings_abandoned(self, facing: float) -> bool:
        """这个朝向是否落在某次放弃过的朝向的屏蔽角内。朝向按一圈以内的
        就近差值比(同 _fail_with_screenshot 转回出发朝向的算法):累计朝向
        转过一圈多以后,同一个实际朝向的数值和以前记下的差 360,先取就近
        差值再比容差。"""
        return any(abs((facing - abandoned + 180.0) % 360.0 - 180.0)
                   < DivUniApproachDoor.ABANDON_FACING_TOLERANCE_DEG
                   for abandoned in self._abandoned_facings)

    def _remember_turn(self, turn: float) -> None:
        """记一次修正转向:与上次方向相反则连摆计数 +1,同向重新数。"""
        if self._last_turn is not None and turn * self._last_turn < 0:
            self._opposite_turns += 1
        else:
            self._opposite_turns = 1
        self._last_turn = turn

    def _should_skip_sway_turn(self, turn: float) -> bool:
        """连摆计数已满、这次又是反向:不再转(防摆动保护)。"""
        return (self._opposite_turns >= DivUniApproachDoor.OPPOSITE_TURN_LIMIT
                and self._last_turn is not None and turn * self._last_turn < 0)

    def _step_forward(self, door: DoorTarget) -> OperationRoundResult:
        """门板已对准(或镜头摆动不再转):往前走一步,走满没出提示判门的背面。
        贴门标记撤过后的往前走也计入贴门步数:重新贴上门时按它走满封顶,
        不让「贴门→撤标记→走一步」一直切下去。"""
        if self._near_door_released:
            self._against_door_steps += 1
        self._door_bottoms.append(door.y2)
        if is_door_bottom_shrinking(self._door_bottoms):
            # 走近时门板下沿一路往上缩:对准的是高处的东西(实机:粉紫色广告牌
            # 把人物带到位面边界),不是地上的门;不朝它走,放弃这个朝向接着扫描
            self._abandoned_facings.append(self._facing)
            self._door_bottoms = []
            self._forward_steps = 0
            log.info('%s 门板下沿连续上缩,放弃朝向 %.0f 度,接着扫描',
                     self.display_name, self._facing)
            return self._scan_next_step('目标下沿上缩,放弃')
        self._forward_steps += 1
        if self._forward_steps >= DivUniApproachDoor.MAX_FORWARD_STEPS:
            return self._fail_with_screenshot(
                f'贴着门板走满 {DivUniApproachDoor.MAX_FORWARD_STEPS} 步也不出「随意门」提示,'
                f'可能在门的背面')
        # 3D 场景走路没有屏上控件,只能按住方向键(模拟宇宙楼层移动同一做法)
        self.ctx.controller.move('w', DivUniApproachDoor.FORWARD_STEP_SECONDS)
        log.info('%s 门板%s,往前走第 %d 步',
                 self.display_name, door, self._forward_steps)
        return self.round_wait(
            status=f'看到门板{door},往前走第 {self._forward_steps} 步',
            wait=0.3)

    def _fail_with_screenshot(self, status: str) -> OperationRoundResult:
        """失败出口:存图写失败日志(只做一次),把镜头转回出发时的朝向再收场
        失败(找门靠颜色,出问题要能回看画面;接手的 op 或人从已知朝向开始)。
        就近转回出发朝向(不超过 180 度);一次要转的角度超过一次转向上限时
        这一轮只转上限(和要转的角同号),剩下的角度与要报的状态记进
        _turn_back_left / _pending_fail,由「走到门前」节点在后续轮里接着转,
        转完才报失败(转镜头是开环的一次鼠标位移,一次转的角度太大实际转不满)。"""
        file_name = self.save_screenshot(prefix='随意门失败')
        log.info('%s 失败(%s),存图 %s', self.display_name, status, file_name)
        # 就近转回出发朝向(不超过 180 度)
        turn_back = -((self._facing + 180.0) % 360.0 - 180.0)
        if abs(turn_back) <= DivUniApproachDoor.MAX_SINGLE_TURN_DEG:
            self._facing = 0.0
            if turn_back == 0:
                return self.round_fail(status=status)
            # 3D 场景转镜头没有屏上控件:按累计朝向的差值转回出发朝向(同 DivUniTurnView)
            self.ctx.controller.turn_by_angle(turn_back)
            log.info('%s 镜头转回出发朝向(转 %.1f 度)', self.display_name, turn_back)
            return self.round_fail(status=status, wait=DivUniApproachDoor.TURN_SETTLE_WAIT)
        step = (DivUniApproachDoor.MAX_SINGLE_TURN_DEG if turn_back > 0
                else -DivUniApproachDoor.MAX_SINGLE_TURN_DEG)
        self._facing += step
        self._turn_back_left = turn_back - step
        self._pending_fail = status
        # 3D 场景转镜头没有屏上控件:按累计朝向的差值转回出发朝向(同 DivUniTurnView)
        self.ctx.controller.turn_by_angle(step)
        log.info('%s 镜头转回出发朝向要一次转 %.1f 度,一次转不超过 %.0f 度,先转 %.1f 度,下一轮接着转',
                 self.display_name, turn_back, DivUniApproachDoor.MAX_SINGLE_TURN_DEG, step)
        return self.round_wait(status='失败收场前先把镜头转回出发朝向,下一轮接着转',
                               wait=DivUniApproachDoor.TURN_SETTLE_WAIT)
