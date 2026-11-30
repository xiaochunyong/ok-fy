import re
import threading

import cv2

from ok import BaseTask, Icon
from ok.core.notifications import alert_error


class SwitchWeaponTask(BaseTask):
    """按热键切换风云游戏的武器。

    执行流程：按 B 打开背包 → 在背包里找到目标武器图标 → 点击拿起武器 →
    移动到武器栏并点击放下 → 把换下来的武器放回原来的背包格 → 按 B 关闭背包。

    热键使用 pynput 全局监听，触发后通过 executor.submit 投递到任务线程执行，
    因此不需要先手动点击“开始/暂停”；手动点击任务也会立即切换一次。
    """

    # 背包窗口标题，用正则兼容“个人背包”“背包”等写法
    BACKPACK_TITLE = re.compile("背包")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "切换武器"
        self.description = "按热键打开背包，点击武器拿起后放到武器栏，并把换下来的武器放回原背包格。"
        self.icon = Icon.SYNC
        self.default_config.update({
            "热键": "f12",
            "背包按键": "b",
            "武器模板": [
                "weapon_knife",
                "weapon_sword"
            ],
            "武器栏X": 0.786,
            "武器栏Y": 0.141,
            "背包区域左": 0.765,
            "背包区域上": 0.330,
            "背包区域右": 0.998,
            "背包区域下": 0.585,
            "操作等待": 0.80,
            "识别超时": 3.0,
            "切换后关闭背包": True,
        })
        self.config_description.update({
            "热键": "触发切换的全局热键，例如 f12、f8、v；该按键不会从游戏中屏蔽，请选一个游戏内没绑定的键。",
            "背包按键": "打开/关闭背包的按键，默认 b。",
            "武器模板": "背包中目标武器图标的模板名称列表，按顺序查找第一个找到的武器；填两个模板即可来回切换武器。",
            "武器栏X": "武器栏中心的相对 X 坐标（0-1），默认按 2560x1458 截图估算为 0.786。",
            "武器栏Y": "武器栏中心的相对 Y 坐标（0-1），默认按 2560x1458 截图估算为 0.141。",
            "背包区域左": "在背包中搜索武器图标的区域左边界（0-1）。",
            "背包区域上": "在背包中搜索武器图标的区域上边界（0-1）。",
            "背包区域右": "在背包中搜索武器图标的区域右边界（0-1）。",
            "背包区域下": "在背包中搜索武器图标的区域下边界（0-1）。",
            "操作等待": "点击背包格、点击武器栏后等待服务器和界面刷新的秒数。",
            "识别超时": "打开背包后等待背包界面出现的最长秒数。",
            "切换后关闭背包": "本次由脚本打开的背包，在切换完成后自动按 B 关闭。",
            "校准坐标": "先按 B 打开背包，再点此按钮，在截图里依次点武器栏中心、背包物品区左上角、右下角，自动写入当前分辨率的坐标比例。",
        })
        self.config_type.update({
            "校准坐标": {
                "type": "button",
                "text": "校准坐标（武器栏/背包）",
                "callback": self.calibrate_coordinates,
            },
        })
        # 热键监听和任务状态（on_create 中初始化）
        self._hotkey_listener = None
        self._hotkey_down = False
        self._pending_lock = None
        self._switch_lock = None
        self._switch_pending = False

    def on_create(self):
        """任务创建后加载配置并启动全局热键监听。"""
        self._pending_lock = threading.Lock()
        self._switch_lock = threading.Lock()
        self._switch_pending = False
        # 测试环境会传入 app=None，此时不启动真实键盘监听
        if self._app is not None:
            self._start_hotkey_listener()

    def on_destroy(self):
        """任务销毁时停止热键监听，避免线程泄漏。"""
        self._stop_hotkey_listener()

    def calibrate_coordinates(self):
        """在截图里点选武器栏和背包区域，自动换算并保存坐标比例。"""
        frame = self._capture_frame_for_calibration()
        if frame is None:
            alert_error(self.tr("没有可用的游戏画面，请先连接游戏窗口"))
            return
        from src.ui.CoordinateCalibrationDialog import CoordinateCalibrationDialog
        dialog = CoordinateCalibrationDialog(frame, tr=self.tr)
        if not dialog.exec():
            return
        values = dialog.result_values()
        for key, value in values.items():
            # 批量写入，避免逐项校验时背包左右/上下边界暂时矛盾
            dict.__setitem__(self.config, key, value)
        self.config.save_file()
        self.info_set("坐标", values)
        self.log_info(f"切换武器：坐标已更新 {values}")
        self._refresh_task_config_form()

    def _refresh_task_config_form(self):
        """校准后刷新当前打开的任务配置界面，让新坐标立即显示。"""
        try:
            from PySide6.QtWidgets import QApplication
            from ok.ui.qt.tasks.config_form import ConfigForm
            for widget in QApplication.allWidgets():
                if isinstance(widget, ConfigForm) and getattr(widget, "task", None) is self:
                    widget.update_config()
        except Exception as error:
            self.log_debug(f"切换武器：刷新配置界面失败：{error}")

    def _capture_frame_for_calibration(self):
        """直接通过截图后端取一帧，这样应用窗口在前台时也能校准。"""
        from ok import og
        device_manager = getattr(og, "device_manager", None)
        capture = getattr(device_manager, "capture_method", None)
        if capture is None:
            return None
        try:
            return capture.get_frame(busy_wait=2)
        except Exception as error:
            self.log_warning(f"切换武器：校准截图失败：{error}")
            return None

    def run(self):
        """手动点击任务时直接切换一次。"""
        self.switch_weapon()

    # ------------------------------------------------------------------
    # 热键监听
    # ------------------------------------------------------------------
    def _start_hotkey_listener(self):
        """启动 pynput 全局键盘监听，按下配置的热键时投递切换任务。"""
        if self._hotkey_listener is not None:
            return
        try:
            from pynput import keyboard
        except Exception as error:
            self.log_warning(f"切换武器：无法导入 pynput，热键不可用：{error}")
            return
        try:
            listener = keyboard.Listener(on_press=self._on_hotkey_press,
                                         on_release=self._on_hotkey_release)
            listener.daemon = True
            listener.start()
            self._hotkey_listener = listener
            self.log_info(f"切换武器：热键 {self._hotkey_name()} 监听已启动")
        except Exception as error:
            self.log_warning(f"切换武器：启动热键监听失败：{error}")

    def _stop_hotkey_listener(self):
        """停止并释放键盘监听线程。"""
        listener = self._hotkey_listener
        self._hotkey_listener = None
        if listener is not None:
            try:
                listener.stop()
            except Exception:
                pass

    def _hotkey_name(self):
        """返回配置中的热键名称，统一转成小写。"""
        return str(self.config.get("热键", "f12")).strip().lower()

    def _hotkey_matches(self, key):
        """判断 pynput 回调里的按键是否就是配置的热键。"""
        name = self._hotkey_name()
        if not name:
            return False
        if len(name) == 1:
            char = getattr(key, "char", None)
            return bool(char) and char.lower() == name
        return getattr(key, "name", None) == name

    def _on_hotkey_press(self, key):
        """热键按下：去重后把切换请求提交到任务线程。"""
        if not self._hotkey_matches(key) or self._hotkey_down:
            return
        self._hotkey_down = True
        self._request_switch()

    def _on_hotkey_release(self, key):
        """热键松开后允许下一次触发。"""
        if self._hotkey_matches(key):
            self._hotkey_down = False

    def _request_switch(self):
        """把切换动作投递成 executor 任务，避免在键盘回调线程里直接操作游戏。"""
        with self._pending_lock:
            if self._switch_pending:
                return
            self._switch_pending = True
        try:
            job = self.executor.submit(self._hotkey_switch, name="switch_weapon",
                                       owner="switch_weapon_hotkey")
        except Exception as error:
            with self._pending_lock:
                self._switch_pending = False
            self.logger.warning(f"切换武器：热键触发失败：{error}")
            return
        # 应用正在退出时 submit 会直接取消任务，这里复位去重标记
        if job.future.cancelled():
            with self._pending_lock:
                self._switch_pending = False

    def _hotkey_switch(self):
        """热键对应的 executor 任务，执行一次完整的切换流程。"""
        try:
            self.switch_weapon()
        finally:
            with self._pending_lock:
                self._switch_pending = False

    # ------------------------------------------------------------------
    # 切换流程
    # ------------------------------------------------------------------
    def switch_weapon(self):
        """执行一次完整的武器切换，返回是否成功。"""
        if not self._switch_lock.acquire(blocking=False):
            self.log_info("切换武器：上一次切换还没有结束，忽略本次请求")
            return False
        mouse_position = self._capture_mouse_position()
        try:
            return self._do_switch()
        except Exception as error:
            self.log_error("切换武器失败", error)
            return False
        finally:
            # 无论成功失败，都把鼠标移回切换前的位置
            self._restore_mouse_position(mouse_position)
            self._switch_lock.release()

    @staticmethod
    def _mouse_controller():
        """创建 pynput 鼠标控制器。"""
        from pynput import mouse
        return mouse.Controller()

    def _capture_mouse_position(self):
        """记录切换前的鼠标屏幕坐标。"""
        try:
            return self._mouse_controller().position
        except Exception as error:
            self.log_debug(f"切换武器：读取鼠标位置失败：{error}")
            return None

    def _restore_mouse_position(self, position):
        """把鼠标移回切换前的位置。"""
        if position is None:
            return
        try:
            self._mouse_controller().position = position
        except Exception as error:
            self.log_debug(f"切换武器：恢复鼠标位置失败：{error}")

    def _do_switch(self):
        """真正的切换步骤：开背包、找武器、点击拿起放下、放回、关背包。"""
        if not self._game_in_front():
            return False
        if not self.executor.can_capture():
            self.log_warning("切换武器：游戏画面不可用，请先连接游戏窗口")
            return False
        backpack_opened = self._backpack_is_open()
        if not backpack_opened:
            self.send_key(self._backpack_key(), after_sleep=self._open_wait())
            if not self._wait_backpack_open():
                self.log_warning("切换武器：按背包键后没有识别到背包界面，请检查背包按键和识别超时")
                return False
            self.log_info("切换武器：背包已打开")
        else:
            self.log_info("切换武器：背包已经打开，直接开始切换")
        # 等待背包物品图标渲染稳定后再做模板匹配
        self.sleep(0.3)
        weapon_box = self._find_weapon_in_backpack()
        if weapon_box is None:
            if not backpack_opened and self.config["切换后关闭背包"]:
                self._close_backpack()
            return False
        # 点击前截取原背包格和武器栏，用于判断点击是否生效
        before = self._crop_box(weapon_box)
        slot_before = self._crop_box(self._weapon_slot_box())
        self.log_info(f"切换武器：在背包中定位到武器 {weapon_box.name}")
        if not self._pick_and_place_weapon(weapon_box, before):
            # 没拿起来就不要点武器栏，否则会把已装备的武器点下来
            if not backpack_opened and self.config["切换后关闭背包"]:
                self._close_backpack()
            self.info_set("状态", "切换失败")
            return False
        # 先处理换下来的武器，鼠标上不再拿东西后再截图确认武器栏
        self._restore_swapped_weapon(weapon_box, before)
        slot_changed = self._slot_changed(slot_before)
        if not backpack_opened and self.config["切换后关闭背包"]:
            self._close_backpack()
        if not slot_changed:
            self.info_set("状态", "切换失败")
            self.log_warning("切换武器：没有确认武器已经放入武器栏，请查看日志和截图")
            return False
        self.info_set("状态", "切换完成")
        self.log_info("切换武器完成")
        return True

    def _game_in_front(self):
        """确认游戏窗口可接收前台输入，否则直接提示用户。"""
        interaction = getattr(self.executor, "interaction", None)
        if interaction is not None and hasattr(interaction, "should_capture"):
            if not interaction.should_capture():
                self.log_warning("切换武器：游戏窗口不在前台，请先切换到游戏窗口再按热键")
                return False
        return True

    def _backpack_is_open(self):
        """通过背包标题判断背包当前是否已经打开。"""
        boxes = self.ocr(box=self._backpack_title_box(), match=self.BACKPACK_TITLE)
        return len(boxes) > 0

    def _wait_backpack_open(self):
        """等待背包标题出现，最多等待“识别超时”秒。"""
        boxes = self.wait_ocr(box=self._backpack_title_box(), match=self.BACKPACK_TITLE,
                              time_out=self.config["识别超时"], raise_if_not_found=False)
        return bool(boxes)

    def _backpack_title_box(self):
        """背包标题所在的相对区域，用于 OCR 判断背包是否打开。"""
        return self.box_of_screen(0.68, 0.0, 1.0, 0.15, name="backpack_title")

    def _weapon_templates(self):
        """把配置里的武器模板统一成非空字符串列表。"""
        value = self.config["武器模板"]
        if isinstance(value, str):
            value = [value]
        return [str(item).strip() for item in value if str(item).strip()]

    def _find_weapon_in_backpack(self):
        """按配置顺序在背包物品区域里做模板匹配，返回第一个命中的武器 Box。"""
        templates = self._weapon_templates()
        if not templates:
            self.log_warning("切换武器：没有配置武器模板名称")
            return None
        region = self._backpack_items_box()
        missing = []
        for template in templates:
            try:
                box = self.find_one(template, box=region)
            except ValueError:
                # 模板还没标记时跳过，继续尝试后面的模板
                missing.append(template)
                continue
            if box is not None:
                self.log_info(f"切换武器：使用模板 {template} 找到武器")
                return box
        if missing:
            self.log_warning(f"切换武器：模板不存在：{', '.join(missing)}，"
                             f"请先在“模板”页标记背包里的武器图标")
        self.log_warning(f"切换武器：背包区域里没有找到武器模板 {templates}")
        return None

    def _backpack_items_box(self):
        """配置的背包物品搜索区域，默认覆盖截图中的 8 列物品格。"""
        return self.box_of_screen(self.config["背包区域左"], self.config["背包区域上"],
                                  self.config["背包区域右"], self.config["背包区域下"],
                                  name="backpack_items")

    def _weapon_slot_point(self):
        """武器栏中心的像素坐标。"""
        x = int(self.width * self.config["武器栏X"])
        y = int(self.height * self.config["武器栏Y"])
        return x, y

    def _pick_and_place_weapon(self, weapon_box, before):
        """点击拿起背包里的武器，移动到武器栏后再点击放下。"""
        from_x = weapon_box.x + weapon_box.width // 2
        from_y = weapon_box.y + weapon_box.height // 2
        # 第一下点击拿起武器，物品会跟着鼠标走
        self.click(from_x, from_y)
        self.sleep(0.3)
        to_x, to_y = self._weapon_slot_point()
        self.move(to_x, to_y)
        self.sleep(0.15)
        # 武器跟着鼠标移走后，原背包格应该变空；没变说明没拿起来
        picked = self._crop_box(weapon_box)
        if (before is None or picked is None or before.shape != picked.shape
                or self._images_similar(before, picked)):
            self.log_warning("切换武器：点击后武器没有被拿起，可能没有点中")
            return False
        # 第二下点击武器栏，把武器放上去
        self.click(to_x, to_y, after_sleep=self._action_wait())
        self.log_info("切换武器：已点击武器栏放置武器")
        return True

    def _weapon_slot_box(self):
        """武器栏中心附近的一块截图区域，用来判断武器栏是否发生变化。

        只取装备格中间部分，避开格子边框和选中高亮。
        """
        x = float(self.config["武器栏X"])
        y = float(self.config["武器栏Y"])
        return self.box_of_screen(x - 0.015, y - 0.07, width=0.03, height=0.14, name="weapon_slot")

    def _slot_changed(self, slot_before):
        """比较点击前后武器栏截图，判断新武器是否已经装备上。"""
        slot_after = self._crop_box(self._weapon_slot_box())
        if slot_before is None or slot_after is None or slot_before.shape != slot_after.shape:
            return True
        return not self._images_similar(slot_before, slot_after)

    def _restore_swapped_weapon(self, source_box, before):
        """把换下来的武器放回原来的背包格。

        装备后原背包格通常会变空，此时点击原格：如果旧武器在鼠标上就放下，
        如果装备失败、新武器还在鼠标上则相当于回滚。返回原格是否发生变化。
        """
        after = self._crop_box(source_box)
        if before is None or after is None or before.shape != after.shape:
            return False
        source_changed = not self._images_similar(before, after)
        if not source_changed:
            self.log_warning("切换武器：点击后原背包格没有变化，可能没有装备成功")
            return False
        if self._box_is_empty(after):
            self.click_box(source_box, after_sleep=self._action_wait())
            self.log_info("切换武器：已把拿在鼠标上的武器放回原来的背包格")
        else:
            self.log_info("切换武器：换下来的武器已自动回到原来的背包格")
        return True

    def _close_backpack(self):
        """按背包键关闭背包。"""
        self.send_key(self._backpack_key(), after_sleep=0.4)

    # ------------------------------------------------------------------
    # 图像与配置小工具
    # ------------------------------------------------------------------
    def _crop_box(self, box):
        """按 Box 从当前游戏画面截取图像，失败时返回 None。"""
        frame = self.frame
        if frame is None:
            return None
        height, width = frame.shape[:2]
        x1 = max(0, box.x)
        y1 = max(0, box.y)
        x2 = min(width, box.x + box.width)
        y2 = min(height, box.y + box.height)
        if x2 <= x1 or y2 <= y1:
            return None
        return frame[y1:y2, x1:x2].copy()

    @staticmethod
    def _images_similar(first, second):
        """判断两张同尺寸截图是否几乎一样。"""
        gray_first = cv2.cvtColor(first, cv2.COLOR_BGR2GRAY)
        gray_second = cv2.cvtColor(second, cv2.COLOR_BGR2GRAY)
        return float(cv2.absdiff(gray_first, gray_second).mean()) < 6

    @staticmethod
    def _box_is_empty(crop):
        """通过亮度和鲜艳像素比例判断一个物品格是否为空。"""
        if crop is None or crop.size == 0:
            return False
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        mean = float(crop.mean())
        bright_ratio = float((hsv[:, :, 2] > 90).mean())
        return mean < 45 and bright_ratio < 0.15

    def _backpack_key(self):
        """读取并校验背包按键。"""
        return self.validate_key(str(self.config["背包按键"]).strip())

    def _open_wait(self):
        """按下背包键后等待界面出现的秒数。"""
        return max(0.2, float(self.config["操作等待"]))

    def _action_wait(self):
        """松开鼠标或点击后等待服务器刷新的秒数。"""
        return max(0.2, float(self.config["操作等待"]))

    def validate_config(self, key, value):
        """校验热键、背包键和背包搜索区域，避免运行时才报错。"""
        if key == "热键":
            if not str(value).strip():
                return "热键不能为空"
        elif key == "背包按键":
            try:
                self.validate_key(str(value).strip())
            except Exception:
                return "背包按键不是有效的按键"
        elif key == "武器模板":
            if not isinstance(value, list) or not value:
                return "武器模板至少需要一个模板名称"
            if any(not str(item).strip() for item in value):
                return "武器模板名称不能为空"
        elif key in ("武器栏X", "武器栏Y", "背包区域左", "背包区域上", "背包区域右", "背包区域下"):
            try:
                number = float(value)
            except (TypeError, ValueError):
                return "相对坐标必须是 0 到 1 之间的数字"
            if not 0 <= number <= 1:
                return "相对坐标必须在 0 到 1 之间"
        elif key in ("操作等待", "识别超时"):
            try:
                number = float(value)
            except (TypeError, ValueError):
                return "时间必须是数字"
            if number <= 0:
                return "时间必须大于 0"
        # 配置初始化时 self.config 还没有赋值，跳过跨字段检查
        if self.config is None:
            return
        left = float(value) if key == "背包区域左" else float(self.config["背包区域左"])
        top = float(value) if key == "背包区域上" else float(self.config["背包区域上"])
        right = float(value) if key == "背包区域右" else float(self.config["背包区域右"])
        bottom = float(value) if key == "背包区域下" else float(self.config["背包区域下"])
        if key in ("背包区域左", "背包区域右") and left >= right:
            return "背包区域左边界必须小于右边界"
        if key in ("背包区域上", "背包区域下") and top >= bottom:
            return "背包区域上边界必须小于下边界"
