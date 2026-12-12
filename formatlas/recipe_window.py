"""Single-window editor and queue for reusable image recipes."""

from pathlib import Path

from PySide6.QtCore import QSignalBlocker, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLineEdit, QListWidget,
    QProgressBar, QSpinBox, QVBoxLayout, QWidget,
)

from .app import button, label
from .converter import MAX_RESIZE_SIDE, SUPPORTED_EXTENSIONS, collect_files
from .i18n import retranslate_text, tr, trn
from .output_preferences import default_output_directory
from .queue_tools import QueueThread
from .recipes import (
    RECIPE_FORMATS, ImageRecipe, RecipeCancelled, RecipeError, SHARE_RECIPE,
    explorer_recipe, read_recipes, remember_explorer_recipe, run_recipe, save_recipe,
)


def _recipe_display_name(recipe: ImageRecipe) -> str:
    return tr(recipe.name) if recipe == SHARE_RECIPE else recipe.name


class RecipeWorker(QueueThread):
    progress = Signal(int)
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, recipe, files, destination):
        super().__init__()
        self.recipe = recipe
        self.files = files
        self.destination = destination

    def run(self):
        try:
            result = run_recipe(
                self.recipe, self.files, self.destination, cancelled=self.cancelled, progress=self.progress.emit,
            )
        except RecipeCancelled as error:
            self.failed.emit(str(error))
        except (RecipeError, OSError) as error:
            self.failed.emit(str(error))
        else:
            self.completed.emit(result)


