"""Column types that need a different shape on each database engine.

The clinical schema is ordinary SQL and portable without help. Embeddings are not: PostgreSQL has
pgvector and SQLite has nothing, and the tests run on SQLite so that a contributor can check out
the repository and run them. `EmbeddingVector` is the seam — one column in the model, a native
`vector` on PostgreSQL and a JSON array everywhere else — so nothing above it has to care.
"""

import json
from collections.abc import Sequence
from typing import Any

from sqlalchemy import JSON, Dialect
from sqlalchemy.dialects.postgresql.base import PGDialect
from sqlalchemy.types import TypeDecorator, TypeEngine, UserDefinedType


class PGVector(UserDefinedType[Sequence[float]]):
    """pgvector's `vector` type.

    Declared without a dimension on purpose. A dimension would let pgvector build an approximate
    index, which this project does not want (see ADR 0015), and it would stop one table holding
    vectors from two embedding models at once — which is exactly what makes it possible to build an
    index with a real model and keep the offline one beside it for comparison.
    """

    cache_ok = True

    def __init__(self, dimensions: int | None = None) -> None:
        self.dimensions = dimensions

    def get_col_spec(self, **_: Any) -> str:
        return "VECTOR" if self.dimensions is None else f"VECTOR({self.dimensions})"


# Teach the PostgreSQL dialect to recognise the type when reflecting. Without this, reflection
# returns NullType, SQLAlchemy warns on every connection that inspects the table, and `alembic
# check` reports a type change on a schema that has not changed. `alembic/env.py` completes the
# job: the dimension is not reflected, so the comparison has to ignore it.
PGDialect.ischema_names["vector"] = PGVector


class EmbeddingVector(TypeDecorator[tuple[float, ...]]):
    """A vector of floats: `vector` on PostgreSQL, a JSON array elsewhere.

    Values come back as a tuple from both, so a caller cannot tell which engine it is on and
    cannot accidentally mutate a cached row's vector.
    """

    impl = JSON
    cache_ok = True

    def __init__(self, dimensions: int | None = None) -> None:
        super().__init__()
        self.dimensions = dimensions

    def load_dialect_impl(self, dialect: Dialect) -> TypeEngine[Any]:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(PGVector(self.dimensions))
        return dialect.type_descriptor(JSON())

    def process_bind_param(self, value: Any, dialect: Dialect) -> Any:
        if value is None:
            return None
        numbers = [float(number) for number in value]
        if self.dimensions is not None and len(numbers) != self.dimensions:
            raise ValueError(f"expected {self.dimensions} dimensions, got {len(numbers)}")
        if dialect.name == "postgresql":
            # pgvector's text input. `repr` so a round trip does not quietly lose precision.
            return "[" + ",".join(repr(number) for number in numbers) + "]"
        return numbers

    def process_result_value(self, value: Any, dialect: Dialect) -> tuple[float, ...] | None:
        if value is None:
            return None
        if isinstance(value, str):
            value = json.loads(value)
        return tuple(float(number) for number in value)
