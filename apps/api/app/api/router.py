"""Top-level API router composition."""

from fastapi import APIRouter, Depends

from app.api.deps import get_optional_principal
from app.api.routes.appointments import router as appointments_router
from app.api.routes.assessments import router as assessments_router
from app.api.routes.assistant import router as assistant_router
from app.api.routes.audit import router as audit_router
from app.api.routes.catalog import router as catalog_router
from app.api.routes.clinical_record import router as clinical_record_router
from app.api.routes.directory import router as directory_router
from app.api.routes.encounters import router as encounters_router
from app.api.routes.health import router as health_router
from app.api.routes.identity import router as identity_router
from app.api.routes.interview import router as interview_router
from app.api.routes.labs import router as labs_router
from app.api.routes.labs import terminology as lab_terminology_router
from app.api.routes.patients import router as patients_router
from app.api.routes.platform import router as platform_router
from app.api.routes.queue import realtime_router
from app.api.routes.queue import router as queue_router
from app.api.routes.surveillance import router as surveillance_router
from app.api.routes.terminology import router as terminology_router

# Every API request with a bearer token is authenticated (and audited); invalid tokens are always rejected.
api_router = APIRouter(dependencies=[Depends(get_optional_principal)])
api_router.include_router(health_router)
api_router.include_router(identity_router)
api_router.include_router(platform_router)
api_router.include_router(catalog_router)
api_router.include_router(assessments_router)
api_router.include_router(audit_router)
api_router.include_router(patients_router)
api_router.include_router(clinical_record_router)
api_router.include_router(encounters_router)
api_router.include_router(terminology_router)
api_router.include_router(lab_terminology_router)
api_router.include_router(labs_router)
api_router.include_router(directory_router)
api_router.include_router(appointments_router)
api_router.include_router(queue_router)
api_router.include_router(assistant_router)
api_router.include_router(interview_router)
api_router.include_router(surveillance_router)

__all__ = ["api_router", "realtime_router"]
