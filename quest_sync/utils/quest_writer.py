from uuid import UUID

from sqlalchemy import func, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from quest_sync.models import LocalUpdate, QuestToSave, UpsertLocalUpdate
from shared.database.schema import Quest, quest_syncs_seq

PRE_AUTH_USER_ID = UUID("b8cfced2-643f-488a-b89f-6d6e0ec09215")


class QuestWriter:
    def __init__(self, session: Session) -> None:
        self._session = session

    def save_local_updates(self, updates: list[LocalUpdate]) -> None:
        if not updates:
            return

        with self._session.begin():
            # Take the lock before assigning sync numbers so writes commit in order.
            self._session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:user_id, 0))"),
                {"user_id": str(PRE_AUTH_USER_ID)},
            )
            for local_update in updates:
                if isinstance(local_update, UpsertLocalUpdate):
                    self._save_quest(local_update.quest)
                else:
                    self._delete_quest(local_update.id)

    def _save_quest(self, quest: QuestToSave) -> None:
        insert_quest = insert(Quest).values(
            **quest.model_dump(),
            user_id=PRE_AUTH_USER_ID,
            updated_at=func.statement_timestamp(),
        )
        incoming = insert_quest.excluded
        self._session.execute(
            insert_quest.on_conflict_do_update(
                index_elements=[Quest.id],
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
                where=Quest.user_id == PRE_AUTH_USER_ID,
            )
        )

    def _delete_quest(self, quest_id: UUID) -> None:
        self._session.execute(
            update(Quest)
            .where(Quest.id == quest_id, Quest.user_id == PRE_AUTH_USER_ID)
            .values(
                deleted_at=func.statement_timestamp(),
                sync_number=quest_syncs_seq.next_value(),
            )
        )
