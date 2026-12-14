from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from auth.utils.provider_id_tokens import VerifiedProviderIdentity
from auth.utils.provider_settings import ProviderName
from shared.database.schema import (
    PendingProviderSignIn,
    ProviderHandoff,
    ProviderIdentity,
    User,
)


@dataclass(frozen=True)
class ConsumedProviderSignIn:
    nonce: str
    provider_verifier: str | None
    client_verifier_hash: str


class ProviderSignInRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def save_pending_sign_in(
        self,
        *,
        state_hash: str,
        provider: ProviderName,
        nonce: str,
        provider_verifier: str | None,
        client_verifier_hash: str,
        expires_at: datetime,
    ) -> None:
        self.db.add(
            PendingProviderSignIn(
                state_hash=state_hash,
                provider=provider,
                nonce=nonce,
                provider_verifier=provider_verifier,
                client_verifier_hash=client_verifier_hash,
                expires_at=expires_at,
            )
        )
        self.db.commit()

    def consume_pending_sign_in(
        self, provider: ProviderName, state_hash: str, now: datetime
    ) -> ConsumedProviderSignIn | None:
        row = self.db.execute(
            delete(PendingProviderSignIn)
            .where(
                PendingProviderSignIn.state_hash == state_hash,
                PendingProviderSignIn.provider == provider,
                PendingProviderSignIn.expires_at > now,
            )
            .returning(
                PendingProviderSignIn.nonce,
                PendingProviderSignIn.provider_verifier,
                PendingProviderSignIn.client_verifier_hash,
            )
        ).one_or_none()

        # Spend state before making the outbound provider request.
        self.db.commit()

        if row is None:
            return None

        nonce, provider_verifier, client_verifier_hash = row
        return ConsumedProviderSignIn(nonce, provider_verifier, client_verifier_hash)

    def save_session_exchange_code(
        self,
        *,
        code_hash: str,
        identity: VerifiedProviderIdentity,
        client_verifier_hash: str,
        expires_at: datetime,
    ) -> None:
        self.db.add(
            ProviderHandoff(
                code_hash=code_hash,
                issuer=identity.issuer,
                subject=identity.subject,
                client_verifier_hash=client_verifier_hash,
                expires_at=expires_at,
            )
        )
        self.db.commit()

    def consume_session_exchange_code(
        self, code_hash: str, client_verifier_hash: str, now: datetime
    ) -> VerifiedProviderIdentity | None:
        row = self.db.execute(
            delete(ProviderHandoff)
            .where(
                ProviderHandoff.code_hash == code_hash,
                ProviderHandoff.client_verifier_hash == client_verifier_hash,
                ProviderHandoff.expires_at > now,
            )
            .returning(ProviderHandoff.issuer, ProviderHandoff.subject)
        ).one_or_none()

        if row is None:
            return None

        issuer, subject = row
        return VerifiedProviderIdentity(issuer=issuer, subject=subject)

    def find_or_create_user(self, identity: VerifiedProviderIdentity) -> UUID:
        existing_user = select(ProviderIdentity.user_id).where(
            ProviderIdentity.issuer == identity.issuer,
            ProviderIdentity.subject == identity.subject,
        )
        user_id = self.db.scalar(existing_user)
        if user_id is not None:
            return user_id

        user = User()
        self.db.add(user)
        self.db.flush()
        user_id = self.db.scalar(
            insert(ProviderIdentity)
            .values(issuer=identity.issuer, subject=identity.subject, user_id=user.id)
            .on_conflict_do_nothing(
                index_elements=[ProviderIdentity.issuer, ProviderIdentity.subject]
            )
            .returning(ProviderIdentity.user_id)
        )
        if user_id is not None:
            return user_id

        # A concurrent POST /auth/exchange linked this provider account first.
        self.db.delete(user)
        return self.db.execute(existing_user).scalar_one()
