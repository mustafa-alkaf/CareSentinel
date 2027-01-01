"""Embedded knowledge corpus.

Revision ID: e8a1c3d5f7b9
Revises: d6f8b2c4e5a7
Create Date: 2027-01-01
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from app.db.types import EmbeddingVector

revision: str = "e8a1c3d5f7b9"
down_revision: str | None = "d6f8b2c4e5a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The `vector` type comes from pgvector. Both the Docker image and CI use
    # `pgvector/pgvector:pg17`, which ships it; on a PostgreSQL without it this fails here, loudly,
    # rather than later with a confusing type error. SQLite has no extensions and needs none: the
    # column becomes a JSON array there (see app/db/types.py).
    if op.get_bind().dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "knowledge_chunks",
        sa.Column("corpus_version", sa.String(length=120), nullable=False),
        sa.Column("reference", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("source_id", sa.String(length=160), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("path", sa.String(length=400), nullable=False),
        sa.Column("source_version", sa.String(length=80), nullable=False),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.Column("tags_json", sa.JSON(), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("embedding_model", sa.String(length=160), nullable=False),
        sa.Column("embedding_backend", sa.String(length=40), nullable=False),
        sa.Column("dimensions", sa.Integer(), nullable=False),
        sa.Column("embedding", EmbeddingVector(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_knowledge_chunks")),
        sa.UniqueConstraint(
            "corpus_version", "reference", "embedding_model", name="uq_knowledge_chunks_corpus_reference_model"
        ),
    )
    op.create_index("ix_knowledge_chunks_corpus_model", "knowledge_chunks", ["corpus_version", "embedding_model"])
    op.create_index(op.f("ix_knowledge_chunks_kind"), "knowledge_chunks", ["kind"])


def downgrade() -> None:
    op.drop_index(op.f("ix_knowledge_chunks_kind"), table_name="knowledge_chunks")
    op.drop_index("ix_knowledge_chunks_corpus_model", table_name="knowledge_chunks")
    op.drop_table("knowledge_chunks")
    # The extension is left in place: another table may come to depend on it, and dropping an
    # extension that something else installed is not this migration's business.
