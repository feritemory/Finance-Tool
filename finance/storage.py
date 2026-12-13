"""SQLite-Persistenz für Umsätze."""

from __future__ import annotations

import os
import shutil
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from datetime import date, timedelta

import pandas as pd

from . import ml, paths, unterkategorien
from .categories import BARGELD, CATEGORIES, UMBUCHUNG, UNCATEGORIZED
from .categorize import categorize, regeln_ergaenzen, stichwort_ergaenzen
from .iban import ist_gueltig, normalisieren
from .importer import Transaction
from .merchants import bic_aus_iban, merchant_key


def db_path() -> str:
    """Pfad der Datenbank (im Benutzerdatenordner, siehe finance/paths.py)."""
    return str(paths.db_path())

SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_hash    TEXT UNIQUE,
    date          TEXT NOT NULL,
    value_date    TEXT,
    amount        REAL NOT NULL,
    currency      TEXT DEFAULT 'EUR',
    counterparty  TEXT,
    iban          TEXT,
    bic           TEXT,
    description   TEXT,
    booking_text  TEXT,
    category      TEXT,
    category_manual INTEGER DEFAULT 0,   -- 1 = vom Nutzer manuell gesetzt
    is_recurring  INTEGER DEFAULT 0,     -- Fixkosten-Flag (auto erkannt / manuell)
    recurring_manual INTEGER DEFAULT 0,
    source        TEXT,
    imported_at   TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_tx_date ON transactions(date);
CREATE INDEX IF NOT EXISTS idx_tx_category ON transactions(category);

