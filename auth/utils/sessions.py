from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.orm import Session

from auth.models import AccessTokenResponse, SessionTokenResponse
from shared.database.schema import AuthSession

ACCESS_LIFETIME = timedelta(minutes=15)
REFRESH_LIFETIME = timedelta(days=30)


def hash_token(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def issue_session(db: Session, user_id: UUID) -> SessionTokenResponse:
    now = datetime.now(UTC)
    tokens = SessionTokenResponse(
        access_token=token_urlsafe(32), refresh_token=token_urlsafe(32)
    )
    db.add(
        AuthSession(
            access_token_hash=hash_token(tokens.access_token),
            refresh_token_hash=hash_token(tokens.refresh_token),
            user_id=user_id,
            access_expires_at=now + ACCESS_LIFETIME,
            refresh_expires_at=now + REFRESH_LIFETIME,
        )
    )
    db.commit()

    return tokens


def renew_access(db: Session, refresh_token: str) -> AccessTokenResponse | None:
    now = datetime.now(UTC)
    access_token = token_urlsafe(32)
    # A concurrent sign-out can remove the row, but renewal never recreates it.
    user_id = db.scalar(
        update(AuthSession)
        .where(
            AuthSession.refresh_token_hash == hash_token(refresh_token),
            AuthSession.refresh_expires_at > now,
        )
        .values(
            access_token_hash=hash_token(access_token),
            access_expires_at=now + ACCESS_LIFETIME,
        )
        .returning(AuthSession.user_id)
    )

    if user_id is None:
        return None

    db.commit()

    return AccessTokenResponse(access_token=access_token)
