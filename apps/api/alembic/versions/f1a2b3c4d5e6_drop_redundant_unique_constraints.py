"""Drop unique constraints that duplicate composite primary keys.

The link tables user_roles, condition_symptoms and condition_medications were created with a
UNIQUE constraint on exactly their primary-key columns. It adds nothing, and PostgreSQL never
created it while SQLite did, so the schema differed between the two. Drop it wherever it exists.

Revision ID: f1a2b3c4d5e6
Revises: e7f9a3b4c6d8
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f1a2b3c4d5e6"
down_revision: str | None = "e7f9a3b4c6d8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REDUNDANT = {
    "user_roles": "uq_user_roles_user_role",
    "condition_symptoms": "uq_condition_symptoms_condition_symptom",
    "condition_medications": "uq_condition_medications_relationship",
}


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    for table, name in REDUNDANT.items():
        if any(constraint["name"] == name for constraint in inspector.get_unique_constraints(table)):
            with op.batch_alter_table(table) as batch:
                batch.drop_constraint(name, type_="unique")


def downgrade() -> None:
    # Nothing to restore: the primary keys already enforce the same uniqueness.
    pass
