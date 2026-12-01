"""Karte „Automatischer Abruf" (Seite Vermögen) mit Einrichtungs- und
Verbindungsdialog für den PSD2-Abruf über Enable Banking."""

from __future__ import annotations

import os
from datetime import datetime

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
                               QGridLayout, QHBoxLayout, QLineEdit, QPushButton,
                               QVBoxLayout, QWidget)

from ... import bankabruf, service, storage
from ...iban import formatieren
from .. import theme
from ..widgets import Karte, im_hintergrund, label

KONTROLLZENTRUM = "https://enablebanking.com/"


def _knopf(text: str, art: str = "") -> QPushButton:
    b = QPushButton(text)
    if art:
        b.setObjectName(art)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


class _Dialog(QDialog):
    def __init__(self, parent, titel: str, breite: int = 560):
        super().__init__(parent)
        self.setWindowTitle(titel)
        self.setMinimumWidth(breite)
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(24, 22, 24, 20)
        self.v.setSpacing(12)
        self.v.addWidget(label(titel, "KarteTitel"))
        self.status = label("", "Hinweis", umbruch=True)

    def fehler(self, text: str) -> None:
        self.status.setText(f'<span style="color:{theme.GEFAHR}">{text}</span>')


class EinrichtenDialog(_Dialog):
    """Anwendungs-ID und Schlüsseldatei aus dem Enable-Banking-Kontrollzentrum."""

    def __init__(self, parent):
        super().__init__(parent, "Automatischen Abruf einrichten", 620)
        self.v.addWidget(label(
            "Einmalig, ca. 10 Minuten:<br>"
            "1. Bei <b>Enable Banking</b> kostenlos registrieren und im Kontrollzentrum "
            "(Control Panel) eine Anwendung anlegen – Umgebung <b>Production</b>.<br>"
            "2. Dabei die unten stehende <b>Rücksprungadresse</b> (Redirect URL) "
            "eintragen. Der Browser lädt die <b>Schlüsseldatei</b> (.pem) herunter; ihr "
            "Name ist die Anwendungs-ID.<br>"
            "3. Anwendung aktivieren, indem du deine eigenen Konten verknüpfst "
            "(kostenlose private Nutzung, „restricted mode“).<br>"
            "4. Hier Anwendungs-ID und Schlüsseldatei angeben.", "Hinweis", umbruch=True))
        link = _knopf("Enable Banking öffnen", "Link")
        link.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(KONTROLLZENTRUM)))
        self.v.addWidget(link, 0, Qt.AlignmentFlag.AlignLeft)

        e = bankabruf.einstellungen()
        form = QFormLayout()
        form.setSpacing(10)
        self.app_id = QLineEdit(e["app_id"])
        self.app_id.setPlaceholderText("z. B. 3f2c9a1e-…")
        self.datei = QLineEdit()
        self.datei.setPlaceholderText("Schlüsseldatei (.pem) wählen")
        waehlen = _knopf("Wählen …")
        waehlen.clicked.connect(self._waehlen)
        zeile = QHBoxLayout()
        zeile.addWidget(self.datei, 1)
        zeile.addWidget(waehlen)
        self.adresse = QLineEdit(e["rueckadresse"])
        form.addRow("Anwendungs-ID", self.app_id)
        form.addRow("Schlüsseldatei", zeile)
        form.addRow("Rücksprungadresse", self.adresse)
        self.v.addLayout(form)
        self.v.addWidget(self.status)
        h = QHBoxLayout()
        h.addStretch(1)
        ab = _knopf("Abbrechen")
        ab.clicked.connect(self.reject)
        self.ok = _knopf("Speichern und testen", "Primaer")
        self.ok.clicked.connect(self._speichern)
        h.addWidget(ab)
        h.addWidget(self.ok)
        self.v.addLayout(h)
        self.meldung = ""

    def _waehlen(self) -> None:
        pfad, _ = QFileDialog.getOpenFileName(
            self, "Schlüsseldatei wählen", os.path.join(os.path.expanduser("~"), "Downloads"),
            "Schlüssel (*.pem);;Alle Dateien (*)")
        if pfad:
            self.datei.setText(pfad)
            if not self.app_id.text().strip():          # Dateiname = Anwendungs-ID
                self.app_id.setText(os.path.splitext(os.path.basename(pfad))[0])

    def _speichern(self) -> None:
        if not self.datei.text().strip():
            self.fehler("Bitte die Schlüsseldatei (.pem) wählen.")
            return

        def fertig(text: str) -> None:
            self.meldung = text
            self.accept()

        self.status.setText("Teste die Verbindung zu Enable Banking …")
        im_hintergrund(service.bank_einrichten, self.app_id.text(), self.datei.text(),
                       self.adresse.text(), knopf=self.ok, arbeitstext="Teste …",
                       fertig=fertig, fehler=self.fehler)


