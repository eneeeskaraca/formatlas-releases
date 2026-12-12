"""Video and audio conversion workspace."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from threading import Lock
from typing import Callable

from PySide6.QtCore import QSettings, QSignalBlocker, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QColorDialog, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QListWidget, QMenu, QProgressBar, QPushButton, QScrollArea, QSpinBox, QTableWidget, QVBoxLayout, QWidget,
)

from .converter import SUPPORTED_EXTENSIONS
from .i18n import N_, tc, tr, trn
from .media import (
    BATCH_OPERATIONS, JOIN_COPY_FORMATS, MEDIA_INPUTS, MEDIA_OPERATIONS, MediaCancelled, MediaError, MediaOptions,
    background_music_choices, media_formats, media_inputs, media_tool, process_media,
)
from .media_encoding import (
    AUDIO_CODEC_LABELS, AUDIO_CODECS, AUDIO_FORMATS, CODEC_LABELS, DEVICE_PROFILES, FRAME_MODES, HARDWARE_BACKENDS,
    QUALITY_OPTIONS, VIDEO_CODECS, VIDEO_FORMATS,
    SAMPLE_FORMAT_LABELS, STREAM_COPY_OPERATIONS, EncodingOptions, audio_adjustments, audio_sample_formats, hardware_backends,
)
from .media_effects import (
    AREA_EFFECTS, MUSIC_OPERATIONS, SUBTITLE_ENCODERS, SUBTITLE_FORMATS, WATERMARK_EXTENSIONS, WATERMARK_POSITIONS,
    MusicOptions, SubtitleOptions, WatermarkOptions,
)
from .media_edit_panel import MediaEditPanel
from .media_filters import EDITABLE_OPERATIONS, EditOptions
from .media_hls import HLS_FORMAT, HLS_SEGMENT_SECONDS
from .media_pictures import FrameExportOptions, IntroOptions, PictureVideoOptions, is_join_picture
from .media_plan import MediaPlan, load_media_plan, save_media_plan
from .media_profiles import OutputProfile
from .media_tags import EDITABLE_TAGS, MediaTagOptions
from .media_tracks import (
    AUDIO_SELECTION_OPERATIONS, MULTI_AUDIO_FORMATS, SUBTITLE_OUTPUTS, SUBTITLE_RETENTION_OPERATIONS, TRACK_LABELS, TrackOptions,
)
from .midi import MIDI_INPUTS, MIDI_OPERATIONS, SOUND_BANKS
from .output_preferences import default_output_directory
from .queue_activity import QueueActivity
from .queue_completion import QueueCompletion
from .queue_tools import QueueThread, choose_queue_file, natural_name, parallel_jobs_control, queue_order, queue_sort_button
from .ui import workspace_title

_NATIVE_OPERATIONS = frozenset({"streams", "tags", "cover"})
_NO_ENCODING_OPERATIONS = STREAM_COPY_OPERATIONS | _NATIVE_OPERATIONS | {"frames", "separate"}
_OPERATION_HINTS = {
    "convert": N_("Videodan ses çıkarmak için MP3, WAV veya başka bir ses biçimi seçin."),
    "fasttrim": N_("Akışlar yeniden kodlanmaz. Kesim zamanları ana kareye veya ses paketi sınırına kayabilir."),
    "frames": N_("Tek kare ya da bir dizi kareyi görsel dosyası olarak kaydedin."),
    "streams": N_("Seçilen görüntü, ses ve altyazı kanalları ayrı dosyalara yazılır."),
    "tags": N_("Doldurduğunuz alanlar yeni kopyaya yazılır. Boş alanlardaki etiketler korunur."),
    "cover": N_("Dosyadaki kapak görselleri ayrı kaydedilir."),
    "separate": N_("Vokal ve eşlik çevrimdışı ayrılır ve aynı klasöre kaydedilir."),
    "slideshow": N_("Görseller videoya listedeki sırayla eklenir."),
    "join": N_("Video çıktısında fotoğraflar ve videolar listedeki sırayla birleştirilir."),
    "mix": N_("Sesler aynı anda çalacak şekilde birleştirilir."),
    "mux": N_("İlk sıraya video veya fotoğrafı, ikinci sıraya ses dosyasını koyun."),
    "crop": N_("Kırpılacak dikdörtgeni görüntünün sol üst köşesinden ölçün."),
    "delogo": N_("Logo alanını seçin. Alan, çevresindeki piksellerle doldurulur."),
    "blur": N_("Bulanıklaştırılacak bölgeleri piksel cinsinden girin."),
    "watermark": N_("Görselin genişliği videonun genişliğine oranlanır."),
    "recover": N_("Okunabilen ses ve görüntü akışları yeni dosyaya aktarılır."),
}

class MediaThread(QueueThread):
    started_files = Signal(list)
    completed = Signal(list, list, list)
    progress = Signal(int)

    def __init__(
        self, paths: list[Path], options: list[MediaOptions], default_output: bool,
        track_choices: dict[Path, tuple[int, ...]] | None = None, *, workers: int = 1,
    ):
        super().__init__(workers)
        self.paths = paths
        self.options = options
        self.default_output = default_output
        self.track_choices = track_choices or {}

    def run(self):
        operation = self.options[0].operation
        groups = [[index] for index in range(len(self.paths))] if operation in BATCH_OPERATIONS else [list(range(len(self.paths)))]
        folders = {option.music.source for option in self.options if option.music and option.music.random_folder}
        try:
            music_by_folder = {
                folder: background_music_choices(folder, len(groups), cancelled=self.cancelled) for folder in folders
            }
        except MediaCancelled:
            return
        except (MediaError, OSError) as error:
            for group in groups:
                self.completed.emit(group, [], [str(error)])
            return
        total = len(groups) * len(self.options)
        scores = [0.0] * total
        reported = 0.0
        lock = Lock()

        def report(job: int, value: float):
            nonlocal reported
            with lock:
                latest = max(scores[job], min(value, 1.0))
                reported += latest - scores[job]
                scores[job] = latest
                self.progress.emit(round(100 * reported / total))

        def process(item):
            position, group = item
            if self.cancelled():
                return
            self.started_files.emit(group)
            sources = [self.paths[row] for row in group]
            outputs, failures = [], []
            for index, specification in enumerate(self.options):
                if self.cancelled():
                    break
                job = position * len(self.options) + index
                options = replace(specification, output_dir=sources[0].parent / "Formatlas") if self.default_output else specification
                try:
                    if operation == "streams" and (indices := self.track_choices.get(sources[0])):
                        options = replace(options, tracks=replace(options.tracks, extract_indices=indices))
                    if options.music and options.music.random_folder:
                        selection = music_by_folder[options.music.source][position]
                        options = replace(options, music=replace(options.music, source=selection, random_folder=False))
                    outputs.extend(process_media(
                        sources, options, cancelled=self.cancelled,
                        progress=lambda fraction: report(job, fraction),
                    ))
                except MediaCancelled:
                    break
                except (MediaError, OSError) as error:
                    name = options.output_label
                    failures.append(f"{name} · {error}" if name else str(error))
                except Exception as error:
                    failures.append(tr("Beklenmeyen hata ({error_type}): {error}", error_type=type(error).__name__, error=error))
                report(job, 1)
            if outputs or failures:
                self.completed.emit(group, outputs, failures)

        self.run_queue(list(enumerate(groups)), process)


def _label(message: str, role: str = "", wrap: bool = False) -> QLabel:
    widget = QLabel(message)
    widget.setObjectName(role)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(wrap)
    return widget


def _set_choice(control: QComboBox, value):
    control.setCurrentIndex(max(0, control.findData(value)))


def _button(message, action, role="") -> QPushButton:
    button = QPushButton(message)
    button.setObjectName(role)
    button.clicked.connect(action)
    return button


def _number(maximum: int, suffix: str, default_label: str | None = None) -> QSpinBox:
    widget = QSpinBox()
    widget.setRange(0, maximum)
    widget.setSuffix(suffix)
    widget.setSpecialValueText(tr("Varsayılan") if default_label is None else default_label)
    return widget


class EncodingPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.fmt = None
        self.operation = None
        self.layout_form = form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.profile = QComboBox()
        self.profile.addItem(tr("Varsayılan"), None)
        for key, (caption, (width, height), *_) in DEVICE_PROFILES.items():
            self.profile.addItem(tr(caption), key)
            self.profile.setItemData(
                self.profile.count() - 1,
                tr("En fazla {width} × {height} px, 30 FPS", width=width, height=height),
                Qt.ItemDataRole.ToolTipRole,
            )
        form.addRow(tr("Cihaz profili"), self.profile)
        self.codec = QComboBox()
        form.addRow(tr("Video kodlayıcı"), self.codec)
        self.hardware = QComboBox()
        form.addRow(tr("Donanım"), self.hardware)
        self.quality = QComboBox()
        self.quality.addItem(tr("Varsayılan"), None)
        for key, caption in QUALITY_OPTIONS.items():
            self.quality.addItem(tr(caption), key)
        form.addRow(tr("Kalite"), self.quality)
        self.width = _number(8192, " px", tr("Genişlik"))
        self.width.setAccessibleName(tr("En fazla genişlik"))
        self.height = _number(8192, " px", tr("Yükseklik"))
        self.height.setAccessibleName(tr("En fazla yükseklik"))
        size = QHBoxLayout()
        size.addWidget(self.width)
        size.addWidget(self.height)
        self.size_label = _label(tr("En fazla"))
        form.addRow(self.size_label, size)
        self.size_presets = QPushButton(tr("En-boy oranı ön ayarları"))
        presets = QMenu(self.size_presets)
        for ratio, dimensions in (("16:9", (1280, 720)), ("9:16", (720, 1280)), ("4:3", (960, 720)),
                                  ("1:1", (1080, 1080)), ("21:9", (1680, 720))):
            action = presets.addAction(f"{ratio}  ·  {dimensions[0]} × {dimensions[1]} px")
            action.triggered.connect(lambda _checked=False, size=dimensions: self.set_size_preset(size))
        self.size_presets.setMenu(presets)
        form.addRow(self.size_presets)
        self.frame_mode = QComboBox()
        for mode, title in FRAME_MODES.items():
            self.frame_mode.addItem(tr(title), mode)
        self.frame_mode.currentIndexChanged.connect(self.update_size_label)
        form.addRow(tr("Yerleşim"), self.frame_mode)
        self.fps = QDoubleSpinBox()
        self.fps.setRange(0, 240)
        self.fps.setDecimals(3)
        self.fps.setSpecialValueText(tr("Varsayılan"))
        self.fps.setSuffix(" FPS")
        form.addRow(tr("Kare hızı"), self.fps)
        self.video_bitrate = _number(100_000, tr(" kb/sn"))
        form.addRow(tr("Video bit hızı"), self.video_bitrate)
        self.keyframe_interval = _number(100_000, tr(" kare"))
        form.addRow(tr("Ana kare aralığı"), self.keyframe_interval)
        self.limit = QDoubleSpinBox()
        self.limit.setRange(0, 100_000)
        self.limit.setSpecialValueText(tr("Kapalı"))
        self.limit.setSuffix(" MiB")
        self.limit.setSingleStep(0.1)
        form.addRow(tr("Boyut sınırı"), self.limit)
        self.limit_percent = _number(100, " %", tr("Kapalı"))
        form.addRow(tr("Kaynak boyutuna göre"), self.limit_percent)
        self.limit.valueChanged.connect(lambda value: self.limit_percent.setValue(0) if value else None)
        self.limit_percent.valueChanged.connect(lambda value: self.limit.setValue(0) if value else None)

        self.mute = QCheckBox(tr("Sesi kaldır"))
        form.addRow("", self.mute)
        self.audio_codec = QComboBox()
        form.addRow(tr("Ses kodlayıcı"), self.audio_codec)
        self.audio_bitrate = _number(1536, tr(" kb/sn"))
        form.addRow(tr("Ses bit hızı"), self.audio_bitrate)
        self.rate = QComboBox()
        form.addRow(tr("Örnekleme"), self.rate)
        self.sample_format = QComboBox()
        form.addRow(tr("Örnek biçimi"), self.sample_format)
        self.channels = QComboBox()
        form.addRow(tr("Kanallar"), self.channels)
        self.volume = QSpinBox()
        self.volume.setRange(0, 500)
        self.volume.setValue(100)
        self.volume.setSuffix(" %")
        form.addRow(tr("Ses seviyesi"), self.volume)
        for control in (self.profile, self.codec, self.hardware, self.audio_codec):
            control.currentIndexChanged.connect(self.update_fields)
        self.video_bitrate.valueChanged.connect(self.update_fields)
        self.limit.valueChanged.connect(self.update_fields)
        self.limit_percent.valueChanged.connect(self.update_fields)
        self.mute.toggled.connect(self.update_fields)

    @staticmethod
    def choices(control, items, default_label=None):
        previous = control.currentData()
        control.blockSignals(True)
        control.clear()
        control.addItem(tr("Varsayılan") if default_label is None else default_label, None)
        for label, data in items:
            control.addItem(label, data)
        control.setCurrentIndex(max(0, control.findData(previous)))
        control.blockSignals(False)

    def set_size_preset(self, size: tuple[int, int]):
        self.width.setValue(size[0])
        self.height.setValue(size[1])
        if self.frame_mode.currentData() == "fit":
            self.frame_mode.setCurrentIndex(self.frame_mode.findData("pad-black"))

    def update_size_label(self):
        fixed = self.frame_mode.currentData() != "fit"
        self.size_label.setText(tr("Çıktı ölçüsü") if fixed else tr("En fazla"))
        self.width.setAccessibleName(tr("Çıktı genişliği") if fixed else tr("En fazla genişlik"))
        self.height.setAccessibleName(tr("Çıktı yüksekliği") if fixed else tr("En fazla yükseklik"))

    def configure(self, operation, fmt):
        self.operation, self.fmt = operation, fmt
        if fmt and operation not in _NO_ENCODING_OPERATIONS:
            self.choices(self.codec, [(tr(CODEC_LABELS[codec]), codec) for codec in VIDEO_CODECS.get(fmt, ())])
            self.choices(self.audio_codec, [(tr(AUDIO_CODEC_LABELS[codec]), codec) for codec in AUDIO_CODECS.get(fmt, ())], "AAC")
        self.update_fields()

    def limit_available(self):
        return (
            self.operation in ("convert", "trim") and self.fmt in ("mp4", "mkv")
            and self.codec.currentData() in (None, "h264") and not self.hardware.currentData()
        )

    def update_fields(self):
        if not self.fmt or self.operation in _NO_ENCODING_OPERATIONS:
            return
        form = self.layout_form
        video = self.fmt in VIDEO_FORMATS
        colored_video = video and self.fmt != "gif"
        profile = self.fmt == "mp4" and bool(self.profile.currentData())
        accelerators = hardware_backends(self.fmt, self.codec.currentData())
        self.choices(self.hardware, [(tr(HARDWARE_BACKENDS[accelerator]), accelerator) for accelerator in accelerators], tr("İşlemci"))
        limit = self.limit_available() and not profile
        cap_set = limit and (self.limit.value() > 0 or self.limit_percent.value() > 0)
        audio = self.fmt != "gif" and not profile and not (video and self.mute.isChecked())
        can_set_bitrate, rates, channels = audio_adjustments(self.fmt, self.audio_codec.currentData())
        sample_formats = audio_sample_formats(self.fmt, self.audio_codec.currentData())
        self.choices(self.rate, [(f"{rate:g} Hz", rate) for rate in rates])
        self.choices(self.sample_format, [(tr(SAMPLE_FORMAT_LABELS[sample]), sample) for sample in sample_formats])
        names = {1: tr("Mono"), 2: tr("Stereo"), 6: "5.1", 8: "7.1"}
        self.choices(self.channels, [(names[channel], channel) for channel in channels])
        form.setRowVisible(self.profile, self.fmt == "mp4")
        form.setRowVisible(self.codec, bool(VIDEO_CODECS.get(self.fmt)) and not profile)
        form.setRowVisible(self.hardware, bool(accelerators) and not profile)
        form.setRowVisible(self.quality, colored_video and not profile)
        form.setRowVisible(self.size_label, video and not profile)
        form.setRowVisible(self.size_presets, video and not profile)
        form.setRowVisible(self.frame_mode, video and not profile)
        form.setRowVisible(self.fps, video and not profile)
        form.setRowVisible(self.video_bitrate, colored_video and not profile)
        form.setRowVisible(self.keyframe_interval, colored_video and not profile)
        form.setRowVisible(self.limit, limit)
        form.setRowVisible(self.limit_percent, limit)
        self.video_bitrate.setEnabled(not cap_set)
        self.quality.setEnabled(not cap_set and not self.video_bitrate.value())
        form.setRowVisible(self.mute, colored_video and not profile)
        form.setRowVisible(self.audio_codec, audio and bool(AUDIO_CODECS.get(self.fmt)))
        form.setRowVisible(self.audio_bitrate, audio and can_set_bitrate)
        form.setRowVisible(self.rate, audio and self.rate.count() > 2)
        form.setRowVisible(self.sample_format, audio and bool(sample_formats))
        form.setRowVisible(self.channels, audio and self.channels.count() > 2)
        form.setRowVisible(self.volume, audio)

    def options(self) -> EncodingOptions:
        if self.operation in _NO_ENCODING_OPERATIONS:
            return EncodingOptions()
        if self.fmt == "mp4" and self.profile.currentData():
            return EncodingOptions(profile=self.profile.currentData())
        video = self.fmt in VIDEO_FORMATS
        colored_video = video and self.fmt != "gif"
        limit = self.limit.value() if self.limit_available() else 0
        limit_percent = self.limit_percent.value() if self.limit_available() else 0
        cap_set = bool(limit or limit_percent)
        video_rate = self.video_bitrate.value() if colored_video and not cap_set else 0
        mute = colored_video and self.mute.isChecked()
        audio = self.fmt != "gif" and not mute
        size = (self.width.value(), self.height.value()) if video else (0, 0)
        audio_codec = self.audio_codec.currentData() if audio else None
        can_set_bitrate, _, _ = audio_adjustments(self.fmt, audio_codec)
        return EncodingOptions(
            codec=self.codec.currentData() if video else None,
            quality=self.quality.currentData() if colored_video and not cap_set and not video_rate else None,
            size=size if any(size) else None, frame_rate=(self.fps.value() or None) if video else None,
            video_kbps=video_rate or None, audio_kbps=(self.audio_bitrate.value() or None) if audio and can_set_bitrate else None,
            sample_rate=self.rate.currentData() if audio else None, channels=self.channels.currentData() if audio else None,
            volume=self.volume.value() / 100 if audio else 1.0, mute=mute, limit_mib=limit or None,
            hardware=self.hardware.currentData() if colored_video else None, audio_codec=audio_codec,
            sample_format=self.sample_format.currentData() if audio else None,
            keyframe_interval=(self.keyframe_interval.value() or None) if colored_video else None,
            limit_percent=limit_percent or None,
            frame_mode=self.frame_mode.currentData() if video else "fit",
        )

    def restore(self, options: EncodingOptions):
        _set_choice(self.profile, options.profile)
        _set_choice(self.codec, options.codec)
        _set_choice(self.hardware, options.hardware)
        _set_choice(self.quality, options.quality)
        _set_choice(self.frame_mode, options.frame_mode)
        _set_choice(self.audio_codec, options.audio_codec)
        _set_choice(self.rate, options.sample_rate)
        _set_choice(self.channels, options.channels)
        _set_choice(self.sample_format, options.sample_format)
        width, height = options.size or (0, 0)
        for control, value in (
            (self.width, width), (self.height, height), (self.fps, options.frame_rate or 0),
            (self.video_bitrate, options.video_kbps or 0), (self.audio_bitrate, options.audio_kbps or 0),
            (self.keyframe_interval, options.keyframe_interval or 0), (self.limit, options.limit_mib or 0),
            (self.limit_percent, options.limit_percent or 0), (self.volume, round(options.volume * 100)),
        ):
            control.setValue(value)
        self.mute.setChecked(options.mute)
        self.update_fields()


class MediaWindow(QDialog):
    def __init__(self, parent: QWidget, *, profile_settings: QSettings | None = None,
                 playback: Callable[[Path], None] | None = None):
        super().__init__(parent)
        self.playback = playback
        self.setWindowTitle(tr("Formatlas · Video ve ses"))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAcceptDrops(True)
        self.resize(940, 620)
        self.setMinimumSize(780, 500)
        self.paths: list[Path] = []
        self.output_dir: Path | None = None
        self.outputs: list[Path] = []
        self.errors = 0
        self.worker: MediaThread | None = None
        self.close_after_work = False
        self.profile_settings = profile_settings if profile_settings is not None else QSettings("Formatlas", "Formatlas")
        self.profiles: dict[tuple[str, str], list[OutputProfile]] = {}
        self.track_choices: dict[Path, tuple[int, ...]] = {}
        self.join_gap_durations: dict[Path, float] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 20)
        root.setSpacing(14)
        root.addWidget(workspace_title(tr("Video ve ses")))
        columns = QHBoxLayout()
        columns.setSpacing(14)
        root.addLayout(columns, 1)
        queue_card = QFrame()
        queue_card.setObjectName("card")
        queue_layout = QVBoxLayout(queue_card)
        queue_layout.setContentsMargins(16, 16, 16, 16)
        queue_layout.setSpacing(12)
        queue_layout.addWidget(_label(tr("Dosyalar"), "section"))
        queue_toolbar = QHBoxLayout()
        queue_toolbar.setSpacing(8)
        queue_toolbar.addWidget(_button(tr("Dosya ekle"), self.choose_files, "add"))
        self.folder_button = _button(tr("Klasör ekle"), self.choose_folder)
        queue_toolbar.addWidget(self.folder_button)
        self.play_button = _button(tr("Oynat"), self.play)
        queue_toolbar.addWidget(self.play_button)
        self.inspect_button = _button(tr("Kanallar"), self.inspect_tracks)
        self.inspect_button.setAccessibleName(tr("Kaynak kanalları"))
        self.inspect_button.setToolTip(tr("Kaynak dosyadaki ses ve altyazı kanallarını incele"))
        queue_toolbar.addWidget(self.inspect_button)
        queue_toolbar.addStretch()
        queue_layout.addLayout(queue_toolbar)
        self.files = QListWidget()
        self.files.setAccessibleName(tr("İşlem sırasındaki medya dosyaları"))
        self.files.currentRowChanged.connect(self._refresh_actions)
        queue_layout.addWidget(self.files, 1)
        file_actions = QHBoxLayout()
        file_actions.setSpacing(6)
        self.move_up = _button(tr("Yukarı"), lambda: self.move_file(-1))
        self.move_down = _button(tr("Aşağı"), lambda: self.move_file(1))
        self.remove = _button(tr("Çıkar"), self.remove_file)
        for button in (self.move_up, self.move_down, self.remove):
            file_actions.addWidget(button)
        self.sort_button = queue_sort_button(self.sort_files)
        file_actions.addWidget(self.sort_button)
        self.queue_button = QPushButton(tr("Kuyruk"))
        queue_menu = QMenu(self.queue_button)
        self.save_plan_action = queue_menu.addAction(tr("Kuyruğu kaydet…"))
        self.save_plan_action.triggered.connect(self.save_queue)
        queue_menu.addAction(tr("Kuyruğu aç…"), self.load_queue)
        self.queue_button.setMenu(queue_menu)
        file_actions.addWidget(self.queue_button)
        file_actions.addStretch()
        queue_layout.addLayout(file_actions)
        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedHeight(5)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.hide()
        queue_layout.addWidget(self.progress_bar)
        self.activity = QueueActivity()
        queue_layout.addWidget(self.activity)
        self.notice = _label(tr("Dosya ekleyin veya buraya sürükleyin."), "notice", True)
        queue_layout.addWidget(self.notice)
        columns.addWidget(queue_card, 1)

        settings_card = QFrame()
        settings_card.setObjectName("card")
        settings_card.setFixedWidth(340)
        settings_layout = QVBoxLayout(settings_card)
        settings_layout.setContentsMargins(16, 16, 16, 16)
        settings_layout.setSpacing(12)
        settings_layout.addWidget(_label(tr("İşlem ayarları"), "section"))
        scroll = QScrollArea()
        scroll.setObjectName("settingsScroll")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.settings = QWidget()
        self.settings.setObjectName("settingsBody")
        form = QVBoxLayout(self.settings)
        form.setContentsMargins(0, 0, 3, 0)
        form.setSpacing(9)
        form.addWidget(_label(tr("İşlem"), "fieldLabel"))
        self.operation = QComboBox()
        self.operation.setAccessibleName(tr("Medya işlemi"))
        for key, caption in MEDIA_OPERATIONS.items():
            self.operation.addItem(tr(caption), key)
        self.operation.currentIndexChanged.connect(self.update_operation)
        form.addWidget(self.operation)
        self.hint = _label("", "small", True)
        form.addWidget(self.hint)
        self.format_label = _label(tr("Çıktı biçimi"), "fieldLabel")
        form.addWidget(self.format_label)
        self.format = QComboBox()
        self.format.setAccessibleName(tr("Çıktı biçimi"))
        form.addWidget(self.format)
        self.encoding_toggle = QPushButton(tr("Çıktı ayarları"))
        self.encoding_toggle.setCheckable(True)
        form.addWidget(self.encoding_toggle)
        self.encoding_panel = EncodingPanel()
        self.encoding_panel.hide()
        form.addWidget(self.encoding_panel)
        self.encoding_toggle.toggled.connect(self.update_encoding)
        self.format.currentIndexChanged.connect(self.update_encoding)
        self.join_copy = QCheckBox(tr("Yeniden kodlamadan birleştir"))
        self.join_copy.toggled.connect(self.update_operation)
        form.addWidget(self.join_copy)
        self.join_gaps_button = _button(tr("Parçalar arası sessizlik"), self.choose_join_gaps)
        form.addWidget(self.join_gaps_button)

        self.extract_settings = QWidget()
        extract = QVBoxLayout(self.extract_settings)
        extract.setContentsMargins(0, 0, 0, 0)
        self.extract_types = {}
        for kind, title in TRACK_LABELS.items():
            control = QCheckBox(tr(title))
            control.setChecked(True)
            self.extract_types[kind] = control
            extract.addWidget(control)
        self.extract_interval = QCheckBox(tr("Zaman aralığı seç"))
        self.extract_interval.toggled.connect(self.update_timing)
        extract.addWidget(self.extract_interval)
        self.track_pick_status = _label("", "small", True)
        self.clear_track_pick = _button(tr("Özel seçimi kaldır"), self.clear_tracks, "textButton")
        extract.addWidget(self.track_pick_status)
        extract.addWidget(self.clear_track_pick)
        form.addWidget(self.extract_settings)

        self.preserve_toggle = QPushButton(tr("Kaynak ses ve altyazı"))
        self.preserve_toggle.setCheckable(True)
        self.preserve_toggle.toggled.connect(self.update_track_controls)
        form.addWidget(self.preserve_toggle)
        self.preserve_settings = QWidget()
        preserve = QFormLayout(self.preserve_settings)
        preserve.setContentsMargins(0, 0, 0, 0)
        self.audio_number = _number(999, "", tr("İlk parça"))
        self.keep_all_audio = QCheckBox(tr("Tüm ses parçalarını koru"))
        self.keep_source_subtitles = QCheckBox(tr("Gömülü altyazıları koru"))
        preserve.addRow(tr("Ses parçası"), self.audio_number)
        preserve.addRow(self.keep_all_audio)
        preserve.addRow(self.keep_source_subtitles)
        self.keep_all_audio.toggled.connect(self.update_track_controls)
        form.addWidget(self.preserve_settings)

        self.music_toggle = QPushButton(tr("Arka plan sesi"))
        self.music_toggle.setCheckable(True)
        self.music_toggle.toggled.connect(self.update_music_controls)
        form.addWidget(self.music_toggle)
        self.music_settings = QWidget()
        music = QFormLayout(self.music_settings)
        music.setContentsMargins(0, 0, 0, 0)
        self.music_source = QComboBox()
        self.music_source.addItem(tr("Tek dosya"), "file")
        self.music_source.addItem(tr("Klasörden rastgele"), "folder")
        music.addRow(tr("Kaynak"), self.music_source)
        self.music_path, music_row = self.asset_picker(N_("Arka plan sesi"), tuple(f".{ext}" for ext in sorted(MEDIA_INPUTS)))
        music_row.addWidget(_button(tr("Seçimi kaldır"), self.music_path.clear, "textButton"))
        music.addRow(tr("Dosya"), music_row)
        self.music_folder = QLineEdit()
        self.music_folder.setObjectName("outputField")
        self.music_folder.setAccessibleName(tr("Arka plan müziği klasörü"))
        self.music_folder.setReadOnly(True)

        def choose_music_folder():
            selected = QFileDialog.getExistingDirectory(self, tr("Arka plan müziği klasörü"), self.music_folder.text())
            if selected:
                self.music_folder.setText(selected)
                self.music_folder.setCursorPosition(0)

        folder_row = QHBoxLayout()
        folder_row.addWidget(self.music_folder, 1)
        folder_row.addWidget(_button(tr("Seç"), choose_music_folder))
        music.addRow(tr("Klasör"), folder_row)

        def show_music_source(index: int):
            music.setRowVisible(music_row, index == 0)
            music.setRowVisible(folder_row, index == 1)

        self.music_source.currentIndexChanged.connect(show_music_source)
        show_music_source(0)
        self.music_volume = self.effect_number(0, 500, 25, " %")
        music.addRow(tr("Arka plan seviyesi"), self.music_volume)
        self.music_with_source = QCheckBox(tr("Kaynak sesle karıştır"))
        self.music_with_source.setChecked(True)
        self.music_with_source.toggled.connect(self.update_track_controls)
        music.addRow(self.music_with_source)
        self.music_repeat = QCheckBox(tr("Parça biterse yinele"))
        music.addRow(self.music_repeat)
        form.addWidget(self.music_settings)

        self.mux_keep_audio = QCheckBox(tr("Kaynak videonun seslerini koru"))
        form.addWidget(self.mux_keep_audio)
        self.mux_loop_settings = QWidget()
        mux = QFormLayout(self.mux_loop_settings)
        mux.setContentsMargins(0, 0, 0, 0)
        self.mux_loop = QComboBox()
        for value, caption in ((None, tr("Kapalı")), ("audio", tr("Sesi video sonuna kadar")), ("video", tr("Görüntüyü ses sonuna kadar"))):
            self.mux_loop.addItem(caption, value)
        mux.addRow(tr("Yinele"), self.mux_loop)
        form.addWidget(self.mux_loop_settings)
        self.separate_four = QCheckBox(tr("Davul, bas ve diğer sesleri de ayrı kaydet"))
        form.addWidget(self.separate_four)

        self.tag_settings = QWidget()
        tag_form = QFormLayout(self.tag_settings)
        tag_form.setContentsMargins(0, 0, 0, 0)
        self.tag_fields = {}
        for key, title in EDITABLE_TAGS.items():
            value = QLineEdit()
            value.setAccessibleName(tr(title))
            tag_form.addRow(tr(title), value)
            self.tag_fields[key] = value
        self.clear_tags = QCheckBox(tr("Mevcut etiketleri temizle"))
        tag_form.addRow(self.clear_tags)
        self.cover_path, cover_picker = self.asset_picker(N_("Kapak görseli"), tuple(sorted(SUPPORTED_EXTENSIONS)))
        cover_picker.addWidget(_button(tr("Seçimi kaldır"), self.cover_path.clear, "textButton"))
        cover_file = QWidget()
        cover_file.setLayout(cover_picker)
        tag_form.addRow(tr("Yeni kapak"), cover_file)
        self.remove_cover = QCheckBox(tr("Gömülü kapağı kaldır"))
        tag_form.addRow(self.remove_cover)
        self.remove_cover.toggled.connect(cover_file.setDisabled)
        form.addWidget(self.tag_settings)

        self.timing = QWidget()
        timing = QFormLayout(self.timing)
        timing.setContentsMargins(0, 0, 0, 0)
        self.start_time = self.seconds(0)
        self.end_time = self.seconds(10)
        timing.addRow(tr("Başlangıç"), self.start_time)
        timing.addRow(tr("Bitiş"), self.end_time)
        form.addWidget(self.timing)

        self.frame_settings = QWidget()
        frame_form = QFormLayout(self.frame_settings)
        frame_form.setContentsMargins(0, 0, 0, 0)
        self.frame_mode = QComboBox()
        for caption, value in ((tr("Tek kare"), "single"), (tr("Düzenli aralıklarla"), "interval"), (tr("Her kare"), "all")):
            self.frame_mode.addItem(caption, value)
        frame_form.addRow(tr("Kare seçimi"), self.frame_mode)
        self.frame_start = self.seconds(0)
        self.frame_end = self.seconds(0)
        self.frame_end.setSpecialValueText(tr("Video sonu"))
        self.frame_interval = self.seconds(1)
        self.frame_interval.setRange(0.01, 3600)
        self.frame_quality = QSpinBox()
        self.frame_quality.setRange(1, 100)
        self.frame_quality.setValue(94)
        frame_form.addRow(tr("Zaman"), self.frame_start)
        frame_form.addRow(tr("Bitiş"), self.frame_end)
        frame_form.addRow(tr("Aralık"), self.frame_interval)
        frame_form.addRow(tr("JPEG kalitesi"), self.frame_quality)
        self.frame_mode.currentIndexChanged.connect(self.update_picture_controls)
        form.addWidget(self.frame_settings)

        self.slideshow_settings = QWidget()
        slideshow = QFormLayout(self.slideshow_settings)
        slideshow.setContentsMargins(0, 0, 0, 0)
        self.slide_seconds = self.seconds(1)
        self.slide_seconds.setRange(0.01, 3600)
        self.single_frame_slide = QCheckBox(tr("Her görsel bir kare"))
        self.single_frame_slide.toggled.connect(self.update_picture_controls)
        slideshow.addRow(tr("Görsel başına süre"), self.slide_seconds)
        slideshow.addRow(self.single_frame_slide)
        self.slide_audio, sound = self.asset_picker(N_("Arka plan sesi"), tuple(f".{ext}" for ext in sorted(MEDIA_INPUTS)))
        sound.addWidget(_button(tr("Kaldır"), self.slide_audio.clear, "textButton"))
        slideshow.addRow(tr("Arka plan sesi"), sound)
        self.slide_audio_row = slideshow.rowCount() - 1
        form.addWidget(self.slideshow_settings)

        self.intro_toggle = QPushButton(tr("Giriş kartı"))
        self.intro_toggle.setCheckable(True)
        self.intro_toggle.toggled.connect(self.update_picture_controls)
        form.addWidget(self.intro_toggle)
        self.intro_settings = QWidget()
        intro = QFormLayout(self.intro_settings)
        intro.setContentsMargins(0, 0, 0, 0)
        self.intro_title = QLineEdit()
        self.intro_title.setAccessibleName(tr("Giriş başlığı"))
        intro.addRow(tr("Başlık"), self.intro_title)
        self.intro_author = QLineEdit()
        self.intro_author.setAccessibleName(tr("Hazırlayan"))
        intro.addRow(tr("Hazırlayan"), self.intro_author)
        self.intro_duration = self.seconds(2.5)
        self.intro_duration.setRange(0.1, 3600)
        intro.addRow(tr("Ekranda kalma süresi"), self.intro_duration)
        form.addWidget(self.intro_settings)
        self.segment_settings = QWidget()
        segment = QFormLayout(self.segment_settings)
        segment.setContentsMargins(0, 0, 0, 0)
        self.segment_method = QComboBox()
        self.segment_method.addItem(tr("Süreye göre"), "duration")
        self.segment_method.addItem(tr("Dosya boyutuna göre"), "size")
        segment.addRow(tr("Bölme yöntemi"), self.segment_method)
        self.segment_time = self.seconds(60)
        self.segment_time.setMinimum(0.1)
        segment.addRow(tr("Parça süresi"), self.segment_time)
        self.segment_size = QDoubleSpinBox()
        self.segment_size.setRange(0.01, 100_000)
        self.segment_size.setValue(25)
        self.segment_size.setSuffix(" MiB")
        self.segment_size.setSingleStep(1)
        segment.addRow(tr("En fazla parça boyutu"), self.segment_size)
        self.segment_method.currentIndexChanged.connect(self.update_segment_controls)
        self.update_segment_controls()
        form.addWidget(self.segment_settings)
        self.hls_settings = QWidget()
        hls = QFormLayout(self.hls_settings)
        hls.setContentsMargins(0, 0, 0, 0)
        self.hls_segment = self.seconds(HLS_SEGMENT_SECONDS)
        self.hls_segment.setRange(0.1, 3600)
        hls.addRow(tr("HLS parça süresi"), self.hls_segment)
        form.addWidget(self.hls_settings)

        self.region_settings = QWidget()
        region = QFormLayout(self.region_settings)
        region.setContentsMargins(0, 0, 0, 0)
        self.region_fields = []
        for name, initial, lower in ((tr("Soldan"), 2, 0), (tr("Üstten"), 2, 0), (tr("Genişlik"), 160, 2), (tr("Yükseklik"), 90, 2)):
            value = QSpinBox()
            value.setRange(lower, 30_000)
            value.setValue(initial)
            value.setSuffix(" px")
            region.addRow(name, value)
            self.region_fields.append(value)
        self.pick_crop = _button(tr("Videoda seç"), self.pick_region)
        region.addRow(self.pick_crop)
        form.addWidget(self.region_settings)

        self.area_settings = QWidget()
        areas = QVBoxLayout(self.area_settings)
        areas.setContentsMargins(0, 0, 0, 0)
        self.area_table = QTableWidget(0, 4)
        self.area_table.setAccessibleName(tr("Efektin uygulanacağı bölgeler"))
        self.area_table.setHorizontalHeaderLabels((tr("Sol"), tr("Üst"), tr("Genişlik"), tr("Yükseklik")))
        self.area_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.area_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.area_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.area_table.setMaximumHeight(145)
        areas.addWidget(self.area_table)
        self.pick_area = _button(tr("Videoda seç"), self.pick_region)
        areas.addWidget(self.pick_area)
        area_actions = QHBoxLayout()
        area_actions.addWidget(_button(tr("Bölge ekle"), self.add_area, "add"))
        self.area_remove = _button(tr("Seçili bölgeyi kaldır"), self.remove_area, "textButton")
        area_actions.addWidget(self.area_remove)
        area_actions.addStretch()
        areas.addLayout(area_actions)
        self.area_table.currentCellChanged.connect(self.refresh_area_actions)
        self.add_area()
        self.area_interval = QCheckBox(tr("Zaman aralığı seç"))
        self.area_interval.toggled.connect(self.update_timing)
        areas.addWidget(self.area_interval)
        self.blur_form = QWidget()
        blur = QFormLayout(self.blur_form)
        blur.setContentsMargins(0, 0, 0, 0)
        self.blur_strength = QDoubleSpinBox()
        self.blur_strength.setRange(0.1, 100)
        self.blur_strength.setSingleStep(1)
        self.blur_strength.setValue(8)
        blur.addRow(tr("Bulanıklık yoğunluğu"), self.blur_strength)
        areas.addWidget(self.blur_form)
        form.addWidget(self.area_settings)

        self.watermark_settings = QWidget()
        watermark = QFormLayout(self.watermark_settings)
        watermark.setContentsMargins(0, 0, 0, 0)
        self.logo_path, logo_row = self.asset_picker(N_("Filigran görseli"), WATERMARK_EXTENSIONS)
        watermark.addRow(tr("Görsel"), logo_row)
        self.watermark_position = QComboBox()
        for key, caption in WATERMARK_POSITIONS.items():
            self.watermark_position.addItem(tc("position", caption), key)
        self.watermark_position.addItem(tr("Özel konum"), "custom")
        watermark.addRow(tr("Konum"), self.watermark_position)
        self.watermark_offsets = []
        for name in (tr("Soldan"), tr("Üstten")):
            offset = QDoubleSpinBox()
            offset.setRange(0, 100)
            offset.setValue(50)
            offset.setSuffix(" %")
            offset.setToolTip(tr("Filigranın hareket edebildiği mesafenin yüzdesi."))
            watermark.addRow(name, offset)
            self.watermark_offsets.append(offset)
        self.watermark_width = self.effect_number(1, 100, 20, " %")
        self.watermark_opacity = self.effect_number(1, 100, 100, " %")
        self.watermark_inset = self.effect_number(0, 4096, 12, " px")
        watermark.addRow(tr("Genişlik"), self.watermark_width)
        watermark.addRow(tr("Opaklık"), self.watermark_opacity)
        watermark.addRow(tr("Kenar boşluğu"), self.watermark_inset)
        self.pick_logo = _button(tr("Videoda konumlandır"), self.pick_watermark)
        watermark.addRow(self.pick_logo)
        self.watermark_position.currentIndexChanged.connect(self.refresh_watermark_controls)
        self.logo_path.textChanged.connect(self.refresh_watermark_controls)
        form.addWidget(self.watermark_settings)

        self.subtitle_settings = QWidget()
        self.subtitle_form = subtitle = QFormLayout(self.subtitle_settings)
        subtitle.setContentsMargins(0, 0, 0, 0)
        self.subtitle_mode = QComboBox()
        self.subtitle_mode.addItem(tr("Görüntüye işle"), "burn")
        self.subtitle_mode.addItem(tr("Seçilebilir altyazı ekle"), "track")
        subtitle.addRow(tr("Yöntem"), self.subtitle_mode)
        self.subtitle_source = QComboBox()
        self.subtitle_source.addItem(tr("Altyazı dosyası"), "external")
        self.subtitle_source.addItem(tr("Videodaki metin altyazısı"), "embedded")
        subtitle.addRow(tr("Kaynak"), self.subtitle_source)
        self.subtitle_path, subtitle_row = self.asset_picker(N_("Altyazı dosyası"), SUBTITLE_FORMATS)
        subtitle.addRow(tr("Dosya"), subtitle_row)
        self.subtitle_file_row = subtitle.rowCount() - 1
        self.subtitle_stream = self.effect_number(1, 99, 1, "")
        subtitle.addRow(tr("Altyazı kanalı"), self.subtitle_stream)
        self.subtitle_font = _number(96, "", tr("Varsayılan"))
        subtitle.addRow(tr("Yazı boyutu"), self.subtitle_font)
        self.subtitle_color, self.subtitle_color_picker, self.set_subtitle_color = self.color_picker(N_("Yazı rengi"), "white")
        subtitle.addRow(tr("Yazı rengi"), self.subtitle_color_picker)
        self.subtitle_outline, self.subtitle_outline_picker, self.set_subtitle_outline = self.color_picker(N_("Kenar rengi"), "black")
        subtitle.addRow(tr("Kenar rengi"), self.subtitle_outline_picker)
        self.subtitle_outline_size = QDoubleSpinBox()
        self.subtitle_outline_size.setRange(-1, 12)
        self.subtitle_outline_size.setSpecialValueText(tr("Varsayılan"))
        self.subtitle_outline_size.setSingleStep(0.5)
        self.subtitle_outline_size.setValue(-1)
        subtitle.addRow(tr("Kenar kalınlığı"), self.subtitle_outline_size)
        self.subtitle_source.currentIndexChanged.connect(self.update_subtitle)
        self.subtitle_mode.currentIndexChanged.connect(self.update_operation)
        form.addWidget(self.subtitle_settings)

        self.edits_toggle = QPushButton(tr("Video ve ses efektleri"))
        self.edits_toggle.setCheckable(True)
        self.edits_toggle.toggled.connect(self.update_edits)
        form.addWidget(self.edits_toggle)
        self.edits_panel = MediaEditPanel()
        form.addWidget(self.edits_panel)
        self.encoding_panel.mute.toggled.connect(self.update_edits)
        self.encoding_panel.mute.toggled.connect(self.update_picture_controls)
        self.encoding_panel.mute.toggled.connect(self.update_music_controls)
        self.edits_panel.reverse.toggled.connect(self.update_track_controls)
        self.edits_panel.speed.valueChanged.connect(self.update_track_controls)

        self.midi_controls = QWidget()
        midi = QFormLayout(self.midi_controls)
        midi.setContentsMargins(0, 0, 0, 0)
        self.midi_soundfont, bank_row = self.asset_picker(N_("Enstrüman bankası"), SOUND_BANKS)
        self.midi_soundfont.setPlaceholderText(tr("Windows enstrümanları"))
        bank_row.addWidget(_button(tr("Varsayılana dön"), self.midi_soundfont.clear, "textButton"))
        midi.addRow("MIDI", bank_row)
        form.addWidget(self.midi_controls)

        self.profiles_button = _button(tr("Çıktı profilleri"), self.choose_profiles)
        form.addWidget(self.profiles_button)
        self.profiles_hint = _label(tr("İşaretli profiller kendi kayıtlı ayarlarıyla çalışır."), "small", True)
        form.addWidget(self.profiles_hint)

        self.parallel_controls = QWidget()
        workers_form = QFormLayout(self.parallel_controls)
        workers_form.setContentsMargins(0, 0, 0, 0)
        self.parallel_jobs = parallel_jobs_control(self.profile_settings, "media/parallelJobs")
        workers_form.addRow(tr("Eşzamanlı iş sayısı"), self.parallel_jobs)
        form.addWidget(self.parallel_controls)
        completion_form = QFormLayout()
        completion_form.setContentsMargins(0, 0, 0, 0)
        self.queue_completion = QueueCompletion(self)
        completion_form.addRow(tr("İşlem bitince"), self.queue_completion)
        form.addLayout(completion_form)

        form.addWidget(_label(tr("Kayıt klasörü"), "fieldLabel"))
        self.location = _label(tr("Kaynak klasörü / Formatlas"), "small", True)
        form.addWidget(self.location)
        location_actions = QHBoxLayout()
        location_actions.addWidget(_button(tr("Klasör seç"), self.choose_output))
        location_actions.addWidget(_button(tr("Sıfırla"), self.reset_output, "textButton"))
        location_actions.addStretch()
        form.addLayout(location_actions)
        form.addStretch()
        scroll.setWidget(self.settings)
        settings_layout.addWidget(scroll, 1)
        self.run_button = _button(tr("Başlat"), self.start, "convert")
        settings_layout.addWidget(self.run_button)
        self.cancel_button = _button(tr("Durdur"), self.cancel)
        self.cancel_button.hide()
        settings_layout.addWidget(self.cancel_button)
        self.results_button = _button(tr("Çıktı klasörünü aç"), self.open_output)
        self.results_button.hide()
        settings_layout.addWidget(self.results_button)
        columns.addWidget(settings_card)
        self.update_operation()
        self.refresh_output_location()
        self._refresh_actions()

    @staticmethod
    def seconds(initial: float) -> QDoubleSpinBox:
        control = QDoubleSpinBox()
        control.setRange(0, 604_800)
        control.setDecimals(3)
        control.setSingleStep(1)
        control.setSuffix(tr(" sn"))
        control.setValue(initial)
        return control

    @staticmethod
    def effect_number(minimum: int, maximum: int, initial: int, suffix: str) -> QSpinBox:
        control = QSpinBox()
        control.setRange(minimum, maximum)
        control.setValue(initial)
        control.setSuffix(suffix)
        return control

    def asset_picker(self, label: str, extensions):
        control = QLineEdit()
        control.setObjectName("outputField")
        control.setReadOnly(True)
        control.setAccessibleName(tr(label))
        patterns = " ".join(f"*{extension}" for extension in sorted(extensions))

        def choose():
            title = tr(label)
            file, _ = QFileDialog.getOpenFileName(self, title, "", f"{title} ({patterns})")
            if file:
                control.setText(file)
                control.setCursorPosition(0)

        row = QHBoxLayout()
        row.addWidget(control, 1)
        row.addWidget(_button(tr("Seç"), choose))
        return control, row

    def color_picker(self, title: str, default: str):
        widget = QWidget()
        row = QHBoxLayout(widget)
        row.setContentsMargins(0, 0, 0, 0)
        choose = QPushButton(tr("Renk seç"))
        choose.setAccessibleName(tr(title))

        def set_color(color: str | None):
            choose.setProperty("subtitleColor", color)
            choose.setText(color or tr("Renk seç"))
            choose.setStyleSheet(f"border-bottom: 3px solid {color};" if color else "")
            reset.setEnabled(color is not None)

        def pick():
            color = QColorDialog.getColor(QColor(choose.property("subtitleColor") or default), self, tr(title))
            if color.isValid():
                set_color(color.name())

        choose.clicked.connect(pick)
        reset = _button(tr("Varsayılan"), lambda: set_color(None), "textButton")
        reset.setEnabled(False)
        row.addWidget(choose)
        row.addWidget(reset)
        return choose, widget, set_color

    def update_operation(self):
        operation = self.operation.currentData()
        previous = self.format.currentData()
        self.format.blockSignals(True)
        self.format.clear()
        formats = media_formats(operation)
        if self.uses_join_copy():
            formats = JOIN_COPY_FORMATS
        if operation == "subtitles" and self.subtitle_mode.currentData() == "track":
            formats = tuple(fmt for fmt in formats if fmt in SUBTITLE_ENCODERS)
        for fmt in formats:
            self.format.addItem(fmt.upper(), fmt)
        if previous in formats:
            self.format.setCurrentIndex(formats.index(previous))
        self.format.blockSignals(False)
        self.format_label.setVisible(operation not in _NATIVE_OPERATIONS)
        self.format.setVisible(operation not in _NATIVE_OPERATIONS)
        self.extract_settings.setVisible(operation == "streams")
        self.join_copy.setVisible(operation == "join")
        self.tag_settings.setVisible(operation == "tags")
        self.separate_four.setVisible(operation == "separate")
        self.update_timing()
        self.frame_settings.setVisible(operation == "frames")
        self.folder_button.setVisible(operation != "mux")
        self.profiles_button.setVisible(operation not in _NATIVE_OPERATIONS and operation not in ("frames", "separate")
                                        and not self.uses_join_copy())
        self.parallel_controls.setVisible(operation in BATCH_OPERATIONS)
        self.segment_settings.setVisible(operation == "split")
        self.region_settings.setVisible(operation == "crop")
        self.area_settings.setVisible(operation in AREA_EFFECTS)
        self.blur_form.setVisible(operation == "blur")
        self.watermark_settings.setVisible(operation == "watermark")
        self.subtitle_settings.setVisible(operation == "subtitles")
        self.update_subtitle()
        hint = _OPERATION_HINTS.get(operation)
        self.hint.setText(tr(hint) if hint else "")
        if self.uses_join_copy():
            self.hint.setText(tr("Kaynakların akış biçimleri eşleşmelidir. Dosyalar listedeki sırayla birleştirilir."))
        self.hint.setVisible(bool(self.hint.text()))
        self.update_encoding()
        self.update_profiles()
        self._refresh_actions()

    def update_subtitle(self):
        external = self.subtitle_source.currentData() == "external"
        self.subtitle_form.setRowVisible(self.subtitle_file_row, external)
        self.subtitle_form.setRowVisible(self.subtitle_stream, not external)
        burn = self.subtitle_mode.currentData() == "burn"
        for control in (self.subtitle_font, self.subtitle_color_picker, self.subtitle_outline_picker, self.subtitle_outline_size):
            self.subtitle_form.setRowVisible(control, burn)

    def update_segment_controls(self):
        by_size = self.segment_method.currentData() == "size"
        form = self.segment_settings.layout()
        form.setRowVisible(self.segment_time, not by_size)
        form.setRowVisible(self.segment_size, by_size)

    def uses_timing(self) -> bool:
        operation = self.operation.currentData()
        return (operation in ("trim", "fasttrim") or (operation == "streams" and self.extract_interval.isChecked())
                or (operation in AREA_EFFECTS and self.area_interval.isChecked()))

    def update_timing(self):
        self.timing.setVisible(self.uses_timing())
        operation = self.operation.currentData()
        self.end_time.setSpecialValueText(tr("Dosya sonu") if operation == "streams" or operation in AREA_EFFECTS else "")

    def refresh_area_actions(self, *_):
        self.area_remove.setEnabled(self.area_table.rowCount() > 1 and self.area_table.currentRow() >= 0)

    def add_area(self):
        row = self.area_table.rowCount()
        self.area_table.insertRow(row)
        for column, (value, minimum) in enumerate(((2, 0), (2, 0), (160, 2), (90, 2))):
            field = self.effect_number(minimum, 30_000, value, "")
            field.setFrame(False)
            field.setAccessibleName(self.area_table.horizontalHeaderItem(column).text())
            self.area_table.setCellWidget(row, column, field)
        self.area_table.setCurrentCell(row, 0)
        self.refresh_area_actions()

    def remove_area(self):
        row = self.area_table.currentRow()
        if self.area_table.rowCount() > 1 and row >= 0:
            self.area_table.removeRow(row)
            self.area_table.setCurrentCell(min(row, self.area_table.rowCount() - 1), 0)
            self.refresh_area_actions()

    def update_encoding(self):
        operation = self.operation.currentData()
        fmt = self.format.currentData()
        copy_join = self.uses_join_copy()
        enabled = operation not in _NO_ENCODING_OPERATIONS and not copy_join
        self.encoding_toggle.setVisible(enabled)
        self.encoding_panel.setVisible(enabled and self.encoding_toggle.isChecked())
        self.hls_settings.setVisible(fmt == HLS_FORMAT)
        panel_operation = "recover" if copy_join else operation
        if (self.encoding_panel.operation, self.encoding_panel.fmt) != (panel_operation, fmt):
            self.encoding_panel.configure(panel_operation, fmt)
        self.update_edits()
        self.update_picture_controls()
        self.update_music_controls()

    def configured_outputs(self) -> list[tuple[str, EncodingOptions]]:
        selected = [] if self.uses_join_copy() else self.profiles.get(self.profile_key(), [])
        return [(profile.format, profile.encoding) for profile in selected] or [(
            self.format.currentData(), self.encoding_panel.options(),
        )]

    def music_available(self) -> bool:
        return self.operation.currentData() in MUSIC_OPERATIONS and all(
            fmt in VIDEO_FORMATS and fmt != "gif" and not encoding.mute for fmt, encoding in self.configured_outputs()
        )

    def update_music_controls(self):
        available = self.music_available()
        self.music_toggle.setVisible(available)
        self.music_settings.setVisible(available and self.music_toggle.isChecked())
        self.update_track_controls()

    def track_capabilities(self):
        operation = self.operation.currentData()
        if operation not in AUDIO_SELECTION_OPERATIONS:
            return False, False, False
        formats = self.configured_outputs()
        reverse = operation in EDITABLE_OPERATIONS and self.edits_panel.reverse.isChecked()
        audio = not reverse and all(fmt != "gif" and not encoding.mute for fmt, encoding in formats)
        if self.music_available() and self.music_toggle.isChecked() and not self.music_with_source.isChecked():
            audio = False
        multi_audio = audio and all(fmt in MULTI_AUDIO_FORMATS and not encoding.profile for fmt, encoding in formats)
        subtitles = (operation in SUBTITLE_RETENTION_OPERATIONS and not reverse
                     and (operation not in EDITABLE_OPERATIONS or self.edits_panel.speed.value() == 1)
                     and all(fmt in SUBTITLE_OUTPUTS and not encoding.profile for fmt, encoding in formats))
        return audio, multi_audio, subtitles

    def update_track_controls(self):
        audio, multi, subtitles = self.track_capabilities()
        available = audio or subtitles
        self.preserve_toggle.setVisible(available)
        self.preserve_settings.setVisible(available and self.preserve_toggle.isChecked())
        form = self.preserve_settings.layout()
        form.setRowVisible(self.audio_number, audio)
        form.setRowVisible(self.keep_all_audio, multi)
        form.setRowVisible(self.keep_source_subtitles, subtitles)
        self.audio_number.setEnabled(not (multi and self.keep_all_audio.isChecked()))

    def inspect_tracks(self):
        row = self.files.currentRow()
        if row < 0 or self.worker:
            return
        from .media_track_window import MediaTrackWindow

        source = self.paths[row]
        extraction = self.operation.currentData() == "streams"
        kinds = tuple(kind for kind, item in self.extract_types.items() if item.isChecked())
        dialog = MediaTrackWindow(self, source, extraction=extraction, pick_audio=self.track_capabilities()[0],
                                  kinds=kinds, selected=self.track_choices.get(source, ()))
        if dialog.exec() == QDialog.DialogCode.Accepted:
            if extraction:
                self.track_choices[source] = dialog.result_indices
            elif dialog.audio_number is not None and self.track_capabilities()[0]:
                self.keep_all_audio.setChecked(False)
                self.audio_number.setValue(dialog.audio_number)
                self.preserve_toggle.setChecked(True)
        dialog.deleteLater()
        self._refresh_actions()

    def clear_tracks(self):
        row = self.files.currentRow()
        if row >= 0:
            self.track_choices.pop(self.paths[row], None)
            self._refresh_actions()

    def update_picture_controls(self):
        mode = self.frame_mode.currentData()
        frame_form = self.frame_settings.layout()
        frame_form.labelForField(self.frame_start).setText(tr("Zaman") if mode == "single" else tr("Başlangıç"))
        frame_form.setRowVisible(self.frame_end, mode != "single")
        frame_form.setRowVisible(self.frame_interval, mode == "interval")
        frame_form.setRowVisible(self.frame_quality, self.format.currentData() in ("jpg", "jpeg"))
        slideshow = self.slideshow_settings.layout()
        operation = self.operation.currentData()
        selected = self.profiles.get(self.profile_key(), [])
        formats = [profile.format for profile in selected] or [self.format.currentData()]
        joining_pictures = operation == "join" and not self.uses_join_copy() and any(fmt in VIDEO_FORMATS for fmt in formats) and any(
            is_join_picture(path) for path in self.paths
        )
        self.join_gaps_button.setVisible(operation == "join" and not self.uses_join_copy()
                                         and any(fmt in AUDIO_FORMATS for fmt in formats))
        available_intro = self.intro_available()
        self.intro_toggle.setVisible(available_intro)
        self.intro_settings.setVisible(available_intro and self.intro_toggle.isChecked())
        self.slideshow_settings.setVisible(operation == "slideshow" or joining_pictures)
        slideshow.setRowVisible(self.slide_seconds, not self.single_frame_slide.isChecked())
        can_use_audio = False
        if operation == "slideshow":
            can_use_audio = any(profile.format != "gif" and not profile.encoding.mute for profile in selected) if selected else (
                formats[0] != "gif" and not self.encoding_panel.options().mute
            )
        slideshow.setRowVisible(self.slide_audio_row, can_use_audio)

    def intro_available(self) -> bool:
        return (self.operation.currentData() == "join" and not self.uses_join_copy()
                and all(fmt in VIDEO_FORMATS for fmt, _ in self.configured_outputs()))

    def uses_join_copy(self) -> bool:
        return self.operation.currentData() == "join" and self.join_copy.isChecked()

    def profile_key(self) -> tuple[str, str]:
        operation = self.operation.currentData()
        return operation, self.subtitle_mode.currentData() if operation == "subtitles" else ""

    def update_profiles(self):
        selected = [] if self.uses_join_copy() else self.profiles.get(self.profile_key(), [])
        count = len(selected)
        self.profiles_button.setText(tr("Çıktı profilleri ({count})", count=count) if count else tr("Çıktı profilleri"))
        self.profiles_hint.setVisible(bool(count))
        self.update_edits()
        self.update_picture_controls()
        self.update_music_controls()

    def update_edits(self):
        available = self.operation.currentData() in EDITABLE_OPERATIONS
        self.edits_toggle.setVisible(available)
        self.edits_panel.setVisible(available and self.edits_toggle.isChecked())
        if available:
            selected = self.profiles.get(self.profile_key(), [])
            streams = [(profile.format, profile.encoding.mute) for profile in selected]
            if not streams:
                streams = [(self.format.currentData(), self.encoding_panel.options().mute)]
            self.edits_panel.show_stream_controls(
                video=any(fmt in VIDEO_FORMATS for fmt, _ in streams),
                audio=any(fmt != "gif" and not muted for fmt, muted in streams),
            )

    def choose_profiles(self):
        from .media_profile_window import MediaProfileWindow

        key = self.profile_key()
        formats = tuple(self.format.itemData(index) for index in range(self.format.count()))
        current = self.format.currentData(), self.encoding_panel.options(), self.hls_segment.value()
        dialog = MediaProfileWindow(self, self.profile_settings, key[0], formats, current, self.profiles.get(key, []))
        if dialog.exec() == QDialog.DialogCode.Accepted:
            for other_key, previous in self.profiles.items():
                self.profiles[other_key] = [profile for profile in previous if profile.name not in dialog.deleted_names]
            self.profiles[key] = dialog.chosen
            self.update_profiles()
        dialog.deleteLater()

    def choose_join_gaps(self):
        if self.worker or len(self.paths) < 2:
            return
        from .audio_gap_window import AudioGapWindow

        dialog = AudioGapWindow(self, self.paths[:-1], self.join_gap_durations)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.join_gap_durations.update(dialog.gaps())
        dialog.deleteLater()

    def save_queue(self):
        if self.worker or not self.paths:
            return
        try:
            configurations = self.conversion_options()
            if destination := choose_queue_file(self, save=True):
                save_media_plan(destination, MediaPlan(self.paths.copy(), configurations, self.output_dir, self.track_choices.copy()))
                self.notice.setText(tr("Kuyruk kaydedildi. {name}", name=destination.name))
        except (OSError, MediaError, ValueError) as error:
            self.notice.setText(str(error))

    def load_queue(self):
        if self.worker:
            return
        document = choose_queue_file(self, save=False)
        if document is None:
            return
        try:
            plan = load_media_plan(document)
            operation = plan.configurations[0].operation
            supported = media_inputs(operation)
            paths = [path for path in plan.sources if path.is_file() and path.suffix.lower()[1:] in supported]
            missing = len(plan.sources) - len(paths)
            if not paths or (missing and operation not in BATCH_OPERATIONS):
                raise MediaError(tr("Bu kuyruk için gerekli kaynak dosyaları bulunamadı."))
        except (OSError, MediaError, ValueError) as error:
            self.notice.setText(str(error))
            return
        self.paths = paths
        self.track_choices = {path: plan.tracks[path] for path in paths if path in plan.tracks}
        with QSignalBlocker(self.files):
            self.files.clear()
            for path in self.paths:
                self.files.addItem(path.name)
                self.files.item(self.files.count() - 1).setToolTip(str(path))
            self.files.setCurrentRow(0)
        self.output_dir = plan.output_dir
        self.refresh_output_location()
        self.restore_configurations(plan.configurations)
        self.queue_completion.setCurrentIndex(0)
        self.outputs = []
        self.errors = 0
        self.results_button.hide()
        self.progress_bar.setValue(0)
        self._refresh_actions()
        message = trn("Kuyruk açıldı. {count} dosya hazır.", len(paths))
        if missing:
            message = tr("{first} {second}", first=message, second=trn("{count} dosya atlandı.", missing))
        self.notice.setText(message)

    def restore_configurations(self, configurations: list[MediaOptions]):
        first = configurations[0]
        self.join_copy.setChecked(first.join_copy)
        _set_choice(self.subtitle_mode, "track" if first.subtitle and not first.subtitle.burn else "burn")
        _set_choice(self.operation, first.operation)
        _set_choice(self.format, first.output_format)
        self.profiles[self.profile_key()] = [
            OutputProfile(item.output_label, item.output_format, item.encoding, item.hls_segment)
            for item in configurations if item.output_label is not None
        ]
        self.encoding_panel.restore(first.encoding)
        self.encoding_toggle.setChecked(first.encoding != EncodingOptions())
        self.edits_panel.restore(first.edits)
        self.edits_toggle.setChecked(first.edits != EditOptions())
        self.hls_segment.setValue(first.hls_segment)
        self.start_time.setValue(first.start)
        self.end_time.setValue(first.end or 0)
        self.area_interval.setChecked(first.operation in AREA_EFFECTS and bool(first.start or first.end))
        self.extract_interval.setChecked(first.operation == "streams" and bool(first.start or first.end))
        self.segment_time.setValue(first.segment)
        _set_choice(self.segment_method, "size" if first.segment_mib is not None else "duration")
        if first.segment_mib is not None:
            self.segment_size.setValue(first.segment_mib)
        if first.region and first.operation == "crop":
            for field, value in zip(self.region_fields, first.region):
                field.setValue(value)
        elif first.region and first.operation in AREA_EFFECTS:
            self.area_table.setRowCount(0)
            for region in (first.region, *first.additional_regions):
                self.add_area()
                row = self.area_table.rowCount() - 1
                for column, value in enumerate(region):
                    self.area_table.cellWidget(row, column).setValue(value)
        self.blur_strength.setValue(first.blur_strength)
        frames = first.frames
        _set_choice(self.frame_mode, frames.mode)
        self.frame_start.setValue(frames.start)
        self.frame_end.setValue(frames.end or 0)
        self.frame_interval.setValue(frames.interval)
        self.frame_quality.setValue(frames.quality)
        self.single_frame_slide.setChecked(first.picture_video.seconds == 0)
        if first.picture_video.seconds:
            self.slide_seconds.setValue(first.picture_video.seconds)
        self.slide_audio.setText(str(first.picture_video.soundtrack or ""))
        self.intro_toggle.setChecked(first.intro is not None)
        if first.intro:
            self.intro_title.setText(first.intro.title)
            self.intro_author.setText(first.intro.author)
            self.intro_duration.setValue(first.intro.duration)
        self.keep_all_audio.setChecked(first.tracks.all_audio)
        self.keep_source_subtitles.setChecked(first.tracks.keep_subtitles)
        self.preserve_toggle.setChecked(bool(first.tracks.audio_number or first.tracks.all_audio or first.tracks.keep_subtitles))
        self.audio_number.setValue(first.tracks.audio_number or 0)
        self.mux_keep_audio.setChecked(first.tracks.mux_keep_source_audio)
        _set_choice(self.mux_loop, first.mux_loop)
        for kind, item in self.extract_types.items():
            item.setChecked(kind in first.tracks.extract_kinds)
        self.separate_four.setChecked(first.four_stems)
        gaps = next((item.join_gaps for item in configurations if item.join_gaps), ())
        self.join_gap_durations = dict(zip(self.paths, gaps))
        bank = next((item.midi_soundfont for item in configurations if item.midi_soundfont), None)
        self.midi_soundfont.setText(str(bank or ""))
        self.restore_media_assets(first)
        self.update_operation()

    def restore_media_assets(self, options: MediaOptions):
        if options.watermark:
            watermark = options.watermark
            self.logo_path.setText(str(watermark.source))
            _set_choice(self.watermark_position, "custom" if watermark.offset is not None else watermark.position)
            if watermark.offset is not None:
                for field, fraction in zip(self.watermark_offsets, watermark.offset):
                    field.setValue(fraction * 100)
            self.watermark_width.setValue(watermark.width_percent)
            self.watermark_opacity.setValue(watermark.opacity)
            self.watermark_inset.setValue(watermark.inset)
        if options.subtitle:
            subtitle = options.subtitle
            _set_choice(self.subtitle_source, "external" if subtitle.source else "embedded")
            self.subtitle_path.setText(str(subtitle.source or ""))
            self.subtitle_stream.setValue(subtitle.stream_index + 1)
            self.subtitle_font.setValue(subtitle.font_size or 0)
            self.set_subtitle_color(subtitle.color)
            self.set_subtitle_outline(subtitle.outline_color)
            self.subtitle_outline_size.setValue(subtitle.outline_size if subtitle.outline_size is not None else -1)
        self.music_toggle.setChecked(options.music is not None)
        if options.music:
            music = options.music
            _set_choice(self.music_source, "folder" if music.random_folder else "file")
            (self.music_folder if music.random_folder else self.music_path).setText(str(music.source))
            self.music_volume.setValue(round(music.volume * 100))
            self.music_with_source.setChecked(music.mix_with_source)
            self.music_repeat.setChecked(music.repeat)
        fields = dict(options.tags.fields)
        for key, field in self.tag_fields.items():
            field.setText(fields.get(key, ""))
        self.clear_tags.setChecked(options.tags.clear_tags)
        self.remove_cover.setChecked(options.tags.remove_cover)
        self.cover_path.setText(str(options.tags.cover or ""))

    def choose_files(self):
        operation = self.operation.currentData()
        patterns = " ".join(f"*.{ext}" for ext in sorted(media_inputs(operation)))
        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("Dosyaları seçin"), "", tr("Desteklenen dosyalar ({patterns});;Tüm dosyalar (*)", patterns=patterns),
        )
        self.add_paths([Path(path) for path in paths])

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Dosyaların bulunduğu klasörü seçin"))
        if folder:
            self.add_paths([Path(folder)])

    def add_paths(self, paths: list[Path]):
        if self.worker:
            return
        operation = self.operation.currentData()
        supported = media_inputs(operation)
        entries = []
        try:
            for path in paths:
                if path.is_dir():
                    entries.extend(sorted((item for item in path.iterdir() if item.suffix.lower().lstrip(".") in supported),
                                          key=natural_name))
                else:
                    entries.append(path)
        except OSError as error:
            self.notice.setText(str(error))
            return
        skipped = 0
        for path in entries:
            path = path.resolve()
            if not path.is_file() or path.suffix.lower().lstrip(".") not in supported:
                skipped += 1
            elif path not in self.paths:
                self.paths.append(path)
                self.files.addItem(path.name)
                self.files.item(self.files.count() - 1).setToolTip(str(path))
        if self.paths and self.files.currentRow() < 0:
            self.files.setCurrentRow(0)
        if skipped:
            self.notice.setText(trn("{count} desteklenmeyen öğe atlandı.", skipped))
        elif self.paths:
            self.notice.setText("")
        self.update_picture_controls()
        if self.paths and self.format.currentData() in VIDEO_FORMATS and all(path.suffix.lower()[1:] in MIDI_INPUTS for path in self.paths):
            _set_choice(self.format, "wav")
        self._refresh_actions()

    def move_file(self, delta: int):
        index = self.files.currentRow()
        target = index + delta
        if self.worker or index < 0 or not 0 <= target < len(self.paths):
            return
        item = self.files.takeItem(index)
        self.paths.insert(target, self.paths.pop(index))
        self.files.insertItem(target, item)
        self.files.setCurrentRow(target)
        self._refresh_actions()

    def remove_file(self):
        index = self.files.currentRow()
        if not self.worker and index >= 0:
            removed = self.paths.pop(index)
            self.track_choices.pop(removed, None)
            self.join_gap_durations.pop(removed, None)
            self.files.takeItem(index)
            self.update_picture_controls()
            self._refresh_actions()

    def sort_files(self, mode: str):
        if self.worker or len(self.paths) < 2:
            return
        current = self.files.currentRow()
        selected = self.paths[current] if current >= 0 else None
        with QSignalBlocker(self.files):
            items = {path: self.files.takeItem(0) for path in self.paths}
            self.paths.sort(key=lambda path: queue_order(path, mode))
            for path in self.paths:
                self.files.addItem(items[path])
            self.files.setCurrentRow(self.paths.index(selected) if selected else 0)
        self._refresh_actions()

    def play(self):
        row = self.files.currentRow()
        if row < 0:
            return
        source = self.paths[row]
        if self.operation.currentData() == "slideshow" or is_join_picture(source):
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(source)))
            return
        mark_range = self.uses_timing()
        if not mark_range and self.playback is not None:
            self.playback(source)
            return

        from .player_window import PlayerWindow

        dialog = PlayerWindow(self, source, mark_range=mark_range, output_settings=self.profile_settings)
        if mark_range:
            dialog.start_marked.connect(self.start_time.setValue)
            dialog.end_marked.connect(self.end_time.setValue)
        dialog.exec()
        dialog.deleteLater()

    def pick_region(self):
        row = self.files.currentRow()
        operation = self.operation.currentData()
        if self.worker or row < 0 or (operation != "crop" and operation not in AREA_EFFECTS):
            return
        from .player_window import PlayerWindow
        from .region_canvas import RegionCanvas

        fields = self.region_fields
        if operation in AREA_EFFECTS:
            selected = self.area_table.currentRow()
            if selected < 0:
                return
            fields = [self.area_table.cellWidget(selected, column) for column in range(4)]
        canvas = RegionCanvas(tuple(field.value() for field in fields), margin=2 if operation == "delogo" else 0,
                              shade_outside=operation == "crop")
        dialog = PlayerWindow(self, self.paths[row], canvas=canvas, output_settings=self.profile_settings)
        if dialog.exec() == QDialog.DialogCode.Accepted and (region := canvas.region()) is not None:
            for field, value in zip(fields, region):
                field.setValue(value)
        dialog.deleteLater()

    def refresh_watermark_controls(self, *_):
        position = self.watermark_position.currentData()
        form = self.watermark_settings.layout()
        for field in self.watermark_offsets:
            form.setRowVisible(field, position == "custom")
        form.setRowVisible(self.watermark_inset, position not in ("center", "custom"))
        self.pick_logo.setEnabled(self.worker is None and self.files.currentRow() >= 0 and bool(self.logo_path.text()))

    def watermark_options(self) -> WatermarkOptions:
        if not self.logo_path.text():
            raise MediaError(tr("Filigran olarak kullanılacak görseli seçin."))
        position = self.watermark_position.currentData()
        offset = None
        if position == "custom":
            position = "bottom-right"
            offset = tuple(field.value() / 100 for field in self.watermark_offsets)
        return WatermarkOptions(
            Path(self.logo_path.text()), position, self.watermark_width.value(),
            self.watermark_opacity.value(), self.watermark_inset.value(), offset,
        )

    def pick_watermark(self):
        row = self.files.currentRow()
        if self.worker or row < 0:
            return
        from .player_window import PlayerWindow
        from .watermark_canvas import WatermarkCanvas

        try:
            canvas = WatermarkCanvas(self.watermark_options())
        except (MediaError, ValueError, OSError) as error:
            self.notice.setText(str(error))
            return
        dialog = PlayerWindow(self, self.paths[row], canvas=canvas, output_settings=self.profile_settings)
        if dialog.exec() == QDialog.DialogCode.Accepted and canvas.selection_valid():
            for field, fraction in zip(self.watermark_offsets, canvas.offset):
                field.setValue(fraction * 100)
            self.watermark_position.setCurrentIndex(self.watermark_position.findData("custom"))
        dialog.deleteLater()

    @property
    def output_directory(self) -> Path | None:
        return self.output_dir or default_output_directory(self.profile_settings)

    def refresh_output_location(self):
        self.location.setText(str(self.output_directory) if self.output_directory else tr("Kaynak klasörü / Formatlas"))

    def choose_output(self):
        path = QFileDialog.getExistingDirectory(self, tr("Çıktı klasörü"), str(self.output_directory or ""))
        if path:
            self.output_dir = Path(path)
            self.refresh_output_location()

    def reset_output(self):
        self.output_dir = None
        self.refresh_output_location()

    def _refresh_actions(self):
        row = self.files.currentRow()
        idle = self.worker is None
        self.move_up.setEnabled(idle and row > 0)
        self.move_down.setEnabled(idle and 0 <= row < len(self.paths) - 1)
        self.remove.setEnabled(idle and row >= 0)
        self.sort_button.setEnabled(idle and len(self.paths) > 1)
        self.queue_button.setEnabled(idle)
        self.save_plan_action.setEnabled(bool(self.paths))
        selected_midi = row >= 0 and self.paths[row].suffix.lower()[1:] in MIDI_INPUTS
        self.play_button.setEnabled(row >= 0 and not selected_midi)
        self.pick_crop.setEnabled(idle and row >= 0)
        self.pick_area.setEnabled(idle and row >= 0)
        self.join_gaps_button.setEnabled(idle and len(self.paths) > 1)
        self.refresh_watermark_controls()
        operation = self.operation.currentData()
        self.midi_controls.setVisible(operation in MIDI_OPERATIONS and any(path.suffix.lower()[1:] in MIDI_INPUTS for path in self.paths))
        picture = 0 <= row < len(self.paths) and (operation == "slideshow" or is_join_picture(self.paths[row]))
        self.play_button.setText(tr("Görseli aç") if picture else tr("Oynat"))
        mux_video = operation == "mux" and (not self.paths or not is_join_picture(self.paths[0]))
        self.mux_keep_audio.setVisible(mux_video)
        self.mux_loop_settings.setVisible(mux_video)
        self.inspect_button.setVisible(operation == "streams" or operation in AUDIO_SELECTION_OPERATIONS)
        self.inspect_button.setEnabled(idle and row >= 0 and not selected_midi)
        count = len(self.track_choices.get(self.paths[row], ())) if 0 <= row < len(self.paths) else 0
        self.track_pick_status.setText(trn("Bu dosyada {count} kanal seçili.", count))
        self.track_pick_status.setVisible(bool(count))
        self.clear_track_pick.setVisible(bool(count))
        self.clear_track_pick.setEnabled(idle)
        self.folder_button.setEnabled(idle)
        self.run_button.setEnabled(idle and bool(self.paths))

    def conversion_options(self) -> list[MediaOptions]:
        return self._conversion_options(self.output_directory)

    def _conversion_options(self, destination: Path | None) -> list[MediaOptions]:
        operation = self.operation.currentData()
        watermark = self.watermark_options() if operation == "watermark" else None
        subtitle = None
        if operation == "subtitles":
            source = None
            if self.subtitle_source.currentData() == "external":
                if not self.subtitle_path.text():
                    raise MediaError(tr("Bir altyazı dosyası seçin."))
                source = Path(self.subtitle_path.text())
            burn = self.subtitle_mode.currentData() == "burn"
            subtitle = SubtitleOptions(
                source=source, stream_index=self.subtitle_stream.value() - 1, burn=burn,
                font_size=(self.subtitle_font.value() or None) if burn else None,
                color=self.subtitle_color.property("subtitleColor") if burn else None,
                outline_color=self.subtitle_outline.property("subtitleColor") if burn else None,
                outline_size=self.subtitle_outline_size.value() if burn and self.subtitle_outline_size.value() >= 0 else None,
            )
        profiles = [] if self.uses_join_copy() else self.profiles.get(self.profile_key(), [])
        configurations = [(profile.format, profile.encoding, profile.hls_segment, profile.name) for profile in profiles]
        if not configurations:
            configurations = [(self.format.currentData(), self.encoding_panel.options(), self.hls_segment.value(), None)]
        edits = self.edits_panel.options() if operation in EDITABLE_OPERATIONS else EditOptions()
        frames = FrameExportOptions()
        if operation == "frames":
            mode = self.frame_mode.currentData()
            end = self.frame_end.value() if mode != "single" else 0
            frames = FrameExportOptions(mode, self.frame_start.value(), end or None,
                                        self.frame_interval.value(), self.frame_quality.value())
        picture_video = PictureVideoOptions()
        if operation in ("slideshow", "join"):
            picture_video = PictureVideoOptions(0 if self.single_frame_slide.isChecked() else self.slide_seconds.value(),
                                                Path(self.slide_audio.text()) if operation == "slideshow" and self.slide_audio.text() else None)
        audio, multi, subtitles = self.track_capabilities()
        all_audio = multi and self.keep_all_audio.isChecked()
        kinds = tuple(kind for kind, item in self.extract_types.items() if item.isChecked())
        if operation == "streams" and not kinds and any(path not in self.track_choices for path in self.paths):
            raise MediaError(tr("Her dosya için ayırmak istediğiniz kanalları veya kanal türlerini seçin."))
        tracks = TrackOptions(
            audio_number=(self.audio_number.value() or None) if audio and not all_audio else None,
            all_audio=all_audio, keep_subtitles=subtitles and self.keep_source_subtitles.isChecked(),
            extract_kinds=kinds or tuple(TRACK_LABELS),
            mux_keep_source_audio=operation == "mux" and self.mux_keep_audio.isChecked(),
        )
        segment_mib = self.segment_size.value() if operation == "split" and self.segment_method.currentData() == "size" else None
        timed = self.uses_timing()
        end = self.end_time.value() if timed else None
        if (operation == "streams" or operation in AREA_EFFECTS) and end == 0:
            end = None
        region = tuple(field.value() for field in self.region_fields) if operation == "crop" else None
        additional_regions = ()
        if operation in AREA_EFFECTS:
            regions = tuple(tuple(self.area_table.cellWidget(row, column).value() for column in range(4))
                            for row in range(self.area_table.rowCount()))
            region, additional_regions = regions[0], regions[1:]
        tags = MediaTagOptions()
        if operation == "tags":
            fields = tuple((key, field.text()) for key, field in self.tag_fields.items() if field.text())
            remove = self.remove_cover.isChecked()
            cover = Path(self.cover_path.text()) if self.cover_path.text() and not remove else None
            tags = MediaTagOptions(fields=fields, clear_tags=self.clear_tags.isChecked(), cover=cover, remove_cover=remove)
        music = None
        if self.music_available() and self.music_toggle.isChecked():
            from_folder = self.music_source.currentData() == "folder"
            source = self.music_folder.text() if from_folder else self.music_path.text()
            if not source:
                raise MediaError(
                    tr("Arka plan müziği için bir klasör seçin.") if from_folder else
                    tr("Arka plan için bir ses dosyası seçin.")
                )
            music = MusicOptions(Path(source), self.music_volume.value() / 100, self.music_with_source.isChecked(),
                                 self.music_repeat.isChecked(), random_folder=from_folder)
        intro = IntroOptions(self.intro_title.text(), self.intro_author.text(), self.intro_duration.value()) if (
            self.intro_available() and self.intro_toggle.isChecked()
        ) else None
        gaps = tuple(self.join_gap_durations.get(path, 0) for path in self.paths[:-1]) if (
            operation == "join" and not self.uses_join_copy()
        ) else ()
        mux_loop = self.mux_loop.currentData() if operation == "mux" and not is_join_picture(self.paths[0]) else None
        midi_bank = Path(self.midi_soundfont.text()) if self.midi_soundfont.text() and not self.midi_controls.isHidden() else None
        return [MediaOptions(
            operation, fmt, destination or self.paths[0].parent / "Formatlas",
            start=self.start_time.value() if timed else 0, end=end,
            segment=self.segment_time.value(),
            region=region, encoding=encoding,
            watermark=watermark, subtitle=subtitle, hls_segment=hls_segment, output_label=name, edits=edits,
            frames=frames, picture_video=picture_video, tracks=tracks, segment_mib=segment_mib, tags=tags,
            four_stems=operation == "separate" and self.separate_four.isChecked(),
            additional_regions=additional_regions, blur_strength=self.blur_strength.value(),
            music=music, intro=intro, join_copy=self.uses_join_copy(),
            join_gaps=gaps if fmt in AUDIO_FORMATS and any(gaps) else (), mux_loop=mux_loop,
            midi_soundfont=midi_bank if fmt in AUDIO_FORMATS and not self.uses_join_copy() else None,
        ) for fmt, encoding, hls_segment, name in configurations]

    def start(self):
        if self.worker or not self.paths:
            return
        destination = self.output_directory
        try:
            options = self._conversion_options(destination)
            media_tool("ffmpeg")
            media_tool("ffprobe")
        except (MediaError, ValueError) as error:
            self.notice.setText(str(error))
            return
        self.queue_completion.begin()
        self.outputs = []
        self.errors = 0
        for index, path in enumerate(self.paths):
            item = self.files.item(index)
            item.setText(path.name)
            item.setData(Qt.ItemDataRole.UserRole, None)
            item.setToolTip(str(path))
        self.worker = MediaThread(self.paths.copy(), options, destination is None, self.track_choices.copy(),
                                  workers=self.parallel_jobs.value())
        self.worker.started_files.connect(lambda rows: self._mark(rows, tr("İşleniyor"), running=True))
        self.worker.completed.connect(self._completed)
        self.worker.progress.connect(self.progress_bar.setValue)
        self.worker.finished.connect(self._finished)
        self.settings.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.cancel_button.show()
        self.results_button.hide()
        self.progress_bar.setValue(0)
        self.progress_bar.show()
        self.activity.start()
        self.notice.setText(tr("İşleniyor…"))
        self._refresh_actions()
        self.worker.start()

    def _mark(self, rows: list[int], status: str, details: str = "", *, running: bool = False):
        for row in rows:
            item = self.files.item(row)
            item.setText(tr("{name}  ·  {status}", name=self.paths[row].name, status=status))
            item.setData(Qt.ItemDataRole.UserRole, "running" if running else None)
            if details:
                item.setToolTip(details)

    def _completed(self, rows: list[int], paths: list[Path], failures: list[str]):
        self.outputs.extend(paths)
        self.errors += len(failures)
        details = "\n".join([*(str(path) for path in paths), *failures])
        status = tr("Tamamlandı") if not failures else tr("Kısmen tamamlandı") if paths else tr("Hata")
        if self.worker and self.worker.cancelled() and paths:
            status = tr("Kısmen tamamlandı")
        self._mark(rows, status, details)
        if failures:
            self.notice.setText(failures[-1])

    def _finished(self):
        stopped = self.worker.cancelled()
        self.worker.deleteLater()
        self.worker = None
        self.settings.setEnabled(True)
        self.progress_bar.hide()
        self.activity.stop()
        self.cancel_button.hide()
        self.results_button.setVisible(bool(self.outputs))
        if stopped:
            self.notice.setText(trn("Durduruldu. {count} çıktı oluşturuldu.", len(self.outputs)))
            for row, path in enumerate(self.paths):
                item = self.files.item(row)
                if item.data(Qt.ItemDataRole.UserRole) == "running" or item.text().endswith(f"  ·  {tr('İşleniyor')}"):
                    item.setText(path.name)
                    item.setData(Qt.ItemDataRole.UserRole, None)
        elif self.errors and self.outputs:
            self.notice.setText(tr(
                "{first} {second}",
                first=trn("{count} çıktı oluşturuldu.", len(self.outputs)),
                second=trn("{count} işlem başarısız.", self.errors),
            ))
        elif not self.errors:
            self.notice.setText(trn("{count} çıktı oluşturuldu.", len(self.outputs)))
        self._refresh_actions()
        summary = trn("{count} çıktı oluşturuldu.", len(self.outputs))
        if self.errors:
            summary = tr("{first} {second}", first=summary, second=trn("{count} işlem başarısız.", self.errors))
        self.queue_completion.complete(
            summary, cancelled=stopped or self.close_after_work, all_succeeded=bool(self.outputs) and not self.errors,
        )
        if self.close_after_work:
            super().reject()

    def cancel(self):
        if self.worker:
            self.worker.requestInterruption()
            self.cancel_button.setEnabled(False)
            self.notice.setText(tr("Durduruluyor…"))

    def retranslate_ui(self):
        self.encoding_panel.update_size_label()
        self.refresh_output_location()
        self.update_profiles()
        for index in range(self.watermark_position.count()):
            key = self.watermark_position.itemData(index)
            if key in WATERMARK_POSITIONS:
                self.watermark_position.setItemText(index, tc("position", WATERMARK_POSITIONS[key]))
        self._refresh_actions()

    def open_output(self):
        if self.outputs:
            output = self.outputs[-1]
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(output if output.is_dir() else output.parent)))

    def dragEnterEvent(self, event):
        if not self.worker and event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        if not self.worker:
            self.add_paths([Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()])
            event.acceptProposedAction()

    def reject(self):
        if self.worker:
            self.close_after_work = True
            self.cancel()
        else:
            super().reject()

    def closeEvent(self, event):
        if self.worker:
            self.close_after_work = True
            self.cancel()
            event.ignore()
        else:
            super().closeEvent(event)