-- Gelernte Zuordnungen aus Nutzer-Korrekturen (Händler-Schlüssel -> Kategorie).
CREATE TABLE IF NOT EXISTS merchant_rules (
    merchant_key TEXT PRIMARY KEY,
    category     TEXT NOT NULL,
    updated_at   TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Eigene Konten (z. B. Tagesgeld): Überweisungen von/an diese IBANs sind
-- Umbuchungen und zählen weder als Einnahme noch als Ausgabe.
CREATE TABLE IF NOT EXISTS eigene_konten (
    iban         TEXT PRIMARY KEY,           -- normalisiert, ohne Leerzeichen
    hinzugefuegt TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Gelernte Unterkategorien je Händler und Hauptkategorie.
CREATE TABLE IF NOT EXISTS merchant_sub (
    merchant_key TEXT NOT NULL,
    category     TEXT NOT NULL,
    subcategory  TEXT NOT NULL,
    PRIMARY KEY (merchant_key, category)
);

-- Aufgeteilte Buchungen: die Teile ersetzen in allen Auswertungen den
-- ursprünglichen Umsatz (z. B. 80 € Lebensmittel + 20 € Drogerie).
CREATE TABLE IF NOT EXISTS aufteilungen (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    tx_id       INTEGER NOT NULL,
    position    INTEGER NOT NULL,
    betrag      REAL NOT NULL,
    category    TEXT NOT NULL,
    subcategory TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_auft_tx ON aufteilungen(tx_id);

-- Vermögensübersicht: Konten und ihre Kontostände.
CREATE TABLE IF NOT EXISTS konten (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    art           TEXT NOT NULL,
    iban          TEXT DEFAULT '',
    aus_umsaetzen INTEGER DEFAULT 0,   -- 1 = Verlauf aus den importierten Umsätzen
    kontonummer   TEXT DEFAULT '',
    position      INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS kontostaende (
    konto_id INTEGER NOT NULL,
    datum    TEXT NOT NULL,
    saldo    REAL NOT NULL,
    quelle   TEXT DEFAULT 'manuell',
    PRIMARY KEY (konto_id, datum)
);

-- Automatischer Bankabruf (PSD2 über Enable Banking): Freigaben je Bank und
-- die dabei freigegebenen Konten samt Zuordnung zu einem Vermögens-Konto.
CREATE TABLE IF NOT EXISTS bank_sitzungen (
    session_id  TEXT PRIMARY KEY,
    bank        TEXT NOT NULL,
    land        TEXT NOT NULL,
    gueltig_bis TEXT,
    erstellt    TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS bank_konten (
    uid        TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    bank       TEXT,
    name       TEXT,
    iban       TEXT,
    waehrung   TEXT,
    konto_id   INTEGER,                 -- Vermögens-Konto (NULL = nicht verwenden)
    zuletzt    TEXT,                    -- letzter erfolgreicher Abruf
    fehler     TEXT DEFAULT ''
);

-- Programmeinstellungen (z. B. Darstellung hell/dunkel).
CREATE TABLE IF NOT EXISTS einstellungen (
    schluessel TEXT PRIMARY KEY,
    wert       TEXT
);
"""

# Stand des Datenbank-Schemas (PRAGMA user_version). Jede Erhöhung bringt
# eine einmalige Migration in ``_migrieren`` mit – so bleiben beim Update auf
# eine neue Programmversion alle Umsätze, Korrekturen und Einstellungen
# erhalten und werden nur behutsam ergänzt.
#   1 = Version 2.0 (implizit 0 bei älteren Datenbanken)
#   2 = Version 2.1: Kategorie "Bargeld", eigene Konten / Umbuchungen
#   3 = Version 2.2: Unterkategorien, Aufteilungen, Vermögen, Einstellungen
#   4 = Version 2.3: automatischer Bankabruf (Enable Banking)
#   5 = Version 2.3.1: Doppelungen Bankabruf/CSV bereinigen, BIC aus IBAN
DB_VERSION = 5

# Datenbanken, die in diesem Programmlauf schon geprüft/migriert wurden.
_gepruefte_dbs: set[str] = set()


@contextmanager
def _connect():
    conn = sqlite3.connect(db_path())
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    pfad = db_path()
    if pfad in _gepruefte_dbs and os.path.exists(pfad):
        return
    _vor_migration_sichern(pfad)
    with _connect() as conn:
        conn.executescript(SCHEMA)
        # Leichte Migration: fehlende Spalten in bestehenden DBs ergänzen.
        existing = {row[1] for row in conn.execute("PRAGMA table_info(transactions)")}
        for col, ddl in (("bic", "bic TEXT"),
                         ("subcategory", "subcategory TEXT DEFAULT ''"),
                         ("subcategory_manual", "subcategory_manual INTEGER DEFAULT 0")):
            if col not in existing:
                conn.execute(f"ALTER TABLE transactions ADD COLUMN {ddl}")
        # Umbenannte Kategorien aus älteren Versionen nachziehen.
        for alt, neu in _UMBENANNT.items():
            conn.execute("UPDATE transactions SET category=? WHERE category=?", (neu, alt))
            conn.execute("UPDATE merchant_rules SET category=? WHERE category=?", (neu, alt))
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version < DB_VERSION:
            _migrieren(conn, version)
            conn.execute(f"PRAGMA user_version = {DB_VERSION}")
    _gepruefte_dbs.add(pfad)


def sicherungspfad(pfad: str | None = None) -> str:
    """Sicherung, die vor einer Schema-Migration angelegt wird."""
    return (pfad or db_path()) + f".vor-update-{DB_VERSION}.bak"


def _vor_migration_sichern(pfad: str) -> None:
    """Kopiert eine bestehende Datenbank, bevor ein Update sie migriert.

    Geht beim Update etwas schief, lässt sich der alte Stand über
    Einstellungen → Datenbank übernehmen wiederherstellen.
    """
    if not os.path.exists(pfad):
        return
    try:
        with closing(sqlite3.connect(pfad)) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            hat_umsaetze = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE name='transactions'"
            ).fetchone()[0] and conn.execute(
                "SELECT COUNT(*) FROM transactions").fetchone()[0]
            if version >= DB_VERSION or not hat_umsaetze:
                return
            ziel = sicherungspfad(pfad)
            if os.path.exists(ziel):
                return
            with closing(sqlite3.connect(ziel)) as dst:
                conn.backup(dst)
    except sqlite3.DatabaseError:
        pass                       # unlesbare Datei: init_db meldet den Fehler


def _migrieren(conn: sqlite3.Connection, von: int) -> None:
    """Einmalige Datenanpassungen beim Update auf eine neue Version."""
    if von < 2:
        _migration_bargeld(conn)
    if von < 3:
        _unterkategorien_neu(conn)
    if von < 5:
        _bic_nachtragen(conn)
        _doppelte_bereinigen(conn)
        stichwort_ergaenzen("Überweisung an Sparkonten", "revolt21")


def _bic_nachtragen(conn: sqlite3.Connection) -> int:
    """Fehlende BIC aus der IBAN ableiten (Trade Republic, Revolut)."""
    n = 0
    for r in conn.execute("SELECT id, iban FROM transactions "
                          "WHERE COALESCE(bic, '') IN ('', 'n/a')").fetchall():
        bic = bic_aus_iban(r["iban"] or "")
        if bic:
            conn.execute("UPDATE transactions SET bic=? WHERE id=?", (bic, r["id"]))
            n += 1
    return n


def _gelernte_subs(conn: sqlite3.Connection) -> dict[tuple[str, str], str]:
    return {(r[0], r[1]): r[2] for r in conn.execute(
        "SELECT merchant_key, category, subcategory FROM merchant_sub")}


def _unterkategorien_neu(conn: sqlite3.Connection, ids: list[int] | None = None) -> int:
    """Bestimmt die Unterkategorie aller (bzw. der angegebenen) Umsätze neu,
    sofern sie nicht vom Benutzer gesetzt wurde. Rückgabe: Anzahl Zeilen."""
    gelernt = _gelernte_subs(conn)
    sql = ("SELECT id, counterparty, description, booking_text, iban, bic, category "
           "FROM transactions WHERE COALESCE(subcategory_manual, 0)=0")
    zeilen = conn.execute(sql).fetchall()
    if ids is not None:
        auswahl = set(ids)
        zeilen = [r for r in zeilen if r["id"] in auswahl]
    for r in zeilen:
        key = merchant_key(r["counterparty"], r["description"], r["booking_text"],
                           r["bic"] or "")
        sub = unterkategorien.bestimmen(r["category"] or "", key, gelernt,
                                        r["counterparty"] or "", r["description"] or "",
                                        r["booking_text"] or "", r["iban"] or "",
                                        r["bic"] or "")
        conn.execute("UPDATE transactions SET subcategory=? WHERE id=?", (sub, r["id"]))
    return len(zeilen)


def _migration_bargeld(conn: sqlite3.Connection) -> None:
    """Version 2.1: neue Kategorie "Bargeld" auf den Bestand anwenden.

    * Die Regeldatei des Benutzers bekommt die Bargeld-Stichwörter.
    * Bestehende Abhebungen (z. B. "TRANSACT …", "Sparkasse") werden zu
      Bargeld – aber nur, wenn der Benutzer sie nicht bewusst anders
      eingeordnet hat. Ein früher manuell gesetztes "Sonstiges" gilt nicht als
      bewusste Entscheidung (eine Kategorie Bargeld gab es da noch nicht) und
      wird – samt gelernter Händler-Regel – auf Bargeld umgestellt.
    """
    regeln_ergaenzen([BARGELD])
    gelernt = {r["merchant_key"]: r["category"] for r in conn.execute(
        "SELECT merchant_key, category FROM merchant_rules")}
    zeilen = conn.execute(
        "SELECT id, counterparty, description, booking_text, amount, iban, bic, "
        "category, category_manual FROM transactions WHERE amount < 0"
    ).fetchall()
    umgestellte_haendler: set[str] = set()
    for r in zeilen:
        if categorize(r["counterparty"], r["description"], r["booking_text"],
                      r["amount"], r["iban"] or "", r["bic"] or "") != BARGELD:
            continue
        key = merchant_key(r["counterparty"], r["description"], r["booking_text"],
                           r["bic"] or "")
        if gelernt.get(key) not in (None, UNCATEGORIZED):
            continue                        # bewusst anders eingeordnet
        if r["category_manual"] and r["category"] != UNCATEGORIZED:
            continue
        conn.execute(
            "UPDATE transactions SET category=?, "
            "is_recurring = CASE WHEN recurring_manual=1 THEN is_recurring ELSE 0 END "
            "WHERE id=?", (BARGELD, r["id"]))
        if key:
            umgestellte_haendler.add(key)
    for key in umgestellte_haendler:
        if gelernt.get(key) == UNCATEGORIZED:
            conn.execute("UPDATE merchant_rules SET category=? WHERE merchant_key=?",
                         (BARGELD, key))


# Kategorienamen, die sich zwischen Versionen geändert haben (alt -> neu).
_UMBENANNT = {"Bafög": "Bafög-Rückzahlung"}


def adopt_database(quelle: str) -> dict:
    """Übernimmt eine Datenbank aus einer älteren Version des Tools.

    Die aktuelle Datenbank wird vorher als ``finance.db.bak`` gesichert. Es
    wird geprüft, ob die Quelle wirklich eine Finance-Tool-Datenbank ist.
    Rückgabe: {"umsaetze": n, "regeln": m, "sicherung": pfad}
    """
    quelle_pfad = os.path.abspath(quelle)
    ziel = db_path()
    if os.path.abspath(ziel) == quelle_pfad:
        raise ValueError("Das ist bereits die aktuell verwendete Datenbank.")
    if not os.path.isfile(quelle_pfad):
        raise ValueError("Die gewählte Datei existiert nicht.")
    # Nur-Lese-Zugriff per URI. Path.as_uri() erzeugt unter Windows korrekt
    # "file:///C:/…" (Laufwerk, Schrägstriche, Sonderzeichen kodiert).
    nur_lesen = Path(quelle_pfad).as_uri() + "?mode=ro"

    try:
        with closing(sqlite3.connect(nur_lesen, uri=True)) as src:
            tabellen = {r[0] for r in src.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            if "transactions" not in tabellen:
                raise ValueError("Die Datei enthält keine Umsätze des Finance-Tools.")
            n = src.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
            m = (src.execute("SELECT COUNT(*) FROM merchant_rules").fetchone()[0]
                 if "merchant_rules" in tabellen else 0)
    except sqlite3.DatabaseError as exc:
        raise ValueError(f"Keine gültige Datenbank: {exc}") from exc

    sicherung = ""
    konten: list[str] = []
    if os.path.exists(ziel):
        konten = eigene_konten()            # Einstellungen nicht verlieren
        sicherung = ziel + ".bak"
        shutil.copyfile(ziel, sicherung)

    # Über die SQLite-Backup-Schnittstelle kopieren statt Datei-Kopie:
    # sicher auch dann, wenn die Quelle gerade geöffnet ist. Verbindungen
    # ausdrücklich schließen – Windows hält offene Dateien sonst gesperrt.
    with closing(sqlite3.connect(nur_lesen, uri=True)) as src, \
            closing(sqlite3.connect(ziel)) as dst:
        src.backup(dst)
    _gepruefte_dbs.discard(ziel)
    init_db()                       # Schema-Migration auf die übernommene DB
    for iban in konten:
        _konto_eintragen(iban)
    return {"umsaetze": int(n), "regeln": int(m), "sicherung": sicherung}


# ---------------------------------------------------------------------------
# Eigene Konten (Umbuchungen)
# ---------------------------------------------------------------------------

_IBAN_GLEICH = "REPLACE(UPPER(COALESCE(iban, '')), ' ', '') = ?"


def eigene_konten() -> list[str]:
    """IBANs der hinterlegten eigenen Konten (normalisiert)."""
    init_db()
    with _connect() as conn:
        return [r["iban"] for r in conn.execute(
            "SELECT iban FROM eigene_konten ORDER BY hinzugefuegt, iban")]


def _eigene_ibans(conn: sqlite3.Connection) -> frozenset[str]:
    return frozenset(r[0] for r in conn.execute("SELECT iban FROM eigene_konten"))


def _konto_eintragen(iban: str) -> int:
    with _connect() as conn:
        conn.execute("INSERT OR IGNORE INTO eigene_konten (iban) VALUES (?)", (iban,))
        # Gilt rückwirkend für alle Buchungen mit diesem Gegenkonto – auch für
        # bisher manuell eingeordnete: Das Hinterlegen ist die bewusstere Wahl.
        cur = conn.execute(
            f"UPDATE transactions SET category=?, category_manual=0, subcategory='', "
            f"subcategory_manual=0 WHERE {_IBAN_GLEICH}", (UMBUCHUNG, iban))
        return cur.rowcount


def eigenes_konto_hinzufuegen(iban: str) -> int:
    """Hinterlegt ein eigenes Konto. Rückgabe: Anzahl umgestellter Buchungen."""
    norm = normalisieren(iban)
    if not ist_gueltig(norm):
        raise ValueError("Das ist keine gültige IBAN – bitte auf Tippfehler prüfen.")
    init_db()
    return _konto_eintragen(norm)


def eigenes_konto_entfernen(iban: str) -> int:
    """Entfernt ein eigenes Konto; dessen Buchungen werden wieder normal
    kategorisiert. Rückgabe: Anzahl betroffener Buchungen."""
    norm = normalisieren(iban)
    init_db()
    with _connect() as conn:
        conn.execute("DELETE FROM eigene_konten WHERE iban=?", (norm,))
        cur = conn.execute(
            f"UPDATE transactions SET category_manual=0 WHERE {_IBAN_GLEICH} "
            "AND category=?", (norm, UMBUCHUNG))
        n = cur.rowcount
    recategorize_all()
    return n


def get_learned() -> dict[str, str]:
    """Gelernte Händler->Kategorie-Zuordnungen aus Nutzer-Korrekturen."""
    init_db()
    with _connect() as conn:
        return {r["merchant_key"]: r["category"]
                for r in conn.execute("SELECT merchant_key, category FROM merchant_rules")}


# Bankschnittstelle und CSV-Export nennen für denselben Umsatz teils ein um
# einige Tage abweichendes Buchungsdatum (Wochenende, Valuta).
ABGLEICH_TAGE = 4


def _herkunft(source: str | None) -> str:
    return "bank" if (source or "").startswith("bank:") else "datei"


class _Abgleich:
    """Ordnet Umsätze aus Bankabruf und Datei einander zu.

    Gleicher Betrag und gleiches Datum → derselbe Umsatz. Bei abweichendem
    Datum (± ABGLEICH_TAGE) nur, wenn er aus der jeweils ANDEREN Quelle stammt
    und in deren abgedecktem Zeitraum liegt – so werden zwei echte, gleich hohe
    Zahlungen (z. B. zweimal 50 € abgehoben) nicht verwechselt. Jeder Umsatz
    wird höchstens einmal zugeordnet.
    """

    def __init__(self, zeilen: list[tuple[int, date, float, str]]):
        self.je_betrag: dict[float, list[list]] = {}
        self.bereich: dict[str, tuple[date, date]] = {}
        for tid, d, betrag, herkunft in zeilen:
            self.je_betrag.setdefault(round(betrag, 2), []).append([tid, d, herkunft, False])
            von, bis = self.bereich.get(herkunft, (d, d))
            self.bereich[herkunft] = (min(von, d), max(bis, d))

    def finden(self, d: date, betrag: float, herkunft: str) -> int | None:
        kandidaten = [k for k in self.je_betrag.get(round(betrag, 2), []) if not k[3]]
        genau = [k for k in kandidaten if k[1] == d]
        if not genau:
            andere = "datei" if herkunft == "bank" else "bank"
            von, bis = self.bereich.get(andere, (None, None))
            if von is None or not (von - timedelta(days=ABGLEICH_TAGE) <= d
                                   <= bis + timedelta(days=ABGLEICH_TAGE)):
                return None
            genau = sorted((k for k in kandidaten if k[2] == andere
                            and abs((k[1] - d).days) <= ABGLEICH_TAGE),
                           key=lambda k: abs((k[1] - d).days))
        if not genau:
            return None
        genau[0][3] = True
        return genau[0][0]


def _nur_neue(conn: sqlite3.Connection, transactions: list[Transaction]) -> list[Transaction]:
    """Nur Umsätze, die noch nicht (aus der anderen Quelle) vorhanden sind –
    Abgleich über Betrag + Datum statt über den Text (siehe _Abgleich)."""
    abgleich = _Abgleich([(r[0], date.fromisoformat(r[1]), r[2], _herkunft(r[3]))
                          for r in conn.execute(
                              "SELECT id, date, amount, source FROM transactions")])
    return [t for t in transactions
            if abgleich.finden(t.date, t.amount, _herkunft(t.source)) is None]


def _doppelte_bereinigen(conn: sqlite3.Connection) -> int:
    """Entfernt per Bankabruf entstandene Doppelungen von Datei-Umsätzen.

    Behalten wird der Datei-Umsatz (er trägt meist deine Korrekturen); war der
    Bank-Umsatz manuell eingeordnet, wird diese Einordnung übernommen.
    """
    zeilen = conn.execute("SELECT * FROM transactions ORDER BY date, id").fetchall()
    datei = [r for r in zeilen if _herkunft(r["source"]) == "datei"]
    bank = [r for r in zeilen if _herkunft(r["source"]) == "bank"]
    if not datei or not bank:
        return 0
    abgleich = _Abgleich([(r["id"], date.fromisoformat(r["date"]), r["amount"], "datei")
                          for r in datei])
    nach_id = {r["id"]: r for r in datei}
    entfernt = 0
    for b in bank:
        d = date.fromisoformat(b["date"])
        # Wie ein neu eingehender Bank-Umsatz gegen die Datei-Umsätze prüfen
        treffer = abgleich.finden(d, b["amount"], "bank")
        if treffer is None:
            continue
        if b["category_manual"] and not nach_id[treffer]["category_manual"]:
            conn.execute("UPDATE transactions SET category=?, subcategory=?, "
                         "category_manual=1, subcategory_manual=? WHERE id=?",
                         (b["category"], b["subcategory"] or "",
                          b["subcategory_manual"] or 0, treffer))
        conn.execute("DELETE FROM aufteilungen WHERE tx_id=?", (b["id"],))
        conn.execute("DELETE FROM transactions WHERE id=?", (b["id"],))
        entfernt += 1
    return entfernt


def doppelte_bereinigen() -> int:
    init_db()
    with _connect() as conn:
        _bic_nachtragen(conn)
        return _doppelte_bereinigen(conn)


def hat_bankabruf_umsaetze() -> bool:
    init_db()
    with _connect() as conn:
        return conn.execute(
            "SELECT 1 FROM transactions WHERE source LIKE 'bank:%' LIMIT 1").fetchone() is not None


def add_transactions(transactions: list[Transaction],
                     abgleich: bool = False) -> tuple[int, int]:
    """Fügt Umsätze hinzu, überspringt Duplikate. Rückgabe: (neu, übersprungen).

    ``abgleich``: zusätzlich über Datum + Betrag abgleichen (siehe _nur_neue) –
    nötig, sobald Umsätze sowohl per Bankabruf als auch per CSV kommen.

    Selbstheilend: Ist ein Umsatz bereits vorhanden, aber BIC/IBAN fehlten
    (z. B. aus einem älteren Import), werden sie nachgetragen – so werden
    Trade-Republic-/Revolut-Überträge auch nachträglich korrekt erkannt.
    """
    init_db()
    learned = get_learned()
    model = ml.load_model()
    inserted = skipped = 0
    with _connect() as conn:
        eigene = _eigene_ibans(conn)
        gelernt_sub = _gelernte_subs(conn)
        for t in transactions:              # BIC aus IBAN, wenn die Quelle keine liefert
            if not t.bic or t.bic == "n/a":
                t.bic = bic_aus_iban(t.iban) or t.bic
        if abgleich:
            neue = _nur_neue(conn, transactions)
            skipped += len(transactions) - len(neue)
            transactions = neue
        for t in transactions:
            category = categorize(t.counterparty, t.description, t.booking_text,
                                  t.amount, t.iban, t.bic, learned, model,
                                  eigene_ibans=eigene)
            sub = unterkategorien.bestimmen(
                category, merchant_key(t.counterparty, t.description, t.booking_text, t.bic),
                gelernt_sub, t.counterparty, t.description, t.booking_text, t.iban, t.bic)
            try:
                conn.execute(
                    """INSERT INTO transactions
                       (dedup_hash, date, value_date, amount, currency, counterparty,
                        iban, bic, description, booking_text, category, subcategory,
                        source)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        t.dedup_hash(), t.date.isoformat(),
                        t.value_date.isoformat() if t.value_date else None,
                        t.amount, t.currency, t.counterparty, t.iban, t.bic,
                        t.description, t.booking_text, category, sub, t.source,
                    ),
                )
                inserted += 1
            except sqlite3.IntegrityError:
                skipped += 1
                # BIC/IBAN in bestehender Zeile nachtragen, falls sie fehlten.
                if t.bic or t.iban:
                    conn.execute(
                        """UPDATE transactions
                           SET bic = COALESCE(NULLIF(bic, ''), ?),
                               iban = COALESCE(NULLIF(iban, ''), ?)
                           WHERE dedup_hash = ?""",
                        (t.bic, t.iban, t.dedup_hash()),
                    )
    return inserted, skipped


def learn_merchant(merchant: str, category: str) -> None:
    """Speichert eine Nutzer-Korrektur als Regel für künftige Umsätze."""
    if not merchant:
        return
    with _connect() as conn:
        conn.execute(
            """INSERT INTO merchant_rules (merchant_key, category)
               VALUES (?, ?)
               ON CONFLICT(merchant_key) DO UPDATE SET
                   category=excluded.category, updated_at=CURRENT_TIMESTAMP""",
            (merchant, category),
        )


def load_dataframe(aufteilen: bool = True) -> pd.DataFrame:
    """Alle Umsätze als DataFrame.

    Mit ``aufteilen`` (Standard) werden aufgeteilte Umsätze durch ihre Teile
    ersetzt: gleiche ``id``, eigener Betrag, eigene (Unter-)Kategorie und
    ``teil`` = Position (sonst -1). So zählen alle Auswertungen automatisch
    mit den Teilbeträgen.
    """
    init_db()
    with _connect() as conn:
        df = pd.read_sql_query("SELECT * FROM transactions", conn)
        teile = pd.read_sql_query(
            "SELECT tx_id, position AS teil, betrag, category AS t_category, "
            "subcategory AS t_subcategory FROM aufteilungen", conn)
    if df.empty:
        return _empty_frame()
    df["subcategory"] = df["subcategory"].fillna("")
    df["teil"] = -1
    df["aufgeteilt"] = df["id"].isin(set(teile["tx_id"]))
    if aufteilen and not teile.empty:
        eltern = df[df["aufgeteilt"]].drop(columns=["teil"])
        stuecke = teile.merge(eltern, left_on="tx_id", right_on="id")
        stuecke["amount"] = stuecke["betrag"]
        stuecke["category"] = stuecke["t_category"]
        stuecke["subcategory"] = stuecke["t_subcategory"].fillna("")
        stuecke = stuecke[df.columns]
        df = pd.concat([df[~df["aufgeteilt"]], stuecke], ignore_index=True)
    df["date"] = pd.to_datetime(df["date"])
    df["value_date"] = pd.to_datetime(df["value_date"], errors="coerce")
    df["amount"] = df["amount"].astype(float)
    df["year"] = df["date"].dt.year
    df["month"] = df["date"].dt.to_period("M").astype(str)
    df["day"] = df["date"].dt.date
    return df.sort_values(["date", "id", "teil"]).reset_index(drop=True)


def _empty_frame() -> pd.DataFrame:
    cols = [
        "id", "dedup_hash", "date", "value_date", "amount", "currency",
        "counterparty", "iban", "bic", "description", "booking_text", "category",
        "category_manual", "is_recurring", "recurring_manual", "source",
        "imported_at", "subcategory", "subcategory_manual", "teil", "aufgeteilt",
        "year", "month", "day",
    ]
    return pd.DataFrame(columns=cols)


def update_category(tx_id: int, category: str, manual: bool = True,
                    learn: bool = True) -> int:
    """Setzt die Kategorie eines Umsatzes.

    Bei einer manuellen Korrektur wird die Zuordnung gelernt und – sofern
    ``learn`` – auf alle weiteren (nicht manuell gesetzten) Umsätze desselben
    Händlers übertragen. Rückgabe: Anzahl zusätzlich angepasster Umsätze.
    """
    also = 0
    geaendert = [tx_id]
    with _connect() as conn:
        # Neue Hauptkategorie → bisherige (auch manuelle) Unterkategorie passt
        # nicht mehr; sie wird für die neue Kategorie neu bestimmt.
        conn.execute(
            "UPDATE transactions SET category=?, category_manual=?, "
            "subcategory_manual=0 WHERE id=?",
            (category, 1 if manual else 0, tx_id),
        )
        if manual and learn:
            row = conn.execute(
                "SELECT counterparty, description, booking_text, bic "
                "FROM transactions WHERE id=?", (tx_id,)
            ).fetchone()
            if row:
                key = merchant_key(row["counterparty"], row["description"],
                                   row["booking_text"], row["bic"] or "")
                if key:
                    conn.execute(
                        """INSERT INTO merchant_rules (merchant_key, category)
                           VALUES (?, ?)
                           ON CONFLICT(merchant_key) DO UPDATE SET
                               category=excluded.category, updated_at=CURRENT_TIMESTAMP""",
                        (key, category),
                    )
                    # Gleiche Händler-Buchungen (nicht manuell) mitziehen –
                    # Umbuchungen auf eigene Konten bleiben, was sie sind.
                    eigene = _eigene_ibans(conn)
                    others = conn.execute(
                        "SELECT id, counterparty, description, booking_text, bic, iban "
                        "FROM transactions WHERE category_manual=0 AND id!=?", (tx_id,)
                    ).fetchall()
                    for o in others:
                        if normalisieren(o["iban"]) in eigene:
                            continue
                        if merchant_key(o["counterparty"], o["description"],
                                        o["booking_text"], o["bic"] or "") == key:
                            conn.execute("UPDATE transactions SET category=? WHERE id=?",
                                         (category, o["id"]))
                            geaendert.append(o["id"])
                            also += 1
        _unterkategorien_neu(conn, geaendert)
    return also


def set_subcategory(tx_id: int, sub: str) -> int:
    """Setzt die Unterkategorie eines Umsatzes ("" = keine), merkt sie sich
    für den Händler und überträgt sie auf dessen übrige Umsätze derselben
    Kategorie. Rückgabe: Anzahl zusätzlich angepasster Umsätze."""
    sub = (sub or "").strip()
    also = 0
    with _connect() as conn:
        row = conn.execute(
            "SELECT counterparty, description, booking_text, bic, category "
            "FROM transactions WHERE id=?", (tx_id,)).fetchone()
        if not row:
            return 0
        conn.execute(
            "UPDATE transactions SET subcategory=?, subcategory_manual=1, "
            "category_manual=1 WHERE id=?", (sub, tx_id))
        key = merchant_key(row["counterparty"], row["description"],
                           row["booking_text"], row["bic"] or "")
        if not key:
            return 0
        conn.execute(
            """INSERT INTO merchant_sub (merchant_key, category, subcategory)
               VALUES (?, ?, ?)
               ON CONFLICT(merchant_key, category) DO UPDATE SET
                   subcategory=excluded.subcategory""",
            (key, row["category"], sub))
        others = conn.execute(
            "SELECT id, counterparty, description, booking_text, bic FROM transactions "
            "WHERE id!=? AND category=? AND COALESCE(subcategory_manual,0)=0",
            (tx_id, row["category"])).fetchall()
        for o in others:
            if merchant_key(o["counterparty"], o["description"], o["booking_text"],
                            o["bic"] or "") == key:
                conn.execute("UPDATE transactions SET subcategory=? WHERE id=?",
                             (sub, o["id"]))
                also += 1
    return also


def subcategories_in_use() -> dict[str, set[str]]:
    """Alle verwendeten Unterkategorien je Kategorie (inkl. selbst angelegter)."""
    init_db()
    ergebnis: dict[str, set[str]] = {}
    with _connect() as conn:
        for sql in ("SELECT DISTINCT category, subcategory FROM transactions",
                    "SELECT DISTINCT category, subcategory FROM aufteilungen",
                    "SELECT DISTINCT category, subcategory FROM merchant_sub"):
            for kat, sub in conn.execute(sql):
                if kat and sub:
                    ergebnis.setdefault(kat, set()).add(sub)
    return ergebnis


# ---------------------------------------------------------------------------
# Aufteilungen
# ---------------------------------------------------------------------------

def aufteilung(tx_id: int) -> list[dict]:
    init_db()
    with _connect() as conn:
        return [dict(betrag=r["betrag"], kategorie=r["category"],
                     unterkategorie=r["subcategory"] or "")
                for r in conn.execute(
                    "SELECT betrag, category, subcategory FROM aufteilungen "
                    "WHERE tx_id=? ORDER BY position", (tx_id,))]


def aufteilung_setzen(tx_id: int, teile: list[dict]) -> None:
    """Teilt einen Umsatz auf. ``teile``: [{betrag, kategorie, unterkategorie}].

    Die Teile müssen dasselbe Vorzeichen wie der Umsatz haben und sich auf
    den Cent genau zum Umsatzbetrag summieren.
    """
    init_db()
    with _connect() as conn:
        row = conn.execute("SELECT amount FROM transactions WHERE id=?",
                           (tx_id,)).fetchone()
        if not row:
            raise ValueError("Umsatz nicht gefunden.")
        gesamt = round(row["amount"], 2)
        teile = [t for t in teile if round(float(t["betrag"]), 2) != 0]
        if len(teile) < 2:
            raise ValueError("Eine Aufteilung braucht mindestens zwei Teile.")
        for t in teile:
            b = round(float(t["betrag"]), 2)
            if (b > 0) != (gesamt > 0):
                raise ValueError("Alle Teile müssen dasselbe Vorzeichen wie der Umsatz haben.")
            if t["kategorie"] not in {c.name for c in CATEGORIES}:
                raise ValueError(f"Unbekannte Kategorie: {t['kategorie']}")
        summe = round(sum(round(float(t["betrag"]), 2) for t in teile), 2)
        if abs(summe - gesamt) > 0.005:
            raise ValueError(f"Die Teile ergeben {summe:.2f} statt {gesamt:.2f}.")
        conn.execute("DELETE FROM aufteilungen WHERE tx_id=?", (tx_id,))
        for i, t in enumerate(teile):
            conn.execute(
                "INSERT INTO aufteilungen (tx_id, position, betrag, category, subcategory) "
                "VALUES (?,?,?,?,?)",
                (tx_id, i, round(float(t["betrag"]), 2), t["kategorie"],
                 (t.get("unterkategorie") or "").strip()))


def aufteilung_entfernen(tx_id: int) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM aufteilungen WHERE tx_id=?", (tx_id,))


# ---------------------------------------------------------------------------
# Einstellungen
# ---------------------------------------------------------------------------

def einstellung(schluessel: str, standard: str = "") -> str:
    init_db()
    with _connect() as conn:
        r = conn.execute("SELECT wert FROM einstellungen WHERE schluessel=?",
                         (schluessel,)).fetchone()
    return r["wert"] if r and r["wert"] is not None else standard


def einstellung_setzen(schluessel: str, wert: str) -> None:
    init_db()
    with _connect() as conn:
        conn.execute(
            "INSERT INTO einstellungen (schluessel, wert) VALUES (?, ?) "
            "ON CONFLICT(schluessel) DO UPDATE SET wert=excluded.wert",
            (schluessel, wert))


# ---------------------------------------------------------------------------
# Konten & Kontostände (Vermögensübersicht)
# ---------------------------------------------------------------------------

def konten() -> list[dict]:
    init_db()
    with _connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, name, art, iban, aus_umsaetzen, kontonummer, position "
            "FROM konten ORDER BY position, id")]


def konto_anlegen(name: str, art: str, iban: str = "", aus_umsaetzen: bool = False,
                  kontonummer: str = "") -> int:
    name = (name or "").strip()
    if not name:
        raise ValueError("Bitte einen Namen für das Konto angeben.")
    init_db()
    with _connect() as conn:
        pos = conn.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM konten").fetchone()[0]
        cur = conn.execute(
            "INSERT INTO konten (name, art, iban, aus_umsaetzen, kontonummer, position) "
            "VALUES (?,?,?,?,?,?)",
            (name, art, normalisieren(iban), 1 if aus_umsaetzen else 0, kontonummer, pos))
        return int(cur.lastrowid)


def konto_aendern(konto_id: int, name: str, art: str, iban: str = "") -> None:
    name = (name or "").strip()
    if not name:
        raise ValueError("Bitte einen Namen für das Konto angeben.")
    with _connect() as conn:
        conn.execute("UPDATE konten SET name=?, art=?, iban=? WHERE id=?",
                     (name, art, normalisieren(iban), konto_id))


def konto_setzen_feld(konto_id: int, feld: str, wert) -> None:
    if feld not in {"kontonummer", "aus_umsaetzen"}:
        raise ValueError(feld)
    with _connect() as conn:
        conn.execute(f"UPDATE konten SET {feld}=? WHERE id=?", (wert, konto_id))


def konto_loeschen(konto_id: int) -> None:
    with _connect() as conn:
        conn.execute("UPDATE bank_konten SET konto_id=NULL WHERE konto_id=?", (konto_id,))
        conn.execute("DELETE FROM kontostaende WHERE konto_id=?", (konto_id,))
        conn.execute("DELETE FROM konten WHERE id=?", (konto_id,))


def kontostaende(konto_id: int | None = None) -> list[dict]:
    init_db()
    sql = "SELECT konto_id, datum, saldo, quelle FROM kontostaende"
    args: tuple = ()
    if konto_id is not None:
        sql += " WHERE konto_id=?"
        args = (konto_id,)
    with _connect() as conn:
        return [dict(r) for r in conn.execute(sql + " ORDER BY datum", args)]


def kontostaende_setzen(konto_id: int, staende: list[tuple[date, float]],
                        quelle: str = "manuell") -> int:
    """Speichert Kontostände (ein Wert je Tag; vorhandene werden ersetzt)."""
    init_db()
    with _connect() as conn:
        for datum, saldo in staende:
            conn.execute(
                "INSERT INTO kontostaende (konto_id, datum, saldo, quelle) VALUES (?,?,?,?) "
                "ON CONFLICT(konto_id, datum) DO UPDATE SET saldo=excluded.saldo, "
                "quelle=excluded.quelle",
                (konto_id, datum.isoformat(), round(float(saldo), 2), quelle))
    return len(staende)


def bank_sitzung_speichern(session_id: str, bank: str, land: str, gueltig_bis: str,
                           konten: list[dict]) -> None:
    """Speichert eine Bank-Freigabe samt Konten (vorhandene Zuordnungen bleiben)."""
    init_db()
    with _connect() as conn:
        conn.execute(
            "INSERT INTO bank_sitzungen (session_id, bank, land, gueltig_bis) VALUES (?,?,?,?) "
            "ON CONFLICT(session_id) DO UPDATE SET gueltig_bis=excluded.gueltig_bis",
            (session_id, bank, land, gueltig_bis))
        for k in konten:
            conn.execute(
                "INSERT INTO bank_konten (uid, session_id, bank, name, iban, waehrung, konto_id) "
                "VALUES (?,?,?,?,?,?,?) ON CONFLICT(uid) DO UPDATE SET "
                "session_id=excluded.session_id, name=excluded.name, iban=excluded.iban, "
                "fehler=''",
                (k["uid"], session_id, bank, k.get("name", ""), normalisieren(k.get("iban")),
                 k.get("waehrung", ""), k.get("konto_id")))


def bank_sitzungen() -> list[dict]:
    init_db()
    with _connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT session_id, bank, land, gueltig_bis, erstellt FROM bank_sitzungen "
            "ORDER BY erstellt")]


