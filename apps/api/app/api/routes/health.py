"""Service and database readiness endpoint."""

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app import __version__
from app.core.config import get_settings
from app.db.health import database_is_ready
from app.db.session import get_db
from app.schemas.health import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health(db: Session = Depends(get_db)) -> HealthResponse | JSONResponse:
    """Report readiness without exposing internal database errors."""
    settings = get_settings()
    if not database_is_ready(db):
        return JSONResponse(
            status_code=503,
            content={
                "status": "unavailable",
                "service": settings.APP_NAME,
                "database": "unavailable",
                "version": __version__,
            },
        )
    return HealthResponse(status="ok", service=settings.APP_NAME, database="connected", version=__version__)
