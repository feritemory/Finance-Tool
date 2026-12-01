"""Seite „Vermögen": Konten, Kontostände und Gesamtvermögen im Zeitverlauf."""

from __future__ import annotations

import os
from datetime import date

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (QComboBox, QDateEdit, QDialog, QFileDialog,
                               QFormLayout, QGridLayout, QHBoxLayout, QHeaderView,
                               QInputDialog, QLineEdit, QMenu, QMessageBox,
                               QPushButton, QTableWidget, QTableWidgetItem,
                               QToolButton, QVBoxLayout, QWidget)

from ... import service
from ...categories import NEUTRAL, PALETTE
from ...iban import formatieren, ist_gueltig
from ...importer import parse_amount
from ...vermoegen import ARTEN
from .. import theme
from ..charts import Gestapelt
from ..widgets import Aufklapper, Karte, KpiReihe, Seite, euro, label
from .bankabruf import BankabrufKarte

QUELLEN = {"manuell": "manuell", "datei": "aus Datei", "import": "aus Umsatz-Import"}


def _farbe(i: int) -> str:
    return PALETTE[i] if i < len(PALETTE) else NEUTRAL[0]


def _knopf(text: str, art: str = "") -> QPushButton:
    b = QPushButton(text)
    if art:
        b.setObjectName(art)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


# ---------------------------------------------------------------------------
# Dialoge
# ---------------------------------------------------------------------------

class _Formular(QDialog):
    def __init__(self, parent, titel: str):
        super().__init__(parent)
        self.setWindowTitle(titel)
        self.setMinimumWidth(440)
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(24, 22, 24, 20)
        self.v.setSpacing(12)
        self.v.addWidget(label(titel, "KarteTitel"))
        self.form = QFormLayout()
        self.form.setSpacing(10)
        self.v.addLayout(self.form)
        self.fehler = label("", "Hinweis", umbruch=True)
        self.v.addWidget(self.fehler)
        h = QHBoxLayout()
        h.addStretch(1)
        ab = _knopf("Abbrechen")
        ab.clicked.connect(self.reject)
        self.ok = _knopf("Speichern", "Primaer")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self._pruefen)
        h.addWidget(ab)
        h.addWidget(self.ok)
        self.v.addLayout(h)

    def _pruefen(self) -> None:  # pragma: no cover – überschrieben
        self.accept()


class KontoDialog(_Formular):
    def __init__(self, parent, konto: dict | None = None):
        super().__init__(parent, "Konto bearbeiten" if konto else "Konto hinzufügen")
        self.name = QLineEdit(konto["name"] if konto else "")
        self.name.setPlaceholderText("z. B. Tagesgeld, Trade Republic, Revolut")
        self.art = QComboBox()
        self.art.addItems(ARTEN)
        self.art.setCurrentText(konto["art"] if konto else "Tagesgeld")
        self.iban = QLineEdit(formatieren(konto["iban"]) if konto and konto["iban"] else "")
        self.iban.setPlaceholderText("optional")
        self.form.addRow("Name", self.name)
        self.form.addRow("Art", self.art)
        self.form.addRow("IBAN", self.iban)

    def _pruefen(self) -> None:
        if not self.name.text().strip():
            self.fehler.setText("Bitte einen Namen eingeben.")
            return
        if self.iban.text().strip() and not ist_gueltig(self.iban.text()):
            self.fehler.setText("Die IBAN ist ungültig – bitte prüfen oder leer lassen.")
            return
        self.accept()


class StandDialog(_Formular):
    def __init__(self, parent, konto: dict):
        super().__init__(parent, f"Kontostand eintragen – {konto['name']}")
        self.datum = QDateEdit(QDate.currentDate())
        self.datum.setCalendarPopup(True)
        self.datum.setDisplayFormat("dd.MM.yyyy")
        self.betrag = QLineEdit()
        self.betrag.setPlaceholderText("z. B. 5.230,15")
        self.form.addRow("Datum", self.datum)
        self.form.addRow("Kontostand (€)", self.betrag)
        if konto["art"] == "Depot":
            self.v.insertWidget(2, label("Für ein Depot den aktuellen Gesamtwert eintragen "
                                         "(steht in der App auf der Startseite).", "Hinweis",
                                         umbruch=True))
        self.wert = 0.0

    def _pruefen(self) -> None:
        try:
            self.wert = parse_amount(self.betrag.text())
        except ValueError:
            self.fehler.setText("Bitte einen Betrag eingeben, z. B. 1.250,00.")
            return
        self.accept()


