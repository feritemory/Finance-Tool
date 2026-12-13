"""Anwendungsschicht zwischen Oberfläche und Fachlogik.

Hier werden die Rohdaten gefiltert, ausgewertet und in einfache Strukturen
(dicts/lists) übersetzt, die die Oberfläche direkt anzeigen kann. Die Schicht
kennt kein Qt – dadurch lässt sie sich ohne Fenster testen.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from . import (analytics, bankabruf, ml, paths, sampledata, storage, unterkategorien,
               vermoegen)
from .analytics import OHNE_UNTERKATEGORIE
from .categories import CATEGORIES, CATEGORY_NAMES, DIAGRAMM_REIHENFOLGE, UMBUCHUNG
from .iban import formatieren
from .importer import _decode, parse_file

FREQ = {"tag": "D", "monat": "M", "jahr": "Y"}
DATUMSFORMAT = {"D": "%d.%m.%Y", "M": "%m/%Y", "Y": "%Y"}
_REIHENFOLGE = {name: i for i, name in enumerate(DIAGRAMM_REIHENFOLGE)}


@dataclass
class Filter:
    jahr: str = "alle"              # "alle" oder "2026"
    monat: str = "alle"             # "alle" oder "2026-03"
    kategorie: str = ""             # "" = alle
    unterkategorie: str = ""        # "" = alle (nur zusammen mit kategorie)

    def anwenden(self, df: pd.DataFrame) -> pd.DataFrame:
        if df.empty:
            return df
        d = df
        if self.jahr != "alle":
            d = d[d["year"] == int(self.jahr)]
        if self.monat != "alle":
            d = d[d["month"] == self.monat]
        if self.kategorie:
            d = d[d["category"] == self.kategorie]
            if self.unterkategorie:
                wert = "" if self.unterkategorie == OHNE_UNTERKATEGORIE else self.unterkategorie
                d = d[d["subcategory"].fillna("") == wert]
        return d


def _euro(v: float) -> str:
    """1234.5 -> '1.234,50 €' (deutsches Format für Meldungen)."""
    t = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{t} €"


def _f(v) -> float:
    """NaN/None -> 0.0."""
    try:
        return 0.0 if v is None or pd.isna(v) else float(v)
    except (TypeError, ValueError):
        return 0.0


def _nach_kategorie_ordnen(namen) -> list[str]:
    """Feste Kategorie-Reihenfolge (= Farb-Slot-Reihenfolge) statt Alphabet –
    so liegen in gestapelten Balken stets die geprüften Farbnachbarn
    nebeneinander."""
    return sorted(namen, key=lambda n: _REIHENFOLGE.get(n, 999))


# ---------------------------------------------------------------------------
# Stammdaten
# ---------------------------------------------------------------------------

def meta() -> dict:
    df = storage.load_dataframe()
    return {
        "jahre": [str(j) for j in analytics.available_years(df)],
        "monate": sorted(df["month"].unique().tolist()) if not df.empty else [],
        "anzahl": int(len(df)),
        "von": df["date"].min().strftime("%d.%m.%Y") if not df.empty else "",
        "bis": df["date"].max().strftime("%d.%m.%Y") if not df.empty else "",
        "ml_verfuegbar": ml.sklearn_available(),
        "ml_trainiert": ml.model_exists(),
        "gelernte_regeln": storage.count_learned(),
        "manuelle_fixkosten": storage.count_recurring_manual(),
        "demo_anzahl": storage.count_demo(),
        "eigene_konten": storage.eigene_konten(),
        "darstellung": darstellung(),
        "datenordner": str(paths.data_dir()),
    }


# ---------------------------------------------------------------------------
# Übersicht
# ---------------------------------------------------------------------------

def unterkategorien_fuer(kategorie: str) -> list[str]:
    """Unterkategorien einer Kategorie: aus der Datei (in deren Reihenfolge),
    dann selbst angelegte alphabetisch."""
    aus_datei = unterkategorien.namen(kategorie)
    weitere = sorted(storage.subcategories_in_use().get(kategorie, set()) - set(aus_datei))
    return aus_datei + weitere


def _bezugsmonat(flt: Filter, df: pd.DataFrame, heute: date) -> pd.Period:
    """Monat für "Frei verfügbar": der gefilterte Monat, sonst der laufende –
    außer die Daten sind veraltet (letzter Umsatz > 2 Monate alt), dann der
    letzte Monat mit Daten."""
    if flt.monat != "alle":
        return pd.Period(flt.monat, "M")
    aktuell = pd.Period(heute, "M")
    if not df.empty and df["date"].max().date() < heute - pd.Timedelta(days=62):
        return df["date"].max().to_period("M")
    return aktuell


def frei_verfuegbar(flt: Filter, heute: date | None = None) -> dict:
    heute = heute or date.today()
    df = storage.load_dataframe()
    monat = _bezugsmonat(flt, df, heute)
    erg = analytics.frei_verfuegbar(df, monat, heute)
    erg["monat_text"] = f"{_MONATE[monat.month - 1]} {monat.year}"
    return erg


_MONATE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
           "September", "Oktober", "November", "Dezember"]


def uebersicht(flt: Filter, aufloesung: str = "monat") -> dict:
    alle = storage.load_dataframe()
    df = flt.anwenden(alle)
    freq = FREQ.get(aufloesung, "M")
    fmt = DATUMSFORMAT[freq]
    # Ist eine Kategorie gewählt, zeigen die Kategorie-Diagramme deren
    # Unterkategorien (Drill-down).
    ebene = "subcategory" if flt.kategorie else "category"

    ts = analytics.timeseries(df, freq)
    reihen = [] if ts.empty else [{
        "label": p.strftime(fmt), "einnahmen": _f(e), "ausgaben": _f(a),
        "sparen": _f(s), "saldo": _f(sa),
    } for p, e, a, s, sa in zip(ts["periode"], ts["einnahmen"], ts["ausgaben"],
                                ts["sparen"], ts["saldo"])]

    def kategorien(typ: str) -> list[dict]:
        k = analytics.by_category(df, typ, ebene)
        return [] if k.empty else [
            {"kategorie": r.category, "betrag": _f(r.betrag)} for r in k.itertuples()]

    reihenfolge_sub = unterkategorien_fuer(flt.kategorie) + [OHNE_UNTERKATEGORIE] \
        if flt.kategorie else []

    def verlauf(typ: str) -> dict:
        piv = analytics.category_over_time(df, freq, typ, ebene)
        if piv.empty:
            return {"perioden": [], "kategorien": [], "werte": {}}
        if flt.kategorie:
            pos = {n: i for i, n in enumerate(reihenfolge_sub)}
            spalten = sorted(piv.columns, key=lambda n: pos.get(n, len(pos) - 0.5))
        else:
            spalten = _nach_kategorie_ordnen(piv.columns)
        return {
            "perioden": [p.strftime(fmt) for p in piv.index],
            "kategorien": spalten,
            "werte": {c: [_f(v) for v in piv[c]] for c in spalten},
        }

    avg = analytics.monthly_average(df)
    return {
        "ebene": ebene,
        "unterkategorien": reihenfolge_sub,
        "frei": frei_verfuegbar(flt) if not alle.empty else None,
        "summe": {k: _f(v) for k, v in analytics.summary(df).items()},
        "schnitt": {"einnahmen": _f(avg["einnahmen"]), "ausgaben": _f(avg["ausgaben"]),
                    "sparen": _f(avg["sparen"]), "monate": int(avg["monate"])},
        "fixkosten_monat": _f(analytics.monthly_fixed_costs(df)),
        "reihen": reihen,
        "ausgaben_kategorien": kategorien("ausgabe"),
        "verlauf_ausgaben": verlauf("ausgabe"),
        "verlauf_einnahmen": verlauf("einnahme"),
    }


# ---------------------------------------------------------------------------
# Fixkosten
# ---------------------------------------------------------------------------

def fixkosten(flt: Filter) -> dict:
    rec = analytics.detect_recurring(flt.anwenden(storage.load_dataframe()))
    if rec.empty:
        return {"fixkosten": [], "sparen": [], "summe_fixkosten": 0.0,
                "summe_sparen": 0.0}

    def zeilen(teil: pd.DataFrame) -> list[dict]:
        return [{
            "empfaenger": r.merchant, "kategorie": r.category,
            "monate": int(r.monate), "rhythmus": r.rhythmus,
            "je_zahlung": _f(r.median_betrag), "monatsbetrag": _f(r.monatsbetrag),
            "manuell": bool(r.manuell),
        } for r in teil.itertuples()]

    fx, sp = rec[~rec["ist_sparen"]], rec[rec["ist_sparen"]]
    return {
        "fixkosten": zeilen(fx), "sparen": zeilen(sp),
        "summe_fixkosten": _f(fx["monatsbetrag"].sum()),
        "summe_sparen": _f(sp["monatsbetrag"].sum()),
    }


# ---------------------------------------------------------------------------
# Transaktionen
# ---------------------------------------------------------------------------

def transaktionen(flt: Filter, suche: str = "") -> list[dict]:
    """Umsätze für die Tabelle. Aufgeteilte Umsätze erscheinen einmal mit dem
    Gesamtbetrag und ihren Teilen – auch wenn der Filter nur auf einen Teil
    passt (z. B. Kategorie "Lebensmittel")."""
    alle = storage.load_dataframe()
    df = flt.anwenden(alle)
    suche = (suche or "").strip()
    if suche and not df.empty:
        maske = (df["counterparty"].str.contains(suche, case=False, na=False, regex=False)
                 | df["description"].str.contains(suche, case=False, na=False, regex=False)
                 | df["subcategory"].str.contains(suche, case=False, na=False, regex=False))
        df = df[maske]
    if df.empty:
        return []
    ids = set(df["id"])
    teile = alle[alle["aufgeteilt"] & alle["id"].isin(ids)]
    teile_je_id: dict[int, list[dict]] = {}
    for r in teile.itertuples():
        teile_je_id.setdefault(int(r.id), []).append(
            {"betrag": _f(r.amount), "kategorie": r.category,
             "unterkategorie": r.subcategory or ""})
    df = df.drop_duplicates("id").sort_values(["date", "id"], ascending=[False, False])
    zeilen = []
    for r in df.itertuples():
        t = teile_je_id.get(int(r.id), [])
        zeilen.append({
            "id": int(r.id), "datum": r.date.to_pydatetime().date(),
            "betrag": sum(x["betrag"] for x in t) if t else _f(r.amount),
            "kategorie": r.category, "unterkategorie": r.subcategory or "",
            "empfaenger": r.counterparty or "", "zweck": r.description or "",
            "fixkosten": bool(r.is_recurring), "teile": t,
        })
    return zeilen


def unterkategorie_setzen(tx_id: int, name: str) -> int:
    """Setzt die Unterkategorie; Rückgabe: mitgeänderte Buchungen."""
    return storage.set_subcategory(tx_id, name)


def aufteilung(tx_id: int) -> list[dict]:
    return storage.aufteilung(tx_id)


def aufteilen(tx_id: int, teile: list[dict]) -> str:
    storage.aufteilung_setzen(tx_id, teile)
    fixkosten_neu_bewerten()
    return f"Buchung in {len([t for t in teile if t['betrag']])} Teile aufgeteilt."


def aufteilung_aufheben(tx_id: int) -> str:
    storage.aufteilung_entfernen(tx_id)
    fixkosten_neu_bewerten()
    return "Aufteilung aufgehoben."


def kategorie_setzen(tx_id: int, kategorie: str) -> int:
    """Setzt die Kategorie, lernt den Händler; Rückgabe: mitgeänderte Buchungen."""
    if kategorie not in CATEGORY_NAMES:
        raise ValueError(f"Unbekannte Kategorie: {kategorie}")
    mit = storage.update_category(tx_id, kategorie, manual=True)
    fixkosten_neu_bewerten()
    return mit


def fixkosten_setzen(tx_id: int, ist_fix: bool) -> int:
    """Setzt das Fixkosten-Kennzeichen für den ganzen Empfänger."""
    return storage.set_recurring(tx_id, ist_fix, manual=True)


def fixkosten_neu_bewerten() -> None:
    """Schreibt das automatisch erkannte Fixkosten-Kennzeichen zurück
    (manuelle Entscheidungen bleiben unangetastet)."""
    df = storage.load_dataframe()
    if df.empty:
        return
    rec = analytics.detect_recurring(df)
    ids = {i for lst in rec["tx_ids"] for i in lst} if not rec.empty else set()
    storage.set_recurring_bulk([(int(i), i in ids) for i in df["id"]])


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------

@dataclass
class ImportErgebnis:
    neu: int = 0
    duplikate: int = 0
    gelesen: int = 0
    fehler: list[str] = field(default_factory=list)
    diagnose: list[str] = field(default_factory=list)


def importieren(dateien: list[str]) -> ImportErgebnis:
    erg = ImportErgebnis()
    # Kommen Umsätze auch per Bankabruf, über Datum + Betrag abgleichen –
    # der CSV-Text unterscheidet sich vom Text der Bankschnittstelle.
    abgleich = storage.hat_bankabruf_umsaetze()
    for pfad in dateien:
        name = os.path.basename(pfad)
        try:
            with open(pfad, "rb") as fh:
                txs = parse_file(name, fh.read())
            n, s = storage.add_transactions(txs, abgleich=abgleich)
            erg.neu += n
            erg.duplikate += s
            erg.gelesen += len(txs)
            erg.diagnose.append(f"{name}: {len(txs)} Zeilen gelesen → {n} neu, {s} Duplikate")
            with open(pfad, "rb") as fh:
                anker = vermoegen.consorsbank_kontostand(_decode(fh.read()))
            if anker:
                hinweis = vermoegen.girokonto_anker_speichern(*anker)
                erg.diagnose.append(hinweis or f"{name}: Kontostand {_euro(anker[2])} am "
                                    f"{anker[1]:%d.%m.%Y} für die Vermögensübersicht übernommen")
        except Exception as exc:  # noqa: BLE001 – jede Datei einzeln melden
            erg.fehler.append(f"{name}: {exc}")
            erg.diagnose.append(f"{name}: FEHLER – {exc}")
    try:
        if abgleich:
            n = storage.doppelte_bereinigen()
            if n:
                erg.diagnose.append(f"{n} doppelte Umsätze aus dem Bankabruf entfernt "
                                    "(gleicher Umsatz wie in der Datei)")
        storage.recategorize_all()
        fixkosten_neu_bewerten()
    except Exception as exc:  # noqa: BLE001
        erg.diagnose.append(f"Nachbereitung übersprungen: {exc}")
    return erg


# ---------------------------------------------------------------------------
# Aktionen aus den Einstellungen
# ---------------------------------------------------------------------------

def modell_trainieren(schwelle: float) -> str:
    m = storage.train_model()                       # wirft RuntimeError bei zu wenig Daten
    n = storage.recategorize_all(ml_threshold=schwelle)
    fixkosten_neu_bewerten()
    acc = m.get("accuracy")
    zusatz = f", Trefferquote ≈ {acc * 100:.0f} %" if acc else ""
    return (f"Modell trainiert auf {m['n_samples']} Buchungen in "
            f"{m['n_classes']} Kategorien{zusatz}. {n} Umsätze neu kategorisiert.")


def modell_loeschen() -> str:
    ml.delete_model()
    storage.recategorize_all()
    fixkosten_neu_bewerten()
    return "Modell gelöscht. Es gelten wieder nur Regeln und gelernte Händler."


def neu_kategorisieren() -> str:
    n = storage.recategorize_all()
    fixkosten_neu_bewerten()
    return f"{n} Umsätze neu kategorisiert."


def gelernte_loeschen() -> str:
    storage.clear_learned()
    storage.recategorize_all()
    fixkosten_neu_bewerten()
    return "Gelernte Händler-Regeln gelöscht."


def eigene_konten() -> list[dict]:
    """Hinterlegte eigene Konten mit Anzahl der zugehörigen Umbuchungen."""
    df = storage.load_dataframe()
    ergebnis = []
    for iban in storage.eigene_konten():
        n = 0
        if not df.empty:
            n = int((df["iban"].fillna("").str.replace(" ", "").str.upper() == iban).sum())
        ergebnis.append({"iban": iban, "anzeige": formatieren(iban), "buchungen": n})
    return ergebnis


def eigenes_konto_hinzufuegen(iban: str) -> str:
    n = storage.eigenes_konto_hinzufuegen(iban)
    fixkosten_neu_bewerten()
    return (f"Konto {formatieren(iban)} hinterlegt – {n} Buchungen zählen jetzt als "
            f"„{UMBUCHUNG}“ und nicht mehr als Einnahme oder Ausgabe.")


def eigenes_konto_entfernen(iban: str) -> str:
    n = storage.eigenes_konto_entfernen(iban)
    fixkosten_neu_bewerten()
    return f"Konto {formatieren(iban)} entfernt – {n} Buchungen wurden neu eingeordnet."


def fixkosten_zuruecksetzen() -> str:
    n = storage.clear_recurring_manual()
    fixkosten_neu_bewerten()
    return f"{n} manuelle Fixkosten-Entscheidungen verworfen."


def demo_laden() -> str:
    neu, vorhanden = storage.add_transactions(sampledata.generate(up_to=date.today()))
    fixkosten_neu_bewerten()
    return f"{neu} Demo-Umsätze geladen ({vorhanden} waren schon vorhanden)."


def demo_entfernen() -> str:
    n = storage.clear_demo()
    fixkosten_neu_bewerten()
    return f"{n} Demo-Umsätze entfernt. Deine echten Umsätze bleiben erhalten."


def alles_loeschen() -> str:
    storage.clear_all()
    return "Alle Umsätze gelöscht."


def datenbank_uebernehmen(pfad: str) -> str:
    info = storage.adopt_database(pfad)
    storage.recategorize_all()
    fixkosten_neu_bewerten()
    text = (f"{info['umsaetze']} Umsätze und {info['regeln']} gelernte Regeln "
            "übernommen.")
    if info["sicherung"]:
        text += " Die bisherige Datenbank wurde als finance.db.bak gesichert."
    return text


def exportieren(ziel: str) -> int:
    df = storage.load_dataframe()
    if df.empty:
        raise ValueError("Es sind keine Umsätze vorhanden.")
    out = df[["date", "amount", "currency", "category", "subcategory", "counterparty",
              "description", "is_recurring"]].copy()
    out["date"] = out["date"].dt.strftime("%d.%m.%Y")
    out.columns = ["Datum", "Betrag", "Währung", "Kategorie", "Unterkategorie",
                   "Empfänger", "Verwendungszweck", "Fixkosten"]
    # Semikolon + Dezimalkomma + BOM: öffnet sich in deutschem Excel korrekt.
    out.to_csv(ziel, index=False, sep=";", decimal=",", encoding="utf-8-sig")
    return len(out)


def kategorie_typ(name: str) -> str:
    for c in CATEGORIES:
        if c.name == name:
            return c.typ
    return "ausgabe"


# ---------------------------------------------------------------------------
# Darstellung
# ---------------------------------------------------------------------------

def darstellung() -> str:
    """"hell" | "dunkel" | "system"."""
    wert = storage.einstellung("darstellung", "hell")
    return wert if wert in ("hell", "dunkel", "system") else "hell"


def darstellung_setzen(modus: str) -> None:
    if modus not in ("hell", "dunkel", "system"):
        raise ValueError(modus)
    storage.einstellung_setzen("darstellung", modus)


# ---------------------------------------------------------------------------
# Vermögen
# ---------------------------------------------------------------------------

def vermoegen_uebersicht(heute: date | None = None) -> dict:
    return vermoegen.uebersicht(heute)


def konto_anlegen(name: str, art: str, iban: str = "") -> int:
    if art not in vermoegen.ARTEN:
        raise ValueError(f"Unbekannte Kontoart: {art}")
    return storage.konto_anlegen(name, art, iban)


def konto_aendern(konto_id: int, name: str, art: str, iban: str = "") -> None:
    storage.konto_aendern(konto_id, name, art, iban)


def konto_loeschen(konto_id: int) -> str:
    storage.konto_loeschen(konto_id)
    return "Konto und seine Kontostände gelöscht."


def kontostand_eintragen(konto_id: int, datum: date, saldo: float) -> str:
    storage.kontostaende_setzen(konto_id, [(datum, saldo)], "manuell")
    return f"Kontostand {_euro(saldo)} zum {datum:%d.%m.%Y} gespeichert."


def kontostand_loeschen(konto_id: int, datum: date) -> None:
    storage.kontostand_loeschen(konto_id, datum)


def kontostaende_liste(konto_id: int) -> list[dict]:
    return [{"datum": date.fromisoformat(s["datum"]), "saldo": s["saldo"],
             "quelle": s["quelle"]} for s in storage.kontostaende(konto_id)]


def kontostaende_pruefen(pfad: str, produkt: str | None = None,
                         endsaldo: float | None = None) -> vermoegen.DateiErgebnis:
    with open(pfad, "rb") as fh:
        return vermoegen.kontostaende_aus_datei(os.path.basename(pfad), fh.read(),
                                                produkt, endsaldo)


def kontostaende_uebernehmen(konto_id: int, ergebnis: vermoegen.DateiErgebnis) -> str:
    n = storage.kontostaende_setzen(konto_id, ergebnis.staende, "datei")
    if not n:
        raise ValueError("Die Datei enthielt keine verwertbaren Kontostände.")
    von, bis = ergebnis.staende[0][0], ergebnis.staende[-1][0]
    return f"{n} Kontostände übernommen ({von:%d.%m.%Y} – {bis:%d.%m.%Y})."


# ---------------------------------------------------------------------------
# Automatischer Bankabruf (Enable Banking)
# ---------------------------------------------------------------------------

def bank_status() -> dict:
    return bankabruf.status()


def bank_einrichten(app_id: str, schluessel_pfad: str, rueckadresse: str = "") -> str:
    with open(schluessel_pfad, "rb") as fh:
        pem = fh.read()
    bankabruf.einrichten(app_id, pem, rueckadresse)
    return ("Bankabruf eingerichtet. Verbinde jetzt deine Banken – die Schlüsseldatei "
            "ist verschlüsselt gespeichert und kann im Download-Ordner gelöscht werden.")


def bank_abrufen() -> str:
    erg = bankabruf.abrufen()
    if erg.umsaetze_neu or erg.bereinigt:
        fixkosten_neu_bewerten()
    return erg.meldung


def bank_abrufen_wenn_faellig() -> str:
    """Beim Programmstart: nur wenn eingerichtet und der letzte Abruf ≥ 6 h her ist."""
    if not bankabruf.faellig():
        return ""
    return "Bankabruf: " + bank_abrufen()
