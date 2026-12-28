"""condition aliases and provenance

Revision ID: 8b7a21d43c10
Revises: ff273eb5c81e
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "8b7a21d43c10"
down_revision: str | None = "ff273eb5c81e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("conditions", sa.Column("source_file", sa.String(255), nullable=True))
    op.add_column("conditions", sa.Column("source_identifier", sa.String(120), nullable=True))
    op.add_column("conditions", sa.Column("imported_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("conditions", sa.Column("content_version", sa.String(80), nullable=True))
    op.create_table(
        "condition_aliases",
        sa.Column("condition_id", sa.UUID(), nullable=False),
        sa.Column("alias", sa.String(240), nullable=False),
        sa.Column("normalized_alias", sa.String(240), nullable=False),
        sa.Column("source", sa.String(255), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["condition_id"], ["conditions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_condition_aliases_normalized_alias", "condition_aliases", ["normalized_alias"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_condition_aliases_normalized_alias", table_name="condition_aliases")
    op.drop_table("condition_aliases")
    op.drop_column("conditions", "content_version")
    op.drop_column("conditions", "imported_at")
    op.drop_column("conditions", "source_identifier")
    op.drop_column("conditions", "source_file")
