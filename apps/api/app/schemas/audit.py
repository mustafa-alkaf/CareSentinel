"""Audit trail response schemas."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class AuditEventRead(BaseModel):
    id: UUID
    created_at: datetime
    event_type: str
    action: str
    actor_user_id: UUID | None
    actor_email: str | None
    request_id: str | None
    ip_address: str | None
    status_code: int | None


class AuditEventPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[AuditEventRead]
