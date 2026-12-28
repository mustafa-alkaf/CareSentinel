"""The waiting-room queue: a REST snapshot and a WebSocket that signals changes."""

import asyncio
import contextlib
from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from app.api.deps import DbSession, require_roles
from app.core.config import get_settings
from app.core.security import (
    STAFF_ROLES,
    IdentityProviderUnavailableError,
    InvalidTokenError,
    TokenVerifier,
    get_token_verifier,
)
from app.core.time import utc_now
from app.schemas.clinic import QueueResponse
from app.services.audit import AuditRecord, write_audit
from app.services.notifications import queue_notifier
from app.services.presenters import present_queue
from app.services.scheduling import local_date, queue_for_day

router = APIRouter(tags=["queue"])
# WebSockets authenticate with their first message, so they live outside the HTTP router
# (whose bearer-token dependency only applies to HTTP requests).
realtime_router = APIRouter(tags=["queue"])

AUTH_TIMEOUT_SECONDS = 10
CLOSE_UNAUTHORIZED = 4401
CLOSE_FORBIDDEN = 4403


@router.get("/queue", response_model=QueueResponse, dependencies=[Depends(require_roles(*STAFF_ROLES))])
def queue(
    db: DbSession,
    day: Annotated[date | None, Query(alias="date")] = None,
    practitioner_id: UUID | None = None,
) -> QueueResponse:
    day = day or local_date(utc_now())
    rows = queue_for_day(db, day, practitioner_id)
    return QueueResponse(date=day, timezone=get_settings().CLINIC_TIMEZONE, entries=present_queue(db, rows))


@realtime_router.websocket("/queue/events")
async def queue_events(websocket: WebSocket, verifier: Annotated[TokenVerifier, Depends(get_token_verifier)]) -> None:
    """Push ``queue.changed`` signals to staff.

    The access token is sent as the first message (``{"type": "auth", "token": "..."}``)
    rather than in the URL, because URLs end up in server and proxy logs.
    """
    await websocket.accept()
    try:
        message = await asyncio.wait_for(websocket.receive_json(), timeout=AUTH_TIMEOUT_SECONDS)
        token = message.get("token") if isinstance(message, dict) and message.get("type") == "auth" else None
        if not isinstance(token, str):
            raise InvalidTokenError("Missing token")
        principal = await run_in_threadpool(verifier.verify, token)
    except (TimeoutError, InvalidTokenError, IdentityProviderUnavailableError, ValueError):
        await websocket.close(code=CLOSE_UNAUTHORIZED)
        return
    except WebSocketDisconnect:
        return
    if not principal.has_any_role(*STAFF_ROLES):
        await websocket.close(code=CLOSE_FORBIDDEN)
        return

    write_audit(
        websocket.app.state.audit_sink,
        AuditRecord(
            actor_user_id=None,
            action="WS /api/v1/queue/events",
            request_id=f"ws-{id(websocket):x}",
            ip_address=websocket.client.host if websocket.client else None,
            user_agent=websocket.headers.get("user-agent"),
            details={"subject": principal.subject, "roles": sorted(principal.roles)},
            event_type="ws.connect",
        ),
    )
    subscription = queue_notifier.subscribe()
    await websocket.send_json({"type": "ready"})
    receiver = asyncio.ensure_future(websocket.receive_text())
    try:
        while True:
            getter = asyncio.ensure_future(subscription.get())
            done, _ = await asyncio.wait({getter, receiver}, return_when=asyncio.FIRST_COMPLETED)
            if receiver in done:
                getter.cancel()
                receiver.result()  # raises WebSocketDisconnect when the client leaves
                receiver = asyncio.ensure_future(websocket.receive_text())  # ignore client chatter
                continue
            await websocket.send_text(getter.result())
    except WebSocketDisconnect:
        pass
    finally:
        queue_notifier.unsubscribe(subscription)
        receiver.cancel()
        with contextlib.suppress(Exception):
            await websocket.close()
