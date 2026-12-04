from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from quest_sync.models import PostLocalUpdatesRequest
from quest_sync.utils.quest_writer import QuestWriter
from shared.database.session import get_session

router = APIRouter()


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
