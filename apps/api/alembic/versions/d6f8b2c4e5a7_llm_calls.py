"""Language-model call log.

Revision ID: d6f8b2c4e5a7
Revises: c5e7a9b1d3f4
Create Date: 2027-01-01
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d6f8b2c4e5a7"
down_revision: str | None = "c5e7a9b1d3f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "llm_calls",
        sa.Column("task", sa.String(length=80), nullable=False),
        sa.Column("model", sa.String(length=160), nullable=False),
        sa.Column("backend", sa.String(length=40), nullable=False),
        sa.Column("succeeded", sa.Boolean(), nullable=False),
        sa.Column("duration_ms", sa.Float(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=True),
        sa.Column("completion_tokens", sa.Integer(), nullable=True),
        # Redacted before insert: see app/llm/redaction.py. No patient identifier is written here.
        sa.Column("prompt_redacted", sa.Text(), nullable=True),
        sa.Column("output_redacted", sa.Text(), nullable=True),
        sa.Column("error_code", sa.String(length=80), nullable=True),
        sa.Column("error_detail", sa.Text(), nullable=True),
        sa.Column("request_id", sa.String(length=160), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_llm_calls")),
    )
    op.create_index(op.f("ix_llm_calls_task"), "llm_calls", ["task"])
    op.create_index(op.f("ix_llm_calls_model"), "llm_calls", ["model"])
    op.create_index(op.f("ix_llm_calls_error_code"), "llm_calls", ["error_code"])
    op.create_index(op.f("ix_llm_calls_request_id"), "llm_calls", ["request_id"])
    # The two questions asked of this table: how is each task behaving lately, and what failed.
    op.create_index("ix_llm_calls_task_created", "llm_calls", ["task", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_llm_calls_task_created", table_name="llm_calls")
    op.drop_index(op.f("ix_llm_calls_request_id"), table_name="llm_calls")
    op.drop_index(op.f("ix_llm_calls_error_code"), table_name="llm_calls")
    op.drop_index(op.f("ix_llm_calls_model"), table_name="llm_calls")
    op.drop_index(op.f("ix_llm_calls_task"), table_name="llm_calls")
    op.drop_table("llm_calls")
