"""Read access to the audit trail for clinic administrators."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import require_roles
from app.core.security import Role
from app.db.session import get_db
from app.models.audit import AuditEvent
from app.models.clinical import EmergencyAccessGrant
from app.models.identity import User
from app.schemas.audit import AuditEventPage, AuditEventRead
from app.schemas.clinical import EmergencyAccessRead
from app.services.emergency_access import present_grants

router = APIRouter(tags=["governance"], dependencies=[Depends(require_roles(Role.CLINIC_ADMIN))])


@router.get("/audit-events", response_model=AuditEventPage)
def list_audit_events(
    db: Annotated[Session, Depends(get_db)],
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> AuditEventPage:
    """Newest first. Reading the audit trail is itself audited."""
    total = db.scalar(select(func.count()).select_from(AuditEvent)) or 0
    rows = db.execute(
        select(AuditEvent, User.email)
        .outerjoin(User, User.id == AuditEvent.actor_user_id)
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id)
        .limit(limit)
        .offset(offset)
    ).all()
    items = []
    for event, email in rows:
        status_code = event.details_json.get("status_code")
        items.append(
            AuditEventRead(
                id=event.id,
                created_at=event.created_at,
                event_type=event.event_type,
                action=event.action,
                actor_user_id=event.actor_user_id,
                actor_email=email,
                request_id=event.request_id,
                ip_address=event.ip_address,
                status_code=status_code if isinstance(status_code, int) else None,
            )
        )
    return AuditEventPage(total=total, limit=limit, offset=offset, items=items)


@router.get("/audit/emergency-access", response_model=list[EmergencyAccessRead])
def list_emergency_access(
    db: Annotated[Session, Depends(get_db)], limit: int = Query(100, ge=1, le=500)
) -> list[EmergencyAccessRead]:
    """Every 'break the glass' access, newest first, with the reason the clinician gave."""
    grants = db.scalars(
        select(EmergencyAccessGrant).order_by(EmergencyAccessGrant.granted_at.desc()).limit(limit)
    ).all()
    return present_grants(db, grants)
