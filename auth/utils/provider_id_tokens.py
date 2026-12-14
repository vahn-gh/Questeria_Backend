from dataclasses import dataclass
from secrets import compare_digest

import jwt

from auth.utils.provider_errors import ProviderSignInRejected, ProviderUnavailable
from auth.utils.provider_settings import ProviderName


@dataclass(frozen=True)
class VerifiedProviderIdentity:
    issuer: str
    subject: str


class ProviderIdTokenVerifier:
    def __init__(self, issuers: tuple[str, ...], keys: jwt.PyJWKClient) -> None:
        self.issuers = issuers
        self.keys = keys

    def verify(
        self, id_token: str, *, client_id: str, expected_nonce: str
    ) -> VerifiedProviderIdentity:
        claims = self._decode_signed_claims(id_token, client_id)
        subject = claims["sub"]
        if not 0 < len(subject) <= 255 or not subject.isascii() or "\x00" in subject:
            raise ProviderSignInRejected

        nonce = claims["nonce"]
        if not isinstance(nonce, str) or not nonce.isascii():
            raise ProviderSignInRejected
        if not compare_digest(nonce, expected_nonce):
            raise ProviderSignInRejected

        if "azp" in claims and claims["azp"] != client_id:
            raise ProviderSignInRejected

        # Google allows two issuer spellings for the same provider account.
        return VerifiedProviderIdentity(issuer=self.issuers[0], subject=subject)

    def _decode_signed_claims(self, id_token: str, client_id: str) -> dict:
        try:
            if jwt.get_unverified_header(id_token).get("alg") != "RS256":
                raise ProviderSignInRejected

            key = self.keys.get_signing_key_from_jwt(id_token).key
            return jwt.decode(
                id_token,
                key,
                algorithms=["RS256"],
                issuer=self.issuers,
                audience=client_id,
                options={
                    "require": ["iss", "sub", "aud", "exp", "iat", "nonce"],
                    "strict_aud": True,
                },
            )
        except jwt.PyJWKClientConnectionError as error:
            raise ProviderUnavailable from error
        except (jwt.PyJWTError, KeyError, ValueError, TypeError) as error:
            raise ProviderSignInRejected from error


ID_TOKEN_VERIFIERS: dict[ProviderName, ProviderIdTokenVerifier] = {
    "google": ProviderIdTokenVerifier(
        issuers=("https://accounts.google.com", "accounts.google.com"),
        keys=jwt.PyJWKClient("https://www.googleapis.com/oauth2/v3/certs", timeout=5),
    ),
    "apple": ProviderIdTokenVerifier(
        issuers=("https://appleid.apple.com",),
        keys=jwt.PyJWKClient("https://appleid.apple.com/auth/keys", timeout=5),
    ),
}
