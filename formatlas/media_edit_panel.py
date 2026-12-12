"""Controls for video and audio effects during conversion or trimming."""

from PySide6.QtWidgets import QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QPushButton, QWidget

from .i18n import tr
from .media_filters import COLOR_STYLES, EditOptions, VideoColorOptions


class MediaEditPanel(QWidget):
    def __init__(self):
        super().__init__()
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.speed = QDoubleSpinBox()
        self.speed.setRange(0.25, 4)
        self.speed.setSingleStep(0.25)
        self.speed.setSuffix("×")
        self.speed.setValue(1)
        form.addRow(tr("Oynatma hızı"), self.speed)
        self.reverse = QCheckBox(tr("Tersten kaydet"))
        form.addRow("", self.reverse)
        self.stabilization = self.level()
        form.addRow(tr("Sarsıntı giderme"), self.stabilization)
        self.video_denoise = self.level()
        form.addRow(tr("Görüntü parazitini azalt"), self.video_denoise)
        self.color_toggle = QPushButton(tr("Renk ve keskinlik"))
        self.color_toggle.setCheckable(True)
        form.addRow(self.color_toggle)
        self.color_controls = QWidget()
        colors = QFormLayout(self.color_controls)
        colors.setContentsMargins(0, 0, 0, 0)
        self.color_style = QComboBox()
        for style, title in COLOR_STYLES.items():
            self.color_style.addItem(tr(title), style)
        colors.addRow(tr("Renk filtresi"), self.color_style)
        self.brightness = self.color_number(-100, 100, 0, " %")
        self.contrast = self.color_number(0, 300, 100, " %")
        self.saturation = self.color_number(0, 300, 100, " %")
        self.gamma = self.color_number(0.1, 4, 1, "×")
        self.gamma.setSingleStep(0.05)
        self.sharpness = self.color_number(0, 150, 0, " %")
        colors.addRow(tr("Parlaklık"), self.brightness)
        colors.addRow(tr("Kontrast"), self.contrast)
        colors.addRow(tr("Doygunluk"), self.saturation)
        colors.addRow(tr("Gama"), self.gamma)
        colors.addRow(tr("Keskinlik"), self.sharpness)
        self.color_style.currentIndexChanged.connect(
            lambda: self.saturation.setEnabled(self.color_style.currentData() != "grayscale")
        )
        enhance = QPushButton(tr("Hafif iyileştir"))
        enhance.clicked.connect(self.enhance_colors)
        colors.addRow(enhance)
        form.addRow(self.color_controls)
        form.setRowVisible(self.color_controls, False)
        self.color_toggle.toggled.connect(lambda checked: form.setRowVisible(self.color_controls, checked))
        self.audio_denoise = self.level()
        form.addRow(tr("Ses gürültüsünü azalt"), self.audio_denoise)
        self.rotation = QComboBox()
        for text, angle in ((tr("Koru"), 0), (tr("90° sağa"), 90), ("180°", 180), (tr("90° sola"), 270)):
            self.rotation.addItem(text, angle)
        form.addRow(tr("Döndür"), self.rotation)
        self.flip_horizontal = QCheckBox(tr("Yatay aynala"))
        self.flip_vertical = QCheckBox(tr("Dikey aynala"))
        form.addRow("", self.flip_horizontal)
        form.addRow("", self.flip_vertical)
        self.fade_in = self.fade()
        self.fade_out = self.fade()
        form.addRow(tr("Açılış geçişi"), self.fade_in)
        form.addRow(tr("Kapanış geçişi"), self.fade_out)
        self.echo = QCheckBox(tr("Sese yankı ekle"))
        form.addRow("", self.echo)

    @staticmethod
    def level() -> QComboBox:
        combo = QComboBox()
        combo.addItems((tr("Kapalı"), tr("Hafif"), tr("Orta"), tr("Güçlü")))
        return combo

    @staticmethod
    def fade() -> QDoubleSpinBox:
        control = QDoubleSpinBox()
        control.setRange(0, 3600)
        control.setSingleStep(0.25)
        control.setSpecialValueText(tr("Kapalı"))
        control.setSuffix(tr(" sn"))
        return control

    @staticmethod
    def color_number(minimum: float, maximum: float, value: float, suffix: str) -> QDoubleSpinBox:
        control = QDoubleSpinBox()
        control.setRange(minimum, maximum)
        control.setValue(value)
        control.setSuffix(suffix)
        return control

    def enhance_colors(self):
        self.color_style.setCurrentIndex(0)
        self.brightness.setValue(2)
        self.contrast.setValue(108)
        self.saturation.setValue(108)
        self.gamma.setValue(1.08)
        self.sharpness.setValue(24)

    def options(self) -> EditOptions:
        color = VideoColorOptions(
            self.color_style.currentData(), self.brightness.value() / 100, self.contrast.value() / 100,
            self.saturation.value() / 100, self.gamma.value(), self.sharpness.value() / 100,
        ) if self.color_toggle.isChecked() and not self.color_toggle.isHidden() else VideoColorOptions()
        return EditOptions(
            speed=self.speed.value(), stabilization=self.stabilization.currentIndex(),
            video_denoise=self.video_denoise.currentIndex(), audio_denoise=self.audio_denoise.currentIndex(),
            rotate=self.rotation.currentData(), flip_horizontal=self.flip_horizontal.isChecked(),
            flip_vertical=self.flip_vertical.isChecked(), fade_in=self.fade_in.value(),
            fade_out=self.fade_out.value(), echo=self.echo.isChecked(), reverse=self.reverse.isChecked(),
            color=color,
        )

    def restore(self, options: EditOptions):
        self.speed.setValue(options.speed)
        self.reverse.setChecked(options.reverse)
        self.stabilization.setCurrentIndex(options.stabilization)
        self.video_denoise.setCurrentIndex(options.video_denoise)
        self.audio_denoise.setCurrentIndex(options.audio_denoise)
        self.rotation.setCurrentIndex(self.rotation.findData(options.rotate))
        self.flip_horizontal.setChecked(options.flip_horizontal)
        self.flip_vertical.setChecked(options.flip_vertical)
        self.fade_in.setValue(options.fade_in)
        self.fade_out.setValue(options.fade_out)
        self.echo.setChecked(options.echo)
        color = options.color
        self.color_toggle.setChecked(color != VideoColorOptions())
        self.color_style.setCurrentIndex(self.color_style.findData(color.style))
        self.brightness.setValue(color.brightness * 100)
        self.contrast.setValue(color.contrast * 100)
        self.saturation.setValue(color.saturation * 100)
        self.gamma.setValue(color.gamma)
        self.sharpness.setValue(color.sharpness * 100)

    def show_stream_controls(self, *, video: bool, audio: bool):
        form = self.layout()
        for control in (self.stabilization, self.video_denoise, self.rotation, self.flip_horizontal, self.flip_vertical):
            form.setRowVisible(control, video)
        form.setRowVisible(self.color_toggle, video)
        form.setRowVisible(self.color_controls, video and self.color_toggle.isChecked())
        for control in (self.audio_denoise, self.echo):
            form.setRowVisible(control, audio)
