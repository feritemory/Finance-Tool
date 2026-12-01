"""Vermögensübersicht: Konten, Kontostände und deren Verlauf.

Kontostände kommen aus drei Quellen:

* **Girokonto** – automatisch: Beim Import eines Consorsbank-Exports wird der
  Kontostand aus dem Dateikopf gelesen. Mit den importierten Umsätzen lässt
  sich daraus der Stand an jedem Tag zurückrechnen.
* **Datei je Konto** (Seite Vermögen → „Aus Datei …“):
  Consorsbank-CSV (z. B. Tagesgeld), Revolut-Kontoauszug (CSV mit Saldo-Spalte),
  beliebige CSV mit Datum + Kontostand, oder CSV mit Datum + Betrag (z. B. der
  Transaktionsexport von Trade Republic) zusammen mit dem aktuellen Stand.
* **Manuell** – Datum und Betrag eintragen (z. B. Depotwert).
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

import pandas as pd

from . import storage
from .importer import _decode, parse_amount, parse_csv, parse_date

ARTEN = ["Girokonto", "Tagesgeld", "Depot", "Sparkonto", "Sonstiges"]


def _euro(v: float) -> str:
    t = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{t} €"


# ---------------------------------------------------------------------------
# Datei-Import
# ---------------------------------------------------------------------------

@dataclass
class DateiErgebnis:
    format: str = ""                       # consorsbank | revolut | saldo | betraege
    staende: list[tuple[date, float]] = field(default_factory=list)
    produkte: list[str] = field(default_factory=list)   # Revolut: mehrere Produkte
    braucht_endsaldo: bool = False         # nur Beträge, kein Kontostand in der Datei
    letztes_datum: date | None = None
    kontonummer: str = ""
    hinweis: str = ""


_DATUM = ["completed date", "abschlussdatum", "datum abgeschlossen", "buchungstag",
          "buchungsdatum", "buchung", "datum", "date", "started date", "startdatum",
          "valuta", "wertstellung"]
_SALDO = ["balance", "saldo", "kontostand", "balance (eur)", "saldo (eur)",
          "cash balance", "kontostand (eur)", "guthaben"]
_BETRAG = ["amount", "betrag", "betrag (eur)", "umsatz", "wert", "value"]
_STATUS = ["state", "status"]
_PRODUKT = ["product", "produkt"]
_ERLEDIGT = {"", "completed", "abgeschlossen", "ausgeführt", "ausgefuehrt", "gebucht"}


def _datum(text: str) -> date | None:
    s = (text or "").strip().strip('"')
    if not s:
        return None
    d = parse_date(s)
    if d:
        return d
    kopf = re.split(r"[ T]", s, maxsplit=1)[0]
    return parse_date(kopf)


def _spalte(kopf: list[str], aliase: list[str]) -> int | None:
    norm = [k.strip().strip('"').lower() for k in kopf]
    for alias in aliase:
        if alias in norm:
            return norm.index(alias)
    return None


def _trenner(zeile: str) -> str:
    return max((";", ",", "\t"), key=zeile.count)


def consorsbank_kontostand(text: str) -> tuple[str, date, float] | None:
    """Liest (Kontonummer, Datum, Saldo) aus dem Vorspann eines
    Consorsbank-Exports – oder None, wenn die Datei keinen enthält."""
    zeilen = [z.strip() for z in text.splitlines()]
    kontonummer, saldo = "", None
    for i, z in enumerate(zeilen[:-1]):
        kopf = [k.strip().lower() for k in z.split(";")]
        werte = [w.strip() for w in zeilen[i + 1].split(";")]
        if kopf[:1] == ["konto"] and not kontonummer and werte and werte[0]:
            kontonummer = werte[0]
        if kopf[:1] == ["saldo"] and "datum" in kopf and len(werte) >= len(kopf):
            try:
                betrag = parse_amount(werte[0])
            except ValueError:
                continue
            d = _datum(werte[kopf.index("datum")])
            if d:
                saldo = (d, betrag)
                break
    if saldo is None:
        return None
    return kontonummer, saldo[0], saldo[1]


def _rueckrechnen(bewegungen: list[tuple[date, float]], stichtag: date,
                  endsaldo: float) -> list[tuple[date, float]]:
    """Tagesendstände aus Buchungen und einem bekannten Stand am Stichtag."""
    df = pd.DataFrame(bewegungen, columns=["datum", "betrag"])
    df = df[df["datum"] <= stichtag]
    staende = {stichtag: endsaldo}
    if not df.empty:
        tage = df.groupby("datum")["betrag"].sum().sort_index(ascending=False)
        saldo = endsaldo
        # Stand am Ende von Tag d = Endsaldo − alles, was NACH d gebucht wurde.
        nach = 0.0
        for d, summe in tage.items():
            staende.setdefault(d, round(saldo - nach, 2))
            nach += summe
        # Stand vor der ersten Buchung (Tag davor) – zeigt den Anfangsbestand.
        erster = min(tage.index)
        staende.setdefault(erster - timedelta(days=1), round(saldo - nach, 2))
    return sorted(staende.items())


def kontostaende_aus_datei(name: str, data: bytes, produkt: str | None = None,
                           endsaldo: float | None = None) -> DateiErgebnis:
    """Erkennt das Dateiformat und liefert Tagesendstände des Kontos."""
    text = _decode(data)

    # 1) Consorsbank: Kontostand im Vorspann + Umsätze darunter
    anker = consorsbank_kontostand(text)
    if anker:
        nr, stichtag, saldo = anker
        txs = parse_csv(data, name)
        staende = _rueckrechnen([(t.date, t.amount) for t in txs], stichtag, saldo)
        return DateiErgebnis("consorsbank", staende, kontonummer=nr,
                             letztes_datum=stichtag,
                             hinweis=f"Consorsbank-Export: Stand {_euro(saldo)} am "
                                     f"{stichtag:%d.%m.%Y}, {len(txs)} Umsätze.")

    zeilen = list(csv.reader(io.StringIO(text),
                             delimiter=_trenner(text.splitlines()[0] if text else ";")))
    for i, kopf in enumerate(zeilen[:30]):
        i_datum = _spalte(kopf, _DATUM)
        i_saldo = _spalte(kopf, _SALDO)
        i_betrag = _spalte(kopf, _BETRAG)
        if i_datum is None or (i_saldo is None and i_betrag is None):
            continue
        i_status, i_produkt = _spalte(kopf, _STATUS), _spalte(kopf, _PRODUKT)
        daten = zeilen[i + 1:]
        if i_produkt is not None:
            produkte = sorted({z[i_produkt].strip() for z in daten
                               if len(z) > i_produkt and z[i_produkt].strip()})
            if produkt is None and len(produkte) > 1:
                return DateiErgebnis("revolut", produkte=produkte,
                                     hinweis="Die Datei enthält mehrere Produkte.")
        else:
            produkte = []

        def gueltig(z: list[str]) -> bool:
            if len(z) <= max(i_datum, i_saldo or 0, i_betrag or 0):
                return False
            if i_status is not None and z[i_status].strip().lower() not in _ERLEDIGT:
                return False
            if produkt and i_produkt is not None and z[i_produkt].strip() != produkt:
                return False
            return True

        if i_saldo is not None:
            je_tag: dict[date, float] = {}
            folge = []
            for n, z in enumerate(daten):
                if not gueltig(z) or not z[i_saldo].strip():
                    continue
                d = _datum(z[i_datum])
                if d is None:
                    continue
                try:
                    folge.append((z[i_datum].strip(), n, d, parse_amount(z[i_saldo])))
                except ValueError:
                    continue
            folge.sort()                       # Zeitstempel, dann Dateireihenfolge
            for _ts, _n, d, saldo in folge:
                je_tag[d] = saldo              # letzter Stand des Tages zählt
            if not je_tag:
                break
            fmt = "revolut" if i_produkt is not None else "saldo"
            return DateiErgebnis(fmt, sorted(je_tag.items()), produkte=produkte,
                                 letztes_datum=max(je_tag),
                                 hinweis=f"{len(je_tag)} Tagesstände gelesen.")

        bewegungen = []
        for z in daten:
            if not gueltig(z):
                continue
            d = _datum(z[i_datum])
            try:
                b = parse_amount(z[i_betrag])
            except ValueError:
                continue
            if d:
                bewegungen.append((d, b))
        if not bewegungen:
            break
        letztes = max(d for d, _b in bewegungen)
        if endsaldo is None:
            return DateiErgebnis("betraege", braucht_endsaldo=True, letztes_datum=letztes,
                                 hinweis="Die Datei enthält nur Beträge, keinen Kontostand.")
        return DateiErgebnis("betraege", _rueckrechnen(bewegungen, letztes, endsaldo),
                             letztes_datum=letztes,
                             hinweis=f"{len(bewegungen)} Buchungen zurückgerechnet.")

    raise ValueError("In der Datei wurden weder Kontostände noch Beträge mit Datum "
                     "gefunden. Unterstützt: Consorsbank-Export, Revolut-Kontoauszug "
                     "(CSV), CSV mit Datum und Kontostand oder Datum und Betrag.")


# ---------------------------------------------------------------------------
# Girokonto aus den importierten Umsätzen
# ---------------------------------------------------------------------------

def girokonto_anker_speichern(kontonummer: str, stichtag: date, saldo: float) -> str:
    """Merkt sich den Kontostand aus einem Umsatz-Import (Consorsbank).

    Legt beim ersten Mal das Konto „Girokonto“ an. Stammt die Datei von einem
    anderen Konto als bisher, wird nichts gespeichert und ein Hinweis
    zurückgegeben.
    """
    giro = next((k for k in storage.konten() if k["aus_umsaetzen"]), None)
    if giro is None:
        kid = storage.konto_anlegen("Girokonto", "Girokonto", aus_umsaetzen=True,
                                    kontonummer=kontonummer)
    else:
        kid = giro["id"]
        if giro["kontonummer"] and kontonummer and giro["kontonummer"] != kontonummer:
            return (f"Hinweis: Diese Datei stammt von Konto {kontonummer}, nicht vom "
                    f"Girokonto {giro['kontonummer']}. Kontostände anderer Konten "
                    "(z. B. Tagesgeld) bitte unter Vermögen → „Aus Datei …“ einlesen.")
        if not giro["kontonummer"] and kontonummer:
            storage.konto_setzen_feld(kid, "kontonummer", kontonummer)
    storage.kontostaende_setzen(kid, [(stichtag, saldo)], quelle="import")
    return ""


def _giro_staende(anker: list[dict], umsaetze: pd.DataFrame) -> list[tuple[date, float]]:
    """Tagesendstände des Girokontos aus dem jüngsten Anker und den Umsätzen."""
    if not anker:
        return []
    letzter = max(anker, key=lambda a: a["datum"])
    stichtag = date.fromisoformat(letzter["datum"])
    saldo = float(letzter["saldo"])
    if umsaetze.empty:
        return [(stichtag, saldo)]
    tage = umsaetze.groupby(umsaetze["date"].dt.date)["amount"].sum()
    vorher = [(d, b) for d, b in tage.items() if d <= stichtag]
    staende = dict(_rueckrechnen(vorher, stichtag, saldo))
    laufend = saldo
    for d, b in sorted((d, b) for d, b in tage.items() if d > stichtag):
        laufend += b
        staende[d] = round(laufend, 2)
    return sorted(staende.items())


# ---------------------------------------------------------------------------
# Auswertung
# ---------------------------------------------------------------------------

def _staende_je_konto() -> dict[int, list[tuple[date, float]]]:
    alle = storage.kontostaende()
    ergebnis: dict[int, list[tuple[date, float]]] = {}
    umsaetze = None
    for k in storage.konten():
        eigene = [s for s in alle if s["konto_id"] == k["id"]]
        if k["aus_umsaetzen"]:
            if umsaetze is None:
                umsaetze = storage.load_dataframe(aufteilen=False)
            anker = [s for s in eigene if s["quelle"] in ("import", "manuell", "datei")]
            ergebnis[k["id"]] = _giro_staende(anker, umsaetze)
        else:
            ergebnis[k["id"]] = [(date.fromisoformat(s["datum"]), float(s["saldo"]))
                                 for s in eigene]
    return ergebnis


def _stand_am(staende: list[tuple[date, float]], tag: date) -> float | None:
    wert = None
    for d, s in staende:
        if d <= tag:
            wert = s
        else:
            break
    return wert


def uebersicht(heute: date | None = None) -> dict:
    """Konten mit aktuellem Stand, Kennzahlen und Monatsverlauf."""
    heute = heute or date.today()
    konten = storage.konten()
    staende = _staende_je_konto()

    zeilen = []
    for k in konten:
        st = staende.get(k["id"], [])
        letzter = st[-1] if st else None
        zeilen.append({**k, "saldo": letzter[1] if letzter else None,
                       "stand_vom": letzter[0] if letzter else None,
                       "anzahl": len(st)})

    alle_daten = [d for st in staende.values() for d, _s in st]
    if not alle_daten:
        return {"konten": zeilen, "gesamt": 0.0, "seit_monatsbeginn": None,
                "seit_jahresbeginn": None,
                "perioden": [], "werte": {}, "gesamt_verlauf": []}

    erster = min(alle_daten)
    letzter_tag = max(max(alle_daten), heute)
    monate = pd.period_range(erster, letzter_tag, freq="M")
    perioden, werte = [], {k["name"]: [] for k in konten}
    gesamt_verlauf = []
    for m in monate:
        ende = min(m.end_time.date(), letzter_tag)
        perioden.append(m.strftime("%m/%Y"))
        summe = 0.0
        for k in konten:
            v = _stand_am(staende.get(k["id"], []), ende)
            werte[k["name"]].append(v or 0.0)
            summe += v or 0.0
        gesamt_verlauf.append(summe)

    def veraenderung_seit(tag: date) -> float | None:
        """Veränderung nur über Konten, die an beiden Zeitpunkten einen Stand
        haben – ein neu erfasstes Konto zählt nicht als Vermögenszuwachs."""
        diffs = []
        for k, z in zip(konten, zeilen):
            alt = _stand_am(staende.get(k["id"], []), tag)
            if alt is not None and z["saldo"] is not None:
                diffs.append(z["saldo"] - alt)
        return sum(diffs) if diffs else None

    gesamt = sum(z["saldo"] for z in zeilen if z["saldo"] is not None)
    monatsanfang = heute.replace(day=1)
    return {
        "konten": zeilen,
        "gesamt": gesamt,
        "seit_monatsbeginn": veraenderung_seit(monatsanfang - timedelta(days=1)),
        "seit_jahresbeginn": veraenderung_seit(date(heute.year - 1, 12, 31)),
        "perioden": perioden,
        "werte": werte,
        "gesamt_verlauf": gesamt_verlauf,
    }
