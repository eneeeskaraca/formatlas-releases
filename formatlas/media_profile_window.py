"""Save and select the output profiles used by a media job."""

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout

from .app import button, label
from .i18n import tr
from .media import MediaError
from .media_profiles import OutputProfile, load_profiles, save_profiles


_PROFILES_KEY = "media/outputProfiles/v1"


class MediaProfileWindow(QDialog):
    def __init__(self, parent, settings, operation, formats, current, selected):
        super().__init__(parent)
        self.setWindowTitle(tr("Formatlas · Çıktı profilleri"))
        self.setObjectName("root")
        self.resize(595, 410)
        self.settings = settings
        self.operation = operation
        self.formats = formats
        self.current = current
        self.settings.sync()
        self.initial = settings.value(_PROFILES_KEY, "[]", type=str)
        self.saved_profiles = load_profiles(self.initial)
        available = {profile.name.casefold(): profile for profile in self.saved_profiles}
        available.update((profile.name.casefold(), profile) for profile in selected)
        self.profiles = list(available.values())
        self.deleted_names: set[str] = set()
        self.chosen: list[OutputProfile] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.addWidget(label(tr("Çıktı profilleri"), "section"))
        root.addWidget(label(tr("Bu çalıştırmada üretilecek çıktıları işaretleyin."), "small", wrap=True))
        self.items = QListWidget()
        self.items.setAccessibleName(tr("Kayıtlı çıktı profilleri"))
        root.addWidget(self.items, 1)
        selected_names = {profile.name for profile in selected}
        for profile in self.profiles:
            self.add_item(profile, profile.name in selected_names)

        self.name = QLineEdit()
        self.name.setObjectName("outputField")
        self.name.setPlaceholderText(tr("Yeni profil adı"))
        self.name.setAccessibleName(tr("Yeni profil adı"))
        self.name.setMaxLength(48)
        line = QHBoxLayout()
        line.addWidget(self.name, 1)
        self.add_button = button(tr("Geçerli ayarları kaydet"), self.add_profile, "add")
        line.addWidget(self.add_button)
        root.addLayout(line)
        details = OutputProfile("Geçerli", *self.current).details
        self.status = label(tr("Kaydedilecek ayarlar · {details}", details=details), "notice", wrap=True)
        root.addWidget(self.status)
        actions = QHBoxLayout()
        self.remove_button = button(tr("Profili sil"), self.remove_profile)
        actions.addWidget(self.remove_button)
        actions.addStretch()
        actions.addWidget(button(tr("Vazgeç"), self.reject))
        actions.addWidget(button(tr("Uygula"), self.accept, "convert"))
        root.addLayout(actions)
        self.items.currentRowChanged.connect(self.update_actions)
        self.update_actions()

    def add_item(self, profile, selected):
        text = f"{profile.name}  ·  {profile.details}"
        item = QListWidgetItem(text)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)
        if not profile.supports(self.operation, self.formats):
            # Keep incompatible profiles available for deletion and deselection.
            item.setText(tr("{text}  ·  Bu işleme uygun değil", text=text))
        item.setToolTip(item.text())
        self.items.addItem(item)

    def update_actions(self):
        self.remove_button.setEnabled(self.items.currentRow() >= 0)

    def add_profile(self):
        name = self.name.text().strip()
        fmt, encoding, segment = self.current
        try:
            profile = OutputProfile(name, fmt, encoding, segment)
            encoding.validate(fmt, self.operation)
            if any(saved.name.casefold() == name.casefold() for saved in (*self.profiles, *self.saved_profiles)):
                raise MediaError(tr("Bu profil adı zaten kullanılıyor."))
        except (MediaError, ValueError) as error:
            self.status.setText(str(error))
            return
        self.profiles.append(profile)
        self.saved_profiles.append(profile)
        self.deleted_names.discard(profile.name)
        self.add_item(profile, True)
        self.items.setCurrentRow(len(self.profiles) - 1)
        self.name.clear()
        self.status.setText(tr("{name} eklendi. Profilleri onaylamak için Uygula’yı seçin.", name=profile.name))

    def remove_profile(self):
        row = self.items.currentRow()
        if row >= 0:
            self.items.takeItem(row)
            removed = self.profiles.pop(row)
            if removed in self.saved_profiles:
                self.saved_profiles.remove(removed)
                self.deleted_names.add(removed.name)
            self.status.setText(tr("Profil silinecek. Değişiklikleri kaydetmek için Uygula’yı seçin."))

    def accept(self):
        chosen = [profile for i, profile in enumerate(self.profiles) if self.items.item(i).checkState() == Qt.CheckState.Checked]
        unavailable = [profile.name for profile in chosen if not profile.supports(self.operation, self.formats)]
        if unavailable:
            self.status.setText(tr("Bu işleme uygun olmayan profillerin işaretini kaldırın. {names}", names=", ".join(unavailable)))
            return
        if self.saved_profiles != load_profiles(self.initial):
            self.settings.sync()
            if self.settings.value(_PROFILES_KEY, "[]", type=str) != self.initial:
                self.status.setText(tr("Profiller başka bir pencerede güncellendi. Bu pencereyi yeniden açın."))
                return
            self.settings.setValue(_PROFILES_KEY, save_profiles(self.saved_profiles))
            self.settings.sync()
            if self.settings.status() != QSettings.Status.NoError:
                self.status.setText(tr("Profiller kaydedilemedi."))
                return
        self.chosen = chosen
        super().accept()
