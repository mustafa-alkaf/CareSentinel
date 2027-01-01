"""Outbreak signals: what a named detector said about one day, kept as said.

Revision ID: a7c9e1f3b5d2
Revises: f1b3d5a7c9e2
Create Date: 2027-01-01
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a7c9e1f3b5d2"
down_revision: str | None = "f1b3d5a7c9e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "outbreak_signals",
        # The day the alarm is about, which is not the day it was raised.
        sa.Column("occurred_on", sa.Date(), nullable=False),
        sa.Column("syndrome", sa.String(length=60), nullable=False),
        # triage, encounter, or all for both together.
        sa.Column("stream", sa.String(length=20), nullable=False),
        sa.Column("detector", sa.String(length=20), nullable=False),
        sa.Column("observed", sa.Integer(), nullable=False),
        sa.Column("expected", sa.Float(), nullable=False),
        sa.Column("threshold", sa.Float(), nullable=False),
        sa.Column("statistic", sa.Float(), nullable=False),
        # The parameters it ran with. An alarm without them cannot be reproduced, and an alarm
        # that cannot be reproduced is an anecdote.
        sa.Column("parameters", sa.String(length=200), nullable=False),
        sa.Column("definitions_version", sa.String(length=40), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_outbreak_signals")),
        sa.UniqueConstraint(
            "occurred_on",
            "syndrome",
            "stream",
            "detector",
            name="uq_outbreak_signals_day_syndrome_stream_detector",
        ),
    )
    op.create_index(op.f("ix_outbreak_signals_occurred_on"), "outbreak_signals", ["occurred_on"])
    op.create_index("ix_outbreak_signals_syndrome_day", "outbreak_signals", ["syndrome", "occurred_on"])


def downgrade() -> None:
    op.drop_index("ix_outbreak_signals_syndrome_day", table_name="outbreak_signals")
    op.drop_index(op.f("ix_outbreak_signals_occurred_on"), table_name="outbreak_signals")
    op.drop_table("outbreak_signals")
