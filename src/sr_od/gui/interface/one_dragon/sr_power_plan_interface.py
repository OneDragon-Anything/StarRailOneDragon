
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QWidget
from qfluentwidgets import (
    CaptionLabel,
    Dialog,
    FluentIcon,
    LineEdit,
    PrimaryPushButton,
    PushButton,
    ToolButton,
)

from one_dragon.base.config.config_item import ConfigItem
from one_dragon_qt.widgets.column import Column
from one_dragon_qt.widgets.combo_box import ComboBox
from one_dragon_qt.widgets.editable_combo_box import EditableComboBox
from one_dragon_qt.widgets.horizontal_setting_card_group import (
    HorizontalSettingCardGroup,
)
from one_dragon_qt.widgets.setting_card.combo_box_setting_card import (
    ComboBoxSettingCard,
)
from one_dragon_qt.widgets.setting_card.multi_push_setting_card import (
    MultiLineSettingCard,
    MultiPushSettingCard,
)
from one_dragon_qt.widgets.setting_card.switch_setting_card import SwitchSettingCard
from one_dragon_qt.widgets.vertical_scroll_interface import VerticalScrollInterface
from sr_od.application.trailblaze_power.trailblaze_power_config import (
    FastTicketEnum,
    TrailblazePowerPlanItem,
)
from sr_od.config.team_config import FileNumEnum, TeamNumEnum
from sr_od.context.sr_context import SrContext
from sr_od.interastral_peace_guide.guide_def import GuideMission

#: 饰品提取「默认配队」选项的显示文本 对应存储值空串(运行时用存档当前队伍)
DEFAULT_TEAM_NAME: str = '默认配队'


