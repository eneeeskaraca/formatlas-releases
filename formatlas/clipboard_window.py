"""Paste, crop, and export a clipboard image in the main window."""

from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QRect, QSignalBlocker, QStandardPaths, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QImage
from PySide6.QtWidgets import QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget

from .app import button, label
from .converter import ConversionError, ConversionOptions, _publish, convert_image
from .i18n import tr
from .output_preferences import default_output_directory
from .queue_tools import QueueThread
from .recipes import SHARE_RECIPE, RecipeCancelled, RecipeError, read_recipes, run_recipe
from .region_canvas import RegionCanvas


class ClipboardWorker(QueueThread):
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, image, destination, recipe):
        super().__init__()
        self.image = image
        self.destination = destination
        self.recipe = recipe

    def run(self):
        try:
            with TemporaryDirectory(prefix="formatlas-pano-") as staging:
                workspace = Path(staging)
                source = workspace / f"{tr('Pano görseli')}.png"
                if not self.image.save(str(source), "PNG"):
                    raise ConversionError(tr("Panodaki görsel hazırlanamadı."))
                if self.cancelled():
                    raise RecipeCancelled(tr("İşlem durduruldu."))
                if self.recipe is not None:
                    result = run_recipe(self.recipe, [source], self.destination, cancelled=self.cancelled)
                    output = result.output
                else:
                    self.destination.mkdir(parents=True, exist_ok=True)
                    with TemporaryDirectory(dir=self.destination, prefix=".formatlas-pano-") as temporary:
                        result = convert_image(source, ConversionOptions("WEBP", Path(temporary)))
                        if self.cancelled():
                            raise RecipeCancelled(tr("İşlem durduruldu."))
                        output = _publish(result.destination, self.destination, source.stem, ".webp")
        except (ConversionError, RecipeError, OSError) as error:
            self.failed.emit(str(error))
        else:
            self.completed.emit(output)


