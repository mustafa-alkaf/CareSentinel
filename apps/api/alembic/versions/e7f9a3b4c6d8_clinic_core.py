"""Clinic core: departments, practitioners, schedules, appointments; walk-in patients.

Revision ID: e7f9a3b4c6d8
Revises: d4e8f1a2b3c5
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e7f9a3b4c6d8"
down_revision: str | None = "d4e8f1a2b3c5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)
NOW = sa.text("(CURRENT_TIMESTAMP)")

ENUMS = {
    "practitioner_role": ("doctor", "nurse"),
    "appointment_status": ("booked", "checked_in", "in_consultation", "completed", "cancelled", "no_show"),
    "appointment_source": ("reception", "patient_portal", "triage"),
    "appointment_urgency": ("routine", "urgent"),
}


def enum(name: str) -> sa.Enum:
    return sa.Enum(*ENUMS[name], name=name)


def timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    ]


def upgrade() -> None:
    with op.batch_alter_table("patient_profiles") as batch:
        batch.alter_column("user_id", existing_type=UUID, nullable=True)
        batch.add_column(sa.Column("given_name", sa.String(120), server_default="", nullable=False))
        batch.add_column(sa.Column("family_name", sa.String(120), server_default="", nullable=False))
        batch.add_column(sa.Column("email", sa.String(320), nullable=True))
        batch.add_column(sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False))
    op.create_index(op.f("ix_patient_profiles_family_name"), "patient_profiles", ["family_name"])
    op.create_index(op.f("ix_patient_profiles_email"), "patient_profiles", ["email"])

    op.create_table(
        "departments",
        sa.Column("id", UUID, nullable=False),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        *timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_departments")),
        sa.UniqueConstraint("code", name=op.f("uq_departments_code")),
    )
    op.create_table(
        "practitioners",
        sa.Column("id", UUID, nullable=False),
        sa.Column("user_id", UUID, nullable=True),
        sa.Column("department_id", UUID, nullable=False),
        sa.Column("role", enum("practitioner_role"), nullable=False),
        sa.Column("given_name", sa.String(120), nullable=False),
        sa.Column("family_name", sa.String(120), nullable=False),
        sa.Column("title", sa.String(40), nullable=True),
        sa.Column("specialty", sa.String(160), nullable=True),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("license_number", sa.String(80), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        *timestamps(),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_practitioners_user_id_users"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["department_id"],
            ["departments.id"],
            name=op.f("fk_practitioners_department_id_departments"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_practitioners")),
        sa.UniqueConstraint("user_id", name=op.f("uq_practitioners_user_id")),
        sa.UniqueConstraint("email", name=op.f("uq_practitioners_email")),
    )
    op.create_index(op.f("ix_practitioners_department_id"), "practitioners", ["department_id"])
    op.create_table(
        "practitioner_schedules",
        sa.Column("id", UUID, nullable=False),
        sa.Column("practitioner_id", UUID, nullable=False),
        sa.Column("weekday", sa.SmallInteger(), nullable=False),
        sa.Column("start_time", sa.Time(), nullable=False),
        sa.Column("end_time", sa.Time(), nullable=False),
        sa.Column("slot_minutes", sa.Integer(), nullable=False),
        *timestamps(),
        sa.CheckConstraint("weekday BETWEEN 0 AND 6", name=op.f("ck_practitioner_schedules_weekday_range")),
        sa.CheckConstraint("end_time > start_time", name=op.f("ck_practitioner_schedules_time_order")),
        sa.CheckConstraint("slot_minutes BETWEEN 5 AND 240", name=op.f("ck_practitioner_schedules_slot_length")),
        sa.ForeignKeyConstraint(
            ["practitioner_id"],
            ["practitioners.id"],
            name=op.f("fk_practitioner_schedules_practitioner_id_practitioners"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_practitioner_schedules")),
    )
    op.create_index(op.f("ix_practitioner_schedules_practitioner_id"), "practitioner_schedules", ["practitioner_id"])
    op.create_table(
        "appointments",
        sa.Column("id", UUID, nullable=False),
        sa.Column("patient_id", UUID, nullable=False),
        sa.Column("practitioner_id", UUID, nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", enum("appointment_status"), nullable=False),
        sa.Column("source", enum("appointment_source"), nullable=False),
        sa.Column("urgency", enum("appointment_urgency"), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("assessment_id", UUID, nullable=True),
        sa.Column("booked_by_user_id", UUID, nullable=True),
        sa.Column("checked_in_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consultation_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancellation_reason", sa.String(500), nullable=True),
        *timestamps(),
        sa.CheckConstraint("end_at > start_at", name=op.f("ck_appointments_time_order")),
        sa.ForeignKeyConstraint(
            ["patient_id"],
            ["patient_profiles.id"],
            name=op.f("fk_appointments_patient_id_patient_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["practitioner_id"],
            ["practitioners.id"],
            name=op.f("fk_appointments_practitioner_id_practitioners"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["assessment_id"],
            ["assessments.id"],
            name=op.f("fk_appointments_assessment_id_assessments"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["booked_by_user_id"],
            ["users.id"],
            name=op.f("fk_appointments_booked_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_appointments")),
    )
    op.create_index(op.f("ix_appointments_patient_id"), "appointments", ["patient_id"])
    op.create_index(op.f("ix_appointments_practitioner_id"), "appointments", ["practitioner_id"])
    op.create_index(op.f("ix_appointments_start_at"), "appointments", ["start_at"])
    op.create_index(
        "uq_appointments_practitioner_slot",
        "appointments",
        ["practitioner_id", "start_at"],
        unique=True,
        postgresql_where=sa.text("status <> 'cancelled'"),
        sqlite_where=sa.text("status <> 'cancelled'"),
    )


def downgrade() -> None:
    op.drop_index("uq_appointments_practitioner_slot", table_name="appointments")
    op.drop_table("appointments")
    op.drop_table("practitioner_schedules")
    op.drop_table("practitioners")
    op.drop_table("departments")
    bind = op.get_bind()
    for name in ENUMS:
        sa.Enum(name=name).drop(bind, checkfirst=True)

    op.drop_index(op.f("ix_patient_profiles_email"), table_name="patient_profiles")
    op.drop_index(op.f("ix_patient_profiles_family_name"), table_name="patient_profiles")
    with op.batch_alter_table("patient_profiles") as batch:
        batch.drop_column("is_active")
        batch.drop_column("email")
        batch.drop_column("family_name")
        batch.drop_column("given_name")
        # Fails if walk-in patients without accounts exist; delete or link them first.
        batch.alter_column("user_id", existing_type=UUID, nullable=False)