class PowerPlanCard(MultiLineSettingCard):

    changed = Signal(int, TrailblazePowerPlanItem)
    delete = Signal(int)
    move_up = Signal(int)
    move_top = Signal(int)

    def __init__(self, ctx: SrContext,
                 idx: int, plan: TrailblazePowerPlanItem):
        self.ctx: SrContext = ctx
        self.idx: int = idx
        self.plan: TrailblazePowerPlanItem = plan

        self.category_combo_box = ComboBox()
        self.category_combo_box.currentIndexChanged.connect(self.on_category_changed)

        self.mission_combo_box = ComboBox()
        self.mission_combo_box.currentIndexChanged.connect(self.on_mission_changed)

        # 编队序号 (1-9)
        self.team_num_opt = ComboBox()
        self.team_num_opt.currentIndexChanged.connect(self.on_team_changed)
        # 饰品提取的存档编号
        self.file_num_opt = ComboBox()
        self.file_num_opt.currentIndexChanged.connect(self.on_file_changed)
        # 编队名称 (用于饰品提取) 可输入下拉框: 默认配队 + 配队1~9
        self.team_name_combo = EditableComboBox()
        self.team_name_combo.setFixedWidth(100)
        self.team_name_combo.setPlaceholderText('编队名称')
        # 预设编队名无法从游戏枚举 悬浮提示说明「配队N」的映射与自定义输入用法
        self.team_name_combo.setToolTip(
            '「默认配队」=使用存档当前队伍;\n'
            '「配队N」=选择游戏内同名的预设编队(运行时按名称识别);\n'
            '编队名不同可直接输入其他名字。'
        )
        self.team_name_combo.currentTextChanged.connect(self._on_team_name_changed)

        self.character_combo_box = EditableComboBox()
        self.character_combo_box.currentIndexChanged.connect(self.on_character_changed)

        run_times_label = CaptionLabel(text='已运行次数')
        self.run_times_input = LineEdit()
        self.run_times_input.textChanged.connect(self._on_run_times_changed)

        plan_times_label = CaptionLabel(text='计划次数')
        self.plan_times_input = LineEdit()
        self.plan_times_input.textChanged.connect(self._on_plan_times_changed)

        self.move_up_btn = ToolButton(FluentIcon.UP, None)
        self.move_up_btn.clicked.connect(self._on_move_up_clicked)
        self.move_top_btn = ToolButton(FluentIcon.PIN, None)
        self.move_top_btn.clicked.connect(self._on_move_top_clicked)
        self.del_btn = ToolButton(FluentIcon.DELETE, None)
        self.del_btn.clicked.connect(self._on_del_clicked)

        MultiLineSettingCard.__init__(
            self,
            icon=FluentIcon.CALENDAR,
            title='',
            line_list=[
                [
                    self.category_combo_box,
                    self.mission_combo_box,
                    self.team_num_opt,
                    self.file_num_opt,
                    self.team_name_combo,
                    self.character_combo_box,
                ],
                [
                    run_times_label,
                    self.run_times_input,
                    plan_times_label,
                    self.plan_times_input,
                    self.move_up_btn,
                    self.move_top_btn,
                    self.del_btn,
                ]
            ]
        )

        self.init_with_plan(plan)

    def init_category_combo_box(self) -> None:
        config_list = self.ctx.guide_data.get_category_list_in_power_plan()
        self.category_combo_box.set_items(config_list, self.plan.mission.cate)
        # 饰品提取时选择或输入预设编队名称 默认配队则用存档当前队伍
        self.team_num_opt.setVisible(self.plan.mission.cate.cn != '饰品提取')
        self.file_num_opt.setVisible(self.plan.mission.cate.cn == '饰品提取')
        self.team_name_combo.setVisible(self.plan.mission.cate.cn == '饰品提取')

    def init_mission_combo_box(self) -> None:
        category = self.category_combo_box.currentData()
        config_list = self.ctx.guide_data.get_mission_list_in_power_plan(category)
        target_mission = config_list[0].value
        for i in config_list:
            mission: GuideMission = i.value
            if mission.unique_id == self.plan.mission_id:
                target_mission = mission
                break

        self.plan.mission_id = target_mission.unique_id
        self.plan.mission = target_mission

        self.mission_combo_box.set_items(config_list, self.plan.mission)

    def init_team(self) -> None:
        """
        初始化预备编队/饰品提取文件与队伍的下拉框
        """
        # 编队
        self.team_num_opt.set_items([i.value for i in TeamNumEnum], self.plan.team_num)

        # 饰品提取文件
        self.file_num_opt.set_items([i.value for i in FileNumEnum], self.plan.file_num)
        # 饰品提取队伍: 首项「默认配队」=空串 其余为历史输入
        self.team_name_combo.set_items(self._get_team_name_items(), self.plan.team_name)

    def _get_team_name_items(self) -> list[ConfigItem]:
        """
        饰品提取预设编队下拉的选项
        「配队N」要求游戏内预设编队同名(运行时按名称OCR匹配, 名字随队伍走比按位置点选稳);
        当前值不在固定选项时兜底显示 避免旧配置被静默清空
        """
        items: list[ConfigItem] = [ConfigItem(DEFAULT_TEAM_NAME, '')]
        items += [ConfigItem(f'配队{i}', f'配队{i}') for i in range(1, 10)]
        if self.plan.team_name and self.plan.team_name not in {i.value for i in items}:
            items.insert(1, ConfigItem(self.plan.team_name, self.plan.team_name))
        return items

    def init_character_box(self) -> None:
        config_list = (
                [ConfigItem('无', 'none'), ConfigItem('随机', 'random')]
                + [ConfigItem(i.cn, i.id) for i in self.ctx.character_service.characters]
        )
        self.character_combo_box.set_items(config_list, self.plan.support)

    def init_run_times_input(self) -> None:
        self.run_times_input.blockSignals(True)
        self.run_times_input.setText(str(self.plan.run_times))
        self.run_times_input.blockSignals(False)

    def init_plan_times_input(self) -> None:
        self.plan_times_input.blockSignals(True)
        self.plan_times_input.setText(str(self.plan.plan_times))
        self.plan_times_input.blockSignals(False)

    def init_with_plan(self, plan: TrailblazePowerPlanItem) -> None:
        """
        以一个体力计划进行初始化
        """
        self.plan = plan

        self.init_category_combo_box()
        self.init_mission_combo_box()
        self.init_team()
        self.init_character_box()

        self.init_run_times_input()
        self.init_plan_times_input()

    def on_category_changed(self, idx: int) -> None:
        self.init_mission_combo_box()

        # 饰品提取时选择或输入预设编队名称 默认配队则用存档当前队伍
        self.team_num_opt.setVisible(self.plan.mission.cate.cn != '饰品提取')
        self.file_num_opt.setVisible(self.plan.mission.cate.cn == '饰品提取')
        self.team_name_combo.setVisible(self.plan.mission.cate.cn == '饰品提取')

        self.update_by_history()

        self._emit_value()

    def on_mission_changed(self, idx: int) -> None:
        mission: GuideMission = self.mission_combo_box.itemData(idx)
        self.plan.mission_id = mission.unique_id
        self.plan.mission = mission

        self.update_by_history()
        self._emit_value()

    def on_team_changed(self, idx: int) -> None:
        self.plan.team_num = self.team_num_opt.currentData()
        self._emit_value()

    def on_file_changed(self, idx: int) -> None:
        self.plan.file_num = self.file_num_opt.currentData()
        self._emit_value()

    def _on_team_name_changed(self, text: str) -> None:
        # 「默认配队」选项存储为空串 运行时空串即使用存档当前队伍
        self.plan.team_name = '' if text == DEFAULT_TEAM_NAME else text
        self._emit_value()

    def on_character_changed(self, idx: int) -> None:
        self.plan.support = self.character_combo_box.itemData(idx)
        self._emit_value()

    def _on_run_times_changed(self) -> None:
        self.plan.run_times = int(self.run_times_input.text())
        self._emit_value()

    def _on_plan_times_changed(self) -> None:
        self.plan.plan_times = int(self.plan_times_input.text())
        self._emit_value()

    def _emit_value(self) -> None:
        self.changed.emit(self.idx, self.plan)

    def _on_move_up_clicked(self) -> None:
        self.move_up.emit(self.idx)

    def _on_move_top_clicked(self) -> None:
        self.move_top.emit(self.idx)

    def _on_del_clicked(self) -> None:
        self.delete.emit(self.idx)

    def update_by_history(self) -> None:
        """
        根据历史记录更新
        """
        mission: GuideMission = self.mission_combo_box.currentData()
        history = self.ctx.power_config.get_history_by_uid(mission.unique_id)
        if history is None:
            return

        self.plan.team_num = history.team_num
        self.plan.support = history.support
        self.plan.plan_times = history.plan_times
        self.plan.run_times = 0

        self.init_team()
        self.init_character_box()
        self.init_plan_times_input()


