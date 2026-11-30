from PySide6.QtCore import QObject, QTimer

from ok import Logger, og
from ok.core.events import communicate

logger = Logger.get_logger(__name__)


class Globals(QObject):

    def __init__(self, exit_event):
        super().__init__()
        self.exit_event = exit_event
        # 记录已经尝试过刷新截图方式的游戏窗口，避免同一个窗口反复刷新
        self._capture_refresh_hwnd = None
        # 游戏窗口可能在应用启动后才出现，出现时主动重新选择截图方式
        communicate.adb_devices.connect(self._on_devices_changed)

    def _on_devices_changed(self, *_args):
        """设备列表变化时延后检查，避免在后台线程里操作设备。"""
        QTimer.singleShot(600, self._prefer_wgc_capture)

    def _prefer_wgc_capture(self):
        """当前用 BitBlt 且游戏窗口已出现时，刷新一次以优先选择 WGC。

        风云这类老游戏在高 DPI 缩放下由 BitBlt/PrintWindow 抓到的只是
        缩放前的左上角画面，周围会补黑；WGC 抓的是合成后的完整窗口。
        """
        device_manager = getattr(og, 'device_manager', None)
        if device_manager is None or self.exit_event.is_set():
            return
        hwnd_window = getattr(device_manager, 'hwnd_window', None)
        if hwnd_window is None or not getattr(hwnd_window, 'exists', False) or not hwnd_window.hwnd:
            return
        from ok.device.capture_methods.bitblt import BitBltCaptureMethod
        capture_method = getattr(device_manager, 'capture_method', None)
        if capture_method is not None and not isinstance(capture_method, BitBltCaptureMethod):
            return
        if self._capture_refresh_hwnd == hwnd_window.hwnd:
            return
        from ok.util.window import windows_graphics_available
        if not windows_graphics_available():
            return
        self._capture_refresh_hwnd = hwnd_window.hwnd
        logger.info('game window is available but capture is BitBlt, refresh to prefer WGC')
        device_manager.refresh()
