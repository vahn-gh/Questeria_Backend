from base64 import b64decode, b64encode

from shared.errors import ErrorMessage

# PostgreSQL stores sync numbers in a signed 64-bit bigint.
MAX_SYNC_NUMBER = 2**63 - 1
MAX_SYNC_NUMBER_DIGITS = len(str(MAX_SYNC_NUMBER))


def encode_sync_token(sync_number: int) -> str:
    if (
        not isinstance(sync_number, int)
        or isinstance(sync_number, bool)
        or not 0 <= sync_number <= MAX_SYNC_NUMBER
    ):
        raise ValueError(ErrorMessage.INVALID_SYNC_NUMBER.value)

    return b64encode(str(sync_number).encode("ascii")).decode("ascii")


def decode_sync_token(token: str) -> int:
    try:
        raw = b64decode(token, validate=True)
    except ValueError as error:
        raise ValueError(ErrorMessage.INVALID_SYNC_TOKEN.value) from error

    if len(raw) > MAX_SYNC_NUMBER_DIGITS or not raw.isdigit():
        raise ValueError(ErrorMessage.INVALID_SYNC_TOKEN.value)

    sync_number = int(raw)
    if sync_number > MAX_SYNC_NUMBER or encode_sync_token(sync_number) != token:
        raise ValueError(ErrorMessage.INVALID_SYNC_TOKEN.value)

    return sync_number
