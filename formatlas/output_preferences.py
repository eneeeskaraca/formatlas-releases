"""Shared output folder preference for the application workspaces."""

from pathlib import Path

from PySide6.QtCore import QSettings

DEFAULT_OUTPUT_SETTING = "output/defaultDirectory"


def default_output_directory(settings: QSettings | None = None) -> Path | None:
    preferences = settings if settings is not None else QSettings("Formatlas", "Formatlas")
    value = preferences.value(DEFAULT_OUTPUT_SETTING)
    if not isinstance(value, str) or not value or "\0" in value:
        return None
    path = Path(value)
    return path if path.is_absolute() else None
