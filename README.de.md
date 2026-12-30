# TextureScaler

[English](README.md) · **Deutsch**

![Aus einem 60 × 60 cm großen Granitmuster wird eine Fläche von 360 × 80 cm](docs/images/hero.jpg)

TextureScaler ist ein Windows-Programm, das aus kleinen Materialmustern große
Texturen macht. Du gibst den Scan eines 60 × 60 cm großen Musters und das
gewünschte Maß vor, zum Beispiel eine Arbeitsplatte mit 360 × 80 cm. Die Körnung
behält ihre echte Größe, und deine Bilder bleiben auf deinem Rechner.

## Für wen es gedacht ist

- **Visualisierung und Grafik:** Kacheln nahtlos machen, große Flächen erzeugen,
  Scans ausrichten und zuschneiden.
- **Texturbibliotheken:** ähnliche und doppelte Bilder in einem Ordner finden und
  die Messwerte selbst auswerten.
- **Entwicklung:** Image Quilting in Python, Kommandozeile und lokale HTTP-API.

## Einfach wiederholt oder gequiltet

Dasselbe Muster, einfach nebeneinandergelegt:

![Einfache Wiederholung mit sichtbaren Kachelkanten](docs/images/compare-tiled.jpg)

Mit TextureScaler erzeugt:

![Gequiltete Fläche ohne Kachelkanten](docs/images/compare-quilted.jpg)

Image Quilting nimmt überlappende Stücke aus dem Muster und fügt sie entlang der
unauffälligsten Schnittlinie zusammen. Das Verfahren haben Efros und Freeman 2001
veröffentlicht. Gleiches Muster, gleiche Einstellungen und gleicher Seed ergeben
das gleiche Bild, ein neuer Seed ergibt eine neue Variante.

## Was die App kann

### Große Fläche erzeugen: „Generieren (Q)“

Maße des Musters und Zielmaß eingeben, dann generieren.

![Muster laden, Maße eingeben, generieren](docs/images/demo.gif)

### Bestand durchsuchen: „Bibliothek“

Ordner öffnen, eine Textur wählen und die übrigen nach Ähnlichkeit sortieren. Du
kannst hier auch Duplikate finden sowie Bilder drehen, spiegeln, zuschneiden und
Ecken füllen.

![Ähnlichkeitssuche mit einem dunklen Eichenfurnier](docs/images/library.jpg)

### Kacheln anordnen: „Kacheln (Q)“ und „Kacheln (KI)“

Jede Kachel im Raster einzeln drehen, spiegeln und zoomen. Die Nähte schließt
Quilting (Q) oder ein KI-Modell (KI).

![Raster mit gespiegelten Kacheln](docs/images/tiles.jpg)

### Eine Kachel nahtlos machen: „Nahtlos (KI)“

Foto zuschneiden, und das KI-Modell bessert die Kanten aus. Die 2 × 2-Vorschau
zeigt, ob sich die Kachel sauber wiederholt.

![Nahtlose Marmorkachel in der 2 × 2-Vorschau](docs/images/seamless.jpg)

## Texturen analysieren

TextureScaler speichert zu jedem Bild einen Wahrnehmungs-Hash (pHash) und vier
Strukturwerte aus der Grauwertematrix (GLCM):

| Wert | Hoch, wenn |
|---|---|
| Kontrast | sich benachbarte Pixel stark unterscheiden |
| Energie | das Muster sehr gleichmäßig ist |
| Homogenität | benachbarte Pixel ähnlich sind |
| Korrelation | sich die Helligkeit allmählich und vorhersehbar ändert |

Beides arbeitet mit Graustufen. Der Ähnlichkeitswert vergleicht also die Struktur,
**nicht die Farbe**. Er hilft beim Sortieren und sagt nichts über die Qualität aus.

```powershell
python -m backend.cli.index_folder --folder texturen
python -m backend.cli.find_similar --query neu.jpg --folder texturen --top 10
```

Die Werte stehen danach in `_textureindex.json` im selben Ordner. So wird daraus
eine Tabelle für Excel oder andere Programme:

```python
import csv
import json

with open("texturen/_textureindex.json", encoding="utf-8") as f:
    entries = json.load(f)["entries"]

# Semikolon und Dezimalkomma, damit ein deutsches Excel die Zahlen erkennt
with open("texturen.csv", "w", newline="", encoding="utf-8-sig") as f:
    table = csv.writer(f, delimiter=";")
    table.writerow(["Datei", "Kontrast", "Energie", "Homogenität", "Korrelation"])
    for name, entry in entries.items():
        values = [str(v).replace(".", ",") for v in entry["fingerprint"]["glcm"]]
        table.writerow([name, *values])
```

Die Indexdatei enthält auch den vollständigen Pfad des Ordners. Denk daran, bevor
du sie weitergibst.

## Grenzen

- **Die Schärfe kommt aus dem Muster.** Erzeugte Flächen behalten seine
  Pixeldichte. Ein kleines oder unscharfes Foto bleibt klein oder unscharf.
