"""Replace development sessions with access and refresh token pairs.

Revision ID: 0f6a931ab720
Revises: 16bf5fd7b1ea
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0f6a931ab720"
down_revision: str | None = "16bf5fd7b1ea"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.execute("DELETE FROM auth_sessions")
    op.alter_column("auth_sessions", "token_hash", new_column_name="access_token_hash")
    op.alter_column("auth_sessions", "expires_at", new_column_name="access_expires_at")
    op.add_column(
        "auth_sessions", sa.Column("refresh_token_hash", sa.String(64), nullable=False)
    )
    op.create_unique_constraint(
        "auth_sessions_refresh_token_hash_key", "auth_sessions", ["refresh_token_hash"]
    )
    op.add_column(
        "auth_sessions",
        sa.Column("refresh_expires_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("auth_sessions", "refresh_expires_at")
    op.drop_column("auth_sessions", "refresh_token_hash")
    op.alter_column("auth_sessions", "access_expires_at", new_column_name="expires_at")
    op.alter_column("auth_sessions", "access_token_hash", new_column_name="token_hash")
