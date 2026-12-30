# Quilting-Goldens

SHA-256-Hashes der Quilt-Outputs für die fünf synthetischen Test-Samples
aus [`../../fixtures/quilt_samples/`](../../fixtures/quilt_samples/),
gerechnet mit drei Seeds (1, 42, 1337) — insgesamt 15 Hashes pro
Algorithmus-Version.

Die Datei [`hashes.json`](hashes.json) ist die einzige eingecheckte
Goldens-Quelle. Bilder werden bewusst **nicht** im Repo abgelegt.

## Format

```json
{
  "<sample_name>": {
    "seed_<int>": "<sha256-hex>"
  }
}
```

Pretty-Printed, alphabetisch sortiert. Diff in PRs zeigt damit klar,
welche Samples/Seeds sich geändert haben.

## Wann neu erzeugen?

Nur wenn der Algorithmus sich **bewusst** ändert (Min-Cut-Variante,
Patch-Selection-Heuristik, Default-Parameter). In dem Fall:

```bash
python -m scripts.regenerate_quilt_goldens
```

Das Skript überschreibt `hashes.json` und schreibt neue Hashes für
alle 5×3 Kombinationen. Anschließend `pytest -q` laufen lassen — wenn
`test_quilting_golden.py` nach Regenerierung **immer noch** rot ist,
ist die Pipeline nicht-deterministisch und das gehört reportiert,
**nicht** mit weiteren Regenerierungen überpinselt.

**Niemals** von Hand editieren.

## Voraussetzungen

`backend/tests/fixtures/quilt_samples/*.png` müssen existieren. Falls
nicht: `python -m scripts.generate_quilt_test_samples` aufrufen.
