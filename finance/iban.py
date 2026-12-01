"""IBAN-Hilfsfunktionen: normalisieren, prüfen, lesbar formatieren."""

from __future__ import annotations

import re


def normalisieren(iban: str | None) -> str:
    """Leerzeichen entfernen, Großbuchstaben – so wie Banken sie vergleichen."""
    return re.sub(r"\s+", "", iban or "").upper()


def ist_gueltig(iban: str | None) -> bool:
    """Prüft Aufbau und Prüfziffer (ISO 13616, Modulo 97)."""
    s = normalisieren(iban)
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", s):
        return False
    if s.startswith("DE") and len(s) != 22:
        return False
    umgestellt = s[4:] + s[:4]
    zahl = "".join(str(int(c, 36)) for c in umgestellt)
    return int(zahl) % 97 == 1


def formatieren(iban: str | None) -> str:
    """'DE89370400440532013000' -> 'DE89 3704 0044 0532 0130 00'."""
    s = normalisieren(iban)
    return " ".join(s[i:i + 4] for i in range(0, len(s), 4))
