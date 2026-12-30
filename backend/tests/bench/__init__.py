"""Smoke-Benchmarks für TextureScaler.

Liegen in einem eigenen Sub-Paket, damit sie sich später getrennt
(z. B. nur in Nightly-Läufen) anhängen lassen, ohne den Discovery-Pfad
der schnellen Unit-Tests zu beeinflussen. Default-Lauf des Projekts
führt sie mit aus (Marker ``bench`` in ``pyproject.toml``).
"""
