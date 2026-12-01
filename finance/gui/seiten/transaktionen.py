"""Seite „Transaktionen": alle Umsätze, Kategorie und Fixkosten direkt ändern."""

from __future__ import annotations

from PySide6.QtCore import (QAbstractTableModel, QModelIndex, QRectF,
                            QSortFilterProxyModel, Qt, QTimer, Signal)
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView,
                               QInputDialog, QLineEdit, QMenu, QPushButton, QStyle,
                               QStyledItemDelegate, QTableView, QWidget)

from ... import service
from ...categories import CATEGORY_NAMES, COLOR_MAP
from .. import theme
from ..widgets import Seite, euro, label
from .aufteilen import AufteilenDialog

SPALTEN = ["Datum", "Betrag", "Kategorie", "Unterkategorie", "Empfänger",
           "Verwendungszweck", "Fixkosten"]
DATUM, BETRAG, KATEGORIE, UNTER, EMPFAENGER, ZWECK, FIX = range(7)
SORTIER = Qt.ItemDataRole.UserRole + 1
KEINE = "— keine —"
NEU = "+ Neue Unterkategorie …"


def _kategorie_text(z: dict) -> str:
    return f"Aufgeteilt · {len(z['teile'])} Teile" if z["teile"] else z["kategorie"]


def _unter_text(z: dict) -> str:
    if z["teile"]:
        return "–"
    return z["unterkategorie"]


class Modell(QAbstractTableModel):
    """Tabellenmodell über der Umsatzliste. Änderungen gehen direkt an den
    Service und werden per Signal gemeldet."""

    geaendert = Signal(str, int)          # (Art der Änderung, mitgeänderte Buchungen)
    fehler = Signal(str)

    def __init__(self):
        super().__init__()
        self.zeilen: list[dict] = []

    def setzen(self, zeilen: list[dict]) -> None:
        self.beginResetModel()
        self.zeilen = zeilen
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):  # noqa: N802
        return 0 if parent.isValid() else len(self.zeilen)

    def columnCount(self, parent=QModelIndex()):  # noqa: N802
        return 0 if parent.isValid() else len(SPALTEN)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation == Qt.Orientation.Horizontal:
            if role == Qt.ItemDataRole.DisplayRole:
                return SPALTEN[section]
            if role == Qt.ItemDataRole.TextAlignmentRole:
                if section == BETRAG:
                    return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return None

    def flags(self, index):
        f = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        aufgeteilt = bool(self.zeilen[index.row()]["teile"])
        if index.column() in (KATEGORIE, UNTER) and not aufgeteilt:
            f |= Qt.ItemFlag.ItemIsEditable
        if index.column() == FIX:
            f |= Qt.ItemFlag.ItemIsUserCheckable
        return f

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        z = self.zeilen[index.row()]
        c = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return {DATUM: z["datum"].strftime("%d.%m.%Y"), BETRAG: euro(z["betrag"]),
                    KATEGORIE: _kategorie_text(z), UNTER: _unter_text(z),
                    EMPFAENGER: z["empfaenger"].strip(), ZWECK: z["zweck"], FIX: ""}[c]
        if role == Qt.ItemDataRole.EditRole and c == KATEGORIE:
            return z["kategorie"]
        if role == Qt.ItemDataRole.EditRole and c == UNTER:
            return z["unterkategorie"]
        if role == Qt.ItemDataRole.UserRole:          # ganze Zeile (für Delegates)
            return z
        if role == SORTIER:
            # Nur einfache Werte (Zahl/Text) – Qt kann Python-Tupel nicht
            # vergleichen und würde sonst willkürlich sortieren. Datum + ID als
            # eine Zahl, damit Buchungen vom selben Tag stabil bleiben.
            return {DATUM: z["datum"].toordinal() * 10_000_000 + z["id"],
                    BETRAG: z["betrag"],
                    KATEGORIE: _kategorie_text(z), UNTER: _unter_text(z).lower(),
                    EMPFAENGER: z["empfaenger"].lower(),
                    ZWECK: z["zweck"].lower(), FIX: int(z["fixkosten"])}[c]
        if role == Qt.ItemDataRole.CheckStateRole and c == FIX:
            return Qt.CheckState.Checked if z["fixkosten"] else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.ForegroundRole and c == BETRAG:
            return QColor(theme.GEFAHR if z["betrag"] < 0 else theme.POSITIV_TEXT)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if c == BETRAG:
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ToolTipRole and c in (EMPFAENGER, ZWECK):
            return z["empfaenger"].strip() if c == EMPFAENGER else z["zweck"]
        if role == Qt.ItemDataRole.ToolTipRole and c in (KATEGORIE, UNTER) and z["teile"]:
            return "<br>".join(
                f"{euro(t['betrag'])} · {t['kategorie']}"
                + (f" › {t['unterkategorie']}" if t["unterkategorie"] else "")
                for t in z["teile"]) + "<br><i>Ändern: Rechtsklick → Aufteilung bearbeiten</i>"
        return None

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):  # noqa: N802
        z = self.zeilen[index.row()]
        try:
            if index.column() == KATEGORIE and role == Qt.ItemDataRole.EditRole:
                if value == z["kategorie"]:
                    return False
                mit = service.kategorie_setzen(z["id"], value)
                z["kategorie"] = value
                self.dataChanged.emit(index, index)
                self.geaendert.emit("Kategorie gespeichert", mit)
                return True
            if index.column() == UNTER and role == Qt.ItemDataRole.EditRole:
                value = (value or "").strip()
                if value == z["unterkategorie"]:
                    return False
                mit = service.unterkategorie_setzen(z["id"], value)
                z["unterkategorie"] = value
                self.dataChanged.emit(index, index)
                self.geaendert.emit("Unterkategorie gespeichert", mit)
                return True
            if index.column() == FIX and role == Qt.ItemDataRole.CheckStateRole:
                an = Qt.CheckState(value) == Qt.CheckState.Checked
                mit = service.fixkosten_setzen(z["id"], an)
                z["fixkosten"] = an
                self.dataChanged.emit(index, index)
                self.geaendert.emit("Fixkosten-Kennzeichen gespeichert", mit)
                return True
        except Exception as exc:  # noqa: BLE001
            self.fehler.emit(str(exc))
        return False