class VerbindenDialog(_Dialog):
    """Bank wählen → im Browser freigeben → Rücksprungadresse einfügen."""

    def __init__(self, parent, bank: str = "", land: str = "DE"):
        super().__init__(parent, "Bank verbinden", 600)
        self.v.addWidget(label(
            "1. Bank wählen und <b>Im Browser anmelden</b> – du landest beim Login deiner "
            "Bank und gibst den Zugriff frei (Kontostand und Umsätze, nur lesen).<br>"
            "2. Danach leitet die Bank auf die Rücksprungadresse um; die Seite selbst "
            "lädt nicht – das ist richtig. <b>Kopiere die komplette Adresse</b> aus der "
            "Adresszeile des Browsers und füge sie unten ein.<br>"
            "Revolut findest du unter dem Land, in dem dein Revolut-Konto geführt wird "
            "(meist Deutschland oder Litauen).", "Hinweis", umbruch=True))
        form = QFormLayout()
        form.setSpacing(10)
        self.land = QComboBox()
        for code, name in bankabruf.LAENDER.items():
            self.land.addItem(name, code)
        self.land.setCurrentIndex(max(self.land.findData(land), 0))
        self.bank = QComboBox()
        self.bank.setEditable(False)
        self.bank.setMaxVisibleItems(18)
        self.anmelden = _knopf("Im Browser anmelden", "Primaer")
        self.anmelden.clicked.connect(self._anmelden)
        bank_zeile = QHBoxLayout()
        bank_zeile.addWidget(self.bank, 1)
        bank_zeile.addWidget(self.anmelden)
        self.adresse = QLineEdit()
        self.adresse.setPlaceholderText("https://localhost/finance-tool?code=…")
        form.addRow("Land", self.land)
        form.addRow("Bank", bank_zeile)
        form.addRow("Adresse einfügen", self.adresse)
        self.v.addLayout(form)
        self.v.addWidget(self.status)
        h = QHBoxLayout()
        h.addStretch(1)
        ab = _knopf("Abbrechen")
        ab.clicked.connect(self.reject)
        self.ok = _knopf("Verbinden")
        self.ok.clicked.connect(self._verbinden)
        h.addWidget(ab)
        h.addWidget(self.ok)
        self.v.addLayout(h)
        self.ergebnis: dict = {}
        self._vorwahl = bank
        self.land.currentIndexChanged.connect(self._banken_laden)
        self._banken_laden()

    def _banken_laden(self) -> None:
        self.bank.clear()
        self.bank.addItem("Lade Banken …")
        self.bank.setEnabled(False)
        land = self.land.currentData()

        def fertig(banken: list[dict]) -> None:
            self.bank.clear()
            for b in banken:
                self.bank.addItem(b["name"], b)
            self.bank.setEnabled(True)
            vorwahl = self._vorwahl or ("Consorsbank" if land == "DE" else "Revolut")
            i = self.bank.findText(vorwahl, Qt.MatchFlag.MatchStartsWith)
            if i >= 0:
                self.bank.setCurrentIndex(i)
            self.status.setText(f"{len(banken)} Banken verfügbar.")

        im_hintergrund(bankabruf.banken, land, fertig=fertig, fehler=self.fehler)

    def _anmelden(self) -> None:
        b = self.bank.currentData()
        if not b:
            return

        def fertig(url: str) -> None:
            QDesktopServices.openUrl(QUrl(url))
            self.status.setText("Anmeldung im Browser geöffnet. Nach der Freigabe die "
                                "Adresse aus dem Browser hier einfügen.")
            self.ok.setObjectName("Primaer")
            self.ok.style().unpolish(self.ok)
            self.ok.style().polish(self.ok)
            self.adresse.setFocus()

        im_hintergrund(bankabruf.anmeldung_starten, b["name"], b["land"], b["max_sekunden"],
                       knopf=self.anmelden, arbeitstext="Öffne …", fertig=fertig,
                       fehler=self.fehler)

    def _verbinden(self) -> None:
        def fertig(erg: dict) -> None:
            self.ergebnis = erg
            self.accept()

        im_hintergrund(bankabruf.verbinden, self.adresse.text(), knopf=self.ok,
                       arbeitstext="Verbinde …", fertig=fertig, fehler=self.fehler)


