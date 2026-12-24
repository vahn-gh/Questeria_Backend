from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from auth.utils.dependencies import get_signed_in_user_id
from quest_sync.models import PostLocalUpdatesRequest, QuestsBatchResponse
from quest_sync.utils.quest_reader import QuestReader, SyncTokenExpiredError
from quest_sync.utils.quest_writer import QuestWriter
from quest_sync.utils.sync_tokens import decode_sync_token
from shared.database.session import get_session
from shared.errors import ApiError, ErrorSlug

router = APIRouter()

SignedInUserId = Annotated[UUID, Depends(get_signed_in_user_id)]
# Quest transactions need a fresh session after the auth session lookup.
QuestSyncSession = Annotated[Session, Depends(get_session, scope="function")]


@router.get("/sync/quests")
def get_quest_batch(
    user_id: SignedInUserId,
    session: QuestSyncSession,
    sync_token: str | None = None,
) -> QuestsBatchResponse:
    try:
        sync_number = None if sync_token is None else decode_sync_token(sync_token)
    except ValueError as error:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, ErrorSlug.INVALID_SYNC_TOKEN
        ) from error

    try:
        return QuestReader(session).fetch_quest_batch(user_id, sync_number)
    except SyncTokenExpiredError as error:
        raise ApiError(status.HTTP_410_GONE, ErrorSlug.SYNC_TOKEN_EXPIRED) from error


@router.post(
    "/sync/quests",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def post_local_updates(
    request: PostLocalUpdatesRequest,
    user_id: SignedInUserId,
    session: QuestSyncSession,
) -> None:
    updates = list(request.iterate_valid_updates())

    QuestWriter(session).save_local_updates(user_id, updates)
