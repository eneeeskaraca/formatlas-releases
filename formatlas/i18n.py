"""Runtime interface language for Formatlas.

Turkish source text is the translation key::

    tr("Dosya ekle")                                  # "Add files" in English
    tr("{name} kaydedildi.", name=recipe.name)        # named placeholders only
    trn("{count} dosya dönüştürüldü.", count)         # English singular/plural
    N_("Video bölgesi")                               # mark a module constant; call tr() where it is shown

Every rendered string is remembered, so :func:`retranslate_widgets` can switch the
visible interface to another language without rebuilding windows.
"""

from __future__ import annotations

import os
import threading
from collections import OrderedDict
from collections.abc import Iterable

from PySide6.QtCore import QLocale, QObject, Signal

LANGUAGE_SETTING = "appearance/language"
LANGUAGES = ("tr", "en")
LANGUAGE_PREFERENCES = ("system", "tr", "en")
LANGUAGE_OVERRIDE = "FORMATLAS_LANGUAGE"
_RENDERED_LIMIT = 20_000

_language = "tr"
_lock = threading.RLock()
_rendered: OrderedDict[str, tuple[str, dict, int | None]] = OrderedDict()


def N_(text: str) -> str:
    """Mark text for translation without translating it yet."""
    return text


def _catalog(language: str) -> dict | None:
    if language == "en":
        from .locale_en import MESSAGES
        return MESSAGES
    return None


def _render(source: str, language: str, values: dict, count: int | None, context: str = "") -> str:
    text = source
    catalog = _catalog(language)
    if catalog is not None:
        translated = catalog.get((context, source)) if context else None
        if translated is None:
            translated = catalog.get(source)
        if isinstance(translated, (tuple, list)):
            text = translated[0] if count == 1 else translated[1]
        elif translated:
            text = translated
    if values or count is not None:
        arguments = dict(values)
        if count is not None:
            arguments.setdefault("count", count)
        text = text.format(**arguments)
    return text


def _remember(text: str, source: str, values: dict, count: int | None, context: str = "") -> None:
    with _lock:
        _rendered[text] = (source, values, count, context)
        _rendered.move_to_end(text)
        while len(_rendered) > _RENDERED_LIMIT:
            _rendered.popitem(last=False)


def tr(source: str, /, **values) -> str:
    """Translate Turkish source text into the active language."""
    text = _render(source, _language, values, None)
    _remember(text, source, values, None)
    return text


def tc(context: str, source: str, /, **values) -> str:
    """Translate Turkish source text using a disambiguation context."""
    text = _render(source, _language, values, None, context)
    _remember(text, source, values, None, context)
    return text


def trn(source: str, count: int, /, **values) -> str:
    """Translate text whose English form depends on ``count``."""
    text = _render(source, _language, values, count)
    _remember(text, source, values, count)
    return text


def retranslate_text(text: str) -> str:
    """Render text previously produced by tr()/trn() in the active language."""
    if not text:
        return text
    with _lock:
        entry = _rendered.get(text)
    if entry is None:
        return text
    source, values, count, context = entry
    values = {key: retranslate_text(value) if isinstance(value, str) else value for key, value in values.items()}
    if count is not None:
        return trn(source, count, **values)
    return tc(context, source, **values) if context else tr(source, **values)


def current_language() -> str:
    return _language


def system_language() -> str:
    override = os.environ.get(LANGUAGE_OVERRIDE, "").strip().lower()
    if override in LANGUAGES:
        return override
    return "tr" if QLocale.system().language() == QLocale.Language.Turkish else "en"


def language_preference(settings) -> str:
    preference = settings.value(LANGUAGE_SETTING, "system", type=str)
    return preference if preference in LANGUAGE_PREFERENCES else "system"


def resolve_language(preference: str) -> str:
    return preference if preference in LANGUAGES else system_language()


class _LanguageNotifier(QObject):
    changed = Signal(str, str)


_notifier: _LanguageNotifier | None = None


def language_notifier() -> _LanguageNotifier:
    global _notifier
    if _notifier is None:
        _notifier = _LanguageNotifier()
    return _notifier


def set_language(language: str) -> bool:
    """Activate a language. Returns True when it changed."""
    global _language
    if language not in LANGUAGES:
        raise ValueError(f"Unsupported language: {language}")
    previous = _language
    if previous == language:
        return False
    _language = language
    QLocale.setDefault(QLocale("en_US" if language == "en" else "tr_TR"))
    language_notifier().changed.emit(previous, language)
    return True


def apply_language(settings) -> str:
    """Startup language: FORMATLAS_LANGUAGE overrides the saved preference."""
    override = os.environ.get(LANGUAGE_OVERRIDE, "").strip().lower()
    language = override if override in LANGUAGES else resolve_language(language_preference(settings))
    set_language(language)
    return language


