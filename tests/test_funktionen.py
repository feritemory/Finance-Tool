"""Tests für Version 2.2: Frei verfügbar, Unterkategorien, Aufteilen,
Vermögensübersicht, Dunkelmodus."""

from datetime import date

import pandas as pd
import pytest

import consors_beispiel
from finance import analytics, service, storage, vermoegen


def _laden(consors_csv):
    erg = service.importieren([consors_csv])
    assert not erg.fehler, erg.fehler
    return storage.load_dataframe()


def _id(df, teil):
    return int(df[df["counterparty"].str.contains(teil, regex=False)].iloc[0]["id"])


# --- Unterkategorien ---------------------------------------------------------

def test_unterkategorien_automatisch(consors_csv):
    df = _laden(consors_csv)
    def sub(teil):
        return set(df[df["counterparty"].str.contains(teil, regex=False)
                      | df["description"].str.contains(teil, regex=False)]["subcategory"])
    assert sub("Lidl") == {"Supermarkt"}
    assert sub("Urban Sp orts") == {"Urban Sports Club"}          # zerrissenes Wort
    assert sub("S-Bahn") == {"Nahverkehr"}
    assert sub("Miete Musterstr") == {"Miete & Nebenkosten"}
    assert sub("TRANSACT") == {""}                                   # Bargeld: keine


def test_unterkategorie_lernen_und_neu_anlegen(consors_csv):
    df = _laden(consors_csv)
    gr = _id(df, "Golden Rice")
    service.kategorie_setzen(gr, "Auswärts Essen und Trinken")
    mit = service.unterkategorie_setzen(gr, "Asiatisch")             # neu angelegt
    assert mit == len(df[df["counterparty"].str.contains("Golden Rice")]) - 1
    assert "Asiatisch" in service.unterkategorien_fuer("Auswärts Essen und Trinken")
    # gilt auch für künftige Importe
    storage.clear_all()
    service.importieren([consors_csv])
    df = storage.load_dataframe()
    assert set(df[df["counterparty"].str.contains("Golden Rice")]["subcategory"]) == \
        {"Asiatisch"}
    # Kategorie ändern → Unterkategorie passt nicht mehr und wird neu bestimmt
    service.kategorie_setzen(_id(df, "Golden Rice"), "Freizeit")
    df = storage.load_dataframe()
    assert set(df[df["counterparty"].str.contains("Golden Rice")]["subcategory"]) == {""}


def test_drilldown_in_unterkategorien(consors_csv):
    _laden(consors_csv)
    u = service.uebersicht(service.Filter(kategorie="Wohnkosten inkl. Internet und Handykosten"))
    assert u["ebene"] == "subcategory"
    namen = {k["kategorie"] for k in u["ausgaben_kategorien"]}
    assert namen == {"Miete & Nebenkosten", "Energie"}
    nur_energie = service.Filter(kategorie="Wohnkosten inkl. Internet und Handykosten",
                                 unterkategorie="Energie")
    assert all("Abschlag" in z["zweck"].title() or "ABSCHLAG" in z["zweck"]
               for z in service.transaktionen(nur_energie))
    ohne = service.Filter(kategorie="Bargeld", unterkategorie="Ohne Unterkategorie")
    assert len(service.transaktionen(ohne)) > 0


# --- Aufteilen ---------------------------------------------------------------

def test_buchung_aufteilen(consors_csv):
    df = _laden(consors_csv)
    tx = df[df["counterparty"].str.contains("Lidl")].iloc[0]
    tid, betrag = int(tx["id"]), float(tx["amount"])
    vorher = analytics.summary(df)
    kat_vorher = analytics.by_category(df).set_index("category")["betrag"]

    with pytest.raises(ValueError):                                  # Summe falsch
        service.aufteilen(tid, [{"betrag": betrag, "kategorie": "Lebensmittel"},
                                {"betrag": -1.0, "kategorie": "Shoppen"}])
    with pytest.raises(ValueError):                                  # Vorzeichen falsch
        service.aufteilen(tid, [{"betrag": betrag - 1, "kategorie": "Lebensmittel"},
                                {"betrag": 1.0, "kategorie": "Shoppen"}])

    service.aufteilen(tid, [
        {"betrag": round(betrag + 2, 2), "kategorie": "Lebensmittel",
         "unterkategorie": "Supermarkt"},
        {"betrag": -2.0, "kategorie": "Shoppen", "unterkategorie": "Kosmetik"}])
    df = storage.load_dataframe()
    assert analytics.summary(df)["ausgaben"] == pytest.approx(vorher["ausgaben"])
    kat = analytics.by_category(df).set_index("category")["betrag"]
    assert kat["Lebensmittel"] == pytest.approx(kat_vorher["Lebensmittel"] - 2.0)
    assert kat["Shoppen"] == pytest.approx(kat_vorher.get("Shoppen", 0.0) + 2.0)

    # Tabelle: eine Zeile mit Gesamtbetrag und Teilen – auch beim Filtern nach
    # der Kategorie nur EINES Teils.
    zeilen = [z for z in service.transaktionen(service.Filter()) if z["id"] == tid]
    assert len(zeilen) == 1 and len(zeilen[0]["teile"]) == 2
    assert zeilen[0]["betrag"] == pytest.approx(betrag)
    shoppen = service.transaktionen(service.Filter(kategorie="Shoppen"))
    assert [z["id"] for z in shoppen] == [tid]

    service.aufteilung_aufheben(tid)
    df = storage.load_dataframe()
    assert analytics.by_category(df).set_index("category")["betrag"]["Lebensmittel"] == \
        pytest.approx(kat_vorher["Lebensmittel"])