class StaendeDialog(QDialog):
    """Gespeicherte Kontostände eines Kontos ansehen und einzelne löschen."""

    def __init__(self, parent, konto: dict):
        super().__init__(parent)
        self.konto = konto
        self.geaendert = False
        self.setWindowTitle(f"Kontostände – {konto['name']}")
        self.setMinimumSize(480, 480)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 22, 24, 20)
        v.addWidget(label(f"Kontostände – {konto['name']}", "KarteTitel"))
        if konto["aus_umsaetzen"]:
            v.addWidget(label("Beim Girokonto werden nur die Ankerwerte gespeichert; "
                              "alle Zwischenstände berechnet das Programm aus deinen "
                              "Umsätzen.", "Hinweis", umbruch=True))
        self.tabelle = QTableWidget(0, 3)
        self.tabelle.setHorizontalHeaderLabels(["Datum", "Kontostand", "Quelle"])
        self.tabelle.verticalHeader().setVisible(False)
        self.tabelle.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tabelle.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tabelle.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        v.addWidget(self.tabelle, 1)
        h = QHBoxLayout()
        weg = _knopf("Ausgewählten löschen", "Gefahr")
        weg.clicked.connect(self._loeschen)
        h.addWidget(weg)
        h.addStretch(1)
        zu = _knopf("Schließen")
        zu.clicked.connect(self.accept)
        h.addWidget(zu)
        v.addLayout(h)
        self._laden()

    def _laden(self) -> None:
        self.staende = list(reversed(service.kontostaende_liste(self.konto["id"])))
        self.tabelle.setRowCount(len(self.staende))
        for i, s in enumerate(self.staende):
            for j, text in enumerate((s["datum"].strftime("%d.%m.%Y"), euro(s["saldo"]),
                                      QUELLEN.get(s["quelle"], s["quelle"]))):
                item = QTableWidgetItem(text)
                if j == 1:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.tabelle.setItem(i, j, item)

    def _loeschen(self) -> None:
        zeilen = self.tabelle.selectionModel().selectedRows()
        if not zeilen:
            return
        s = self.staende[zeilen[0].row()]
        service.kontostand_loeschen(self.konto["id"], s["datum"])
        self.geaendert = True
        self._laden()


# ---------------------------------------------------------------------------
# Seite
# ---------------------------------------------------------------------------