class PowerPlanInterface(VerticalScrollInterface):

    def __init__(self, ctx: SrContext, parent=None):
        self.ctx: SrContext = ctx

        VerticalScrollInterface.__init__(
            self,
            object_name='sr_power_plan_interface',
            content_widget=None, parent=parent,
            nav_text_cn='体力计划'
        )

    def get_content_widget(self) -> QWidget:
        self.content_widget = Column()

        self.loop_opt = SwitchSettingCard(
            icon=FluentIcon.SYNC, title='循环执行',
            content='计划全部跑完以后从头再来，直到开拓力用尽'
        )
        self.loop_opt.contentLabel.setToolTip(
            '开启时，计划全部跑完会从头再来，直到开拓力用尽'
            '（开着「快捷补充开拓力」时，算上后备开拓力和燃料）；'
            '关着时，计划跑完一遍就停，到下一个游戏刷新日再从头开始'
        )
        self.quick_restore_opt = SwitchSettingCard(
            icon=FluentIcon.ADD_TO, title='快捷补充开拓力',
            content='和游戏里的同名开关一致，进副本面板时替你拨好'
        )
        self.quick_restore_opt.contentLabel.setToolTip(
            '和游戏里的同名开关一致：程序进副本面板时会把它按这里的开关拨好'
            '（调完不恢复）；开着时开拓力不够游戏会自己扣，先后备开拓力、'
            '不够再扣燃料（不会用星琼），开着「循环执行」时会把它们一直用到不够刷一次；'
            '关着时开拓力不够会弹「开拓力补充」窗口，程序点取消，这一轮算开拓力不足'
        )
        self.use_fast_ticket_opt = ComboBoxSettingCard(
            icon=FluentIcon.SPEED_HIGH, title='快速刷取',
            content='有券就用券刷，不打战斗，开拓力照扣',
            options_enum=FastTicketEnum,
        )
        self.use_fast_ticket_opt.contentLabel.setToolTip(
            '拟造花萼、凝滞虚影有券就用券刷，不打战斗，开拓力照扣；没有张数上限'
        )
        self.use_deep_immersifier_opt = SwitchSettingCard(
            icon=FluentIcon.LIBRARY, title='位面饰品沉浸器',
            content='开着先用深度沉浸器快速提取；关着挡不住沉浸器'
        )
        self.use_deep_immersifier_opt.contentLabel.setToolTip(
            '缺省开：升级以后第一次跑饰品提取的计划就会开始花深度沉浸器。\n'
            '开着时，饰品提取先用深度沉浸器走游戏自带的「位面饰品快速提取」窗口，'
            '不进副本，一次花 1 个深度沉浸器，不用开拓力和沉浸器，没有存档也能提取。\n'
            '关着时，不走快速提取、不花深度沉浸器，但挡不住沉浸器——'
            '挑战面板那条路账号有沉浸器时游戏照样先用它。'
        )
        # 固定两行、每行两张:并排分组是纯水平布局不折行,一行放四张会把计划行的
        # 下拉框、次数和按钮挤到默认窗口(1140 像素)外
        self.content_widget.add_widget(
            HorizontalSettingCardGroup([self.loop_opt, self.quick_restore_opt], spacing=6)
        )
        self.content_widget.add_widget(
            HorizontalSettingCardGroup([self.use_fast_ticket_opt, self.use_deep_immersifier_opt], spacing=6)
        )

        self.cancel_btn = PushButton(icon=FluentIcon.CANCEL, text='撤销')
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._on_cancel_clicked)

        self.remove_all_completed_btn = PushButton(
            icon=FluentIcon.DELETE, text='删除已完成'
        )
        self.remove_all_completed_btn.clicked.connect(self._on_remove_all_completed_clicked)

        self.remove_all_btn = PushButton(
            icon=FluentIcon.DELETE, text='删除所有'
        )
        self.remove_all_btn.clicked.connect(self._on_remove_all_clicked)

        self.remove_setting_card = MultiPushSettingCard(btn_list=[
            self.cancel_btn,
            self.remove_all_completed_btn,
            self.remove_all_btn
        ], icon=FluentIcon.DELETE, title='删除体力计划')
        self.content_widget.add_widget(self.remove_setting_card)

        self.card_list: list[PowerPlanCard] = []

        self.plus_btn = PrimaryPushButton(text='新增')
        self.plus_btn.clicked.connect(self._on_add_clicked)
        self.content_widget.add_widget(self.plus_btn, stretch=1)

        return self.content_widget

    def on_interface_shown(self) -> None:
        VerticalScrollInterface.on_interface_shown(self)

        self.loop_opt.init_with_adapter(self.ctx.power_config.loop_adapter)
        self.quick_restore_opt.init_with_adapter(self.ctx.power_config.quick_restore_adapter)
        self.use_fast_ticket_opt.init_with_adapter(self.ctx.power_config.use_fast_ticket_adapter)
        self.use_deep_immersifier_opt.init_with_adapter(self.ctx.power_config.use_deep_immersifier_adapter)
        self.update_plan_list_display()

    def on_interface_hidden(self) -> None:
        VerticalScrollInterface.on_interface_hidden(self)

    def update_plan_list_display(self):
        plan_list = self.ctx.power_config.plan_list

        if len(plan_list) > len(self.card_list):
            self.content_widget.remove_widget(self.plus_btn)

            while len(self.card_list) < len(plan_list):
                idx = len(self.card_list)
                card = PowerPlanCard(self.ctx, idx, plan_list[idx])
                card.changed.connect(self._on_plan_item_changed)
                card.delete.connect(self._on_plan_item_deleted)
                card.move_up.connect(self._on_plan_item_move_up)
                card.move_top.connect(self._on_plan_item_move_top)

                self.card_list.append(card)
                self.content_widget.add_widget(card)

            self.content_widget.add_widget(self.plus_btn, stretch=1)

        for idx, plan in enumerate(plan_list):
            card = self.card_list[idx]
            card.init_with_plan(plan)

        while len(self.card_list) > len(plan_list):
            card = self.card_list[-1]
            self.content_widget.remove_widget(card)
            card.deleteLater()
            self.card_list.pop(-1)

    def _on_add_clicked(self) -> None:
        self.ctx.power_config.add_plan()
        self.update_plan_list_display()

    def _on_plan_item_changed(self, idx: int, plan: TrailblazePowerPlanItem) -> None:
        self.ctx.power_config.update_plan(idx, plan)

    def _on_plan_item_deleted(self, idx: int) -> None:
        self.ctx.power_config.delete_plan(idx)
        self.update_plan_list_display()

    def _on_plan_item_move_up(self, idx: int) -> None:
        self.ctx.power_config.move_up(idx)
        self.update_plan_list_display()

    def _on_plan_item_move_top(self, idx: int) -> None:
        self.ctx.power_config.move_top(idx)
        self.update_plan_list_display()

    def _on_remove_all_completed_clicked(self) -> None:
        dialog = Dialog('警告', '是否删除所有已完成的体力计划？', self)
        dialog.setTitleBarVisible(False)
        dialog.yesButton.setText('确定')
        dialog.cancelButton.setText('取消')
        if dialog.exec():
            self.plan_list_backup = self.ctx.power_config.plan_list.copy()
            not_completed_plans = [plan for plan in self.ctx.power_config.plan_list
                                if plan.run_times < plan.plan_times]
            self.ctx.power_config.plan_list = not_completed_plans.copy()
            self.ctx.power_config.save()
            self.cancel_btn.setEnabled(True)
        self.update_plan_list_display()

    def _on_remove_all_clicked(self) -> None:
        dialog = Dialog('警告', '是否删除所有体力计划？', self)
        dialog.setTitleBarVisible(False)
        dialog.yesButton.setText('确定')
        dialog.cancelButton.setText('取消')
        if dialog.exec():
            self.plan_list_backup = self.ctx.power_config.plan_list.copy()
            self.ctx.power_config.plan_list.clear()
            self.ctx.power_config.save()
            self.cancel_btn.setEnabled(True)
        self.update_plan_list_display()

    def _on_cancel_clicked(self) -> None:
        self.ctx.power_config.plan_list = self.plan_list_backup.copy()
        self.cancel_btn.setEnabled(False)
        self.update_plan_list_display()

