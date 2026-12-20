"""对局探索与选择下一站画面上「看着画面找目标」的识别函数:按颜色找粉色
门板(随意门)、按白底现找站点卡、扫描转镜序列、读画面档区域文本。

图像通道口径:输入截图一律是框架 RGB 口径;函数内部转 OpenCV HSV(色相
0~180)做颜色判断,输出坐标一律是 1920×1080 画面坐标系。
数值依据:颜色范围、识别门槛等数值是离线在实机截图上核对的。
"""
import math
import re
from dataclasses import dataclass

import cv2
import numpy as np
from cv2.typing import MatLike

from one_dragon.base.geometry.point import Point
from one_dragon.base.geometry.rectangle import Rect
from one_dragon.base.screen.screen_utils import FindAreaResultEnum, find_area
from one_dragon.utils import cv2_utils, str_utils
from one_dragon.utils.i18_utils import gt
from sr_od.context.sr_context import SrContext

EXPLORE_SCREEN: str = '差分宇宙-探索'
#: 「还在对局探索」的判定区域:左上角楼层文字,和左面板的面具等级、
#: 方程名两行(都是画面档区域,前一个文字区、后两个纯定位区)
AREA_FLOOR_TYPE: str = '楼层类型'
#: 楼层类型整行的读数区(比「楼层类型」宽,量到盖住最长的类型名),
#: 只用来整行读字:层类型和括号里的站数都从这里读,不做画面判定
AREA_READ_FLOOR_TYPE: str = '读数-楼层类型'
#: 一局的站数:左上角括号进度「(3/13)」斜杠后的总站,一局固定 13 站
STATIONS_PER_GAME: int = 13
AREA_MASK_LEVEL: str = '文本-面具等级'
AREA_EQUATION_NAME: str = '文本-方程名'
#: 找门板时只在画面中央的这片范围里找,避开四角界面(画面档纯定位区)
AREA_SEARCH_REGION: str = '区域-场景可寻'
#: 找门板的第二片搜索区:画面左下(扫描转到侧面时门板会落在这片,
#: 「区域-场景可寻」的左边界 470 会把它整个截掉;画面档纯定位区)
AREA_SEARCH_REGION_LEFT: str = '区域-场景可寻-左下'
NEXT_STATION_SCREEN: str = '差分宇宙-选择下一站'
#: 站点卡白色底所在的行范围(画面档纯定位区),点卡前在这里现找每张卡
AREA_CARD_BAND: str = '区域-站点卡带'
#: 选择站点卡页(愿力满盈选到「指定 1 个区域」类奇迹后出现的选卡页)
CARD_SCREEN: str = '差分宇宙-选择站点卡'
#: 卡片所在的整片网格范围(画面档纯定位区):卡片排 3 行、张数和排法都会变,
#: 整片现找
AREA_CARD_GRID: str = '区域-卡片网格'
#: 选祝福页(战后每波弹一页,卡的张数和排法都会变)
BLESS_SCREEN: str = '差分宇宙-选择祝福'
#: 祝福卡所在的整行范围(画面档纯定位区),点卡前在这里现找每张卡
AREA_BLESS_CARD_BAND: str = '区域-祝福卡带'
#: 选择奇物页(精英战战后弹一页)
CURIO_SCREEN: str = '差分宇宙-选择奇物'
#: 奇物页的固定卡位区域名(奇物卡面偏暗,现找判据不成立,按固定卡位读)
AREA_CURIO_CARD_SLOTS: list[str] = ['奇物卡-1', '奇物卡-2', '奇物卡-3']
#: 选择方程页(开局选完面具后、位面首领战后各弹一页)
EQUATION_SCREEN: str = '差分宇宙-选择方程'
#: 方程页的固定卡位区域名(卡位固定 3 张,与奇物页同做法)
AREA_EQUATION_CARD_SLOTS: list[str] = ['方程-1', '方程-2', '方程-3']

#: 结算页(一局结束后的那一页:左上大字「探索成功」是通关结算页,
#: 「探索中断」是中途被结算的结算页)
SETTLE_SCREEN: str = '差分宇宙-结算'
#: 两种结算页右上都有的「分析报告」页签,只认它分不出是哪一种
AREA_SETTLE_REPORT: str = '文本-分析报告'
#: 通关结算页左上的大字
AREA_SETTLE_SUCCESS: str = '文本-探索成功'
#: 中途被结算的结算页左上的大字
AREA_SETTLE_INTERRUPTED: str = '文本-探索中断'

#: 战斗画面名与它的两个全程图标区域(模板区):两个图标战斗全程都在,
#: 都命中才算在战斗画面上(判法见 is_in_battle)
BATTLE_SCREEN: str = '差分宇宙-战斗'
AREA_BATTLE_WAVE_FLAG: str = '图标-波次小旗'
AREA_BATTLE_PAUSE_BUTTON: str = '图标-暂停按钮'

#: 画面横坐标中心(1920 宽画面);门板中心与它的偏差用来判对准
SCREEN_CENTER_X: int = 960
#: 门板中心横坐标换算转角用的纵深系数(实机实测,同 DivUniTurnView 说明)
ANGLE_DEPTH: float = 985.0
#: 门板中心离画面中心不超过这个像素算已对准(实机经验)
ALIGN_TOLERANCE_PX: int = 60
#: 门板的半宽(像素),门板框贴到搜索区边界被截住时,用没被截住的边减它还原门板中心;
#: 依据是门板框刚占满搜索区高度那一帧门板宽 574 像素
NEAR_DOOR_HALF_WIDTH_PX: int = 287
#: 门板框边缘离搜索区边界不超过这个像素算那一边被截住(边界截断按外接框
#: 判断,留 2 像素余量容压缩误差)
DOOR_CUT_EDGE_TOLERANCE_PX: int = 2

# 粉色门的颜色范围(OpenCV HSV,色相 0~180):门板右缘靠发光条的一条亮边
# (远处正对门时是完整的竖条;板面颜色比它暗,进不了这段)
PINK_H_RANGE: tuple[int, int] = (158, 174)
PINK_S_RANGE: tuple[int, int] = (85, 170)
PINK_V_RANGE: tuple[int, int] = (175, 245)
# 门板板面的颜色段(OpenCV HSV):离线量 6 处实机门板取色,色相中位数
# 153~162、饱和度 94~108、明度中位数 146~158(白天图的睡门饱和度低到 75、
# 明度高到 174),四边留余量;色相下限 149、明度上限 205 收着取,避开台阶
# 夜景图门旁的粉紫色霓虹装饰(色相中位数 138、明度中位数 228~239)
DOOR_BODY_H_RANGE: tuple[int, int] = (149, 166)
DOOR_BODY_S_RANGE: tuple[int, int] = (65, 125)
DOOR_BODY_V_RANGE: tuple[int, int] = (130, 205)
#: 先闭运算把门板上的点阵连起来,再开运算去碎点(离线核对口径)
MORPH_CLOSE_SIZE: int = 9
MORPH_OPEN_SIZE: int = 5
#: 合并前单块的面积门槛(像素):小于它的块不参与合并(离线核对口径)
MIN_BLOB_AREA: int = 1500
#: 合并后最大块的面积门槛(像素):8~10 米远的门板整块面积 5606,按它取;
#: 细竖条(霓虹灯柱)由宽高比门槛拦
MIN_DOOR_AREA: int = 5000
#: 门板块宽除以块高的下限:霓虹灯柱 56×343(比值 0.16)在它之下,门最窄
#: 94×163(比值 0.58)在它之上(离线核对口径)
MIN_DOOR_WIDTH_RATIO: float = 0.3
#: 门板块外接框里,按两段颜色范围直接命中的像素(形态学之前)占框面积的下限:
#: 红色感叹号警告投影 0.076~0.109(线条加点阵拼的),门最低 0.156(人走到侧面
#: 只剩右缘亮边)(离线核对口径)
MIN_DOOR_RAW_FILL_RATIO: float = 0.13
#: 纵向合并的门槛(像素):近景门板会被人物、门缝竖切成左右两块,两块
#: 都竖得比它高、上下范围重叠、中间空隙不超过较窄一块的宽度,并成一块
#: (门槛取「块高 300」的量级,离线近景帧上两半各约
#: 400 像素高、门框空隙几十像素)
VERTICAL_MERGE_MIN_HEIGHT: int = 300

