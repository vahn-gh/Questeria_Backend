import os
from base64 import urlsafe_b64encode
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe
from unittest import SkipTest, TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
)
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select, update
from sqlalchemy.orm import Session

from auth.constants.limits import MAX_SIGN_IN_ATTEMPTS
from main import app
from shared.database.schema import (
    AuthSession,
    PasswordCredential,
    PendingProviderSignIn,
    ProviderHandoff,
    ProviderIdentity,
    SignInWindow,
    User,
)
from shared.database.session import get_session


class AuthApiTests(TestCase):
    @classmethod
    def setUpClass(cls):
        database_url = os.getenv("TEST_DATABASE_URL")
        if not database_url:
            raise SkipTest("Set TEST_DATABASE_URL to run the PostgreSQL tests")
        cls.engine = create_engine(database_url)
        cls.addClassCleanup(cls.engine.dispose)

    def setUp(self):
        self.client_host = str(uuid4())

        def get_test_session() -> Iterator[Session]:
            with Session(self.engine) as session:
                yield session

        self.enterContext(
            patch.dict(app.dependency_overrides, {get_session: get_test_session})
        )
        self.client = self.enterContext(
            TestClient(app, client=(self.client_host, 50000))
        )

    def assert_bearer_error(self, response: httpx.Response, slug: str):
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json(), {"slug": slug})
        self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")