def bank_sitzung_loeschen(session_id: str) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM bank_konten WHERE session_id=?", (session_id,))
        conn.execute("DELETE FROM bank_sitzungen WHERE session_id=?", (session_id,))


def bank_konten() -> list[dict]:
    init_db()
    with _connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT b.uid, b.session_id, b.bank, b.name, b.iban, b.waehrung, b.konto_id, "
            "b.zuletzt, b.fehler, s.gueltig_bis FROM bank_konten b "
            "LEFT JOIN bank_sitzungen s ON s.session_id = b.session_id ORDER BY b.bank, b.name")]


def bank_konto_zuordnen(uid: str, konto_id: int | None) -> None:
    with _connect() as conn:
        if konto_id is not None:              # ein Vermögens-Konto nur einmal verknüpfen
            conn.execute("UPDATE bank_konten SET konto_id=NULL WHERE konto_id=? AND uid!=?",
                         (konto_id, uid))
        conn.execute("UPDATE bank_konten SET konto_id=? WHERE uid=?", (konto_id, uid))


def bank_konto_status(uid: str, zuletzt: str | None, fehler: str = "") -> None:
    with _connect() as conn:
        if zuletzt:
            conn.execute("UPDATE bank_konten SET zuletzt=?, fehler='' WHERE uid=?",
                         (zuletzt, uid))
        else:
            conn.execute("UPDATE bank_konten SET fehler=? WHERE uid=?", (fehler, uid))


