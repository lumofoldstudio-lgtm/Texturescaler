# Test-Fixtures

Eingecheckte Mini-Bilder, deterministisch aus Code erzeugt — keine
Fremd-Downloads, keine geschützten Dekore.

## Erzeugung

```sh
python scripts/generate_test_fixtures.py
```

Idempotent: gleicher Aufruf produziert bit-identische Outputs (bei
gleicher Pillow-Version). Die Generator-Funktionen liegen in
`backend/tests/_fixture_generators.py` und werden von `conftest.py`
ebenfalls genutzt — die Test-Suite regeneriert die Fixtures pro Session
in einen Tmp-Pfad und ist damit unabhängig vom Stand dieses Verzeichnisses.

## Inhalt

| Datei | Pixel | Format | Zweck |
|---|---|---|---|
| `solid_red_10x10.png` | 10×10 | PNG | Round-Trip / Format-Coverage |
| `solid_red_10x10.tiff` | 10×10 | TIFF | Round-Trip / Format-Coverage |
| `solid_red_10x10.bmp` | 10×10 | BMP | Round-Trip / Format-Coverage |
| `solid_red_10x10.webp` | 10×10 | WEBP (lossless) | Round-Trip / Format-Coverage |
| `gradient_64x64.png` | 64×64 | PNG | Verlauf für lossless/lossy-Vergleich |
| `grayscale_16x16.png` | 16×16 | PNG (Mode `L`) | Single-Channel → RGB-Konvertierung |
| `with_alpha_32x32.png` | 32×32 | RGBA-PNG | Alpha-Komposit-Pfad |
| `exif_rotated_64x32.jpg` | 64×32 roh | JPG | EXIF-Tag 6, lädt visuell als 32×64 |
| `corrupt.jpg` | — | 50 B Müll | Negative-Test → `InvalidImageError` |

Alle Dateien sind höchstens 256 px groß. Die `corrupt.jpg` wird mit Seed 42
erzeugt (`random.Random(42).randbytes(50)`) und ist damit ebenfalls
reproduzierbar.