class AuthTests(AuthApiTests):
    def setUp(self):
        super().setUp()
        self.username = f"slice01-{uuid4()}"
        self.credentials = {"username": self.username, "password": "a test passphrase"}
        self.display_name = "Élodie O’Connor"
        self.registration = self.credentials | {
            "display_name": f" {self.display_name} "
        }
        self.addCleanup(self.delete_test_records)

    def delete_test_records(self):
        with self.engine.begin() as connection:
            connection.execute(
                delete(User).where(
                    User.id.in_(
                        select(PasswordCredential.user_id).where(
                            PasswordCredential.username == self.username
                        )
                    )
                )
            )
            connection.execute(
                delete(SignInWindow).where(SignInWindow.client_host == self.client_host)
            )

    def register_session(self) -> dict[str, str]:
        response = self.client.post("/auth/register", json=self.registration)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["token_type"], "bearer")
        self.assertEqual(response.headers["Cache-Control"], "no-store")

        return response.json()

    def register(self) -> str:
        return self.register_session()["access_token"]

    def refresh(self, token: str):
        return self.client.post("/auth/refresh", json={"refresh_token": token})

    def sign_out(self, token: str):
        return self.client.post(
            "/auth/sign-out", headers={"Authorization": f"Bearer {token}"}
        )

    # Registration stores a password hash and an expiring session, not the token.
    def testRegistrationStoresHashes(self):
        before = datetime.now(UTC)
        tokens = self.register_session()
        token = tokens["access_token"]

        with Session(self.engine) as db:
            credential = db.scalar(
                select(PasswordCredential).where(
                    PasswordCredential.username == self.username
                )
            )
            self.assertTrue(credential.password_hash.startswith("$argon2id$"))
            session = db.get(AuthSession, sha256(token.encode()).hexdigest())
            self.assertIsNone(db.get(AuthSession, token))
            self.assertEqual(session.user_id, credential.user_id)
            self.assertEqual(
                session.refresh_token_hash,
                sha256(tokens["refresh_token"].encode()).hexdigest(),
            )
            after = datetime.now(UTC)
            self.assertTrue(
                before <= session.access_expires_at - timedelta(minutes=15) <= after
            )
            self.assertTrue(
                before <= session.refresh_expires_at - timedelta(days=30) <= after
            )

    # The profile returns the account ID, username, and trimmed display name.
    def testProfileReturnsUsernameAndDisplayName(self):
        token = self.register()

        response = self.client.get("/me", headers={"Authorization": f"Bearer {token}"})

        self.assertEqual(response.status_code, 200, response.text)
        with Session(self.engine) as db:
            session = db.get(AuthSession, sha256(token.encode()).hexdigest())
            account_id = str(session.user_id)
        self.assertEqual(
            response.json(),
            {
                "account_id": account_id,
                "username": self.username,
                "display_name": self.display_name,
            },
        )

    # The account profile requires a valid session.
    def testProfileRequiresASession(self):
        self.assert_bearer_error(self.client.get("/me"), "invalid_access_token")

    # Registration works without a display name and the profile returns null.
    def testRegistrationAllowsNoDisplayName(self):
        registration = self.client.post("/auth/register", json=self.credentials)
        self.assertEqual(registration.status_code, 201, registration.text)
        token = registration.json()["access_token"]

        profile = self.client.get("/me", headers={"Authorization": f"Bearer {token}"})

        self.assertEqual(profile.status_code, 200, profile.text)
        self.assertEqual(profile.json()["username"], self.username)
        self.assertIsNone(profile.json()["display_name"])

    # Registration validates the display name when one is supplied.
    def testRegistrationRejectsInvalidDisplayNames(self):
        for fields in (
            {"display_name": "  "},
            {"display_name": "A"},
            {"display_name": "A" * 33},
            {"display_name": "Alex<script>"},
        ):
            with self.subTest(fields=fields):
                response = self.client.post(
                    "/auth/register", json=self.credentials | fields
                )
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json(), {"slug": "validation_failed"})

    # Registration rejects seven characters and accepts eight.
    def testRegistrationRequiresEightCharacters(self):
        for password, status_code in [("1234567", 422), ("12345678", 201)]:
            with self.subTest(length=len(password)):
                response = self.client.post(
                    "/auth/register", json=self.registration | {"password": password}
                )
                self.assertEqual(response.status_code, status_code, response.text)

                if status_code == 422:
                    self.assertEqual(
                        response.json(), {"slug": "invalid_registration_password"}
                    )

    # A different capitalization cannot register the same username again.
    def testDuplicateUsernamesIgnoreCase(self):
        self.register()

        response = self.client.post(
            "/auth/register",
            json=self.registration | {"username": self.username.upper()},
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {"slug": "username_taken"})

    # The same account can sign in using a different capitalization.
    def testSignInIgnoresUsernameCase(self):
        registered_token = self.register()
        response = self.client.post(
            "/auth/sign-in",
            json=self.credentials | {"username": self.username.upper()},
        )

        self.assertEqual(response.status_code, 200, response.text)
        token = response.json()["access_token"]
        self.assertNotEqual(token, registered_token)
        profiles = [
            self.client.get("/me", headers={"Authorization": f"Bearer {session_token}"})
            for session_token in (registered_token, token)
        ]
        self.assertEqual([profile.status_code for profile in profiles], [200, 200])
        self.assertEqual(
            profiles[0].json()["account_id"], profiles[1].json()["account_id"]
        )
        with Session(self.engine) as db:
            expected = db.get(
                AuthSession, sha256(registered_token.encode()).hexdigest()
            )
            session = db.get(AuthSession, sha256(token.encode()).hexdigest())
            self.assertEqual(session.user_id, expected.user_id)

    # An unknown username and a wrong password return the same error.
    def testInvalidCredentialsReturnTheSameError(self):
        self.register()
        unknown = self.client.post(
            "/auth/sign-in", json=self.credentials | {"username": str(uuid4())}
        )
        wrong = self.client.post(
            "/auth/sign-in", json=self.credentials | {"password": "wrong password"}
        )

        self.assert_bearer_error(unknown, "invalid_credentials")
        self.assert_bearer_error(wrong, "invalid_credentials")

    # A client that runs out of attempts can try again after the window expires.
    def testSignInLimitResets(self):
        self.register()
        for _ in range(MAX_SIGN_IN_ATTEMPTS):
            response = self.client.post(
                "/auth/sign-in", json=self.credentials | {"password": "wrong"}
            )
            self.assert_bearer_error(response, "invalid_credentials")

        limited = self.client.post("/auth/sign-in", json=self.credentials)
        self.assertEqual(limited.status_code, 429)
        self.assertEqual(limited.json(), {"slug": "too_many_sign_in_attempts"})
        with self.engine.begin() as connection:
            connection.execute(
                update(SignInWindow)
                .where(SignInWindow.client_host == self.client_host)
                .values(resets_at=datetime.now(UTC) - timedelta(seconds=1))
            )
        self.assertEqual(
            self.client.post("/auth/sign-in", json=self.credentials).status_code, 200
        )

    # Signing out requires a valid, unexpired Questeria session.
    def testSignOutRejectsMissingInvalidAndExpiredTokens(self):
        token = self.register()
        with self.engine.begin() as connection:
            connection.execute(
                update(AuthSession)
                .where(
                    AuthSession.access_token_hash == sha256(token.encode()).hexdigest()
                )
                .values(access_expires_at=datetime.now(UTC) - timedelta(seconds=1))
            )

        self.assert_bearer_error(
            self.client.post("/auth/sign-out"), "invalid_access_token"
        )
        self.assert_bearer_error(self.sign_out("unknown-token"), "invalid_access_token")
        self.assert_bearer_error(self.sign_out(token), "invalid_access_token")

    # The stable refresh token can recover a lost response without extending its life.
    def testRenewalReplacesOnlyTheAccessToken(self):
        tokens = self.register_session()
        access = tokens["access_token"]
        refresh = tokens["refresh_token"]
        with Session(self.engine) as db:
            session = db.get(AuthSession, sha256(access.encode()).hexdigest())
            account_id = str(session.user_id)
            expires = session.refresh_expires_at
            session.access_expires_at = datetime.now(UTC)
            db.commit()

        self.assertEqual(self.sign_out(access).status_code, 401)
        renewed = self.refresh(refresh)
        self.assertEqual(renewed.status_code, 200, renewed.text)
        self.assertEqual(renewed.headers["Cache-Control"], "no-store")
        self.assertEqual(set(renewed.json()), {"access_token"})
        first = renewed.json()["access_token"]
        self.assertNotEqual(first, access)
        second = self.refresh(refresh).json()["access_token"]
        self.assertEqual(self.sign_out(first).status_code, 401)
        profile = self.client.get("/me", headers={"Authorization": f"Bearer {second}"})
        self.assertEqual(profile.json()["account_id"], account_id)
        with Session(self.engine) as db:
            session = db.get(AuthSession, sha256(second.encode()).hexdigest())
            self.assertEqual(session.refresh_expires_at, expires)

    # Neither the wrong token type nor an expired refresh token is accepted.
    def testRefreshRequiresAValidRefreshToken(self):
        tokens = self.register_session()
        access = tokens["access_token"]
        refresh = tokens["refresh_token"]
        self.assert_bearer_error(self.sign_out(refresh), "invalid_access_token")
        self.assert_bearer_error(self.refresh(access), "session_expired")
        self.assert_bearer_error(self.refresh("unknown"), "session_expired")
        with Session(self.engine) as db:
            session = db.get(AuthSession, sha256(access.encode()).hexdigest())
            session.refresh_expires_at = datetime.now(UTC)
            db.commit()

        self.assert_bearer_error(self.refresh(refresh), "session_expired")

    # Signing out revokes both tokens for only the session used to make the request.
    def testSignOutLeavesOtherSessionsActive(self):
        tokens = self.register_session()
        first = tokens["access_token"]
        response = self.client.post("/auth/sign-in", json=self.credentials)
        self.assertEqual(response.status_code, 200, response.text)
        second = response.json()["access_token"]

        signed_out = self.sign_out(first)

        self.assertEqual(signed_out.status_code, 204)
        self.assertEqual(signed_out.content, b"")
        self.assertEqual(self.sign_out(first).status_code, 401)
        self.assertEqual(self.refresh(tokens["refresh_token"]).status_code, 401)
        profile = self.client.get("/me", headers={"Authorization": f"Bearer {second}"})
        self.assertEqual(profile.status_code, 200)
        renewed = self.refresh(response.json()["refresh_token"])
        self.assertEqual(renewed.status_code, 200)
        self.assertEqual(self.sign_out(renewed.json()["access_token"]).status_code, 204)