def kontostand_loeschen(konto_id: int, datum: date) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM kontostaende WHERE konto_id=? AND datum=?",
                     (konto_id, datum.isoformat()))


def set_recurring(tx_id: int, recurring: bool, manual: bool = True) -> int:
    """Setzt das Fixkosten-Kennzeichen eines Umsatzes.

    Eine manuelle Entscheidung gilt für **alle Ausgaben desselben Empfängers** –
    sonst stünde in der Liste dieselbe wiederkehrende Zahlung teils mit, teils
    ohne Häkchen und die Auswertung wäre nicht nachvollziehbar.
    Rückgabe: Anzahl zusätzlich angepasster Umsätze.
    """
    wert = 1 if recurring else 0
    also = 0
    with _connect() as conn:
        conn.execute(
            "UPDATE transactions SET is_recurring=?, recurring_manual=? WHERE id=?",
            (wert, 1 if manual else 0, tx_id),
        )
        if not manual:
            return 0
        row = conn.execute(
            "SELECT counterparty, description, booking_text, bic "
            "FROM transactions WHERE id=?", (tx_id,)
        ).fetchone()
        if not row:
            return 0
        key = merchant_key(row["counterparty"], row["description"],
                           row["booking_text"], row["bic"] or "")
        if not key:
            return 0
        # Nur Abflüsse – Fixkosten sind immer Ausgaben.
        others = conn.execute(
            "SELECT id, counterparty, description, booking_text, bic "
            "FROM transactions WHERE id!=? AND amount < 0", (tx_id,)
        ).fetchall()
        for o in others:
            if merchant_key(o["counterparty"], o["description"],
                            o["booking_text"], o["bic"] or "") == key:
                conn.execute(
                    "UPDATE transactions SET is_recurring=?, recurring_manual=1 "
                    "WHERE id=?", (wert, o["id"]))
                also += 1
    return also


