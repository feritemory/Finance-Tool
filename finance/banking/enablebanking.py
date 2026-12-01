"""Kontoabruf per PSD2 über Enable Banking (https://enablebanking.com).

Enable Banking ist ein in der EU regulierter Kontoinformationsdienst. Für die
private Nutzung mit den eigenen Konten ist der Zugang kostenlos
("restricted mode"). Ablauf:

1. Einmalig im Enable-Banking-Kontrollzentrum eine Anwendung anlegen; dabei
   entsteht ein privater Schlüssel (.pem) und eine Anwendungs-ID.
2. Je Bank: Anmeldung im Browser starten (``anmeldung_starten``), bei der
   Bank einloggen und freigeben. Die Bank leitet auf die Rücksprungadresse um;
   deren ``code`` ergibt eine Sitzung mit den freigegebenen Konten.
3. Mit der Sitzung lassen sich Kontostände und Umsätze abrufen, bis die
   Freigabe abläuft (je nach Bank 90–180 Tage).

Jede Anfrage wird mit einem kurzlebigen, mit dem privaten Schlüssel
signierten Token (JWT, RS256) authentifiziert – der Schlüssel selbst verlässt
den Rechner nie.
"""

from __future__ import annotations

import base64
import json
import time
import uuid
from datetime import date, datetime, timedelta, timezone

from ..importer import Transaction, parse_date

API = "https://api.enablebanking.com"

# Bevorzugte Saldo-Arten (ISO 20022): verfügbarer bzw. gebuchter Stand.
SALDO_REIHENFOLGE = ["ITAV", "CLAV", "ITBD", "CLBD", "XPCD", "OPAV", "OPBD", "PRCD",
                     "INFO", "OTHR"]


class BankFehler(RuntimeError):
    """Fehler beim Bankabruf – mit verständlicher Meldung."""


def _b64(daten: bytes) -> str:
    return base64.urlsafe_b64encode(daten).rstrip(b"=").decode()


