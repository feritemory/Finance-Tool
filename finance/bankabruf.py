"""Automatischer Bankabruf (PSD2 über Enable Banking) – Anwendungslogik.

* Einrichtung: Anwendungs-ID + privater Schlüssel aus dem Enable-Banking-
  Kontrollzentrum. Der Schlüssel wird mit der Windows-Datenschutz-API
  verschlüsselt in der Datenbank abgelegt (siehe finance/geheim.py).
* Je Bank (z. B. Consorsbank, Revolut) eine Freigabe: Anmeldung im Browser,
  danach die Rücksprungadresse ins Programm einfügen.
* Jedes freigegebene Konto lässt sich einem Konto der Vermögensübersicht
  zuordnen. Beim Abruf wird dessen Kontostand gespeichert; beim Girokonto
  (das Konto, dessen Umsätze das Programm auswertet) kommen zusätzlich die
  neuen Umsätze in den Bestand – abgeglichen mit bereits per CSV importierten.

Banken erlauben ohne dein Zutun höchstens vier Abrufe pro Tag und Konto.
Deshalb ruft das Programm beim Start nur ab, wenn der letzte Abruf mindestens
sechs Stunden zurückliegt; „Jetzt abrufen“ geht jederzeit.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from . import geheim, storage
from .banking import enablebanking as eb
from .iban import normalisieren
from .vermoegen import ARTEN

STANDARD_RUECKADRESSE = "https://localhost/finance-tool"
LAENDER = {"DE": "Deutschland", "LT": "Litauen", "AT": "Österreich", "NL": "Niederlande",
           "FR": "Frankreich", "ES": "Spanien", "IT": "Italien", "IE": "Irland"}
ABSTAND_AUTOMATISCH = timedelta(hours=6)
ERSTER_ABRUF_TAGE = 365

BankFehler = eb.BankFehler


# ---------------------------------------------------------------------------
# Einrichtung
# ---------------------------------------------------------------------------

def ist_eingerichtet() -> bool:
    return bool(storage.einstellung("eb_app_id") and storage.einstellung("eb_schluessel"))


def einstellungen() -> dict:
    return {"app_id": storage.einstellung("eb_app_id"),
            "rueckadresse": storage.einstellung("eb_rueckadresse", STANDARD_RUECKADRESSE),
            "automatisch": storage.einstellung("eb_automatisch", "1") == "1",
            "letzter_abruf": storage.einstellung("eb_letzter_abruf")}


def einrichten(app_id: str, schluessel_pem: bytes, rueckadresse: str = "",
               pruefen: bool = True) -> None:
    """Speichert die Zugangsdaten; mit ``pruefen`` vorher eine Test-Anfrage."""
    app_id = (app_id or "").strip()
    if not app_id:
        raise BankFehler("Bitte die Anwendungs-ID (Application ID) eintragen.")
    eb.jwt_erzeugen(app_id, schluessel_pem)          # Schlüssel lesbar?
    rueckadresse = (rueckadresse or STANDARD_RUECKADRESSE).strip()
    if not rueckadresse.startswith(("https://", "http://")):
        raise BankFehler("Die Rücksprungadresse muss mit https:// beginnen.")
    if pruefen:
        eb.Client(app_id, schluessel_pem).banken("DE")
    storage.einstellung_setzen("eb_app_id", app_id)
    storage.einstellung_setzen("eb_schluessel", geheim.schuetzen(schluessel_pem))
    storage.einstellung_setzen("eb_rueckadresse", rueckadresse)


def einrichtung_entfernen() -> None:
    for s in storage.bank_sitzungen():
        storage.bank_sitzung_loeschen(s["session_id"])
    for k in ("eb_app_id", "eb_schluessel", "eb_rueckadresse", "eb_letzter_abruf"):
        storage.einstellung_setzen(k, "")


def automatisch_setzen(an: bool) -> None:
    storage.einstellung_setzen("eb_automatisch", "1" if an else "0")


def client() -> eb.Client:
    if not ist_eingerichtet():
        raise BankFehler("Der automatische Abruf ist noch nicht eingerichtet.")
    return eb.Client(storage.einstellung("eb_app_id"),
                     geheim.lesen(storage.einstellung("eb_schluessel")))


# ---------------------------------------------------------------------------
# Banken verbinden
# ---------------------------------------------------------------------------

def banken(land: str = "DE") -> list[dict]:
    return [{"name": b.get("name", ""), "land": b.get("country", land),
             "max_sekunden": b.get("maximum_consent_validity")}
            for b in client().banken(land) if b.get("name")]


def anmeldung_starten(bank: str, land: str, max_sekunden: int | None = None) -> str:
    """Startet die Freigabe; Rückgabe: Adresse der Bank-Anmeldung für den Browser."""
    sekunden = min(int(max_sekunden or 90 * 86400), 180 * 86400)
    antwort = client().anmeldung_starten(bank, land, einstellungen()["rueckadresse"], sekunden)
    storage.einstellung_setzen("eb_offen", json.dumps({"bank": bank, "land": land}))
    return antwort["url"]


def _art_raten(name: str) -> str:
    n = (name or "").lower()
    if any(w in n for w in ("tagesgeld", "savings", "spar", "vault", "tresor")):
        return "Tagesgeld"
    if any(w in n for w in ("depot", "wertpapier", "brokerage")):
        return "Depot"
    return "Girokonto"


def _vorschlag(iban: str) -> int | None:
    """Passendes Vermögens-Konto zu einer IBAN (gleiche IBAN oder die
    Kontonummer des Girokontos aus dem CSV-Export steckt in der IBAN)."""
    iban = normalisieren(iban)
    if not iban:
        return None
    for k in storage.konten():
        if k["iban"] and normalisieren(k["iban"]) == iban:
            return k["id"]
    for k in storage.konten():
        nr = (k["kontonummer"] or "").lstrip("0")
        if k["aus_umsaetzen"] and len(nr) >= 5 and iban.endswith(nr):
            return k["id"]
    return None


def verbinden(adresse: str) -> dict:
    """Schließt die Freigabe ab (Adresse oder Code aus dem Browser)."""
    code = eb.code_aus_adresse(adresse)
    sitzung = client().sitzung_anlegen(code)
    offen = json.loads(storage.einstellung("eb_offen") or "{}")
    bank_info = sitzung.get("aspsp") or {}
    bank = bank_info.get("name") or offen.get("bank", "Bank")
    land = bank_info.get("country") or offen.get("land", "DE")
    vergeben = {b["konto_id"] for b in storage.bank_konten() if b["konto_id"]}
    konten = []
    for a in sitzung.get("accounts", []):
        uid = a.get("uid") if isinstance(a, dict) else a
        if not uid:
            continue
        iban = ((a.get("account_id") or {}).get("iban") or "") if isinstance(a, dict) else ""
        vorschlag = _vorschlag(iban)
        konten.append({
            "uid": uid, "iban": iban,
            "name": (a.get("name") or a.get("product") or a.get("details") or "Konto")
            if isinstance(a, dict) else "Konto",
            "waehrung": (a.get("currency") or "") if isinstance(a, dict) else "",
            "konto_id": vorschlag if vorschlag not in vergeben else None,
        })
    if not konten:
        raise BankFehler("Die Bank hat keine Konten freigegeben.")
    gueltig = (sitzung.get("access") or {}).get("valid_until", "")
    storage.bank_sitzung_speichern(sitzung["session_id"], bank, land, gueltig, konten)
    storage.einstellung_setzen("eb_offen", "")
    return {"bank": bank, "konten": konten}


def zuordnen(uid: str, ziel) -> None:
    """Ordnet ein Bankkonto zu: Vermögens-Konto-ID, None (nicht verwenden)
    oder "neu" (neues Vermögens-Konto aus Bank- und Kontoname)."""
    if ziel == "neu":
        bk = next(b for b in storage.bank_konten() if b["uid"] == uid)
        art = _art_raten(bk["name"])
        giro_da = any(k["aus_umsaetzen"] for k in storage.konten())
        name = f"{bk['bank']} {bk['name']}".strip() if bk["name"] else bk["bank"]
        ziel = storage.konto_anlegen(name, art if art in ARTEN else "Sonstiges", bk["iban"],
                                     aus_umsaetzen=(art == "Girokonto" and not giro_da))
    storage.bank_konto_zuordnen(uid, ziel)


def trennen(session_id: str) -> None:
    try:
        client().sitzung_beenden(session_id)
    except BankFehler:
        pass                       # z. B. schon abgelaufen – lokal trotzdem entfernen
    storage.bank_sitzung_loeschen(session_id)


# ---------------------------------------------------------------------------
# Abruf
# ---------------------------------------------------------------------------

@dataclass
class AbrufErgebnis:
    salden: int = 0
    umsaetze_neu: int = 0
    bereinigt: int = 0
    fehler: list[str] = field(default_factory=list)

    @property
    def meldung(self) -> str:
        teile = []
        if self.salden:
            teile.append(f"{self.salden} Kontost{'and' if self.salden == 1 else 'ände'} "
                         "aktualisiert")
        if self.umsaetze_neu:
            teile.append(f"{self.umsaetze_neu} neue Umsätze")
        if self.bereinigt:
            teile.append(f"{self.bereinigt} doppelte Umsätze entfernt")
        text = ", ".join(teile) or "Keine neuen Daten"
        if self.fehler:
            text += ". Probleme: " + " · ".join(self.fehler)
        return text + "."


def faellig(jetzt: datetime | None = None) -> bool:
    """Soll beim Programmstart automatisch abgerufen werden?"""
    e = einstellungen()
    if not ist_eingerichtet() or not e["automatisch"]:
        return False
    if not any(b["konto_id"] for b in storage.bank_konten()):
        return False
    if not e["letzter_abruf"]:
        return True
    jetzt = jetzt or datetime.now()
    return jetzt - datetime.fromisoformat(e["letzter_abruf"]) >= ABSTAND_AUTOMATISCH


def _umsaetze_ab() -> date:
    df = storage.load_dataframe(aufteilen=False)
    if df.empty:
        return date.today() - timedelta(days=ERSTER_ABRUF_TAGE)
    return df["date"].max().date() - timedelta(days=14)   # Überlappung für Nachzügler


def abrufen(jetzt: datetime | None = None) -> AbrufErgebnis:
    erg = AbrufErgebnis()
    c = client()
    konten = {k["id"]: k for k in storage.konten()}
    zeitpunkt = (jetzt or datetime.now()).isoformat(timespec="seconds")
    for bk in storage.bank_konten():
        ziel = konten.get(bk["konto_id"])
        if not ziel:
            continue
        name = f"{bk['bank']} {bk['name'] or ''}".strip()
        try:
            betrag, tag = c.kontostand(bk["uid"])
            storage.kontostaende_setzen(ziel["id"], [(tag, betrag)], "api")
            erg.salden += 1
            if ziel["aus_umsaetzen"]:
                txs = c.umsaetze(bk["uid"], _umsaetze_ab(), quelle=f"bank:{bk['bank']}")
                neu, _ = storage.add_transactions(txs, abgleich=True)
                erg.umsaetze_neu += neu
            storage.bank_konto_status(bk["uid"], zeitpunkt)
        except BankFehler as exc:
            storage.bank_konto_status(bk["uid"], None, str(exc))
            erg.fehler.append(f"{name}: {exc}")
    storage.einstellung_setzen("eb_letzter_abruf", zeitpunkt)
    erg.bereinigt = storage.doppelte_bereinigen()
    if erg.umsaetze_neu or erg.bereinigt:
        storage.recategorize_all()
    return erg


def status() -> dict:
    """Alles, was die Oberfläche anzeigt."""
    heute = date.today()
    sitzungen = []
    for s in storage.bank_sitzungen():
        bis = None
        try:
            bis = datetime.fromisoformat(s["gueltig_bis"].replace("Z", "+00:00")).date()
        except (AttributeError, ValueError):
            pass
        sitzungen.append({**s, "bis": bis,
                          "abgelaufen": bool(bis and bis < heute),
                          "bald": bool(bis and heute <= bis <= heute + timedelta(days=14))})
    return {"eingerichtet": ist_eingerichtet(), **einstellungen(),
            "sitzungen": sitzungen, "konten": storage.bank_konten()}
