"""Prescriptions and the safety alerts raised when each was written.

Revision ID: b4d6f8a0c2e3
Revises: a3c5e7f9b1d2
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b4d6f8a0c2e3"
down_revision: str | None = "a3c5e7f9b1d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ENUM_TYPES = ("prescription_status", "prescription_alert_kind", "prescription_alert_severity")


def upgrade() -> None:
    op.create_table(
        "prescriptions",
        sa.Column("patient_id", sa.UUID(), nullable=False),
        sa.Column("encounter_id", sa.UUID(), nullable=False),
        sa.Column("prescriber_user_id", sa.UUID(), nullable=True),
        sa.Column("drug_code", sa.String(length=80), nullable=False),
        sa.Column("drug_name", sa.String(length=160), nullable=False),
        sa.Column("formulary_version", sa.String(length=20), nullable=False),
        sa.Column("strength", sa.String(length=80), nullable=False),
        sa.Column("form", sa.String(length=80), nullable=False),
        sa.Column("route", sa.String(length=40), nullable=False),
        sa.Column("dose", sa.String(length=80), nullable=False),
        sa.Column("frequency", sa.String(length=80), nullable=False),
        sa.Column("duration_days", sa.SmallInteger(), nullable=True),
        sa.Column("quantity", sa.String(length=80), nullable=True),
        sa.Column("instructions", sa.Text(), nullable=True),
        sa.Column("start_on", sa.Date(), nullable=False),
        sa.Column("end_on", sa.Date(), nullable=True),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "status", sa.Enum("active", "stopped", "entered_in_error", name="prescription_status"), nullable=False
        ),
        sa.Column("override_reason", sa.Text(), nullable=True),
        sa.Column("stop_reason", sa.Text(), nullable=True),
        sa.Column("stopped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stopped_by_user_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.CheckConstraint("status = 'active' OR stop_reason IS NOT NULL", name=op.f("ck_prescriptions_stop_reason")),
        sa.CheckConstraint(
            "duration_days IS NULL OR duration_days BETWEEN 1 AND 365", name=op.f("ck_prescriptions_duration_range")
        ),
        sa.CheckConstraint("end_on IS NULL OR end_on >= start_on", name=op.f("ck_prescriptions_date_order")),
        sa.ForeignKeyConstraint(
            ["encounter_id"],
            ["encounters.id"],
            name=op.f("fk_prescriptions_encounter_id_encounters"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["patient_id"],
            ["patient_profiles.id"],
            name=op.f("fk_prescriptions_patient_id_patient_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["prescriber_user_id"],
            ["users.id"],
            name=op.f("fk_prescriptions_prescriber_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["stopped_by_user_id"],
            ["users.id"],
            name=op.f("fk_prescriptions_stopped_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_prescriptions")),
    )
    op.create_index(op.f("ix_prescriptions_drug_code"), "prescriptions", ["drug_code"], unique=False)
    op.create_index(op.f("ix_prescriptions_encounter_id"), "prescriptions", ["encounter_id"], unique=False)
    op.create_index("ix_prescriptions_patient_status", "prescriptions", ["patient_id", "status"], unique=False)
    op.create_table(
        "prescription_alerts",
        sa.Column("prescription_id", sa.UUID(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum("allergy", "interaction", "duplicate", "caution", name="prescription_alert_kind"),
            nullable=False,
        ),
        sa.Column(
            "severity",
            sa.Enum("contraindicated", "major", "moderate", name="prescription_alert_severity"),
            nullable=False,
        ),
        sa.Column("rule", sa.String(length=80), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("advice", sa.Text(), nullable=True),
        sa.Column("related_prescription_id", sa.UUID(), nullable=True),
        sa.Column("related_allergy_id", sa.UUID(), nullable=True),
        sa.Column("overridden", sa.Boolean(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["prescription_id"],
            ["prescriptions.id"],
            name=op.f("fk_prescription_alerts_prescription_id_prescriptions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["related_allergy_id"],
            ["allergies.id"],
            name=op.f("fk_prescription_alerts_related_allergy_id_allergies"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["related_prescription_id"],
            ["prescriptions.id"],
            name=op.f("fk_prescription_alerts_related_prescription_id_prescriptions"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_prescription_alerts")),
    )
    op.create_index(
        op.f("ix_prescription_alerts_prescription_id"), "prescription_alerts", ["prescription_id"], unique=False
    )
    op.create_index(op.f("ix_prescription_alerts_severity"), "prescription_alerts", ["severity"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_prescription_alerts_severity"), table_name="prescription_alerts")
    op.drop_index(op.f("ix_prescription_alerts_prescription_id"), table_name="prescription_alerts")
    op.drop_table("prescription_alerts")
    op.drop_index("ix_prescriptions_patient_status", table_name="prescriptions")
    op.drop_index(op.f("ix_prescriptions_encounter_id"), table_name="prescriptions")
    op.drop_index(op.f("ix_prescriptions_drug_code"), table_name="prescriptions")
    op.drop_table("prescriptions")
    bind = op.get_bind()
    for name in ENUM_TYPES:
        sa.Enum(name=name).drop(bind, checkfirst=True)
