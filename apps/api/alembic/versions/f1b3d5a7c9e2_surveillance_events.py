"""Surveillance events: presentations counted by syndrome, with no way back to the patient.

Revision ID: f1b3d5a7c9e2
Revises: e8a1c3d5f7b9
Create Date: 2027-01-01
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f1b3d5a7c9e2"
down_revision: str | None = "e8a1c3d5f7b9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "surveillance_events",
        # A date, not a timestamp: the hour somebody arrived narrows a day's count to a person.
        sa.Column("occurred_on", sa.Date(), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        # A keyed hash of the visit or assessment, so the same one is counted once. There is no
        # patient id, encounter id, date of birth or address in this table by design, and nothing
        # this digest can be joined to.
        sa.Column("source_digest", sa.String(length=64), nullable=False),
        sa.Column("syndrome", sa.String(length=60), nullable=False),
        sa.Column("age_band", sa.String(length=20), nullable=False),
        sa.Column("district", sa.String(length=40), nullable=False),
        sa.Column("sex", sa.String(length=20), nullable=False),
        sa.Column("urgency", sa.String(length=20), nullable=True),
        sa.Column("definitions_version", sa.String(length=40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_surveillance_events")),
        sa.UniqueConstraint("source_digest", "syndrome", name="uq_surveillance_events_source_digest_syndrome"),
    )
    op.create_index(op.f("ix_surveillance_events_occurred_on"), "surveillance_events", ["occurred_on"])
    op.create_index(op.f("ix_surveillance_events_source_digest"), "surveillance_events", ["source_digest"])
    # The two questions surveillance asks: how has this syndrome moved, and where.
    op.create_index("ix_surveillance_events_syndrome_day", "surveillance_events", ["syndrome", "occurred_on"])
    op.create_index("ix_surveillance_events_day_district", "surveillance_events", ["occurred_on", "district"])


def downgrade() -> None:
    op.drop_index("ix_surveillance_events_day_district", table_name="surveillance_events")
    op.drop_index("ix_surveillance_events_syndrome_day", table_name="surveillance_events")
    op.drop_index(op.f("ix_surveillance_events_source_digest"), table_name="surveillance_events")
    op.drop_index(op.f("ix_surveillance_events_occurred_on"), table_name="surveillance_events")
    op.drop_table("surveillance_events")
