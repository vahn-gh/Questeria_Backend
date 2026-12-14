from base64 import urlsafe_b64encode
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe
from urllib.parse import urlencode

import httpx
import jwt

from auth.utils.provider_errors import ProviderSignInRejected, ProviderUnavailable
from auth.utils.provider_settings import (
    AppleClientCredentials,
    ProviderName,
    ProviderSettings,
    load_google_client_secret,
)


@dataclass(frozen=True)
class ProviderAuthorization:
    url: str
    provider_verifier: str | None


def make_code_challenge(verifier: str) -> str:
    digest = sha256(verifier.encode("ascii")).digest()
    return urlsafe_b64encode(digest).decode("ascii").rstrip("=")


class ProviderOAuth:
    authorization_endpoint: str
    token_endpoint: str

    def __init__(self, settings: ProviderSettings) -> None:
        self.settings = settings

    def _build_authorization_url(self, state: str, nonce: str, **query: str) -> str:
        params = {
            "client_id": self.settings.client_id,
            "redirect_uri": self.settings.callback_url,
            "response_type": "code",
            "state": state,
            "nonce": nonce,
            **query,
        }
        return f"{self.authorization_endpoint}?{urlencode(params)}"

    def _request_id_token(
        self, code: str, client_secret: str, **token_fields: str
    ) -> str:
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self.settings.callback_url,
            "client_id": self.settings.client_id,
            "client_secret": client_secret,
            **token_fields,
        }

        try:
            response = httpx.post(self.token_endpoint, data=form, timeout=5)
            if response.status_code == 429 or response.status_code >= 500:
                raise ProviderUnavailable
            response.raise_for_status()
            id_token = response.json()["id_token"]
        except httpx.RequestError as error:
            raise ProviderUnavailable from error
        except (httpx.HTTPStatusError, KeyError, ValueError, TypeError) as error:
            raise ProviderSignInRejected from error

        if not isinstance(id_token, str):
            raise ProviderSignInRejected

        return id_token


class GoogleOAuth(ProviderOAuth):
    authorization_endpoint = "https://accounts.google.com/o/oauth2/v2/auth"
    token_endpoint = "https://oauth2.googleapis.com/token"

    def prepare_authorization(self, state: str, nonce: str) -> ProviderAuthorization:
        verifier = token_urlsafe(32)
        url = self._build_authorization_url(
            state,
            nonce,
            scope="openid",
            code_challenge=make_code_challenge(verifier),
            code_challenge_method="S256",
        )
        return ProviderAuthorization(url=url, provider_verifier=verifier)

    def exchange_authorization_code(
        self, code: str, provider_verifier: str | None
    ) -> str:
        if provider_verifier is None:
            raise ProviderSignInRejected
        return self._request_id_token(
            code, load_google_client_secret(), code_verifier=provider_verifier
        )


class AppleOAuth(ProviderOAuth):
    authorization_endpoint = "https://appleid.apple.com/auth/authorize"
    token_endpoint = "https://appleid.apple.com/auth/token"

    def prepare_authorization(self, state: str, nonce: str) -> ProviderAuthorization:
        url = self._build_authorization_url(state, nonce, response_mode="form_post")
        return ProviderAuthorization(url=url, provider_verifier=None)

    def exchange_authorization_code(
        self, code: str, _provider_verifier: str | None
    ) -> str:
        return self._request_id_token(code, self._sign_client_secret())

    def _sign_client_secret(self) -> str:
        credentials = AppleClientCredentials.from_env()
        now = datetime.now(UTC)

        try:
            return jwt.encode(
                {
                    "iss": credentials.team_id,
                    "sub": self.settings.client_id,
                    "aud": "https://appleid.apple.com",
                    "iat": now,
                    "exp": now + timedelta(minutes=5),
                },
                credentials.private_key,
                algorithm="ES256",
                headers={"kid": credentials.key_id},
            )
        except (jwt.PyJWTError, ValueError, TypeError) as error:
            raise ProviderUnavailable from error


OAUTH_CLIENTS: dict[ProviderName, type[GoogleOAuth] | type[AppleOAuth]] = {
    "google": GoogleOAuth,
    "apple": AppleOAuth,
}
