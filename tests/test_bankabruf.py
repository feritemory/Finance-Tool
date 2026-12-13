"""Tests für den automatischen Bankabruf (Enable Banking) – gegen einen
nachgebildeten Server, ohne Netzwerk."""

import base64
import json
from datetime import date, datetime, timedelta

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from consors_beispiel import TAGESGELD_IBAN
from finance import bankabruf, geheim, service, storage
from finance.banking import enablebanking as eb


@pytest.fixture(scope="module")
def schluessel():
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                          serialization.NoEncryption())
    return k, pem


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _pruefe_token(token: str, oeffentlich) -> dict:
    kopf, inhalt, sig = token.split(".")
    oeffentlich.verify(_b64d(sig), f"{kopf}.{inhalt}".encode(), padding.PKCS1v15(),
                       hashes.SHA256())
    return {"kopf": json.loads(_b64d(kopf)), "inhalt": json.loads(_b64d(inhalt))}


class Antwort:
    def __init__(self, status: int, daten: dict):
        self.status_code, self._daten = status, daten
        self.content = json.dumps(daten).encode()
        self.text = self.content.decode()

    def json(self):
        return self._daten


def _tx(datum, betrag, art, name, zweck, status="BOOK", iban=""):
    gegen = "creditor" if art == "DBIT" else "debtor"
    return {"booking_date": datum, "value_date": datum, "status": status,
            "credit_debit_indicator": art,
            "transaction_amount": {"currency": "EUR", "amount": f"{abs(betrag):.2f}"},
            gegen: {"name": name}, f"{gegen}_account": {"iban": iban},
            "remittance_information": [zweck]}


class Bankserver:
    """Bildet die Enable-Banking-API für Consorsbank (Giro + Tagesgeld) nach."""

    def __init__(self, oeffentlich):
        self.oeffentlich = oeffentlich
        self.abgelaufen = False
        self.aufrufe: list[str] = []

    def request(self, methode, url, headers=None, timeout=None, params=None, json=None):
        token = headers["Authorization"].removeprefix("Bearer ")
        _pruefe_token(token, self.oeffentlich)          # Signatur muss stimmen
        pfad = url.removeprefix(eb.API)
        self.aufrufe.append(f"{methode} {pfad}")
        if self.abgelaufen and pfad.startswith("/accounts"):
            return Antwort(422, {"error": "EXPIRED_SESSION", "message": "Session expired"})
        if pfad == "/aspsps":
            return Antwort(200, {"aspsps": [
                {"name": "Consorsbank", "country": "DE", "maximum_consent_validity": 15552000},
                {"name": "Revolut", "country": "DE"}]})
        if pfad == "/auth":
            assert json["aspsp"] == {"name": "Consorsbank", "country": "DE"}
            return Antwort(200, {"url": "https://bank.example/login", "authorization_id": "a"})
        if pfad == "/sessions" and methode == "POST":
            assert json == {"code": "abc"}
            return Antwort(200, {
                "session_id": "s1", "aspsp": {"name": "Consorsbank", "country": "DE"},
                "access": {"valid_until": "2027-05-30T00:00:00+00:00"},
                "accounts": [
                    {"uid": "u-giro", "account_id": {"iban": "DE00760300800000000001"},
                     "name": "Girokonto", "currency": "EUR"},
                    {"uid": "u-tg", "account_id": {"iban": TAGESGELD_IBAN},
                     "name": "Tagesgeld", "currency": "EUR"}]})
        if pfad == "/sessions/s1" and methode == "DELETE":
            return Antwort(200, {})
        if pfad == "/accounts/u-giro/balances":
            return Antwort(200, {"balances": [
                {"balance_type": "CLBD", "reference_date": "2026-07-08",
                 "balance_amount": {"currency": "EUR", "amount": "1200.00"}},
                {"balance_type": "ITAV", "reference_date": "2026-07-08",
                 "balance_amount": {"currency": "EUR", "amount": "1286.38"}}]})
        if pfad == "/accounts/u-tg/balances":
            return Antwort(200, {"balances": [
                {"balance_type": "CLBD", "reference_date": "2026-07-08",
                 "balance_amount": {"currency": "EUR", "amount": "5000.00"}}]})
        if pfad == "/accounts/u-giro/transactions":
            if "continuation_key" not in params:
                return Antwort(200, {"continuation_key": "seite2", "transactions": [
                    # derselbe Umsatz wie im CSV (Miete), aber anderer Text
                    _tx("2026-06-30", -637.45, "DBIT", "E. Mustermann", "MIETE JUNI"),
                    _tx("2026-07-03", -12.30, "DBIT", "REWE Markt GmbH", "Kartenzahlung"),
                ]})
            return Antwort(200, {"transactions": [
                _tx("2026-07-06", -4.20, "DBIT", "19grams", "vorgemerkt", status="PDNG"),
                _tx("2026-07-07", 25.00, "CRDT", "Max Beispiel", "Pizza zurück"),
            ]})
        return Antwort(404, {"message": f"unbekannt: {methode} {pfad}"})