#: 站点卡白底:RGB 三通道都高于这个值算白(离线核对口径)
CARD_WHITE_MIN: int = 225
#: 卡带共 130 行,一列至少这么多行是白才算落在某张卡里(离线 6 张截图
#: 门槛 70 时张数全分对,每段宽 175~218)
MIN_CARD_WHITE_ROWS: int = 70
#: 一段至少这么宽才算一张卡(离线核对口径)
MIN_CARD_WIDTH: int = 120
#: 选择站点卡页的卡面判据(RGB max 高于此值算亮行):白底版在这里不成立——
#: 卡面中央的大图案把白列段拦腰切断,每段不到一张卡的宽度(真图核过)
CARD_BRIGHT_MIN: int = 180
#: 网格找卡的卡片行判据:一行内至少这么多亮列才算卡片行(一张卡宽约 190,
#: 两张卡一行约 400,背景行接近 0)
MIN_CARD_BRIGHT_COLS: int = 150
#: 网格找卡的卡片行纵向门槛:排法变体时整行卡片可能上移、只露出下沿条
#: (离线变体帧露出约 45 像素),条也要认成卡行
MIN_CARD_HEIGHT: int = 30
#: 亮列判据的一列至少这么多亮行才算落在卡里(选择下一站卡带高 130 的口径)
MIN_CARD_BRIGHT_ROWS: int = 70

#: 祝福卡判亮的门槛:max(RGB) 高于它算亮(离线 7 张截图核对:卡的暗灰面板
#: 60~100、亮边框与卡面更高,页面背景只有 20~30)
BLESS_CARD_BRIGHT_MIN: int = 60
#: 祝福卡带高 610 行,一列至少这么多行亮才算落在某张卡里(离线 7 张截图
#: 3 卡 / 2 卡排法全分对,卡面亮列约 390~430 行、卡间空隙接近 0)
BLESS_CARD_MIN_BRIGHT_ROWS: int = 300
#: 一段至少这么宽才算一张祝福卡(离线核对口径)
BLESS_CARD_MIN_WIDTH: int = 120

#: 事件选项页(每个选项标题行前一颗星形小图标,可选白色、不可选暗色)
OPTIONS_SCREEN: str = '差分宇宙-事件选项'
#: 星标所在的竖条范围(画面档模板区),多处匹配现找各选项
AREA_STAR_MARK: str = '标志-选项星标'
#: 「确定」按钮(画面档文字区,只认深色字),文字在哪儿点哪儿
AREA_CONFIRM_BTN: str = '按钮-确定'
#: 选项列整体范围(画面档纯定位区),取下沿判「确定」落在最后一行
AREA_OPTION_COLUMN: str = '区域-选项列'
#: 事件选项页画面级判定的文字标志(星标由 find_event_options 现找)
AREA_OPTIONS_MARK_BLESS: str = '标志-查看祝福与方程'
#: 左下角事件名所在的框(画面档纯定位区),read_event_name 从这里整行读
AREA_EVENT_NAME: str = '读数-事件名'
#: 标题行裁片纵向从星标中心往上、往下各取多少像素:带检测的识别对裁片
#: 上下沿离散地敏感(离线 159 项上取 17/20/24 都读对最多,取 14 或 22 掉项
#: 且会被切碎),24 是读对最多的一档里离「被切碎」最远的
EVENT_TITLE_HALF_HEIGHT: int = 24
#: 标题行裁片横向从星标中心往右多少像素起:等于模拟宇宙的「图标框左沿往右
#: 30 像素」(星标模板宽 23);文字左沿实测在星标中心右边 25~39 像素,取 14~28
#: 读对项数持平,取 32 裁掉标题首字掉项(离线核对口径)
EVENT_TITLE_LEFT_OFFSET: int = 18
#: 标题行裁片右沿离「区域-选项列」右沿里侧多少像素:样本最长标题离它还剩
#: 36 像素,约一个半字(离线核对口径)
EVENT_TITLE_RIGHT_INSET: int = 4
#: 判灰色:像素的红色比蓝色高出多少算「暖色」(RGB 口径,下标 0 红 2 蓝)
EVENT_TITLE_WARM_DIFF: int = 40
#: 判灰色:标题行裁片里暖色像素数不少于它算能选(离线 123 张 328 项:灰色
#: 全 0、能选的最少 79;左起点 18 的裁片上 0 与 84 之间隔着宽空档)
EVENT_TITLE_WARM_MIN_PIXELS: int = 20
#: 点一个选项时,点星标中心往右多少像素(落在标题文字上);做完事件页的操作单元
#: 照它点选项,事件选项页的识别器照它给每个选项的点击点
EVENT_OPTION_CLICK_OFFSET_X: int = 60
#: 事件对话页
DIALOG_SCREEN: str = '差分宇宙-事件对话'
#: 「选择」按钮(文字区):对话最后一段翻完出现,点它进选项页
AREA_DIALOG_CHOICE_BTN: str = '按钮-选择'
#: 继续箭头(模板区):对话还有下一段的画面标志
AREA_DIALOG_ARROW_MARK: str = '标志-继续箭头'
#: 星标聚簇门槛:相邻命中中心 y 差超过它开新簇(选项间距 ≥130 像素,同一颗
#: 星的滑动命中纵向散布 ≤30 像素,离线 14 张实机截图核对口径)
STAR_CLUSTER_GAP: int = 40

#: 事件对话选项页(对话翻到底不出「选择」按钮、选项直接列在对话框下方的版式)
EMBED_OPTIONS_SCREEN: str = '差分宇宙-事件对话选项'
#: 选项行前箭头图标所在的竖条(画面档模板区),多处匹配现找各选项行
AREA_EMBED_ROW_ARROW: str = '标志-选项行箭头'
#: 对话选项列整体范围(画面档纯定位区),取右沿里侧裁标题行
AREA_EMBED_OPTION_COLUMN: str = '区域-对话选项列'
#: 标题行裁片横向从箭头图标中心往右多少像素起:标题首字在图标中心右边
#: 32~38 像素,30 起就读对,留 2~8 像素余量(离线核对口径)
EMBED_TITLE_LEFT_OFFSET: int = 30
#: 标题行裁片右沿离「区域-对话选项列」右沿里侧多少像素:列右沿 1830 里侧
#: 30 像素 = 1800,行右沿在 1820,样本最长标题到 1680(离线核对口径)
EMBED_TITLE_RIGHT_INSET: int = 30
#: 标题行裁片纵向从箭头图标中心往上、往下各取多少像素(同选项页的
#: EVENT_TITLE_HALF_HEIGHT,离线扫描 20~28 都读对)
EMBED_TITLE_HALF_HEIGHT: int = 24
#: 点一行内嵌选项时,点箭头图标中心往右多少像素(落在标题文字上,最短的
#: 「选择」占横坐标 1405~1462;同选项页的 EVENT_OPTION_CLICK_OFFSET_X)
EMBED_ROW_CLICK_OFFSET_X: int = 60
#: 进选项页的那一行的标题:只有一行且标题是它时点它进选项页,其余行点了直接生效
EMBED_CHOICE_TITLE: str = '选择'
#: 箭头聚簇门槛:相邻命中中心 y 差超过它开新簇(行距约 80 像素;同选项页的
#: STAR_CLUSTER_GAP)
EMBED_ROW_CLUSTER_GAP: int = 40

#: 扫描转镜序列:一步 30 度、左右交替、由近及远(水平视场约 88 度,相邻两步
#: 画面重叠足够);第 n 步转的角度 = scan_turn_angle(n)
SCAN_STEP_ANGLE: float = 30.0


