"""Kategorie-Definitionen für das Finance-Tool.

Jede Kategorie hat einen Typ:
    - "einnahme"  : Geldeingang (Gehalt, Bafög)
    - "ausgabe"   : Konsum / Kosten
    - "sparen"    : Übertrag auf eigene Spar-/Depotkonten (kein echter Verlust)
    - "intern"    : Umbuchung zwischen eigenen Konten (z. B. Tagesgeld) – zählt
                    weder als Einnahme noch als Ausgabe noch als Sparen

Die Reihenfolge entspricht der vom Nutzer gewünschten Reihenfolge.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Category:
    name: str
    typ: str          # "einnahme" | "ausgabe" | "sparen" | "intern"
    farbe: str        # Hex-Farbe für Diagramme
    fixkosten: bool = False   # typischerweise wiederkehrende Fixkosten?
    # False = wird von der automatischen Fixkosten-Erkennung nie vorgeschlagen
    # (z. B. Bargeld: regelmäßig 50 € abheben ist keine Fixkosten-Zahlung).
    auto_fix: bool = True


# Kategorie "Sonstiges" fängt unklare AUSGABEN ab; "Sonstige Einnahmen"
# entsprechend unklare EINGÄNGE (Erstattungen, Überweisungen, PayPal ...).
UNCATEGORIZED = "Sonstiges"
INCOME_UNCATEGORIZED = "Sonstige Einnahmen"
BARGELD = "Bargeld"
# Überträge von/an eigene Konten, die in den Einstellungen hinterlegt sind.
UMBUCHUNG = "Umbuchung (eigene Konten)"

# Farben: validierte kategoriale Palette (feste Slot-Reihenfolge, auf
# Farbfehlsichtigkeit geprüft). Ausgaben- und Einnahmen-Kategorien erscheinen
# nie im selben Diagramm, dürfen sich die Slots also teilen.
# Auffang-Kategorien ("Sonstiges") bekommen bewusst Neutralgrau.
# "Bargeld" ist eine neunte Ausgaben-Kategorie: statt eines neunten,
# erfundenen Farbtons bekommt sie – wie "Sonstiges" – ein Neutral, aber ein
# deutlich dunkleres. Bargeld ist ja ebenfalls "nicht weiter aufgeschlüsselt".
# In Diagrammen liegt es direkt neben "Sonstiges" (siehe DIAGRAMM_REIHENFOLGE):
# Rot → Hellgrau → Dunkelgrau besteht die Farbfehlsichtigkeits-Prüfung.
CATEGORIES: list[Category] = [
    Category("Lebensmittel",                 "ausgabe", "#2a78d6"),   # Slot 1 blau
    Category("Auswärts Essen und Trinken",   "ausgabe", "#eb6834"),   # Slot 2 orange
    Category("Shoppen",                      "ausgabe", "#1baf7a"),   # Slot 3 aqua
    Category("Freizeit",                     "ausgabe", "#eda100"),   # Slot 4 gelb
    Category("Reisen",                       "ausgabe", "#e87ba4"),   # Slot 5 magenta
    Category("Wohnkosten inkl. Internet und Handykosten", "ausgabe", "#008300", fixkosten=True),
    Category("Sport",                        "ausgabe", "#4a3aa7", fixkosten=True),
    # Rückzahlung des BAföG-Darlehens (Bundesverwaltungsamt) – eine Ausgabe.
    Category("Bafög-Rückzahlung",            "ausgabe", "#e34948", fixkosten=True),  # Slot 8 rot
    Category(BARGELD,                        "ausgabe", "#5c5b57", auto_fix=False),  # dunkelgrau
    Category("Gehalt",                       "einnahme", "#1baf7a"),
    Category(INCOME_UNCATEGORIZED,           "einnahme", "#2a78d6"),
    Category("Überweisung an Sparkonten",    "sparen",   "#2a78d6", fixkosten=True),
    Category(UMBUCHUNG,                      "intern",   "#c9c8c3", auto_fix=False),
    Category(UNCATEGORIZED,                  "ausgabe", "#9a9a94"),   # Auffang: grau
]

# Reihenfolge der Kategorien in gestapelten Diagrammen (= geprüfte
# Farbnachbarschaft): wie CATEGORIES, nur Bargeld hinter "Sonstiges".
DIAGRAMM_REIHENFOLGE: list[str] = (
    [c.name for c in CATEGORIES if c.name != BARGELD] + [BARGELD])

# Reihenfolge, in der die Stichwort-Regeln geprüft werden: Bargeld zuerst,
# damit eine Abhebung am Automaten im Supermarkt nicht als Einkauf zählt.
REGEL_REIHENFOLGE: list[str] = (
    [BARGELD] + [c.name for c in CATEGORIES if c.name != BARGELD])

# Semantische Farben der Hauptkennzahlen (gleiche validierte Slots).
SERIES_COLORS = {
    "einnahmen": "#1baf7a",
    "ausgaben": "#eb6834",
    "sparen": "#2a78d6",
}

CATEGORY_BY_NAME: dict[str, Category] = {c.name: c for c in CATEGORIES}
CATEGORY_NAMES: list[str] = [c.name for c in CATEGORIES]

# Farbzuordnung für Diagramme. Wird beim Wechsel hell/dunkel an Ort und
# Stelle umgestellt (siehe farben_setzen) – wer COLOR_MAP importiert hat,
# sieht also immer die aktuellen Farben.
COLOR_MAP: dict[str, str] = {c.name: c.farbe for c in CATEGORIES}

# Dunkelmodus: dieselben acht Farbtöne, für die dunkle Fläche (#191919) neu
# abgestuft und geprüft (Helligkeitsband, Farbfehlsichtigkeit, Kontrast ≥ 3:1).
# Bei den Neutraltönen kehrt sich das Verhältnis um: Auf Dunkel muss
# "Sonstiges" heller sein, damit es sich vom roten Nachbarn abhebt.
_DUNKEL = {
    "#2a78d6": "#338ced", "#eb6834": "#e76624", "#1baf7a": "#00a888",
    "#eda100": "#d28e05", "#e87ba4": "#e24d8b", "#008300": "#0aac23",
    "#4a3aa7": "#9887ef", "#e34948": "#eb6263",
    "#9a9a94": "#acaba5", "#5c5b57": "#73726d", "#c9c8c3": "#5a5955",
}
_SERIEN_HELL = dict(SERIES_COLORS)

# Feste Slot-Reihenfolge der kategorialen Palette (für Unterkategorien).
PALETTE_HELL = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100",
                "#e87ba4", "#008300", "#4a3aa7", "#e34948"]
PALETTE: list[str] = list(PALETTE_HELL)
NEUTRAL: list[str] = ["#9a9a94"]           # "Ohne Unterkategorie" / Rest


def farben_setzen(dunkel: bool) -> None:
    """Stellt alle Diagrammfarben auf hell bzw. dunkel um (an Ort und Stelle)."""
    um = (lambda f: _DUNKEL.get(f, f)) if dunkel else (lambda f: f)
    for c in CATEGORIES:
        COLOR_MAP[c.name] = um(c.farbe)
    for k, v in _SERIEN_HELL.items():
        SERIES_COLORS[k] = um(v)
    PALETTE[:] = [um(f) for f in PALETTE_HELL]
    NEUTRAL[:] = [um("#9a9a94")]


def unterkategorie_farben(namen: list[str]) -> dict[str, str]:
    """Farben für die Unterkategorien EINER Kategorie: feste Slots in
    Reihenfolge; ab der neunten (und "Ohne Unterkategorie") neutral grau –
    ein neunter Farbton wäre nicht mehr unterscheidbar."""
    farben, i = {}, 0
    for n in namen:
        if n == "Ohne Unterkategorie" or i >= len(PALETTE):
            farben[n] = NEUTRAL[0]
        else:
            farben[n] = PALETTE[i]
            i += 1
    return farben


def typ_of(category: str) -> str:
    cat = CATEGORY_BY_NAME.get(category)
    return cat.typ if cat else "ausgabe"


def is_income(category: str) -> bool:
    return typ_of(category) == "einnahme"


def is_saving(category: str) -> bool:
    return typ_of(category) == "sparen"


def is_expense(category: str) -> bool:
    return typ_of(category) == "ausgabe"


def is_internal(category: str) -> bool:
    return typ_of(category) == "intern"


def auto_fix(category: str) -> bool:
    """Darf die automatische Fixkosten-Erkennung diese Kategorie vorschlagen?"""
    cat = CATEGORY_BY_NAME.get(category)
    return cat.auto_fix if cat else True
