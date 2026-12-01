"""Hauptfenster: Seitenleiste mit Navigation und Filtern, rechts die Seiten."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QFrame,
                               QHBoxLayout, QMainWindow, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import paths, service
from ..categories import CATEGORY_NAMES
from .seiten.einstellungen import Einstellungen
from .seiten.fixkosten import Fixkosten
from .seiten.importieren import Importieren
from .seiten.transaktionen import Transaktionen
from .seiten.uebersicht import Uebersicht
from .seiten.vermoegen import Vermoegen
from . import theme
from .widgets import Toast, label
from .zustand import Zustand

NAVIGATION = [
    ("uebersicht", "▤", "Übersicht"),
    ("fixkosten", "↻", "Fixkosten"),
    ("transaktionen", "≡", "Transaktionen"),
    ("vermoegen", "◔", "Vermögen"),
    ("import", "↓", "Import"),
    ("einstellungen", "⚙", "Einstellungen"),
]


class Hauptfenster(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Finance-Tool")
        icon = paths.icon_path("icon.png")
        if icon.exists():
            self.setWindowIcon(QIcon(str(icon)))
        self.resize(1360, 900)
        self.setMinimumSize(1000, 680)

        self.zustand = Zustand()
        zentral = QWidget()
        h = QHBoxLayout(zentral)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addWidget(self._seitenleiste())

        self.stapel = QStackedWidget()
        self.seiten = {
            "uebersicht": Uebersicht(self.zustand),
            "fixkosten": Fixkosten(self.zustand),
            "transaktionen": Transaktionen(self.zustand),
            "vermoegen": Vermoegen(self.zustand),
            "import": Importieren(self.zustand),
            "einstellungen": Einstellungen(self.zustand),
        }
        for s in self.seiten.values():
            self.stapel.addWidget(s)
        h.addWidget(self.stapel, 1)
        self.setCentralWidget(zentral)

        self.toast = Toast(zentral)
        self.zustand.meldung.connect(self.toast.zeigen)
        self.zustand.daten_geaendert.connect(self._stammdaten_laden)
        self.zustand.darstellung_geaendert.connect(self.darstellung_anwenden)
        self.zustand.filter_anfordern.connect(self.filter_setzen)
        self._stammdaten_laden()
        # Automatischer Bankabruf beim Start (nur wenn eingerichtet und fällig).
        QTimer.singleShot(1500, self._bankabruf_beim_start)
        # "Wie Windows": Umschalten im System sofort übernehmen.
        try:
            QApplication.styleHints().colorSchemeChanged.connect(self._system_wechsel)
        except AttributeError:
            pass

        # Strg+1 … Strg+6 wechseln die Seiten
        for i, (schluessel, *_r) in enumerate(NAVIGATION, start=1):
            QShortcut(QKeySequence(f"Ctrl+{i}"), self,
                      activated=lambda s=schluessel: self.zeige(s))

    # ------------------------------------------------------------------
    def _seitenleiste(self) -> QFrame:
        self._sperre = True                 # Signale beim Aufbau ignorieren
        leiste = QFrame()
        leiste.setObjectName("Seitenleiste")
        leiste.setFixedWidth(250)
        v = QVBoxLayout(leiste)
        v.setContentsMargins(12, 18, 12, 14)
        v.setSpacing(1)

        self.marke = label("", "Marke")
        self._marke_faerben()
        v.addWidget(self.marke)
        v.addSpacing(16)

        self.nav = QButtonGroup(self)
        self.nav.setExclusive(True)
        self.nav_knoepfe: dict[str, QPushButton] = {}
        for schluessel, symbol, text in NAVIGATION:
            b = QPushButton(f"  {symbol}    {text}")
            b.setObjectName("Nav")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, s=schluessel: self.zeige(s))
            self.nav.addButton(b)
            self.nav_knoepfe[schluessel] = b
            v.addWidget(b)
        self.nav_knoepfe["uebersicht"].setChecked(True)

        v.addSpacing(16)
        trenner = QFrame()
        trenner.setObjectName("Trenner")
        v.addWidget(trenner)
        v.addSpacing(14)
        v.addWidget(label("FILTER", "Abschnitt"))
        v.addSpacing(8)

        self.f_jahr, self.f_monat, self.f_kategorie = QComboBox(), QComboBox(), QComboBox()
        self.f_unter = QComboBox()
        for name, box in (("Jahr", self.f_jahr), ("Monat", self.f_monat),
                          ("Kategorie", self.f_kategorie),
                          ("Unterkategorie", self.f_unter)):
            v.addWidget(label(name, "Feldname"))
            v.addSpacing(4)
            rahmen = QHBoxLayout()
            rahmen.setContentsMargins(8, 0, 8, 0)
            rahmen.addWidget(box)
            v.addLayout(rahmen)
            v.addSpacing(10)
        self.f_kategorie.addItem("Alle Kategorien", "")
        for k in CATEGORY_NAMES:
            self.f_kategorie.addItem(k, k)
        self.f_jahr.currentIndexChanged.connect(self._jahr_geaendert)
        self.f_monat.currentIndexChanged.connect(self._filter_geaendert)
        self.f_kategorie.currentIndexChanged.connect(self._kategorie_geaendert)
        self.f_unter.currentIndexChanged.connect(self._filter_geaendert)
        self.f_unter.addItem("Alle", "")
        self.f_unter.setEnabled(False)

        v.addStretch(1)
        trenner2 = QFrame()
        trenner2.setObjectName("Trenner")
        v.addWidget(trenner2)
        v.addSpacing(10)
        self.fuss = label("", "Fuss", umbruch=True)
        v.addWidget(self.fuss)
        self._sperre = False
        return leiste

    # ------------------------------------------------------------------
    def _bankabruf_beim_start(self) -> None:
        from .widgets import im_hintergrund

        def fertig(text: str) -> None:
            if text:
                self.zustand.melden(text, "Probleme" in text)
                self.zustand.daten_geaendert.emit()

        im_hintergrund(service.bank_abrufen_wenn_faellig, fertig=fertig,
                       fehler=lambda t: self.zustand.melden(f"Bankabruf: {t}", True))

    def _marke_faerben(self) -> None:
        self.marke.setText(f'<span style="color:{theme.AKZENT}">◧</span>&nbsp; Finance-Tool')

    def darstellung_anwenden(self, modus: str) -> None:
        """Hell/Dunkel sofort umschalten: Stylesheet, Palette, Diagrammfarben."""
        self._modus = modus
        theme.anwenden(QApplication.instance(), modus)
        self._marke_faerben()
        # Seiten neu zeichnen lassen (Diagramme holen sich dabei die neuen Farben).
        self.zustand.daten_geaendert.emit()

    def _system_wechsel(self, *_a) -> None:
        if getattr(self, "_modus", service.darstellung()) == "system":
            self.darstellung_anwenden("system")

    def filter_setzen(self, kategorie: str, unterkategorie: str = "") -> None:
        """Filter von außen setzen (Drill-down aus der Übersicht)."""
        i = self.f_kategorie.findData(kategorie)
        if i < 0:
            return
        self._sperre = True
        self.f_kategorie.setCurrentIndex(i)
        self._unter_fuellen()
        j = self.f_unter.findData(unterkategorie)
        self.f_unter.setCurrentIndex(j if j >= 0 else 0)
        self._sperre = False
        self._filter_uebernehmen()

    def _unter_fuellen(self) -> None:
        kat = self.f_kategorie.currentData() or ""
        alt = self.zustand.filter.unterkategorie
        self.f_unter.clear()
        self.f_unter.addItem("Alle", "")
        if kat:
            for n in service.unterkategorien_fuer(kat):
                self.f_unter.addItem(n, n)
            self.f_unter.addItem("Ohne Unterkategorie", "Ohne Unterkategorie")
        i = self.f_unter.findData(alt)
        self.f_unter.setCurrentIndex(i if i >= 0 else 0)
        self.f_unter.setEnabled(bool(kat))

    def _kategorie_geaendert(self) -> None:
        if self._sperre:
            return
        self._sperre = True
        self.zustand.filter.unterkategorie = ""
        self._unter_fuellen()
        self._sperre = False
        self._filter_geaendert()

    def zeige(self, schluessel: str) -> None:
        self.nav_knoepfe[schluessel].setChecked(True)
        self.stapel.setCurrentWidget(self.seiten[schluessel])

    def _stammdaten_laden(self) -> None:
        m = service.meta()
        self.fuss.setText(f"Datenbestand: {m['anzahl']} Umsätze<br>"
                          f"Zeitraum: {m['von']} – {m['bis']}" if m["anzahl"]
                          else "Noch keine Umsätze.")
        self._monate = m["monate"]
        self._sperre = True
        alt = self.zustand.filter.jahr
        self.f_jahr.clear()
        self.f_jahr.addItem("Alle Jahre", "alle")
        for j in m["jahre"]:
            self.f_jahr.addItem(j, j)
        i = self.f_jahr.findData(alt)
        self.f_jahr.setCurrentIndex(i if i >= 0 else 0)
        self._monate_fuellen()
        self._unter_fuellen()
        self._sperre = False
        self._filter_uebernehmen()

    def _monate_fuellen(self) -> None:
        jahr = self.f_jahr.currentData() or "alle"
        alt = self.zustand.filter.monat
        self.f_monat.clear()
        self.f_monat.addItem("Alle Monate", "alle")
        for mo in self._monate:
            if jahr == "alle" or mo.startswith(jahr):
                j, m = mo.split("-")
                self.f_monat.addItem(f"{m}/{j}", mo)
        i = self.f_monat.findData(alt)
        self.f_monat.setCurrentIndex(i if i >= 0 else 0)

    def _jahr_geaendert(self) -> None:
        if self._sperre:
            return
        self._sperre = True
        self._monate_fuellen()
        self._sperre = False
        self._filter_geaendert()

    def _filter_geaendert(self) -> None:
        if not self._sperre:
            self._filter_uebernehmen()

    def _filter_uebernehmen(self) -> None:
        """Auswahl der Seitenleiste in den Filter übernehmen; nur bei echter
        Änderung die Seiten benachrichtigen (z. B. wenn nach einem Löschen der
        gewählte Monat nicht mehr existiert)."""
        f = self.zustand.filter
        kat = self.f_kategorie.currentData() or ""
        neu = (self.f_jahr.currentData() or "alle", self.f_monat.currentData() or "alle",
               kat, (self.f_unter.currentData() or "") if kat else "")
        if neu != (f.jahr, f.monat, f.kategorie, f.unterkategorie):
            f.jahr, f.monat, f.kategorie, f.unterkategorie = neu
            self.zustand.filter_geaendert.emit()