class DoorTarget:
    """画面里找到的粉色门板,坐标为 1920×1080 画面坐标系。"""

    def __init__(self, x1: int, y1: int, x2: int, y2: int, area: int = 0,
                 cut_left: bool = False, cut_right: bool = False):
        self.x1: int = x1  # 门板外接框左上角横坐标
        self.y1: int = y1  # 门板外接框左上角纵坐标
        self.x2: int = x2  # 门板外接框右下角横坐标
        self.y2: int = y2  # 门板外接框右下角纵坐标
        self.area: int = area  # 门板色块的像素面积(多片搜索区各找一次时取大用)
        # 门板框的哪一边贴到了所在搜索区的边界(被截断,框中心不能信);
        # 生成期在 find_pink_door 的结果上按搜索区位置框现判
        self.cut_left: bool = cut_left
        self.cut_right: bool = cut_right

    @property
    def center_x(self) -> int:
        return (self.x1 + self.x2) // 2

    @property
    def deviation_x(self) -> int:
        """门板中心离画面中心的横向偏差,正数在右边。"""
        return self.center_x - SCREEN_CENTER_X

    @property
    def turn_angle(self) -> float:
        """把门板转到画面正中要转的角度,正数往右转(实机实测换算)。"""
        return math.degrees(math.atan(self.deviation_x / ANGLE_DEPTH))

    @property
    def is_aligned(self) -> bool:
        return abs(self.deviation_x) <= ALIGN_TOLERANCE_PX

    def __repr__(self) -> str:
        return f'DoorTarget[{self.x1},{self.y1},{self.x2},{self.y2}] 偏差{self.deviation_x:+d}'


@dataclass
class EventFrame:
    """画面里认出的一个没做完的事件画框,坐标为 1920×1080 画面坐标系。"""
    x1: int  # 位置框左上角横坐标(执行期现读,识别模型给的框)
    y1: int  # 位置框左上角纵坐标(同上)
    x2: int  # 位置框右下角横坐标(同上)
    y2: int  # 位置框右下角纵坐标(同上)

    @property
    def center_x(self) -> int:
        return (self.x1 + self.x2) // 2

    @property
    def width(self) -> int:
        return self.x2 - self.x1


class StationCard:
    """现找出的一张卡片(站点卡带 / 祝福卡带 / 卡片网格共用),坐标为 1920×1080 画面坐标系。"""

    def __init__(self, x1: int, y1: int, x2: int, y2: int,
                 click_x: int, click_y: int):
        self.x1: int = x1  # 卡片范围左端横坐标
        self.y1: int = y1  # 卡片范围上沿纵坐标(自己那张卡的上沿)
        self.x2: int = x2  # 卡片范围右端横坐标
        self.y2: int = y2  # 卡片范围下沿纵坐标(自己那张卡的下沿)
        self.click_x: int = click_x  # 点击横坐标(卡横向范围的中心)
        self.click_y: int = click_y  # 点击纵坐标(卡纵向范围的中心)

    @property
    def center_x(self) -> int:
        return (self.x1 + self.x2) // 2

    def __repr__(self) -> str:
        return (f'StationCard[{self.x1},{self.y1},{self.x2},{self.y2}]'
                f' 点击({self.click_x},{self.click_y})')


@dataclass
class DivUniRegionResult:
    """层操作单元交来的这一层结果(层操作单元规范 G36 的三样),成功和
    失败都放进运行结果的 data。"""

    level_type: str  # 层的类型,游戏里区域的名字(战斗、事件这类);读不出为空串
    done: list[str]  # 做成了哪些,一条一句话
    failed: list[str]  # 没做成的事,一条一句话


@dataclass
class EventOptionRead:
    """事件页读到的一个选项:从上往下第几个、标题行读数、能不能选。"""

    slot: int  # 从上往下第几个,从 1 起(本页 options 的序号,读页时现定)
    title: str | None  # 标题行读数;没读到是 None
    selectable: bool | None  # True 能选 / False 灰色不可选 / None 判不出
    # 定位点(1920×1080 画面坐标,读页时现定);纯函数和测试手搓的读数不给。
    # 事件选项页放星标中心;对话选项页放行前箭头图标的中心(点击点都按它往右偏移算)
    star: Point | None = None


@dataclass
class EventPageRead:
    """事件页的一页读数:左下角的事件名加各选项。"""

    event_name: str | None  # 左下角的事件名;没读出是 None
    options: list[EventOptionRead]  # 各选项,从上到下


def require_area_rect(ctx: SrContext, screen_name: str, area_name: str) -> tuple[int, int, int, int]:
    """取画面档纯定位区的位置框;缺区域直接报错(坐标单一真相源,不兜底)。"""
    area = ctx.screen_loader.get_area(screen_name, area_name)
    if area is None:
        raise ValueError(f'画面档缺少区域 ({screen_name}, {area_name}),无法定位')
    return area.rect.x1, area.rect.y1, area.rect.x2, area.rect.y2


def find_pink_door(ctx: SrContext, screen: MatLike) -> DoorTarget | None:
    """在对局探索的两片搜索区(「区域-场景可寻」与「区域-场景可寻-左下」)
    里找粉色门板,找到返回门板外接框;两片都找到时返回面积大的那块。

    结果带上门板框哪一边贴到了所在搜索区的边界(cut_left / cut_right):
    框的左边缘不超过搜索区左边缘加余量算左边被截,右边缘对称。

    :param ctx: 上下文(读画面档的区域位置框)
    :param screen: 当前截图,RGB 口径
    :return: 找到返回 DoorTarget;两片都没有够大的粉色块返回 None
    """
    best: DoorTarget | None = None
    for area_name in (AREA_SEARCH_REGION, AREA_SEARCH_REGION_LEFT):
        x1, y1, x2, y2 = require_area_rect(ctx, EXPLORE_SCREEN, area_name)
        region = np.ascontiguousarray(screen[y1:y2, x1:x2])
        door = find_pink_door_in_region(region, x1, y1)
        if door is not None:
            door.cut_left = door.x1 <= x1 + DOOR_CUT_EDGE_TOLERANCE_PX
            door.cut_right = door.x2 >= x2 - DOOR_CUT_EDGE_TOLERANCE_PX
            if best is None or door.area > best.area:
                best = door
    return best


#: 门板框高度占搜索区高度到这个比例算贴到门板上了(人贴门判据,见
#: is_against_door;搜索区高 675 × 0.85 ≈ 574 像素,按实机占满高度的框定)
AGAINST_DOOR_HEIGHT_RATIO: float = 0.85


def is_against_door(ctx: SrContext, door: DoorTarget) -> bool:
    """门板框高度是否占到搜索区高度的比例门槛(人贴到门板上的判据):
    框被上下边界截断、占满高度,说明门板太近。走到随意门前与找事件
    画框的操作单元共用这条判据。

    :param ctx: 上下文(读画面档「区域-场景可寻」的位置框)
    :param door: 找到的门板框,来自 find_pink_door(1920×1080 画面坐标)
    :return: 占满高度(贴到门板上)返回 True
    """
    _, sy1, _, sy2 = require_area_rect(ctx, EXPLORE_SCREEN, AREA_SEARCH_REGION)
    return door.y2 - door.y1 >= int((sy2 - sy1) * AGAINST_DOOR_HEIGHT_RATIO)


def find_event_frames(ctx: SrContext, screen: MatLike) -> list[EventFrame]:
    """在对局探索的一张截图里找没做完的事件画框,交出各画框的位置框,按
    从左往右排(按排做时从左开始,取第一个就是最左的);一张都认不出交
    空列表,不交空值——空列表就是「这张图上没有」,没有「没读到」。做完
    的画框会消失,列表里的都是没做完的,不另判做没做过。输入截图为 RGB
    口径;只吃传入的截图,不改状态、不缓存。

    识别模型的「事件画框」类还没登记、没训,现在恒交空列表,调用方走
    只靠右下角提示的退化走法。模型来以后的接法:函数体改成调识别模型
    的现成方法 sim_uni_detect 做全类检测,按「事件画框」类过滤、只留
    中心落在画框搜索区里的(搜索区届时在画面档「差分宇宙-探索」加一个
    纯定位区,范围按模型实际认出的位置定,不能照搬门的两片搜索区:
    横移到画面左侧的画框上沿比门搜索区的上沿高,会被截掉上半),按
    center_x 排序交出;签名与「认不出交空列表」的约定不变。

    :param ctx: 上下文(模型实现里读画框搜索区的位置框)
    :param screen: 当前截图,RGB 口径
    :return: 各画框,从左往右排;现在恒为空列表
    """
    return []