- **Auffällige Details können sich wiederholen.** Am besten gelingen Granit, Beton
  und andere feine Strukturen. Starke Adern und einzelne Flecken tauchen
  möglicherweise mehrfach auf.
- „Nahtlos (KI)“ rechnet intern mit 512 × 512 px und skaliert das Ergebnis wieder
  hoch. Bei größeren Ausschnitten gehen dabei feine Details verloren.
- Kachelraster sind auf 4096 px begrenzt.
- Wie groß eine Fläche werden kann, hängt vom Arbeitsspeicher ab. Passt sie nicht,
  schlägt die App ein kleineres Maß vor.
- Farbprofile (ICC) werden nicht umgerechnet, Bilder gelten als sRGB. Transparente
  Flächen werden weiß.
- Hochskalieren und Stapelverarbeitung gibt es nur auf der Kommandozeile.

## Installation

1. Lade die `.msi`-Datei aus dem [neuesten Release](../../releases/latest) herunter.
2. Öffne sie und folge den Schritten. Du brauchst Windows 10 oder 11 (64 Bit) und
   mindestens 8 GB RAM.

Der Installer ist nicht signiert, deshalb warnt Windows möglicherweise vor dem
Start. Auf der Release-Seite steht die SHA-256-Prüfsumme. Du kannst sie in
PowerShell mit `Get-FileHash <Datei>` vergleichen.

Die KI-Funktionen nutzen das Modell LaMa (rund 200 MB). Die App lädt es beim ersten
Gebrauch einer dieser Funktionen von Hugging Face und kontrolliert es per
Prüfsumme. Danach läuft alles offline. Die mit (Q) markierten Funktionen brauchen
es nicht.

### Aus dem Quellcode

Du brauchst:

- Windows 10 oder 11 und mindestens 8 GB RAM
- Python 3.12
- Node.js 24 ab 24.15 oder 22 ab 22.22.2
- Rust ab 1.94 und die
  [Tauri-Voraussetzungen](https://tauri.app/start/prerequisites/)

```powershell
git clone https://github.com/lumofoldstudio-lgtm/texturescaler.git
cd texturescaler

python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --require-hashes -r requirements/dev.txt
python -m pip install --no-deps -e .

npm ci
```

Im ersten Terminal das Backend starten:

```powershell
python -m backend.main --port 8000
```

Im zweiten Terminal die App starten:

```powershell
npm run tauri dev
```

> **Der Entwicklungsmodus läuft ohne Sitzungsschlüssel.** So gestartet ist das
> Backend nur auf deinem eigenen Rechner erreichbar. Dort kann aber jedes Programm
> die API benutzen und darüber Dateien lesen oder schreiben. Beende das Backend,
> wenn du fertig bist. Die gebaute App erzeugt bei jedem Start einen neuen
> Schlüssel und lehnt Anfragen ohne ihn ab.

Das KI-Modell lässt sich auch vorab laden:

```powershell
python -m backend.cli.model_download
```

## Entwickeln

| Zweck | Befehl |
|---|---|
| Python-Tests | `pytest` |
| Python-Lint und Schichtregeln | `ruff check backend`, `lint-imports` |
| Frontend-Tests und Lint | `npm test`, `npm run lint` |
| Rust, in `src-tauri` | `cargo test`, `cargo clippy` |
| Backend für den Installer bauen | `powershell -ExecutionPolicy Bypass -File scripts/build_backend_sidecar.ps1` |
| Installer bauen (nicht signiert) | `npm run tauri build` |

Aufbau: `backend/core` enthält die Algorithmen und weiß nichts von HTTP,
`backend/api` und `backend/cli` bauen darauf auf, und die Oberfläche in `src` nutzt
nur die API. `import-linter` und ESLint setzen diese Schichten durch. `src-tauri`
startet das Backend und öffnet die nativen Dialoge.

Wie man Schwachstellen meldet, steht in [SECURITY.md](SECURITY.md).

## Lizenz

Copyright (C) 2026 Tom

TextureScaler wird in seinem aktuellen Entwicklungsstand als freie Software unter der GNU AGPL-3.0 veröffentlicht.

Individuelle Anpassungen, Erweiterungen, kommerzielle Sonderlizenzen und die Integration in bestehende Softwarelösungen sind auf Anfrage möglich.

Eine zukünftige Weiterentwicklung und deren Lizenzierung bleiben vorbehalten.

Kontakt für Anfragen: [GitHub-Issues](../../issues). Issues sind öffentlich, bitte dort
keine vertraulichen Angaben machen.

Lizenzkennung: `AGPL-3.0-only`. Der vollständige Text steht in [LICENSE](LICENSE).

Mitgelieferte Fremdsoftware und ihre Lizenztexte stehen in
[THIRD_PARTY_LICENSES.txt](src-tauri/resources/THIRD_PARTY_LICENSES.txt). Das
LaMa-Modell ([Carve/LaMa-ONNX](https://huggingface.co/Carve/LaMa-ONNX)) steht unter
Apache-2.0. Die Texturen auf den Bildern stammen von
[Poly Haven](https://polyhaven.com/) (CC0), siehe
[docs/images/SOURCES.md](docs/images/SOURCES.md).
