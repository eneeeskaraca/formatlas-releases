"""Draw a rectangular selection in the decoded video's pixel coordinates."""

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtMultimedia import QVideoFrame
from PySide6.QtWidgets import QWidget

from .i18n import N_, tr
from .media_effects import Rectangle
from .theme import OBSIDIAN, OFF_WHITE


class VideoCanvas(QWidget):
    """Frame display shared by the region and watermark editors."""

    selection_changed = Signal()
    draft_changed = Signal()
    drag_started = Signal()

    def __init__(self):
        super().__init__()
        self.image = QImage()

    def display_frame(self, frame: QVideoFrame):
        image = frame.toImage()
        if image.isNull():
            return
        # toImage applies the surface orientation. Presentation transforms are separate.
        if rotation := frame.rotation().value:
            image = image.transformed(QTransform().rotate(rotation))
        if frame.mirrored():
            image = image.flipped(Qt.Orientation.Horizontal)
        self.set_image(image)

    def set_image(self, image: QImage):
        dimensions_changed = self.image.size() != image.size()
        self.image = image
        if dimensions_changed:
            self.fit_selection()
            self.selection_changed.emit()
        self.update()

    def image_bounds(self) -> QRectF:
        if self.image.isNull():
            return QRectF()
        scale = min(self.width() / self.image.width(), self.height() / self.image.height())
        rect = QRectF(0, 0, self.image.width() * scale, self.image.height() * scale)
        rect.moveCenter(QRectF(self.rect()).center())
        return rect

    def frame_point(self, point: QPointF) -> QPointF:
        bounds = self.image_bounds()
        scale = self.image.width() / bounds.width()
        return (point - bounds.topLeft()) * scale

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.fillRect(self.rect(), QColor(OBSIDIAN))
            if self.image.isNull():
                return
            bounds = self.image_bounds()
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(bounds, self.image)
            self.paint_selection(painter, bounds, bounds.width() / self.image.width())


class RegionCanvas(VideoCanvas):
    title = N_("Video bölgesi")
    instruction = N_("Video üzerinde sürükleyerek bölgeyi seçin.")
    apply_label = N_("Bölgeyi uygula")

    def __init__(self, region: Rectangle, *, margin: int = 0, shade_outside: bool = False, minimum_edge: int = 2):
        super().__init__()
        self.setAccessibleName(tr("Video üzerinde bölge seçimi"))
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.margin = margin
        self.shade_outside = shade_outside
        self.minimum_edge = minimum_edge
        self.selection = QRect(*region)
        self.anchor: QPoint | None = None
        self.draft: QRect | None = None

    def fit_selection(self):
        self.anchor = self.draft = None
        margin = self.margin
        self.selection = self.selection.intersected(self.image.rect().adjusted(margin, margin, -margin, -margin))

    def clear_selection(self):
        self.anchor = self.draft = None
        self.selection = QRect()
        self.selection_changed.emit()
        self.update()

    def region(self) -> Rectangle | None:
        rect = self.selection
        if not self.image.isNull() and min(rect.width(), rect.height()) >= self.minimum_edge:
            return rect.x(), rect.y(), rect.width(), rect.height()
        return None

    def preview_region(self) -> Rectangle | None:
        rect = self.draft if self.draft is not None else self.selection
        if not self.image.isNull() and min(rect.width(), rect.height()) >= self.minimum_edge:
            return rect.x(), rect.y(), rect.width(), rect.height()
        return None

    def selection_valid(self) -> bool:
        return self.region() is not None

    def paint_selection(self, painter: QPainter, bounds: QRectF, scale: float):
        selection = self.draft if self.draft is not None else self.selection
        if selection.isEmpty():
            return
        rect = QRectF(bounds.x() + selection.x() * scale, bounds.y() + selection.y() * scale,
                      selection.width() * scale, selection.height() * scale)
        if self.shade_outside:
            mask = QPainterPath()
            mask.addRect(bounds)
            mask.addRect(rect)
            shade = QColor(OBSIDIAN)
            shade.setAlpha(125)
            painter.fillPath(mask, shade)
        else:
            tint = QColor(OFF_WHITE)
            tint.setAlpha(60)
            painter.fillRect(rect, tint)
        painter.setPen(QPen(QColor(OFF_WHITE), 2))
        painter.drawRect(rect)

    def _pixel(self, point: QPointF) -> QPoint:
        pixel = self.frame_point(point)
        return QPoint(
            max(self.margin, min(round(pixel.x()), self.image.width() - self.margin)),
            max(self.margin, min(round(pixel.y()), self.image.height() - self.margin)),
        )

    def _drag_region(self, point: QPointF) -> QRect:
        end = self._pixel(point)
        left, right = sorted((self.anchor.x(), end.x()))
        top, bottom = sorted((self.anchor.y(), end.y()))
        return QRect(left, top, right - left, bottom - top)

    def mousePressEvent(self, event):
        if (event.button() != Qt.MouseButton.LeftButton or self.image.isNull()
                or not self.image_bounds().contains(event.position())):
            super().mousePressEvent(event)
            return
        self.anchor = self._pixel(event.position())
        self.drag_started.emit()
        event.accept()

    def mouseMoveEvent(self, event):
        if self.anchor is None:
            super().mouseMoveEvent(event)
            return
        self.draft = self._drag_region(event.position())
        self.draft_changed.emit()
        self.update()
        event.accept()

    def mouseReleaseEvent(self, event):
        if self.anchor is None or event.button() != Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(event)
            return
        region = self._drag_region(event.position())
        had_draft = self.draft is not None
        self.anchor = self.draft = None
        if min(region.width(), region.height()) >= self.minimum_edge:
            self.selection = region
            self.selection_changed.emit()
        elif had_draft:
            self.draft_changed.emit()
        self.update()
        event.accept()
