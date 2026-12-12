"""One-window logo preview and ZIP export."""

from functools import partial
from pathlib import Path

from PIL import Image, ImageCms, ImageQt
from PySide6.QtCore import QPointF, QRect, QSettings, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QImage, QPainter
from PySide6.QtWidgets import QCheckBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from .app import button, label
from .converter import icon_frame
from .i18n import N_, tr
from .logo_pack import FAVICON_EDGES, LOGO_FORMATS, export_logo_pack, prepare_logo
from .output_preferences import default_output_directory
from .theme import GRAPHITE, OBSIDIAN, OFF_WHITE


def _load_previews(source, remove_background):
    logo = prepare_logo(source, remove_background=remove_background)
    with logo.copy() as thumbnail:
        thumbnail.thumbnail((640, 420), Image.Resampling.LANCZOS)
        with icon_frame(logo, FAVICON_EDGES[0]) as favicon:
            return logo, ImageQt.ImageQt(thumbnail).copy(), ImageQt.ImageQt(favicon).copy()


class LogoTask(QThread):
    ready = Signal(object)
    failed = Signal(str)

    def __init__(self, operation, parent):
        super().__init__(parent)
        self.operation = operation

    def run(self):
        try:
            self.ready.emit(self.operation())
        except (OSError, ValueError, Image.DecompressionBombError, ImageCms.PyCMSError) as error:
            self.failed.emit(str(error))


class LogoPreview(QWidget):
    def __init__(self, background, border, *, actual_size=False):
        super().__init__()
        self.background = QColor(background)
        self.border = QColor(border)
        self.actual_size = actual_size
        self.image = QImage()
        self.setMinimumHeight(112)
        if actual_size:
            self.setFixedSize(34, 34)

    def set_image(self, image):
        self.image = image
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        canvas = self.rect().adjusted(1, 1, -1, -1)
        painter.setPen(self.border)
        painter.setBrush(self.background)
        painter.drawRoundedRect(canvas, 7, 7)
        if not self.image.isNull():
            if self.actual_size:
                ratio = self.devicePixelRatioF()
                image = QImage(self.image)
                image.setDevicePixelRatio(ratio)
                left = round((self.width() * ratio - image.width()) / 2) / ratio
                top = round((self.height() * ratio - image.height()) / 2) / ratio
                painter.drawImage(QPointF(left, top), image)
            else:
                size = self.image.size().scaled(canvas.adjusted(20, 16, -20, -16).size(), Qt.AspectRatioMode.KeepAspectRatio)
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                target = QRect(0, 0, size.width(), size.height())
                target.moveCenter(canvas.center())
                painter.drawImage(target, self.image)
        painter.end()


