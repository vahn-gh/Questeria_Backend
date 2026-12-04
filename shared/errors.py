from enum import StrEnum


class ErrorMessage(StrEnum):
    INVALID_SYNC_NUMBER = "Invalid sync number"
    INVALID_SYNC_TOKEN = "Invalid sync token"

    INVALID_CREDENTIALS = "Could not validate credentials"

    MISSING_DATABASE_URL = (
        "Set DATABASE_URL or run Alembic with uv run --env-file .env."
    )
