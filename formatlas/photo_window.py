"""Before-and-after preview for image queue adjustments."""

import warnings
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageCms
from PySide6.QtCore import QThread, QTimer, Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel,
    QPushButton, QVBoxLayout,
)

from .converter import _oriented_image, open_raster
from .i18n import N_, tr
from .photo_adjustments import PhotoAdjustments, adjust_photo, tone_curve
from .svg import GRAY16_MODES, srgb_rgba
from .ui import workspace_title


class PhotoPreviewThread(QThread):
    ready = Signal(object, object)
    failed = Signal()

    def __init__(self, source: Path, orientation: int, parent):
        super().__init__(parent)
        self.source = source
        self.orientation = orientation

    def run(self):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with open_raster(self.source) as original, _oriented_image(original, self.orientation) as oriented:
                    profile = oriented.info.get("icc_profile")
                    if oriented.mode in GRAY16_MODES:
                        image = srgb_rgba(oriented)
                        profile = None
                    elif oriented.mode == "CMYK" and profile:
                        try:
                            image = srgb_rgba(oriented)
                        except (ImageCms.PyCMSError, OSError, ValueError):
                            image = oriented.convert("RGBA")
                        profile = None
                    else:
                        image = oriented.convert("RGBA")
                        if oriented.mode not in ("RGB", "RGBA", "P"):
                            profile = None
                    image.thumbnail((360, 260), Image.Resampling.LANCZOS, reducing_gap=3)
            self.ready.emit(image, profile)
        except (OSError, SyntaxError, ValueError, ImageCms.PyCMSError,
                Image.DecompressionBombError, Image.DecompressionBombWarning):
            self.failed.emit()


def _pixmap(image: Image.Image, profile: bytes | None) -> QPixmap:
    with image.convert("RGBA") as rgba:
        if profile:
            try:
                ImageCms.profileToProfile(rgba, ImageCms.ImageCmsProfile(BytesIO(profile)), ImageCms.createProfile("sRGB"),
                                          inPlace=True)
            except (ImageCms.PyCMSError, OSError, ValueError):
                pass
        width, height = rgba.size
        return QPixmap.fromImage(QImage(rgba.tobytes(), width, height, width * 4, QImage.Format.Format_RGBA8888).copy())


class PhotoWindow(QDialog):
    def __init__(self, parent, source: Path | None, orientation: int, initial: PhotoAdjustments):
        super().__init__(parent)
        self.setWindowTitle(tr("Görseli iyileştir"))
        self.setObjectName("root")
        self.worker: PhotoPreviewThread | None = None
        self.close_result = None
        self.preview: Image.Image | None = None
        self.profile: bytes | None = None
        self.curve: tuple[int, ...] | None = None
        self.preview_timer = QTimer(self, interval=55, singleShot=True)
        self.preview_timer.timeout.connect(self.render_preview)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.addWidget(workspace_title(tr("Görseli iyileştir")))
        if source is not None:
            self.resize(790, 495)
            name = QLabel(source.name, textFormat=Qt.TextFormat.PlainText)
            name.setObjectName("section")
            name.setWordWrap(True)
            root.addWidget(name)
            views = QHBoxLayout()
            self.before, self.after = QLabel(), QLabel()
            for heading, view in ((N_("Önce"), self.before), (N_("Sonra"), self.after)):
                column = QVBoxLayout()
                column.addWidget(QLabel(tr(heading)))
                view.setAccessibleName(tr(heading))
                view.setAlignment(Qt.AlignmentFlag.AlignCenter)
                view.setMinimumSize(360, 265)
                view.setObjectName("imagePreview")
                column.addWidget(view, 1)
                views.addLayout(column, 1)
            root.addLayout(views, 1)
            self.status = QLabel(tr("Önizleme hazırlanıyor…"))
            self.status.setObjectName("small")
            root.addWidget(self.status)

        settings = QHBoxLayout()
        left, right = QFormLayout(), QFormLayout()
        settings.addLayout(left, 1)
        settings.addLayout(right, 1)
        self.brightness = self.number(0, 300, initial.brightness * 100, " %")
        self.contrast = self.number(0, 300, initial.contrast * 100, " %")
        self.saturation = self.number(0, 300, initial.saturation * 100, " %")
        self.gamma = self.number(.1, 4, initial.gamma, "×")
        self.gamma.setSingleStep(0.05)
        self.sharpness = self.number(0, 300, initial.sharpness * 100, " %")
        for form, name, field in (
            (left, N_("Parlaklık"), self.brightness), (left, N_("Kontrast"), self.contrast),
            (left, N_("Doygunluk"), self.saturation), (right, N_("Gama"), self.gamma), (right, N_("Keskinlik"), self.sharpness),
        ):
            form.addRow(tr(name), field)
            field.valueChanged.connect(self.queue_preview)
        self.auto_tone = QCheckBox(tr("Ton aralığını otomatik düzenle"))
        self.auto_tone.setChecked(initial.auto_tone)
        self.auto_tone.toggled.connect(self.queue_preview)
        right.addRow(self.auto_tone)
        root.addLayout(settings)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Uygula"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Vazgeç"))
        reset = QPushButton(tr("Sıfırla"))
        reset.clicked.connect(self.reset)
        buttons.addButton(reset, QDialogButtonBox.ButtonRole.ResetRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        if source is not None:
            self.worker = PhotoPreviewThread(source, orientation, self)
            self.worker.ready.connect(self.preview_ready)
            self.worker.failed.connect(lambda: self.status.setText(tr("Bu dosya için önizleme oluşturulamadı.")))
            self.worker.finished.connect(self.preview_finished)
            self.worker.start()

    @staticmethod
    def number(minimum: float, maximum: float, value: float, suffix: str) -> QDoubleSpinBox:
        field = QDoubleSpinBox()
        field.setRange(minimum, maximum)
        field.setSuffix(suffix)
        field.setValue(value)
        return field

    def options(self) -> PhotoAdjustments:
        return PhotoAdjustments(
            self.auto_tone.isChecked(), self.brightness.value() / 100, self.contrast.value() / 100,
            self.saturation.value() / 100, self.gamma.value(), self.sharpness.value() / 100,
        )

    def reset(self):
        self.auto_tone.setChecked(False)
        for field in (self.brightness, self.contrast, self.saturation, self.sharpness):
            field.setValue(100)
        self.gamma.setValue(1)

    def queue_preview(self, *_):
        if self.preview is not None:
            self.preview_timer.start()

    def preview_ready(self, image: Image.Image, profile: bytes | None):
        if self.close_result is not None:
            image.close()
            return
        self.preview, self.profile = image, profile
        self.curve = tone_curve(image)
        self.before.setPixmap(_pixmap(image, profile))
        self.render_preview()
        self.status.hide()

    def render_preview(self):
        if self.preview is not None:
            with adjust_photo(self.preview, self.options(), self.curve) as image:
                self.after.setPixmap(_pixmap(image, self.profile))

    def preview_finished(self):
        self.worker.deleteLater()
        self.worker = None
        if self.close_result is not None:
            self.done(self.close_result)

    def done(self, result):
        if self.worker is not None:
            self.close_result = result
            return
        self.preview_timer.stop()
        if self.preview is not None:
            self.preview.close()
            self.preview = None
        super().done(result)