def set_recurring_bulk(pairs: list[tuple[int, bool]]) -> None:
    """Setzt automatisch erkannte Fixkosten (ohne manuelle Flags zu überschreiben)."""
    with _connect() as conn:
        for tx_id, rec in pairs:
            conn.execute(
                "UPDATE transactions SET is_recurring=? "
                "WHERE id=? AND recurring_manual=0",
                (1 if rec else 0, tx_id),
            )


def recategorize_all(ml_threshold: float = ml.DEFAULT_THRESHOLD) -> int:
    """Kategorisiert alle nicht manuell gesetzten Umsätze neu (nach Regeländerung).

    Berücksichtigt gelernte Zuordnungen, aktuelle Regeln und – falls vorhanden –
    das lokale ML-Modell.
    """
    learned = get_learned()
    model = ml.load_model()
    with _connect() as conn:
        eigene = _eigene_ibans(conn)
        rows = conn.execute(
            "SELECT id, counterparty, description, booking_text, amount, iban, bic "
            "FROM transactions WHERE category_manual=0"
        ).fetchall()
        n = 0
        for r in rows:
            cat = categorize(r["counterparty"], r["description"], r["booking_text"],
                             r["amount"], r["iban"], r["bic"], learned, model,
                             ml_threshold, eigene_ibans=eigene)
            conn.execute("UPDATE transactions SET category=? WHERE id=?", (cat, r["id"]))
            n += 1
        _unterkategorien_neu(conn)
    return n


