"""Color and typography for the desktop interface."""

from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPalette
from PySide6.QtWidgets import QApplication

OBSIDIAN = "#101114"
GRAPHITE = "#27292E"
OFF_WHITE = "#F4F4F0"
NAV_MUTED = "#B7B9BD"
CONTROL_RADIUS = 8
PANEL_RADIUS = 12
ASSETS = Path(__file__).with_name("assets")
APP_ICON = ASSETS / "formatlas-mark.svg"
BRAND_LOGO = ASSETS / "formatlas-logo.svg"
AMOLED_SETTING = "appearance/amoled"
THEME_SETTING = "appearance/theme"
_SCHEMES = {"light": Qt.ColorScheme.Light, "dark": Qt.ColorScheme.Dark, "system": Qt.ColorScheme.Unknown}

LIGHT = {
    "PAPER": OFF_WHITE,
    "SURFACE": "#FBFBF9",
    "FIELD": OFF_WHITE,
    "INK": OBSIDIAN,
    "MUTED": "#56585D",
    "LINE": "#DADBD8",
    "BORDER": "#84868B",
    "ACCENT": OBSIDIAN,
    "ACCENT_TEXT": GRAPHITE,
    "ACCENT_HOVER": GRAPHITE,
    "ON_ACCENT": OFF_WHITE,
    "TINT": "#E4E5E2",
    "FOCUS": GRAPHITE,
    "DISABLED": "#707278",
}

AMOLED = LIGHT | {
    "PAPER": OBSIDIAN,
    "SURFACE": "#1A1B1F",
    "FIELD": GRAPHITE,
    "INK": OFF_WHITE,
    "MUTED": "#B7B9BD",
    "LINE": "#3A3C41",
    "BORDER": "#84868B",
    "ACCENT": OFF_WHITE,
    "ACCENT_TEXT": OFF_WHITE,
    "ACCENT_HOVER": "#DADBD8",
    "ON_ACCENT": OBSIDIAN,
    "TINT": "#383A40",
    "FOCUS": OFF_WHITE,
    "DISABLED": "#9B9DA2",
}

STATUS_ROLES = {"İşleniyor": "ACCENT_TEXT", "Tamamlandı": "INK", "Hata": "INK"}

