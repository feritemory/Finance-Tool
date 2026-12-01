"""Design-Token und Qt-Stylesheet im Stil von Notion.

Viel Weissraum, feine Rahmen, ruhige Typografie, kaum Schatten – identisch
zu den Werten der bisherigen Oberfläche.
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette

# Design-Token. Die Werte unten sind der helle Modus; ``modus_setzen``
# tauscht sie zur Laufzeit gegen die dunklen aus. Alle Stellen im Programm
# lesen sie als ``theme.NAME`` beim Zeichnen – ein Wechsel wirkt sofort.
HELL = {
    "INK": "#37352f",          # Haupttext
    "INK_SOFT": "#787774",     # Sekundärtext
    "INK_FAINT": "#9b9a97",    # Tertiärtext / Achsen
    "LINE": "#e9e9e7",         # Rahmen / Raster
    "LINE_SOFT": "#f1f1ef",
    "LINE_HOVER": "#dcdbd8",
    "RASTER_NULL": "#d8d7d4",  # Null-Linie in Diagrammen
    "SURFACE": "#ffffff",
    "SURFACE_2": "#f7f7f5",    # Seitenleiste, Kacheln
    "SURFACE_3": "#efeeec",    # Hover / aktiver Navigationspunkt
    "AKZENT": "#2a78d6",
    "AKZENT_TEXT": "#1c5cab",
    "AUSWAHL": "#e8f1fc",
    "AUSWAHL_STARK": "#d3e5fa",
    "GUT": "#1baf7a",
    "WARN": "#eb6834",
    "GEFAHR": "#e34948",
    "POSITIV_TEXT": "#1a7f56",
    "PRIMAER": "#37352f",
    "PRIMAER_TEXT": "#ffffff",
    "PRIMAER_HOVER": "#4a483f",
    "PRIMAER_AUS": "#b9b8b4",
    "GEFAHR_HOVER": "#fdf0f0",
    "GEFAHR_RAND": "#f3cccc",
    "SCROLL": "#d9d8d5",
    "SCROLL_HOVER": "#c4c3bf",
    "MELDUNG_GUT": "#f2fbf7",
    "MELDUNG_WARN": "#fef6f2",
    "MELDUNG_FEHLER": "#fdf2f2",
    "TOAST": "#37352f",
    "TOAST_TEXT": "#ffffff",
    "ABLAGE_HOVER": "#f5f9fe",
}
# Dunkel wie Notion: fast schwarz, weiche Grautöne, keine reinen Kontraste.
DUNKEL = {
    "INK": "#e6e5e3",
    "INK_SOFT": "#a3a29f",
    "INK_FAINT": "#7d7c79",
    "LINE": "#2f2f2f",
    "LINE_SOFT": "#252525",
    "LINE_HOVER": "#3d3d3d",
    "RASTER_NULL": "#4a4a48",
    "SURFACE": "#191919",
    "SURFACE_2": "#202020",
    "SURFACE_3": "#2c2c2c",
    "AKZENT": "#4a9af0",
    "AKZENT_TEXT": "#7ab4f5",
    "AUSWAHL": "#1d3550",
    "AUSWAHL_STARK": "#24456b",
    "GUT": "#00a888",
    "WARN": "#e76624",
    "GEFAHR": "#eb6263",
    "POSITIV_TEXT": "#3fbf8f",
    "PRIMAER": "#e6e5e3",
    "PRIMAER_TEXT": "#191919",
    "PRIMAER_HOVER": "#ffffff",
    "PRIMAER_AUS": "#4a4a48",
    "GEFAHR_HOVER": "#2e1d1d",
    "GEFAHR_RAND": "#5a2e2e",
    "SCROLL": "#3a3a3a",
    "SCROLL_HOVER": "#4d4d4d",
    "MELDUNG_GUT": "#132520",
    "MELDUNG_WARN": "#2a1d15",
    "MELDUNG_FEHLER": "#2b1818",
    "TOAST": "#2f2f2f",
    "TOAST_TEXT": "#e6e5e3",
    "ABLAGE_HOVER": "#172231",
}

INK = INK_SOFT = INK_FAINT = LINE = LINE_SOFT = LINE_HOVER = RASTER_NULL = ""
SURFACE = SURFACE_2 = SURFACE_3 = AKZENT = AKZENT_TEXT = AUSWAHL = AUSWAHL_STARK = ""
GUT = WARN = GEFAHR = POSITIV_TEXT = PRIMAER = PRIMAER_TEXT = PRIMAER_HOVER = ""
PRIMAER_AUS = GEFAHR_HOVER = GEFAHR_RAND = SCROLL = SCROLL_HOVER = ""
MELDUNG_GUT = MELDUNG_WARN = MELDUNG_FEHLER = TOAST = TOAST_TEXT = ABLAGE_HOVER = ""
DUNKEL_AKTIV = False
globals().update(HELL)

MODI = {"hell": "Hell", "dunkel": "Dunkel", "system": "Wie Windows"}


def ist_dunkel(modus: str) -> bool:
    """Löst "system" über die Windows-Einstellung auf."""
    if modus == "dunkel":
        return True
    if modus != "system":
        return False
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QGuiApplication
        hinweise = QGuiApplication.styleHints()
        return hinweise.colorScheme() == Qt.ColorScheme.Dark
    except Exception:  # noqa: BLE001 – ältere Qt-Versionen
        return False


def tokens_setzen(dunkel: bool) -> None:
    """Design-Token und Diagrammfarben auf hell/dunkel umstellen."""
    global DUNKEL_AKTIV
    from ..categories import farben_setzen
    globals().update(DUNKEL if dunkel else HELL)
    DUNKEL_AKTIV = dunkel
    farben_setzen(dunkel)


def anwenden(app, modus: str) -> bool:
    """Modus auf die laufende Anwendung anwenden. Rückgabe: dunkel ja/nein."""
    from PySide6.QtCore import Qt
    dunkel = ist_dunkel(modus)
    try:                                   # Qt ≥ 6.8: Fensterrahmen/Dialoge mitziehen
        app.styleHints().setColorScheme(
            Qt.ColorScheme.Unknown if modus == "system" else
            (Qt.ColorScheme.Dark if dunkel else Qt.ColorScheme.Light))
    except AttributeError:
        pass
    dunkel = ist_dunkel(modus)             # "system" erst nach dem Zurücksetzen lesen
    tokens_setzen(dunkel)
    app.setPalette(palette())
    app.setStyleSheet(stylesheet())
    return dunkel


# Systemschrift wie Notion: unter Windows Segoe UI.
SCHRIFTEN = ["Segoe UI", "Inter", "Helvetica Neue", "Arial", "DejaVu Sans"]


def app_font(px: int = 14) -> QFont:
    f = QFont()
    f.setFamilies(SCHRIFTEN)
    f.setPixelSize(px)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


def palette() -> QPalette:
    """Palette passend zum gewählten Modus – unabhängig von Windows, damit
    Dialoge und Ausklapplisten zum Notion-Look passen."""
    p = QPalette()
    farben = {
        QPalette.ColorRole.Window: SURFACE,
        QPalette.ColorRole.WindowText: INK,
        QPalette.ColorRole.Base: SURFACE,
        QPalette.ColorRole.AlternateBase: SURFACE_2,
        QPalette.ColorRole.Text: INK,
        QPalette.ColorRole.Button: SURFACE,
        QPalette.ColorRole.ButtonText: INK,
        QPalette.ColorRole.Highlight: AUSWAHL_STARK,
        QPalette.ColorRole.HighlightedText: INK,
        QPalette.ColorRole.ToolTipBase: SURFACE,
        QPalette.ColorRole.ToolTipText: INK,
        QPalette.ColorRole.PlaceholderText: INK_FAINT,
        QPalette.ColorRole.Link: AKZENT,
        QPalette.ColorRole.Mid: LINE,
        QPalette.ColorRole.Light: SURFACE_2,
        QPalette.ColorRole.Dark: LINE_HOVER,
    }
    for rolle, farbe in farben.items():
        p.setColor(rolle, QColor(farbe))
    return p


def _stylesheet_text() -> str:
    return f"""
