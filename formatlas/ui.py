"""Shared visual elements for Formatlas workspaces."""

from PySide6.QtCore import QByteArray, QCoreApplication, QEvent, QObject, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap, QWheelEvent
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QAbstractScrollArea, QAbstractSpinBox, QComboBox, QLabel, QSlider

from .theme import NAV_MUTED, OFF_WHITE

NAVIGATION_PATHS = {
    "images": "M4 4h16v16H4z M4 16l5-5 4 4 3-3 4 4 M15 8h.01",
    "media": "M3 5h12v14H3z M15 10l6-4v12l-6-4 M7 9l4 3-4 3z",
    "documents": "M6 3h8l4 4v14H6z M14 3v5h4 M9 12h6 M9 16h6",
    "archive": "M4 8h16v12H4z M3 4h18v4H3z M10 12h4",
    "recipes": "M4 6h12 M4 12h8 M4 18h12 M7 4v4 M9 10v4 M7 16v4 M16 10l4 3-4 3z",
    "clipboard": "M8 5H5v16h14V5h-3 M9 3h6v4H9z M7 17l3-4 2 2 2-3 3 5",
    "logo_pack": "M5 5h14l-3 4H2z M5 12h10l-3 4H2z M2 19h4v2H2z",
    "metadata": "M4 3h10l4 4v4 M4 3v17h5 M14 3v5h4 M7 9h4 M7 13h3 M17 12l4 4-5 5h-3l-3-3 6-6z M14 15l4 4",
    "player": "M3 5h18v14H3z M10 9l5 3-5 3z",
    "capture": "M3 4h18v13H3z M9 21h6 M12 17v4 M14 10.5a2 2 0 1 1-4 0 2 2 0 0 1 4 0z",
    "download": "M12 3v12 M8 11l4 4 4-4 M4 16v4h16v-4",
    "disc": "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z M14 12a2 2 0 1 1-4 0 2 2 0 0 1 4 0z",
    "rename": "M4 5h16v14H4z M8 10V9h8v1 M12 9v6 M10.5 15h3",
    "speech": "M4 10v4h4l4 4V6l-4 4z M15 9a4 4 0 0 1 0 6 M17 6a8 8 0 0 1 0 12",
    "settings": "M4 6h6 M14 6h6 M4 12h10 M18 12h2 M4 18h2 M10 18h10 M10 4h4v4h-4z M14 10h4v4h-4z M6 16h4v4H6z",
}


class FormWheelFilter(QObject):
    def eventFilter(self, watched, event):
        if event.type() != QEvent.Type.Wheel or not isinstance(watched, (QAbstractSpinBox, QComboBox, QSlider)):
            return False

        parent = watched.parentWidget()
        while parent is not None:
            if isinstance(parent, QAbstractScrollArea):
                viewport = parent.viewport()
                position = event.globalPosition()
                forwarded = QWheelEvent(
                    viewport.mapFromGlobal(position), position, event.pixelDelta(), event.angleDelta(),
                    event.buttons(), event.modifiers(), event.phase(), event.inverted(), event.source(),
                    event.pointingDevice(),
                )
                QCoreApplication.sendEvent(viewport, forwarded)
                if forwarded.isAccepted():
                    break
            if parent.isWindow():
                break
            parent = parent.parentWidget()
        event.accept()
        return True


def navigation_icon(name: str, *, current: bool = False) -> QIcon:
    stroke = OFF_WHITE if current else NAV_MUTED
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<path d="{NAVIGATION_PATHS[name]}" fill="none" stroke="{stroke}" '
        'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("ascii")))
    pixmap = QPixmap(36, 36)
    pixmap.fill(QColor(Qt.GlobalColor.transparent))
    painter = QPainter(pixmap)
    renderer.render(painter, QRectF(0, 0, 36, 36))
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


def workspace_title(text: str) -> QLabel:
    title = QLabel(text)
    title.setObjectName("workspace")
    title.setTextFormat(Qt.TextFormat.PlainText)
    return title
