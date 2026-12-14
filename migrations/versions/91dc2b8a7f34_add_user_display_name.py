"""Add a display name to user accounts.

Revision ID: 91dc2b8a7f34
Revises: 66d77a1f2c20
"""

import sqlalchemy as sa
from alembic import op

revision: str = "91dc2b8a7f34"
down_revision: str | None = "66d77a1f2c20"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("display_name", sa.String(32), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "display_name")
