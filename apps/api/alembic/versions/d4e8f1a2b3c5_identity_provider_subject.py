"""Link local users to the OpenID Connect identity provider.

Credentials move to Keycloak: users gain an external subject, and email and
password hash become optional.

Revision ID: d4e8f1a2b3c5
Revises: c91e4a8d2f30
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d4e8f1a2b3c5"
down_revision: str | None = "c91e4a8d2f30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("external_subject", sa.String(length=255), nullable=True))
        batch.alter_column("email", existing_type=sa.String(length=320), nullable=True)
        batch.alter_column("password_hash", existing_type=sa.String(length=255), nullable=True)
    op.create_index(op.f("ix_users_external_subject"), "users", ["external_subject"], unique=True)


def downgrade() -> None:
    op.drop_index(op.f("ix_users_external_subject"), table_name="users")
    with op.batch_alter_table("users") as batch:
        batch.alter_column("password_hash", existing_type=sa.String(length=255), nullable=False)
        batch.alter_column("email", existing_type=sa.String(length=320), nullable=False)
        batch.drop_column("external_subject")