# Ausgaben-Kategorien (ohne Auffang-Kategorie) – nur diese lernt das ML-Modell.
_EXPENSE_CATS = [c.name for c in CATEGORIES
                 if c.typ == "ausgabe" and c.name != UNCATEGORIZED]


def train_model() -> dict:
    """Trainiert das lokale ML-Modell aus den bisher kategorisierten Ausgaben.

    Manuell korrigierte Buchungen fließen stärker gewichtet ein. Rückgabe:
    Metriken (Anzahl, Kategorien, geschätzte Genauigkeit).
    """
    init_db()
    with _connect() as conn:
        rows = conn.execute(
            "SELECT counterparty, description, booking_text, category, category_manual "
            "FROM transactions WHERE amount < 0 "
            "AND id NOT IN (SELECT tx_id FROM aufteilungen) AND category IN "
            "(%s)" % ",".join("?" * len(_EXPENSE_CATS)),
            _EXPENSE_CATS,
        ).fetchall()

    samples = []
    for r in rows:
        text = ml.make_text(r["counterparty"], r["description"], r["booking_text"])
        weight = 3.0 if r["category_manual"] else 1.0
        samples.append((text, r["category"], weight))

    metrics = ml.train(samples)          # kann RuntimeError werfen (zu wenig Daten)
    return metrics


