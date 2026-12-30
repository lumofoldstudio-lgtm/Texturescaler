"""Pragmatische Defaults-Insel für die CLI.

Hält die Default-Werte aller CLI-Flags an genau einer Stelle, damit weder ``argparse`` noch
``validate_args`` magische Konstanten verstreuen. Bewusst **keine** persistente Konfiguration —
Settings-UI und JSON-Persistenz sind Thema.

Validierung der Werte (positiv, in-range) liegt absichtlich nicht hier,
sondern in :func:`backend.cli.scale_texture.validate_args`. Defaults
müssen lediglich konsistent **sein**, sie werden nicht zur Laufzeit
gegen User-Input geprüft.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CliDefaults:
    """Default-Werte für die CLIs.

    Frozen, damit Tests und Helper sich darauf verlassen können, dass die Singleton-Instanz nicht
    mutiert wurde. ``upscale_mode`` gehört in dieselbe Insel.
    """

    dpi: int = 300
    seed: int = 0
    patch_cm: float = 6.0
    tolerance: float = 0.1
    num_candidates: int = 50
    output_format: str = "png"
    upscale_mode: str = "lanczos"


DEFAULTS = CliDefaults()
"""Singleton-Instanz, von der CLI und Tests die Werte lesen."""
