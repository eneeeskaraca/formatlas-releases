"""Render the installer's fixed-size WiX surfaces using the application's SVG assets."""

from pathlib import Path
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPen, QPolygonF
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "formatlas/assets"
OUTPUT = ROOT / ".tmp/installed"


def render(name, height, draw):
    surface = QImage(493 * 4, height * 4, QImage.Format.Format_RGB32)
    surface.fill(Qt.GlobalColor.white)
    with QPainter(surface) as painter:
        painter.scale(4, 4)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw(painter)
    bmp = surface.scaled(493, height, Qt.AspectRatioMode.IgnoreAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    if not bmp.save(str(OUTPUT / name), "BMP"):
        raise OSError(name)


def logo(painter, name, bounds):
    asset = QSvgRenderer(str(ASSETS / name))
    if not asset.isValid():
        raise ValueError(name)
    asset.render(painter, bounds)


def dialog(p):
    p.setClipRect(QRectF(0, 0, 164, 312))
    base = QLinearGradient(0, 0, 164, 312)
    base.setColorAt(0, QColor("#303238"))
    base.setColorAt(1, QColor("#101114"))
    p.fillRect(0, 0, 164, 312, base)
    logo(p, "formatlas-logo.svg", QRectF(18, 27, 128, 128 * 188 / 1039))
    # Repeat the three strokes of the mark as offset layers.
    p.setPen(Qt.PenStyle.NoPen)
    for layer in reversed(range(9)):
        p.save()
        p.translate(-10 - 5 * layer, 119 + 10 * layer)
        p.scale(.82, .82)
        p.setBrush(QColor(244, 244, 240, 155 if layer == 0 else 8))
        for stroke in (((39, 0), (202, 0), (164, 58), (1, 58)),
                       ((38, 70), (155, 70), (117, 119), (0, 119)),
                       ((0, 132), (58, 132), (58, 188), (0, 188))):
            p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in stroke]))
        p.restore()


def banner(p):
    logo(p, "formatlas-mark.svg", QRectF(441, 9, 40, 40))


if __name__ == "__main__":
    app = QGuiApplication([])
    OUTPUT.mkdir(parents=True, exist_ok=True)
    render("side.bmp", 312, dialog)
    render("header.bmp", 58, banner)