def count() -> int:
    init_db()
    with _connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]


def clear_all() -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM transactions")
        conn.execute("DELETE FROM aufteilungen")


def count_demo() -> int:
    """Anzahl der Demo-/Beispiel-Buchungen (source = 'sample')."""
    init_db()
    with _connect() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM transactions WHERE source='sample'"
        ).fetchone()[0]


def clear_demo() -> int:
    """Entfernt nur die Demo-Buchungen, echte importierte Umsätze bleiben erhalten."""
    with _connect() as conn:
        cur = conn.execute("DELETE FROM transactions WHERE source='sample'")
        conn.execute("DELETE FROM aufteilungen WHERE tx_id NOT IN (SELECT id FROM transactions)")
        return cur.rowcount


def count_recurring_manual() -> int:
    """Anzahl Umsätze mit manuell gesetztem Fixkosten-Kennzeichen."""
    init_db()
    with _connect() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM transactions WHERE recurring_manual=1"
        ).fetchone()[0]


def clear_recurring_manual() -> int:
    """Verwirft alle manuellen Fixkosten-Entscheidungen (Heuristik übernimmt wieder)."""
    with _connect() as conn:
        cur = conn.execute(
            "UPDATE transactions SET recurring_manual=0 WHERE recurring_manual=1")
        return cur.rowcount


def count_learned() -> int:
    init_db()
    with _connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM merchant_rules").fetchone()[0]


def clear_learned() -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM merchant_rules")
