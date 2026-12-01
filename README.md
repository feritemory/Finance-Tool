# Finance-Tool

Ein eigenständiges **Windows-Programm** (Windows 10 und neuer), um Einnahmen und
Ausgaben zu **tracken, kategorisieren und visualisieren** – täglich, monatlich
und jährlich – und die monatlichen **Fixkosten** zu ermitteln. Oberfläche im
ruhigen Stil von Notion.

Das Programm wird ganz normal installiert und läuft **vollständig lokal**: kein
Browser, kein Server, keine Internetverbindung nötig. Deine Umsätze verlassen
den Rechner nie.

---

## Installation

1. Installer herunterladen: auf GitHub unter **Actions → Windows-Build →**
   neuester erfolgreicher Lauf **→ Artifacts → Finance-Tool-Setup**.
   (Das ist eine ZIP-Datei; darin liegt `Finance-Tool-Setup-<Version>.exe`.)
2. Installer starten. Es werden **keine Administratorrechte** benötigt.
3. **Windows-SmartScreen:** Da das Programm nicht kostenpflichtig signiert ist,
   meldet Windows beim ersten Start „Der Computer wurde durch Windows
   geschützt“. Auf **Weitere Informationen → Trotzdem ausführen** klicken.
4. Starten über das **Startmenü** oder die **Desktop-Verknüpfung**.

Installiert wird nach `%LOCALAPPDATA%\Programs\Finance-Tool`.
**Deinstallieren:** Windows-Einstellungen → Apps → Finance-Tool.

### Update auf eine neue Version

Einfach den neuen Installer ausführen – **ohne** vorher zu deinstallieren. Deine
Umsätze, Korrekturen, gelernten Händler, Fixkosten-Häkchen, eigenen Konten und
deine Regeldatei bleiben erhalten (sie liegen getrennt vom Programm in
`%APPDATA%\Finance-Tool`). Bringt eine neue Version Änderungen am Datenbestand
mit (z. B. Unterkategorien in 2.2), legt das Programm beim ersten Start
vorher automatisch eine Sicherung an (`finance.db.vor-update-<n>.bak`).

### Daten aus der früheren Version übernehmen

Die frühere (Browser-)Version speicherte alles in `data\finance.db` im
Projektordner. Im Programm: **Einstellungen → Daten → Datenbank übernehmen …**
und diese Datei auswählen. Übernommen werden Umsätze, gelernte Händler-Regeln
und deine Fixkosten-Häkchen; die aktuelle Datenbank wird vorher gesichert.

---

## Bedienung

| Bereich | Inhalt |
|---|---|
| **Übersicht** | **Frei verfügbar** im laufenden Monat, Summen im Zeitraum und **Durchschnitt pro Monat** (Ø Einnahmen, Ø Ausgaben, davon Fixkosten, Ø Sparen – gemittelt nur über vollständige Monate). Einnahmen/Ausgaben/Sparen als Balken nebeneinander, Saldo-Verlauf, Ausgaben je Kategorie (Klick → Unterkategorien), Kategorien im Zeitverlauf. Auflösung täglich / monatlich / jährlich. |
| **Fixkosten** | Wiederkehrende Zahlungen mit Rhythmus (monatlich, vierteljährlich …), umgerechnet auf einen Monatsbetrag; feste Sparbeträge getrennt. |
| **Transaktionen** | Alle Umsätze, durchsuch- und sortierbar. Kategorie und Unterkategorie per Klick ändern, Fixkosten per Häkchen, Buchungen **aufteilen** (Rechtsklick). |
| **Vermögen** | Kontostände von Girokonto, Tagesgeld, Depot & Co., Gesamtvermögen und Verlauf; **automatischer Abruf** von der Bank. |
| **Import** | CSV-/CAMT-Dateien per Drag & Drop oder Dateiauswahl (alternativ: automatischer Abruf, siehe Vermögen). |
| **Einstellungen** | Hell/Dunkel, eigene Konten (z. B. Tagesgeld) hinterlegen, lernendes Modell trainieren, Regeln bearbeiten, Demo-Daten, Export für Excel, Datenbank übernehmen. |

Links in der Seitenleiste filterst du nach **Jahr, Monat, Kategorie und
Unterkategorie** – das gilt für alle Bereiche. Mit **Strg+1 … Strg+6** wechselst
du die Bereiche.

### Frei verfügbar

Oben in der Übersicht steht, wie viel im laufenden Monat noch übrig ist:

> Einnahmen − bisherige Ausgaben − Sparen − noch offene Fixkosten und Sparraten