def door_lateral_deviation(door: DoorTarget, half_width: int) -> int:
    """贴着门板时的左右偏差(纯函数):门板框被搜索区边界截住时框中心
    不能信,用没被截住的那条边减半个门宽还原门板中心再算偏差。

    :param door: 找到的门板框(cut_left / cut_right 已判)
    :param half_width: 门板半宽(像素),用 NEAR_DOOR_HALF_WIDTH_PX
    :return: 门板中心离画面中心的横向偏差,正数在右边
    """
    if door.cut_left and door.cut_right:
        # 两边都被截住:门板比搜索区还宽,画面中心一定落在门板范围里,不用纠偏
        return 0
    if door.cut_left:
        return door.x2 - half_width - SCREEN_CENTER_X
    if door.cut_right:
        return door.x1 + half_width - SCREEN_CENTER_X
    return door.deviation_x


def _blobs_joinable(blob_a: list[int], blob_b: list[int]) -> bool:
    """两块能不能合成一块门板:横向范围重叠;或两块都竖高、上下范围重叠、
    中间横向空隙不超过较窄一块的宽度(人物、门缝竖切的近景门板)。"""
    if blob_a[0] < blob_b[2] and blob_b[0] < blob_a[2]:
        return True
    if (blob_a[3] - blob_a[1] < VERTICAL_MERGE_MIN_HEIGHT
            or blob_b[3] - blob_b[1] < VERTICAL_MERGE_MIN_HEIGHT):
        return False
    if blob_a[1] >= blob_b[3] or blob_b[1] >= blob_a[3]:
        return False
    gap = max(blob_a[0], blob_b[0]) - min(blob_a[2], blob_b[2])
    width_a = blob_a[2] - blob_a[0]
    width_b = blob_b[2] - blob_b[0]
    return gap <= min(width_a, width_b)


def _blob_vertically_full(blob: list[int], region_top: int, region_bottom: int) -> bool:
    """门板块的上下沿都顶到所在搜索区的上下边界(框高被边界截断,不是门板
    真实高度)。"""
    return (blob[1] <= region_top + DOOR_CUT_EDGE_TOLERANCE_PX
            and blob[3] >= region_bottom - DOOR_CUT_EDGE_TOLERANCE_PX)


