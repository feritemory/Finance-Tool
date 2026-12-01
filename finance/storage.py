"""SQLite-Persistenz für Umsätze."""

from __future__ import annotations

import os
import shutil
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from datetime import date

import pandas as pd

from . import ml, paths
from .categories import BARGELD, CATEGORIES, UMBUCHUNG, UNCATEGORIZED
from .categorize import categorize, regeln_ergaenzen
from .iban import ist_gueltig, normalisieren
from .importer import Transaction
from .merchants import merchant_key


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
"""

# Stand des Datenbank-Schemas (PRAGMA user_version). Jede Erhöhung bringt
# eine einmalige Migration in ``_migrieren`` mit – so bleiben beim Update auf
# eine neue Programmversion alle Umsätze, Korrekturen und Einstellungen
# erhalten und werden nur behutsam ergänzt.
#   1 = Version 2.0 (implizit 0 bei älteren Datenbanken)
#   2 = Version 2.1: Kategorie "Bargeld", eigene Konten / Umbuchungen
DB_VERSION = 2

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
        for col, ddl in (("bic", "bic TEXT"),):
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
            f"UPDATE transactions SET category=?, category_manual=0 WHERE {_IBAN_GLEICH}",
            (UMBUCHUNG, iban))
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


def add_transactions(transactions: list[Transaction]) -> tuple[int, int]:
    """Fügt Umsätze hinzu, überspringt Duplikate. Rückgabe: (neu, übersprungen).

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
        for t in transactions:
            category = categorize(t.counterparty, t.description, t.booking_text,
                                  t.amount, t.iban, t.bic, learned, model,
                                  eigene_ibans=eigene)
            try:
                conn.execute(
                    """INSERT INTO transactions
                       (dedup_hash, date, value_date, amount, currency, counterparty,
                        iban, bic, description, booking_text, category, source)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        t.dedup_hash(), t.date.isoformat(),
                        t.value_date.isoformat() if t.value_date else None,
                        t.amount, t.currency, t.counterparty, t.iban, t.bic,
                        t.description, t.booking_text, category, t.source,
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


def load_dataframe() -> pd.DataFrame:
    init_db()
    with _connect() as conn:
        df = pd.read_sql_query("SELECT * FROM transactions", conn)
    if df.empty:
        return _empty_frame()
    df["date"] = pd.to_datetime(df["date"])
    df["value_date"] = pd.to_datetime(df["value_date"], errors="coerce")
    df["amount"] = df["amount"].astype(float)
    df["year"] = df["date"].dt.year
    df["month"] = df["date"].dt.to_period("M").astype(str)
    df["day"] = df["date"].dt.date
    return df.sort_values("date").reset_index(drop=True)


def _empty_frame() -> pd.DataFrame:
    cols = [
        "id", "dedup_hash", "date", "value_date", "amount", "currency",
        "counterparty", "iban", "bic", "description", "booking_text", "category",
        "category_manual", "is_recurring", "recurring_manual", "source",
        "imported_at", "year", "month", "day",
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
    with _connect() as conn:
        conn.execute(
            "UPDATE transactions SET category=?, category_manual=? WHERE id=?",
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
                            also += 1
    return also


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
            "FROM transactions WHERE amount < 0 AND category IN "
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
