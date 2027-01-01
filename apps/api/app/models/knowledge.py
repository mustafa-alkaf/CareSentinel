"""The retrieval index: the knowledge corpus, embedded and stored."""

from datetime import datetime

from sqlalchemy import JSON, DateTime, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import EmbeddingVector
from app.models.mixins import UUIDPrimaryKeyMixin


class KnowledgeChunk(UUIDPrimaryKeyMixin, Base):
    """One corpus passage, embedded, with everything a citation needs stored beside it.

    The passage text is copied here rather than looked up from the corpus at query time. That is
    deliberate duplication: an answer has to be explainable months later, and a citation that
    resolves against *today's* corpus would silently re-point at an edited passage. A row holds the
    text that was actually embedded, its hash, and the version of the corpus it came from, so an
    answer from last month can still be shown the passage it was actually given.

    A row is identified by corpus version, reference and embedding model together. Two embedding
    models produce vectors that cannot be compared with each other, so they are kept as separate
    indexes in one table and every query filters by model — never mixed, never averaged.
    """

    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        UniqueConstraint(
            "corpus_version", "reference", "embedding_model", name="uq_knowledge_chunks_corpus_reference_model"
        ),
        # The one query this table serves: every chunk of one corpus version under one model.
        Index("ix_knowledge_chunks_corpus_model", "corpus_version", "embedding_model"),
    )

    #: `<component versions>+<content hash>` from `Corpus.version`.
    corpus_version: Mapped[str] = mapped_column(String(120), nullable=False)
    #: `kind:source_id` — the handle an answer cites.
    reference: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    source_id: Mapped[str] = mapped_column(String(160), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    #: Repository-relative file the passage was built from, and that file's version.
    path: Mapped[str] = mapped_column(String(400), nullable=False)
    source_version: Mapped[str] = mapped_column(String(80), nullable=False)
    #: The published guidance the passage rests on, where there is one.
    origin: Mapped[str] = mapped_column(Text, nullable=False, default="")
    tags_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    #: Hash of the embedded text, so a rebuild can tell what actually changed.
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)

    embedding_model: Mapped[str] = mapped_column(String(160), nullable=False)
    #: Which backend produced the vector. `stub` means no model did, and an experiment that
    #: reports retrieval quality has to say so.
    embedding_backend: Mapped[str] = mapped_column(String(40), nullable=False)
    dimensions: Mapped[int] = mapped_column(Integer, nullable=False)
    embedding: Mapped[tuple[float, ...]] = mapped_column(EmbeddingVector(), nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
