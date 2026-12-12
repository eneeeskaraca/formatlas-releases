from __future__ import annotations

import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Callable, TypeVar, cast

from PySide6.QtCore import QCoreApplication, QEvent, QSettings, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPen, QCloseEvent, QKeySequence, QResizeEvent, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QAbstractSpinBox, QApplication, QButtonGroup, QCheckBox, QComboBox, QFileDialog,
    QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSlider, QStackedWidget,
    QSizePolicy, QSpinBox, QSystemTrayIcon, QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget,
)

from . import __version__
from .converter import (
    MAX_RESIZE_SIDE, NO_EXIF_FORMATS, OUTPUT_FORMATS, QUALITY_FORMATS, SUPPORTED_EXTENSIONS, ConversionError,
    ConversionOptions, ConversionResult, ResizeOptions, collect_files, convert_image,
)
from .explorer_menu import CONVERT_FLAG, RECIPE_FLAG, explorer_menu_enabled, set_current_explorer_menu
from .i18n import (
    LANGUAGE_SETTING, N_, apply_language, resolve_language, retranslate_widgets, set_language, tr, trn,
)
from .output_preferences import default_output_directory
from .photo_adjustments import PhotoAdjustments
from .queue_activity import QueueActivity
from .queue_completion import QueueCompletion
from .queue_plan import load_image_plan, save_image_plan
from .queue_tools import QueueThread, choose_queue_file, parallel_jobs_control, queue_order, queue_sort_button
from .startup import LAST_WORKSPACE_SETTING, START_MINIMIZED_SETTING, START_WORKSPACE_SETTING
from .theme import APP_ICON, BRAND_LOGO, STATUS_ROLES, THEME_SETTING, amoled_enabled, apply_theme, set_theme, set_theme_mode, theme_colors
from .ui import FormWheelFilter, navigation_icon, workspace_title
from .update_controller import UpdateController

if TYPE_CHECKING:
    from .media_window import MediaWindow
    from .player_window import PlayerWindow

Workspace = TypeVar("Workspace", bound=QWidget)


def label(text: str, name: str | None = None, wrap: bool = False) -> QLabel:
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if name:
        widget.setObjectName(name)
    widget.setWordWrap(wrap)
    return widget


def button(text: str, slot, name: str | None = None) -> QPushButton:
    widget = QPushButton(text)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    if name:
        widget.setObjectName(name)
    widget.clicked.connect(slot)
    return widget


def separator() -> QFrame:
    line = QFrame()
    line.setFixedHeight(1)
    line.setObjectName("rule")
    return line


def app_icon() -> QIcon:
    return QIcon(str(APP_ICON))


def readable_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