STYLE = """
QWidget {{ color: {INK}; font-size: 13px; }}
QMainWindow, QDialog, QWidget#root {{ background: {PAPER}; }}
QScrollArea#preferencesScroll, QWidget#preferencesBody {{ background: {PAPER}; border: 0; }}
QFrame#sidebar {{ background: {OBSIDIAN}; border-right: 1px solid {GRAPHITE}; }}
QFrame#sidebar QScrollArea, QWidget#navContent {{ background: {OBSIDIAN}; border: 0; }}
QFrame#sidebar QScrollBar::handle:vertical {{ background: {NAV_MUTED}; border: 1px solid {OBSIDIAN}; }}
QLabel#navCaption, QLabel#navVersion {{ color: {NAV_MUTED}; font-size: 11px; }}
QLabel#navCaption {{ font-weight: 700; }}
QFrame#navRule {{ background: {GRAPHITE}; border: 0; }}
QPushButton#nav {{
    background: transparent; color: {OFF_WHITE}; border: 1px solid transparent;
    padding: 8px 8px; text-align: left; font-weight: 500;
}}
QPushButton#nav:hover {{ background: {GRAPHITE}; }}
QPushButton#nav:checked {{ background: {GRAPHITE}; border-left-color: {OFF_WHITE}; font-weight: 700; }}
QPushButton#nav:focus {{ border-color: {OFF_WHITE}; }}
QPushButton#nav[compact="true"] {{ text-align: center; }}
QLabel#workspace {{ font-size: 28px; font-weight: 700; }}
QLabel#section {{ font-size: 18px; font-weight: 600; }}
QLabel#fieldLabel {{ font-size: 13px; font-weight: 600; }}
QLabel#small, QLabel#notice, QLabel#updateStatus, QLabel#updatePercentages {{ color: {MUTED}; font-size: 12px; }}
QLabel#count {{ background: {TINT}; color: {ACCENT_TEXT}; padding: 4px 8px; border-radius: 8px; font-size: 12px; font-weight: 600; }}
QLabel#dropTitle {{ font-size: 21px; font-weight: 600; }}
QFrame#card {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: {PANEL_RADIUS}px; }}
QScrollArea#settingsScroll, QWidget#settingsBody {{ background: {SURFACE}; border: 0; }}
QFrame#rule {{ background: {LINE}; border: 0; }}
QLabel#imagePreview {{ background: {PAPER}; border: 1px solid {LINE}; border-radius: {PANEL_RADIUS}px; }}
QFrame#drop {{ background: {FIELD}; border: 1px dashed {BORDER}; border-radius: {PANEL_RADIUS}px; }}
QFrame#drop[compact="true"] {{ background: transparent; border: 1px solid transparent; }}
QFrame#drop[hover="true"] {{ background: {TINT}; border: 1px dashed {FOCUS}; }}

QPushButton {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: {CONTROL_RADIUS}px;
    padding: 8px 12px; font-weight: 600;
}}
QPushButton:hover {{ background: {FIELD}; border-color: {FOCUS}; }}
QPushButton:pressed {{ background: {TINT}; }}
QPushButton:focus {{ border-color: {FOCUS}; }}
QPushButton:disabled {{ color: {DISABLED}; background: {FIELD}; border-color: {LINE}; }}
QPushButton#add {{ background: {TINT}; color: {ACCENT_TEXT}; border-color: transparent; }}
QPushButton#add:hover, QPushButton#add:focus {{ border-color: {FOCUS}; }}
QPushButton#add:disabled {{ background: {FIELD}; color: {DISABLED}; border-color: {LINE}; }}
QPushButton#convert {{
    background: {ACCENT}; color: {ON_ACCENT}; border: 1px solid {ACCENT};
    padding: 12px 14px; font-size: 14px;
}}
QPushButton#convert:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#convert:focus {{ border: 2px solid {ON_ACCENT}; padding: 11px 13px; }}
QPushButton#convert:disabled {{ background: {FIELD}; border-color: {LINE}; color: {MUTED}; }}
QPushButton#textButton {{ background: transparent; border-color: transparent; color: {MUTED}; padding: 5px 6px; }}
QPushButton#textButton:hover {{ color: {ACCENT_TEXT}; background: {TINT}; }}
QPushButton#textButton:focus {{ border-color: {FOCUS}; }}
QPushButton#textButton:disabled {{ color: {DISABLED}; background: transparent; }}
QPushButton#remove {{ background: transparent; color: {MUTED}; padding: 0; font-size: 19px; border-color: transparent; }}
QPushButton#remove:hover {{ color: {INK}; background: {TINT}; }}
QPushButton#remove:focus {{ border-color: {FOCUS}; }}
QPushButton#format {{ background: {FIELD}; color: {MUTED}; font-size: 12px; padding: 6px 3px; }}
QPushButton#format:checked {{ background: {TINT}; color: {ACCENT_TEXT}; border-color: {FOCUS}; font-weight: 700; }}
QPushButton#format:disabled {{ border-color: {LINE}; }}

QLineEdit, QComboBox, QAbstractSpinBox, QPlainTextEdit {{
    background: {FIELD}; border: 1px solid {BORDER}; border-radius: {CONTROL_RADIUS}px;
    padding: 7px 9px; font-size: 13px;
}}
QLineEdit:focus, QComboBox:focus, QAbstractSpinBox:focus, QPlainTextEdit:focus {{ border-color: {FOCUS}; }}
QLineEdit:disabled, QComboBox:disabled, QAbstractSpinBox:disabled, QPlainTextEdit:disabled {{ color: {DISABLED}; border-color: {LINE}; }}
QComboBox::drop-down {{ width: 25px; border: none; }}
QComboBox::down-arrow {{ width: 10px; height: 8px; image: url("{CHEVRON_DOWN}"); }}
QComboBox QAbstractItemView {{ background: {SURFACE}; border: 1px solid {LINE}; padding: 3px; }}
QAbstractSpinBox {{ padding-right: 22px; }}
QAbstractSpinBox QLineEdit {{ background: transparent; border: 0; padding: 0; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ width: 20px; border: none; background: transparent; }}
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{ background: {TINT}; }}
QAbstractSpinBox::up-arrow {{ width: 8px; height: 7px; image: url("{CHEVRON_UP}"); }}
QAbstractSpinBox::down-arrow {{ width: 8px; height: 7px; image: url("{CHEVRON_DOWN}"); }}
QCheckBox {{ spacing: 8px; min-height: 25px; }}
QCheckBox:disabled {{ color: {DISABLED}; }}
QSlider::groove:horizontal {{ height: 5px; border-radius: 2px; background: {LINE}; }}
QSlider::sub-page:horizontal {{ background: {FOCUS}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 14px; margin: -6px 0; border-radius: 7px; background: {ACCENT}; }}
QSlider::handle:horizontal:focus {{ background: {ACCENT_HOVER}; border: 2px solid {ON_ACCENT}; }}

QTableWidget {{
    background: {SURFACE}; border: 1px solid {LINE}; border-radius: 8px;
    selection-background-color: {TINT}; selection-color: {INK}; outline: none;
}}
QTableWidget::item {{ padding: 4px 10px; border-bottom: 1px solid {LINE}; }}
QListWidget {{
    background: {SURFACE}; border: 1px solid {LINE}; border-radius: 8px;
    selection-background-color: {TINT}; selection-color: {INK};
}}
QListWidget::item {{ padding: 9px 10px; }}
QTableWidget:focus, QListWidget:focus {{ border-color: {FOCUS}; }}
QHeaderView::section {{
    background: {FIELD}; color: {MUTED}; font-size: 12px; font-weight: 600;
    border: none; border-bottom: 1px solid {LINE}; padding: 9px 10px;
}}
QMenu {{ background: {SURFACE}; border: 1px solid {LINE}; padding: 4px; }}
QMenu::item {{ padding: 7px 22px 7px 12px; }}
QMenu::item:selected {{ background: {TINT}; color: {INK}; }}
QMenu::item:disabled {{ color: {DISABLED}; }}
QTabWidget::pane {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: {CONTROL_RADIUS}px; }}
QTabBar::tab {{ background: {FIELD}; border-bottom: 2px solid transparent; padding: 8px 14px; }}
QTabBar::tab:hover {{ background: {TINT}; }}
QTabBar::tab:selected {{ background: {SURFACE}; color: {ACCENT_TEXT}; border-bottom-color: {FOCUS}; }}
QTabBar::tab:focus {{ border-bottom-color: {INK}; }}
QProgressBar {{ background: {LINE}; border: 0; border-radius: 2px; }}
QProgressBar::chunk {{ background: {FOCUS}; border-radius: 2px; }}
QScrollBar:vertical {{ width: 8px; background: transparent; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border: 1px solid {SURFACE}; border-radius: 4px; min-height: 22px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QToolTip {{ background: {OBSIDIAN}; color: {OFF_WHITE}; border: 1px solid {BORDER}; padding: 6px; }}
"""

