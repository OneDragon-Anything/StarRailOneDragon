from one_dragon.base.config.basic_model_config import BasicModelConfig

# 模型的下载选项（下载地址、保存目录、必需文件）由公共包按 config/repository.yml 的
# 模型资源表统一生成（BasicModelConfig.get_model_options），本文件只放星铁自己的属性。

_DEFAULT_WORLD_PATROL = 'yolov8n-640-simuni-0601'
_BACKUP_WORLD_PATROL = 'yolov8n-640-simuni-0601'

_DEFAULT_SIM_UNI = 'yolov8n-640-simuni-0601'
_BACKUP_SIM_UNI = 'yolov8n-640-simuni-0601'


class ModelConfig(BasicModelConfig):

    @property
    def world_patrol(self) -> str:
        """
        锄大地模型 只允许使用最新的两个模型
        :return:
        """
        current = self.get('world_patrol', _DEFAULT_WORLD_PATROL)
        if current != _DEFAULT_WORLD_PATROL and current != _BACKUP_WORLD_PATROL:
            current = _DEFAULT_WORLD_PATROL
            self.world_patrol = _DEFAULT_WORLD_PATROL
        return current

    @world_patrol.setter
    def world_patrol(self, new_value: str) -> None:
        self.update('world_patrol', new_value)

    @property
    def world_patrol_backup(self) -> str:
        return _BACKUP_WORLD_PATROL

    @property
    def world_patrol_gpu(self) -> bool:
        return self.get('world_patrol_gpu', True)

    @world_patrol_gpu.setter
    def world_patrol_gpu(self, new_value: bool) -> None:
        self.update('world_patrol_gpu', new_value)

    @property
    def sim_uni(self) -> str:
        """
        模拟宇宙模型 只允许使用最新的两个模型
        :return:
        """
        current = self.get('sim_uni', _DEFAULT_SIM_UNI)
        if current != _DEFAULT_SIM_UNI and current != _BACKUP_SIM_UNI:
            current = _DEFAULT_SIM_UNI
            self.sim_uni = _DEFAULT_SIM_UNI
        return current

    @sim_uni.setter
    def sim_uni(self, new_value: str) -> None:
        self.update('sim_uni', new_value)

    @property
    def sim_uni_backup(self) -> str:
        return _BACKUP_SIM_UNI

    @property
    def sim_uni_gpu(self) -> bool:
        return self.get('sim_uni_gpu', True)

    @sim_uni_gpu.setter
    def sim_uni_gpu(self, new_value: bool) -> None:
        self.update('sim_uni_gpu', new_value)

    def using_old_model(self) -> bool:
        """
        是否在使用旧模型
        :return:
        """
        return (self.world_patrol != _DEFAULT_WORLD_PATROL
                or self.sim_uni != _DEFAULT_SIM_UNI
                )
