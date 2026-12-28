"""assessment prediction metadata

Revision ID: c91e4a8d2f30
Revises: 8b7a21d43c10
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision = "c91e4a8d2f30"
down_revision = "8b7a21d43c10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("assessments", sa.Column("input_source", sa.String(40), server_default="web", nullable=False))
    op.add_column("assessments", sa.Column("request_identifier", sa.String(160), nullable=True))
    op.add_column(
        "assessments", sa.Column("disclaimer_acknowledged", sa.Boolean(), server_default=sa.false(), nullable=False)
    )
    op.create_index("ix_assessments_request_identifier", "assessments", ["request_identifier"])
    op.add_column("assessment_symptoms", sa.Column("input_order", sa.Integer(), server_default="0", nullable=False))
    op.add_column("assessment_symptoms", sa.Column("suggested_correction", sa.String(240), nullable=True))
    for name, type_ in [
        ("raw_model_output", sa.String(240)),
        ("resolved_alias", sa.String(240)),
        ("model_version_text", sa.String(80)),
        ("dataset_version_text", sa.String(80)),
        ("inference_duration_ms", sa.Float()),
    ]:
        op.add_column("prediction_results", sa.Column(name, type_, nullable=True))
    with op.batch_alter_table("inference_logs") as batch:
        batch.add_column(sa.Column("raw_model_label", sa.String(240), nullable=True))
        batch.add_column(sa.Column("canonical_condition_id", sa.UUID(), nullable=True))
        batch.create_foreign_key(
            "fk_inference_logs_canonical_condition_id_conditions",
            "conditions",
            ["canonical_condition_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("inference_logs") as batch:
        batch.drop_constraint("fk_inference_logs_canonical_condition_id_conditions", type_="foreignkey")
        batch.drop_column("canonical_condition_id")
        batch.drop_column("raw_model_label")
    for name in [
        "inference_duration_ms",
        "dataset_version_text",
        "model_version_text",
        "resolved_alias",
        "raw_model_output",
    ]:
        op.drop_column("prediction_results", name)
    op.drop_column("assessment_symptoms", "suggested_correction")
    op.drop_column("assessment_symptoms", "input_order")
    op.drop_index("ix_assessments_request_identifier", table_name="assessments")
    op.drop_column("assessments", "disclaimer_acknowledged")
    op.drop_column("assessments", "request_identifier")
    op.drop_column("assessments", "input_source")