AMOLED_CHECKBOX = """
QCheckBox::indicator {{
    width: 13px; height: 13px; border: 1px solid {BORDER};
    border-radius: 3px; background: {FIELD};
}}
QCheckBox::indicator:checked {{ background: {ACCENT}; image: url("{CHECK_MARK}"); }}
QCheckBox::indicator:hover, QCheckBox::indicator:focus {{ border-color: {FOCUS}; }}
QCheckBox::indicator:disabled {{ border-color: {LINE}; background: {FIELD}; }}
QCheckBox::indicator:checked:disabled {{ background: {BORDER}; }}
"""


def amoled_enabled() -> bool:
    app = QApplication.instance()
    return bool(app and app.property("amoled"))


def theme_colors() -> dict[str, str]:
    return AMOLED if amoled_enabled() else LIGHT


def theme_preference(settings: QSettings) -> str:
    mode = settings.value(THEME_SETTING, "", type=str)
    if mode in _SCHEMES:
        return mode
    return "dark" if settings.value(AMOLED_SETTING, False, type=bool) else "light"


def apply_theme(app: QApplication, settings: QSettings | None = None) -> None:
    app.setStyle("Fusion")
    app.setWindowIcon(QIcon(str(APP_ICON)))
    path = ASSETS / "Inter.ttf"
    font_id = QFontDatabase.addApplicationFont(str(path))
    families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
    app.setFont(QFont(families[0] if families else "Segoe UI"))
    settings = settings if settings is not None else QSettings("Formatlas", "Formatlas")
    set_theme_mode(app, theme_preference(settings))


def set_theme_mode(app: QApplication, mode: str) -> None:
    app.setProperty("themeMode", mode)
    hints = app.styleHints()
    hints.setColorScheme(_SCHEMES[mode])
    dark = mode == "dark" or (mode == "system" and hints.colorScheme() == Qt.ColorScheme.Dark)
    set_theme(app, dark)


def set_theme(app: QApplication, amoled: bool) -> None:
    app.setProperty("amoled", amoled)
    colors = theme_colors()
    palette = app.palette()
    roles = {
        QPalette.ColorRole.Window: "PAPER",
        QPalette.ColorRole.WindowText: "INK",
        QPalette.ColorRole.Text: "INK",
        QPalette.ColorRole.Base: "SURFACE",
        QPalette.ColorRole.AlternateBase: "FIELD",
        QPalette.ColorRole.Button: "SURFACE",
        QPalette.ColorRole.ButtonText: "INK",
        QPalette.ColorRole.PlaceholderText: "MUTED",
        QPalette.ColorRole.Highlight: "ACCENT",
        QPalette.ColorRole.HighlightedText: "ON_ACCENT",
        QPalette.ColorRole.Accent: "ACCENT",
        QPalette.ColorRole.Link: "ACCENT_TEXT",
    }
    for role, color in roles.items():
        palette.setColor(role, QColor(colors[color]))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(OBSIDIAN))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(OFF_WHITE))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(colors["DISABLED"]))
    app.setPalette(palette)
    arrow_suffix = "-dark.svg" if amoled else "-light.svg"
    style = STYLE.format(
        **colors, OBSIDIAN=OBSIDIAN, GRAPHITE=GRAPHITE, OFF_WHITE=OFF_WHITE, NAV_MUTED=NAV_MUTED,
        CONTROL_RADIUS=CONTROL_RADIUS, PANEL_RADIUS=PANEL_RADIUS,
        CHEVRON_DOWN=(ASSETS / ("chevron-down" + arrow_suffix)).as_posix(),
        CHEVRON_UP=(ASSETS / ("chevron-up" + arrow_suffix)).as_posix(),
    )
    if amoled:
        style += AMOLED_CHECKBOX.format(**colors, CHECK_MARK=(ASSETS / "check-dark.svg").as_posix())
    app.setStyleSheet(style)