* {{ outline: none; }}
QWidget {{ color: {INK}; font-size: 14px; }}
QMainWindow, QWidget#Inhalt, QScrollArea, QScrollArea > QWidget > QWidget {{
    background: {SURFACE};
}}

/* ---------------- Seitenleiste ---------------- */
QFrame#Seitenleiste {{
    background: {SURFACE_2};
    border: none;
    border-right: 1px solid {LINE};
}}
QLabel#Marke {{ font-size: 15px; font-weight: 650; padding: 0 8px; }}
QPushButton#Nav {{
    text-align: left; border: none; border-radius: 6px;
    padding: 7px 8px; color: {INK_SOFT}; background: transparent;
    font-size: 14px;
}}
QPushButton#Nav:hover {{ background: {SURFACE_3}; color: {INK}; }}
QPushButton#Nav:checked {{ background: {SURFACE_3}; color: {INK}; font-weight: 600; }}
QFrame#Trenner {{ background: {LINE}; max-height: 1px; min-height: 1px; border: none; }}
QLabel#Abschnitt {{
    color: {INK_FAINT}; font-size: 11px; font-weight: 650; padding: 0 8px;
}}
QLabel#Feldname {{ color: {INK_SOFT}; font-size: 12px; padding: 0 8px; }}
QLabel#Fuss {{ color: {INK_FAINT}; font-size: 12px; padding: 0 8px; }}

