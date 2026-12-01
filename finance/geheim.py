"""Geheimnisse (z. B. den privaten Schlüssel für den Bankabruf) geschützt
speichern.

Unter Windows mit der Datenschutz-API des Systems (DPAPI): Die Daten sind an
dein Windows-Benutzerkonto gebunden und lassen sich auf einem anderen Rechner
oder von einem anderen Benutzer nicht entschlüsseln. Auf anderen Systemen
(Entwicklung, Tests) werden sie nur kodiert abgelegt.
"""

from __future__ import annotations

import base64
import sys


def _dpapi(daten: bytes, schuetzen: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    puffer = ctypes.create_string_buffer(daten, len(daten))
    ein = Blob(len(daten), ctypes.cast(puffer, ctypes.POINTER(ctypes.c_char)))
    aus = Blob()
    crypt32 = ctypes.windll.crypt32
    keine_ui = 0x01                                  # CRYPTPROTECT_UI_FORBIDDEN
    if schuetzen:
        ok = crypt32.CryptProtectData(ctypes.byref(ein), "Finance-Tool", None, None,
                                      None, keine_ui, ctypes.byref(aus))
    else:
        ok = crypt32.CryptUnprotectData(ctypes.byref(ein), None, None, None,
                                        None, keine_ui, ctypes.byref(aus))
    if not ok:
        raise OSError("Windows konnte die geschützten Daten nicht verarbeiten.")
    try:
        return ctypes.string_at(aus.pbData, aus.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(aus.pbData)


def schuetzen(daten: bytes) -> str:
    """Bytes → speicherbarer Text (unter Windows verschlüsselt)."""
    if sys.platform == "win32":
        return "dpapi:" + base64.b64encode(_dpapi(daten, True)).decode()
    return "klar:" + base64.b64encode(daten).decode()


def lesen(text: str) -> bytes:
    art, _, inhalt = (text or "").partition(":")
    roh = base64.b64decode(inhalt)
    if art == "dpapi":
        return _dpapi(roh, False)
    if art == "klar":
        return roh
    raise ValueError("Unbekanntes Format der geschützten Daten.")