Ist das Gehalt noch nicht da, rechnet das Programm mit deinem typischen
Monatseinkommen (Median der letzten Monate, *erwartet*). Offen sind
wiederkehrende Zahlungen, die laut ihrem Rhythmus diesen Monat fällig, aber noch
nicht gebucht sind – die Liste lässt sich aufklappen. Dazu der Betrag pro Tag
bis Monatsende. Ist links ein vergangener Monat gewählt, zeigt die Karte, was in
diesem Monat übrig geblieben ist.

### Unterkategorien

Jede Kategorie kann Unterkategorien haben – z. B. *Freizeit → Streaming &
Musik, Kino, Gaming*. Viele werden automatisch zugeordnet; in *Transaktionen*
änderst du sie per Klick oder legst neue an (*+ Neue Unterkategorie …*). Wie bei
den Kategorien merkt sich das Programm deine Wahl für den Händler.
In der Übersicht führt ein Klick auf einen Kategorie-Balken zu deren
Unterkategorien. Die Stichwörter stehen in einer eigenen Datei
(Einstellungen → *Unterkategorien bearbeiten*).

### Buchung aufteilen

Ein Einkauf über 100 € mit 80 € Lebensmitteln und 20 € Drogerie? In
*Transaktionen* Rechtsklick auf die Buchung → **Buchung aufteilen …**. Der erste
Teil erhält automatisch den Rest, die Summe stimmt also immer. Alle Auswertungen
rechnen danach mit den Teilbeträgen.

### Vermögen

Der Bereich **Vermögen** zeigt deine Konten mit Kontostand, das
Gesamtvermögen und seinen Verlauf (jeweils zum Monatsende).

- **Girokonto** – automatisch: Der Consorsbank-Export enthält im Kopf den
  aktuellen Kontostand. Beim Import wird er übernommen und mit deinen Umsätzen
  für jeden Tag zurückgerechnet.
- **Weitere Konten** über *Konto hinzufügen*. Den Stand trägst du entweder von
  Hand ein (*Stand eintragen*, z. B. den aktuellen Depotwert) oder liest ihn aus
  einer Export-Datei (*Aus Datei …*):

| Konto | Export in der App | Was das Programm daraus liest |
|---|---|---|
| **Consorsbank Tagesgeld** | Online-Banking → Tagesgeldkonto → Umsätze → Export als CSV (wie beim Girokonto) | Kontostand aus dem Dateikopf, Verlauf aus den Umsätzen |
| **Revolut** | App → Konto/Tresor wählen → *Kontoauszug* → Format **Excel/CSV** → Zeitraum | Spalte *Balance* (Saldo nach jeder Buchung); bei mehreren Produkten (*Current*, *Savings*) fragt das Programm nach |
| **Trade Republic** | App → Profil → *Kontoauszüge* → **Transaktionsexport** (CSV, seit April 2026) | Buchungsbeträge; den Kontostand am letzten Tag fragt das Programm einmal ab und rechnet zurück. Den Depotwert besser von Hand eintragen. |
| **Andere** | CSV mit Datum und Kontostand (oder Datum und Betrag) | wie oben |

Exportformate der Apps ändern sich gelegentlich. Klappt das Einlesen nicht,
funktioniert *Stand eintragen* immer.

### Automatischer Abruf (Consorsbank, Revolut u. a.)

Kontostände – und beim Girokonto auch die Umsätze – kommen direkt von der Bank,
über die gesetzliche PSD2-Schnittstelle. Das Programm nutzt dafür den
regulierten Dienst **Enable Banking**, der für die private Nutzung mit den
eigenen Konten kostenlos ist. (GoCardless, früher Nordigen, nimmt seit 2025
keine neuen Nutzer mehr an und wurde entfernt.)

**Einmalig einrichten** (Vermögen → Automatischer Abruf → *Einrichten …*):