class Vermoegen(Seite):
    def __init__(self, zustand):
        super().__init__("Vermögen",
                         "Kontostände deiner Konten und dein Gesamtvermögen im Zeitverlauf.")
        self.zustand = zustand

        self.kpis = KpiReihe(3)
        self.hinzufuegen(self.kpis)

        self.b_neu = _knopf("Konto hinzufügen", "Primaer")
        self.b_neu.clicked.connect(self._konto_neu)
        self.k_konten = Karte("Konten", self.b_neu)
        self.leer = self.k_konten.add(label(
            "Noch keine Konten. Dein <b>Girokonto</b> erscheint automatisch beim nächsten "
            "Import eines Consorsbank-Exports (der Kontostand steht im Dateikopf). "
            "Weitere Konten wie Tagesgeld, Trade Republic oder Revolut legst du über "
            "<b>Konto hinzufügen</b> an und trägst den Stand ein – oder liest ihn aus "
            "einer Export-Datei der jeweiligen App.", "Hinweis", umbruch=True))
        self.liste = QGridLayout()
        self.liste.setHorizontalSpacing(14)
        self.liste.setVerticalSpacing(10)
        self.liste.setColumnStretch(1, 1)
        self.k_konten.v.addLayout(self.liste)
        self.hinzufuegen(self.k_konten, 20)

        self.k_abruf = BankabrufKarte(zustand)
        self.k_abruf.geaendert.connect(lambda _t: self.als_veraltet_markieren())
        self.hinzufuegen(self.k_abruf, 20)

        k = Karte("Vermögen im Zeitverlauf")
        k.add(label("Kontostände jeweils zum Monatsende; zwischen zwei Einträgen gilt der "
                    "letzte bekannte Stand.", "Hinweis", umbruch=True))
        self.verlauf = k.add(Gestapelt())
        self.tabelle = QTableWidget(0, 1)
        self.tabelle.verticalHeader().setVisible(False)
        self.tabelle.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tabelle.setMinimumHeight(240)
        self.tabelle.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        k.add(Aufklapper("Werte als Tabelle anzeigen", self.tabelle))
        self.k_verlauf = k
        self.hinzufuegen(k, 20)
        self.abschliessen()

        zustand.daten_geaendert.connect(self.als_veraltet_markieren)

    # ------------------------------------------------------------------
    def aktualisieren(self) -> None:
        d = service.vermoegen_uebersicht()
        self._daten = d
        heute = date.today()

        self.kpis.setzen([("Gesamtvermögen", d["gesamt"]),
                          ("Veränderung seit Monatsbeginn", d["seit_monatsbeginn"] or 0.0, True),
                          (f"Veränderung seit Jahresbeginn {heute.year}",
                           d["seit_jahresbeginn"] or 0.0, True)])

        while self.liste.count():
            w = self.liste.takeAt(0).widget()
            if w:
                w.hide()                      # sofort weg, gelöscht wird später
                w.deleteLater()
        konten = d["konten"]
        self.k_abruf.aktualisieren(konten)
        self.leer.setVisible(not konten)
        for i, k in enumerate(konten):
            self._konto_zeile(i, k)

        self.k_verlauf.setVisible(bool(d["perioden"]))
        farben = {k["name"]: _farbe(i) for i, k in enumerate(konten)}
        self.verlauf.setzen(d["perioden"], [k["name"] for k in konten], d["werte"], farben)
        namen = [k["name"] for k in konten]
        self.tabelle.setColumnCount(len(namen) + 2)
        self.tabelle.setHorizontalHeaderLabels(["Monat"] + namen + ["Gesamt"])
        self.tabelle.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tabelle.setRowCount(len(d["perioden"]))
        for r, periode in enumerate(d["perioden"]):
            werte = [periode] + [euro(d["werte"][n][r]) for n in namen] + \
                [euro(d["gesamt_verlauf"][r])]
            for c, text in enumerate(werte):
                item = QTableWidgetItem(text)
                if c:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.tabelle.setItem(r, c, item)

    def _konto_zeile(self, i: int, k: dict) -> None:
        punkt = label(f'<span style="color:{_farbe(i)}">●</span>', "Punkt")
        info = f"<b>{k['name']}</b> &nbsp;<span style='color:{theme.INK_SOFT}'>{k['art']}"
        if k["iban"]:
            info += f" · {formatieren(k['iban'])}"
        if k["aus_umsaetzen"]:
            info += " · aus Umsätzen"
        info += "</span>"
        name = label(info)
        if k["saldo"] is None:
            wert = label("noch kein Stand", "Hinweis")
            stand = label("", "Hinweis")
        else:
            wert = label(f"<b>{euro(k['saldo'])}</b>")
            stand = label(f"Stand {k['stand_vom']:%d.%m.%Y}", "Hinweis")
        wert.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        b_stand = _knopf("Stand eintragen")
        b_stand.clicked.connect(lambda _=False, kk=k: self._stand_eintragen(kk))
        b_datei = _knopf("Aus Datei …")
        b_datei.setToolTip("Kontostände aus einem Export lesen: Consorsbank-CSV, "
                           "Revolut-Kontoauszug (CSV), Trade-Republic-Transaktionsexport "
                           "oder eine eigene CSV mit Datum und Kontostand.")
        b_datei.clicked.connect(lambda _=False, kk=k: self._aus_datei(kk))
        mehr = QToolButton()
        mehr.setObjectName("Mehr")
        mehr.setText("⋯")
        mehr.setCursor(Qt.CursorShape.PointingHandCursor)
        mehr.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menue = QMenu(mehr)
        menue.addAction("Bearbeiten …", lambda kk=k: self._bearbeiten(kk))
        menue.addAction("Kontostände anzeigen …", lambda kk=k: self._staende(kk))
        menue.addSeparator()
        menue.addAction("Konto löschen …", lambda kk=k: self._loeschen(kk))
        mehr.setMenu(menue)

        knoepfe = QWidget()
        h = QHBoxLayout(knoepfe)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        for b in (b_stand, b_datei, mehr):
            h.addWidget(b)
        h.addStretch(1)
        if k["aus_umsaetzen"]:
            b_datei.setVisible(False)       # kommt automatisch aus dem Umsatz-Import
        for spalte, w in enumerate((punkt, name, wert, stand, knoepfe)):
            self.liste.addWidget(w, i, spalte)

    # ------------------------------------------------------------------
    def _fertig(self, text: str) -> None:
        self.zustand.melden(text)
        self.als_veraltet_markieren()

    def _konto_neu(self) -> None:
        dlg = KontoDialog(self)
        if dlg.exec():
            try:
                service.konto_anlegen(dlg.name.text(), dlg.art.currentText(), dlg.iban.text())
            except ValueError as exc:
                self.zustand.melden(str(exc), True)
                return
            self._fertig(f"Konto „{dlg.name.text().strip()}“ angelegt. Trage jetzt den "
                         "Kontostand ein oder lies ihn aus einer Datei.")

    def _bearbeiten(self, k: dict) -> None:
        dlg = KontoDialog(self, k)
        if dlg.exec():
            service.konto_aendern(k["id"], dlg.name.text(), dlg.art.currentText(),
                                  dlg.iban.text())
            self._fertig("Konto gespeichert.")

    def _loeschen(self, k: dict) -> None:
        antwort = QMessageBox.question(
            self, "Finance-Tool",
            f"Konto „{k['name']}“ mit allen gespeicherten Kontoständen löschen?\n"
            "Deine Umsätze bleiben davon unberührt.")
        if antwort == QMessageBox.StandardButton.Yes:
            self._fertig(service.konto_loeschen(k["id"]))

    def _stand_eintragen(self, k: dict) -> None:
        dlg = StandDialog(self, k)
        if dlg.exec():
            self._fertig(service.kontostand_eintragen(
                k["id"], dlg.datum.date().toPython(), dlg.wert))

    def _staende(self, k: dict) -> None:
        dlg = StaendeDialog(self, k)
        dlg.exec()
        if dlg.geaendert:
            self.als_veraltet_markieren()

    def _aus_datei(self, k: dict) -> None:
        pfad, _ = QFileDialog.getOpenFileName(
            self, f"Export für „{k['name']}“ wählen",
            os.path.join(os.path.expanduser("~"), "Downloads"),
            "Export-Dateien (*.csv *.txt);;Alle Dateien (*)")
        if pfad:
            self.datei_einlesen(k, pfad)

    def datei_einlesen(self, k: dict, pfad: str, produkt: str | None = None,
                       endsaldo: float | None = None, nachfragen: bool = True) -> bool:
        """Liest Kontostände aus einer Datei; fragt bei Bedarf nach Produkt
        (Revolut) bzw. aktuellem Kontostand (Dateien ohne Saldo-Spalte)."""
        try:
            erg = service.kontostaende_pruefen(pfad, produkt, endsaldo)
            if erg.produkte and not erg.staende and produkt is None:
                if not nachfragen:
                    return False
                wahl, ok = QInputDialog.getItem(
                    self, "Finance-Tool", "Die Datei enthält mehrere Konten/Produkte. "
                    "Welches gehört zu „" + k["name"] + "“?", erg.produkte, 0, False)
                if not ok:
                    return False
                return self.datei_einlesen(k, pfad, wahl, endsaldo, nachfragen)
            if erg.braucht_endsaldo:
                if not nachfragen:
                    return False
                text, ok = QInputDialog.getText(
                    self, "Finance-Tool",
                    "Die Datei enthält Buchungen, aber keinen Kontostand.\n"
                    f"Wie hoch war der Kontostand am {erg.letztes_datum:%d.%m.%Y} "
                    "(Tag der letzten Buchung)?")
                if not ok:
                    return False
                return self.datei_einlesen(k, pfad, produkt, parse_amount(text), nachfragen)
            self._fertig(service.kontostaende_uebernehmen(k["id"], erg))
            return True
        except (ValueError, OSError) as exc:
            self.zustand.melden(str(exc), True)
            return False
