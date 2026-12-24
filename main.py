from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from auth.router import router as auth_router
from auth.utils.dependencies import get_signed_in_user_id
from quest_sync.router import router as quest_sync_router
from shared.database.schema import PasswordCredential, User
from shared.database.session import get_session
from shared.errors import ApiError, ErrorSlug
from shared.router import router as default_router

app = FastAPI(title="Questeria API")
app.include_router(default_router)
app.include_router(auth_router)
app.include_router(quest_sync_router)


@app.exception_handler(ApiError)
async def handle_api_error(_: Request, error: ApiError) -> JSONResponse:
    return JSONResponse(
        status_code=error.status_code,
        content={"slug": error.slug},
        headers=error.headers,
    )


@app.exception_handler(RequestValidationError)
async def handle_validation_error(
    _: Request, _error: RequestValidationError
) -> JSONResponse:
    return JSONResponse(status_code=422, content={"slug": ErrorSlug.VALIDATION_FAILED})


class AccountProfile(BaseModel):
    account_id: UUID
    username: str | None
    display_name: str | None


# TODO: Move this route into a users router when more user endpoints are added.
@app.get("/me")
def read_account_profile(
    db: Annotated[Session, Depends(get_session)],
    response: Response,
    user_id: Annotated[UUID, Depends(get_signed_in_user_id)],
) -> AccountProfile:
    username, display_name = db.execute(
        select(PasswordCredential.username, User.display_name)
        .select_from(User)
        .outerjoin(PasswordCredential)
        .where(User.id == user_id)
    ).one()
    response.headers["Cache-Control"] = "no-store"
    return AccountProfile(
        account_id=user_id, username=username, display_name=display_name
    )