class ProviderAuthTests(AuthApiTests):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.provider_key = rsa.generate_private_key(
            public_exponent=65537, key_size=2048
        )
        cls.other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.apple_client_key = ec.generate_private_key(ec.SECP256R1())

    def setUp(self):
        super().setUp()
        self.verifier = token_urlsafe(32)
        self.subject = str(uuid4())
        self.other_subject = str(uuid4())
        self.states = []
        self.handoffs = []
        self.addCleanup(self.delete_provider_records)
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "AUTH_BASE_URL": "https://api.example.test",
                    "AUTH_APP_REDIRECT_URL": "https://app.example.test/sign-in/complete",
                    "GOOGLE_OAUTH_CLIENT_ID": "google-client",
                    "GOOGLE_OAUTH_CLIENT_SECRET": "google-secret",
                    "APPLE_OAUTH_CLIENT_ID": "apple-client",
                    "APPLE_OAUTH_TEAM_ID": "TEAM",
                    "APPLE_OAUTH_KEY_ID": "APPLEKEY",
                    "APPLE_OAUTH_PRIVATE_KEY": self.apple_client_key.private_bytes(
                        Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()
                    ).decode(),
                },
            )
        )
        self.post_token = self.enterContext(patch("auth.utils.providers.httpx.post"))
        key = jwt.algorithms.RSAAlgorithm.to_jwk(
            self.provider_key.public_key(), as_dict=True
        ) | {"kid": "provider-key", "alg": "RS256"}
        self.enterContext(
            patch.object(
                jwt.PyJWKClient, "get_jwk_set", return_value=jwt.PyJWKSet([key])
            )
        )

    def delete_provider_records(self):
        with self.engine.begin() as connection:
            connection.execute(
                delete(PendingProviderSignIn).where(
                    PendingProviderSignIn.state_hash.in_(self.states)
                )
            )
            connection.execute(
                delete(ProviderHandoff).where(
                    ProviderHandoff.code_hash.in_(self.handoffs)
                )
            )
            connection.execute(
                delete(User).where(
                    User.id.in_(
                        select(ProviderIdentity.user_id).where(
                            ProviderIdentity.subject.in_(
                                [self.subject, self.other_subject]
                            )
                        )
                    )
                )
            )

    def start_provider(self, provider="google"):
        challenge = urlsafe_b64encode(sha256(self.verifier.encode()).digest()).decode()
        response = self.client.post(
            f"/auth/{provider}/start", json={"code_challenge": challenge.rstrip("=")}
        )
        self.assertEqual(response.status_code, 200, response.text)
        url = urlsplit(response.json()["authorization_url"])
        params = {name: values[0] for name, values in parse_qs(url.query).items()}
        self.states.append(sha256(params["state"].encode()).hexdigest())
        return url, params

    def fake_provider_token(self, provider, nonce, *, wrong_signature=False, **claims):
        now = datetime.now(UTC)
        issuers = {
            "google": "https://accounts.google.com",
            "apple": "https://appleid.apple.com",
        }
        token = jwt.encode(
            {
                "iss": issuers[provider],
                "sub": self.subject,
                "aud": f"{provider}-client",
                "iat": now,
                "exp": now + timedelta(minutes=5),
                "nonce": nonce,
                "email": "same@example.test",
                "email_verified": True,
            }
            | claims,
            self.other_key if wrong_signature else self.provider_key,
            algorithm="RS256",
            headers={"kid": "provider-key"},
        )
        self.post_token.return_value = httpx.Response(
            200,
            json={"id_token": token},
            request=httpx.Request("POST", "https://provider.example.test/token"),
        )
        return token

    def callback(self, provider, state):
        fields = {"state": state, "code": "provider-code"}
        if provider == "apple":
            return self.client.post(
                "/auth/apple/callback", data=fields, follow_redirects=False
            )
        return self.client.get(
            "/auth/google/callback", params=fields, follow_redirects=False
        )

    def read_handoff(self, callback_response):
        self.assertEqual(callback_response.status_code, 303, callback_response.text)
        redirect = urlsplit(callback_response.headers["Location"])
        self.assertEqual(
            (redirect.scheme, redirect.netloc, redirect.path),
            ("https", "app.example.test", "/sign-in/complete"),
        )
        fields = parse_qs(redirect.query)
        self.assertEqual(set(fields), {"code"})
        code = fields["code"][0]
        self.handoffs.append(sha256(code.encode()).hexdigest())
        return code

    def exchange(self, code, verifier=None):
        if verifier is None:
            verifier = self.verifier
        return self.client.post(
            "/auth/exchange", json={"code": code, "code_verifier": verifier}
        )

    def sign_in_with_provider(self, provider, **claims):
        _, params = self.start_provider(provider)
        self.fake_provider_token(provider, params["nonce"], **claims)
        code = self.read_handoff(self.callback(provider, params["state"]))
        response = self.exchange(code)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["token_type"], "bearer")
        return response.json()["access_token"]

    def session_user_id(self, token):
        with Session(self.engine) as db:
            session = db.get(AuthSession, sha256(token.encode()).hexdigest())
            return session.user_id

    # Google uses PKCE and a returning subject keeps the original account.
    def testGoogleSignInReusesTheAccount(self):
        url, params = self.start_provider()
        self.assertEqual(url.hostname, "accounts.google.com")
        self.assertEqual(params["code_challenge_method"], "S256")
        self.assertEqual(params["response_type"], "code")
        id_token = self.fake_provider_token("google", params["nonce"])
        code = self.read_handoff(self.callback("google", params["state"]))

        self.assertEqual(
            self.post_token.call_args.args[0], "https://oauth2.googleapis.com/token"
        )
        form = self.post_token.call_args.kwargs["data"]
        self.assertEqual(form["redirect_uri"], params["redirect_uri"])
        challenge = (
            urlsafe_b64encode(sha256(form["code_verifier"].encode()).digest())
            .decode()
            .rstrip("=")
        )
        self.assertEqual(challenge, params["code_challenge"])
        self.assertNotEqual(form["code_verifier"], self.verifier)

        first = self.exchange(code)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertTrue(first.json()["refresh_token"])
        token = first.json()["access_token"]
        second = self.sign_in_with_provider("google", iss="accounts.google.com")
        self.assertNotEqual(token, second)
        self.assertEqual(self.session_user_id(token), self.session_user_id(second))
        profile = self.client.get("/me", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(profile.status_code, 200, profile.text)
        self.assertEqual(
            profile.json(),
            {
                "account_id": str(self.session_user_id(token)),
                "username": None,
                "display_name": None,
            },
        )
        self.assertEqual(
            self.client.get(
                "/me", headers={"Authorization": f"Bearer {id_token}"}
            ).status_code,
            401,
        )

    # Apple uses a form callback and an ES256 client secret without merging emails.
    def testMatchingEmailsDoNotLinkAccounts(self):
        google = self.sign_in_with_provider("google")
        other = self.sign_in_with_provider("google", sub=self.other_subject)
        url, params = self.start_provider("apple")
        self.assertEqual(url.hostname, "appleid.apple.com")
        self.assertEqual(params["response_mode"], "form_post")
        self.assertNotIn("code_challenge", params)
        self.fake_provider_token("apple", params["nonce"])
        code = self.read_handoff(self.callback("apple", params["state"]))
        self.assertEqual(
            self.post_token.call_args.args[0], "https://appleid.apple.com/auth/token"
        )
        form = self.post_token.call_args.kwargs["data"]
        self.assertNotIn("code_verifier", form)
        secret = jwt.decode(
            form["client_secret"],
            self.apple_client_key.public_key(),
            algorithms=["ES256"],
            audience="https://appleid.apple.com",
            issuer="TEAM",
        )
        self.assertEqual(secret["sub"], "apple-client")
        self.assertEqual(
            jwt.get_unverified_header(form["client_secret"])["kid"], "APPLEKEY"
        )
        apple = self.exchange(code)
        self.assertEqual(apple.status_code, 200, apple.text)
        apple_token = apple.json()["access_token"]
        self.assertEqual(
            len(
                {self.session_user_id(token) for token in (google, other, apple_token)}
            ),
            3,
        )
        self.assertEqual(
            self.session_user_id(apple_token),
            self.session_user_id(self.sign_in_with_provider("apple")),
        )

    # Provider outages are not rejected credentials.
    def testProviderOutageReturnsUnavailable(self):
        _, params = self.start_provider()
        self.post_token.return_value = httpx.Response(503)

        response = self.callback("google", params["state"])

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"slug": "provider_sign_in_unavailable"})

    # Invalid signature, issuer, audience, expiry, or nonce never creates a handoff.
    def testInvalidProviderTokensAreRejected(self):
        for overrides in (
            {"wrong_signature": True},
            {"iss": "https://wrong.example.test"},
            {"aud": "wrong-client"},
            {"exp": datetime.now(UTC) - timedelta(seconds=1)},
            {"nonce": "wrong-nonce"},
        ):
            with self.subTest(overrides=overrides):
                _, params = self.start_provider()
                claims = {"nonce": params["nonce"]} | overrides
                self.fake_provider_token("google", **claims)
                response = self.callback("google", params["state"])
                self.assertEqual(response.status_code, 401, response.text)
                self.assertEqual(response.json(), {"slug": "provider_sign_in_failed"})
                self.assertNotIn("Location", response.headers)

                replay = self.callback("google", params["state"])
                self.assertEqual(replay.status_code, 400)
                self.assertEqual(replay.json(), {"slug": "invalid_sign_in_state"})

    # State is tied to one provider and expires before it can be used again.
    def testStateIsProviderBoundAndExpires(self):
        _, params = self.start_provider()
        self.assertEqual(self.callback("apple", params["state"]).status_code, 400)
        with self.engine.begin() as connection:
            connection.execute(
                update(PendingProviderSignIn)
                .where(PendingProviderSignIn.state_hash == self.states[-1])
                .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
            )
        self.assertEqual(self.callback("google", params["state"]).status_code, 400)
        self.post_token.assert_not_called()

    # A handoff needs the initiating app's verifier and can only be used once.
    def testHandoffRequiresTheVerifierAndCannotBeReused(self):
        _, params = self.start_provider()
        self.fake_provider_token("google", params["nonce"])
        code = self.read_handoff(self.callback("google", params["state"]))

        self.assertEqual(self.callback("google", params["state"]).status_code, 400)
        self.assert_bearer_error(
            self.exchange(code, token_urlsafe(32)), "provider_sign_in_failed"
        )
        self.assertEqual(self.exchange(code).status_code, 200)
        self.assertEqual(self.exchange(code).status_code, 401)

    # An expired app handoff no longer issues a Questeria session.
    def testExpiredHandoffIsRejected(self):
        _, params = self.start_provider()
        self.fake_provider_token("google", params["nonce"])
        code = self.read_handoff(self.callback("google", params["state"]))
        with self.engine.begin() as connection:
            connection.execute(
                update(ProviderHandoff)
                .where(ProviderHandoff.code_hash == self.handoffs[-1])
                .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
            )
        self.assertEqual(self.exchange(code).status_code, 401)