1. Bei [Enable Banking](https://enablebanking.com/) registrieren und im
   Kontrollzentrum eine Anwendung anlegen (Umgebung *Production*).
2. Als Rücksprungadresse (Redirect URL) `https://localhost/finance-tool`
   eintragen. Der Browser lädt dabei eine Schlüsseldatei (`.pem`) herunter –
   ihr Dateiname ist die Anwendungs-ID.
3. Die Anwendung aktivieren, indem du deine eigenen Konten verknüpfst.
4. Im Programm Anwendungs-ID und Schlüsseldatei angeben. Der Schlüssel wird
   mit der Windows-Datenschutz-API verschlüsselt gespeichert; die Datei im
   Download-Ordner kannst du danach löschen.

**Bank verbinden:** *Bank verbinden …* → Bank wählen → *Im Browser anmelden* →
bei der Bank einloggen und freigeben. Danach landet der Browser auf einer Seite,
die nicht lädt – das ist richtig. Die komplette Adresse aus der Adresszeile
kopieren und im Programm einfügen. Anschließend jedes Bankkonto einem Konto der
Vermögensübersicht zuordnen (gleiche IBAN wird automatisch erkannt).

**Abruf:** *Jetzt abrufen* oder automatisch beim Programmstart, höchstens alle
6 Stunden (Banken erlauben ohne dein Zutun 4 Abrufe pro Tag). Umsätze des
Girokontos werden mit bereits per CSV importierten abgeglichen (Datum +
Betrag), es entsteht nichts doppelt. Vorgemerkte Umsätze kommen erst, wenn sie
gebucht sind.

**Gut zu wissen:**

- Die Freigabe läuft je nach Bank nach 90–180 Tagen ab (gesetzlich
  vorgeschrieben). Das Programm zeigt das Ablaufdatum an; *Erneuern* startet
  die Freigabe neu.
- Echtzeit im strengen Sinn gibt es über PSD2 nicht: Abgerufen wird beim
  Start und auf Knopfdruck.
- **Trade Republic:** Das Depot ist über PSD2 nicht abrufbar, und es gibt keine
  offizielle Schnittstelle. Den Depotwert daher per *Stand eintragen*
  pflegen. (Inoffizielle Zugänge, die die App nachbauen, verstoßen
  vermutlich gegen die AGB und sind bewusst nicht eingebaut.)

### Dunkelmodus

Unter **Einstellungen → Darstellung**: *Hell*, *Dunkel* oder *Wie Windows*.
Die Diagrammfarben sind für den dunklen Hintergrund eigens abgestimmt.

### Kategorien

Ausgaben: Lebensmittel · Auswärts Essen und Trinken · Shoppen · Freizeit ·
Reisen · Wohnkosten inkl. Internet und Handykosten · Sport ·
**Bafög-Rückzahlung** · **Bargeld** · Sonstiges
Einnahmen: Gehalt · Sonstige Einnahmen
Sparen: Überweisung an Sparkonten (Trade Republic & Revolut)
Weder noch: **Umbuchung (eigene Konten)** – siehe unten

Einnahme oder Ausgabe richtet sich nach dem **Vorzeichen**: Eine Erstattung
oder Rückzahlung von Freunden zählt als *Sonstige Einnahme*, nicht als
„negative Ausgabe“.

### Import von der Consorsbank

Im Online-Banking unter **Umsätze** als CSV exportieren und im Bereich
**Import** hineinziehen. Das Programm ist auf die Eigenheiten dieses Exports
abgestimmt:

- Der Vorspann (Kontoinformationen, Kontostand) wird übersprungen.
- **Vorgemerkte** Umsätze werden erst übernommen, wenn sie endgültig gebucht sind.
- **Duplikate** werden erkannt – überlappende Zeiträume kannst du gefahrlos laden.
- Daueraufträge an **Trade Republic** und **Revolut** werden über die BIC
  erkannt, auch wenn im Text nur „Dauerauftrag“ steht.
- Durch Zeilenumbruch zerrissene Wörter („Urban Sp orts“) werden zusammengesetzt.

### Bargeld

Abhebungen am Geldautomaten landen in der Kategorie **Bargeld** – erkannt am
Automatenbetreiber im Empfänger oder Verwendungszweck („TRANSACT …“,
„Sparkasse“, „Volksbank“, „Geldautomat“). Bargeld zählt als Ausgabe, wird aber
nie automatisch als Fixkosten vorgeschlagen. Wird etwas falsch erkannt, die
Kategorie unter *Transaktionen* ändern – das Programm merkt es sich.

### Eigene Konten (z. B. Tagesgeld)

Überweisungen zwischen deinen eigenen Konten sind weder Einnahme noch Ausgabe.
Unter **Einstellungen → Eigene Konten** die IBAN eintragen und auf **Konto
hinzufügen** klicken: Alle bisherigen und künftigen Buchungen von und an dieses
Konto werden zur *Umbuchung (eigene Konten)* und tauchen in keiner Summe und
keinem Diagramm auf. Die IBAN wird nur lokal gespeichert. *Entfernen* macht das
rückgängig.

(Trade Republic und Revolut bleiben davon unberührt und zählen weiterhin als
*Sparen*.)

### Kategorisierung, die mitlernt

Die Zuordnung läuft in drei Stufen (nach den eigenen Konten, die immer
Vorrang haben): **1.** deine eigenen Korrekturen →
**2.** Stichwort-Regeln → **3.** ein lokales Lernmodell (nur bei hoher
Sicherheit). Änderst du unter *Transaktionen* eine Kategorie, merkt sich das
Programm den Händler und ordnet **alle weiteren und künftigen** Buchungen
genauso ein. Unter *Einstellungen* trainierst du das Lernmodell neu – je mehr
du korrigierst, desto besser wird es.

Die Stichwort-Regeln lassen sich unter **Einstellungen → Regeldatei
bearbeiten** im Editor anpassen.

### Fixkosten

Erkannt werden Empfänger mit wiederkehrendem, konstantem Betrag; häufig
besuchte Händler (Supermärkte) werden bewusst ausgeschlossen. Zahlungen, die
nur alle paar Monate anfallen (z. B. die BAföG-Rückzahlung), werden auf einen
Monatsbetrag umgerechnet. Stimmt etwas nicht, setzt oder entfernst du unter
*Transaktionen* das Häkchen **Fixkosten** – das gilt für alle Buchungen dieses
Empfängers und übersteuert die Automatik dauerhaft.

---

## Wo liegen meine Daten?

In `%APPDATA%\Finance-Tool` (Einstellungen → *Datenordner öffnen*):

| Datei | Inhalt |
|---|---|
| `finance.db` | alle Umsätze, gelernte Regeln, Fixkosten-Entscheidungen, eigene Konten, Aufteilungen, Kontostände, Einstellungen |
| `rules.yaml` | deine Stichwort-Regeln (bearbeitbar) |
| `unterkategorien.yaml` | Unterkategorien mit Stichwörtern (bearbeitbar) |
| `model.pkl` | das trainierte Lernmodell |

Der Ordner bleibt bei Updates und Deinstallation erhalten. Zum Sichern genügt
es, ihn zu kopieren.

---

## Für Entwickler

```bash
python -m venv .venv && .venv\Scripts\activate      # Windows
pip install -r requirements-build.txt
python Finance-Tool.pyw                               # Programm aus dem Quellcode starten
python -m pytest tests                                # Tests
```

**Installer selbst bauen** (Windows, mit [Inno Setup 6](https://jrsoftware.org/isdl.php)):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
```

Das Skript führt die Tests aus, baut das Programm mit PyInstaller, startet die
fertige `.exe` im **Selbsttest** (`Finance-Tool.exe --selbsttest bericht.txt`)
und erzeugt `dist\Finance-Tool-Setup-<Version>.exe`. Dieselben Schritte laufen
bei jedem Push automatisch auf GitHub (`.github/workflows/windows-build.yml`).

```
Finance-Tool/
├── Finance-Tool.pyw          # Startdatei
├── finance/
│   ├── gui/                  # Oberfläche (PySide6/Qt)
│   │   ├── app.py            # Programmstart, Selbsttest
│   │   ├── hauptfenster.py   # Seitenleiste, Navigation, Filter
│   │   ├── seiten/           # Übersicht, Fixkosten, Transaktionen, Vermögen, Import, Einstellungen
│   │   ├── charts.py         # Diagramme (QPainter)
│   │   ├── theme.py          # Notion-Design (Farben, Schrift, Stylesheet)
│   │   └── widgets.py        # Kacheln, Karten, Umschalter, Hintergrund-Aufträge
│   ├── service.py            # Anwendungslogik zwischen Oberfläche und Kern
│   ├── importer.py           # CSV-/CAMT-Import (Consorsbank)
│   ├── categorize.py         # Regeln + gelernte Händler + Lernmodell
│   ├── analytics.py          # Auswertungen, Fixkosten-Erkennung
│   ├── storage.py            # SQLite-Datenbank (inkl. Migration bei Updates)
│   ├── bankabruf.py          # automatischer Abruf (Ablauf, Zuordnung, Abgleich)
│   ├── banking/enablebanking.py  # PSD2-Schnittstelle von Enable Banking
│   ├── geheim.py             # Schlüssel verschlüsselt speichern (Windows DPAPI)
│   ├── iban.py               # IBAN prüfen und formatieren
│   ├── unterkategorien.py    # Unterkategorien zuordnen
│   ├── vermoegen.py          # Konten, Kontostände, Datei-Import
│   ├── ml.py                 # lokales Lernmodell (scikit-learn)
│   └── paths.py              # Speicherorte (%APPDATA%, Programmdateien)
├── config/                   # mitgelieferte Regeln und Unterkategorien
├── assets/                   # Programmsymbol
├── packaging/                # PyInstaller-Bauanleitung, Installer-Skript
├── scripts/build_windows.ps1 # kompletter Windows-Build
└── tests/                    # Tests (Kern, Service, Oberfläche)
```
