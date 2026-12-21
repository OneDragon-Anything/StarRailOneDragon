"""差分宇宙-探索画面额外识别器(per-screen recognizer):``analyze_screen``
精准命中「差分宇宙-探索」后按 ``screen_name`` 查表调用,把随意门的状态
(睡着 / 醒着 / 读不到)和攻击框(过了过滤的敌人准星)塞进 ``extras``。

读数和层操作单元走同一次识别:``find_pink_door`` 找门板框、
``read_door_state`` 按门板框读状态、``find_attack_boxes`` 认攻击框,
三样都是 ``div_uni_run_utils`` 的单一入口——bot 信的框和这里交的是同一批。
读不到交空、不补默认值;不读敌人的方位条、门旁的红色感叹号、首领本体
(没有稳定读法)。
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from one_dragon.base.screen.screen_recognizer import ScreenRecognizer
from sr_od.application.div_uni.operations.run.div_uni_run_utils import (
    EXPLORE_SCREEN,
    find_attack_boxes,
    find_pink_door,
    read_door_state,
)

if TYPE_CHECKING:
    from cv2.typing import MatLike

    from one_dragon.base.screen.screen_info import ScreenInfo
    from sr_od.context.sr_context import SrContext

SCREEN_NAME: str = EXPLORE_SCREEN


class DivUniExploreRecognizer(ScreenRecognizer):
    """差分宇宙-探索画面额外识别器。

    斜着看的门是一条窄竖条,也给出门板框;街尽头警戒线上的红色「!」三角牌
    过得了填充门槛,可能被当成门板(已知缺口,等识别模型挡)。
    """

    screen_name: str = SCREEN_NAME

    extras_doc: dict[str, str] = {
        'door_state': '随意门的状态:「睡着」「醒着」;按门板框读门顶记号和眼睛,读不到是 None,不猜',
        'door_box': '门板框 [左, 上, 右, 下](1920×1080 坐标);门在正前方被人物挡住时是露在人物头上的顶条那块;画面上没找到门板是 None',
        'door_state_evidence': '门的状态是凭什么读出来的:「门板上还有 Zz」「睡眼」「门顶淡蓝光带」「窗里的白色倒三角」'
                              '「窗两侧的醒眼」「门板里的醒眼」之一;读不到时是原因文字,门板没找到时是「画面上没找到门板」',
        'attack_boxes': '过了四道过滤的攻击框(敌人身上的红色圆圈准星)列表:贴着画面左缘或右缘的得分 0.3 以上、'
                        '其余 0.6 以上;贴着画面边缘的是画面外的敌人的标记被游戏压在边上;看了、没有就是空列表。每项有:',
        'attack_boxes[].box': '[左, 上, 右, 下](1920×1080 坐标,裁进画面以后的可见框)',
        'attack_boxes[].center': '框中心 [x, y]',
        'attack_boxes[].score': '识别模型的得分',
        'attack_boxes[].category': '类别:「界面提示被锁定」「界面提示可攻击」之一',
        'attack_boxes[].at_edge': '是否贴着画面左缘或右缘',
    }

    def recognize(
        self,
        ctx: SrContext,
        image: MatLike,
        screen_info: ScreenInfo,   # noqa: ARG002  area 经 screen_loader 读,未直接用入参
    ) -> dict:
        """读随意门的状态和攻击框 → dict;字段含义见 ``extras_doc``。

        :param ctx: 上下文(画面档区域位置框、识别模型)
        :param image: 当前截图,RGB 口径(analyze 已截,复用,不重截)
        :param screen_info: 命中画面的画面档(本识别器的判据不读它)
        :return: 门状态、门板框、依据、攻击框;键与 ``extras_doc`` 一致
        """
        door = find_pink_door(ctx, image)
        door_state: str | None = None
        door_state_evidence: str = '画面上没找到门板'
        door_box: list[int] | None = None
        if door is not None:
            # 门板框坐标来自颜色连块,是 numpy 整数;框架对 extras 做 json.dumps
            # 校验,numpy 标量会被拦成 extras=None,这里转成 Python int
            door_box = [int(door.x1), int(door.y1), int(door.x2), int(door.y2)]
            door_state, door_state_evidence = read_door_state(image, door)
        attack_boxes = find_attack_boxes(ctx, image, time.time())
        return {
            'door_state': door_state,
            'door_box': door_box,
            'door_state_evidence': door_state_evidence,
            'attack_boxes': [
                {
                    'box': [b.x1, b.y1, b.x2, b.y2],
                    'center': [b.cx, b.cy],
                    'score': b.score,
                    'category': b.category,
                    'at_edge': b.at_edge,
                }
                for b in attack_boxes
            ],
        }