def _retranslate_property(getter, setter) -> None:
    value = getter()
    if isinstance(value, str) and value:
        updated = retranslate_text(value)
        if updated != value:
            setter(updated)


def _retranslate_items(widget) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (
        QAbstractSpinBox, QComboBox, QDoubleSpinBox, QGroupBox, QLineEdit, QListWidget, QPlainTextEdit, QSpinBox,
        QTabWidget, QTableWidget, QTextEdit, QTreeWidget,
    )

    if isinstance(widget, QComboBox):
        for index in range(widget.count()):
            _retranslate_property(lambda: widget.itemText(index), lambda text: widget.setItemText(index, text))
            tip = widget.itemData(index, Qt.ItemDataRole.ToolTipRole)
            if isinstance(tip, str) and tip:
                widget.setItemData(index, retranslate_text(tip), Qt.ItemDataRole.ToolTipRole)
    elif isinstance(widget, QLineEdit):
        _retranslate_property(widget.placeholderText, widget.setPlaceholderText)
        if widget.isReadOnly():
            _retranslate_property(widget.text, widget.setText)
    elif isinstance(widget, (QPlainTextEdit, QTextEdit)):
        _retranslate_property(widget.placeholderText, widget.setPlaceholderText)
    elif isinstance(widget, (QSpinBox, QDoubleSpinBox)):
        _retranslate_property(widget.suffix, widget.setSuffix)
        _retranslate_property(widget.prefix, widget.setPrefix)
    if isinstance(widget, QAbstractSpinBox):
        _retranslate_property(widget.specialValueText, widget.setSpecialValueText)
    if isinstance(widget, QGroupBox):
        _retranslate_property(widget.title, widget.setTitle)
    if isinstance(widget, QTabWidget):
        for index in range(widget.count()):
            _retranslate_property(lambda: widget.tabText(index), lambda text: widget.setTabText(index, text))
            _retranslate_property(lambda: widget.tabToolTip(index), lambda text: widget.setTabToolTip(index, text))
    if isinstance(widget, QTableWidget):
        items = [widget.horizontalHeaderItem(column) for column in range(widget.columnCount())]
        items += [widget.verticalHeaderItem(row) for row in range(widget.rowCount())]
        items += [widget.item(row, column) for row in range(widget.rowCount()) for column in range(widget.columnCount())]
        for item in filter(None, items):
            _retranslate_property(item.text, item.setText)
            _retranslate_property(item.toolTip, item.setToolTip)
    elif isinstance(widget, QListWidget):
        for row in range(widget.count()):
            item = widget.item(row)
            _retranslate_property(item.text, item.setText)
            _retranslate_property(item.toolTip, item.setToolTip)
    elif isinstance(widget, QTreeWidget):
        header = widget.headerItem()
        pending = [header] if header is not None else []
        pending += [widget.topLevelItem(index) for index in range(widget.topLevelItemCount())]
        while pending:
            item = pending.pop()
            for column in range(item.columnCount()):
                _retranslate_property(lambda: item.text(column), lambda text: item.setText(column, text))
                _retranslate_property(lambda: item.toolTip(column), lambda text: item.setToolTip(column, text))
            pending += [item.child(index) for index in range(item.childCount())]


def _retranslate_widget(widget) -> None:
    from PySide6.QtWidgets import QAbstractButton, QLabel, QMenu

    for name in ("windowTitle", "toolTip", "statusTip", "whatsThis", "accessibleName", "accessibleDescription"):
        _retranslate_property(getattr(widget, name), getattr(widget, "set" + name[0].upper() + name[1:]))
    if isinstance(widget, (QLabel, QAbstractButton)):
        _retranslate_property(widget.text, widget.setText)
    elif isinstance(widget, QMenu):
        _retranslate_property(widget.title, widget.setTitle)
    _retranslate_items(widget)
    for action in widget.actions():
        _retranslate_property(action.text, action.setText)
        _retranslate_property(action.toolTip, action.setToolTip)
        _retranslate_property(action.iconText, action.setIconText)


def retranslate_widgets(roots: Iterable) -> None:
    """Switch every tr()-rendered text in these widget trees to the active language.

    Widgets may define ``retranslate_ui()`` to rebuild text composed from runtime
    state; it runs after all static texts were updated.
    """
    from PySide6.QtWidgets import QWidget

    widgets = []
    for root in roots:
        widgets.append(root)
        widgets.extend(root.findChildren(QWidget))
    seen = set()
    unique = [widget for widget in widgets if not (id(widget) in seen or seen.add(id(widget)))]
    for widget in unique:
        _retranslate_widget(widget)
    for widget in unique:
        hook = getattr(widget, "retranslate_ui", None)
        if callable(hook):
            hook()