def find_pink_door_in_region(region: MatLike, origin_x: int, origin_y: int) -> DoorTarget | None:
    """按颜色在一片区域里找粉色门板(纯函数,供离线测试复用)。

    做法(离线核对口径):按 HSV 取粉色像素(门板板面段 ∪ 门板右缘亮边段,
    两段颜色范围的并集) → 形态学连块去碎点 → 面积门槛过滤 → 横向范围重叠
    的块并成一块;两块都竖高、上下范围重叠、中间空隙不超过较窄一块宽度的
    也并(近景门板被人物、门缝竖切)→ 剔掉面积不足 MIN_DOOR_AREA 的、横扁
    的(高小于宽且上下没顶满搜索区边界:高处的广告牌之类,实机 240×94 把
    人物带反了方向;上下顶满时框高被边界截断,不再拿它比宽度)、细竖条
    (宽高比低于 MIN_DOOR_WIDTH_RATIO:霓虹灯柱 56×343)和空心块(框内原始
    颜色命中占比低于 MIN_DOOR_RAW_FILL_RATIO:红色感叹号警告投影是线条加
    点阵拼的,靠形态学才连成块),剩下面积最大的那块就是门板。

    :param region: 区域截图,RGB 口径
    :param origin_x: 区域左上角在画面里的横坐标(输出坐标换回画面坐标系)
    :param origin_y: 区域左上角在画面里的纵坐标
    :return: 找到返回 DoorTarget(画面坐标系,带色块面积);没有返回 None
    """
    hsv = cv2.cvtColor(region, cv2.COLOR_RGB2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    body = (
        (h >= DOOR_BODY_H_RANGE[0]) & (h <= DOOR_BODY_H_RANGE[1])
        & (s >= DOOR_BODY_S_RANGE[0]) & (s <= DOOR_BODY_S_RANGE[1])
        & (v >= DOOR_BODY_V_RANGE[0]) & (v <= DOOR_BODY_V_RANGE[1])
    )
    bright_edge = (
        (h >= PINK_H_RANGE[0]) & (h <= PINK_H_RANGE[1])
        & (s >= PINK_S_RANGE[0]) & (s <= PINK_S_RANGE[1])
        & (v >= PINK_V_RANGE[0]) & (v <= PINK_V_RANGE[1])
    )
    mask = (body | bright_edge).astype(np.uint8)
    raw_mask = mask.copy()  # 形态学之前的原始命中,供外接框填充比例判据用
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((MORPH_CLOSE_SIZE, MORPH_CLOSE_SIZE), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((MORPH_OPEN_SIZE, MORPH_OPEN_SIZE), np.uint8))

    blobs: list[list[int]] = []  # 每项 [x1, y1, x2, y2, area](画面坐标系)
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    for i in range(1, n):
        bx, by, bw, bh, area = stats[i]
        if area >= MIN_BLOB_AREA:
            blobs.append([bx + origin_x, by + origin_y, bx + bw + origin_x, by + bh + origin_y, int(area)])

    # 横向范围重叠的块并成一块;两块都竖高、上下重叠、横向空隙小的也并
    merged = True
    while merged and len(blobs) > 1:
        merged = False
        for a in range(len(blobs)):
            for b in range(a + 1, len(blobs)):
                blob_a, blob_b = blobs[a], blobs[b]
                if _blobs_joinable(blob_a, blob_b):
                    blob_a[0], blob_a[1] = min(blob_a[0], blob_b[0]), min(blob_a[1], blob_b[1])
                    blob_a[2], blob_a[3] = max(blob_a[2], blob_b[2]), max(blob_a[3], blob_b[3])
                    blob_a[4] += blob_b[4]
                    del blobs[b]
                    merged = True
                    break
            if merged:
                break

    if len(blobs) == 0:
        return None
    region_bottom = origin_y + region.shape[0]
    door_blobs: list[list[int]] = []
    for blob in blobs:
        if blob[4] < MIN_DOOR_AREA:
            continue
        height = blob[3] - blob[1]
        width = blob[2] - blob[0]
        # 上下被搜索区边界截满的块不判「高不小于宽」:贴着门板正面时框高
        # 被截断封顶,宽度带着发光带会比它大
        if height < width and not _blob_vertically_full(blob, origin_y, region_bottom):
            continue
        if width < MIN_DOOR_WIDTH_RATIO * height:
            continue
        raw_sum = int(raw_mask[blob[1] - origin_y:blob[3] - origin_y,
                               blob[0] - origin_x:blob[2] - origin_x].sum())
        if raw_sum < MIN_DOOR_RAW_FILL_RATIO * width * height:
            continue
        door_blobs.append(blob)
    if len(door_blobs) == 0:
        return None
    best = max(door_blobs, key=lambda blob: blob[4])
    return DoorTarget(best[0], best[1], best[2], best[3], best[4])


def is_door_bottom_shrinking(
        bottoms: list[int], min_shrink_px: int = 20, consecutive_steps: int = 2) -> bool:
    """往前走时门板下沿是否在连续上缩——对准的是高处的东西,不是地上的门。

    :param bottoms: 依次观测到的门板框下沿纵坐标,每往前走一步记一次
    :param min_shrink_px: 每次比上一次至少小多少像素算上缩
    :param consecutive_steps: 连续多少次都上缩才算
    :return: 是返回 True
    """
    if len(bottoms) < consecutive_steps + 1:
        return False
    return all(bottoms[-i] < bottoms[-i - 1] - min_shrink_px
               for i in range(1, consecutive_steps + 1))


def find_station_cards(ctx: SrContext, screen: MatLike) -> list[StationCard]:
    """在「区域-站点卡带」范围里现找各张站点卡,按从左往右排。

    站点卡张数会变(见过 3 张、4 张,整组居中摆),不按张数建卡位,现找每张
    卡的横向范围;点击点纵坐标取卡带范围的中心。

    :param ctx: 上下文(读画面档的区域位置框)
    :param screen: 当前截图,RGB 口径
    :return: 各张卡,从左往右排
    """
    x1, y1, x2, y2 = require_area_rect(ctx, NEXT_STATION_SCREEN, AREA_CARD_BAND)
    band = np.ascontiguousarray(screen[y1:y2, x1:x2])
    return find_station_cards_in_band(band, x1, y1)


def find_station_cards_in_band(band: MatLike, origin_x: int, origin_y: int) -> list[StationCard]:
    """在站点卡卡带截图里按白底列投影现找各张卡(纯函数,供离线测试复用)。

    做法(离线核对口径):按列数白色像素,够白的列连成一段,每段是一张卡。

    :param band: 卡带范围截图,RGB 口径
    :param origin_x: 卡带左上角在画面里的横坐标
    :param origin_y: 卡带左上角在画面里的纵坐标
    :return: 各张卡,从左往右排
    """
    white = band.min(axis=2) > CARD_WHITE_MIN
    col_white_rows = white.sum(axis=0)
    on = col_white_rows >= MIN_CARD_WHITE_ROWS
    cards: list[StationCard] = []
    band_y1 = origin_y
    band_y2 = origin_y + band.shape[0]
    start: int | None = None
    for i, is_on in enumerate(on):
        if is_on and start is None:
            start = i
        elif not is_on and start is not None:
            if i - start >= MIN_CARD_WIDTH:
                cards.append(StationCard(start + origin_x, band_y1, i + origin_x, band_y2,
                                         (start + i) // 2 + origin_x,
                                         (band_y1 + band_y2) // 2))
            start = None
    if start is not None and len(on) - start >= MIN_CARD_WIDTH:
        cards.append(StationCard(start + origin_x, band_y1, len(on) + origin_x, band_y2,
                                 (start + len(on)) // 2 + origin_x,
                                 (band_y1 + band_y2) // 2))
    return cards


def _long_segments(on_flags, min_len: int) -> list[tuple[int, int]]:
    """布尔序列里连续为真且长度不小于 min_len 的段,[[起, 止), ...]。"""
    segments: list[tuple[int, int]] = []
    start: int | None = None
    for i, is_on in enumerate(on_flags):
        if is_on and start is None:
            start = i
        elif not is_on and start is not None:
            if i - start >= min_len:
                segments.append((start, i))
            start = None
    if start is not None and len(on_flags) - start >= min_len:
        segments.append((start, len(on_flags)))
    return segments


def find_cards_in_grid(ctx: SrContext, screen: MatLike) -> list[StationCard]:
    """在「选择站点卡」页的「区域-卡片网格」整片范围里现找各张卡。

    卡片排 3 行、张数和排法都会变(见过排满三行 13 张、也见过只有两张排在
    靠下的行),不按张数建卡位,整片现找:先按亮行数分出各个卡片行,再在每
    个卡片行里按亮列数分出各张卡;每张卡的点击点取它自己外接框的中心,
    编号按行从上到下、行内从左到右,1 起。

    :param ctx: 上下文(读画面档的区域位置框)
    :param screen: 当前截图,RGB 口径
    :return: 各张卡,按行拼接、行内从左往右排
    """
    x1, y1, x2, y2 = require_area_rect(ctx, CARD_SCREEN, AREA_CARD_GRID)
    band = np.ascontiguousarray(screen[y1:y2, x1:x2])
    return find_cards_in_grid_band(band, x1, y1)


def find_cards_in_grid_band(band: MatLike, origin_x: int, origin_y: int) -> list[StationCard]:
    """在卡片网格截图里现找各张卡(纯函数,供离线测试复用),见 find_cards_in_grid。

    判据:RGB max 高于 CARD_BRIGHT_MIN 算亮(卡面白底、彩色边框、中央图案
    都亮,只有深灰背景不亮)。先按行的亮列数分卡片行,再在行内按列的亮行数
    分卡;列的亮行门槛取所在卡片行高的一半(卡面上的列几乎整行亮,背景列
    接近 0,卡只露出下沿条时同样成立)。

    :param band: 卡片网格截图,RGB 口径
    :param origin_x: 网格左上角在画面里的横坐标
    :param origin_y: 网格左上角在画面里的纵坐标
    :return: 各张卡,按行拼接、行内从左往右排
    """
    bright = band.max(axis=2) > CARD_BRIGHT_MIN
    cards: list[StationCard] = []
    for row_y1, row_y2 in _long_segments(
            bright.sum(axis=1) >= MIN_CARD_BRIGHT_COLS, MIN_CARD_HEIGHT):
        seg_h = row_y2 - row_y1
        for col_x1, col_x2 in _long_segments(
                bright[row_y1:row_y2].sum(axis=0) >= seg_h // 2, MIN_CARD_WIDTH):
            cards.append(StationCard(col_x1 + origin_x, row_y1 + origin_y,
                                     col_x2 + origin_x, row_y2 + origin_y,
                                     (col_x1 + col_x2) // 2 + origin_x,
                                     (row_y1 + row_y2) // 2 + origin_y))
    return cards


def find_bless_cards(ctx: SrContext, screen: MatLike) -> list[StationCard]:
    """在「选择祝福」页的「区域-祝福卡带」范围里现找各张祝福卡,按从左往右排。

    祝福卡的张数和排法都会变(常见 3 张等宽;奇物「降维骰子」生效时只有
    2 张、整组居中),不按张数建卡位,现找每张卡的横向范围;卡片同一行等高,
    点击点纵坐标取卡带范围的中心。

    :param ctx: 上下文(读画面档的区域位置框)
    :param screen: 当前截图,RGB 口径
    :return: 各张卡,从左往右排
    """
    x1, y1, x2, y2 = require_area_rect(ctx, BLESS_SCREEN, AREA_BLESS_CARD_BAND)
    band = np.ascontiguousarray(screen[y1:y2, x1:x2])
    return find_bless_cards_in_band(band, x1, y1)


def find_bless_cards_in_band(band: MatLike, origin_x: int, origin_y: int) -> list[StationCard]:
    """在祝福卡卡带截图里按亮色列投影现找各张卡(纯函数,供离线测试复用)。

    做法(离线核对口径):亮 = max(RGB) 高于 BLESS_CARD_BRIGHT_MIN(卡面暗灰
    面板、亮边框都亮,页面背景不亮),按列数亮像素,亮行数够多的列连成一段,
    每段是一张卡。

    :param band: 卡带范围截图,RGB 口径
    :param origin_x: 卡带左上角在画面里的横坐标
    :param origin_y: 卡带左上角在画面里的纵坐标
    :return: 各张卡,从左往右排
    """
    bright = band.max(axis=2) > BLESS_CARD_BRIGHT_MIN
    col_bright_rows = bright.sum(axis=0)
    on = col_bright_rows >= BLESS_CARD_MIN_BRIGHT_ROWS
    cards: list[StationCard] = []
    band_y1 = origin_y
    band_y2 = origin_y + band.shape[0]
    start: int | None = None
    for i, is_on in enumerate(on):
        if is_on and start is None:
            start = i
        elif not is_on and start is not None:
            if i - start >= BLESS_CARD_MIN_WIDTH:
                cards.append(StationCard(start + origin_x, band_y1, i + origin_x, band_y2,
                                         (start + i) // 2 + origin_x,
                                         (band_y1 + band_y2) // 2))
            start = None
    if start is not None and len(on) - start >= BLESS_CARD_MIN_WIDTH:
        cards.append(StationCard(start + origin_x, band_y1, len(on) + origin_x, band_y2,
                                 (start + len(on)) // 2 + origin_x,
                                 (band_y1 + band_y2) // 2))
    return cards


def find_curio_cards(ctx: SrContext, screen: MatLike) -> list[StationCard]:
    """按画面档固定卡位读出「选择奇物」页各卡,按从左往右排。

    奇物卡面偏暗,卡带亮列投影现找判据不成立(离线 3 张样本核对);实机
    只见过 3 张一排,按固定卡位「奇物卡-1/2/3」读,点击坐标取卡位框的中
    心,缺卡位区域直接报错(坐标单一真相源)。

    :param ctx: 上下文(读画面档的区域位置框)
    :param screen: 当前截图,RGB 口径(不读像素,与祝福页找卡同型签名)
    :return: 各张卡,从左往右排
    """
    cards: list[StationCard] = []
    for area_name in AREA_CURIO_CARD_SLOTS:
        area = ctx.screen_loader.get_area(CURIO_SCREEN, area_name)
        if area is None:
            raise ValueError(f'画面档缺少区域 ({CURIO_SCREEN}, {area_name}),无法读奇物卡位')
        cards.append(StationCard(
            area.rect.x1, area.rect.y1, area.rect.x2, area.rect.y2,
            area.rect.center.x, area.rect.center.y))
    return cards


def find_equation_cards(ctx: SrContext, screen: MatLike) -> list[StationCard]:
    """按画面档固定卡位读出「选择方程」页各卡,按从左往右排。

    方程页卡位固定 3 张,按固定卡位「方程-1/2/3」读,点击坐标取卡位框的
    中心,缺卡位区域直接报错(坐标单一真相源)。

    :param ctx: 上下文(读画面档的区域位置框)
    :param screen: 当前截图,RGB 口径(不读像素,与祝福页找卡同型签名)
    :return: 各张卡,从左往右排
    """
    cards: list[StationCard] = []
    for area_name in AREA_EQUATION_CARD_SLOTS:
        area = ctx.screen_loader.get_area(EQUATION_SCREEN, area_name)
        if area is None:
            raise ValueError(f'画面档缺少区域 ({EQUATION_SCREEN}, {area_name}),无法读方程卡位')
        cards.append(StationCard(
            area.rect.x1, area.rect.y1, area.rect.x2, area.rect.y2,
            area.rect.center.x, area.rect.center.y))
    return cards


def scan_turn_angle(step: int) -> float:
    """扫描转镜序列第 step 步要转的角度:左右交替、由近及远。

    :param step: 第几步,1 起
    :return: 角度,正数往右转;+30、-30、+60、-60……
    """
    magnitude = SCAN_STEP_ANGLE * ((step + 1) // 2)
    return magnitude if step % 2 == 1 else -magnitude


def read_area_text(ctx: SrContext, screen: MatLike, screen_name: str, area_name: str) -> str:
    """读画面档纯定位区内的文本(带检测的文字识别,按区域过滤)。

    要读可能没字的区域时必须用带检测的识别:没字时单行识别会瞎读出字,
    不能拿「读出了东西」当成有提示。

    :param ctx: 上下文
    :param screen: 当前截图,RGB 口径
    :param screen_name: 画面名
    :param area_name: 区域名(画面档纯定位区)
    :return: 读到的文本,多行按识别序拼接;没读到返回空串
    """
    area = ctx.screen_loader.get_area(screen_name, area_name)
    if area is None:
        raise ValueError(f'画面档缺少区域 ({screen_name}, {area_name}),无法读文本')
    ocr_result_list = ctx.ocr_service.get_ocr_result_list(
        screen, rect=area.rect, crop_first=False)
    return ''.join(result.data for result in ocr_result_list).strip()


def parse_region_type(text: str | None) -> str | None:
    """从「楼层类型」一行读出的串里认层类型(纯函数):去掉空格(含全角空格)
    和括号里的进度「(3/13)」(全角、半角括号都去),交给 match_region_type
    与 13 个区域名比对,返回区域名;一个都对不上或同时对上两个返回 None。

    层场景的立体地名牌会压住这一行,读出的串混着地名(实机读成
    「(3/13) 第一维面市穿造」),match_region_type 靠区域名首字/尾字的
    唯一性兜住这种情况。

    :param text: 「楼层类型」一行读出的串
    :return: 13 个区域名之一;认不出或没读到字返回 None
    """
    # 函数内导入:div_uni_station_card_read 在模块级导入本模块,模块级互导会循环导入
    from sr_od.application.div_uni.obs.recognizers.div_uni_station_card_read import (
        match_region_type,
    )
    if not text:
        return None
    no_space = text.replace(' ', '').replace('\u3000', '')
    no_progress = re.sub(r'[（(][^（）()]*[）)]', '', no_space)
    return match_region_type(no_progress)


def read_region_type(ctx: SrContext, screen: MatLike) -> str | None:
    """读对局探索左上角「楼层类型」整行,认出这一层的类型(层操作单元
    规范叫「认层」的读数)。

    用画面档读数区「读数-楼层类型」整行读字(带检测的文字识别:区域里
    可能没字——刚进层的加载段左上角还没出字),交给 parse_region_type;
    读不出字或认不出类型返回 None,不猜。

    :param ctx: 上下文
    :param screen: 当前截图,RGB 口径
    :return: 13 个区域名之一;读不出或认不出返回 None
    """
    text = read_area_text(ctx, screen, EXPLORE_SCREEN, AREA_READ_FLOOR_TYPE)
    return parse_region_type(text)


def parse_station_progress(text: str | None) -> tuple[int, int] | None:
    """从「楼层类型」一行读出的串里认出站数进度(纯函数),返回(当前站, 总站)。

    取第一对括号(全角、半角都认)里的内容,没有括号拿整串;里面有「数字/
    数字」(斜杠认半角、全角)直接用。没有斜杠时按文字识别已知的毛病反推
    ——斜杠没了、斜杠被读成 1——能反推是因为括号里的形状固定:当前站、
    斜杠、总站,总站恒为 STATIONS_PER_GAME;各找当前站在 1 到总站之间的
    切法,合起来恰好一种才算。最后核合法性:总站要等于一局的站数,当前站
    不小于 1、不大于总站。

    :param text: 「楼层类型」一行读出的串
    :return: (当前站, 总站);认不出或切法分不清返回 None,不猜
    """
    if not text:
        return None
    no_space = text.replace(' ', '').replace('\u3000', '')
    paren = re.search(r'[（(]([^（）()]*)[）)]', no_space)
    content = paren.group(1) if paren is not None else no_space
    candidates: set[tuple[int, int]] = set()
    slash = re.search(r'(\d+)[/／](\d+)', content)
    if slash is not None:
        candidates.add((int(slash.group(1)), int(slash.group(2))))
    else:
        total_str = str(STATIONS_PER_GAME)
        # 斜杠没了:当前站的数字连着总站
        if content.endswith(total_str):
            current = content[:-len(total_str)]
            if current.isdigit() and 1 <= int(current) <= STATIONS_PER_GAME:
                candidates.add((int(current), STATIONS_PER_GAME))
        # 斜杠被读成 1:当前站的数字、一个 1、总站三段连着
        for i in range(1, len(content)):
            if content[i] == '1' and content[i + 1:] == total_str:
                current = content[:i]
                if current.isdigit() and 1 <= int(current) <= STATIONS_PER_GAME:
                    candidates.add((int(current), STATIONS_PER_GAME))
    if len(candidates) != 1:
        return None
    current, total = candidates.pop()
    if total != STATIONS_PER_GAME or not 1 <= current <= total:
        return None
    return current, total


def read_station_progress(ctx: SrContext, screen: MatLike) -> tuple[int, int] | None:
    """读对局探索左上角「楼层类型」整行,认出(当前站, 总站)。

    与 read_region_type 用同一个读数区域再读一次字(带检测的文字识别,
    区域里可能没字),交给 parse_station_progress;读不出字或认不出返回
    None,不猜。

    :param ctx: 上下文
    :param screen: 当前截图,RGB 口径
    :return: (当前站, 总站);读不出返回 None
    """
    text = read_area_text(ctx, screen, EXPLORE_SCREEN, AREA_READ_FLOOR_TYPE)
    return parse_station_progress(text)


def find_event_options(ctx: SrContext, screen: MatLike) -> list[Point]:
    """在「差分宇宙-事件选项」的「标志-选项星标」竖条里多处匹配星形小图标,
    现找当前页的各选项。

    每个选项标题行前有一颗星形小图标,横坐标固定;可选的是白色、不可选的
    是暗色,普通模板匹配对暗色同样认出。命中几个星标就有几个选项,从上往
    下就是第 1 到第 N 个(选项整组上下居中排,位置随个数变,不按固定行位)。
    同一颗星的滑动窗口命中先按命中中心 y 聚类收拢成一颗星,取各簇的平均
    中心;点击时点星标右边约 60 像素的标题文字上。

    :param ctx: 上下文(读画面档的模板区定义)
    :param screen: 当前截图,RGB 口径
    :return: 各选项星标的中心点,从上往下排;一个都没命中返回空列表
    """
    area = ctx.screen_loader.get_area(OPTIONS_SCREEN, AREA_STAR_MARK)
    if area is None:
        raise ValueError(f'画面档缺少区域 ({OPTIONS_SCREEN}, {AREA_STAR_MARK}),无法现找选项')
    mrl = ctx.tm.crop_and_match_template(
        screen, area.rect, area.template_sub_dir, area.template_id,
        threshold=area.template_match_threshold, only_best=False)
    # 匹配坐标是竖条裁片内的相对坐标,加回区域原点换算画面坐标
    centers: list[tuple[float, float]] = sorted(
        (m.x + area.rect.x1 + m.w / 2, m.y + area.rect.y1 + m.h / 2)
        for m in mrl.arr)
    clusters: list[list[tuple[float, float]]] = []
    for center in centers:
        if not clusters or center[1] - clusters[-1][-1][1] > STAR_CLUSTER_GAP:
            clusters.append([center])
        else:
            clusters[-1].append(center)
    return [Point(int(round(sum(cx for cx, _ in cluster) / len(cluster))),
                  int(round(sum(cy for _, cy in cluster) / len(cluster))))
            for cluster in clusters]


def read_event_option_title(ctx: SrContext, screen: MatLike, star: Point) -> tuple[str | None, bool]:
    """读一个选项的标题行,顺带判它能不能选。

    裁片横向从星标中心往右 EVENT_TITLE_LEFT_OFFSET 起、到「区域-选项列」
    右沿里侧 EVENT_TITLE_RIGHT_INSET,纵向上下各 EVENT_TITLE_HALF_HEIGHT。
    标题行走带检测的文字识别(默认先裁剪再识别):整图识别会把星标并进标题,
    整行读会丢字、多标点(离线核对口径)。能不能选按同一块裁片里的暖色像素
    数判:金黄标题行是暖的,整框发灰的没有暖色像素;已选中行的金色边框也是
    暖色,判成能选与事实一致。只要星标找得到像素数就算得出来,交回的永远
    是 True 或 False。

    :param ctx: 上下文(读画面档的区域位置框)
    :param screen: 当前截图,RGB 口径
    :param star: 这颗星标的中心(1920×1080 画面坐标)
    :return: (标题行或 None, 能不能选);标题行没读出是 None
    """
    _, _, column_x2, _ = require_area_rect(ctx, OPTIONS_SCREEN, AREA_OPTION_COLUMN)
    left = star.x + EVENT_TITLE_LEFT_OFFSET
    top = star.y - EVENT_TITLE_HALF_HEIGHT
    right = column_x2 - EVENT_TITLE_RIGHT_INSET
    bottom = star.y + EVENT_TITLE_HALF_HEIGHT
    rect = Rect(left, top, right, bottom)
    ocr_result_list = ctx.ocr_service.get_ocr_result_list(screen, rect=rect)
    title = ''.join(result.data for result in ocr_result_list).strip()
    crop = cv2_utils.crop_image_only(screen, rect)
    warm = int((crop[..., 0].astype(int) - crop[..., 2].astype(int)
                >= EVENT_TITLE_WARM_DIFF).sum())
    return (title if title else None), warm >= EVENT_TITLE_WARM_MIN_PIXELS


def read_event_name(ctx: SrContext, screen: MatLike,
                    screen_name: str = OPTIONS_SCREEN) -> str | None:
    """读左下角的事件名(画面档纯定位区「读数-事件名」的框里整行读)。

    用整行读不用带检测的文字识别:带检测会把「特别优惠」的「别」读成繁体
    「別」,整行读在样本上没有一帧读错字;整行读在没字的图上会瞎读出字,
    但调本函数的前提是本页找到了星标/选项行,事件页上事件名恒在。

    :param ctx: 上下文(读画面档的区域位置框)
    :param screen: 当前截图,RGB 口径
    :param screen_name: 从哪张画面档取「读数-事件名」,默认事件选项页;
        对话选项页传 EMBED_OPTIONS_SCREEN(两页的框一样,画面档各自登记)
    :return: 事件名;没读出返回 None
    """
    rect = require_area_rect(ctx, screen_name, AREA_EVENT_NAME)
    crop = cv2_utils.crop_image_only(screen, Rect(*rect))
    text = ctx.ocr.run_ocr_single_line(crop).strip()
    return text if text else None


def read_event_page(ctx: SrContext, screen: MatLike) -> EventPageRead | None:
    """读一页事件选项:事件名加各选项的序号、标题行、能不能选。

    星标由 find_event_options 现找,一颗都没有交回 None(不交回空列表:
    空列表和「没读到」分不开);各选项从上往下逐个读标题行并判能不能选,
    事件名单独读,读不到的各项各自是 None,不补默认值。只吃传入的截图,
    不改状态、不缓存。

    :param ctx: 上下文
    :param screen: 当前截图,RGB 口径
    :return: 一页读数;一颗星标都没找到返回 None
    """
    stars = find_event_options(ctx, screen)
    if not stars:
        return None
    options: list[EventOptionRead] = []
    for idx, star in enumerate(stars, start=1):
        title, selectable = read_event_option_title(ctx, screen, star)
        options.append(EventOptionRead(slot=idx, title=title,
                                       selectable=selectable, star=star))
    return EventPageRead(event_name=read_event_name(ctx, screen), options=options)


def find_embed_option_rows(ctx: SrContext, screen: MatLike) -> list[Point]:
    """在「差分宇宙-事件对话选项」的「标志-选项行箭头」竖条里多处匹配行前
    箭头图标,现找当前页的各内嵌选项行。

    每行前面一个白色右箭头图标,横坐标固定;第一行的位置固定,多出来的行
    往下加(行距约 80 像素),行数随事件变,不按固定行位建档。同一处命中
    的滑动窗口先按命中中心 y 聚类收拢,取各簇的平均中心;点击时点图标中
    心往右约 60 像素的标题文字上。

    :param ctx: 上下文(读画面档的模板区定义)
    :param screen: 当前截图,RGB 口径
    :return: 各行箭头图标的中心点,从上往下排;一个都没命中返回空列表
    """
    area = ctx.screen_loader.get_area(EMBED_OPTIONS_SCREEN, AREA_EMBED_ROW_ARROW)
    if area is None:
        raise ValueError(
            f'画面档缺少区域 ({EMBED_OPTIONS_SCREEN}, {AREA_EMBED_ROW_ARROW}),无法现找选项行')
    mrl = ctx.tm.crop_and_match_template(
        screen, area.rect, area.template_sub_dir, area.template_id,
        threshold=area.template_match_threshold, only_best=False)
    # 匹配坐标是竖条裁片内的相对坐标,加回区域原点换算画面坐标
    centers: list[tuple[float, float]] = sorted(
        (m.x + area.rect.x1 + m.w / 2, m.y + area.rect.y1 + m.h / 2)
        for m in mrl.arr)
    clusters: list[list[tuple[float, float]]] = []
    for center in centers:
        if not clusters or center[1] - clusters[-1][-1][1] > EMBED_ROW_CLUSTER_GAP:
            clusters.append([center])
        else:
            clusters[-1].append(center)
    return [Point(int(round(sum(cx for cx, _ in cluster) / len(cluster))),
                  int(round(sum(cy for _, cy in cluster) / len(cluster))))
            for cluster in clusters]


def read_embed_option_title(ctx: SrContext, screen: MatLike, row: Point) -> str | None:
    """读一行内嵌选项的标题行。

    裁片横向从箭头图标中心往右 EMBED_TITLE_LEFT_OFFSET 起、到「区域-对话
    选项列」右沿里侧 EMBED_TITLE_RIGHT_INSET,纵向上下各
    EMBED_TITLE_HALF_HEIGHT。标题行走带检测的文字识别(默认先裁剪再识别):
    整行读会丢字、多标点(离线核对口径)。不判能不能选:内嵌行没有「能选」
    的标记可依(行框亮白推断是鼠标悬停高亮,不是可选标记),每一行都当
    能选的试。

    :param ctx: 上下文(读画面档的区域位置框)
    :param screen: 当前截图,RGB 口径
    :param row: 这一行箭头图标的中心(1920×1080 画面坐标)
    :return: 标题行;没读出是 None
    """
    _, _, column_x2, _ = require_area_rect(ctx, EMBED_OPTIONS_SCREEN, AREA_EMBED_OPTION_COLUMN)
    rect = Rect(row.x + EMBED_TITLE_LEFT_OFFSET,
                row.y - EMBED_TITLE_HALF_HEIGHT,
                column_x2 - EMBED_TITLE_RIGHT_INSET,
                row.y + EMBED_TITLE_HALF_HEIGHT)
    ocr_result_list = ctx.ocr_service.get_ocr_result_list(screen, rect=rect)
    title = ''.join(result.data for result in ocr_result_list).strip()
    return title if title else None


def read_embed_options(ctx: SrContext, screen: MatLike) -> EventPageRead | None:
    """读一页对话选项:事件名加各选项行的序号、标题行、箭头图标中心。

    行由 find_embed_option_rows 现找,一行都没有交回 None(不交回空列表:
    空列表和「没读到」分不开);各行从上往下逐个读标题,事件名单独读,
    读不到的各项各自是 None,不补默认值。selectable 恒 None:内嵌行判不出
    能不能选。只吃传入的截图,不改状态、不缓存。

    :param ctx: 上下文
    :param screen: 当前截图,RGB 口径
    :return: 一页读数;一处箭头都没找到返回 None
    """
    rows = find_embed_option_rows(ctx, screen)
    if not rows:
        return None
    options: list[EventOptionRead] = []
    for idx, row in enumerate(rows, start=1):
        title = read_embed_option_title(ctx, screen, row)
        options.append(EventOptionRead(slot=idx, title=title,
                                       selectable=None, star=row))
    return EventPageRead(event_name=read_event_name(ctx, screen, EMBED_OPTIONS_SCREEN),
                         options=options)


def find_text_center(ctx: SrContext, screen: MatLike,
                     screen_name: str, area_name: str) -> Point | None:
    """在画面档文字区里找目标文字并返回命中文字行的中心点。

    现成的 read_area_text 只给文字不给位置;本函数走同一识别链(区域内
    OCR + 目标文字相似匹配),命中行框的中心可直接当点击点(文字在哪儿
    点哪儿)。命中多行时返回识别序的第一行。

    :param ctx: 上下文
    :param screen: 当前截图,RGB 口径
    :param screen_name: 画面名
    :param area_name: 区域名(画面档文字区)
    :return: 命中文字行的中心点;没命中返回 None
    """
    area = ctx.screen_loader.get_area(screen_name, area_name)
    if area is None:
        raise ValueError(f'画面档缺少区域 ({screen_name}, {area_name}),无法找文字位置')
    if not area.is_text_area:
        raise ValueError(f'区域 ({screen_name}, {area_name}) 不是文字区,无法找文字位置')
    ocr_result_list = ctx.ocr_service.get_ocr_result_list(
        screen, rect=area.rect, color_range=area.color_range, crop_first=True)
    for result in ocr_result_list:
        if str_utils.find_by_lcs(gt(area.text, 'game'), result.data,
                                 percent=area.lcs_percent):
            return Point(int(result.x + result.w / 2), int(result.y + result.h / 2))
    return None


def is_event_options_page(ctx: SrContext, screen: MatLike) -> bool:
    """认「差分宇宙-事件选项」页:「查看祝福与方程」在,并且选项列里至少有一颗星标。

    :param ctx: 上下文(读画面档区域)
    :param screen: 当前截图,RGB 口径
    :return: 是事件选项页返回 True
    """
    if find_area(ctx=ctx, screen=screen, screen_name=OPTIONS_SCREEN,
                 area_name=AREA_OPTIONS_MARK_BLESS) != FindAreaResultEnum.TRUE:
        return False
    return len(find_event_options(ctx, screen)) > 0


def is_event_dialog_page(ctx: SrContext, screen: MatLike) -> bool:
    """认「差分宇宙-事件对话」页:「选择」按钮或继续箭头任一在(出了
    「选择」按钮以后箭头被换掉,这页只剩对话中状态才有的画面标志)。

    :param ctx: 上下文(读画面档区域)
    :param screen: 当前截图,RGB 口径
    :return: 任一标志在返回 True
    """
    return (find_area(ctx=ctx, screen=screen, screen_name=DIALOG_SCREEN,
                      area_name=AREA_DIALOG_CHOICE_BTN) == FindAreaResultEnum.TRUE
            or find_area(ctx=ctx, screen=screen, screen_name=DIALOG_SCREEN,
                         area_name=AREA_DIALOG_ARROW_MARK) == FindAreaResultEnum.TRUE)


def is_embed_options_page(ctx: SrContext, screen: MatLike) -> bool:
    """认「差分宇宙-事件对话选项」页:选项行的箭头图标至少认出一处。

    只看箭头图标这一个区域,不读左上角的「差分宇宙」:调用方都只在差分
    宇宙对局里跑,截图不会是模拟宇宙的事件页(模拟宇宙的事件对话同位置
    也有同款白色右箭头,靠画面档的两个识别标志区分是认画面的事)。

    :param ctx: 上下文(读画面档区域)
    :param screen: 当前截图,RGB 口径
    :return: 是对话选项页返回 True
    """
    return find_area(ctx=ctx, screen=screen, screen_name=EMBED_OPTIONS_SCREEN,
                     area_name=AREA_EMBED_ROW_ARROW) == FindAreaResultEnum.TRUE


def which_event_page(ctx: SrContext, screen: MatLike) -> str | None:
    """认当前停在三张事件页的哪一张:事件对话页(继续箭头在,或「选择」
    按钮在)、事件选项页、事件对话选项页(选项行的箭头图标至少认出一处)。
    认出哪张交回那张的画面名;都不是交回 None。

    顺序:选项页 → 对话选项页 → 对话页。选项页和对话选项页各靠自己的
    图标区,互斥;对话页的「选择」按钮在对话选项页上也在,所以放最后。
    三个画面级函数都不读左上角的「差分宇宙」:调用方都只在差分宇宙对局
    里跑,截图不会是模拟宇宙的事件页。

    :param ctx: 上下文(读画面档区域)
    :param screen: 当前截图,RGB 口径
    :return: 三张事件页的画面名之一;都不是返回 None
    """
    if is_event_options_page(ctx, screen):
        return OPTIONS_SCREEN
    if is_embed_options_page(ctx, screen):
        return EMBED_OPTIONS_SCREEN
    if is_event_dialog_page(ctx, screen):
        return DIALOG_SCREEN
    return None


def is_in_explore(ctx: SrContext, screen: MatLike) -> bool:
    """认「还在对局探索」:左上角楼层文字命中,或左面板的面具等级、方程名
    两行都读得出字。场景的立体地名牌在有些镜头角度正好压住左上角楼层
    文字(识别读成别的字),左面板两行不被压住,循环里靠它兜住误判。

    :param ctx: 上下文(读画面档区域)
    :param screen: 当前截图,RGB 口径
    :return: 还在对局探索返回 True
    """
    if find_area(ctx=ctx, screen=screen, screen_name=EXPLORE_SCREEN,
                 area_name=AREA_FLOOR_TYPE) == FindAreaResultEnum.TRUE:
        return True
    return (read_area_text(ctx, screen, EXPLORE_SCREEN, AREA_MASK_LEVEL) != ''
            and read_area_text(ctx, screen, EXPLORE_SCREEN, AREA_EQUATION_NAME) != '')


def is_in_battle(ctx: SrContext, screen: MatLike) -> bool:
    """认「在战斗画面上」:左上角的波次小旗、右上角的暂停按钮两个图标
    区域都命中才算。

    两个图标战斗全程都在(含进战斗的开场演出);右下角「敌方行动中／
    我方行动中」那两行字只在轮到一方行动时出现,一场战斗的大部分时间
    不在,不拿它们判。别的玩法的战斗界面同位置也有这两个图标,所以画面
    档不设识别标志(看画面的工具不会把这个画面认成精准命中,也判不出
    「是差分宇宙的战斗」),只由差分宇宙的代码用本函数判。

    :param ctx: 上下文(读画面档区域)
    :param screen: 当前截图,RGB 口径
    :return: 在战斗画面上返回 True
    """
    return (find_area(ctx=ctx, screen=screen, screen_name=BATTLE_SCREEN,
                      area_name=AREA_BATTLE_WAVE_FLAG) == FindAreaResultEnum.TRUE
            and find_area(ctx=ctx, screen=screen, screen_name=BATTLE_SCREEN,
                          area_name=AREA_BATTLE_PAUSE_BUTTON) == FindAreaResultEnum.TRUE)
