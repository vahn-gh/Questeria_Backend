from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from auth.utils.sessions import hash_token
from shared.database.schema import AuthSession
from shared.database.session import get_session
from shared.errors import ApiError, ErrorSlug

Database = Annotated[Session, Depends(get_session)]
Bearer = Annotated[
    HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
]


def unauthorized(slug: ErrorSlug) -> ApiError:
    return ApiError(401, slug, headers={"WWW-Authenticate": "Bearer"})


def get_auth_session(db: Database, bearer: Bearer) -> AuthSession:
    if bearer is None:
        raise unauthorized(ErrorSlug.INVALID_ACCESS_TOKEN)

    session = db.get(AuthSession, hash_token(bearer.credentials))

    if session is None or session.access_expires_at <= datetime.now(UTC):
        raise unauthorized(ErrorSlug.INVALID_ACCESS_TOKEN)

    return session


SignedInSession = Annotated[AuthSession, Depends(get_auth_session)]


def get_signed_in_user_id(session: SignedInSession) -> UUID:
    return session.user_id