class UploadIcon(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(56, 56)

    def paintEvent(self, event):
        painter = QPainter(self)
        colors = theme_colors()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colors["TINT"]))
        painter.drawRoundedRect(0, 0, 56, 56, 12, 12)
        pen = QPen(QColor(colors["ACCENT_TEXT"]), 2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(28, 15, 28, 33)
        painter.drawLine(28, 33, 22, 27)
        painter.drawLine(28, 33, 34, 27)
        painter.drawLine(17, 33, 17, 40)
        painter.drawLine(17, 40, 39, 40)
        painter.drawLine(39, 40, 39, 33)


class DropZone(QFrame):
    files_dropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setObjectName("drop")
        self.setAcceptDrops(True)

    def _hover(self, value: bool):
        self.setProperty("hover", value)
        self._update_style()

    def set_compact(self, value: bool):
        if self.property("compact") != value:
            self.setProperty("compact", value)
            self._update_style()

    def _update_style(self):
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def dragEnterEvent(self, event):
        if self.isEnabled() and event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._hover(True)

    def dragLeaveEvent(self, event):
        self._hover(False)

    def dropEvent(self, event):
        self._hover(False)
        if self.isEnabled():
            self.files_dropped.emit([Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()])
            event.acceptProposedAction()


@dataclass
class QueueEntry:
    source: Path
    status: str = "Hazır"
    result: ConversionResult | None = None
    error: str = ""


class ConversionThread(QueueThread):
    item_started = Signal(int)
    item_succeeded = Signal(int, object)
    item_failed = Signal(int, str)

    def __init__(self, jobs: list[tuple[int, Path]], options: ConversionOptions, *, workers: int = 1):
        super().__init__(workers)
        self.jobs = jobs
        self.options = options

    def run(self):
        self.run_queue(self.jobs, self.convert)

    def convert(self, item: tuple[int, Path]):
        index, path = item
        self.item_started.emit(index)
        try:
            self.item_succeeded.emit(index, convert_image(path, self.options))
        except ConversionError as error:
            self.item_failed.emit(index, str(error))
        except Exception as error:
            self.item_failed.emit(index, tr("Beklenmeyen hata ({kind}): {error}", kind=type(error).__name__, error=error))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.entries: list[QueueEntry] = []
        self.worker: ConversionThread | None = None
        self.output_dir: Path | None = None
        self.close_when_finished = False
        self.photo_adjustments = PhotoAdjustments()
        self.batch_total = 0
        self.batch_completed = 0
        self.batch_failed = 0
        self.queue_settings = QSettings("Formatlas", "Formatlas")
        self.updates = UpdateController(self, self.queue_settings)
        self.setWindowTitle("Formatlas")
        self.setWindowIcon(app_icon())
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(1176, 748)
        self.setMinimumSize(880, 600)
        self.setAcceptDrops(True)
        self.pages: dict[str, QWidget] = {}
        self.active_workspace = "images"
        self.close_timer = QTimer(self, interval=100)
        self.close_timer.timeout.connect(self._finish_close)
        self.tray_icon = QSystemTrayIcon(self.windowIcon(), self)
        self.tray_icon.setToolTip("Formatlas")
        tray_menu = QMenu(self)
        tray_menu.addAction(tr("Formatlas’ı aç"), self._restore_window)
        tray_menu.addSeparator()
        tray_menu.addAction(tr("Çıkış"), self.close)
        self.tray_icon.setContextMenu(tray_menu)
        self.tray_icon.activated.connect(self._tray_activated)
        self.tray_icon.messageClicked.connect(self._restore_window)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray_icon.show()
        self._build_ui()
        QShortcut(QKeySequence.StandardKey.Open, self, activated=self._choose_workspace_files)
        if app := QCoreApplication.instance():
            app.installEventFilter(self)
            app.styleHints().colorSchemeChanged.connect(self._system_theme_changed, Qt.ConnectionType.QueuedConnection)
        self.refresh_output_location()
        self._refresh()
        self.add_button.setFocus(Qt.FocusReason.OtherFocusReason)

    @property
    def busy(self) -> bool:
        return self.worker is not None

    def _build_sidebar(self):
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setProperty("compact", False)
        sidebar.setFixedWidth(222)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(14, 22, 14, 16)
        layout.setSpacing(16)
        brand = QHBoxLayout()
        brand.setContentsMargins(4, 0, 0, 0)
        wordmark = QLabel()
        wordmark.setAccessibleName("Formatlas")
        wordmark.setPixmap(QIcon(str(BRAND_LOGO)).pixmap(QSize(168, 32), self.devicePixelRatioF()))
        wordmark.setFixedHeight(32)
        brand.addWidget(wordmark)
        self.compact_logo = QLabel()
        self.compact_logo.setAccessibleName("Formatlas")
        self.compact_logo.setPixmap(self.windowIcon().pixmap(QSize(32, 32), self.devicePixelRatioF()))
        self.compact_logo.hide()
        brand.addWidget(self.compact_logo)
        brand.addStretch()
        layout.addLayout(brand)
        scroll = QScrollArea()
        self.sidebar_scroll = scroll
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        nav = QWidget()
        nav.setObjectName("navContent")
        items = QVBoxLayout(nav)
        items.setContentsMargins(0, 0, 0, 0)
        items.setSpacing(4)
        self.sidebar_labels = [wordmark]
        self.navigation_buttons: dict[str, QPushButton] = {}
        navigation_group = QButtonGroup(sidebar)

        def navigation_button(title, name, action):
            current = name == "images"
            control = button(title, action, "nav")
            control.setIcon(navigation_icon(name, current=current))
            control.setIconSize(QSize(18, 18))
            control.setMinimumHeight(36)
            control.setAccessibleName(title)
            control.setToolTip(title)
            control.setCheckable(True)
            navigation_group.addButton(control)
            control.setChecked(current)
            self.navigation_buttons[name] = control
            return control

        self.nav_group_divider = separator()
        self.nav_group_divider.setObjectName("navRule")
        self.nav_group_divider.hide()
        groups = (
            (N_("ÇALIŞMA ALANLARI"), (
                (N_("Görseller"), "images", lambda: self._select_workspace("images")),
                (N_("Video ve ses"), "media", self.open_media),
                (N_("PDF ve belgeler"), "documents", self.open_pdf),
                (N_("Arşiv"), "archive", self.open_archive),
            )),
            (N_("YARDIMCI ARAÇLAR"), (
                (N_("Dönüştürme Tarifleri"), "recipes", self.open_recipes),
                (N_("Pano Görseli"), "clipboard", self.open_clipboard),
                (N_("Logo Paketi"), "logo_pack", self.open_logo_pack),
                (N_("Metadata Temizle"), "metadata", self.open_metadata),
                (N_("Oynatıcı"), "player", self.open_player),
                (N_("Ekran kaydı"), "capture", self.open_capture),
                (N_("Video indir"), "download", self.open_download),
                (N_("Disk aktar"), "disc", self.open_discs),
                (N_("Toplu yeniden adlandır"), "rename", self.open_rename),
                (N_("Metni seslendir"), "speech", self.open_speech),
            )),
        )
        for index, (caption, entries) in enumerate(groups):
            if index:
                items.addWidget(self.nav_group_divider)
            heading = label(tr(caption), "navCaption")
            heading.setContentsMargins(8, 10, 0, 6)
            items.addWidget(heading)
            self.sidebar_labels.append(heading)
            for title, name, action in entries:
                items.addWidget(navigation_button(tr(title), name, action))
        items.addStretch()
        scroll.setWidget(nav)
        layout.addWidget(scroll, 1)
        footer = QVBoxLayout()
        footer.setSpacing(8)
        divider = separator()
        divider.setObjectName("navRule")
        footer.addWidget(divider)
        self.settings_button = navigation_button(tr("Ayarlar"), "settings", self.open_settings)
        footer.addWidget(self.settings_button)
        version = label(tr("Sürüm {version}", version=__version__), "navVersion")
        version.setContentsMargins(8, 0, 0, 0)
        footer.addWidget(version)
        layout.addLayout(footer)
        self.sidebar_labels.append(version)
        return sidebar

    def _build_ui(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.sidebar = self._build_sidebar()
        outer.addWidget(self.sidebar)
        workspace = QWidget()
        outer.addWidget(workspace, 1)
        shell = QVBoxLayout(workspace)
        shell.setContentsMargins(20, 20, 20, 20)
        shell.setSpacing(16)
        heading = QVBoxLayout()
        heading.setSpacing(4)
        self.workspace_heading = workspace_title(tr("Görseller"))
        heading.addWidget(self.workspace_heading)
        self.workspace_hint = label(tr("Görselleri dönüştürün, boyutlandırın ve düzenleyin."), "small")
        heading.addWidget(self.workspace_hint)
        shell.addLayout(heading)
        self.workspace_stack = QStackedWidget()
        self.workspace_stack.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        shell.addWidget(self.workspace_stack, 1)
        images = QWidget()
        self.workspace_stack.addWidget(images)
        self.pages["images"] = images
        self._build_images(images)

    def _build_images(self, images: QWidget):
        shell = QVBoxLayout(images)
        shell.setContentsMargins(0, 0, 0, 0)

        columns = QHBoxLayout()
        columns.setSpacing(16)
        queue_card = QFrame()
        queue_card.setObjectName("card")
        self.queue_layout = QVBoxLayout(queue_card)
        queue = self.queue_layout
        queue.setContentsMargins(16, 16, 16, 16)
        queue.setSpacing(12)
        queue_heading = QHBoxLayout()
        queue_heading.addWidget(label(tr("Dosyalar"), "section"))
        self.count = label("", "count")
        queue_heading.addWidget(self.count)
        queue_heading.addStretch()
        self.sort_button = queue_sort_button(self.sort_files)
        queue_heading.addWidget(self.sort_button)
        self.queue_button = QPushButton(tr("Kuyruk"))
        queue_menu = QMenu(self.queue_button)
        self.save_plan_action = queue_menu.addAction(tr("Kuyruğu kaydet…"))
        self.save_plan_action.triggered.connect(self.save_queue)
        queue_menu.addAction(tr("Kuyruğu aç…"), self.load_queue)
        self.queue_button.setMenu(queue_menu)
        queue_heading.addWidget(self.queue_button)
        queue.addLayout(queue_heading)

        self.dropzone = DropZone()
        self.dropzone.files_dropped.connect(self.add_files)
        self.drop_layout = QVBoxLayout(self.dropzone)
        drop = self.drop_layout
        drop.setSpacing(10)
        drop.addStretch(1)
        self.drop_icon = UploadIcon()
        self.drop_title = label(tr("Görselleri buraya bırakın"), "dropTitle", True)
        self.drop_formats = label(tr("HEIC, JPG, PNG, WebP, AVIF, TIFF ve kamera RAW"), "small", True)
        drop.addWidget(self.drop_icon, alignment=Qt.AlignmentFlag.AlignCenter)
        for caption in (self.drop_title, self.drop_formats):
            caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
            drop.addWidget(caption)
        self.file_actions = QWidget()
        add_row = QHBoxLayout()
        self.file_actions.setLayout(add_row)
        add_row.setContentsMargins(0, 0, 0, 0)
        add_row.setSpacing(8)
        self.add_button = button(tr("Dosya ekle"), self.choose_files, "add")
        self.add_button.setToolTip(tr("Dosya ekle (Ctrl+O)"))
        self.folder_button = button(tr("Klasör ekle"), self.choose_folder)
        self.folder_button.setToolTip(tr("Klasörün doğrudan içindeki görseller eklenir; alt klasörler taranmaz."))
        add_row.addWidget(self.add_button)
        add_row.addWidget(self.folder_button)
        drop.addWidget(self.file_actions, alignment=Qt.AlignmentFlag.AlignCenter)
        drop.addStretch(1)
        queue.addWidget(self.dropzone, 1)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels([tr("Dosya adı"), tr("Boyut"), tr("Durum"), ""])
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(1, 68)
        self.table.setColumnWidth(2, 112)
        self.table.setColumnWidth(3, 34)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.cellDoubleClicked.connect(self.open_result)
        queue.addWidget(self.table, 1)
        self.clear_button = button(tr("Listeyi temizle"), self.clear_queue, "textButton")
        queue.addWidget(self.clear_button, alignment=Qt.AlignmentFlag.AlignRight)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(5)
        self.progress.setValue(0)
        self.progress.hide()
        queue.addWidget(self.progress)
        self.activity = QueueActivity()
        queue.addWidget(self.activity)
        self.notice = label("", "notice", True)
        self.notice.hide()
        queue.addWidget(self.notice)
        columns.addWidget(queue_card, 1)

        settings_card = QFrame()
        settings_card.setObjectName("card")
        settings_card.setFixedWidth(312)
        settings = QVBoxLayout(settings_card)
        settings.setContentsMargins(16, 16, 16, 16)
        settings.setSpacing(12)
        settings.addWidget(label(tr("Çıktı ayarları"), "section"))
        self.settings_body = QWidget()
        self.settings_body.setObjectName("settingsBody")
        body = QVBoxLayout(self.settings_body)
        body.setContentsMargins(0, 0, 3, 0)
        body.setSpacing(8)
        body.addWidget(label(tr("Biçim"), "fieldLabel"))
        self.format_group = QButtonGroup(self)
        formats = QGridLayout()
        formats.setSpacing(4)
        format_columns = 4
        for column in range(format_columns):
            formats.setColumnStretch(column, 1)
        for index, fmt in enumerate(OUTPUT_FORMATS):
            choice = QPushButton("WebP" if fmt == "WEBP" else fmt)
            choice.setObjectName("format")
            choice.setCursor(Qt.CursorShape.PointingHandCursor)
            choice.setCheckable(True)
            choice.setMinimumHeight(34)
            choice.setProperty("format", fmt)
            self.format_group.addButton(choice)
            formats.addWidget(choice, index // format_columns, index % format_columns)
            if index == 0:
                choice.setChecked(True)
        self.format_group.buttonClicked.connect(self.update_format)
        body.addLayout(formats)
        self.format_note = label("", "small", True)
        body.addWidget(self.format_note)
        body.addWidget(separator())
        self.quality_settings = QWidget()
        quality_layout = QVBoxLayout(self.quality_settings)
        quality_layout.setContentsMargins(0, 0, 0, 0)
        quality_layout.setSpacing(8)
        quality_row = QHBoxLayout()
        quality_row.addWidget(label(tr("Kalite"), "fieldLabel"))
        quality_row.addStretch()
        self.quality_value = label(tr("%{value}", value=90), "small")
        quality_row.addWidget(self.quality_value)
        quality_layout.addLayout(quality_row)
        self.quality_slider = QSlider(Qt.Orientation.Horizontal)
        self.quality_slider.setRange(1, 100)
        self.quality_slider.setValue(90)
        self.quality_slider.setAccessibleName(tr("Çıktı kalitesi"))
        self.quality_slider.setToolTip(tr("Daha yüksek kalite, daha büyük dosya boyutu"))
        self.quality_slider.valueChanged.connect(lambda value: self.quality_value.setText(tr("%{value}", value=value)))
        quality_layout.addWidget(self.quality_slider)
        size_limit = QHBoxLayout()
        size_limit.addWidget(label(tr("Boyut üst sınırı"), "fieldLabel"), 1)
        self.image_size_limit = QSpinBox()
        self.image_size_limit.setRange(0, 2_000_000)
        self.image_size_limit.setSuffix(" KiB")
        self.image_size_limit.setSpecialValueText(tr("Kapalı"))
        self.image_size_limit.setAccessibleName(tr("Görsel dosyası boyut üst sınırı"))
        size_limit.addWidget(self.image_size_limit)
        quality_layout.addLayout(size_limit)
        quality_layout.addWidget(separator())
        body.addWidget(self.quality_settings)

        self.svg_settings = QWidget()
        svg_layout = QVBoxLayout(self.svg_settings)
        svg_layout.setContentsMargins(0, 0, 0, 0)
        svg_layout.setSpacing(9)
        svg_layout.addWidget(label(tr("SVG yöntemi"), "fieldLabel"))
        self.svg_mode = QComboBox()
        self.svg_mode.setAccessibleName(tr("SVG dönüştürme yöntemi"))
        self.svg_mode.setMinimumHeight(36)
        self.svg_mode.addItem(tr("Birebir · PNG gömülü"), "exact")
        self.svg_mode.addItem(tr("Renkli vektör"), "color")
        self.svg_mode.addItem(tr("Siyah-beyaz vektör"), "mono")
        self.svg_mode.currentIndexChanged.connect(self.update_format)
        svg_layout.addWidget(self.svg_mode)
        self.svg_hint = label("", "small", True)
        svg_layout.addWidget(self.svg_hint)
        svg_layout.addWidget(separator())
        self.svg_settings.hide()
        body.addWidget(self.svg_settings)
        self.resize_section = QWidget()
        resize_section = QVBoxLayout(self.resize_section)
        resize_section.setContentsMargins(0, 0, 0, 0)
        resize_section.setSpacing(8)
        resize_section.addWidget(label(tr("Boyutlandırma"), "fieldLabel"))
        self.resize_mode = QComboBox()
        self.resize_mode.setAccessibleName(tr("Boyutlandırma yöntemi"))
        self.resize_mode.setMinimumHeight(36)
        self.resize_mode.addItem(tr("Orijinal boyut"), "original")
        self.resize_mode.addItem(tr("Piksel ile"), "pixels")
        self.resize_mode.addItem(tr("Yüzde ile"), "percent")
        resize_section.addWidget(self.resize_mode)

        self.resize_details = QWidget()
        resize_layout = QVBoxLayout(self.resize_details)
        resize_layout.setContentsMargins(0, 0, 0, 0)
        resize_layout.setSpacing(9)
        self.resize_values = QStackedWidget()
        pixel_page = QWidget()
        pixels = QGridLayout(pixel_page)
        pixels.setContentsMargins(0, 0, 0, 0)
        pixels.setHorizontalSpacing(8)
        pixels.addWidget(label(tr("Genişlik"), "small"), 0, 0)
        pixels.addWidget(label(tr("Yükseklik"), "small"), 0, 1)
        self.resize_width = QSpinBox()
        self.resize_height = QSpinBox()
        for control, name in ((self.resize_width, N_("Hedef genişlik")), (self.resize_height, N_("Hedef yükseklik"))):
            control.setRange(0, MAX_RESIZE_SIDE)
            control.setSpecialValueText(tr("Otomatik"))
            control.setSuffix(" px")
            control.setMinimumHeight(36)
            control.setMinimumWidth(86)
            control.setSizePolicy(QSizePolicy.Policy.Ignored, control.sizePolicy().verticalPolicy())
            control.setAccessibleName(tr(name))
        self.resize_width.setValue(1920)
        pixels.addWidget(self.resize_width, 1, 0)
        pixels.addWidget(self.resize_height, 1, 1)
        self.resize_values.addWidget(pixel_page)

        percent_page = QWidget()
        percent_layout = QVBoxLayout(percent_page)
        percent_layout.setContentsMargins(0, 0, 0, 0)
        percent_layout.setSpacing(4)
        percent_layout.addWidget(label(tr("Orijinal boyutun yüzdesi"), "small"))
        self.resize_percent = QSpinBox()
        self.resize_percent.setRange(1, 1000)
        self.resize_percent.setValue(50)
        self.resize_percent.setSuffix(" %")
        self.resize_percent.setMinimumHeight(36)
        self.resize_percent.setAccessibleName(tr("Boyut yüzdesi"))
        percent_layout.addWidget(self.resize_percent)
        self.resize_values.addWidget(percent_page)
        resize_layout.addWidget(self.resize_values)
        self.resize_aspect = QCheckBox(tr("En-boy oranını koru"))
        self.resize_aspect.setChecked(True)
        resize_layout.addWidget(self.resize_aspect)
        self.resize_no_upscale = QCheckBox(tr("Küçük görselleri büyütme"))
        self.resize_no_upscale.setChecked(True)
        resize_layout.addWidget(self.resize_no_upscale)
        self.resize_hint = label("", "small", True)
        resize_layout.addWidget(self.resize_hint)
        resize_section.addWidget(self.resize_details)
        self.resize_mode.currentIndexChanged.connect(self.update_resize)
        self.resize_aspect.toggled.connect(self.update_resize)
        self.resize_no_upscale.toggled.connect(self.update_resize)
        self.resize_percent.valueChanged.connect(self.update_resize)
        self.update_resize()
        resize_section.addWidget(separator())
        body.addWidget(self.resize_section)
        body.addWidget(label(tr("Döndürme ve aynalama"), "fieldLabel"))
        orientation_row = QHBoxLayout()
        self.rotation = QComboBox()
        self.rotation.setAccessibleName(tr("Döndürme açısı"))
        for angle, name in ((0, N_("Orijinal yön")), (90, N_("90° sağa")), (180, N_("180°")), (270, N_("90° sola"))):
            self.rotation.addItem(tr(name), angle)
        orientation_row.addWidget(self.rotation, 1)
        self.mirror = QComboBox()
        self.mirror.setAccessibleName(tr("Aynalama yönü"))
        for axis, name in (("none", N_("Aynalama yok")), ("horizontal", N_("Yatay")), ("vertical", N_("Dikey")), ("both", N_("Yatay ve dikey"))):
            self.mirror.addItem(tr(name), axis)
        orientation_row.addWidget(self.mirror, 1)
        body.addLayout(orientation_row)
        self.photo_button = button(tr("Görseli iyileştir…"), self.edit_photo)
        self.photo_button.setToolTip(tr("Ayarlar bu kuyruktaki görsellere uygulanır."))
        body.addWidget(self.photo_button)
        location_heading = QHBoxLayout()
        location_heading.addWidget(label(tr("Kayıt klasörü"), "fieldLabel"))
        location_heading.addStretch()
        self.reset_button = button(tr("Sıfırla"), self.reset_output, "textButton")
        self.reset_button.hide()
        location_heading.addWidget(self.reset_button)
        self.output_field = QLineEdit()
        self.output_field.setObjectName("outputField")
        self.output_field.setReadOnly(True)
        self.output_field.setMinimumHeight(34)
        self.output_field.setAccessibleName(tr("Çıktı klasörü"))
        self.output_field.setText(tr("Kaynak klasörü / Formatlas"))
        self.output_field.setToolTip(tr("Her kaynak dosyanın yanındaki Formatlas klasörüne kaydedilir."))
        output_buttons = QHBoxLayout()
        output_buttons.addWidget(self.output_field, 1)
        output_button = button(tr("Seç…"), self.choose_output)
        output_button.setAccessibleName(tr("Kayıt klasörü seç"))
        output_buttons.addWidget(output_button)
        self.metadata_section = QWidget()
        metadata_layout = QVBoxLayout(self.metadata_section)
        metadata_layout.setContentsMargins(0, 0, 0, 0)
        metadata_layout.setSpacing(10)
        metadata_layout.addWidget(separator())
        self.metadata_check = QCheckBox(tr("Çekim bilgilerini koru"))
        self.metadata_check.setToolTip(tr("EXIF bilgilerini, varsa çekim tarihi, kamera ve GPS konumunu korur."))
        metadata_layout.addWidget(self.metadata_check)
        body.addWidget(self.metadata_section)
        worker_settings = QHBoxLayout()
        worker_settings.addWidget(label(tr("Eşzamanlı iş sayısı"), "fieldLabel"), 1)
        self.parallel_jobs = parallel_jobs_control(self.queue_settings, "images/parallelJobs")
        worker_settings.addWidget(self.parallel_jobs)
        body.addLayout(worker_settings)
        completion_settings = QHBoxLayout()
        completion_settings.addWidget(label(tr("İşlem bitince"), "fieldLabel"), 1)
        self.queue_completion = QueueCompletion(self)
        completion_settings.addWidget(self.queue_completion)
        body.addLayout(completion_settings)
        body.addStretch()
        settings_scroll = QScrollArea()
        settings_scroll.setObjectName("settingsScroll")
        settings_scroll.setWidgetResizable(True)
        settings_scroll.setFrameShape(QFrame.Shape.NoFrame)
        settings_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        settings_scroll.setWidget(self.settings_body)
        settings.addWidget(settings_scroll, 1)
        settings.addWidget(separator())
        self.destination_settings = QWidget()
        destination = QVBoxLayout(self.destination_settings)
        destination.setContentsMargins(0, 0, 0, 0)
        destination.setSpacing(4)
        destination.addLayout(location_heading)
        destination.addLayout(output_buttons)
        settings.addWidget(self.destination_settings)
        self.convert_button = button(tr("Dönüştür"), self.start_conversion, "convert")
        settings.addWidget(self.convert_button)
        self.cancel_button = button(tr("İşlemi durdur"), self.cancel_conversion, "textButton")
        self.cancel_button.hide()
        settings.addWidget(self.cancel_button)
        self.open_button = button(tr("Çıktı klasörünü aç"), self.open_output)
        self.open_button.hide()
        settings.addWidget(self.open_button)
        columns.addWidget(settings_card)
        shell.addLayout(columns, 1)
        self.update_format()

    def resizeEvent(self, event: QResizeEvent):
        super().resizeEvent(event)
        if not hasattr(self, "sidebar"):
            return
        compact = event.size().width() < 1040
        if self.sidebar.property("compact") == compact:
            return
        self.sidebar.setProperty("compact", compact)
        self.sidebar.setFixedWidth(72 if compact else 222)
        inset = 10 if compact else 14
        self.sidebar.layout().setContentsMargins(inset, 22, inset, 16)
        self.nav_group_divider.setVisible(compact)
        self.compact_logo.setVisible(compact)
        for caption in self.sidebar_labels:
            caption.setVisible(not compact)
        for control in self.navigation_buttons.values():
            control.setText("" if compact else control.accessibleName())
            control.setProperty("compact", compact)
            control.style().unpolish(control)
            control.style().polish(control)
        QTimer.singleShot(0, self, self._show_current_navigation)

    def _show_current_navigation(self):
        if self.active_workspace != "settings":
            self.sidebar_scroll.ensureWidgetVisible(self.navigation_buttons[self.active_workspace], 0, 4)

    def _select_workspace(self, name: str):
        previous = self.active_workspace
        if previous != name:
            if previous == "player":
                cast("PlayerWindow", self.pages[previous]).player.pause()
            self.navigation_buttons[previous].setIcon(navigation_icon(previous))
        self.active_workspace = name
        page = self.pages[name]
        if name != "settings":
            self.queue_settings.setValue(LAST_WORKSPACE_SETTING, name)
        if name == "images":
            self.refresh_output_location()
        elif refresh_output := getattr(page, "refresh_output_location", None):
            refresh_output()
        self.workspace_stack.setCurrentWidget(page)
        control = self.navigation_buttons[name]
        control.setChecked(True)
        control.setIcon(navigation_icon(name, current=True))
        self._show_current_navigation()
        title = control.accessibleName()
        self.workspace_heading.setText(title)
        self.workspace_hint.setVisible(name == "images")

    def _open_workspace(self, name: str, create: Callable[[QWidget], Workspace]) -> Workspace:
        page = self.pages.get(name)
        if page is None:
            page = create(self.workspace_stack)
            page.setWindowFlags(Qt.WindowType.Widget)
            page.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
            page.setMinimumSize(0, 0)
            page.layout().setContentsMargins(0, 0, 0, 0)
            if name in ("capture", "download", "disc"):
                page.layout().setAlignment(Qt.AlignmentFlag.AlignTop)
            heading = page.findChild(QLabel, "workspace", Qt.FindChildOption.FindDirectChildrenOnly)
            if heading is not None:
                heading.hide()
            page.installEventFilter(self)
            self.workspace_stack.addWidget(page)
            self.pages[name] = page
        self._select_workspace(name)
        return cast(Workspace, page)

    def open_startup_workspace(self):
        name = self.queue_settings.value(START_WORKSPACE_SETTING, "images", type=str)
        if name == "last":
            name = self.queue_settings.value(LAST_WORKSPACE_SETTING, "images", type=str)
        if name == "settings" or name not in self.navigation_buttons:
            name = "images"
        self.navigation_buttons[name].click()

    def _paste_clipboard_image(self) -> bool:
        app = QCoreApplication.instance()
        image = app.clipboard().image() if app is not None else None
        if image is None or (image.isNull() and self.active_workspace != "clipboard"):
            return False
        self.open_clipboard().load_image(image)
        return True

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.KeyPress:
            if watched in self.pages.values() and event.matches(QKeySequence.StandardKey.Cancel):
                return True
            if (isinstance(watched, QWidget) and watched.window() is self
                    and self.centralWidget().isEnabled()
                    and event.matches(QKeySequence.StandardKey.Paste)):
                app = QCoreApplication.instance()
                focus = app.focusWidget() if app is not None else None
                editors = (QLineEdit, QPlainTextEdit, QTextEdit, QAbstractSpinBox)
                editing = any(isinstance(widget, editors) and not widget.isReadOnly()
                              for widget in (watched, focus))
                if not editing and self._paste_clipboard_image():
                    event.accept()
                    return True
        return super().eventFilter(watched, event)

    def open_media(self) -> MediaWindow:
        from .media_window import MediaWindow

        return self._open_workspace(
            "media", lambda parent: MediaWindow(parent, profile_settings=self.queue_settings, playback=self._play_in_workspace),
        )

    def open_player(self) -> PlayerWindow:
        from .player_window import PlayerWindow

        return self._open_workspace("player", lambda parent: PlayerWindow(parent, output_settings=self.queue_settings))

    def _play_in_workspace(self, source: Path):
        self.open_player().load(source)

    def open_archive(self):
        from .archive_window import ArchiveWindow

        self._open_workspace("archive", lambda parent: ArchiveWindow(parent, output_settings=self.queue_settings))

    def open_logo_pack(self):
        from .logo_pack_window import LogoPackWindow

        return self._open_workspace("logo_pack", lambda parent: LogoPackWindow(parent, output_settings=self.queue_settings))

    def open_metadata(self):
        from .metadata_window import MetadataWindow

        return self._open_workspace("metadata", lambda parent: MetadataWindow(parent, output_settings=self.queue_settings))

    def open_recipes(self):
        from .recipe_window import RecipeWindow

        return self._open_workspace("recipes", lambda parent: RecipeWindow(parent, self.queue_settings))

    def open_clipboard(self):
        from .clipboard_window import ClipboardWindow

        page = self._open_workspace("clipboard", lambda parent: ClipboardWindow(parent, self.queue_settings))
        if not page.busy:
            page.reload_recipes()
        return page

    def open_pdf(self):
        from .pdf_window import PdfWindow

        self._open_workspace("documents", lambda parent: PdfWindow(parent, output_settings=self.queue_settings))

    def open_capture(self):
        from .capture_window import CaptureWindow

        self._open_workspace("capture", lambda parent: CaptureWindow(parent, output_settings=self.queue_settings))

    def open_download(self):
        from .download_window import DownloadWindow

        self._open_workspace("download", lambda parent: DownloadWindow(parent, output_settings=self.queue_settings))

    def open_discs(self):
        from .optical_window import DiscWindow

        self._open_workspace("disc", lambda parent: DiscWindow(parent, output_settings=self.queue_settings))

    def open_rename(self):
        from .rename_window import RenameWindow

        self._open_workspace("rename", RenameWindow)

    def open_speech(self):
        from .speech_window import SpeechWindow

        self._open_workspace("speech", lambda parent: SpeechWindow(parent, output_settings=self.queue_settings))

    def _choose_workspace_files(self):
        if self.active_workspace == "images":
            self.choose_files()
            return
        page = self.workspace_stack.currentWidget()
        choose = getattr(page, "choose_files", None) or getattr(page, "choose_file", None)
        if choose is not None:
            choose()

    def choose_files(self):
        if self.busy:
            return
        extensions = " ".join(f"*{ext}" for ext in sorted(SUPPORTED_EXTENSIONS))
        names, _ = QFileDialog.getOpenFileNames(
            self, tr("Görselleri seçin"), "",
            tr("Görseller ({extensions});;Tüm dosyalar (*)", extensions=extensions),
        )
        self.add_files([Path(name) for name in names])

    def choose_folder(self):
        directory = QFileDialog.getExistingDirectory(self, tr("Görsel klasörünü seçin"))
        if directory:
            self.add_files([Path(directory)])

    def add_files(self, paths: list[Path]):
        if self.busy or not paths:
            return
        try:
            files, ignored = collect_files(paths)
        except OSError as error:
            self.show_notice(tr("Klasör okunamadı: {error}", error=error))
            return
        existing = {entry.source for entry in self.entries}
        additions = [path for path in files if path not in existing]
        self.entries.extend(QueueEntry(path) for path in additions)
        if ignored:
            self.show_notice(trn("{count} desteklenmeyen öğe atlandı.", ignored))
        elif not files:
            self.show_notice(tr("Desteklenen görsel bulunamadı."))
        elif not additions:
            self.show_notice(tr("Seçilen dosyalar zaten listede."))
        else:
            self.show_notice("")
        self._refresh()

    def show_notice(self, message: str):
        self.notice.setText(message)
        self.notice.setVisible(bool(message))

    def open_settings(self):
        from .settings_window import SettingsPage

        workspaces = {key: control.accessibleName() for key, control in self.navigation_buttons.items() if key != "settings"}
        page = self._open_workspace(
            "settings",
            lambda parent: SettingsPage(
                parent, self.queue_settings, workspaces, self._change_theme_mode, self.updates, self._change_language_mode,
            ),
        )
        page.refresh_windows_integrations()

    def _change_language_mode(self, mode: str):
        self.queue_settings.setValue(LANGUAGE_SETTING, mode)
        if set_language(resolve_language(mode)):
            self.retranslate_all()
            if sys.platform == "win32":
                try:
                    if explorer_menu_enabled():
                        set_current_explorer_menu(True)
                except OSError:
                    pass

    def retranslate_all(self):
        self.updates.retranslate()
        app = QCoreApplication.instance()
        roots = app.topLevelWidgets() if app is not None and hasattr(app, "topLevelWidgets") else [self]
        if self not in roots:
            roots = [self, *roots]
        retranslate_widgets(roots)

    def retranslate_ui(self):
        compact = bool(self.sidebar.property("compact"))
        for control in self.navigation_buttons.values():
            control.setText("" if compact else control.accessibleName())
        self.workspace_heading.setText(self.navigation_buttons[self.active_workspace].accessibleName())
        self.refresh_output_location()
        self.update_format()
        self.update_resize()
        self.update_photo_button()
        for row in range(len(self.entries)):
            self._update_queue_status(row)
        self._update_queue_actions()
        self.count.setText(trn("{count} dosya", len(self.entries)))

    def _change_theme_mode(self, mode: str):
        self.queue_settings.setValue(THEME_SETTING, mode)
        set_theme_mode(QCoreApplication.instance(), mode)
        self._refresh_theme_colors()

    def _system_theme_changed(self):
        app = QCoreApplication.instance()
        if app.property("themeMode") == "system":
            dark = app.styleHints().colorScheme() == Qt.ColorScheme.Dark
            if dark != amoled_enabled():
                set_theme(app, dark)
                self._refresh_theme_colors()

    def _refresh_theme_colors(self):
        self.drop_icon.update()
        self._color_queue()

    def _color_queue(self):
        colors = theme_colors()
        for row, entry in enumerate(self.entries):
            self.table.item(row, 1).setForeground(QColor(colors["MUTED"]))
            self._style_queue_status(self.table.item(row, 2), entry.status, colors)

    def _style_queue_status(self, item, state, colors):
        item.setForeground(QColor(colors[STATUS_ROLES.get(state, "MUTED")]))
        font = item.font()
        font.setBold(state == "Hata")
        item.setFont(font)

    def _update_queue_status(self, row: int):
        entry = self.entries[row]
        status = self.table.item(row, 2)
        status.setText(tr(entry.status))
        tooltip = entry.error
        if entry.result:
            result = entry.result
            tooltip = f"{result.destination}\n{result.width} × {result.height} px"
            tooltip += f"\n{readable_size(result.source_bytes)} → {readable_size(result.output_bytes)}"
            if result.applied_quality is not None:
                tooltip += tr(" · Kalite %{quality}", quality=result.applied_quality)
            if result.animation_preserved:
                tooltip += "\n" + tr("Animasyon korundu.")
            elif result.multiple_frames:
                tooltip += "\n" + tr("Çok kareli dosyanın ana/ilk görseli dönüştürüldü.")
        status.setToolTip(tooltip)
        self._style_queue_status(status, entry.status, theme_colors())

    def _refresh(self):
        has_files = bool(self.entries)
        self.count.setText(trn("{count} dosya", len(self.entries)))
        self.count.setVisible(has_files)
        self.clear_button.setVisible(has_files)
        self.sort_button.setVisible(len(self.entries) > 1)
        self.table.setVisible(has_files)
        self.dropzone.set_compact(has_files)
        self.queue_layout.setStretchFactor(self.dropzone, 0 if has_files else 1)
        margin = 0 if has_files else 16
        self.drop_layout.setContentsMargins(margin, margin, margin, margin)
        alignment = Qt.AlignmentFlag.AlignLeft if has_files else Qt.AlignmentFlag.AlignCenter
        self.drop_layout.setAlignment(self.file_actions, alignment)
        self.drop_layout.setStretch(0, 0 if has_files else 1)
        self.drop_layout.setStretch(self.drop_layout.count() - 1, 0 if has_files else 1)
        for widget in (self.drop_icon, self.drop_title, self.drop_formats):
            widget.setVisible(not has_files)
        self.table.setRowCount(len(self.entries))
        for row, entry in enumerate(self.entries):
            self.table.setRowHeight(row, 46)
            name = QTableWidgetItem(entry.source.name)
            name.setToolTip(str(entry.source))
            self.table.setItem(row, 0, name)
            try:
                size = readable_size(entry.source.stat().st_size)
            except OSError:
                size = "—"
            self.table.setItem(row, 1, QTableWidgetItem(size))
            self.table.setItem(row, 2, QTableWidgetItem())
            self._update_queue_status(row)
            remove = button("×", lambda checked=False, path=entry.source: self.remove_file(path), "remove")
            remove.setFixedSize(28, 28)
            remove.setToolTip(tr("Listeden çıkar"))
            remove.setAccessibleName(tr("{name} dosyasını listeden çıkar", name=entry.source.name))
            self.table.setCellWidget(row, 3, remove)
        colors = theme_colors()
        for row in range(self.table.rowCount()):
            self.table.item(row, 1).setForeground(QColor(colors["MUTED"]))
        self._update_queue_actions()

    def _update_queue_actions(self):
        has_files = bool(self.entries)
        self.clear_button.setEnabled(has_files and not self.busy)
        self.sort_button.setEnabled(not self.busy)
        self.queue_button.setEnabled(not self.busy)
        self.save_plan_action.setEnabled(has_files)
        for row in range(self.table.rowCount()):
            self.table.cellWidget(row, 3).setEnabled(not self.busy)
        if self.busy:
            self.convert_button.setEnabled(False)
            self.convert_button.setText(tr("Dönüştürülüyor…"))
            return
        pending = sum(entry.status in ("Hazır", "Hata") for entry in self.entries)
        self.convert_button.setEnabled(bool(pending))
        self.convert_button.setText(trn("{count} dosyayı dönüştür", pending) if pending else tr("Dönüştür"))

    def remove_file(self, path: Path):
        if not self.busy:
            self.entries = [entry for entry in self.entries if entry.source != path]
            if not self.entries:
                self.show_notice("")
            self._refresh()
            self.open_button.setVisible(any(entry.result for entry in self.entries))

    def sort_files(self, mode: str):
        if self.busy or len(self.entries) < 2:
            return
        current = self.table.currentRow()
        selected = self.entries[current] if current >= 0 else None
        self.entries.sort(key=lambda entry: queue_order(entry.source, mode))
        self._refresh()
        if selected is not None:
            self.table.selectRow(self.entries.index(selected))

    def clear_queue(self):
        if self.busy:
            return
        self.entries.clear()
        self.progress.setValue(0)
        self.open_button.hide()
        self.show_notice("")
        self._refresh()

    def save_queue(self):
        if self.busy or not self.entries:
            return
        try:
            options = replace(self.conversion_options(), output_dir=self.output_dir)
            if destination := choose_queue_file(self, save=True):
                save_image_plan(destination, [entry.source for entry in self.entries], options)
                self.show_notice(tr("Kuyruk kaydedildi. {name}", name=destination.name))
        except (OSError, ValueError) as error:
            self.show_notice(str(error))

    def load_queue(self):
        if self.busy:
            return
        document = choose_queue_file(self, save=False)
        if document is None:
            return
        try:
            paths, options = load_image_plan(document)
            limit = options.max_output_bytes or 0
            if limit % 1024 or limit // 1024 > self.image_size_limit.maximum():
                raise ValueError(tr("Kuyruktaki boyut sınırı bu sürümde açılamıyor."))
            existing = [path for path in paths if path.is_file()]
            files, unsupported = collect_files(existing)
        except (OSError, ValueError) as error:
            self.show_notice(str(error))
            return
        if not files:
            self.show_notice(tr("Kuyruktaki görseller bulunamadı."))
            return
        self.restore_conversion_options(options)
        self.entries = [QueueEntry(path) for path in files]
        self.queue_completion.setCurrentIndex(0)
        self.progress.setValue(0)
        self.open_button.hide()
        self._refresh()
        missing = len(paths) - len(existing) + unsupported
        message = trn("Kuyruk açıldı. {count} dosya hazır.", len(files))
        if missing:
            message = tr("{summary} {skipped}", summary=message, skipped=trn("{count} dosya atlandı.", missing))
        self.show_notice(message)

    def update_format(self):
        output_format = self.format_group.checkedButton().property("format")
        is_svg = output_format == "SVG"
        is_ico = output_format == "ICO"
        svg_mode = self.svg_mode.currentData()
        uses_quality = output_format in QUALITY_FORMATS
        supports_exif = output_format not in NO_EXIF_FORMATS and (not is_svg or svg_mode == "exact")
        self.quality_settings.setVisible(uses_quality)
        self.quality_slider.setEnabled(uses_quality)
        self.quality_value.setText(tr("%{value}", value=self.quality_slider.value()) if uses_quality else tr("Kayıpsız"))
        self.svg_settings.setVisible(is_svg)
        self.photo_button.setVisible(not is_svg)
        self.resize_section.setVisible(not is_ico)
        self.metadata_section.setVisible(supports_exif)
        self.metadata_check.setEnabled(supports_exif)
        notes = {
            "SVG": tr("Kaynak dosya PNG olmalı."),
            "BMP": tr("Saydam alanlar beyaz zeminle doldurulur."),
            "ICO": tr("16–256 px aralığında 7 simge boyutu tek dosyada."),
        }
        note = notes.get(output_format, "")
        self.format_note.setText(note)
        self.format_note.setVisible(bool(note))
        hints = {
            "exact": tr("Birebir görünüm için orijinal boyutu seçin."),
            "color": tr("Düzenlenebilir yollar üretir. Görünüm değişebilir."),
            "mono": tr("Siyah vektör yolları üretir. Açık alanlar saydam kalır."),
        }
        self.svg_hint.setText(hints[svg_mode])

    def edit_photo(self):
        from PySide6.QtWidgets import QDialog

        from .photo_window import PhotoWindow

        row = self.table.currentRow()
        source = self.entries[max(0, row)].source if self.entries else None
        orientation = ConversionOptions(rotation=self.rotation.currentData(), mirror=self.mirror.currentData()).orientation
        dialog = PhotoWindow(self, source, orientation, self.photo_adjustments)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.photo_adjustments = dialog.options()
            self.update_photo_button()
        dialog.deleteLater()

    def update_photo_button(self):
        active = self.photo_adjustments != PhotoAdjustments()
        self.photo_button.setText(tr("Görseli iyileştir · Açık") if active else tr("Görseli iyileştir…"))

    def update_resize(self):
        mode = self.resize_mode.currentData()
        self.resize_details.setVisible(mode != "original")
        self.resize_values.setCurrentIndex(1 if mode == "percent" else 0)
        self.resize_aspect.setVisible(mode == "pixels")
        if mode == "percent":
            capped = self.resize_no_upscale.isChecked() and self.resize_percent.value() > 100
            hint = tr("Büyütme kapalı olduğu için orijinal boyut korunur.") if capped else ""
        elif self.resize_aspect.isChecked():
            hint = tr("Otomatik ölçü için 0 girin.")
        else:
            hint = tr("İki ölçüyü de girin. En-boy oranı değişebilir.")
        self.resize_hint.setText(hint)
        self.resize_hint.setVisible(bool(hint))

    def selected_resize_options(self) -> ResizeOptions:
        if self.format_group.checkedButton().property("format") == "ICO":
            return ResizeOptions()
        return ResizeOptions(
            mode=self.resize_mode.currentData(),
            width=self.resize_width.value() or None,
            height=self.resize_height.value() or None,
            percent=self.resize_percent.value(),
            keep_aspect_ratio=self.resize_aspect.isChecked(),
            prevent_upscale=self.resize_no_upscale.isChecked(),
        )

    def choose_output(self):
        directory = QFileDialog.getExistingDirectory(self, tr("Çıktı klasörünü seçin"), str(self._effective_output_directory() or ""))
        if directory:
            self.set_output_directory(Path(directory))

    def reset_output(self):
        self.set_output_directory(None)

    def set_output_directory(self, directory: Path | None):
        self.output_dir = directory
        self.refresh_output_location()

    def _effective_output_directory(self) -> Path | None:
        return self.output_dir or default_output_directory(self.queue_settings)

    def refresh_output_location(self):
        directory = self._effective_output_directory()
        self.output_field.setText(str(directory) if directory else tr("Kaynak klasörü / Formatlas"))
        self.output_field.setCursorPosition(0)
        self.output_field.setToolTip(str(directory) if directory else
                                     tr("Her kaynak dosyanın yanındaki Formatlas klasörüne kaydedilir."))
        self.reset_button.setVisible(self.output_dir is not None)

    def conversion_options(self) -> ConversionOptions:
        output_format = self.format_group.checkedButton().property("format")
        return ConversionOptions(
            output_format=output_format,
            output_dir=self._effective_output_directory(),
            quality=self.quality_slider.value(),
            keep_metadata=self.metadata_check.isEnabled() and self.metadata_check.isChecked(),
            resize=self.selected_resize_options(),
            svg_mode=self.svg_mode.currentData(),
            rotation=self.rotation.currentData(),
            mirror=self.mirror.currentData(),
            max_output_bytes=(self.image_size_limit.value() * 1024 or None) if self.quality_slider.isEnabled() else None,
            adjustments=self.photo_adjustments if output_format != "SVG" else PhotoAdjustments(),
        )

    def restore_conversion_options(self, options: ConversionOptions):
        target = next(button for button in self.format_group.buttons() if button.property("format") == options.output_format)
        target.setChecked(True)
        self.quality_slider.setValue(options.quality)
        self.metadata_check.setChecked(options.keep_metadata)
        self.resize_mode.setCurrentIndex(self.resize_mode.findData(options.resize.mode))
        self.resize_width.setValue(options.resize.width or 0)
        self.resize_height.setValue(options.resize.height or 0)
        self.resize_percent.setValue(options.resize.percent)
        self.resize_aspect.setChecked(options.resize.keep_aspect_ratio)
        self.resize_no_upscale.setChecked(options.resize.prevent_upscale)
        self.svg_mode.setCurrentIndex(self.svg_mode.findData(options.svg_mode))
        self.rotation.setCurrentIndex(self.rotation.findData(options.rotation))
        self.mirror.setCurrentIndex(self.mirror.findData(options.mirror))
        self.image_size_limit.setValue((options.max_output_bytes or 0) // 1024)
        self.photo_adjustments = options.adjustments
        self.set_output_directory(options.output_dir)
        self.update_photo_button()
        self.update_format()
        self.update_resize()

    def start_conversion(self):
        if self.busy:
            return
        jobs = [(index, entry.source) for index, entry in enumerate(self.entries) if entry.status in ("Hazır", "Hata")]
        if not jobs:
            return
        try:
            options = self.conversion_options()
        except ValueError as error:
            self.show_notice(str(error))
            return
        self.queue_completion.begin()
        self.batch_total = len(jobs)
        self.batch_completed = self.batch_failed = 0
        self.progress.setRange(0, self.batch_total)
        self.progress.setValue(0)
        self.progress.show()
        self.activity.start()
        self.worker = ConversionThread(jobs, options, workers=self.parallel_jobs.value())
        self.worker.item_started.connect(self._started)
        self.worker.item_succeeded.connect(self._succeeded)
        self.worker.item_failed.connect(self._failed)
        self.worker.finished.connect(self._finished)
        self.settings_body.setEnabled(False)
        self.destination_settings.setEnabled(False)
        self.dropzone.setEnabled(False)
        self.cancel_button.show()
        self.cancel_button.setEnabled(True)
        self.cancel_button.setText(tr("İşlemi durdur"))
        self.open_button.hide()
        self.show_notice(tr("Dönüştürülüyor…"))
        self._update_queue_actions()
        self.worker.start()

    def _started(self, index: int):
        entry = self.entries[index]
        entry.status = "İşleniyor"
        entry.error = ""
        if self.worker is not None and not self.worker.cancelled():
            self.show_notice(tr("Dönüştürülüyor: {name}", name=entry.source.name))
        self._update_queue_status(index)

    def _succeeded(self, index: int, result: ConversionResult):
        self.entries[index].status = "Tamamlandı"
        self.entries[index].result = result
        self.batch_completed += 1
        self._advance(index)

    def _failed(self, index: int, error: str):
        self.entries[index].status = "Hata"
        self.entries[index].error = error
        self.batch_failed += 1
        self._advance(index)

    def _advance(self, index: int):
        self.progress.setValue(self.batch_completed + self.batch_failed)
        self._update_queue_status(index)

    def _finished(self):
        cancelled = self.worker.cancelled()
        self.worker.deleteLater()
        self.worker = None
        self.settings_body.setEnabled(True)
        self.destination_settings.setEnabled(True)
        self.update_format()
        self.dropzone.setEnabled(True)
        self.cancel_button.hide()
        self.progress.hide()
        self.activity.stop()
        self.open_button.setVisible(any(entry.result for entry in self.entries))
        summary = trn("{count} dosya dönüştürüldü.", self.batch_completed)
        if self.batch_failed:
            summary = tr("{summary} {failed}", summary=summary, failed=trn("{count} dosyada hata var.", self.batch_failed))
        remaining = self.batch_total - self.batch_completed - self.batch_failed
        notice = tr("İşlem durduruldu. {summary}", summary=summary) if cancelled and remaining else summary
        self.show_notice(notice)
        self._update_queue_actions()
        self.queue_completion.complete(
            summary, cancelled=cancelled or self.close_when_finished,
            all_succeeded=self.batch_completed == self.batch_total,
        )
        if self.close_when_finished:
            self.close()

    def cancel_conversion(self):
        if self.worker:
            self.worker.requestInterruption()
            self.cancel_button.setEnabled(False)
            self.cancel_button.setText(tr("Durduruluyor…"))
            self.show_notice(tr("Çalışan dosyalar tamamlanınca durdurulacak."))

    def open_output(self):
        for entry in reversed(self.entries):
            if entry.result:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(entry.result.destination.parent)))
                break

    def open_result(self, row: int, column: int):
        entry = self.entries[row]
        if entry.error:
            self.show_notice(f"{entry.source.name}: {entry.error}")
        elif entry.result:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(entry.result.destination.parent)))

    def dragEnterEvent(self, event):
        if self.active_workspace == "images" and not self.busy and event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        if self.active_workspace == "images" and not self.busy:
            self.add_files([Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()])
            event.acceptProposedAction()

    def _busy_pages(self) -> list[QWidget]:
        return [page for page in self.pages.values()
                if getattr(page, "worker", None) is not None or getattr(page, "voice_worker", None) is not None]

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and self.isMinimized():
            # Let Windows finish the minimize transition before removing the taskbar button.
            QTimer.singleShot(0, self, self._minimize_to_tray)

    def _minimize_to_tray(self):
        if self.isMinimized() and not self.close_timer.isActive() and QSystemTrayIcon.isSystemTrayAvailable():
            self.tray_icon.show()
            self.hide()

    def _tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self._restore_window()

    def _restore_window(self):
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def handle_launch(self, arguments: list[str]):
        self._restore_window()
        if not arguments:
            return
        flag = arguments[0]
        if flag == CONVERT_FLAG:
            self.open_media().add_paths([Path(arg) for arg in arguments[1:]])
        elif flag == RECIPE_FLAG:
            recipe = self.open_recipes()
            if recipe.busy or recipe.files:
                recipe.status.setText(tr("Yeni tarif için önce mevcut tarif kuyruğunu temizleyin."))
                return
            recipe.load_explorer_selection()
            recipe.add_paths([Path(arg) for arg in arguments[1:]])
            QTimer.singleShot(0, recipe, recipe.start)
        else:
            self._select_workspace("images")
            self.add_files([Path(arg) for arg in arguments])

    def _finish_close(self):
        if not self.busy and not self._busy_pages() and not self.updates.busy:
            self.close()

    def closeEvent(self, event: QCloseEvent):
        busy_pages = self._busy_pages()
        self.updates.stop()
        if not self.busy and not busy_pages and not self.updates.busy:
            self.close_timer.stop()
            self.tray_icon.hide()
            if app := QCoreApplication.instance():
                app.removeEventFilter(self)
            event.accept()
            return
        event.ignore()
        if self.close_timer.isActive():
            return
        self.close_timer.start()
        self.centralWidget().setEnabled(False)
        self.workspace_hint.setText(tr("Çalışan işlemler tamamlanınca Formatlas kapanacak."))
        self.workspace_hint.show()
        if self.busy:
            self.close_when_finished = True
            self.cancel_conversion()
        for page in busy_pages:
            page.close()


