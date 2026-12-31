"""Laboratory requests and their results.

Revision ID: c5e7a9b1d3f4
Revises: b4d6f8a0c2e3
Create Date: 2026-12-31
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c5e7a9b1d3f4"
down_revision: str | None = "b4d6f8a0c2e3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ENUM_TYPES = ("lab_priority", "lab_order_status", "lab_result_flag")


def upgrade() -> None:
    op.create_table(
        "lab_orders",
        sa.Column("patient_id", sa.UUID(), nullable=False),
        sa.Column("encounter_id", sa.UUID(), nullable=False),
        sa.Column("ordered_by_user_id", sa.UUID(), nullable=True),
        sa.Column("panel_code", sa.String(length=80), nullable=False),
        sa.Column("panel_name", sa.String(length=160), nullable=False),
        sa.Column("catalogue_version", sa.String(length=20), nullable=False),
        sa.Column("priority", sa.Enum("routine", "urgent", name="lab_priority"), nullable=False),
        sa.Column(
            "status", sa.Enum("ordered", "collected", "resulted", "cancelled", name="lab_order_status"), nullable=False
        ),
        sa.Column("clinical_details", sa.Text(), nullable=True),
        sa.Column("ordered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resulted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewed_by_user_id", sa.UUID(), nullable=True),
        sa.Column("review_comment", sa.Text(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.CheckConstraint(
            "reviewed_at IS NULL OR status = 'resulted'", name=op.f("ck_lab_orders_review_needs_results")
        ),
        sa.CheckConstraint(
            "status <> 'cancelled' OR cancel_reason IS NOT NULL", name=op.f("ck_lab_orders_cancel_reason")
        ),
        sa.ForeignKeyConstraint(
            ["encounter_id"], ["encounters.id"], name=op.f("fk_lab_orders_encounter_id_encounters"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["ordered_by_user_id"],
            ["users.id"],
            name=op.f("fk_lab_orders_ordered_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["patient_id"],
            ["patient_profiles.id"],
            name=op.f("fk_lab_orders_patient_id_patient_profiles"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by_user_id"],
            ["users.id"],
            name=op.f("fk_lab_orders_reviewed_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lab_orders")),
    )
    op.create_index(op.f("ix_lab_orders_encounter_id"), "lab_orders", ["encounter_id"], unique=False)
    op.create_index(op.f("ix_lab_orders_panel_code"), "lab_orders", ["panel_code"], unique=False)
    op.create_index("ix_lab_orders_patient_status", "lab_orders", ["patient_id", "status"], unique=False)
    op.create_index(op.f("ix_lab_orders_reviewed_at"), "lab_orders", ["reviewed_at"], unique=False)
    op.create_table(
        "lab_results",
        sa.Column("order_id", sa.UUID(), nullable=False),
        sa.Column("analyte_code", sa.String(length=80), nullable=False),
        sa.Column("analyte_name", sa.String(length=160), nullable=False),
        sa.Column("value", sa.Float(), nullable=True),
        sa.Column("text_value", sa.String(length=300), nullable=True),
        sa.Column("unit", sa.String(length=40), nullable=False),
        sa.Column("decimals", sa.SmallInteger(), nullable=False),
        sa.Column(
            "flag",
            sa.Enum("normal", "low", "high", "critical_low", "critical_high", name="lab_result_flag"),
            nullable=False,
        ),
        sa.Column("reference_low", sa.Float(), nullable=True),
        sa.Column("reference_high", sa.Float(), nullable=True),
        sa.Column("reference_text", sa.String(length=80), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_by_user_id", sa.UUID(), nullable=True),
        sa.Column("entered_in_error", sa.Boolean(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False
        ),
        sa.CheckConstraint("value IS NOT NULL OR text_value IS NOT NULL", name=op.f("ck_lab_results_has_a_value")),
        sa.ForeignKeyConstraint(
            ["order_id"], ["lab_orders.id"], name=op.f("fk_lab_results_order_id_lab_orders"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["recorded_by_user_id"],
            ["users.id"],
            name=op.f("fk_lab_results_recorded_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lab_results")),
    )
    op.create_index(op.f("ix_lab_results_flag"), "lab_results", ["flag"], unique=False)
    op.create_index(op.f("ix_lab_results_order_id"), "lab_results", ["order_id"], unique=False)
    op.create_index("uq_lab_results_order_analyte", "lab_results", ["order_id", "analyte_code"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_lab_results_order_analyte", table_name="lab_results")
    op.drop_index(op.f("ix_lab_results_order_id"), table_name="lab_results")
    op.drop_index(op.f("ix_lab_results_flag"), table_name="lab_results")
    op.drop_table("lab_results")
    op.drop_index(op.f("ix_lab_orders_reviewed_at"), table_name="lab_orders")
    op.drop_index("ix_lab_orders_patient_status", table_name="lab_orders")
    op.drop_index(op.f("ix_lab_orders_panel_code"), table_name="lab_orders")
    op.drop_index(op.f("ix_lab_orders_encounter_id"), table_name="lab_orders")
    op.drop_table("lab_orders")
    bind = op.get_bind()
    for name in ENUM_TYPES:
        sa.Enum(name=name).drop(bind, checkfirst=True)
