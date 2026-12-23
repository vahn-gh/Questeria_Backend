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


class RefreshPayload(BaseModel):
    refresh_token: SecretStr


class AccessTokenResponse(BaseModel):
    access_token: str


class SessionTokenResponse(AccessTokenResponse):
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"


class ProviderSignInPayload(BaseModel):
    code_challenge: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{43}$")]


class ProviderSignInResponse(BaseModel):
    authorization_url: str


class ProviderHandoffPayload(BaseModel):
    code: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{43}$")]
    code_verifier: Annotated[
        str, StringConstraints(pattern=r"^[A-Za-z0-9._~-]{43,128}$")
    ]
