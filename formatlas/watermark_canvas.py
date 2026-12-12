"""Position a watermark on the decoded video preview."""

from PIL import Image
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen

from .i18n import N_, tr
from .media_effects import WatermarkOptions, load_watermark
from .region_canvas import VideoCanvas
from .theme import OFF_WHITE


class WatermarkCanvas(VideoCanvas):
    title = N_("Filigran konumu")
    instruction = N_("Filigranı görüntü üzerinde istediğiniz yere sürükleyin.")
    apply_label = N_("Konumu uygula")

    def __init__(self, options: WatermarkOptions):
        super().__init__()
        try:
            with load_watermark(options.source) as logo:
                self.logo_aspect = logo.width / logo.height
                logo.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
                width, height = logo.size
                self.logo = QImage(logo.tobytes(), width, height, width * 4, QImage.Format.Format_RGBA8888).copy()
        except (OSError, Image.DecompressionBombError) as error:
            raise ValueError(tr("Filigran görseli açılamadı.")) from error
        self.setAccessibleName(tr("Video üzerinde filigran konumu"))
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.options = options
        self.offset = options.offset
        self.grab_offset: QPointF | None = None

    def _size(self) -> tuple[int, int]:
        width = max(1, int(min(
            self.image.width() * self.options.width_percent / 100, self.image.height() * self.logo_aspect,
        )))
        height = min(self.image.height(), max(1, round(width / self.logo_aspect)))
        return width, height

    def fit_selection(self):
        self.grab_offset = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        if self.offset is not None:
            return
        if self.options.position == "center":
            self.offset = (0.5, 0.5)
            return
        width, height = self._size()
        free_x, free_y = self.image.width() - width, self.image.height() - height
        left = self.options.position.endswith("left")
        top = self.options.position.startswith("top")
        inset_x = min(1.0, self.options.inset / free_x) if free_x else 0.0
        inset_y = min(1.0, self.options.inset / free_y) if free_y else 0.0
        self.offset = (inset_x if left else 1.0 - inset_x, inset_y if top else 1.0 - inset_y)

    def selection_valid(self) -> bool:
        return self.offset is not None and not self.image.isNull()

    def frame_logo(self) -> QRectF:
        width, height = self._size()
        return QRectF((self.image.width() - width) * self.offset[0],
                      (self.image.height() - height) * self.offset[1], width, height)

    def paint_selection(self, painter: QPainter, bounds: QRectF, scale: float):
        logo = self.frame_logo()
        rect = QRectF(bounds.x() + logo.x() * scale, bounds.y() + logo.y() * scale,
                      logo.width() * scale, logo.height() * scale)
        painter.setOpacity(self.options.opacity / 100)
        painter.drawImage(rect, self.logo)
        painter.setOpacity(1)
        painter.setPen(QPen(QColor(OFF_WHITE), 1, Qt.PenStyle.DashLine))
        painter.drawRect(rect)

    def _move_logo(self, point: QPointF):
        position = self.frame_point(point) - self.grab_offset
        width, height = self._size()
        free_x, free_y = self.image.width() - width, self.image.height() - height
        x = max(0.0, min(1.0, position.x() / free_x)) if free_x > 0 else self.offset[0]
        y = max(0.0, min(1.0, position.y() / free_y)) if free_y > 0 else self.offset[1]
        self.offset = (x, y)
        self.update()

    def mousePressEvent(self, event):
        if (event.button() != Qt.MouseButton.LeftButton or not self.selection_valid()
                or not self.image_bounds().contains(event.position())):
            super().mousePressEvent(event)
            return
        frame_point = self.frame_point(event.position())
        logo = self.frame_logo()
        self.grab_offset = (frame_point if logo.contains(frame_point) else logo.center()) - logo.topLeft()
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        self.drag_started.emit()
        self._move_logo(event.position())
        event.accept()

    def mouseMoveEvent(self, event):
        if self.grab_offset is None:
            super().mouseMoveEvent(event)
            return
        self._move_logo(event.position())
        event.accept()

    def mouseReleaseEvent(self, event):
        if self.grab_offset is None or event.button() != Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(event)
            return
        self._move_logo(event.position())
        self.grab_offset = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        event.accept()