class BankabrufKarte(Karte):
    """Status, verbundene Banken und Zuordnung der Bankkonten."""

    geaendert = Signal(str)          # Meldung; Seite lädt danach neu

    def __init__(self, zustand):
        self.b_abruf = _knopf("Jetzt abrufen", "Primaer")
        super().__init__("Automatischer Abruf", self.b_abruf)
        self.zustand = zustand
        self.b_abruf.clicked.connect(self._abrufen)
        self.text = self.add(label("", "Hinweis", umbruch=True))
        self.raster = QGridLayout()
        self.raster.setHorizontalSpacing(14)
        self.raster.setVerticalSpacing(8)
        self.raster.setColumnStretch(0, 1)
        self.v.addLayout(self.raster)
        self.auto = QCheckBox("Beim Programmstart automatisch abrufen (höchstens alle "
                              "6 Stunden – Banken erlauben 4 automatische Abrufe pro Tag)")
        self.auto.toggled.connect(bankabruf.automatisch_setzen)
        self.add(self.auto)
        knoepfe = QHBoxLayout()
        knoepfe.setSpacing(8)
        self.b_einrichten = _knopf("Einrichten …")
        self.b_einrichten.clicked.connect(self._einrichten)
        self.b_verbinden = _knopf("Bank verbinden …")
        self.b_verbinden.clicked.connect(lambda: self._verbinden())
        self.b_entfernen = _knopf("Einrichtung entfernen", "Gefahr")
        self.b_entfernen.clicked.connect(self._entfernen)
        for b in (self.b_verbinden, self.b_einrichten, self.b_entfernen):
            knoepfe.addWidget(b)
        knoepfe.addStretch(1)
        self.v.addLayout(knoepfe)

    # ------------------------------------------------------------------
    def aktualisieren(self, vermoegens_konten: list[dict]) -> None:
        st = service.bank_status()
        while self.raster.count():
            w = self.raster.takeAt(0).widget()
            if w:
                w.hide()                      # sofort weg, gelöscht wird später
                w.deleteLater()
        ein = st["eingerichtet"]
        self.b_abruf.setVisible(ein and bool(st["konten"]))
        self.b_verbinden.setVisible(ein)
        self.b_entfernen.setVisible(ein)
        self.b_einrichten.setText("Einrichtung ändern …" if ein else "Einrichten …")
        self.b_einrichten.setObjectName("" if ein else "Primaer")
        self.b_einrichten.style().unpolish(self.b_einrichten)
        self.b_einrichten.style().polish(self.b_einrichten)
        self.auto.setVisible(ein and bool(st["konten"]))
        self.auto.blockSignals(True)
        self.auto.setChecked(st["automatisch"])
        self.auto.blockSignals(False)
        if not ein:
            self.text.setText(
                "Kontostände (und beim Girokonto die Umsätze) direkt von der Bank holen – "
                "für Consorsbank, Revolut und viele weitere Banken, über die regulierte "
                "PSD2-Schnittstelle von <b>Enable Banking</b> (für private Nutzung "
                "kostenlos). Ein Trade-Republic-Depot ist darüber nicht abrufbar.")
            return
        letzter = st["letzter_abruf"]
        self.text.setText(
            "Verbundene Banken und ihre Konten. Ordne jedes Bankkonto einem Konto der "
            "Vermögensübersicht zu – beim Girokonto kommen auch die Umsätze automatisch. "
            + (f"Letzter Abruf: <b>{datetime.fromisoformat(letzter):%d.%m.%Y %H:%M}</b>."
               if letzter else "Noch kein Abruf."))
        if not st["sitzungen"]:
            self.raster.addWidget(label("Noch keine Bank verbunden.", "Hinweis"), 0, 0)
            return
        zeile = 0
        for s in st["sitzungen"]:
            if s["abgelaufen"]:
                frist = f'<span style="color:{theme.GEFAHR}">Freigabe abgelaufen</span>'
            elif s["bis"]:
                farbe = theme.WARN if s["bald"] else theme.INK_SOFT
                frist = f'<span style="color:{farbe}">Freigabe bis {s["bis"]:%d.%m.%Y}</span>'
            else:
                frist = ""
            self.raster.addWidget(label(f"<b>{s['bank']}</b> &nbsp;{frist}"), zeile, 0)
            erneuern = _knopf("Erneuern")
            erneuern.clicked.connect(lambda _=False, ss=s: self._verbinden(ss["bank"], ss["land"]))
            trennen = _knopf("Trennen")
            trennen.clicked.connect(lambda _=False, ss=s: self._trennen(ss))
            box = QWidget()
            h = QHBoxLayout(box)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(6)
            h.addWidget(erneuern)
            h.addWidget(trennen)
            h.addStretch(1)
            self.raster.addWidget(box, zeile, 1, 1, 2)
            zeile += 1
            for bk in [k for k in st["konten"] if k["session_id"] == s["session_id"]]:
                info = f"<span>{bk['name'] or 'Konto'}"
                if bk["iban"]:
                    info += f" · {formatieren(bk['iban'])}"
                info += "</span>"
                if bk["fehler"]:
                    info += f'<br><span style="color:{theme.GEFAHR}">{bk["fehler"]}</span>'
                zeile_label = label(info, umbruch=True)
                zeile_label.setTextFormat(Qt.TextFormat.RichText)
                zeile_label.setContentsMargins(18, 0, 0, 0)     # unter der Bank eingerückt
                self.raster.addWidget(zeile_label, zeile, 0)
                self.raster.addWidget(label("→", "Hinweis"), zeile, 1)
                self.raster.addWidget(self._auswahl(bk, vermoegens_konten), zeile, 2)
                zeile += 1

    def _auswahl(self, bk: dict, konten: list[dict]) -> QComboBox:
        box = QComboBox()
        box.setMinimumWidth(240)
        box.addItem("nicht verwenden", None)
        for k in konten:
            zusatz = " (mit Umsätzen)" if k["aus_umsaetzen"] else ""
            box.addItem(f"{k['name']}{zusatz}", k["id"])
        box.addItem("+ Neues Konto anlegen", "neu")
        i = box.findData(bk["konto_id"]) if bk["konto_id"] else 0
        box.setCurrentIndex(max(i, 0))
        box.activated.connect(lambda _i, b=box, uid=bk["uid"]: self._zuordnen(uid, b.currentData()))
        return box

    # ------------------------------------------------------------------
    def _melden(self, text: str, fehler: bool = False) -> None:
        self.zustand.melden(text, fehler)
        self.geaendert.emit(text)

    def _einrichten(self) -> None:
        dlg = EinrichtenDialog(self.window())
        if dlg.exec():
            self._melden(dlg.meldung)
            if not storage.bank_sitzungen():
                self._verbinden()

    def _verbinden(self, bank: str = "", land: str = "DE") -> None:
        dlg = VerbindenDialog(self.window(), bank, land)
        if dlg.exec():
            erg = dlg.ergebnis
            zugeordnet = sum(1 for k in erg["konten"] if k["konto_id"])
            self._melden(f"{erg['bank']} verbunden: {len(erg['konten'])} Konten, davon "
                         f"{zugeordnet} automatisch zugeordnet. Prüfe die Zuordnung und "
                         "klicke „Jetzt abrufen“.")

    def _zuordnen(self, uid: str, ziel) -> None:
        try:
            bankabruf.zuordnen(uid, ziel)
        except Exception as exc:  # noqa: BLE001
            self._melden(str(exc), True)
            return
        self._melden("Zuordnung gespeichert.")

    def _trennen(self, s: dict) -> None:
        im_hintergrund(bankabruf.trennen, s["session_id"],
                       fertig=lambda _r: self._melden(f"{s['bank']} getrennt."),
                       fehler=lambda t: self._melden(t, True))

    def _entfernen(self) -> None:
        bankabruf.einrichtung_entfernen()
        self._melden("Automatischer Abruf entfernt (Zugangsdaten und Freigaben gelöscht).")

    def _abrufen(self) -> None:
        def fertig(text: str) -> None:
            self.zustand.melden(text, "Probleme" in text)
            self.zustand.daten_geaendert.emit()

        im_hintergrund(service.bank_abrufen, knopf=self.b_abruf, arbeitstext="Rufe ab …",
                       fertig=fertig, fehler=lambda t: self._melden(t, True))
