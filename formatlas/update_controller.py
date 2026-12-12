"""Check and prepare app updates without blocking the workspaces."""

import sys
import time

from PySide6.QtCore import QObject, QSettings, QThread, QTimer, Signal

from . import __version__
from .i18n import N_, retranslate_text, tr
from .updates import (UpdateError, UpdateRelease, check_for_update, needs_registration_update,
                      prepare_update, prepared_update)

AUTOMATIC_UPDATES_SETTING = "updates/automatic"
_LAST_CHECK_SETTING = "updates/lastCheck"
_DAY_SECONDS = 24 * 60 * 60
_READY_MESSAGE = N_("Güncelleme hazır. Bir sonraki açılışta kullanılacak.")


class UpdateJob(QThread):
    preparing = Signal(str)
    download_progress = Signal(str, int)

    def __init__(self, parent, release: UpdateRelease | None, install: bool, automatic: bool):
        super().__init__(parent)
        self.release = release
        self.install = install
        self.automatic = automatic
        self.checked = False
        self.ready = False
        self.cancelled = False
        self.error = ""
        self.installer = None
        self.sync_only = False

    def run(self):
        try:
            if self.release is None:
                self.release = check_for_update()
                self.checked = True
            release = self.release
            if self.sync_only and release is not None and release.version != __version__:
                return
            if release is not None and self.install and not self.isInterruptionRequested():
                self.preparing.emit(release.version)
                package = prepare_update(
                    release, cancelled=self.isInterruptionRequested,
                    progress=lambda percent: self.download_progress.emit(release.version, percent),
                )
                if package and package.suffix.lower() == ".msi":
                    self.installer = (release, package)
                self.ready = True
        except (UpdateError, OSError) as error:
            self.error = str(error)
        finally:
            self.cancelled = self.isInterruptionRequested()


class UpdateController(QObject):
    changed = Signal()

    def __init__(self, parent, settings: QSettings):
        super().__init__(parent)
        self.settings = settings
        self.can_install = sys.platform == "win32" and getattr(sys, "frozen", False)
        self.ready = self.can_install and prepared_update() is not None
        self.release: UpdateRelease | None = None
        self.job: UpdateJob | None = None
        self.download_percent: int | None = None
        self.installer = None
        self.relaunch = False
        self.status = tr(_READY_MESSAGE) if self.ready else ""
        self.timer = QTimer(self, interval=60 * 60 * 1000)
        self.timer.timeout.connect(self._check_automatically)

    def retranslate(self):
        if self.status:
            self.status = retranslate_text(self.status)
            self.changed.emit()

    @property
    def busy(self) -> bool:
        return self.job is not None

    @property
    def automatic(self) -> bool:
        return self.settings.value(AUTOMATIC_UPDATES_SETTING, False, type=bool)

    def set_automatic(self, enabled: bool):
        self.settings.setValue(AUTOMATIC_UPDATES_SETTING, enabled)
        if enabled:
            if self.can_install and self.release is not None and not self.busy and not self.ready:
                self._start_job(self.release, install=True, automatic=True)
            self.start_automatic_checks()
        else:
            self.timer.stop()
            if self.job is not None and self.job.automatic:
                self.job.requestInterruption()

    def start_automatic_checks(self):
        if self.can_install and self.automatic:
            self.timer.start()
            self._check_automatically()

    def finish_legacy_upgrade(self):
        if not self.can_install or self.busy or self.ready:
            return
        try:
            if needs_registration_update():
                self._start_job(None, install=True, automatic=False, sync_only=True)
        except (UpdateError, OSError) as error:
            self.status = str(error)
            self.changed.emit()

    def _check_automatically(self):
        if not self.can_install or not self.automatic or self.busy or self.ready:
            return
        last_check = self.settings.value(_LAST_CHECK_SETTING, 0, type=int)
        if not 0 <= time.time() - last_check < _DAY_SECONDS:
            self._start_job(None, install=True, automatic=True)

    def check(self):
        if not self.busy and not self.ready:
            self._start_job(None, install=False, automatic=False)

    def install(self):
        if self.can_install and self.release is not None and not self.busy and not self.ready:
            self._start_job(self.release, install=True, automatic=False)

    def stop(self):
        self.timer.stop()
        if self.job is not None:
            self.job.requestInterruption()

    def _start_job(self, release: UpdateRelease | None, *, install: bool, automatic: bool, sync_only=False):
        self.status = tr("Güncelleme hazırlanıyor…") if release is not None else tr("Güncellemeler denetleniyor…")
        self.job = UpdateJob(self, release, install, automatic)
        self.job.sync_only = sync_only
        self.job.preparing.connect(self._show_preparing)
        self.job.download_progress.connect(self._show_download_progress)
        self.job.finished.connect(self._finish_job)
        self.job.start()
        self.changed.emit()

    def _show_preparing(self, version: str):
        self.status = tr("Formatlas {version} indiriliyor ve hazırlanıyor…", version=version)
        self.changed.emit()

    def _show_download_progress(self, version: str, percent: int):
        self.download_percent = percent
        if percent == 100:
            self.status = tr("Formatlas {version} doğrulandı, paket hazırlanıyor…", version=version)
        self.changed.emit()

    def _finish_job(self):
        job = self.job
        self.job = None
        self.download_percent = None
        self.release = job.release
        if job.checked and not job.sync_only:
            self.settings.setValue(_LAST_CHECK_SETTING, int(time.time()))
        if job.ready and not job.cancelled:
            self.ready = True
            self.installer = job.installer
            self.status = (tr("Güncelleme hazır. Formatlas kapandığında Windows kurulum kaydı da güncellenecek.")
                           if self.installer else tr(_READY_MESSAGE))
        elif job.cancelled:
            self.status = tr("Güncelleme işlemi durduruldu.")
        elif job.error:
            self.status = job.error
        elif job.release is None:
            self.status = tr("En güncel sürüm yüklü.")
        else:
            if self.can_install:
                self.status = tr("Formatlas {version} hazır.", version=job.release.version)
            else:
                self.status = tr("Formatlas {version} hazır. Güncelleme hazırlamak için Windows paketini açın.",
                                 version=job.release.version)
        job.deleteLater()
        self.changed.emit()
