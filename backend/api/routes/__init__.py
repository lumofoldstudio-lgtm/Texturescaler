"""HTTP-Endpoint-Module der API-Schicht.

Ein Modul pro Endpoint-Gruppe, jedes exportiert einen :class:`fastapi.APIRouter`.
Mount-Punkt liegt zentral in :mod:`backend.main`. Bewusst klein
gehalten — Algorithmus-Logik gehört nicht hier rein, sondern in
:mod:`backend.core`.
"""
