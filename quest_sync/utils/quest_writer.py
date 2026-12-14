from uuid import UUID

from sqlalchemy import func, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from quest_sync.models import LocalUpdate, QuestToSave, UpsertLocalUpdate
from shared.database.schema import Quest, quest_syncs_seq


class QuestWriter:
    def __init__(self, session: Session) -> None:
        self._session = session

    def save_local_updates(self, user_id: UUID, updates: list[LocalUpdate]) -> None:
        if not updates:
            return

        with self._session.begin():
            # Take the lock before assigning sync numbers so writes commit in order.
            self._session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:user_id, 0))"),
                {"user_id": str(user_id)},
            )
            for local_update in updates:
                if isinstance(local_update, UpsertLocalUpdate):
                    self._save_quest(user_id, local_update.quest)
                else:
                    self._delete_quest(user_id, local_update.id)

    def _save_quest(self, user_id: UUID, quest: QuestToSave) -> None:
        insert_quest = insert(Quest).values(
            **quest.model_dump(),
            user_id=user_id,
            updated_at=func.statement_timestamp(),
        )
        incoming = insert_quest.excluded
        self._session.execute(
            insert_quest.on_conflict_do_update(
                index_elements=[Quest.user_id, Quest.id],
                set_={
                    "label": incoming.label,
                    "description": incoming.description,
                    "percentage": incoming.percentage,
                    "sketch": incoming.sketch,
                    "xp": incoming.xp,
                    "created_at": incoming.created_at,
                    "updated_at": incoming.updated_at,
                    "sync_number": incoming.sync_number,
                    "deleted_at": None,
                },
            )
        )

    def _delete_quest(self, user_id: UUID, quest_id: UUID) -> None:
        self._session.execute(
            update(Quest)
            .where(Quest.user_id == user_id, Quest.id == quest_id)
            .values(
                deleted_at=func.statement_timestamp(),
                sync_number=quest_syncs_seq.next_value(),
            )
        )
