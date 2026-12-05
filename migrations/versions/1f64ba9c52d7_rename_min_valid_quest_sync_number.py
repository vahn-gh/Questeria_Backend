"""Rename the minimum valid quest sync number column.

Revision ID: 1f64ba9c52d7
Revises: 8e2c47a1d6b3
"""

from alembic import op

revision: str = "1f64ba9c52d7"
down_revision: str | None = "8e2c47a1d6b3"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.alter_column(
        "users",
        "quests_deleted_through_sync_number",
        new_column_name="min_valid_quest_sync_number",
    )


def downgrade() -> None:
    op.alter_column(
        "users",
        "min_valid_quest_sync_number",
        new_column_name="quests_deleted_through_sync_number",
    )
