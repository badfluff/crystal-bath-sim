"""Light and dark colors, for the window and for the plots.

The curve colors keep their order in both themes, so a run keeps its hue when the theme changes.
Each list was checked against its own background for contrast and for color blindness.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QObject, QSettings, Qt, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication


@dataclass(frozen=True)
class Theme:
    """All colors of one theme."""

    name: str
    window: str
    #: Behind plots, tables and text fields.
    base: str
    button: str
    text: str
    #: Units, notes and axis numbers.
    dim: str
    line: str
    grid: str
    #: Every second recipe segment in the plots.
    shade: str
    segment: str
    accent: str
    selection: str
    error: str
    curves: tuple[str, ...]


LIGHT = Theme(
    name="light",
    window="#f3f4f6",
    base="#ffffff",
    button="#ffffff",
    text="#191919",
    dim="#666666",
    line="#c9c9c9",
    grid="#c2c2c2",
    shade="#f1f5fa",
    segment="#e0e9f5",
    accent="#257de0",
    selection="#dbe9fb",
    error="#c92a2b",
    curves=(
        "#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647",
    ),
)  # fmt: skip

DARK = Theme(
    name="dark",
    window="#202020",
    base="#1b1b1b",
    button="#2b2b2b",
    text="#efefef",
    dim="#a3a3a3",
    line="#474747",
    grid="#5a5a5a",
    shade="#20252c",
    segment="#26354a",
    accent="#338ced",
    selection="#23405f",
    error="#ff7b7b",
    curves=(
        "#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263",
    ),
)  # fmt: skip

MODES = ("system", "light", "dark")


class ThemeSwitch(QObject):
    """Holds the theme in use, applies it to the application, and tells everyone about changes."""

    changed = Signal()

    def __init__(self, app: QApplication, prefs: QSettings) -> None:
        super().__init__()
        self._app = app
        self._prefs = prefs
        mode = str(prefs.value("theme", "system"))
        self.mode = mode if mode in MODES else "system"
        self.theme = LIGHT
        app.setStyle("Fusion")  # the native styles ignore parts of a palette
        app.styleHints().colorSchemeChanged.connect(self._system_changed)
        self.set_mode(self.mode)

    def disconnect_from_app(self) -> None:
        """Stop following the system, when the window is gone but the application goes on."""
        self._app.styleHints().colorSchemeChanged.disconnect(self._system_changed)

    def set_mode(self, mode: str) -> None:
        """``"light"``, ``"dark"``, or ``"system"`` to follow the computer's setting."""
        self.mode = mode
        self._prefs.setValue("theme", mode)
        schemes = {"light": Qt.ColorScheme.Light, "dark": Qt.ColorScheme.Dark}
        # This also colors what the system draws, such as the title bar on Windows.
        self._app.styleHints().setColorScheme(schemes.get(mode, Qt.ColorScheme.Unknown))
        self._apply()

    def _system_changed(self) -> None:
        if self.mode == "system":
            self._apply()

    def _apply(self) -> None:
        dark = self.mode == "dark" or (
            self.mode == "system" and self._app.styleHints().colorScheme() == Qt.ColorScheme.Dark
        )
        self.theme = DARK if dark else LIGHT
        self._app.setPalette(palette(self.theme))
        self._app.setStyleSheet(style_sheet(self.theme))
        self.changed.emit()


def palette(t: Theme) -> QPalette:
    p = QPalette()
    role = QPalette.ColorRole
    for r, color in {
        role.Window: t.window,
        role.WindowText: t.text,
        role.Base: t.base,
        role.AlternateBase: t.window,
        role.Text: t.text,
        role.PlaceholderText: t.dim,
        role.Button: t.button,
        role.ButtonText: t.text,
        role.ToolTipBase: t.base,
        role.ToolTipText: t.text,
        role.Highlight: t.accent,
        role.HighlightedText: "#ffffff",
        role.Link: t.accent,
        role.Accent: t.accent,
    }.items():
        p.setColor(r, QColor(color))
    for r in (role.WindowText, role.Text, role.ButtonText):
        faded = QColor(t.dim)
        faded.setAlpha(130)
        p.setColor(QPalette.ColorGroup.Disabled, r, faded)
    return p


def style_sheet(t: Theme) -> str:
    return f"""
        QToolTip {{
            color: {t.text}; background: {t.base}; border: 1px solid {t.line}; padding: 4px;
        }}
        QToolButton[plain="true"] {{ color: {t.dim}; border: none; padding: 1px 4px; }}
        QToolButton[plain="true"]:hover {{ color: {t.text}; background: {t.line}; }}
        QPushButton[name="true"] {{ border: none; text-align: left; padding: 2px 0;
            background: transparent; }}
        QHeaderView, QTableCornerButton::section {{ background: {t.base}; border: none; }}
        QHeaderView::section {{ background: {t.base}; color: {t.dim}; border: none;
            border-bottom: 1px solid {t.line}; padding: 3px 8px; }}
        QTableWidget {{ background: {t.base}; }}
        QTableWidget::item {{ padding: 0 8px; }}
        QPushButton[link="true"] {{ border: none; color: {t.accent}; padding: 3px 0;
            background: transparent; }}
        QLineEdit[computed="true"] {{ border-color: transparent; color: {t.dim}; }}
        QPushButton[name="true"]:hover {{ color: {t.accent}; }}
        QToolButton[heading="true"] {{ border: none; font-weight: 600; padding: 3px 0; }}
        QWidget[paper="true"] {{ background: {t.base}; }}
        QFrame[rule="true"] {{ color: {t.grid}; max-height: 1px; border: none;
            background: {t.window}; }}
        QLabel[dim="true"] {{ color: {t.dim}; }}
        QLabel[bad="true"] {{ color: {t.error}; }}
        QLineEdit {{ border: 1px solid {t.line}; border-radius: 3px; padding: 2px 4px;
            background: {t.base}; }}
        QLineEdit:focus {{ border-color: {t.accent}; }}
        RangePopup {{ border: 1px solid {t.line}; }}
        QLineEdit[bad="true"] {{ border: 1px solid {t.error}; color: {t.error}; }}
    """
