"""Public, non-sensitive platform metadata."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import __version__
from app.api.modules import enabled_modules
from app.core.config import get_settings
from app.db.session import get_db
from app.ml.safety import DISCLAIMER_VERSION, SAFETY_MESSAGES
from app.models.clinical_knowledge import Condition, MedicationKnowledge, Symptom
from app.models.governance import DatasetVersion, ModelVersion
from app.schemas.platform import PlatformResponse, PlatformStats

router = APIRouter(tags=["platform"])


@router.get("/platform", response_model=PlatformResponse)
def platform(request: Request, db: Annotated[Session, Depends(get_db)]) -> PlatformResponse:
    settings = get_settings()
    model = db.scalar(
        select(ModelVersion).where(ModelVersion.is_active.is_(True)).order_by(ModelVersion.created_at.desc())
    )
    dataset = db.scalar(
        select(DatasetVersion).where(DatasetVersion.is_active.is_(True)).order_by(DatasetVersion.created_at.desc())
    )
    return PlatformResponse(
        application_name=settings.APP_NAME,
        api_version=__version__,
        environment=settings.APP_ENV,
        enabled_modules=enabled_modules(request.app),
        clinic_timezone=settings.CLINIC_TIMEZONE,
        model={"name": model.name if model else "Baseline SVC", "version": model.version if model else "unregistered"},
        dataset={
            "name": dataset.name if dataset else "Symptom CSV catalog",
            "version": dataset.version if dataset else "unregistered",
        },
        disclaimer={"version": DISCLAIMER_VERSION, "summary": SAFETY_MESSAGES[0]},
        statistics=PlatformStats(
            symptoms=db.scalar(select(func.count()).select_from(Symptom)) or 0,
            conditions=db.scalar(select(func.count()).select_from(Condition)) or 0,
            medications=db.scalar(select(func.count()).select_from(MedicationKnowledge)) or 0,
        ),
    )
