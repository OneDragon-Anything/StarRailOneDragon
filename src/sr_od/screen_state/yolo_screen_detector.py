import concurrent.futures
import threading

from cv2.typing import MatLike

from one_dragon.utils import yolo_config_utils
from one_dragon.yolo.detect_utils import DetectFrameResult
from one_dragon.yolo.yolov8_onnx_det import Yolov8Detector
from sr_od.config.game_const import OPPOSITE_DIRECTION

_EXECUTOR = concurrent.futures.ThreadPoolExecutor(thread_name_prefix='sr_yolo_detector', max_workers=1)


class YoloScreenDetector:

    def __init__(self,
                 sim_uni_model_download_url: str,
                 world_patrol_model_download_url: str,
                 sim_uni_model_name: str | None = None,
                 sim_uni_gpu: bool = False,
                 standard_resolution_w: int = 1920,
                 standard_resolution_h: int = 1080
                 ):
        # 本类不持有上下文:两个模型的下载根地址、模拟宇宙按需建用的模型名和显卡开关,由构造方按模型配置算好传入
        self.sim_uni_model_download_url: str = sim_uni_model_download_url
        self.world_patrol_model_download_url: str = world_patrol_model_download_url

        self.standard_resolution_w: int = standard_resolution_w
        self.standard_resolution_h: int = standard_resolution_h

        self._build_lock: threading.Lock = threading.Lock()  # 建模型要互斥:两个线程同时第一次用会各下载一次、写同一个文件

        self.sim_uni_yolo: Yolov8Detector | None = None  # 模拟宇宙用的模型
        # 模型对象在的时候是它的名字;不在的时候是下一次按需建要用的名字;空值表示不按需建
        self.sim_uni_model_name: str | None = sim_uni_model_name
        self.sim_uni_gpu: bool = sim_uni_gpu

        self.world_patrol_yolo: Yolov8Detector | None = None  # 锄大地用的模型
        self.world_patrol_model_name: str | None = None  # 锄大地模型的名字;模型对象不在的时候是空值

        self.last_async_future: concurrent.futures.Future | None = None  # 上一次异步回调
        self.last_detect_result: DetectFrameResult | None = None  # 上一次识别结果

    @staticmethod
    def _new_yolo(download_url: str, category: str, model_name: str, gpu: bool) -> Yolov8Detector:
        return Yolov8Detector(
            model_download_url=download_url,
            model_parent_dir_path=yolo_config_utils.get_model_category_dir(category),
            model_name=model_name,
            gpu=gpu
        )

    @staticmethod
    def _is_reusable(yolo: Yolov8Detector | None, built_name: str | None,
                     model_name: str, gpu: bool) -> bool:
        return yolo is not None and built_name == model_name and yolo.gpu == gpu

    def _get_sim_uni_yolo(self) -> Yolov8Detector | None:
        if self.sim_uni_yolo is not None:
            return self.sim_uni_yolo
        if self.sim_uni_model_name is None:
            return None
        with self._build_lock:
            if self.sim_uni_yolo is not None:
                return self.sim_uni_yolo
            self.sim_uni_yolo = self._new_yolo(self.sim_uni_model_download_url, 'sim_uni',
                                               self.sim_uni_model_name, self.sim_uni_gpu)
            return self.sim_uni_yolo

    def _require_sim_uni_yolo(self) -> Yolov8Detector:
        yolo = self._get_sim_uni_yolo()
        if yolo is None:
            raise RuntimeError('模拟宇宙的识别模型还没有建,这个检测器也没配按需建用的模型名')
        return yolo

    def init_world_patrol_model(self, model_name: str, gpu: bool = False) -> None:
        """
        已有的模型名字和显卡开关都与要求的一致就复用;否则建一个新的,建成了才换上
        """
        with self._build_lock:
            if self._is_reusable(self.world_patrol_yolo, self.world_patrol_model_name, model_name, gpu):
                return
            yolo = self._new_yolo(self.world_patrol_model_download_url, 'world_patrol', model_name, gpu)
            self.world_patrol_model_name = model_name
            self.world_patrol_yolo = yolo

    def init_sim_uni_model(self, model_name: str, gpu: bool = False) -> None:
        """
        已有的模型名字和显卡开关都与要求的一致就复用;否则建一个新的,建成了才换上
        """
        with self._build_lock:
            if self._is_reusable(self.sim_uni_yolo, self.sim_uni_model_name, model_name, gpu):
                return
            yolo = self._new_yolo(self.sim_uni_model_download_url, 'sim_uni', model_name, gpu)
            self.sim_uni_model_name = model_name
            self.sim_uni_yolo = yolo

    def detect_should_attack_in_world(self, screen: MatLike, detect_time: float) -> DetectFrameResult:
        """大世界画面下使用 识别当前的可攻击状态(有被怪物锁定的标志、有可攻击的标志)。"""
        yolo = None
        if self.world_patrol_yolo is not None:
            yolo = self.world_patrol_yolo
        elif self.sim_uni_yolo is not None:
            yolo = self.sim_uni_yolo

        if yolo is not None:
            self.last_detect_result = yolo.run(screen, conf=0.85, run_time=detect_time,
                                               category_list=['界面提示被锁定', '界面提示可攻击'])
        else:
            self.last_detect_result = DetectFrameResult(raw_image=screen, run_time=detect_time, results=[])

        return self.last_detect_result

    def should_attack_in_world(self, screen: MatLike, detect_time: float) -> bool:
        """同步阻塞的方法;大世界画面下判断目前是否处于应该攻击的状态。"""
        frame_result = self.detect_should_attack_in_world(screen, detect_time)
        return len(frame_result.results) > 0

    def detect_should_attack_in_world_async(self, screen: MatLike, detect_time: float) -> tuple[bool, concurrent.futures.Future | None]:
        """
        异步识别大世界的可攻击状态(被怪物锁定的标志、可攻击的标志);上一次运算还没结束则放弃本次。
        返回 (是否提交成功, 提交后的回调)。
        """
        if self.last_async_future is not None and not self.last_async_future.done():
            return False, None
        self.last_async_future = _EXECUTOR.submit(self.detect_should_attack_in_world, screen, detect_time)
        return True, self.last_async_future

    def should_attack_in_world_last_result(self, detect_time: float, timeout_seconds: float = 0.5) -> bool:
        """取上一次的结果 判断目前是否处于应该攻击的状态;timeout_seconds: 多少秒之前的结果被认为是无效的。"""
        if self.last_detect_result is None:
            return False

        if self.last_detect_result.run_time + timeout_seconds < detect_time:
            return False

        return len(self.last_detect_result.results) > 0

    def get_attack_direction(self, screen: MatLike,
                             last_direction: str | None,
                             detect_time: float) -> tuple[bool, str]:
        """
        根据画面结果 判断下一次的攻击方向;last_direction 为上一次的攻击方向。
        多个候选方向时 优先选上一次反方向的 防止产生的位置越走越远。返回 (是否有警告, 攻击方向)。
        """
        direction_cnt: dict[str, int] = {'w': 0, 'a': 0, 's': 0, 'd': 0}

        frame_result = self.detect_should_attack_in_world(screen, detect_time)
        for result in frame_result.results:
            x, y = result.center
            if x < self.standard_resolution_w // 3:
                direction_cnt['a'] = direction_cnt['a'] + 1
            elif x > self.standard_resolution_w // 3 * 2:
                direction_cnt['d'] = direction_cnt['d'] + 1
            else:
                # 怪在后面追赶的时候 感叹号显示在最上面 跟怪在前面的情况一样，因此无法很好判断在前面还是在后面
                direction_cnt['w'] = direction_cnt['w'] + 1
                direction_cnt['s'] = direction_cnt['s'] + 1

        max_direction: str | None = None
        max_cnt: int = 0
        for direction, cnt in direction_cnt.items():
            if cnt > max_cnt:
                max_cnt = cnt
                max_direction = direction
        with_alert: bool = max_cnt > 0

        if last_direction is not None:
            if max_cnt == 0 or direction_cnt[OPPOSITE_DIRECTION[last_direction]] > 0:
                # 目前没有识别到警告 或者 有警告在上一次的反方向的 优先用反方向
                return with_alert, OPPOSITE_DIRECTION[last_direction]

        # 其他情况优先取警告最多的方向;无告警时向后攻击(来的方向,向后不易陷入卡死)
        target_direction = 's' if max_direction is None else max_direction
        return with_alert, target_direction

    def sim_uni_detect(self, screen: MatLike) -> DetectFrameResult:
        """
        模拟宇宙中找目标用的识别,不限定类别
        """
        return self._require_sim_uni_yolo().run(screen)

    def sim_uni_combat_detect(self, screen: MatLike, screenshot_time: float,
                              conf: float = 0.6) -> DetectFrameResult:
        """
        模拟宇宙中战斗楼层使用的识别
        :param screen: 画面
        :param screenshot_time: 截图时刻
        :param conf: 置信度阈值,原样传给模型;默认 0.6 与直接调模型一致
        :return:
        """
        return self._require_sim_uni_yolo().run(screen, conf=conf, run_time=screenshot_time,
                                                category_list=['普通怪', '界面提示被锁定', '界面提示可攻击',
                                                               '模拟宇宙下层入口', '模拟宇宙下层入口未激活'])

def __debug():
    from sr_od.context.sr_context import SrContext
    ctx = SrContext()
    ctx.init_for_world_patrol()

    import time

    from one_dragon.utils import debug_utils
    screen = debug_utils.get_debug_image('1')
    ctx.yolo_detector.detect_should_attack_in_world(screen, time.time())


if __name__ == '__main__':
    __debug()
