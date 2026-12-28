"""Append-only audit trail of authenticated API access.

Every request made with a valid access token is recorded: who (local user id and
roles), what (method and route template, never the query string, which may hold
health information), when, from where, the outcome, and the request id that ties
the event to logs and traces.
"""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from app.db.session import SessionLocal
from app.models.audit import AuditEvent

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AuditRecord:
    actor_user_id: uuid.UUID | None
    action: str
    request_id: str
    ip_address: str | None
    user_agent: str | None
    details: dict[str, object] = field(default_factory=dict)
    event_type: str = "api.access"


AuditSink = Callable[[AuditRecord], None]


def database_sink(record: AuditRecord) -> None:
    """Persist one audit record in its own transaction, independent of the request's session."""
    with SessionLocal() as session:
        session.add(
            AuditEvent(
                actor_user_id=record.actor_user_id,
                event_type=record.event_type,
                action=record.action,
                request_id=record.request_id,
                ip_address=record.ip_address,
                user_agent=record.user_agent[:512] if record.user_agent else None,
                details_json=record.details,
            )
        )
        session.commit()


def write_audit(sink: AuditSink, record: AuditRecord) -> None:
    try:
        sink(record)
    except Exception:
        # Never expose audit failures to the caller, but make them highly visible to operators.
        logger.exception("audit_write_failed", extra={"request_id": record.request_id, "action": record.action})