def _prune_previous_updates():
    # Only run after the new primary window (or tray) has started successfully.
    import subprocess
    helper = Path(__file__).resolve().parents[1] / "FormatlasMaintenance.exe"
    if helper.is_file():
        try:
            subprocess.Popen([str(helper), "prune", __version__], creationflags=subprocess.CREATE_NO_WINDOW)
        except OSError:
            pass  # A locked update can be retried at the next successful launch.


def main() -> int:
    flag = sys.argv[1] if len(sys.argv) > 1 else None
    explorer_launch = flag in (CONVERT_FLAG, RECIPE_FLAG)
    app = QApplication(sys.argv[:1] if explorer_launch else sys.argv)
    app.setApplicationName("Formatlas")
    app.setOrganizationName("Formatlas")
    app.setApplicationVersion(__version__)
    settings = QSettings("Formatlas", "Formatlas")
    apply_language(settings)
    server = None
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        from .instance import LaunchServer

        try:
            server = LaunchServer()
            arguments = sys.argv[1:]
            if explorer_launch:
                arguments = [flag, *(str(Path(arg).absolute()) for arg in arguments[1:])]
            else:
                arguments = [str(Path(arg).absolute()) for arg in arguments]
            if not server.start_or_forward(arguments):
                return 0
        except OSError as error:
            QMessageBox.warning(None, "Formatlas", str(error))
            return 1
    apply_theme(app, settings)
    wheel_filter = FormWheelFilter(app)
    app.installEventFilter(wheel_filter)
    window = MainWindow()
    window.destroyed.connect(app.quit)
    if server is not None:
        server.requested.connect(window.handle_launch)
    if flag == CONVERT_FLAG:
        window.open_media().add_paths([Path(arg) for arg in sys.argv[2:]])
    elif flag is None:
        window.open_startup_workspace()
    elif not explorer_launch:
        window.navigation_buttons["images"].click()
    if flag is None and window.queue_settings.value(START_MINIMIZED_SETTING, False, type=bool):
        window.showMinimized()
    else:
        window.show()
    if flag == RECIPE_FLAG:
        recipe = window.open_recipes()
        recipe.load_explorer_selection()
        recipe.add_paths([Path(arg) for arg in sys.argv[2:]])
        QTimer.singleShot(0, recipe.start)
    elif not explorer_launch and len(sys.argv) > 1:
        window.add_files([Path(arg) for arg in sys.argv[1:]])
    updates = window.updates
    updates.finish_legacy_upgrade()
    updates.start_automatic_checks()
    if server is not None:
        QTimer.singleShot(1500, window, _prune_previous_updates)
    result = app.exec()
    if result == 0 and updates.installer:
        from .updates import UpdateError, hand_off_installer
        try:
            hand_off_installer(*updates.installer, relaunch=updates.relaunch)
        except (UpdateError, OSError) as error:
            QMessageBox.warning(None, "Formatlas", tr("Windows güncellemesi başlatılamadı. {error}", error=error))
    return result


if __name__ == "__main__":
    raise SystemExit(main())
