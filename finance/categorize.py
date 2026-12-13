"""Automatische Kategorisierung von Umsätzen anhand von Stichwort-Regeln."""

from __future__ import annotations

import os
from functools import lru_cache

import yaml

from . import paths
from .categories import (INCOME_UNCATEGORIZED, REGEL_REIHENFOLGE, UMBUCHUNG,
                         UNCATEGORIZED, is_expense, is_income)
from .iban import normalisieren
from .merchants import merchant_key


@lru_cache(maxsize=4)
def _load_rules_cached(pfad: str, mtime: float) -> dict[str, list[str]]:
    # Schlüssel = (Pfad, Änderungszeit): Bearbeitet man die Regeldatei, wird
    # sie beim nächsten Zugriff automatisch neu eingelesen.
    with open(pfad, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    # Umbenannte Kategorien aus älteren Regeldateien weiter akzeptieren.
    if "Bafög" in data and "Bafög-Rückzahlung" not in data:
        data["Bafög-Rückzahlung"] = data.pop("Bafög")
    # Nur bekannte Kategorien übernehmen, Stichwörter kleinschreiben.
    # Umbuchungen werden ausschließlich über die IBAN eigener Konten erkannt.
    rules: dict[str, list[str]] = {}
    for cat in REGEL_REIHENFOLGE:
        if cat == UMBUCHUNG:
            continue
        keywords = data.get(cat, []) or []
        rules[cat] = [str(k).lower().strip() for k in keywords if str(k).strip()]
    return rules


def load_rules() -> dict[str, list[str]]:
    """Lädt die Regeln aus der Regeldatei im Benutzerdatenordner."""
    pfad = str(paths.rules_path())
    try:
        mtime = os.path.getmtime(pfad)
    except OSError:
        mtime = 0.0
    return _load_rules_cached(pfad, mtime)


def categorize(counterparty: str, description: str, booking_text: str,
               amount: float, iban: str = "", bic: str = "",
               learned: dict[str, str] | None = None,
               model=None, ml_threshold: float = 0.60,
               eigene_ibans: frozenset[str] | set[str] | None = None) -> str:
    """Ordnet einem Umsatz eine Kategorie zu.

    Reihenfolge:
      0. Gegenkonto ist ein eigenes Konto (``eigene_ibans``, z. B. Tagesgeld)
         → Umbuchung; zählt weder als Einnahme noch als Ausgabe.
      1. Gelernte Zuordnungen aus Nutzer-Korrekturen (``learned``) – höchste
         Priorität, damit das Tool wie Finanzguru mit der Zeit dazulernt.
      2. Stichwort-Regeln aus config/rules.yaml (inkl. IBAN/BIC, damit z. B.
         Trade Republic / Revolut auch als reiner "Dauerauftrag" erkannt wird).
      3. Lokaler ML-Klassifikator (``model``) – nur für Ausgaben, die sonst in
         "Sonstiges" landen würden, und nur bei ausreichender Sicherheit.

    Für zerrissene Wörter (Consorsbank: "Urban Sp orts") wird zusätzlich eine
    leerzeichenfreie Variante geprüft. Einnahmen-Kategorien greifen nur bei
    positivem Betrag.
    """
    # 0) Umbuchung zwischen eigenen Konten – hat immer Vorrang.
    if eigene_ibans and normalisieren(iban) in eigene_ibans:
        return UMBUCHUNG

    # 1) Gelernte Händler-Zuordnung
    if learned:
        key = merchant_key(counterparty, description, booking_text, bic)
        if key and key in learned:
            return learned[key]

    parts = (counterparty, description, booking_text, iban, bic)
    haystack = " ".join(p.lower() for p in parts if p)
    haystack_nospace = haystack.replace(" ", "")

    rules = load_rules()
    for cat, keywords in rules.items():
        # Einnahmen-Kategorien nur bei Geldeingang, Ausgaben-Kategorien nur bei
        # Geldausgang zulassen (Sparen-Überträge gelten in beide Richtungen).
        if is_income(cat) and amount <= 0:
            continue
        if is_expense(cat) and amount > 0:
            continue
        for kw in keywords:
            if not kw:
                continue
            if kw in haystack:
                return cat
            kw_nospace = kw.replace(" ", "")
            if len(kw_nospace) >= 5 and kw_nospace in haystack_nospace:
                return cat

    # 3) ML-Klassifikator als letzte Stufe – nur für Ausgaben (amount < 0).
    if model is not None and amount < 0:
        from .ml import make_text, predict
        cat, conf = predict(model, make_text(counterparty, description, booking_text))
        if cat and conf >= ml_threshold:
            return cat

    # Fallback: Eingänge -> "Sonstige Einnahmen", Ausgaben -> "Sonstiges".
    if amount > 0:
        return INCOME_UNCATEGORIZED
    return UNCATEGORIZED


def stichwort_ergaenzen(kategorie: str, stichwort: str) -> bool:
    """Fügt in der Regeldatei des Benutzers einer vorhandenen Kategorie ein
    Stichwort hinzu (Text-Einfügung, Kommentare bleiben erhalten)."""
    ziel = paths.rules_path()
    try:
        text = ziel.read_text(encoding="utf-8")
        daten = yaml.safe_load(text) or {}
    except (OSError, yaml.YAMLError):
        return False
    werte = [str(k).lower() for k in (daten.get(kategorie) or [])] \
        if isinstance(daten, dict) else []
    if not isinstance(daten, dict) or kategorie not in daten or stichwort in werte:
        return False
    zeilen = text.splitlines(keepends=True)
    for i, z in enumerate(zeilen):
        if z.rstrip() == f"{kategorie}:":
            zeilen.insert(i + 1, f"  - {stichwort}\n")
            ziel.write_text("".join(zeilen), encoding="utf-8")
            return True
    return False


def regeln_ergaenzen(kategorien: list[str]) -> list[str]:
    """Ergänzt die Regeldatei des Benutzers um neu eingeführte Kategorien.

    Die Regeldatei im Datenordner gehört dem Benutzer und wird bei Updates
    nicht ersetzt. Kommt in einer neuen Version eine Kategorie hinzu (z. B.
    "Bargeld"), werden deren Standard-Stichwörter einmalig ans Ende der Datei
    angehängt – eigene Anpassungen und Kommentare bleiben unangetastet.
    Rückgabe: die tatsächlich ergänzten Kategorien.
    """
    ziel = paths.rules_path()
    try:
        with open(paths.default_rules_path(), "r", encoding="utf-8") as fh:
            standard = yaml.safe_load(fh) or {}
        with open(ziel, "r", encoding="utf-8") as fh:
            text = fh.read()
        vorhanden = yaml.safe_load(text) or {}
    except (OSError, yaml.YAMLError):
        return []                      # Datei kaputt/unlesbar: nichts anfassen
    if not isinstance(vorhanden, dict):
        return []

    bloecke, ergaenzt = [], []
    for kat in kategorien:
        if kat in vorhanden or not standard.get(kat):
            continue
        zeilen = [f"{kat}:"] + [f"  - {kw}" for kw in standard[kat]]
        bloecke.append("\n".join(zeilen))
        ergaenzt.append(kat)
    if bloecke:
        if text and not text.endswith("\n"):
            text += "\n"
        text += ("\n# Ergänzt beim Update auf eine neue Programmversion:\n"
                 + "\n\n".join(bloecke) + "\n")
        with open(ziel, "w", encoding="utf-8") as fh:
            fh.write(text)
    return ergaenzt
