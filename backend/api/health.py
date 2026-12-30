"""Health-Endpoint — Selbstauskunft des Backends.

Liefert ausschließlich Paket-Version und Status. Importiert **nichts** aus ``backend.core`` — der
Endpoint bezeugt nur, dass der HTTP-Layer lebt; die Pipeline wird erstmals von außen erreichbar.
"""

from importlib.metadata import PackageNotFoundError, version

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter()


class HealthResponse(BaseModel):
    version: str
    status: str


@router.get("/health", response_model=HealthResponse)
async def get_health() -> HealthResponse:
    try:
        pkg_version = version("texturescaler")
    except PackageNotFoundError:
        # Editable-Install ohne Metadata oder reines Repo-Run — Fallback, damit der Endpoint
        # trotzdem antwortet (Smoke-Tests gegen die PyInstaller-Binary brauchen das nicht, aber der
        # Fallback macht den Endpoint robust gegen Test-Setups).
        pkg_version = "0.0.0+unknown"
    return HealthResponse(version=pkg_version, status="ok")
