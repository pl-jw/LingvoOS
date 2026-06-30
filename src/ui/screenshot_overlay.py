"""
Полноэкранный оверлей для выделения области экрана (как Windows Snipping Tool).

ОБУЧЕНИЕ:
- QPainter.CompositionMode_Clear "вырезает" прозрачную дырку в затемнении —
  классический эффект «снаружи темно, внутри видно».
- virtualGeometry() + объединение всех screens() покрывает все мониторы сразу.
- Скрываем оверлей ДО скриншота (QTimer.singleShot), иначе сам оверлей
  попадёт в кадр — Qt не успевает перерисовать экран мгновенно после hide().
"""
from typing import Optional

from PyQt6.QtWidgets import QWidget, QApplication
from PyQt6.QtCore import Qt, QRect, QPoint, QTimer, pyqtSignal
from PyQt6.QtGui import QPainter, QColor, QPen


class ScreenshotOverlay(QWidget):
    """Полупрозрачный оверлей: пользователь тащит мышкой прямоугольник.

    Сигналы:
        region_selected(tuple) — (left, top, right, bottom) в глобальных координатах экрана.
        cancelled() — пользователь нажал Esc или кликнул без перетаскивания.
    """

    region_selected = pyqtSignal(tuple)
    cancelled = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setCursor(Qt.CursorShape.CrossCursor)

        geo = QApplication.primaryScreen().virtualGeometry()
        for screen in QApplication.screens():
            geo = geo.united(screen.geometry())
        self.setGeometry(geo)

        self._start: Optional[QPoint] = None
        self._end: Optional[QPoint] = None
        self._selecting = False

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 90))

        if self._start and self._end:
            rect = QRect(self._start, self._end).normalized()
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
            painter.fillRect(rect, Qt.GlobalColor.transparent)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            painter.setPen(QPen(QColor("#89B4FA"), 2))
            painter.drawRect(rect)

    def mousePressEvent(self, event) -> None:
        self._start = event.pos()
        self._end = event.pos()
        self._selecting = True
        self.update()

    def mouseMoveEvent(self, event) -> None:
        if self._selecting:
            self._end = event.pos()
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        self._selecting = False
        self._end = event.pos()
        rect = QRect(self._start, self._end).normalized()

        if rect.width() < 8 or rect.height() < 8:
            self.cancelled.emit()
            self.close()
            return

        top_left = self.mapToGlobal(rect.topLeft())
        bottom_right = self.mapToGlobal(rect.bottomRight())
        bbox = (top_left.x(), top_left.y(), bottom_right.x(), bottom_right.y())

        self.hide()
        QTimer.singleShot(80, lambda: self._emit_and_close(bbox))

    def _emit_and_close(self, bbox: tuple) -> None:
        self.region_selected.emit(bbox)
        self.close()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()
            self.close()
