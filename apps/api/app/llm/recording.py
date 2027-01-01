"""Writing call records to the database.

Kept apart from the gateway so that the gateway knows nothing about SQLAlchemy: a script, an
experiment or a test can use the gateway with no database at all, and the clinic's request
handlers get the persistent log by passing this recorder in.
"""

import logging
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.llm.types import CallRecord
from app.models.governance import LlmCall

logger = logging.getLogger(__name__)

#: Prompts and answers are kept to this many characters. A long one is long because a record or a
#: retrieved passage was quoted into it, and the tail adds nothing a reviewer needs.
TEXT_LIMIT = 4000


@dataclass(frozen=True, slots=True)
class DatabaseRecorder:
    """Appends each call to `llm_calls`, in a transaction of its own.

    Its own, not the caller's, for two reasons learned the hard way. A record written into the
    caller's transaction is thrown away whenever that transaction is rolled back — which is every
    request that only reads, so four of the five assistant features were recording nothing at all.
    And a record merely flushed leaves a write open for the rest of the request: on SQLite, which
    has one writer, that blocked the audit event the request itself writes at the end, and the
    two waited for each other until the busy timeout.

    What a model was asked and answered is an audit record (ADR 0014). It belongs in the log
    because the call happened, not because the work around it succeeded.
    """

    sessions: "sessionmaker[Session]"
    request_id: str | None = None

    def record(self, record: CallRecord) -> None:
        with self.sessions() as session:
            session.add(self._row(record))
            session.commit()

    def _row(self, record: CallRecord) -> LlmCall:
        return LlmCall(
            task=record.task.value,
            model=record.model,
            backend=record.backend,
            succeeded=record.succeeded,
            duration_ms=record.duration_ms,
            attempts=record.attempts,
            prompt_tokens=record.prompt_tokens,
            completion_tokens=record.completion_tokens,
            prompt_redacted=_clipped(record.prompt_redacted),
            output_redacted=_clipped(record.output_redacted),
            error_code=record.error_code,
            error_detail=_clipped(record.error_detail),
            request_id=self.request_id,
            metadata_json=dict(record.metadata),
        )


def _clipped(text: str | None) -> str | None:
    if not text:
        return None
    if len(text) <= TEXT_LIMIT:
        return text
    return f"{text[:TEXT_LIMIT]}… [{len(text) - TEXT_LIMIT} more characters]"


@dataclass(frozen=True, slots=True)
class TaskStats:
    """How one task has been behaving: the figures the assistant's status screen reports."""

    task: str
    calls: int
    failures: int
    median_ms: float
    slowest_ms: float
    models: tuple[str, ...]
    stubbed: int

    @property
    def failure_rate(self) -> float:
        return self.failures / self.calls if self.calls else 0.0


def task_stats(db: Session, *, limit_per_task: int = 200) -> list[TaskStats]:
    """Recent behaviour per task, newest calls first.

    The median comes from Python rather than SQL so the figures are identical on SQLite and
    PostgreSQL; with a few hundred rows per task that costs nothing, and the tests run on SQLite.
    """
    tasks = [row[0] for row in db.execute(select(LlmCall.task).distinct().order_by(LlmCall.task))]
    stats = []
    for name in tasks:
        rows = list(
            db.execute(
                select(LlmCall.duration_ms, LlmCall.succeeded, LlmCall.model, LlmCall.backend)
                .where(LlmCall.task == name)
                .order_by(LlmCall.created_at.desc())
                .limit(limit_per_task)
            )
        )
        durations = sorted(float(row[0]) for row in rows)
        middle = len(durations) // 2
        median = (
            0.0
            if not durations
            else durations[middle]
            if len(durations) % 2
            else (durations[middle - 1] + durations[middle]) / 2
        )
        stats.append(
            TaskStats(
                task=name,
                calls=len(rows),
                failures=sum(1 for row in rows if not row[1]),
                median_ms=median,
                slowest_ms=durations[-1] if durations else 0.0,
                models=tuple(sorted({str(row[2]) for row in rows})),
                stubbed=sum(1 for row in rows if row[3] == "stub"),
            )
        )
    return stats


def call_count(db: Session) -> int:
    """How many calls have been logged. Used by the tests and the status screen."""
    return int(db.scalar(select(func.count()).select_from(LlmCall)) or 0)
