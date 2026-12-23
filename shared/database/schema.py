from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Sequence,
    SmallInteger,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    display_name: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    min_valid_quest_sync_number: Mapped[int] = mapped_column(
        BigInteger, server_default=text("0")
    )


class PasswordCredential(Base):
    __tablename__ = "password_credentials"

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    username: Mapped[str] = mapped_column(Text, unique=True)
    password_hash: Mapped[str] = mapped_column(Text)


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    access_token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    refresh_token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    access_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    refresh_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SignInWindow(Base):
    __tablename__ = "sign_in_windows"

    client_host: Mapped[str] = mapped_column(Text, primary_key=True)
    attempts: Mapped[int] = mapped_column(Integer)
    resets_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ProviderIdentity(Base):
    __tablename__ = "provider_identities"

    issuer: Mapped[str] = mapped_column(Text, primary_key=True)
    subject: Mapped[str] = mapped_column(String(255), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))


class PendingProviderSignIn(Base):
    __tablename__ = "pending_provider_sign_ins"

    state_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider: Mapped[str] = mapped_column(Text)
    nonce: Mapped[str] = mapped_column(Text)
    provider_verifier: Mapped[str | None] = mapped_column(Text)
    client_verifier_hash: Mapped[str] = mapped_column(String(43))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ProviderHandoff(Base):
    __tablename__ = "provider_handoffs"

    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    issuer: Mapped[str] = mapped_column(Text)
    subject: Mapped[str] = mapped_column(String(255))
    client_verifier_hash: Mapped[str] = mapped_column(String(43))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


quest_syncs_seq = Sequence("quest_syncs_seq", metadata=Base.metadata)


class Quest(Base):
    __tablename__ = "quests"
    __table_args__ = (
        CheckConstraint("percentage BETWEEN 0 AND 100", name="ck_quests_percentage"),
        Index("ix_quests_user_id_sync_number", "user_id", "sync_number"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(String(32))
    description: Mapped[str | None] = mapped_column(Text)
    percentage: Mapped[int] = mapped_column(SmallInteger)
    sketch: Mapped[dict[str, str]] = mapped_column(JSONB(none_as_null=True))
    xp: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    sync_number: Mapped[int] = mapped_column(
        BigInteger, server_default=quest_syncs_seq.next_value()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
