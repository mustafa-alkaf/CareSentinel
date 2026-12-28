"""Clinical record: encounters, vital signs, notes, diagnoses, allergies, emergency access.

Also adds the ICD-10-CM code table (loaded by scripts.import_icd10) and the time a patient's
allergy list was last reviewed.

Revision ID: a3c5e7f9b1d2
Revises: f1a2b3c4d5e6
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a3c5e7f9b1d2"
down_revision: str | None = "f1a2b3c4d5e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ENUM_TYPES = (
    "allergy_category",
    "allergy_severity",
    "allergy_status",
    "encounter_status",
    "note_kind",
    "note_status",
    "diagnosis_rank",
    "clinical_status",
    "consciousness_level",
    "news2_risk",
)


def upgrade() -> None:
    op.create_table(
        "icd10_codes",
        sa.Column("code", sa.String(length=10), nullable=False),
        sa.Column("billable", sa.Boolean(), nullable=False),
        sa.Column("short_description", sa.String(length=80), nullable=False),
        sa.Column("long_description", sa.String(length=400), nullable=False),
        sa.Column("release", sa.String(length=10), nullable=False),
        sa.Column("is_common", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.PrimaryKeyConstraint("code", name=op.f("pk_icd10_codes")),
    )
    op.create_table(
        "allergies",
        sa.Column("patient_id", sa.UUID(), nullable=False),
        sa.Column("substance", sa.String(length=160), nullable=False),
        sa.Column(
            "category", sa.Enum("medication", "food", "environment", "other", name="allergy_category"), nullable=False
        ),
        sa.Column("drug_code", sa.String(length=80), nullable=True),
        sa.Column("drug_class", sa.String(length=80), nullable=True),
        sa.Column("reaction", sa.String(length=300), nullable=True),
        sa.Column("severity", sa.Enum("mild", "moderate", "severe", name="allergy_severity"), nullable=True),
        sa.Column("status", sa.Enum("active", "inactive", "entered_in_error", name="allergy_status"), nullable=False),
        sa.Column("recorded_by_user_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["patient_id"],
            ["patient_profiles.id"],
            name=op.f("fk_allergies_patient_id_patient_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by_user_id"],
            ["users.id"],
            name=op.f("fk_allergies_recorded_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_allergies")),
    )
    op.create_index(op.f("ix_allergies_patient_id"), "allergies", ["patient_id"], unique=False)
    op.create_table(
        "emergency_access_grants",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("patient_id", sa.UUID(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.CheckConstraint("expires_at > granted_at", name=op.f("ck_emergency_access_grants_expiry_order")),
        sa.ForeignKeyConstraint(
            ["patient_id"],
            ["patient_profiles.id"],
            name=op.f("fk_emergency_access_grants_patient_id_patient_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_emergency_access_grants_user_id_users"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_emergency_access_grants")),
    )
    op.create_index(
        op.f("ix_emergency_access_grants_expires_at"), "emergency_access_grants", ["expires_at"], unique=False
    )
    op.create_index(
        op.f("ix_emergency_access_grants_patient_id"), "emergency_access_grants", ["patient_id"], unique=False
    )
    op.create_index(op.f("ix_emergency_access_grants_user_id"), "emergency_access_grants", ["user_id"], unique=False)
    op.create_table(
        "encounters",
        sa.Column("patient_id", sa.UUID(), nullable=False),
        sa.Column("appointment_id", sa.UUID(), nullable=True),
        sa.Column("practitioner_id", sa.UUID(), nullable=False),
        sa.Column("status", sa.Enum("in_progress", "finished", name="encounter_status"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("chief_complaint", sa.Text(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["appointment_id"],
            ["appointments.id"],
            name=op.f("fk_encounters_appointment_id_appointments"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["patient_id"],
            ["patient_profiles.id"],
            name=op.f("fk_encounters_patient_id_patient_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["practitioner_id"],
            ["practitioners.id"],
            name=op.f("fk_encounters_practitioner_id_practitioners"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_encounters")),
        sa.UniqueConstraint("appointment_id", name=op.f("uq_encounters_appointment_id")),
    )
    op.create_index(op.f("ix_encounters_patient_id"), "encounters", ["patient_id"], unique=False)
    op.create_index(op.f("ix_encounters_practitioner_id"), "encounters", ["practitioner_id"], unique=False)
    op.create_table(
        "clinical_notes",
        sa.Column("encounter_id", sa.UUID(), nullable=False),
        sa.Column("patient_id", sa.UUID(), nullable=False),
        sa.Column("author_user_id", sa.UUID(), nullable=False),
        sa.Column("author_name", sa.String(length=260), nullable=False),
        sa.Column("kind", sa.Enum("progress", "addendum", name="note_kind"), nullable=False),
        sa.Column("status", sa.Enum("draft", "signed", name="note_status"), nullable=False),
        sa.Column("amends_note_id", sa.UUID(), nullable=True),
        sa.Column("subjective", sa.Text(), nullable=True),
        sa.Column("objective", sa.Text(), nullable=True),
        sa.Column("assessment", sa.Text(), nullable=True),
        sa.Column("plan", sa.Text(), nullable=True),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("signed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.CheckConstraint(
            "(kind = 'addendum') = (amends_note_id IS NOT NULL)", name=op.f("ck_clinical_notes_addendum_target")
        ),
        sa.CheckConstraint(
            "(status = 'signed') = (signed_at IS NOT NULL)", name=op.f("ck_clinical_notes_signature_time")
        ),
        sa.ForeignKeyConstraint(
            ["amends_note_id"],
            ["clinical_notes.id"],
            name=op.f("fk_clinical_notes_amends_note_id_clinical_notes"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["author_user_id"], ["users.id"], name=op.f("fk_clinical_notes_author_user_id_users"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["encounter_id"],
            ["encounters.id"],
            name=op.f("fk_clinical_notes_encounter_id_encounters"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["patient_id"],
            ["patient_profiles.id"],
            name=op.f("fk_clinical_notes_patient_id_patient_profiles"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_clinical_notes")),
    )
    op.create_index(op.f("ix_clinical_notes_amends_note_id"), "clinical_notes", ["amends_note_id"], unique=False)
    op.create_index(op.f("ix_clinical_notes_author_user_id"), "clinical_notes", ["author_user_id"], unique=False)
    op.create_index(op.f("ix_clinical_notes_encounter_id"), "clinical_notes", ["encounter_id"], unique=False)
    op.create_index(op.f("ix_clinical_notes_patient_id"), "clinical_notes", ["patient_id"], unique=False)
    op.create_table(
        "diagnoses",
        sa.Column("patient_id", sa.UUID(), nullable=False),
        sa.Column("encounter_id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=10), nullable=False),
        sa.Column("description", sa.String(length=400), nullable=False),
        sa.Column("rank", sa.Enum("primary", "secondary", name="diagnosis_rank"), nullable=False),
        sa.Column(
            "clinical_status", sa.Enum("active", "resolved", "entered_in_error", name="clinical_status"), nullable=False
        ),
        sa.Column("is_chronic", sa.Boolean(), nullable=False),
        sa.Column("onset_on", sa.Date(), nullable=True),
        sa.Column("resolved_on", sa.Date(), nullable=True),
        sa.Column("comment", sa.String(length=500), nullable=True),
        sa.Column("recorded_by_user_id", sa.UUID(), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.CheckConstraint(
            "resolved_on IS NULL OR onset_on IS NULL OR resolved_on >= onset_on", name=op.f("ck_diagnoses_date_order")
        ),
        sa.ForeignKeyConstraint(
            ["code"], ["icd10_codes.code"], name=op.f("fk_diagnoses_code_icd10_codes"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["encounter_id"], ["encounters.id"], name=op.f("fk_diagnoses_encounter_id_encounters"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["patient_id"],
            ["patient_profiles.id"],
            name=op.f("fk_diagnoses_patient_id_patient_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by_user_id"],
            ["users.id"],
            name=op.f("fk_diagnoses_recorded_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_diagnoses")),
    )
    op.create_index(op.f("ix_diagnoses_code"), "diagnoses", ["code"], unique=False)
    op.create_index(op.f("ix_diagnoses_encounter_id"), "diagnoses", ["encounter_id"], unique=False)
    op.create_index(op.f("ix_diagnoses_patient_id"), "diagnoses", ["patient_id"], unique=False)
    op.create_index(
        "uq_diagnoses_primary_per_encounter",
        "diagnoses",
        ["encounter_id"],
        unique=True,
        postgresql_where=sa.text("rank = 'primary' AND clinical_status <> 'entered_in_error'"),
        sqlite_where=sa.text("rank = 'primary' AND clinical_status <> 'entered_in_error'"),
    )
    op.create_table(
        "vital_signs",
        sa.Column("patient_id", sa.UUID(), nullable=False),
        sa.Column("appointment_id", sa.UUID(), nullable=True),
        sa.Column("encounter_id", sa.UUID(), nullable=True),
        sa.Column("recorded_by_user_id", sa.UUID(), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("respiratory_rate", sa.SmallInteger(), nullable=True),
        sa.Column("spo2", sa.SmallInteger(), nullable=True),
        sa.Column("on_supplemental_oxygen", sa.Boolean(), nullable=True),
        sa.Column("temperature_c", sa.Float(), nullable=True),
        sa.Column("systolic_bp", sa.SmallInteger(), nullable=True),
        sa.Column("diastolic_bp", sa.SmallInteger(), nullable=True),
        sa.Column("heart_rate", sa.SmallInteger(), nullable=True),
        sa.Column(
            "consciousness",
            sa.Enum("alert", "new_confusion", "voice", "pain", "unresponsive", name="consciousness_level"),
            nullable=True,
        ),
        sa.Column("weight_kg", sa.Float(), nullable=True),
        sa.Column("height_cm", sa.Float(), nullable=True),
        sa.Column("pain_score", sa.SmallInteger(), nullable=True),
        sa.Column("news2_score", sa.SmallInteger(), nullable=True),
        sa.Column("news2_risk", sa.Enum("low", "low_medium", "medium", "high", name="news2_risk"), nullable=True),
        sa.Column("news2_note", sa.String(length=200), nullable=True),
        sa.Column("entered_in_error", sa.Boolean(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.CheckConstraint(
            "diastolic_bp IS NULL OR diastolic_bp BETWEEN 20 AND 200", name=op.f("ck_vital_signs_diastolic_range")
        ),
        sa.CheckConstraint("heart_rate IS NULL OR heart_rate BETWEEN 20 AND 300", name=op.f("ck_vital_signs_hr_range")),
        sa.CheckConstraint("pain_score IS NULL OR pain_score BETWEEN 0 AND 10", name=op.f("ck_vital_signs_pain_range")),
        sa.CheckConstraint(
            "respiratory_rate IS NULL OR respiratory_rate BETWEEN 1 AND 80", name=op.f("ck_vital_signs_rr_range")
        ),
        sa.CheckConstraint("spo2 IS NULL OR spo2 BETWEEN 40 AND 100", name=op.f("ck_vital_signs_spo2_range")),
        sa.CheckConstraint(
            "systolic_bp IS NULL OR systolic_bp BETWEEN 40 AND 300", name=op.f("ck_vital_signs_systolic_range")
        ),
        sa.CheckConstraint(
            "temperature_c IS NULL OR temperature_c BETWEEN 25 AND 45", name=op.f("ck_vital_signs_temperature_range")
        ),
        sa.ForeignKeyConstraint(
            ["appointment_id"],
            ["appointments.id"],
            name=op.f("fk_vital_signs_appointment_id_appointments"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["encounter_id"],
            ["encounters.id"],
            name=op.f("fk_vital_signs_encounter_id_encounters"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["patient_id"],
            ["patient_profiles.id"],
            name=op.f("fk_vital_signs_patient_id_patient_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by_user_id"],
            ["users.id"],
            name=op.f("fk_vital_signs_recorded_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_vital_signs")),
    )
    op.create_index(op.f("ix_vital_signs_appointment_id"), "vital_signs", ["appointment_id"], unique=False)
    op.create_index(op.f("ix_vital_signs_encounter_id"), "vital_signs", ["encounter_id"], unique=False)
    op.create_index(op.f("ix_vital_signs_patient_id"), "vital_signs", ["patient_id"], unique=False)
    op.create_index(op.f("ix_vital_signs_recorded_at"), "vital_signs", ["recorded_at"], unique=False)
    op.add_column("patient_profiles", sa.Column("allergies_reviewed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("patient_profiles", "allergies_reviewed_at")
    op.drop_index(op.f("ix_vital_signs_recorded_at"), table_name="vital_signs")
    op.drop_index(op.f("ix_vital_signs_patient_id"), table_name="vital_signs")
    op.drop_index(op.f("ix_vital_signs_encounter_id"), table_name="vital_signs")
    op.drop_index(op.f("ix_vital_signs_appointment_id"), table_name="vital_signs")
    op.drop_table("vital_signs")
    op.drop_index(
        "uq_diagnoses_primary_per_encounter",
        table_name="diagnoses",
        postgresql_where=sa.text("rank = 'primary' AND clinical_status <> 'entered_in_error'"),
        sqlite_where=sa.text("rank = 'primary' AND clinical_status <> 'entered_in_error'"),
    )
    op.drop_index(op.f("ix_diagnoses_patient_id"), table_name="diagnoses")
    op.drop_index(op.f("ix_diagnoses_encounter_id"), table_name="diagnoses")
    op.drop_index(op.f("ix_diagnoses_code"), table_name="diagnoses")
    op.drop_table("diagnoses")
    op.drop_index(op.f("ix_clinical_notes_patient_id"), table_name="clinical_notes")
    op.drop_index(op.f("ix_clinical_notes_encounter_id"), table_name="clinical_notes")
    op.drop_index(op.f("ix_clinical_notes_author_user_id"), table_name="clinical_notes")
    op.drop_index(op.f("ix_clinical_notes_amends_note_id"), table_name="clinical_notes")
    op.drop_table("clinical_notes")
    op.drop_index(op.f("ix_encounters_practitioner_id"), table_name="encounters")
    op.drop_index(op.f("ix_encounters_patient_id"), table_name="encounters")
    op.drop_table("encounters")
    op.drop_index(op.f("ix_emergency_access_grants_user_id"), table_name="emergency_access_grants")
    op.drop_index(op.f("ix_emergency_access_grants_patient_id"), table_name="emergency_access_grants")
    op.drop_index(op.f("ix_emergency_access_grants_expires_at"), table_name="emergency_access_grants")
    op.drop_table("emergency_access_grants")
    op.drop_index(op.f("ix_allergies_patient_id"), table_name="allergies")
    op.drop_table("allergies")
    op.drop_table("icd10_codes")
    bind = op.get_bind()
    for name in ENUM_TYPES:
        sa.Enum(name=name).drop(bind, checkfirst=True)
