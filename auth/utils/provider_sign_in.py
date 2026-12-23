from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe

from sqlalchemy.orm import Session

from auth.models import SessionTokenResponse
from auth.utils.provider_errors import InvalidProviderState, ProviderSignInRejected
from auth.utils.provider_id_tokens import ID_TOKEN_VERIFIERS, VerifiedProviderIdentity
from auth.utils.provider_settings import ProviderName, ProviderSettings
from auth.utils.provider_sign_in_repository import ProviderSignInRepository
from auth.utils.providers import OAUTH_CLIENTS, make_code_challenge
from auth.utils.sessions import hash_token, issue_session

PROVIDER_SIGN_IN_LIFETIME = timedelta(minutes=10)
SESSION_EXCHANGE_CODE_LIFETIME = timedelta(minutes=2)


class ProviderSignIn:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repository = ProviderSignInRepository(db)

    def start(self, provider: ProviderName, client_verifier_hash: str) -> str:
        settings = ProviderSettings.from_env(provider)
        oauth = OAUTH_CLIENTS[provider](settings)

        state = token_urlsafe(32)
        nonce = token_urlsafe(32)
        authorization = oauth.prepare_authorization(state, nonce)
        self.repository.save_pending_sign_in(
            state_hash=hash_token(state),
            provider=provider,
            nonce=nonce,
            provider_verifier=authorization.provider_verifier,
            client_verifier_hash=client_verifier_hash,
            expires_at=datetime.now(UTC) + PROVIDER_SIGN_IN_LIFETIME,
        )

        return authorization.url

    def finish_callback(
        self,
        provider: ProviderName,
        state: str | None,
        code: str | None,
        error: str | None,
    ) -> str:
        if state is None:
            raise InvalidProviderState

        settings = ProviderSettings.from_env(provider)
        identity, client_verifier_hash = self._verify_callback(
            provider, settings, state, code, error
        )

        session_exchange_code = token_urlsafe(32)
        self.repository.save_session_exchange_code(
            code_hash=hash_token(session_exchange_code),
            identity=identity,
            client_verifier_hash=client_verifier_hash,
            expires_at=datetime.now(UTC) + SESSION_EXCHANGE_CODE_LIFETIME,
        )
        return f"{settings.app_redirect_url}?code={session_exchange_code}"

    def _verify_callback(
        self,
        provider: ProviderName,
        settings: ProviderSettings,
        state: str,
        code: str | None,
        error: str | None,
    ) -> tuple[VerifiedProviderIdentity, str]:
        pending = self.repository.consume_pending_sign_in(
            provider, hash_token(state), datetime.now(UTC)
        )
        if pending is None:
            raise InvalidProviderState
        if error is not None or not code:
            raise ProviderSignInRejected

        oauth = OAUTH_CLIENTS[provider](settings)
        id_token = oauth.exchange_authorization_code(code, pending.provider_verifier)
        identity = ID_TOKEN_VERIFIERS[provider].verify(
            id_token, client_id=settings.client_id, expected_nonce=pending.nonce
        )

        return identity, pending.client_verifier_hash

    def exchange_session_code(
        self, code: str, client_verifier: str
    ) -> SessionTokenResponse | None:
        identity = self.repository.consume_session_exchange_code(
            code_hash=hash_token(code),
            client_verifier_hash=make_code_challenge(client_verifier),
            now=datetime.now(UTC),
        )
        if identity is None:
            return None

        user_id = self.repository.find_or_create_user(identity)

        # One commit for consuming the exchange code and issuing the session.
        return issue_session(self.db, user_id)
