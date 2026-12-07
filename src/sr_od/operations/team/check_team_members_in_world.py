
from cv2.typing import MatLike

from one_dragon.base.operation.operation_node import operation_node
from one_dragon.base.operation.operation_round_result import OperationRoundResult
from one_dragon.utils import cv2_utils, str_utils
from one_dragon.utils.i18_utils import gt
from one_dragon.utils.log_utils import log
from sr_od.config.avatar_templates import iter_avatar_templates
from sr_od.context.sr_context import SrContext
from sr_od.operations.sr_operation import SrOperation
from sr_od.screen_state import common_screen_state
from sr_od.services.character.character_def import Character


class CheckTeamMembersInWorld(SrOperation):
    """读取当前大世界配队的四名角色(按名字与头像双重识别,未识别出的位置为 None),
    结果经运行结果 data 返回并同步更新 ctx.team_info。
    起点:大世界(右侧需显示 4 名角色头像);终点:大世界(原画面,纯读数)。
    """

    def __init__(self, ctx: SrContext, character_list: list[Character] | None = None):
        """
        :param ctx: 上下文
        :param character_list: 预填的配队角色(识别只补空位);传 None 全部识别
        """
        SrOperation.__init__(self, ctx, op_name=gt('组队角色判断'))

        self.character_list: list[Character] = [None, None, None, None] if character_list is None else character_list

    @operation_node(name='画面识别', node_max_retry_times=5, is_start_node=True)
    def check_screen(self) -> OperationRoundResult:
        screen = self.last_screenshot

        if not common_screen_state.is_normal_in_world(self.ctx, screen):
            return self.round_retry('未在大世界画面', wait=1)

        self._check_by_name(screen)
        self._check_by_avatar(screen)

        self.ctx.team_info.update_character_list(self.character_list)
        log.info('当前配队 %s', [i.cn if i is not None else None for i in self.character_list])
        return self.round_success(data=self.character_list)

    def _check_by_name(self, screen: MatLike):
        """
        用名字匹配
        :param screen:
        :return:
        """
        for i in range(4):
            if self.character_list[i] is not None:
                continue
            area = self.ctx.screen_loader.get_area('大世界', f'队伍-角色名称-{i + 1}')

            part = cv2_utils.crop_image_only(screen, area.rect)

            character_name = self.ctx.ocr.run_ocr_single_line(part)
            best_character: Character | None = None
            best_lcs: int | None = None
            for character in self.ctx.character_service.characters:
                lcs = str_utils.longest_common_subsequence_length(gt(character.cn, 'ocr'), character_name)
                if lcs == 0:
                    continue
                if best_character is None or lcs > best_lcs:
                    best_character = character
                    best_lcs = lcs

            self.character_list[i] = best_character

    def _check_by_avatar(self, screen: MatLike):
        """
        用头像匹配
        :param screen:
        :return:
        """
        for i in range(4):
            if self.character_list[i] is not None:
                continue
            area = self.ctx.screen_loader.get_area('大世界', f'队伍-角色头像-{i + 1}')

            part = cv2_utils.crop_image_only(screen, area.rect)
            source_kps, source_desc = cv2_utils.feature_detect_and_compute(part)

            best_character: Character | None = None
            best_confidence: float | None = None
            for entry in iter_avatar_templates(self.ctx):
                template_kps, template_desc = entry.info.features
                mr = cv2_utils.feature_match_for_one(
                    source_kps, source_desc, template_kps, template_desc,
                    entry.info.raw.shape[1], entry.info.raw.shape[0])

                if mr is not None and (best_confidence is None
                                       or mr.confidence > best_confidence):
                    best_character = entry.character
                    best_confidence = float(mr.confidence)

            self.character_list[i] = best_character