# --- Frei verfügbar ------------------------------------------------------------

def test_frei_verfuegbar_laufender_monat(consors_csv):
    _laden(consors_csv)
    # Daten enden am 30.06. – am 2. Juli ist noch nichts gebucht.
    f = service.frei_verfuegbar(service.Filter(), heute=date(2026, 7, 2))
    assert f["laufend"] and f["monat_text"] == "Juli 2026"
    assert f["einnahmen_geschaetzt"] and f["einnahmen"] > 3000   # Gehalt erwartet
    offen = {o["name"]: o["betrag"] for o in f["offen"]}
    assert offen["Erika Mustermann"] == pytest.approx(637.45)      # Miete
    assert offen["Trade Republic"] == 800.0 and offen["Revolut"] == 400.0
    assert f["frei"] == pytest.approx(
        f["einnahmen"] - f["ausgaben"] - f["sparen"] - f["fix_offen"] - f["spar_offen"])
    assert f["tage_rest"] == 30 and f["pro_tag"] == pytest.approx(f["frei"] / 30)


def test_frei_verfuegbar_vergangener_monat(consors_csv):
    df = _laden(consors_csv)
    f = service.frei_verfuegbar(service.Filter(monat="2026-06"), heute=date(2026, 7, 2))
    assert not f["laufend"] and not f["offen"] and not f["einnahmen_geschaetzt"]
    juni = analytics.summary(df[df["month"] == "2026-06"])
    assert f["frei"] == pytest.approx(juni["saldo"])


def test_quartalszahlung_nur_im_faelligkeitsmonat(consors_csv):
    df = _laden(consors_csv)
    service.fixkosten_setzen(int(df[df["description"].str.contains("BUKA")].iloc[0]["id"]),
                             True)                                   # Jan + Apr
    df = storage.load_dataframe()
    namen = lambda m: {o["name"] for o in analytics.frei_verfuegbar(  # noqa: E731
        df, pd.Period(m, "M"), date(2026, 7, 2))["offen"]}
    assert "Bundeskasse" in namen("2026-07")                        # Apr + 3 Monate


# --- Vermögen ------------------------------------------------------------------

def test_girokonto_aus_umsatz_import(consors_csv):
    _laden(consors_csv)
    v = service.vermoegen_uebersicht(heute=date(2026, 7, 8))
    giro = v["konten"][0]
    assert giro["name"] == "Girokonto" and giro["aus_umsaetzen"]
    assert giro["saldo"] == pytest.approx(1298.68)
    df = storage.load_dataframe(aufteilen=False)
    nach_mai = df[df["date"] > "2026-05-31"]["amount"].sum()
    mai = v["werte"]["Girokonto"][v["perioden"].index("05/2026")]
    assert mai == pytest.approx(1298.68 - nach_mai)


def test_anderes_konto_ueberschreibt_girokonto_nicht(tmp_path, consors_csv):
    _laden(consors_csv)
    text = consors_beispiel.csv_text().replace("000000000;", "111111111;").replace(
        "1.298,68;EUR", "9.999,00;EUR")
    fremd = tmp_path / "tagesgeld.csv"
    fremd.write_text(text, encoding="utf-8-sig")
    erg = service.importieren([str(fremd)])
    assert any("nicht vom Girokonto" in d for d in erg.diagnose)
    assert service.vermoegen_uebersicht()["konten"][0]["saldo"] == pytest.approx(1298.68)


