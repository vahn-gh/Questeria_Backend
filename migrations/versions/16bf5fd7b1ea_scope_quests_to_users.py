"""Key quests by user and clear the shared test user's quests.

Revision ID: 16bf5fd7b1ea
Revises: df91314ce6a0
"""

from uuid import UUID

import sqlalchemy as sa
from alembic import op

revision: str = "16bf5fd7b1ea"
down_revision: str | None = "df91314ce6a0"
branch_labels: str | None = None
depends_on: str | None = None

PRE_AUTH_USER_ID = UUID("b8cfced2-643f-488a-b89f-6d6e0ec09215")
quests = sa.table("quests", sa.column("user_id", sa.Uuid()))


def upgrade() -> None:
    op.drop_constraint("quests_pkey", "quests", type_="primary")
    op.execute(
        quests.delete().where(quests.c.user_id == op.inline_literal(PRE_AUTH_USER_ID))
    )
    op.create_primary_key("quests_pkey", "quests", ["user_id", "id"])


def downgrade() -> None:
    # Do not silently drop quests if two accounts use the same quest ID.
    op.drop_constraint("quests_pkey", "quests", type_="primary")
    op.create_primary_key("quests_pkey", "quests", ["id"])
