"""Seed the pre-auth user.

Revision ID: 8e2c47a1d6b3
Revises: 3ab79d5e60f2
"""

from uuid import UUID

import sqlalchemy as sa
from alembic import op

revision: str = "8e2c47a1d6b3"
down_revision: str | None = "3ab79d5e60f2"
branch_labels: str | None = None
depends_on: str | None = None

PRE_AUTH_USER_ID = UUID("b8cfced2-643f-488a-b89f-6d6e0ec09215")
users = sa.table("users", sa.column("id", sa.Uuid()))


def upgrade() -> None:
    """Insert the pre-auth user."""
    op.bulk_insert(users, [{"id": PRE_AUTH_USER_ID}])


def downgrade() -> None:
    """Remove the pre-auth user."""
    op.execute(users.delete().where(users.c.id == op.inline_literal(PRE_AUTH_USER_ID)))
