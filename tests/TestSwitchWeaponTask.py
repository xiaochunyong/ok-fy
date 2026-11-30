import unittest

from ok.test.TaskTestCase import TaskTestCase
from src.config import config
from src.tasks.SwitchWeaponTask import SwitchWeaponTask


class TestSwitchWeaponTask(TaskTestCase):
    task_class = SwitchWeaponTask
    config = config

    def setUp(self):
        """备份任务配置，避免测试改动写入用户配置文件。"""
        self._config_backup = dict(self.task.config)

    def tearDown(self):
        """恢复测试前的配置，先恢复右/下边界，避免恢复左边界时被交叉校验拒绝。"""
        backup = dict(self._config_backup)
        for key in ("背包区域右", "背包区域下"):
            if key in backup:
                self.task.config[key] = backup.pop(key)
        for key, value in backup.items():
            self.task.config[key] = value
        super().tearDown()

    def test_calibration_computes_relative_values(self):
        """校准点选后应换算成任务配置用的相对比例。"""
        from src.ui.CoordinateCalibrationDialog import compute_calibration_values

        values = compute_calibration_values(2560, 1458, (2012, 205), (1962, 486), (2555, 853))
        self.assertAlmostEqual(0.7859, values["武器栏X"], places=4)
        self.assertAlmostEqual(0.1406, values["武器栏Y"], places=4)
        self.assertAlmostEqual(0.7664, values["背包区域左"], places=4)
        self.assertAlmostEqual(0.3333, values["背包区域上"], places=4)
        self.assertAlmostEqual(0.9980, values["背包区域右"], places=4)
        self.assertAlmostEqual(0.5850, values["背包区域下"], places=4)

        with self.assertRaises(ValueError):
            compute_calibration_values(2560, 1458, (3000, 205), (1962, 486), (2555, 853))

    def test_hotkey_matches_named_and_character_keys(self):
        """热键配置要同时支持 f12 这类功能键和单字符键。"""
        from pynput import keyboard

        self.task.config["热键"] = "f12"
        self.assertTrue(self.task._hotkey_matches(keyboard.Key.f12))
        self.assertFalse(self.task._hotkey_matches(keyboard.Key.f11))

        self.task.config["热键"] = "v"
        self.assertTrue(self.task._hotkey_matches(keyboard.KeyCode.from_char("v")))
        self.assertFalse(self.task._hotkey_matches(keyboard.KeyCode.from_char("b")))

    def test_listener_is_not_started_without_app(self):
        """测试环境 app 为 None，不应启动真实键盘监听。"""
        self.assertIsNone(self.task._app)
        self.assertIsNone(self.task._hotkey_listener)

    def test_validate_config_rejects_bad_values(self):
        """配置校验要拦住空热键、非法背包键和越界区域。"""
        self.assertIsNotNone(self.task.validate_config("热键", ""))
        self.assertIsNotNone(self.task.validate_config("背包按键", "not_a_key"))
        self.assertIsNotNone(self.task.validate_config("背包区域左", -0.1))
        self.assertIsNotNone(self.task.validate_config("操作等待", 0))
        self.assertIsNotNone(self.task.validate_config("武器模板", []))

        self.task.config["背包区域左"] = 0.9
        self.task.config["背包区域右"] = 0.5
        self.assertIsNotNone(self.task.validate_config("背包区域右", 0.5))

    def test_slot_empty_detection_on_real_backpack_screenshot(self):
        """用真实背包截图验证空格/有物品格的判断。"""
        self.set_image("ok_templates/4.png")
        empty_box = self.task.box_of_screen(2215 / 2560, 649 / 1458,
                                            width=44 / 2560, height=44 / 1458)
        occupied_box = self.task.box_of_screen(1975 / 2560, 478 / 1458,
                                               width=44 / 2560, height=44 / 1458)
        empty_crop = self.task._crop_box(empty_box)
        occupied_crop = self.task._crop_box(occupied_box)
        self.assertIsNotNone(empty_crop)
        self.assertIsNotNone(occupied_crop)
        self.assertTrue(self.task._box_is_empty(empty_crop))
        self.assertFalse(self.task._box_is_empty(occupied_crop))

    def test_missing_weapon_template_returns_none(self):
        """模板不存在时应返回 None 并给出提示，而不是抛异常。"""
        self.set_image("ok_templates/4.png")
        self.task.config["武器模板"] = ["definitely_missing_weapon_template"]
        self.assertIsNone(self.task._find_weapon_in_backpack())

    def test_backpack_title_detected_on_screenshot(self):
        """真实背包截图上应能通过标题判断背包已打开。"""
        self.set_image("ok_templates/4.png")
        self.assertTrue(self.task._backpack_is_open())

    def test_restore_swapped_weapon_clicks_only_when_slot_is_empty(self):
        """原背包格变空时点击放回武器，未变或仍有物品时不点击。"""
        import numpy as np
        from ok import Box

        clicks = []
        original_crop = self.task._crop_box
        original_click = self.task.click_box
        self.addCleanup(setattr, self.task, "_crop_box", original_crop)
        self.addCleanup(setattr, self.task, "click_box", original_click)
        self.task.click_box = lambda box, after_sleep=0: clicks.append(box)

        before = np.full((40, 40, 3), 120, dtype=np.uint8)
        box = Box(0, 0, 40, 40, name="bag_slot")

        self.task._crop_box = lambda _box: before.copy()
        self.assertFalse(self.task._restore_swapped_weapon(box, before))
        self.assertEqual([], clicks)

        self.task._crop_box = lambda _box: np.full((40, 40, 3), 30, dtype=np.uint8)
        self.assertTrue(self.task._restore_swapped_weapon(box, before))
        self.assertEqual([box], clicks)

        occupied = before.copy()
        occupied[10:30, 10:30] = (0, 0, 255)
        clicks.clear()
        self.task._crop_box = lambda _box: occupied.copy()
        self.assertTrue(self.task._restore_swapped_weapon(box, before))
        self.assertEqual([], clicks)

    def test_mouse_position_capture_and_restore(self):
        """切换前记录鼠标坐标，结束后应恢复到同一位置。"""
        class FakeMouse:
            def __init__(self):
                self.position = (123, 456)

        fake = FakeMouse()
        original = self.task._mouse_controller
        self.addCleanup(setattr, self.task, "_mouse_controller", original)
        self.task._mouse_controller = lambda: fake

        position = self.task._capture_mouse_position()
        fake.position = (0, 0)
        self.task._restore_mouse_position(position)
        self.assertEqual((123, 456), fake.position)

    def test_switch_weapon_restores_mouse_position(self):
        """完整入口无论成功失败都要恢复鼠标位置。"""
        restored = []
        originals = {
            "_capture_mouse_position": self.task._capture_mouse_position,
            "_restore_mouse_position": self.task._restore_mouse_position,
            "_do_switch": self.task._do_switch,
        }
        for name, original in originals.items():
            self.addCleanup(setattr, self.task, name, original)
        self.task._capture_mouse_position = lambda: (10, 20)
        self.task._restore_mouse_position = lambda position: restored.append(position)
        self.task._do_switch = lambda: False

        self.assertFalse(self.task.switch_weapon())
        self.assertEqual([(10, 20)], restored)

    def test_do_switch_orchestration(self):
        """完整流程：点击拿起武器、点击武器栏，再把旧武器放回原格。"""
        import numpy as np
        from ok import Box

        self.set_image("ok_templates/4.png")
        calls = []
        originals = {
            "sleep": self.task.sleep,
            "_backpack_is_open": self.task._backpack_is_open,
            "_find_weapon_in_backpack": self.task._find_weapon_in_backpack,
            "_pick_and_place_weapon": self.task._pick_and_place_weapon,
            "_crop_box": self.task._crop_box,
            "click_box": self.task.click_box,
            "_close_backpack": self.task._close_backpack,
        }
        for name, original in originals.items():
            self.addCleanup(setattr, self.task, name, original)

        self.task.sleep = lambda _timeout: True
        self.task._backpack_is_open = lambda: True
        self.task._find_weapon_in_backpack = lambda: Box(100, 100, 40, 40, name="weapon")

        def fake_pick(_box, _before):
            calls.append("pick_place")
            return True

        self.task._pick_and_place_weapon = fake_pick
        self.task.click_box = lambda _box, after_sleep=0: calls.append("click")
        self.task._close_backpack = lambda: calls.append("close")
        # 依次返回：原背包格、武器栏点击前、原背包格点击后、武器栏点击后
        images = [np.full((40, 40, 3), 120, dtype=np.uint8),
                  np.full((100, 100, 3), 50, dtype=np.uint8),
                  np.full((40, 40, 3), 30, dtype=np.uint8),
                  np.full((100, 100, 3), 200, dtype=np.uint8)]
        self.task._crop_box = lambda _box: images.pop(0).copy()

        self.assertTrue(self.task._do_switch())
        self.assertEqual(["pick_place", "click"], calls)

    def test_pick_and_place_clicks_item_then_slot(self):
        """点击背包武器拿起，移动到武器栏后再点击放下，不做拖拽。"""
        import numpy as np
        from ok import Box

        self.set_image("ok_templates/4.png")
        calls = []
        original_sleep = self.task.sleep
        original_click = self.task.click
        original_move = self.task.move
        original_crop = self.task._crop_box
        self.addCleanup(setattr, self.task, "sleep", original_sleep)
        self.addCleanup(setattr, self.task, "click", original_click)
        self.addCleanup(setattr, self.task, "move", original_move)
        self.addCleanup(setattr, self.task, "_crop_box", original_crop)
        self.task.sleep = lambda _timeout: True
        self.task.click = lambda x, y, after_sleep=0: calls.append(("click", x, y))
        self.task.move = lambda x, y: calls.append(("move", x, y))
        self.task._crop_box = lambda _box: np.full((40, 40, 3), 30, dtype=np.uint8)

        before = np.full((40, 40, 3), 120, dtype=np.uint8)
        self.assertTrue(self.task._pick_and_place_weapon(Box(100, 200, 40, 40, name="weapon"), before))

        self.assertEqual([("click", 120, 220),
                          ("move", int(2560 * 0.786), int(1458 * 0.141)),
                          ("click", int(2560 * 0.786), int(1458 * 0.141))], calls)

    def test_pick_and_place_aborts_when_item_not_picked(self):
        """点击后背包格没变化说明没拿起来，不能再去点武器栏。"""
        import numpy as np
        from ok import Box

        self.set_image("ok_templates/4.png")
        calls = []
        originals = {
            "sleep": self.task.sleep,
            "click": self.task.click,
            "move": self.task.move,
            "_crop_box": self.task._crop_box,
        }
        for name, original in originals.items():
            self.addCleanup(setattr, self.task, name, original)
        self.task.sleep = lambda _timeout: True
        self.task.click = lambda x, y, after_sleep=0: calls.append(("click", x, y))
        self.task.move = lambda x, y: calls.append(("move", x, y))
        before = np.full((40, 40, 3), 120, dtype=np.uint8)
        self.task._crop_box = lambda _box: before.copy()

        self.assertFalse(self.task._pick_and_place_weapon(Box(100, 200, 40, 40, name="weapon"), before))
        self.assertEqual([("click", 120, 220),
                          ("move", int(2560 * 0.786), int(1458 * 0.141))], calls)


if __name__ == "__main__":
    unittest.main()