/* ---------------- Typografie ---------------- */
QLabel#H1 {{ font-size: 30px; font-weight: 680; }}
QLabel#Lead {{ color: {INK_SOFT}; font-size: 14px; }}
QLabel#Hinweis {{ color: {INK_SOFT}; font-size: 13px; }}
QLabel#KpiLabel {{ color: {INK_FAINT}; font-size: 11px; font-weight: 650; }}
QLabel#KarteTitel {{ font-size: 15px; font-weight: 600; }}
QLabel#Leer {{ color: {INK_FAINT}; font-size: 13px; padding: 20px 0; }}
QLabel#Gross {{ font-size: 32px; font-weight: 680; }}
QLabel#Gross[negativ="true"] {{ color: {GEFAHR}; }}
QLabel#Rechnung {{ color: {INK_SOFT}; font-size: 13px; }}
QLabel#Punkt {{ font-size: 15px; }}

/* ---------------- Kacheln & Karten ---------------- */
QFrame#Kpi {{
    background: {SURFACE_2}; border: 1px solid {LINE}; border-radius: 8px;
}}
QLabel#KpiName {{ color: {INK_SOFT}; font-size: 12.5px; background: transparent; }}
QLabel#KpiWert {{ font-size: 22px; font-weight: 620; background: transparent; }}
QLabel#KpiWert[negativ="true"] {{ color: {GEFAHR}; }}
QFrame#Karte {{
    background: {SURFACE}; border: 1px solid {LINE}; border-radius: 8px;
}}
QFrame#Karte QLabel {{ background: transparent; }}
QFrame#LeerKarte {{ border: 1px solid {LINE}; border-radius: 8px; }}

/* ---------------- Segment-Umschalter ---------------- */
QFrame#Segment {{
    background: {SURFACE_2}; border: 1px solid {LINE}; border-radius: 7px;
}}
QPushButton#SegmentKnopf {{
    border: none; background: transparent; color: {INK_SOFT};
    padding: 4px 11px; border-radius: 5px; font-size: 13px;
}}
QPushButton#SegmentKnopf:checked {{
    background: {SURFACE}; color: {INK}; font-weight: 600;
    border: 1px solid {LINE};
}}

/* ---------------- Schaltflächen ---------------- */
QPushButton {{
    background: {SURFACE}; color: {INK}; border: 1px solid {LINE};
    border-radius: 6px; padding: 7px 13px; font-size: 13.5px; font-weight: 500;
}}
QPushButton:hover {{ background: {SURFACE_2}; border-color: {LINE_HOVER}; }}
QPushButton:pressed {{ background: {SURFACE_3}; }}
QPushButton:disabled {{ color: {INK_FAINT}; background: {SURFACE}; }}
QPushButton#Primaer {{ background: {PRIMAER}; color: {PRIMAER_TEXT}; border-color: {PRIMAER}; }}
QPushButton#Primaer:hover {{ background: {PRIMAER_HOVER}; border-color: {PRIMAER_HOVER}; }}
QPushButton#Primaer:disabled {{ background: {PRIMAER_AUS}; border-color: {PRIMAER_AUS}; color: {PRIMAER_TEXT}; }}
QPushButton#Gefahr {{ color: {GEFAHR}; }}
QPushButton#Gefahr:hover {{ background: {GEFAHR_HOVER}; border-color: {GEFAHR_RAND}; }}
QPushButton#Link {{
    border: none; background: transparent; color: {AKZENT};
    text-decoration: underline; padding: 0; font-size: 14px;
}}
QToolButton#Aufklapp {{
    border: none; background: transparent; color: {INK_SOFT}; font-size: 13px;
    padding: 4px 0;
}}
QToolButton#Aufklapp:hover {{ color: {INK}; }}

