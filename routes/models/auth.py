from typing import Annotated, Literal

from pydantic import BaseModel, SecretStr, StringConstraints


class CredentialsPayload(BaseModel):
    username: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=64, pattern=r"^[^\x00]+$"
        ),
    ]
    password: SecretStr


class RegistrationPayload(CredentialsPayload):
    display_name: (
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True,
                min_length=2,
                max_length=32,
                pattern=r"^[\p{L}\p{M}\p{Nd} '’-]+$",
            ),
        ]
        | None
    ) = None


class SessionTokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