@pytest.fixture
def server(schluessel, monkeypatch):
    srv = Bankserver(schluessel[0].public_key())

    class TestClient(eb.Client):
        def __init__(self, app_id, pem, http=None):
            super().__init__(app_id, pem, http=srv)

    monkeypatch.setattr(eb, "Client", TestClient)
    return srv


# ---------------------------------------------------------------------------

def test_token_ist_korrekt_signiert(schluessel):
    k, pem = schluessel
    t = _pruefe_token(eb.jwt_erzeugen("app-123", pem, jetzt=1_800_000_000), k.public_key())
    assert t["kopf"] == {"typ": "JWT", "alg": "RS256", "kid": "app-123"}
    assert t["inhalt"]["aud"] == "api.enablebanking.com"
    assert t["inhalt"]["exp"] - t["inhalt"]["iat"] == 3600
    with pytest.raises(eb.BankFehler):
        eb.jwt_erzeugen("app-123", b"kein schluessel")


def test_umsatz_umwandeln():
    aus = eb.umsatz_umwandeln(_tx("2026-07-03", -12.3, "DBIT", "REWE", "Einkauf",
                                  iban="DE89 3704 0044 0532 0130 00"))
    assert (aus.amount, aus.counterparty, aus.description, aus.iban) == \
        (-12.3, "REWE", "Einkauf", "DE89370400440532013000")
    ein = eb.umsatz_umwandeln(_tx("2026-07-07", 25, "CRDT", "Max", "zurück"))
    assert ein.amount == 25.0 and ein.counterparty == "Max"
    assert eb.umsatz_umwandeln(_tx("2026-07-06", -4.2, "DBIT", "X", "Y", status="PDNG")) is None


def test_code_aus_adresse():
    assert eb.code_aus_adresse("https://localhost/finance-tool?state=1&code=abc") == "abc"
    assert eb.code_aus_adresse("abc") == "abc"
    with pytest.raises(eb.BankFehler, match="abgelehnt"):
        eb.code_aus_adresse("https://localhost/finance-tool?error=access_denied")
    with pytest.raises(eb.BankFehler):
        eb.code_aus_adresse("https://localhost/finance-tool?state=1")


def test_schluessel_wird_geschuetzt_gespeichert(schluessel):
    _k, pem = schluessel
    bankabruf.einrichten("app-1", pem, pruefen=False)
    gespeichert = storage.einstellung("eb_schluessel")
    assert b"PRIVATE KEY" not in gespeichert.encode()
    assert geheim.lesen(gespeichert) == pem
    assert bankabruf.ist_eingerichtet()
    with pytest.raises(eb.BankFehler):
        bankabruf.einrichten("", pem, pruefen=False)


def test_ganzer_ablauf(server, schluessel, consors_csv):
    _k, pem = schluessel
    service.importieren([consors_csv])                     # Girokonto aus CSV-Import
    tg = service.konto_anlegen("Tagesgeld", "Tagesgeld", TAGESGELD_IBAN)
    vorher = storage.count()

    bankabruf.einrichten("app-1", pem)                     # mit Test-Anfrage
    assert [b["name"] for b in bankabruf.banken("DE")] == ["Consorsbank", "Revolut"]
    assert bankabruf.anmeldung_starten("Consorsbank", "DE", 15552000) == \
        "https://bank.example/login"
    erg = bankabruf.verbinden("https://localhost/finance-tool?code=abc&state=x")
    zuordnung = {k["uid"]: k["konto_id"] for k in erg["konten"]}
    assert zuordnung == {"u-giro": None, "u-tg": tg}       # Tagesgeld über die IBAN

    giro = next(k for k in storage.konten() if k["aus_umsaetzen"])
    bankabruf.zuordnen("u-giro", giro["id"])
    assert bankabruf.faellig()

    text = service.bank_abrufen()
    assert "2 Kontostände" in text and "2 neue Umsätze" in text
    df = storage.load_dataframe()
    assert storage.count() == vorher + 2                   # Miete NICHT doppelt
    assert len(df[(df["date"] == "2026-06-30") & (df["amount"] == -637.45)]) == 1
    rewe = df[df["counterparty"] == "REWE Markt GmbH"].iloc[0]
    assert rewe["category"] == "Lebensmittel" and rewe["source"] == "bank:Consorsbank"
    assert "19grams" not in set(df["counterparty"])        # vorgemerkt: nicht übernommen

    v = service.vermoegen_uebersicht(heute=date(2026, 7, 8))
    stand = {k["name"]: k["saldo"] for k in v["konten"]}
    assert stand == {"Girokonto": pytest.approx(1286.38), "Tagesgeld": 5000.0}  # ITAV vor CLBD

    # Zweiter Abruf: nichts doppelt; CSV-Reimport gleicht ebenfalls ab
    assert "Keine neuen Daten" not in service.bank_abrufen()
    assert storage.count() == vorher + 2
    assert service.importieren([consors_csv]).neu == 0
    assert not bankabruf.faellig()
    assert bankabruf.faellig(datetime.now() + timedelta(hours=7))

    bankabruf.trennen("s1")
    assert storage.bank_konten() == [] and "DELETE /sessions/s1" in server.aufrufe