/* ---------------- Eingabefelder ---------------- */
QLineEdit, QComboBox, QDateEdit {{
    background: {SURFACE}; border: 1px solid {LINE}; border-radius: 6px;
    padding: 6px 8px; font-size: 13.5px; selection-background-color: {AUSWAHL_STARK};
    selection-color: {INK};
}}
QLineEdit:focus, QComboBox:focus, QDateEdit:focus {{ border-color: {AKZENT}; }}
QComboBox:disabled {{ color: {INK_FAINT}; background: {SURFACE_2}; }}
QDateEdit::drop-down {{ border: none; width: 24px; }}
QDateEdit::down-arrow {{ image: url(@CHEVRON@); width: 12px; height: 12px; }}
QCalendarWidget QWidget {{ background: {SURFACE}; color: {INK}; }}
QCalendarWidget QToolButton {{ color: {INK}; background: transparent; padding: 4px 8px; }}
QCalendarWidget QAbstractItemView {{
    selection-background-color: {AKZENT}; selection-color: #ffffff;
}}
QDialog {{ background: {SURFACE}; }}
QMenu {{
    background: {SURFACE}; border: 1px solid {LINE}; border-radius: 6px; padding: 4px;
}}
QMenu::item {{ padding: 6px 18px 6px 12px; border-radius: 4px; color: {INK}; }}
QMenu::item:selected {{ background: {SURFACE_3}; }}
QMenu::item:disabled {{ color: {INK_FAINT}; }}
QMenu::separator {{ height: 1px; background: {LINE}; margin: 4px 6px; }}
QToolButton#Mehr {{
    border: 1px solid {LINE}; border-radius: 6px; background: {SURFACE};
    padding: 5px 9px; color: {INK_SOFT};
}}
QToolButton#Mehr:hover {{ background: {SURFACE_2}; color: {INK}; }}
QToolButton#Mehr::menu-indicator {{ image: none; width: 0; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox::down-arrow {{ image: url(@CHEVRON@); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{
    background: {SURFACE}; border: 1px solid {LINE}; border-radius: 6px;
    selection-background-color: {SURFACE_3}; selection-color: {INK}; padding: 4px;
}}
QSlider::groove:horizontal {{ height: 4px; background: {LINE}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {AKZENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    background: {AKZENT}; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px;
}}

/* ---------------- Tabellen ---------------- */
QTableView {{
    background: {SURFACE}; border: 1px solid {LINE}; border-radius: 8px;
    gridline-color: transparent; selection-background-color: {AUSWAHL};
    selection-color: {INK}; font-size: 13.5px;
}}
QTableView::item {{ padding: 0 10px; border-bottom: 1px solid {LINE_SOFT}; }}
QTableView::item:hover {{ background: {SURFACE_2}; }}
QHeaderView::section {{
    background: {SURFACE}; color: {INK_SOFT}; font-size: 12px; font-weight: 600;
    border: none; border-bottom: 1px solid {LINE}; padding: 8px 10px;
}}
QTableCornerButton::section {{ background: {SURFACE}; border: none; }}

/* ---------------- Bildlaufleisten (schmal) ---------------- */
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {SCROLL}; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {SCROLL_HOVER}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {SCROLL}; border-radius: 3px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

/* ---------------- Meldungen ---------------- */
QFrame#Meldung {{ border: 1px solid {LINE}; border-radius: 6px; }}
QFrame#Meldung[art="erfolg"] {{ border-left: 3px solid {GUT}; background: {MELDUNG_GUT}; }}
QFrame#Meldung[art="warn"]   {{ border-left: 3px solid {WARN}; background: {MELDUNG_WARN}; }}
QFrame#Meldung[art="fehler"] {{ border-left: 3px solid {GEFAHR}; background: {MELDUNG_FEHLER}; }}
QFrame#Meldung QLabel {{ background: transparent; }}
QLabel#Diagnose {{
    color: {INK_SOFT}; font-size: 12px;
    font-family: "Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace;
}}
QLabel#Toast {{
    background: {TOAST}; color: {TOAST_TEXT}; border-radius: 7px;
    padding: 11px 16px; font-size: 13.5px;
}}
QLabel#Toast[fehler="true"] {{ background: {GEFAHR}; }}

QFrame#Ablage {{
    border: 2px dashed {LINE}; border-radius: 8px; background: {SURFACE};
}}
QFrame#Ablage[hover="true"] {{ border-color: {AKZENT}; background: {ABLAGE_HOVER}; }}

QToolTip {{
    background: {SURFACE}; color: {INK}; border: 1px solid {LINE};
    padding: 6px 9px; font-size: 12.5px;
}}
QMessageBox QLabel {{ font-size: 14px; }}
"""


def stylesheet() -> str:
    """Stylesheet mit eingesetzten Pfaden zu den mitgelieferten Grafiken.

    Qt erwartet in ``url()`` Schrägstriche – auch unter Windows.
    """
    from ..paths import icon_path
    name = "chevron-dunkel.png" if DUNKEL_AKTIV else "chevron.png"
    return _stylesheet_text().replace("@CHEVRON@", icon_path(name).as_posix())
