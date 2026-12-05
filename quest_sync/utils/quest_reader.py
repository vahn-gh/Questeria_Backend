from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from quest_sync.models import QuestsBatchResponse, SavedQuest
from quest_sync.utils.sync_tokens import encode_sync_token
from shared.database.schema import Quest, User

QUEST_BATCH_SIZE = 100


class SyncTokenExpiredError(Exception):
    pass


class QuestReader:
    def __init__(self, session: Session) -> None:
        self._session = session

    def fetch_quest_batch(
        self, user_id: UUID, sync_number: int | None
    ) -> QuestsBatchResponse:
        start = 0 if sync_number is None else sync_number

        with self._session.begin():
            self._session.execute(
                text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            )

            min_valid_quest_sync_number = self._session.execute(
                select(User.min_valid_quest_sync_number).where(User.id == user_id)
            ).scalar_one()
            if sync_number is not None and sync_number < min_valid_quest_sync_number:
                raise SyncTokenExpiredError

            rows = self._session.scalars(
                select(Quest)
                .where(Quest.user_id == user_id, Quest.sync_number > start)
                .order_by(Quest.sync_number)
                .limit(QUEST_BATCH_SIZE + 1)
            ).all()
            batch = rows[:QUEST_BATCH_SIZE]

            return QuestsBatchResponse(
                quests=[
                    SavedQuest.model_validate(quest, from_attributes=True)
                    for quest in batch
                    if quest.deleted_at is None
                ],
                deleted_ids=[
                    quest.id for quest in batch if quest.deleted_at is not None
                ],
                next_sync_token=encode_sync_token(
                    batch[-1].sync_number if batch else start
                ),
                has_more=len(rows) > QUEST_BATCH_SIZE,
            )