class RecipeWindow(QWidget):
    def __init__(self, parent, settings):
        super().__init__(parent)
        self.settings = settings
        self.setAcceptDrops(True)
        self.files = []
        self.destination = None
        self.output = None
        self.worker = None

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        profile_row = QHBoxLayout()
        self.profiles = QComboBox()
        self.profiles.setAccessibleName(tr("Kayıtlı tarifler"))
        self.save_button = button(tr("Tarifi kaydet"), self.save)
        self.pin_button = button(tr("Sağ tıkta kullan"), self.pin)
        profile_row.addWidget(self.profiles, 1)
        profile_row.addWidget(self.save_button)
        profile_row.addWidget(self.pin_button)
        layout.addLayout(profile_row)

        columns = QHBoxLayout()
        columns.setSpacing(12)
        columns.addWidget(self._build_files(), 1)
        columns.addWidget(self._build_options())
        layout.addLayout(columns, 1)

        destination_row = QHBoxLayout()
        self.location = label(tr("Kayıt yeri · {location}", location=tr("İlk görselin klasörü / Formatlas")), "small", True)
        self.folder_button = button(tr("Klasör seç…"), self.choose_output)
        destination_row.addWidget(self.location, 1)
        destination_row.addWidget(self.folder_button)
        layout.addLayout(destination_row)

        self.progress = QProgressBar()
        self.progress.setAccessibleName(tr("Tarif ilerlemesi"))
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(5)
        self.progress.hide()
        layout.addWidget(self.progress)
        actions = QHBoxLayout()
        self.status = label("", "notice", True)
        self.open_button = button(tr("Çıktı klasörünü aç"), self.open_output)
        self.cancel_button = button(tr("Durdur"), self.cancel)
        self.start_button = button(tr("Tarifi uygula"), self.start, "convert")
        actions.addWidget(self.status, 1)
        actions.addWidget(self.open_button)
        actions.addWidget(self.cancel_button)
        actions.addWidget(self.start_button)
        layout.addLayout(actions)

        self.profiles.currentIndexChanged.connect(self._load_selection)
        self._load_profiles()
        self.refresh_output_location()
        self._refresh()

    def _build_files(self):
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.addWidget(label(tr("Görseller"), "section"))
        layout.addWidget(label(tr("Dosya veya klasör bırakın."), "small"))
        controls = QHBoxLayout()
        self.add_button = button(tr("Dosya ekle"), self.choose_files, "add")
        self.add_folder_button = button(tr("Klasör ekle"), self.choose_folder)
        self.remove_button = button(tr("Listeden çıkar"), self.remove_files, "textButton")
        controls.addWidget(self.add_button)
        controls.addWidget(self.add_folder_button)
        controls.addStretch()
        controls.addWidget(self.remove_button)
        layout.addLayout(controls)
        self.file_list = QListWidget()
        self.file_list.setAccessibleName(tr("Tarif dosyaları"))
        self.file_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.file_list.itemSelectionChanged.connect(self._refresh)
        layout.addWidget(self.file_list, 1)
        return card

    def _build_options(self):
        self.options = QFrame()
        self.options.setObjectName("card")
        self.options.setMinimumWidth(270)
        layout = QVBoxLayout(self.options)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(6)
        layout.addWidget(label(tr("Tarif ayarları"), "section"))
        form = QFormLayout()
        form.setVerticalSpacing(5)
        self.name = QLineEdit()
        self.name.setMaxLength(48)
        form.addRow(tr("Tarif adı"), self.name)
        self.format = QComboBox()
        for key, title in RECIPE_FORMATS.items():
            self.format.addItem(title, key)
        self.format.currentIndexChanged.connect(lambda: self.quality.setEnabled(self.format.currentData() != "PNG"))
        form.addRow(tr("Biçim"), self.format)
        self.quality = QSpinBox()
        self.quality.setRange(1, 100)
        self.quality.setSuffix(" %")
        form.addRow(tr("Kalite"), self.quality)
        self.edge = QSpinBox()
        self.edge.setRange(0, MAX_RESIZE_SIDE)
        self.edge.setSpecialValueText(tr("Orijinal"))
        self.edge.setSuffix(" px")
        self.edge.setToolTip(tr("Uzun kenarı sınırlar, daha küçük görselleri büyütmez."))
        form.addRow(tr("Uzun kenar"), self.edge)
        for field in (self.name, self.format, self.quality, self.edge):
            field.setMinimumHeight(32)
        layout.addLayout(form)
        self.remove_exif = QCheckBox(tr("EXIF’i kaldır"))
        self.remove_exif.setToolTip(tr("GPS, kamera ve çekim bilgilerini kaldırır."))
        self.remove_xmp = QCheckBox(tr("XMP’yi kaldır"))
        self.remove_icc = QCheckBox(tr("ICC renk profilini kaldır"))
        self.numbered = QCheckBox(tr("Dosya adlarını numaralandır"))
        self.zip_output = QCheckBox(tr("Tek ZIP dosyası oluştur"))
        metadata_row = QHBoxLayout()
        metadata_row.addWidget(self.remove_exif)
        metadata_row.addWidget(self.remove_xmp)
        layout.addLayout(metadata_row)
        for option in (self.remove_icc, self.numbered, self.zip_output):
            layout.addWidget(option)
        layout.addStretch()
        self.explorer_label = label("", "small", True)
        layout.addWidget(self.explorer_label)
        return self.options

    @property
    def busy(self):
        return self.worker is not None

    def _refresh(self):
        idle = not self.busy
        for control in (self.add_button, self.add_folder_button, self.folder_button, self.profiles,
                        self.save_button, self.pin_button, self.options):
            control.setEnabled(idle)
        self.remove_button.setEnabled(idle and bool(self.file_list.selectedItems()))
        self.start_button.setEnabled(idle and bool(self.files))
        self.cancel_button.setVisible(not idle)
        self.open_button.setVisible(idle and self.output is not None)

    def _load_profiles(self, name=None):
        with QSignalBlocker(self.profiles):
            self.profiles.clear()
            for recipe in (SHARE_RECIPE, *read_recipes(self.settings)):
                self.profiles.addItem(_recipe_display_name(recipe), recipe)
                if recipe.name == name:
                    self.profiles.setCurrentIndex(self.profiles.count() - 1)
        self._load_selection()
        selected = explorer_recipe(self.settings)
        self.explorer_label.setText(tr("Sağ tık tarifi · {name}", name=_recipe_display_name(selected)))

    def _load_selection(self):
        recipe = self.profiles.currentData()
        if recipe is None:
            return
        self.name.setText(_recipe_display_name(recipe))
        self.format.setCurrentIndex(self.format.findData(recipe.format))
        self.quality.setValue(recipe.quality)
        self.edge.setValue(recipe.max_edge)
        self.remove_exif.setChecked(recipe.remove_exif)
        self.remove_xmp.setChecked(recipe.remove_xmp)
        self.remove_icc.setChecked(recipe.remove_icc)
        self.numbered.setChecked(recipe.numbered)
        self.zip_output.setChecked(recipe.zip_output)

    def _draft(self) -> ImageRecipe:
        name = self.name.text().strip()
        if name.casefold() == tr(SHARE_RECIPE.name).casefold():
            name = SHARE_RECIPE.name
        return ImageRecipe(
            name=name, format=self.format.currentData(),
            quality=self.quality.value(), max_edge=self.edge.value(),
            remove_exif=self.remove_exif.isChecked(), remove_xmp=self.remove_xmp.isChecked(),
            remove_icc=self.remove_icc.isChecked(), numbered=self.numbered.isChecked(),
            zip_output=self.zip_output.isChecked(),
        )

    def retranslate_ui(self):
        current = self.name.text().strip()
        if current and retranslate_text(current).casefold() == tr(SHARE_RECIPE.name).casefold():
            self.name.setText(_recipe_display_name(SHARE_RECIPE))
        selected = explorer_recipe(self.settings)
        self.explorer_label.setText(tr("Sağ tık tarifi · {name}", name=_recipe_display_name(selected)))
        self.refresh_output_location()

    def save(self):
        try:
            recipe = self._draft()
            save_recipe(self.settings, recipe)
        except RecipeError as error:
            self.status.setText(str(error))
        else:
            self._load_profiles(recipe.name)
            self.status.setText(tr("{name} kaydedildi.", name=recipe.name))

    def pin(self):
        try:
            recipe = self._draft()
            remember_explorer_recipe(self.settings, recipe)
        except RecipeError as error:
            self.status.setText(str(error))
        else:
            self.explorer_label.setText(tr("Sağ tık tarifi · {name}", name=_recipe_display_name(recipe)))
            self.status.setText(tr("Windows sağ tık tarifi seçildi."))

    def load_explorer_selection(self):
        self._load_profiles(explorer_recipe(self.settings).name)

    def choose_files(self):
        if self.busy:
            return
        extensions = " ".join(f"*{suffix}" for suffix in sorted(SUPPORTED_EXTENSIONS))
        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("Tarif için görselleri seçin"), "", tr("Görseller ({extensions})", extensions=extensions),
        )
        if paths:
            self.add_paths([Path(path) for path in paths])

    def choose_folder(self):
        directory = QFileDialog.getExistingDirectory(self, tr("Görsel klasörünü seçin"))
        if directory:
            self.add_paths([Path(directory)])

    def add_paths(self, paths):
        if self.busy:
            return
        try:
            sources, ignored = collect_files(paths)
        except OSError as error:
            self.status.setText(tr("Dosyalar okunamadı. {error}", error=error))
            return
        known = set(self.files)
        for source in sources:
            if source not in known:
                self.files.append(source)
                self.file_list.addItem(source.name)
                self.file_list.item(self.file_list.count() - 1).setToolTip(str(source))
        if ignored:
            self.status.setText(trn("{count} öğe atlandı. Desteklenen bir görsel seçin.", ignored))
        elif not self.files:
            self.status.setText(tr("Desteklenen görsel bulunamadı."))
        self._refresh()

    def remove_files(self):
        if self.busy:
            return
        for row in sorted((self.file_list.row(item) for item in self.file_list.selectedItems()), reverse=True):
            self.file_list.takeItem(row)
            del self.files[row]
        self._refresh()

    @property
    def output_directory(self) -> Path | None:
        return self.destination or default_output_directory(self.settings)

    def refresh_output_location(self):
        location = str(self.output_directory) if self.output_directory else tr("İlk görselin klasörü / Formatlas")
        self.location.setText(tr("Kayıt yeri · {location}", location=location))

    def choose_output(self):
        directory = QFileDialog.getExistingDirectory(self, tr("Tarif çıktı klasörünü seçin"), str(self.output_directory or ""))
        if directory:
            self.destination = Path(directory)
            self.refresh_output_location()

    def start(self):
        if self.busy or not self.files:
            return
        try:
            recipe = self._draft()
        except RecipeError as error:
            self.status.setText(str(error))
            return
        self.output = None
        self.worker = RecipeWorker(recipe, self.files.copy(), self.output_directory)
        self.worker.progress.connect(self.progress.setValue)
        self.worker.completed.connect(self._completed)
        self.worker.failed.connect(self.status.setText)
        self.worker.finished.connect(self._finished)
        self.progress.setRange(0, len(self.files))
        self.progress.setValue(0)
        self.progress.show()
        self.cancel_button.setEnabled(True)
        self.status.setText(tr("Tarif uygulanıyor…"))
        self._refresh()
        self.worker.start()

    def _completed(self, result):
        self.output = result.output
        message = trn("{count} görsel kaydedildi · {name}", result.count, name=result.output.name)
        if result.first_frames:
            message = tr(
                "{message} · {frames}",
                message=message,
                frames=trn("{count} hareketli görselin ilk karesi", result.first_frames),
            )
        self.status.setText(message)

    def _finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.progress.hide()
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

    def dragEnterEvent(self, event):
        if not self.busy and any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if not self.busy:
            self.add_paths([Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()])
            event.acceptProposedAction()
