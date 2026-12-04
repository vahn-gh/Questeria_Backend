import os
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Sequence,
    SmallInteger,
    String,
    Text,
    create_engine,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def make_engine():
    return create_engine(os.environ["DATABASE_URL"])


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    quests_deleted_through_sync_number: Mapped[int] = mapped_column(
        BigInteger, server_default=text("0")
    )


quest_syncs_seq = Sequence("quest_syncs_seq", metadata=Base.metadata)


class Quest(Base):
    __tablename__ = "quests"
    __table_args__ = (
        CheckConstraint("percentage BETWEEN 0 AND 100", name="ck_quests_percentage"),
        Index("ix_quests_user_id_sync_number", "user_id", "sync_number"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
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
