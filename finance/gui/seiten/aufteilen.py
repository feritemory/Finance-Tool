"""Dialog „Buchung aufteilen": einen Umsatz auf mehrere Kategorien verteilen."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QGridLayout, QHBoxLayout,
                               QLineEdit, QPushButton, QVBoxLayout)

from ... import service
from ...categories import CATEGORY_NAMES
from ...importer import parse_amount
from ..widgets import euro, label


class AufteilenDialog(QDialog):
    """Der erste Teil bekommt automatisch den Rest – so ergibt die Summe immer
    genau den Umsatzbetrag. Beträge werden ohne Vorzeichen eingegeben."""

    def __init__(self, parent, zeile: dict):
        super().__init__(parent)
        self.setWindowTitle("Buchung aufteilen")
        self.setMinimumWidth(720)
        self.z = zeile
        self.vorzeichen = -1.0 if zeile["betrag"] < 0 else 1.0
        self.gesamt = abs(zeile["betrag"])
        self.meldung = ""
        self.zeilen: list[dict] = []

        v = QVBoxLayout(self)
        v.setContentsMargins(24, 22, 24, 20)
        v.setSpacing(10)
        v.addWidget(label("Buchung aufteilen", "KarteTitel"))
        v.addWidget(label(
            f"{zeile['datum']:%d.%m.%Y} · {zeile['empfaenger'].strip() or '–'} · "
            f"<b>{euro(zeile['betrag'])}</b>", "Hinweis", umbruch=True))
        v.addWidget(label("Beträge ohne Vorzeichen eingeben. Der erste Teil erhält "
                          "automatisch den Rest.", "Hinweis", umbruch=True))

        self.raster = QGridLayout()
        self.raster.setHorizontalSpacing(10)
        self.raster.setVerticalSpacing(8)
        for i, kopf in enumerate(("Betrag", "Kategorie", "Unterkategorie")):
            self.raster.addWidget(label(kopf, "KpiLabel"), 0, i)
        self.raster.setColumnStretch(1, 3)
        self.raster.setColumnStretch(2, 2)
        v.addLayout(self.raster)

        plus = QPushButton("+ Weiteren Teil hinzufügen")
        plus.setObjectName("Link")
        plus.setCursor(Qt.CursorShape.PointingHandCursor)
        plus.clicked.connect(lambda: self._zeile_hinzufuegen())
        v.addWidget(plus, 0, Qt.AlignmentFlag.AlignLeft)

        self.status = label("", "Hinweis", umbruch=True)
        v.addWidget(self.status)

        knoepfe = QHBoxLayout()
        if zeile["teile"]:
            weg = QPushButton("Aufteilung aufheben")
            weg.setObjectName("Gefahr")
            weg.clicked.connect(self._aufheben)
            knoepfe.addWidget(weg)
        knoepfe.addStretch(1)
        abbrechen = QPushButton("Abbrechen")
        abbrechen.clicked.connect(self.reject)
        self.speichern = QPushButton("Speichern")
        self.speichern.setObjectName("Primaer")
        self.speichern.clicked.connect(self._speichern)
        knoepfe.addWidget(abbrechen)
        knoepfe.addWidget(self.speichern)
        v.addSpacing(6)
        v.addLayout(knoepfe)

        if zeile["teile"]:
            for t in zeile["teile"]:
                self._zeile_hinzufuegen(t["kategorie"], t["unterkategorie"], abs(t["betrag"]))
        else:
            self._zeile_hinzufuegen(zeile["kategorie"], zeile["unterkategorie"])
            self._zeile_hinzufuegen(zeile["kategorie"], "")
        self._neu_rechnen()

    # ------------------------------------------------------------------
    def _zeile_hinzufuegen(self, kategorie: str = "", unter: str = "",
                           betrag: float | None = None) -> None:
        nr = len(self.zeilen)
        feld = QLineEdit()
        feld.setFixedWidth(130)
        feld.setAlignment(Qt.AlignmentFlag.AlignRight)
        if nr == 0:
            feld.setReadOnly(True)
            feld.setToolTip("Rest: Umsatzbetrag abzüglich der übrigen Teile")
        else:
            feld.setPlaceholderText("0,00")
            if betrag:
                feld.setText(f"{betrag:.2f}".replace(".", ","))
            feld.textChanged.connect(self._neu_rechnen)
        kat = QComboBox()
        kat.addItems(CATEGORY_NAMES)
        kat.setMaxVisibleItems(len(CATEGORY_NAMES))
        kat.setCurrentText(kategorie or self.z["kategorie"])
        sub = QComboBox()
        sub.setEditable(True)
        sub.setMinimumWidth(190)
        sub.lineEdit().setPlaceholderText("keine")
        eintrag = {"betrag": feld, "kat": kat, "sub": sub}
        kat.currentTextChanged.connect(lambda _t, e=eintrag: self._unter_fuellen(e))
        self._unter_fuellen(eintrag, unter)
        zeile = nr + 1
        self.raster.addWidget(feld, zeile, 0)
        self.raster.addWidget(kat, zeile, 1)
        self.raster.addWidget(sub, zeile, 2)
        self.zeilen.append(eintrag)
        if nr:
            feld.setFocus()
        self._neu_rechnen()

    def _unter_fuellen(self, eintrag: dict, wert: str | None = None) -> None:
        box = eintrag["sub"]
        alt = box.currentText() if wert is None else wert
        box.clear()
        box.addItem("")
        box.addItems(service.unterkategorien_fuer(eintrag["kat"].currentText()))
        box.setCurrentText(alt if wert is not None else "")

    def _betraege(self) -> list[float] | None:
        werte = []
        for e in self.zeilen[1:]:
            text = e["betrag"].text().strip()
            if not text:
                werte.append(0.0)
                continue
            try:
                werte.append(abs(parse_amount(text)))
            except ValueError:
                return None
        return werte

    def _neu_rechnen(self) -> None:
        if not self.zeilen:
            return
        werte = self._betraege()
        if werte is None:
            self.status.setText("Bitte nur Zahlen eingeben, z. B. 12,50.")
            self.speichern.setEnabled(False)
            return
        rest = round(self.gesamt - sum(werte), 2)
        self.zeilen[0]["betrag"].setText(euro(rest).replace(" €", ""))
        if rest <= 0:
            self.status.setText(f"Die Teile übersteigen den Umsatz um {euro(-rest)}.")
            self.speichern.setEnabled(False)
        elif not any(w > 0 for w in werte):
            self.status.setText("Trage bei mindestens einem weiteren Teil einen Betrag ein.")
            self.speichern.setEnabled(False)
        else:
            self.status.setText(f"Summe: {euro(self.gesamt)} – passt.")
            self.speichern.setEnabled(True)

    def _speichern(self) -> None:
        werte = self._betraege() or []
        rest = round(self.gesamt - sum(werte), 2)
        teile = [{"betrag": self.vorzeichen * rest,
                  "kategorie": self.zeilen[0]["kat"].currentText(),
                  "unterkategorie": self.zeilen[0]["sub"].currentText().strip()}]
        for e, w in zip(self.zeilen[1:], werte):
            if w > 0:
                teile.append({"betrag": self.vorzeichen * w,
                              "kategorie": e["kat"].currentText(),
                              "unterkategorie": e["sub"].currentText().strip()})
        try:
            self.meldung = service.aufteilen(self.z["id"], teile)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.accept()

    def _aufheben(self) -> None:
        self.meldung = service.aufteilung_aufheben(self.z["id"])
        self.accept()
