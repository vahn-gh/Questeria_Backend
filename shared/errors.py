from dataclasses import dataclass
from enum import StrEnum, auto


class ErrorSlug(StrEnum):
    INVALID_CREDENTIALS = auto()
    INVALID_ACCESS_TOKEN = auto()
    SESSION_EXPIRED = auto()
    USERNAME_TAKEN = auto()
    INVALID_REGISTRATION_PASSWORD = auto()
    TOO_MANY_SIGN_IN_ATTEMPTS = auto()
    INVALID_SIGN_IN_STATE = auto()
    PROVIDER_SIGN_IN_FAILED = auto()
    PROVIDER_SIGN_IN_UNAVAILABLE = auto()
    INVALID_SYNC_TOKEN = auto()
    SYNC_TOKEN_EXPIRED = auto()
    VALIDATION_FAILED = auto()


@dataclass
class ApiError(Exception):
    status_code: int
    slug: ErrorSlug
    headers: dict[str, str] | None = None


class ErrorMessage(StrEnum):
    INVALID_SYNC_NUMBER = "Invalid sync number"
    INVALID_SYNC_TOKEN = "Invalid sync token"

    MISSING_DATABASE_URL = (
        "Set DATABASE_URL or run Alembic with uv run --env-file .env."
    )