class KategorieAuswahl(QStyledItemDelegate):
    """Kategorie-Zelle: farbiger Punkt + Pfeil; Klick öffnet eine Auswahlliste,
    die Wahl wird sofort gespeichert."""

    def paint(self, p, option, index):
        self.initStyleOption(option, index)
        stil = option.widget.style() if option.widget else None
        option.text = ""
        if stil:
            stil.drawControl(QStyle.ControlElement.CE_ItemViewItem, option, p, option.widget)
        r = QRectF(option.rect).adjusted(10, 0, -10, 0)
        name = index.data(Qt.ItemDataRole.DisplayRole) or ""
        z = index.data(Qt.ItemDataRole.UserRole) or {}
        p.save()
        p.setRenderHint(p.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        if z.get("teile"):                     # aufgeteilt: Punkte der Teile
            for i, t in enumerate(z["teile"][:3]):
                p.setBrush(QColor(COLOR_MAP.get(t["kategorie"], theme.INK_FAINT)))
                p.drawRoundedRect(QRectF(r.left() + i * 5, r.center().y() - 4.5, 9, 9), 3, 3)
            p.setPen(QColor(theme.INK_SOFT))
            text_r = r.adjusted(16 + 5 * min(len(z["teile"]) - 1, 2), 0, 0, 0)
            p.drawText(text_r, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, name)
            p.restore()
            return
        p.setBrush(QColor(COLOR_MAP.get(name, theme.INK_FAINT)))
        p.drawRoundedRect(QRectF(r.left(), r.center().y() - 4.5, 9, 9), 3, 3)
        p.setPen(QColor(theme.INK))
        text_r = r.adjusted(16, 0, -16, 0)
        p.drawText(text_r, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   option.fontMetrics.elidedText(name, Qt.TextElideMode.ElideRight,
                                                 int(text_r.width())))
        p.setPen(QColor(theme.INK_FAINT))
        p.drawText(r, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, "▾")
        p.restore()

    def createEditor(self, parent, option, index):  # noqa: N802
        box = QComboBox(parent)
        box.addItems(CATEGORY_NAMES)
        box.setMaxVisibleItems(len(CATEGORY_NAMES))
        box.activated.connect(lambda _i, b=box: (self.commitData.emit(b),
                                                 self.closeEditor.emit(b)))
        return box

    def setEditorData(self, editor, index):  # noqa: N802
        editor.setCurrentText(index.data(Qt.ItemDataRole.EditRole))
        QTimer.singleShot(0, editor.showPopup)        # Liste sofort aufklappen

    def setModelData(self, editor, model, index):  # noqa: N802
        model.setData(index, editor.currentText(), Qt.ItemDataRole.EditRole)


class UnterkategorieAuswahl(QStyledItemDelegate):
    """Unterkategorie-Zelle: Auswahl der Unterkategorien der Zeilen-Kategorie,
    "keine" oder eine neue anlegen."""

    def paint(self, p, option, index):
        self.initStyleOption(option, index)
        z = index.data(Qt.ItemDataRole.UserRole) or {}
        stil = option.widget.style() if option.widget else None
        text = option.text
        option.text = ""
        if stil:
            stil.drawControl(QStyle.ControlElement.CE_ItemViewItem, option, p, option.widget)
        r = QRectF(option.rect).adjusted(10, 0, -10, 0)
        p.save()
        p.setPen(QColor(theme.INK if text and text != "–" else theme.INK_FAINT))
        p.drawText(r.adjusted(0, 0, -16, 0),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   option.fontMetrics.elidedText(text, Qt.TextElideMode.ElideRight,
                                                 int(r.width() - 16)))
        if not z.get("teile"):
            p.setPen(QColor(theme.INK_FAINT))
            p.drawText(r, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, "▾")
        p.restore()

    def createEditor(self, parent, option, index):  # noqa: N802
        z = index.data(Qt.ItemDataRole.UserRole)
        box = QComboBox(parent)
        box.addItem(KEINE, "")
        for n in service.unterkategorien_fuer(z["kategorie"]):
            box.addItem(n, n)
        box.addItem(NEU, NEU)
        box.setMaxVisibleItems(16)
        box.activated.connect(lambda _i, b=box: (self.commitData.emit(b),
                                                 self.closeEditor.emit(b)))
        return box

    def setEditorData(self, editor, index):  # noqa: N802
        i = editor.findData(index.data(Qt.ItemDataRole.EditRole) or "")
        editor.setCurrentIndex(max(i, 0))
        QTimer.singleShot(0, editor.showPopup)

    def setModelData(self, editor, model, index):  # noqa: N802
        wert = editor.currentData()
        if wert == NEU:
            z = index.data(Qt.ItemDataRole.UserRole)
            name, ok = QInputDialog.getText(
                editor.window(), "Neue Unterkategorie",
                f"Name der neuen Unterkategorie in „{z['kategorie']}“:")
            if not ok or not name.strip():
                return
            wert = name.strip()
        model.setData(index, wert, Qt.ItemDataRole.EditRole)


class Transaktionen(Seite):
    def __init__(self, zustand):
        super().__init__(
            "Transaktionen",
            "Änderungen gelten für <b>alle Buchungen desselben Empfängers</b> und wirken "
            "sofort in allen Bereichen. Kategorie und Unterkategorie per Klick ändern, "
            "Rechtsklick auf eine Zeile zum Aufteilen.")
        self.zustand = zustand

        self.suche = QLineEdit()
        self.suche.setPlaceholderText("Suche nach Empfänger oder Verwendungszweck …")
        self.suche.setClearButtonEnabled(True)
        self._such_timer = QTimer(self, singleShot=True, interval=250)
        self._such_timer.timeout.connect(self.aktualisieren)
        self.suche.textChanged.connect(lambda _t: self._such_timer.start())
        self.b_aufteilen = QPushButton("Buchung aufteilen …")
        self.b_aufteilen.setToolTip("Ausgewählte Buchung auf mehrere Kategorien verteilen "
                                    "(auch per Rechtsklick auf eine Zeile).")
        self.b_aufteilen.setEnabled(False)
        self.b_aufteilen.clicked.connect(lambda: self._aufteilen(self._gewaehlt()))
        oben = QWidget()
        h = QHBoxLayout(oben)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(10)
        h.addWidget(self.suche, 1)
        h.addWidget(self.b_aufteilen)
        self.hinzufuegen(oben)

        self.modell = Modell()
        self.modell.geaendert.connect(self._nach_aenderung)
        self.modell.fehler.connect(lambda t: zustand.melden(f"Fehler: {t}", True))
        self.proxy = QSortFilterProxyModel()
        self.proxy.setSourceModel(self.modell)
        self.proxy.setSortRole(SORTIER)

        t = QTableView()
        t.setModel(self.proxy)
        t.setItemDelegateForColumn(KATEGORIE, KategorieAuswahl(t))
        t.setItemDelegateForColumn(UNTER, UnterkategorieAuswahl(t))
        t.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        t.customContextMenuRequested.connect(self._kontextmenue)
        t.setSortingEnabled(True)
        t.sortByColumn(DATUM, Qt.SortOrder.DescendingOrder)
        t.verticalHeader().setVisible(False)
        t.verticalHeader().setDefaultSectionSize(36)
        t.setShowGrid(False)
        t.setWordWrap(False)
        t.setMouseTracking(True)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setEditTriggers(QAbstractItemView.EditTrigger.SelectedClicked
                          | QAbstractItemView.EditTrigger.CurrentChanged
                          | QAbstractItemView.EditTrigger.DoubleClicked)
        t.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        t.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        kopf = t.horizontalHeader()
        kopf.setHighlightSections(False)
        kopf.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for spalte, breite in ((DATUM, 104), (BETRAG, 112), (KATEGORIE, 230),
                               (UNTER, 170), (EMPFAENGER, 220), (FIX, 86)):
            t.setColumnWidth(spalte, breite)
        kopf.setSectionResizeMode(ZWECK, QHeaderView.ResizeMode.Stretch)
        t.setMinimumHeight(420)
        self.tabelle = t
        t.selectionModel().selectionChanged.connect(
            lambda *_a: self.b_aufteilen.setEnabled(self._gewaehlt() is not None))
        self.hinzufuegen(t, 12, dehnen=1)           # Tabelle füllt die Fensterhöhe

        self.info = label("", "Hinweis")
        self.hinzufuegen(self.info, 8)

        zustand.daten_geaendert.connect(self.als_veraltet_markieren)
        zustand.filter_geaendert.connect(self.als_veraltet_markieren)

    def aktualisieren(self) -> None:
        pos = self.tabelle.verticalScrollBar().value()
        zeilen = service.transaktionen(self.zustand.filter, self.suche.text())
        self.modell.setzen(zeilen)
        self.tabelle.verticalScrollBar().setValue(pos)
        self.info.setText(f"{len(zeilen)} Transaktionen angezeigt." if zeilen else
                          "Keine Transaktionen gefunden.")

    def _nach_aenderung(self, text: str, mit: int) -> None:
        if mit:
            text += (f". {mit} weitere Buchung{'en' if mit != 1 else ''} desselben "
                     "Empfängers automatisch mit angepasst.")
        else:
            text += "."
        self.zustand.melden(text)
        # Alle Seiten (auch diese – wegen der mitgeänderten Zeilen) neu laden.
        # Bewusst verzögert: Wir stecken hier noch mitten im Schließen der
        # Auswahlliste bzw. im Klick auf das Häkchen. Das Modell jetzt
        # zurückzusetzen, würde der Tabelle den Editor unter den Füßen wegziehen.
        QTimer.singleShot(0, self.zustand.daten_geaendert.emit)

    # ------------------------------------------------------------------
    def _gewaehlt(self) -> dict | None:
        zeilen = self.tabelle.selectionModel().selectedRows()
        if not zeilen:
            return None
        return self.modell.zeilen[self.proxy.mapToSource(zeilen[0]).row()]

    def _kontextmenue(self, pos) -> None:
        index = self.tabelle.indexAt(pos)
        if not index.isValid():
            return
        z = self.modell.zeilen[self.proxy.mapToSource(index).row()]
        menue = QMenu(self)
        if z["teile"]:
            menue.addAction("Aufteilung bearbeiten …", lambda: self._aufteilen(z))
            menue.addAction("Aufteilung aufheben", lambda: self._aufheben(z))
        else:
            menue.addAction("Buchung aufteilen …", lambda: self._aufteilen(z))
        menue.exec(self.tabelle.viewport().mapToGlobal(pos))

    def _aufteilen(self, z: dict | None) -> None:
        if not z:
            return
        dlg = AufteilenDialog(self, z)
        if dlg.exec():
            self.zustand.melden(dlg.meldung)
            QTimer.singleShot(0, self.zustand.daten_geaendert.emit)

    def _aufheben(self, z: dict) -> None:
        self.zustand.melden(service.aufteilung_aufheben(z["id"]))
        QTimer.singleShot(0, self.zustand.daten_geaendert.emit)
