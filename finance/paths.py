"""Dateipfade des installierten Programms.

Ein installiertes Windows-Programm darf nicht in seinen eigenen Ordner
schreiben (der liegt unter Programme bzw. %LOCALAPPDATA%\\Programs und wird
bei Updates ersetzt). Daher gilt:

* **Benutzerdaten** (Datenbank, ML-Modell, bearbeitbare Regeln) liegen in
  ``%APPDATA%\\Finance-Tool`` – sie überleben Updates und Deinstallation.
* **Mitgelieferte Dateien** (Standard-Regeln, Symbol) liegen im
  Programmordner bzw. bei der PyInstaller-Fassung im entpackten Bundle.

Für Tests lässt sich der Datenordner über die Umgebungsvariable
``FINANCE_TOOL_DATA`` umlenken.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

APP_NAME = "Finance-Tool"


def resource_dir() -> Path:
    """Ordner mit den mitgelieferten Dateien (config/, assets/)."""
    if getattr(sys, "frozen", False):            # PyInstaller-Programm
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    """Ordner für Benutzerdaten – wird bei Bedarf angelegt."""
    override = os.environ.get("FINANCE_TOOL_DATA")
    if override:
        pfad = Path(override)
    elif sys.platform == "win32":
        basis = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        pfad = Path(basis) / APP_NAME
    elif sys.platform == "darwin":
        pfad = Path.home() / "Library" / "Application Support" / APP_NAME
    else:
        basis = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        pfad = Path(basis) / "finance-tool"
    pfad.mkdir(parents=True, exist_ok=True)
    return pfad


def db_path() -> Path:
    return data_dir() / "finance.db"


def model_path() -> Path:
    return data_dir() / "model.pkl"


def default_rules_path() -> Path:
    return resource_dir() / "config" / "rules.yaml"


def _benutzerdatei(name: str) -> Path:
    """Bearbeitbare Datei im Datenordner.

    Beim ersten Zugriff wird die mitgelieferte Standarddatei aus config/ in
    den Datenordner kopiert – so kann man sie anpassen, ohne dass ein Update
    sie wieder überschreibt.
    """
    ziel = data_dir() / name
    if not ziel.exists():
        quelle = resource_dir() / "config" / name
        if quelle.exists():
            shutil.copyfile(quelle, ziel)
        else:                                     # Notfall: leere Datei
            ziel.write_text("{}\n", encoding="utf-8")
    return ziel


def rules_path() -> Path:
    """Bearbeitbare Stichwort-Regeldatei des Benutzers."""
    return _benutzerdatei("rules.yaml")


def default_unterkategorien_path() -> Path:
    return resource_dir() / "config" / "unterkategorien.yaml"


def unterkategorien_path() -> Path:
    """Bearbeitbare Unterkategorien-Datei des Benutzers."""
    return _benutzerdatei("unterkategorien.yaml")


def icon_path(name: str = "icon.png") -> Path:
    return resource_dir() / "assets" / name
