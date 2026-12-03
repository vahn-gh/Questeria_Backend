"""Add quest deletion watermark.

Revision ID: 3ab79d5e60f2
Revises: 1501b6097841
"""

import sqlalchemy as sa
from alembic import op

revision: str = "3ab79d5e60f2"
down_revision: str | None = "1501b6097841"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Add the per-user quest deletion watermark."""
    op.add_column(
        "users",
        sa.Column(
            "quests_deleted_through_sync_number",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Remove the per-user quest deletion watermark."""
    op.drop_column("users", "quests_deleted_through_sync_number")