def test_kontostaende_aus_dateien(tmp_path):
    # Revolut-Kontoauszug (CSV) mit zwei Produkten und laufendem Saldo
    rev = tmp_path / "revolut.csv"
    rev.write_text(
        "Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,Balance\n"
        "TOPUP,Current,2026-01-02 10:00:00,2026-01-02 10:00:05,Top-Up,400.00,0.00,EUR,COMPLETED,400.00\n"
        "TRANSFER,Savings,2026-01-03 09:00:00,2026-01-03 09:00:01,To Savings,300.00,0.00,EUR,COMPLETED,300.00\n"
        "CARD_PAYMENT,Current,2026-01-05 12:00:00,2026-01-05 12:00:01,Cafe,-4.50,0.00,EUR,COMPLETED,395.50\n"
        "CARD_PAYMENT,Current,2026-01-05 18:00:00,2026-01-05 18:00:01,Kino,-12.00,0.00,EUR,COMPLETED,383.50\n"
        "CARD_PAYMENT,Current,2026-01-06 18:00:00,,Pending,-9.00,0.00,EUR,PENDING,\n",
        encoding="utf-8")
    erg = service.kontostaende_pruefen(str(rev))
    assert erg.produkte == ["Current", "Savings"] and not erg.staende
    erg = service.kontostaende_pruefen(str(rev), produkt="Current")
    assert erg.staende == [(date(2026, 1, 2), 400.0), (date(2026, 1, 5), 383.5)]

    # Nur Beträge (z. B. Transaktionsexport) → aktueller Stand wird erfragt
    tr = tmp_path / "transaktionen.csv"
    tr.write_text("Datum;Typ;Betrag\n01.02.2026;Einzahlung;1.000,00\n"
                  "15.02.2026;Kauf;-250,00\n28.02.2026;Zinsen;3,10\n", encoding="utf-8")
    erg = service.kontostaende_pruefen(str(tr))
    assert erg.braucht_endsaldo and erg.letztes_datum == date(2026, 2, 28)
    erg = service.kontostaende_pruefen(str(tr), endsaldo=5753.10)
    assert dict(erg.staende)[date(2026, 2, 15)] == pytest.approx(5750.0)
    assert dict(erg.staende)[date(2026, 1, 31)] == pytest.approx(5000.0)  # Anfangsbestand

    # Consorsbank-Export eines Tagesgeldkontos
    tg = tmp_path / "tagesgeld.csv"
    consors_beispiel.schreibe(tg)
    erg = service.kontostaende_pruefen(str(tg))
    assert erg.format == "consorsbank" and erg.staende[-1] == (date(2026, 7, 8), 1298.68)

    kid = service.konto_anlegen("Revolut", "Sparkonto")
    service.kontostaende_uebernehmen(kid, service.kontostaende_pruefen(str(rev), "Current"))
    v = vermoegen.uebersicht(heute=date(2026, 3, 1))
    assert v["konten"][0]["saldo"] == pytest.approx(383.5)


def test_vermoegen_veraenderung_nur_vergleichbare_konten():
    a = service.konto_anlegen("Tagesgeld", "Tagesgeld")
    b = service.konto_anlegen("Depot", "Depot")
    service.kontostand_eintragen(a, date(2025, 12, 1), 1000)
    service.kontostand_eintragen(a, date(2026, 3, 1), 1500)
    service.kontostand_eintragen(b, date(2026, 2, 1), 7000)      # erst 2026 erfasst
    v = service.vermoegen_uebersicht(heute=date(2026, 3, 10))
    assert v["gesamt"] == pytest.approx(8500)
    assert v["seit_jahresbeginn"] == pytest.approx(500)          # nur Tagesgeld
    with pytest.raises(ValueError):
        service.konto_anlegen("", "Depot")


# --- Darstellung ---------------------------------------------------------------

def test_darstellung_wird_gespeichert():
    assert service.darstellung() == "hell"
    service.darstellung_setzen("dunkel")
    assert service.darstellung() == "dunkel"
    with pytest.raises(ValueError):
        service.darstellung_setzen("bunt")


def test_dunkle_diagrammfarben_umschaltbar():
    from finance.categories import COLOR_MAP, SERIES_COLORS, farben_setzen
    hell = dict(COLOR_MAP)
    farben_setzen(True)
    try:
        assert COLOR_MAP["Lebensmittel"] == "#338ced" and SERIES_COLORS["sparen"] == "#338ced"
        assert COLOR_MAP["Bargeld"] != COLOR_MAP["Sonstiges"]
    finally:
        farben_setzen(False)
    assert COLOR_MAP == hell


def test_update_von_2_1_behaelt_verlauf(consors_csv):
    import os
    import sqlite3

    from finance import paths
    df = _laden(consors_csv)
    service.eigenes_konto_hinzufuegen(consors_beispiel.TAGESGELD_IBAN)
    anzahl = len(df)
    # Zustand wie unter 2.1: keine Unterkategorien, Schema-Stand 2
    with sqlite3.connect(str(paths.db_path())) as conn:
        conn.execute("UPDATE transactions SET subcategory=''")
        conn.execute("DROP TABLE konten")
        conn.execute("DROP TABLE kontostaende")
        conn.execute("PRAGMA user_version = 2")
    storage._gepruefte_dbs.clear()                    # = Programmneustart

    df = storage.load_dataframe()
    assert len(df) == anzahl
    assert os.path.exists(storage.sicherungspfad())  # Sicherung vor dem Update
    assert set(df[df["counterparty"].str.contains("Lidl")]["subcategory"]) == {"Supermarkt"}
    assert storage.eigene_konten() == [consors_beispiel.TAGESGELD_IBAN]
    assert storage.konten() == []                    # Tabellen neu angelegt
    with sqlite3.connect(str(paths.db_path())) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == storage.DB_VERSION