def jwt_erzeugen(app_id: str, schluessel_pem: bytes, jetzt: int | None = None) -> str:
    """Signiertes Token für die Enable-Banking-API (RS256, 1 Stunde gültig)."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    try:
        schluessel = serialization.load_pem_private_key(schluessel_pem, password=None)
    except (ValueError, TypeError) as exc:
        raise BankFehler("Die Schlüsseldatei ist kein gültiger privater Schlüssel "
                         "(.pem ohne Passwort).") from exc
    jetzt = int(jetzt if jetzt is not None else time.time())
    kopf = {"typ": "JWT", "alg": "RS256", "kid": app_id}
    inhalt = {"iss": "enablebanking.com", "aud": "api.enablebanking.com",
              "iat": jetzt, "exp": jetzt + 3600}
    teile = _b64(json.dumps(kopf, separators=(",", ":")).encode()) + "." + \
        _b64(json.dumps(inhalt, separators=(",", ":")).encode())
    signatur = schluessel.sign(teile.encode(), padding.PKCS1v15(), hashes.SHA256())
    return teile + "." + _b64(signatur)


class Client:
    def __init__(self, app_id: str, schluessel_pem: bytes, http=None):
        if not app_id or not schluessel_pem:
            raise BankFehler("Der Bankabruf ist noch nicht eingerichtet.")
        self.app_id = app_id
        self.schluessel = schluessel_pem
        if http is None:
            import requests
            http = requests.Session()
        self.http = http

    # ------------------------------------------------------------------
    def _anfrage(self, methode: str, pfad: str, **kw) -> dict:
        kopf = {"Authorization": "Bearer " + jwt_erzeugen(self.app_id, self.schluessel),
                "Accept": "application/json"}
        try:
            antwort = self.http.request(methode, API + pfad, headers=kopf, timeout=60, **kw)
        except Exception as exc:  # noqa: BLE001 – Netzwerkfehler verständlich melden
            raise BankFehler(f"Keine Verbindung zu Enable Banking ({exc.__class__.__name__}). "
                             "Besteht eine Internetverbindung?") from exc
        if antwort.status_code >= 400:
            try:
                daten = antwort.json()
                text = daten.get("message") or daten.get("detail") or daten.get("error") or ""
                code = daten.get("error") or ""
            except ValueError:
                text, code = antwort.text[:200], ""
            if antwort.status_code == 401:
                raise BankFehler("Enable Banking lehnt die Anmeldung ab – stimmen "
                                 "Anwendungs-ID und Schlüsseldatei überein?")
            if "EXPIRED" in str(code).upper() or "expired" in str(text).lower() or \
                    antwort.status_code == 410:
                raise BankFehler("Die Freigabe der Bank ist abgelaufen – bitte die Bank "
                                 "unter Vermögen → Automatischer Abruf neu verbinden.")
            raise BankFehler(f"Enable Banking meldet Fehler {antwort.status_code}: {text}")
        return antwort.json() if antwort.content else {}

    # ------------------------------------------------------------------
    def banken(self, land: str = "DE") -> list[dict]:
        daten = self._anfrage("GET", "/aspsps", params={"country": land,
                                                         "psu_type": "personal"})
        return sorted(daten.get("aspsps", []), key=lambda b: b.get("name", "").lower())

    def anmeldung_starten(self, bank: str, land: str, rueckadresse: str,
                          gueltig_sekunden: int | None = None) -> dict:
        """Startet die Freigabe bei der Bank. Rückgabe: {"url", "authorization_id"}."""
        sekunden = gueltig_sekunden or 90 * 24 * 3600
        bis = datetime.now(timezone.utc) + timedelta(seconds=sekunden)
        return self._anfrage("POST", "/auth", json={
            "access": {"valid_until": bis.isoformat()},
            "aspsp": {"name": bank, "country": land},
            "state": str(uuid.uuid4()),
            "redirect_url": rueckadresse,
            "psu_type": "personal",
        })

    def sitzung_anlegen(self, code: str) -> dict:
        return self._anfrage("POST", "/sessions", json={"code": code})

    def sitzung(self, sitzung_id: str) -> dict:
        return self._anfrage("GET", f"/sessions/{sitzung_id}")

    def sitzung_beenden(self, sitzung_id: str) -> None:
        self._anfrage("DELETE", f"/sessions/{sitzung_id}")

    # ------------------------------------------------------------------
    def kontostand(self, konto_uid: str) -> tuple[float, date]:
        daten = self._anfrage("GET", f"/accounts/{konto_uid}/balances")
        salden = daten.get("balances", [])
        if not salden:
            raise BankFehler("Die Bank hat keinen Kontostand geliefert.")
        rang = {art: i for i, art in enumerate(SALDO_REIHENFOLGE)}
        bester = min(salden, key=lambda s: rang.get(s.get("balance_type"), 99))
        betrag = float(bester["balance_amount"]["amount"])
        tag = parse_date((bester.get("reference_date") or "")[:10]) or date.today()
        return betrag, tag

    def umsaetze(self, konto_uid: str, ab: date, quelle: str = "bank") -> list[Transaction]:
        """Gebuchte Umsätze ab ``ab`` als importer.Transaction (vorgemerkte nicht)."""
        ergebnis: list[Transaction] = []
        params = {"date_from": ab.isoformat()}
        for _ in range(100):                         # Seiten (continuation_key)
            daten = self._anfrage("GET", f"/accounts/{konto_uid}/transactions", params=params)
            for t in daten.get("transactions", []):
                tx = umsatz_umwandeln(t, quelle)
                if tx:
                    ergebnis.append(tx)
            weiter = daten.get("continuation_key")
            if not weiter:
                break
            params = {"date_from": ab.isoformat(), "continuation_key": weiter}
        return ergebnis


def umsatz_umwandeln(t: dict, quelle: str = "bank") -> Transaction | None:
    """Ein Umsatz aus der Enable-Banking-Antwort → importer.Transaction."""
    if (t.get("status") or "BOOK").upper() != "BOOK":
        return None
    try:
        betrag = abs(float(t["transaction_amount"]["amount"]))
    except (KeyError, TypeError, ValueError):
        return None
    ausgang = (t.get("credit_debit_indicator") or "").upper() == "DBIT"
    if ausgang:
        betrag = -betrag
    tag = parse_date((t.get("booking_date") or t.get("value_date")
                      or t.get("transaction_date") or "")[:10])
    if tag is None:
        return None
    gegen = (t.get("creditor") if ausgang else t.get("debtor")) or {}
    gegen_konto = (t.get("creditor_account") if ausgang else t.get("debtor_account")) or {}
    gegen_bank = (t.get("creditor_agent") if ausgang else t.get("debtor_agent")) or {}
    zweck = t.get("remittance_information") or []
    if isinstance(zweck, str):
        zweck = [zweck]
    code = t.get("bank_transaction_code") or {}
    return Transaction(
        date=tag,
        value_date=parse_date((t.get("value_date") or "")[:10]),
        amount=round(betrag, 2),
        currency=(t["transaction_amount"].get("currency") or "EUR").upper(),
        counterparty=(gegen.get("name") or "").strip(),
        iban=(gegen_konto.get("iban") or "").replace(" ", ""),
        description=" ".join(z.strip() for z in zweck if z).strip(),
        booking_text=(code.get("description") or t.get("note") or "").strip(),
        source=quelle,
        bic=(gegen_bank.get("bic_fi") or "").strip(),
    )


def code_aus_adresse(text: str) -> str:
    """Holt den ``code`` aus der Rücksprungadresse (oder nimmt den Code direkt)."""
    from urllib.parse import parse_qs, urlparse

    text = (text or "").strip()
    if not text:
        raise BankFehler("Bitte die Adresse aus dem Browser einfügen.")
    if "://" not in text and "=" not in text:
        return text
    teile = parse_qs(urlparse(text).query)
    if "error" in teile:
        raise BankFehler("Die Bank hat die Freigabe abgelehnt oder abgebrochen: "
                         + teile.get("error_description", teile["error"])[0])
    if "code" not in teile:
        raise BankFehler("In der eingefügten Adresse steht kein Freigabe-Code. Bitte die "
                         "komplette Adresse aus der Adresszeile des Browsers kopieren.")
    return teile["code"][0]
