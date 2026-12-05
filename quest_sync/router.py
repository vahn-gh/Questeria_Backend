from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from quest_sync.models import PostLocalUpdatesRequest, QuestsBatchResponse
from quest_sync.utils.quest_reader import QuestReader, SyncTokenExpiredError
from quest_sync.utils.quest_writer import PRE_AUTH_USER_ID, QuestWriter
from quest_sync.utils.sync_tokens import decode_sync_token
from shared.database.session import get_session

router = APIRouter()


@router.get("/sync/quests")
def get_quest_batch(
    session: Annotated[Session, Depends(get_session)],
    sync_token: str | None = None,
) -> QuestsBatchResponse:
    try:
        sync_number = None if sync_token is None else decode_sync_token(sync_token)
    except ValueError as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(error)) from error

    try:
        return QuestReader(session).fetch_quest_batch(PRE_AUTH_USER_ID, sync_number)
    except SyncTokenExpiredError as error:
        raise HTTPException(
            status.HTTP_410_GONE, detail="Sync token expired"
        ) from error


@router.post(
    "/sync/quests",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def post_local_updates(
    request: PostLocalUpdatesRequest,
    session: Annotated[Session, Depends(get_session)],
) -> None:
    updates = list(request.iterate_valid_updates())

    QuestWriter(session).save_local_updates(updates)
