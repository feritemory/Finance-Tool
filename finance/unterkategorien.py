"""Unterkategorien: Definitionen aus der Benutzerdatei und Zuordnung.

Jede Hauptkategorie kann Unterkategorien haben (z. B. Freizeit → Kino,
Streaming & Musik). Zugeordnet wird – nachdem die Hauptkategorie feststeht –
in dieser Reihenfolge:

  1. vom Benutzer für diesen Händler gelernte Unterkategorie
  2. Stichwörter aus ``unterkategorien.yaml``
  3. keine Unterkategorie ("")
"""

from __future__ import annotations

import os
from functools import lru_cache

import yaml

from . import paths


@lru_cache(maxsize=4)
def _laden(pfad: str, mtime: float) -> dict[str, list[tuple[str, list[str]]]]:
    try:
        with open(pfad, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
    except (OSError, yaml.YAMLError):
        return {}
    if not isinstance(data, dict):
        return {}
    ergebnis: dict[str, list[tuple[str, list[str]]]] = {}
    for kat, subs in data.items():
        if not isinstance(subs, dict):
            continue
        liste = []
        for name, kws in subs.items():
            if not str(name).strip():
                continue
            kws = kws if isinstance(kws, list) else []
            liste.append((str(name).strip(),
                          [str(k).lower().strip() for k in kws if str(k).strip()]))
        ergebnis[str(kat)] = liste
    return ergebnis


def definitionen() -> dict[str, list[tuple[str, list[str]]]]:
    pfad = str(paths.unterkategorien_path())
    try:
        mtime = os.path.getmtime(pfad)
    except OSError:
        mtime = 0.0
    return _laden(pfad, mtime)


def namen(kategorie: str) -> list[str]:
    """Unterkategorien einer Kategorie laut Datei (in Datei-Reihenfolge)."""
    return [n for n, _kw in definitionen().get(kategorie, [])]


def per_stichwort(kategorie: str, counterparty: str, description: str,
                  booking_text: str, iban: str = "", bic: str = "") -> str:
    """Unterkategorie anhand der Stichwörter, sonst ""."""
    subs = definitionen().get(kategorie)
    if not subs:
        return ""
    teile = (counterparty, description, booking_text, iban, bic)
    heu = " ".join(t.lower() for t in teile if t)
    heu_ohne = heu.replace(" ", "")
    for name, kws in subs:
        for kw in kws:
            if kw in heu:
                return name
            kw_ohne = kw.replace(" ", "")
            if len(kw_ohne) >= 5 and kw_ohne in heu_ohne:
                return name
    return ""


def bestimmen(kategorie: str, schluessel: str, gelernt: dict[tuple[str, str], str],
              counterparty: str, description: str, booking_text: str,
              iban: str = "", bic: str = "") -> str:
    """Unterkategorie für einen Umsatz mit bereits feststehender Kategorie."""
    if schluessel and (schluessel, kategorie) in gelernt:
        return gelernt[(schluessel, kategorie)]
    return per_stichwort(kategorie, counterparty, description, booking_text, iban, bic)