def test_abgelaufene_freigabe_wird_gemeldet(server, schluessel, consors_csv):
    service.importieren([consors_csv])
    bankabruf.einrichten("app-1", schluessel[1], pruefen=False)
    bankabruf.verbinden("abc")
    bankabruf.zuordnen("u-tg", "neu")                      # neues Vermögens-Konto
    neu = next(k for k in storage.konten() if k["name"] == "Consorsbank Tagesgeld")
    assert neu["art"] == "Tagesgeld" and not neu["aus_umsaetzen"]
    server.abgelaufen = True
    text = service.bank_abrufen()
    assert "abgelaufen" in text
    assert "abgelaufen" in storage.bank_konten()[1]["fehler"] or \
        "abgelaufen" in storage.bank_konten()[0]["fehler"]


def test_gleiche_umsaetze_am_selben_tag_bleiben_erhalten():
    from finance.importer import Transaction

    def t(text):
        return Transaction(date(2026, 3, 3), None, -2.5, "EUR", "Bäcker", "", text, "", "x")
    storage.add_transactions([t("CSV 1")])
    neu, uebersprungen = storage.add_transactions([t("API a"), t("API b")], abgleich=True)
    assert (neu, uebersprungen) == (1, 1)                  # zweiter Kaffee ist echt


# --- Abgleich Bankabruf ↔ CSV (Fixkosten-Problem aus dem echten Betrieb) -----

def _api_kopie(consors_csv, tage=1):
    """Dieselben Umsätze, wie die Bankschnittstelle sie liefert: anderes
    Buchungsdatum, andere Schreibweise, keine BIC."""
    from finance.importer import parse_file
    kopie = []
    for t in parse_file("u.csv", open(consors_csv, "rb").read()):
        t.date += timedelta(days=tage)
        t.source, t.bic = "bank:Consorsbank", ""
        t.counterparty, t.description = t.counterparty.upper(), "SEPA " + t.description[:20]
        kopie.append(t)
    return kopie


def test_verschobenes_buchungsdatum_ergibt_keine_doppelung(consors_csv):
    from finance import analytics
    service.importieren([consors_csv])
    vorher = analytics.monthly_fixed_costs(storage.load_dataframe())
    neu, _ = storage.add_transactions(_api_kopie(consors_csv), abgleich=True)
    assert neu == 0
    assert analytics.monthly_fixed_costs(storage.load_dataframe()) == pytest.approx(vorher)


def test_vorhandene_doppelungen_werden_beim_update_bereinigt(consors_csv):
    import sqlite3

    from finance import analytics, paths
    service.importieren([consors_csv])
    anzahl = storage.count()
    vorher = analytics.monthly_fixed_costs(storage.load_dataframe())
    storage.add_transactions(_api_kopie(consors_csv))          # alter Stand: ohne Abgleich
    assert storage.count() == 2 * anzahl
    assert analytics.monthly_fixed_costs(storage.load_dataframe()) < vorher / 2
    with sqlite3.connect(str(paths.db_path())) as conn:
        conn.execute("PRAGMA user_version = 4")
    storage._gepruefte_dbs.clear()                             # = Update + Neustart
    df = storage.load_dataframe()
    assert storage.count() == anzahl
    assert set(df["source"]) == {"Umsatzuebersicht_000000000.csv"}   # Datei-Umsätze bleiben
    assert analytics.monthly_fixed_costs(df) == pytest.approx(vorher)


def test_echte_gleiche_betraege_ausserhalb_der_csv_bleiben(consors_csv):
    from finance.importer import Transaction
    service.importieren([consors_csv])                         # CSV endet am 30.06.
    abhebung = Transaction(date(2026, 7, 2), None, -50.0, "EUR", "TRANSACT", "",
                           "Bargeld", "", "bank:Consorsbank")
    neu, _ = storage.add_transactions([abhebung], abgleich=True)
    assert neu == 1                                            # keine Verwechslung
    assert storage.doppelte_bereinigen() == 0


def test_spar_ueberweisung_ohne_bic_wird_erkannt():
    from finance.importer import Transaction
    from finance.merchants import bic_aus_iban
    assert bic_aus_iban("DE00 1001 2345 0000 0000 03").startswith("TRBKDEBB")
    assert bic_aus_iban("LT00 3250 0000 0000 0001").startswith("REVOLT21")
    t = Transaction(date(2026, 7, 1), None, -800.0, "EUR", "MAX BEISPIEL",
                    "DE00100123450000000003", "Dauerauftrag", "", "bank:Consorsbank")
    storage.add_transactions([t])
    assert storage.load_dataframe().iloc[0]["category"] == "Überweisung an Sparkonten"
