"""Application preferences in the main workspace."""

import sys
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLineEdit, QMessageBox, QProgressBar, QScrollArea, QVBoxLayout, QWidget,
)

from . import __version__
from .app import button, label, separator
from .explorer_menu import explorer_menu_enabled, set_current_explorer_menu
from .i18n import language_preference, tc, tr
from .output_preferences import DEFAULT_OUTPUT_SETTING, default_output_directory
from .project_info import DEVELOPER_NAME, GITHUB_PROFILE_URL, GITHUB_PROJECT_URL, GITHUB_USERNAME
from .startup import START_MINIMIZED_SETTING, START_WORKSPACE_SETTING, set_windows_startup, windows_startup_enabled
from .theme import theme_preference


class SettingsPage(QWidget):
    def __init__(self, parent, settings, workspaces, change_theme, updates, change_language=None):
        super().__init__(parent)
        self.settings = settings
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setObjectName("preferencesScroll")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        body = QWidget()
        body.setObjectName("preferencesBody")
        scroll.setWidget(body)
        panels = QVBoxLayout(body)
        panels.setContentsMargins(0, 0, 8, 0)
        row = QHBoxLayout()
        panels.addLayout(row)
        panels.addStretch()
        card = QFrame()
        card.setObjectName("card")
        card.setMaximumWidth(640)
        row.addWidget(card, 1)
        row.addStretch()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        theme = QComboBox()
        theme.setObjectName("appTheme")
        theme.addItem(tr("Açık"), "light")
        theme.addItem(tr("Koyu"), "dark")
        theme.addItem(tr("Windows temasını izle"), "system")
        theme.setCurrentIndex(theme.findData(theme_preference(settings)))
        theme.currentIndexChanged.connect(lambda: change_theme(theme.currentData()))
        theme_label = label(tr("Tema"), "fieldLabel")
        theme_label.setBuddy(theme)
        theme_row = QHBoxLayout()
        theme_row.addWidget(theme_label, 1)
        theme.setMinimumWidth(224)
        theme_row.addWidget(theme)
        layout.addLayout(theme_row)

        language = QComboBox()
        language.setObjectName("appLanguage")
        language.addItem(tr("Windows dilini izle"), "system")
        language.addItem("Türkçe", "tr")
        language.addItem("English", "en")
        language.setCurrentIndex(language.findData(language_preference(settings)))
        if change_language is not None:
            language.currentIndexChanged.connect(lambda: change_language(language.currentData()))
        language_label = label(tr("Dil"), "fieldLabel")
        language_label.setBuddy(language)
        language_row = QHBoxLayout()
        language_row.addWidget(language_label, 1)
        language.setMinimumWidth(224)
        language_row.addWidget(language)
        layout.addLayout(language_row)
        layout.addWidget(separator())

        output_label = label(tr("Varsayılan çıktı klasörü"), "fieldLabel")
        self.output = QLineEdit()
        self.output.setReadOnly(True)
        self.output.setPlaceholderText(tr("Aracın varsayılan klasörü"))
        output_label.setBuddy(self.output)
        layout.addWidget(output_label)
        output_row = QHBoxLayout()
        output_row.addWidget(self.output, 1)
        select_output = button(tr("Seç…"), self._choose_output, "chooseDefaultOutput")
        select_output.setAccessibleName(tr("Varsayılan çıktı klasörünü seç"))
        output_row.addWidget(select_output)
        self.reset_output = button(tr("Sıfırla"), self._reset_output, "resetDefaultOutput")
        self.reset_output.setAccessibleName(tr("Varsayılan çıktı klasörünü sıfırla"))
        output_row.addWidget(self.reset_output)
        layout.addLayout(output_row)
        self._show_output_location()
        layout.addWidget(separator())

        self.startup_heading = label(tc("settings", "Başlangıç"), "fieldLabel")
        layout.addWidget(self.startup_heading)
        workspace = QComboBox()
        workspace.setObjectName("startupWorkspace")
        workspace.addItem(tr("Son kullanılan bölüm"), "last")
        for key, title in workspaces.items():
            workspace.addItem(title, key)
        requested = workspace.findData(settings.value(START_WORKSPACE_SETTING, "images", type=str))
        workspace.setCurrentIndex(requested if requested >= 0 else workspace.findData("images"))
        workspace.currentIndexChanged.connect(lambda: settings.setValue(START_WORKSPACE_SETTING, workspace.currentData()))
        workspace_label = label(tr("Açılış ekranı"), "fieldLabel")
        workspace_label.setBuddy(workspace)
        workspace_row = QHBoxLayout()
        workspace_row.addWidget(workspace_label, 1)
        workspace.setMinimumWidth(224)
        workspace_row.addWidget(workspace)
        layout.addLayout(workspace_row)
        self.startup = QCheckBox(tr("Windows açıldığında otomatik başlat"))
        self.startup.setObjectName("windowsStartup")
        self.startup.setEnabled(sys.platform == "win32")
        self.startup.clicked.connect(self._update_startup)
        layout.addWidget(self.startup)
        minimized = QCheckBox(tr("Bildirim alanında küçültülmüş olarak başlat"))
        minimized.setObjectName("startMinimized")
        minimized.setChecked(settings.value(START_MINIMIZED_SETTING, False, type=bool))
        minimized.toggled.connect(lambda checked: settings.setValue(START_MINIMIZED_SETTING, checked))
        layout.addWidget(minimized)
        self.notice = label("", "notice", wrap=True)
        self.notice.hide()
        layout.addWidget(self.notice)

        layout.addWidget(separator())
        layout.addWidget(label(tr("Dosya Gezgini"), "fieldLabel"))
        self.explorer = QCheckBox(tr("Formatlas komutlarını sağ tık menüsünde göster"))
        self.explorer.setObjectName("explorerMenu")
        self.explorer.setEnabled(sys.platform == "win32")
        self.explorer.clicked.connect(self._update_explorer)
        layout.addWidget(self.explorer)
        self.explorer_notice = label("", "notice", wrap=True)
        self.explorer_notice.hide()
        layout.addWidget(self.explorer_notice)

        layout.addWidget(separator())
        self._build_update_controls(layout, updates)
        layout.addWidget(separator())
        self._build_developer_info(layout)

    def _build_update_controls(self, layout, updates):
        layout.addWidget(label(tr("Güncellemeler"), "fieldLabel"))
        actions = QHBoxLayout()
        actions.addWidget(label(tr("Yüklü sürüm {version}", version=__version__), "small"), 1)
        self.check_update = button(tr("Güncellemeleri denetle"), updates.check, "checkForUpdates")
        self.prepare_update = button(tr("Güncellemeyi hazırla"), updates.install, "prepareUpdate")
        self.apply_update = button(tr("Kapat ve güncelle"), self._apply_update, "applyUpdate")
        actions.addWidget(self.check_update)
        actions.addWidget(self.prepare_update)
        actions.addWidget(self.apply_update)
        layout.addLayout(actions)

        auto = QCheckBox(tr("Otomatik güncelle"))
        auto.setObjectName("automaticUpdates")
        auto.setChecked(updates.automatic)
        auto.setEnabled(updates.can_install)
        auto.toggled.connect(updates.set_automatic)
        layout.addWidget(auto)
        layout.addWidget(label(tr("Yeni sürüm arka planda indirilir. Kurulu sürüm, Formatlas kapandığında Windows üzerinden güncellenir."), "small", wrap=True))
        self.update_status = label("", "notice", wrap=True)
        self.update_status.setObjectName("updateStatus")
        layout.addWidget(self.update_status)
        self.update_progress = QProgressBar()
        self.update_progress.setObjectName("updateProgress")
        self.update_progress.setAccessibleName(tr("Güncelleme indirme ilerlemesi"))
        self.update_progress.setRange(0, 100)
        self.update_progress.setTextVisible(False)
        self.update_progress.setFixedHeight(8)
        layout.addWidget(self.update_progress)
        self.update_percentages = label("", "small")
        self.update_percentages.setObjectName("updatePercentages")
        layout.addWidget(self.update_percentages)
        updates.changed.connect(self._refresh_update_controls)
        self.updates = updates
        self._refresh_update_controls()

    def _apply_update(self):
        window = self.window()
        if window.busy or window._busy_pages():
            QMessageBox.information(self, "Formatlas", tr("Güncellemeden önce devam eden işlemlerin tamamlanmasını bekleyin."))
            return
        self.updates.relaunch = True
        window.close()

    def _refresh_update_controls(self):
        updates = self.updates
        self.check_update.setEnabled(not updates.busy and not updates.ready)
        self.check_update.setVisible(not updates.installer)
        self.apply_update.setVisible(bool(updates.installer))
        self.prepare_update.setVisible(updates.can_install and updates.release is not None and not updates.ready)
        self.prepare_update.setEnabled(not updates.busy)
        self.update_status.setText(updates.status)
        self.update_status.setVisible(bool(updates.status))
        percent = updates.download_percent
        if percent is not None:
            self.update_progress.setValue(percent)
            self.update_percentages.setText(tr("İndirilen %{percent} · Kalan %{remaining}", percent=percent, remaining=100 - percent))
        self.update_progress.setVisible(percent is not None)
        self.update_percentages.setVisible(percent is not None)

    def _build_developer_info(self, layout):
        row = QHBoxLayout()
        row.addWidget(label(tr("Geliştiren {name}", name=DEVELOPER_NAME), "fieldLabel"), 1)
        profile = button(f"@{GITHUB_USERNAME}", lambda: QDesktopServices.openUrl(QUrl(GITHUB_PROFILE_URL)), "developerGitHub")
        profile.setAccessibleName(tr("{name} GitHub profili", name=DEVELOPER_NAME))
        row.addWidget(profile)
        layout.addLayout(row)
        project = QHBoxLayout()
        project.addWidget(label(tr("Formatlas’ı beğendiyseniz projeye GitHub’da yıldız verebilirsiniz."), "small", wrap=True), 1)
        project.addWidget(button(tr("GitHub’da yıldız ver"), lambda: QDesktopServices.openUrl(QUrl(GITHUB_PROJECT_URL))))
        layout.addLayout(project)

    def _show_output_location(self):
        directory = default_output_directory(self.settings)
        self.output.setText(str(directory) if directory else "")
        self.output.setCursorPosition(0)
        self.output.setToolTip(self.output.text())
        self.reset_output.setEnabled(directory is not None)

    def _choose_output(self):
        current = default_output_directory(self.settings) or Path.home()
        directory = QFileDialog.getExistingDirectory(self, tr("Varsayılan çıktı klasörünü seçin"), str(current))
        if directory:
            self.settings.setValue(DEFAULT_OUTPUT_SETTING, directory)
            self._show_output_location()

    def _reset_output(self):
        self.settings.remove(DEFAULT_OUTPUT_SETTING)
        self._show_output_location()

    def refresh_windows_integrations(self):
        if sys.platform != "win32":
            return
        try:
            self.startup.setChecked(windows_startup_enabled())
        except OSError:
            self.startup.setEnabled(False)
            self.notice.setText(tr("Windows başlangıç ayarı okunamadı."))
            self.notice.show()
        else:
            self.startup.setEnabled(True)
            self.notice.hide()
        try:
            self.explorer.setChecked(explorer_menu_enabled())
        except OSError:
            self.explorer_notice.setText(tr("Formatlas sağ tık menüsünün durumu okunamadı."))
            self.explorer_notice.show()
        else:
            self.explorer_notice.hide()

    def _update_startup(self, checked: bool):
        try:
            set_windows_startup(checked)
        except OSError as error:
            self.startup.setChecked(not checked)
            self.notice.setText(tr("Windows başlangıç ayarı kaydedilemedi. {error}", error=error.strerror or error))
            self.notice.show()
        else:
            self.notice.hide()

    def retranslate_ui(self):
        self.startup_heading.setText(tc("settings", "Başlangıç"))
        self._refresh_update_controls()

    def _update_explorer(self, checked: bool):
        try:
            set_current_explorer_menu(checked)
        except OSError as error:
            try:
                self.explorer.setChecked(explorer_menu_enabled())
            except OSError:
                self.explorer.setChecked(not checked)
            self.explorer_notice.setText(tr("Formatlas sağ tık menüsü güncellenemedi. {error}", error=error.strerror or error))
            self.explorer_notice.show()
        else:
            self.explorer_notice.hide()