class LogoPackWindow(QWidget):
    def __init__(self, parent, *, output_settings: QSettings | None = None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.source = None
        self.logo = None
        self.destination = None
        self.output_settings = output_settings
        self.output = None
        self.worker = None
        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        source_row = QHBoxLayout()
        self.source_label = label(tr("Bir PNG logo bırakın"), "small")
        self.source_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.add_button = button(tr("PNG seç…"), self.choose_file, "add")
        source_row.addWidget(self.source_label, 1)
        source_row.addWidget(self.add_button)
        layout.addLayout(source_row)

        previews = QHBoxLayout()
        previews.setSpacing(12)
        self.previews = []
        for title, background, border in (
            (N_("Açık zemin"), OFF_WHITE, "#DADBD8"),
            (N_("Koyu zemin"), OBSIDIAN, GRAPHITE),
        ):
            card = QFrame()
            card.setObjectName("card")
            content = QVBoxLayout(card)
            content.setContentsMargins(14, 12, 14, 12)
            content.addWidget(label(tr(title), "fieldLabel"))
            preview = LogoPreview(background, border)
            content.addWidget(preview, 1)
            size_row = QHBoxLayout()
            icon = LogoPreview(background, border, actual_size=True)
            size_row.addWidget(icon)
            size_row.addWidget(label(tr("16 px simge"), "small"), 1)
            content.addLayout(size_row)
            previews.addWidget(card, 1)
            self.previews.append((preview, icon))
        layout.addLayout(previews, 1)

        options = QFrame()
        options.setObjectName("card")
        option_layout = QVBoxLayout(options)
        option_layout.setContentsMargins(14, 12, 14, 12)
        option_layout.addWidget(label(tr("Pakete eklenecek dosyalar"), "fieldLabel"))
        formats = QGridLayout()
        self.formats = {}
        for index, (key, title) in enumerate(LOGO_FORMATS.items()):
            option = QCheckBox(tr(title))
            option.setChecked(True)
            option.toggled.connect(self._refresh)
            formats.addWidget(option, index // 2, index % 2)
            self.formats[key] = option
        self.formats["svg"].setToolTip(tr("Düzenlenebilir yollar üretir. Yarı saydam kenarlar yaklaşık çizilir."))
        option_layout.addLayout(formats)
        self.background = QCheckBox(tr("Düz arka planı saydam yap"))
        self.background.setChecked(True)
        self.background.setToolTip(tr("Logonun etrafı tek renkle çevriliyse bu rengi kaldırır."))
        self.background.toggled.connect(self._prepare)
        option_layout.addWidget(self.background)
        layout.addWidget(options)

        destination_row = QHBoxLayout()
        self.location = label(tr("Kayıt yeri · {location}", location=tr("Kaynak klasörü / Formatlas")), "small", True)
        self.folder_button = button(tr("Klasör seç…"), self.choose_output)
        destination_row.addWidget(self.location, 1)
        destination_row.addWidget(self.folder_button)
        layout.addLayout(destination_row)

        action_row = QHBoxLayout()
        self.status = label("", "notice", True)
        self.open_button = button(tr("Çıktı klasörünü aç"), self.open_output)
        self.export_button = button(tr("ZIP oluştur"), self.export, "convert")
        action_row.addWidget(self.status, 1)
        action_row.addWidget(self.open_button)
        action_row.addWidget(self.export_button)
        layout.addLayout(action_row)
        self.refresh_output_location()
        self._refresh()

    def _refresh(self):
        idle = self.worker is None
        self.add_button.setEnabled(idle)
        self.folder_button.setEnabled(idle)
        self.background.setEnabled(idle)
        for option in self.formats.values():
            option.setEnabled(idle)
        self.open_button.setVisible(self.output is not None)
        selected = any(option.isChecked() for option in self.formats.values())
        self.export_button.setEnabled(idle and self.logo is not None and selected)

    def choose_file(self):
        if self.worker is not None:
            return
        path, _ = QFileDialog.getOpenFileName(self, tr("PNG logo seçin"), str(self.source or ""), tr("PNG görselleri (*.png)"))
        if path:
            self.load_source(Path(path))

    def load_source(self, source: Path):
        if self.worker is not None:
            return
        self.source = source
        self.source_label.setText(source.name)
        self.source_label.setToolTip(str(source))
        self._prepare()

    def _prepare(self):
        if self.source is None or self.worker is not None:
            return
        if self.logo is not None:
            self.logo.close()
            self.logo = None
        self.output = None
        for artwork, icon in self.previews:
            artwork.set_image(QImage())
            icon.set_image(QImage())
        task = partial(_load_previews, self.source, self.background.isChecked())
        self._start_task(task, self._prepared, tr("Logo hazırlanıyor…"))

    def _prepared(self, result):
        logo, preview, icon = result
        self.logo = logo
        for artwork, size_preview in self.previews:
            artwork.set_image(preview)
            size_preview.set_image(icon)
        self.source_label.setText(f"{self.source.name} · {logo.width} × {logo.height} px")
        self.status.clear()

    @property
    def output_directory(self) -> Path | None:
        return self.destination or default_output_directory(self.output_settings)

    def refresh_output_location(self):
        location = str(self.output_directory) if self.output_directory else tr("Kaynak klasörü / Formatlas")
        self.location.setText(tr("Kayıt yeri · {location}", location=location))

    def choose_output(self):
        directory = QFileDialog.getExistingDirectory(self, tr("Logo paketi klasörünü seçin"), str(self.output_directory or ""))
        if directory:
            self.destination = Path(directory)
            self.refresh_output_location()

    def export(self):
        if self.worker is not None or self.logo is None:
            return
        formats = {key for key, option in self.formats.items() if option.isChecked()}
        if formats:
            self.output = None
            task = partial(export_logo_pack, self.logo, self.source, self.output_directory, formats)
            self._start_task(task, self._exported, tr("Logo paketi hazırlanıyor…"))

    def _exported(self, output):
        self.output = output
        self.status.setText(tr("{name} hazır.", name=output.name))

    def open_output(self):
        if self.output is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.output.parent)))

    def _start_task(self, operation, on_ready, status):
        self.worker = LogoTask(operation, self)
        self.worker.ready.connect(on_ready)
        self.worker.failed.connect(self.status.setText)
        self.worker.finished.connect(self._finished)
        self.status.setText(status)
        self._refresh()
        self.worker.start()

    def _finished(self):
        self.worker.deleteLater()
        self.worker = None
        self._refresh()

    def closeEvent(self, event):
        if self.worker is not None:
            event.ignore()
        else:
            super().closeEvent(event)

    def dragEnterEvent(self, event):
        if self.worker is None and any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if self.worker is not None:
            return
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            self.load_source(Path(urls[0].toLocalFile()))
            event.acceptProposedAction()
        else:
            self.status.setText(tr("Bir seferde tek bir PNG logo bırakın."))
