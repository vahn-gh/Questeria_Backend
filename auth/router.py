from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pwdlib import PasswordHash
from sqlalchemy import case, delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from auth.constants.limits import (
    MAX_PASSWORD_LENGTH,
    MAX_SIGN_IN_ATTEMPTS,
    MIN_PASSWORD_LENGTH,
    SIGN_IN_WINDOW,
)
from auth.models import (
    AccessTokenResponse,
    CredentialsPayload,
    ProviderHandoffPayload,
    ProviderSignInPayload,
    ProviderSignInResponse,
    RefreshPayload,
    RegistrationPayload,
    SessionTokenResponse,
)
from auth.utils.dependencies import SignedInSession, invalid_credentials
from auth.utils.provider_errors import (
    InvalidProviderState,
    ProviderSignInRejected,
    ProviderUnavailable,
)
from auth.utils.provider_settings import ProviderName
from auth.utils.provider_sign_in import ProviderSignIn
from auth.utils.sessions import issue_session, renew_access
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

    response.headers["Cache-Control"] = "no-store"

    return issue_session(db, user_id)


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

    response.headers["Cache-Control"] = "no-store"

    return issue_session(db, credential.user_id)


@router.post("/refresh")
def refresh(
    payload: RefreshPayload, db: Database, response: Response
) -> AccessTokenResponse:
    token = renew_access(db, payload.refresh_token.get_secret_value())

    if token is None:
        raise invalid_credentials()

    response.headers["Cache-Control"] = "no-store"

    return token


@router.post("/sign-out", status_code=204)
def sign_out(db: Database, session: SignedInSession) -> None:
    # The refresh hash identifies this session even if its access token just changed.
    db.execute(
        delete(AuthSession).where(
            AuthSession.refresh_token_hash == session.refresh_token_hash
        )
    )
    db.commit()


@router.post("/{provider}/start")
def start_provider_sign_in(
    provider: ProviderName,
    payload: ProviderSignInPayload,
    db: Database,
    response: Response,
) -> ProviderSignInResponse:
    try:
        authorization_url = ProviderSignIn(db).start(
            provider, client_verifier_hash=payload.code_challenge
        )
    except ProviderUnavailable as error:
        raise HTTPException(503, detail="Provider sign-in unavailable") from error

    response.headers["Cache-Control"] = "no-store"
    return ProviderSignInResponse(authorization_url=authorization_url)


def redirect_after_provider_callback(
    db: Session,
    provider: ProviderName,
    state: str | None,
    code: str | None,
    error: str | None,
) -> RedirectResponse:
    try:
        redirect_url = ProviderSignIn(db).finish_callback(provider, state, code, error)
    except InvalidProviderState as failure:
        raise HTTPException(400, detail="Invalid sign-in state") from failure
    except ProviderUnavailable as failure:
        raise HTTPException(503, detail="Provider sign-in unavailable") from failure
    except ProviderSignInRejected as failure:
        raise HTTPException(401, detail="Provider sign-in failed") from failure

    return RedirectResponse(
        redirect_url,
        status_code=303,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


@router.get("/google/callback")
def finish_google_sign_in(
    db: Database,
    state: str | None = None,
    code: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    return redirect_after_provider_callback(db, "google", state, code, error)


@router.post("/apple/callback")
def finish_apple_sign_in(
    db: Database,
    state: Annotated[str | None, Form()] = None,
    code: Annotated[str | None, Form()] = None,
    error: Annotated[str | None, Form()] = None,
) -> RedirectResponse:
    return redirect_after_provider_callback(db, "apple", state, code, error)


@router.post("/exchange")
def exchange_provider_handoff(
    payload: ProviderHandoffPayload, db: Database, response: Response
) -> SessionTokenResponse:
    tokens = ProviderSignIn(db).exchange_session_code(
        payload.code, client_verifier=payload.code_verifier
    )

    if tokens is None:
        raise invalid_credentials()

    response.headers["Cache-Control"] = "no-store"

    return tokens
