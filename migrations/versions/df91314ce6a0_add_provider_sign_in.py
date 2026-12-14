"""Add provider identities, pending sign-ins, and app handoffs.

Revision ID: df91314ce6a0
Revises: 91dc2b8a7f34
"""

import sqlalchemy as sa
from alembic import op

revision: str = "df91314ce6a0"
down_revision: str | None = "91dc2b8a7f34"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "provider_identities",
        sa.Column("issuer", sa.Text(), primary_key=True),
        sa.Column("subject", sa.String(255), primary_key=True),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
    )
    op.create_table(
        "pending_provider_sign_ins",
        sa.Column("state_hash", sa.String(64), primary_key=True),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("nonce", sa.Text(), nullable=False),
        sa.Column("provider_verifier", sa.Text(), nullable=True),
        sa.Column("client_verifier_hash", sa.String(43), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "provider_handoffs",
        sa.Column("code_hash", sa.String(64), primary_key=True),
        sa.Column("issuer", sa.Text(), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("client_verifier_hash", sa.String(43), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("provider_handoffs")
    op.drop_table("pending_provider_sign_ins")
    op.drop_table("provider_identities")