class ClipboardWindow(QWidget):
    def __init__(self, parent, settings):
        super().__init__(parent)
        self.settings = settings
        pictures = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)
        self.default_destination = (Path(pictures) if pictures else Path.home()) / "Formatlas"
        self.destination: Path | None = None
        self.output = None
        self.worker = None

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        controls = QHBoxLayout()
        self.paste_button = button(tr("Panodan yapıştır"), self.paste, "add")
        self.paste_button.setToolTip(tr("Panodan görsel yapıştır (Ctrl+V)"))
        self.reset_button = button(tr("Kırpmayı sıfırla"), self._reset_crop, "textButton")
        self.size_label = label("", "small")
        controls.addWidget(self.paste_button)
        controls.addWidget(self.reset_button)
        controls.addStretch()
        controls.addWidget(self.size_label)
        layout.addLayout(controls)

        card = QFrame()
        card.setObjectName("card")
        preview = QVBoxLayout(card)
        preview.setContentsMargins(12, 12, 12, 12)
        self.preview = QStackedWidget()
        empty = label(tr("Görseli Ctrl+V ile yapıştırın."), "section", True)
        empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.addWidget(empty)
        self.canvas = RegionCanvas((0, 0, 0, 0), shade_outside=True, minimum_edge=1)
        self.canvas.setAccessibleName(tr("Panodaki görsel için kırpma alanı"))
        self.canvas.setToolTip(tr("Görsel üzerinde sürükleyerek kırpılacak alanı seçin."))
        self.canvas.selection_changed.connect(self._refresh)
        self.canvas.draft_changed.connect(self._update_size_label)
        self.preview.addWidget(self.canvas)
        preview.addWidget(self.preview)
        layout.addWidget(card, 1)

        destination_row = QHBoxLayout()
        self.folder_label = label("", "small", True)
        self.folder_button = button(tr("Klasör seç…"), self.choose_output)
        destination_row.addWidget(self.folder_label, 1)
        destination_row.addWidget(self.folder_button)
        layout.addLayout(destination_row)

        actions = QHBoxLayout()
        self.recipes = QComboBox()
        self.recipes.setAccessibleName(tr("Pano görseli tarifi"))
        self.recipe_button = button(tr("Tarife gönder"), self.export_recipe)
        self.save_button = button(tr("WebP olarak kaydet"), self.export_webp, "convert")
        actions.addWidget(self.recipes, 1)
        actions.addWidget(self.recipe_button)
        actions.addWidget(self.save_button)
        layout.addLayout(actions)

        footer = QHBoxLayout()
        self.status = label("", "notice", True)
        self.open_button = button(tr("Çıktı klasörünü aç"), self.open_output, "textButton")
        self.cancel_button = button(tr("Durdur"), self.cancel, "textButton")
        footer.addWidget(self.status, 1)
        footer.addWidget(self.open_button)
        footer.addWidget(self.cancel_button)
        layout.addLayout(footer)
        self.refresh_output_location()
        self.reload_recipes()
        self._refresh()

    @property
    def busy(self):
        return self.worker is not None

    def reload_recipes(self):
        active = self.recipes.currentData()
        active_name = active.name if active is not None else None
        with QSignalBlocker(self.recipes):
            self.recipes.clear()
            for recipe in (SHARE_RECIPE, *read_recipes(self.settings)):
                title = tr(recipe.name) if recipe == SHARE_RECIPE else recipe.name
                self.recipes.addItem(title, recipe)
                if recipe.name == active_name:
                    self.recipes.setCurrentIndex(self.recipes.count() - 1)

    def paste(self):
        self.load_image(QApplication.clipboard().image())

    def load_image(self, image: QImage):
        if self.busy:
            return
        if image.isNull():
            self.status.setText(tr("Panoda yapıştırılabilecek bir görsel yok."))
            return
        image = QImage(image)
        image.setDevicePixelRatio(1.0)
        self.output = None
        self.status.setText(tr("Kırpmak için görselin üzerinde sürükleyin."))
        self.canvas.clear_selection()
        self.canvas.set_image(image)
        self.preview.setCurrentWidget(self.canvas)
        self._refresh()

    def _reset_crop(self):
        if not self.busy:
            self.canvas.clear_selection()

    def _crop_rect(self):
        region = self.canvas.region()
        return QRect(*region) if region is not None else self.canvas.image.rect()

    def _update_size_label(self):
        if self.canvas.image.isNull():
            self.size_label.setText("")
            return
        region = self.canvas.preview_region()
        rect = QRect(*region) if region is not None else self.canvas.image.rect()
        self.size_label.setText(f"{rect.width()} × {rect.height()} px")

    def _refresh(self):
        idle = not self.busy
        ready = not self.canvas.image.isNull()
        self.paste_button.setEnabled(idle)
        self.folder_button.setEnabled(idle)
        self.canvas.setEnabled(idle)
        self.reset_button.setEnabled(idle and self.canvas.selection_valid())
        for control in (self.recipes, self.recipe_button, self.save_button):
            control.setEnabled(idle and ready)
        self.open_button.setVisible(idle and self.output is not None)
        self.cancel_button.setVisible(not idle)
        self._update_size_label()

    @property
    def output_directory(self) -> Path:
        return self.destination or default_output_directory(self.settings) or self.default_destination

    def choose_output(self):
        destination = self.output_directory
        start_dir = destination if destination.exists() else destination.parent
        directory = QFileDialog.getExistingDirectory(self, tr("Kayıt klasörünü seçin"), str(start_dir))
        if directory:
            self.destination = Path(directory)
            self.refresh_output_location()

    def refresh_output_location(self):
        self.folder_label.setText(tr("Kayıt yeri · {location}", location=str(self.output_directory)))

    def export_webp(self):
        self._start(None)

    def export_recipe(self):
        recipe = self.recipes.currentData()
        if recipe is not None:
            self._start(recipe)

    def _start(self, recipe):
        if self.busy or self.canvas.image.isNull():
            return
        self.output = None
        crop = self.canvas.image.copy(self._crop_rect())
        self.worker = ClipboardWorker(crop, self.output_directory, recipe)
        self.worker.completed.connect(self._completed)
        self.worker.failed.connect(self.status.setText)
        self.worker.finished.connect(self._finished)
        self.cancel_button.setEnabled(True)
        self.status.setText(tr("Tarif uygulanıyor…") if recipe is not None else tr("WebP hazırlanıyor…"))
        self._refresh()
        self.worker.start()

    def _completed(self, output):
        self.output = output
        self.status.setText(tr("Kaydedildi · {name}", name=output.name))

    def _finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.reload_recipes()
        self._refresh()

    def cancel(self):
        if self.worker is not None:
            self.worker.requestInterruption()
            self.cancel_button.setEnabled(False)
            self.status.setText(tr("Durduruluyor…"))

    def open_output(self):
        if self.output is not None:
            folder = self.output if self.output.is_dir() else self.output.parent
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def closeEvent(self, event):
        if self.busy:
            self.cancel()
            event.ignore()
        else:
            super().closeEvent(event)
