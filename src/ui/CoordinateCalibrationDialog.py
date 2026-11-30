import cv2
from PySide6.QtCore import Qt, QPoint, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout)


def compute_calibration_values(frame_width, frame_height, weapon_point, bag_first, bag_second):
    """把点选的像素坐标换算成任务配置里的相对比例。"""
    if frame_width <= 0 or frame_height <= 0:
        raise ValueError("frame size must be positive")
    wx, wy = weapon_point
    x1, y1 = bag_first
    x2, y2 = bag_second
    left, right = sorted((x1, x2))
    top, bottom = sorted((y1, y2))
    for value in (wx, wy, left, right, top, bottom):
        if not isinstance(value, int):
            raise ValueError("points must be integers")
    if not (0 <= wx < frame_width and 0 <= wy < frame_height):
        raise ValueError("weapon point out of frame")
    if not (0 <= left < right <= frame_width and 0 <= top < bottom <= frame_height):
        raise ValueError("bag area invalid")
    return {
        "武器栏X": round(wx / frame_width, 4),
        "武器栏Y": round(wy / frame_height, 4),
        "背包区域左": round(left / frame_width, 4),
        "背包区域上": round(top / frame_height, 4),
        "背包区域右": round(right / frame_width, 4),
        "背包区域下": round(bottom / frame_height, 4),
    }


class _ClickableImageLabel(QLabel):
    clicked = Signal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.scale = 1.0
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            position = event.position()
            self.clicked.emit(int(position.x() / self.scale), int(position.y() / self.scale))
        super().mousePressEvent(event)


class CoordinateCalibrationDialog(QDialog):
    """在游戏截图上点选武器栏中心和背包物品区，自动生成坐标比例。"""

    def __init__(self, frame, tr=None, parent=None):
        super().__init__(parent)
        self._tr = tr or (lambda text: text)
        self._frame_height, self._frame_width = frame.shape[:2]
        self._points = []
        self._values = {}

        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        self._image = QImage(rgb.data, self._frame_width, self._frame_height,
                             rgb.strides[0], QImage.Format.Format_RGB888).copy()

        self.setWindowTitle(self._tr("校准坐标"))
        layout = QVBoxLayout(self)
        self._instruction = QLabel()
        self._instruction.setWordWrap(True)
        self._instruction.setFont(QFont(self.font().family(), 11, QFont.Weight.Bold))
        layout.addWidget(self._instruction)

        self._image_label = _ClickableImageLabel()
        self._image_label.clicked.connect(self._on_image_clicked)
        screen = QApplication.primaryScreen().availableGeometry()
        max_width = max(480, min(1100, screen.width() - 80))
        max_height = max(360, min(650, screen.height() - 220))
        self._scale = min(max_width / self._frame_width, max_height / self._frame_height, 1.0)
        self._image_label.scale = self._scale
        layout.addWidget(self._image_label, 1)

        self._result = QLabel()
        self._result.setWordWrap(True)
        layout.addWidget(self._result)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self._reset_button = QPushButton(self._tr("重来"))
        self._reset_button.clicked.connect(self._reset)
        self._cancel_button = QPushButton(self._tr("取消"))
        self._cancel_button.clicked.connect(self.reject)
        self._save_button = QPushButton(self._tr("保存"))
        self._save_button.setDefault(True)
        self._save_button.clicked.connect(self._save)
        buttons.addWidget(self._reset_button)
        buttons.addWidget(self._cancel_button)
        buttons.addWidget(self._save_button)
        layout.addLayout(buttons)

        self.resize(int(self._frame_width * self._scale) + 40,
                    int(self._frame_height * self._scale) + 150)
        self._update()

    def result_values(self):
        return dict(self._values)

    def _on_image_clicked(self, x, y):
        if len(self._points) >= 3:
            return
        if 0 <= x < self._frame_width and 0 <= y < self._frame_height:
            self._points.append((x, y))
            self._update()

    def _reset(self):
        self._points.clear()
        self._values = {}
        self._update()

    def _instruction_text(self):
        step = len(self._points)
        if step == 0:
            return self._tr("第 1 步：点击武器栏中心（装备栏左侧竖格里的武器）")
        if step == 1:
            return self._tr("第 2 步：点击背包物品区左上角（第一格左上角）")
        if step == 2:
            return self._tr("第 3 步：点击背包物品区右下角（最后一格右下角）")
        return self._tr("确认下方坐标无误后点“保存”")

    def _update(self):
        self._instruction.setText(self._instruction_text())
        image = self._image.copy()
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for index, (x, y) in enumerate(self._points):
            painter.setPen(QPen(QColor(0, 255, 0), 4))
            painter.drawEllipse(QPoint(x, y), 14, 14)
            painter.drawLine(x - 24, y, x + 24, y)
            painter.drawLine(x, y - 24, x, y + 24)
            painter.setPen(QPen(QColor(255, 255, 0), 4))
            painter.drawText(x + 18, y - 18, str(index + 1))
        painter.end()
        scaled = QPixmap.fromImage(image).scaled(
            int(self._frame_width * self._scale), int(self._frame_height * self._scale),
            Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self._image_label.setPixmap(scaled)
        self._image_label.setFixedSize(scaled.size())
        self._save_button.setEnabled(len(self._points) == 3)
        self._result.setText(self._result_text())

    def _result_text(self):
        if len(self._points) < 3:
            return ""
        try:
            values = compute_calibration_values(self._frame_width, self._frame_height,
                                                self._points[0], self._points[1], self._points[2])
        except ValueError:
            return self._tr("坐标无效，请重新点选")
        return self._tr("武器栏: ({wx:.3f}, {wy:.3f})    背包区域: ({left:.3f}, {top:.3f}) - ({right:.3f}, {bottom:.3f})").format(
            wx=values["武器栏X"], wy=values["武器栏Y"], left=values["背包区域左"],
            top=values["背包区域上"], right=values["背包区域右"], bottom=values["背包区域下"])

    def _save(self):
        try:
            self._values = compute_calibration_values(self._frame_width, self._frame_height,
                                                      self._points[0], self._points[1], self._points[2])
        except (ValueError, IndexError):
            self._result.setText(self._tr("坐标无效，请重新点选"))
            return
        self.accept()
