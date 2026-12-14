from dataclasses import dataclass, field
from os import getenv
from typing import Literal, Self
from urllib.parse import urlsplit

from auth.utils.provider_errors import ProviderUnavailable

ProviderName = Literal["google", "apple"]


@dataclass(frozen=True)
class ProviderSettings:
    client_id: str
    callback_url: str
    app_redirect_url: str

    @classmethod
    def from_env(cls, provider: ProviderName) -> Self:
        api_origin = require_https_url("AUTH_BASE_URL", origin_only=True).rstrip("/")
        return cls(
            client_id=require_setting(f"{provider.upper()}_OAUTH_CLIENT_ID"),
            callback_url=f"{api_origin}/auth/{provider}/callback",
            app_redirect_url=require_https_url("AUTH_APP_REDIRECT_URL"),
        )


@dataclass(frozen=True)
class AppleClientCredentials:
    team_id: str
    key_id: str
    private_key: str = field(repr=False)

    @classmethod
    def from_env(cls) -> Self:
        return cls(
            team_id=require_setting("APPLE_OAUTH_TEAM_ID"),
            key_id=require_setting("APPLE_OAUTH_KEY_ID"),
            private_key=require_setting("APPLE_OAUTH_PRIVATE_KEY").replace("\\n", "\n"),
        )


def load_google_client_secret() -> str:
    return require_setting("GOOGLE_OAUTH_CLIENT_SECRET")


def require_setting(name: str) -> str:
    value = getenv(name)
    if not value:
        raise ProviderUnavailable
    return value


def require_https_url(name: str, *, origin_only: bool = False) -> str:
    value = require_setting(name)
    try:
        url = urlsplit(value)
        if (
            url.scheme != "https"
            or not url.hostname
            or "@" in url.netloc
            or "?" in value
            or "#" in value
            or (origin_only and url.path not in {"", "/"})
        ):
            raise ProviderUnavailable
    except ValueError as error:
        raise ProviderUnavailable from error
    return value
