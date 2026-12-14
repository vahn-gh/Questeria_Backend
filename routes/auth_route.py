from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pwdlib import PasswordHash
from sqlalchemy import case, delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from routes.constants.auth import (
    MAX_PASSWORD_LENGTH,
    MAX_SIGN_IN_ATTEMPTS,
    MIN_PASSWORD_LENGTH,
    SIGN_IN_WINDOW,
)
from routes.models.auth import (
    CredentialsPayload,
    RegistrationPayload,
    SessionTokenResponse,
)
from shared.auth.dependencies import SignedInSession, invalid_credentials
from shared.auth.sessions import issue_session
from shared.database.schema import AuthSession, PasswordCredential, SignInWindow, User
from shared.database.session import get_session

router = APIRouter(prefix="/auth", tags=["auth"])
password_hasher = PasswordHash.recommended()
dummy_hash = password_hasher.hash("unused dummy password")

Database = Annotated[Session, Depends(get_session)]


def check_sign_in_limit(db: Session, client_host: str) -> None:
    now = datetime.now(UTC)
    resets_at = now + SIGN_IN_WINDOW
    window_expired = SignInWindow.resets_at <= now
    statement = (
        insert(SignInWindow)
        .values(client_host=client_host, attempts=1, resets_at=resets_at)
        .on_conflict_do_update(
            index_elements=[SignInWindow.client_host],
            set_={
                "attempts": case((window_expired, 1), else_=SignInWindow.attempts + 1),
                "resets_at": case(
                    (window_expired, resets_at), else_=SignInWindow.resets_at
                ),
            },
            where=window_expired | (SignInWindow.attempts < MAX_SIGN_IN_ATTEMPTS),
        )
        .returning(SignInWindow.attempts)
    )
    attempts = db.scalar(statement)
    db.commit()
    if attempts is None:
        raise HTTPException(status_code=429, detail="Too many sign-in attempts")


@router.post("/register", status_code=201)
def register(
    registration: RegistrationPayload, db: Database, response: Response
) -> SessionTokenResponse:
    password = registration.password.get_secret_value()

    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Password must be {MIN_PASSWORD_LENGTH}–{MAX_PASSWORD_LENGTH} "
                "characters"
            ),
        )

    hashed_password = password_hasher.hash(password)

    user = User(display_name=registration.display_name)
    db.add(user)
    db.flush()

    user_id = db.scalar(
        insert(PasswordCredential)
        .values(
            user_id=user.id,
            username=registration.username.casefold(),
            password_hash=hashed_password,
        )
        .on_conflict_do_nothing(index_elements=[PasswordCredential.username])
        .returning(PasswordCredential.user_id)
    )

    if user_id is None:
        db.rollback()
        raise HTTPException(status_code=409, detail="Username is already taken")

    token = issue_session(db, user_id)
    response.headers["Cache-Control"] = "no-store"
    return SessionTokenResponse(access_token=token)


@router.post("/sign-in")
def sign_in(
    credentials: CredentialsPayload, db: Database, request: Request, response: Response
) -> SessionTokenResponse:
    client = request.client
    if client is None:
        client_host = "unknown"
    else:
        client_host = client.host
    check_sign_in_limit(db, client_host)

    password = credentials.password.get_secret_value()

    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise invalid_credentials()

    credential = db.scalar(
        select(PasswordCredential).where(
            PasswordCredential.username == credentials.username.casefold()
        )
    )

    if credential is None:
        # Do the same password verification work for an unknown username.
        password_hasher.verify(password, dummy_hash)
        raise invalid_credentials()

    if not password_hasher.verify(password, credential.password_hash):
        raise invalid_credentials()

    token = issue_session(db, credential.user_id)
    response.headers["Cache-Control"] = "no-store"
    return SessionTokenResponse(access_token=token)


@router.post("/sign-out", status_code=204)
def sign_out(db: Database, session: SignedInSession) -> None:
    db.execute(delete(AuthSession).where(AuthSession.token_hash == session.token_hash))
    db.commit()
