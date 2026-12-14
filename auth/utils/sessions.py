from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID

from sqlalchemy.orm import Session

from shared.database.schema import AuthSession

SESSION_LIFETIME = timedelta(days=30)


def hash_token(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def issue_session(db: Session, user_id: UUID) -> str:
    token = token_urlsafe(32)
    db.add(
        AuthSession(
            token_hash=hash_token(token),
            user_id=user_id,
            expires_at=datetime.now(UTC) + SESSION_LIFETIME,
        )
    )
    db.commit()

    return token
