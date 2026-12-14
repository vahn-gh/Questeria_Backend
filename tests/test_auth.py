import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from unittest import SkipTest, TestCase
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select, update
from sqlalchemy.orm import Session

from main import app
from routes.constants.auth import MAX_SIGN_IN_ATTEMPTS
from shared.database.schema import AuthSession, PasswordCredential, SignInWindow, User
from shared.database.session import get_session


class AuthTests(TestCase):
    @classmethod
    def setUpClass(cls):
        database_url = os.getenv("TEST_DATABASE_URL")
        if not database_url:
            raise SkipTest("Set TEST_DATABASE_URL to run the PostgreSQL tests")
        cls.engine = create_engine(database_url)
        cls.addClassCleanup(cls.engine.dispose)

    def setUp(self):
        self.username = f"slice01-{uuid4()}"
        self.credentials = {"username": self.username, "password": "a test passphrase"}
        self.display_name = "Élodie O’Connor"
        self.registration = self.credentials | {
            "display_name": f" {self.display_name} "
        }
        self.client_host = str(uuid4())
        self.addCleanup(self.delete_test_records)

        def get_test_session() -> Iterator[Session]:
            with Session(self.engine) as session:
                yield session

        self.enterContext(
            patch.dict(app.dependency_overrides, {get_session: get_test_session})
        )
        self.client = self.enterContext(
            TestClient(app, client=(self.client_host, 50000))
        )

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

    def register(self) -> str:
        response = self.client.post("/auth/register", json=self.registration)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["token_type"], "bearer")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        return response.json()["access_token"]

    def sign_out(self, token: str):
        return self.client.post(
            "/auth/sign-out", headers={"Authorization": f"Bearer {token}"}
        )

    # Registration stores a password hash and an expiring session, not the token.
    def testRegistrationStoresHashes(self):
        token = self.register()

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
            self.assertGreater(session.expires_at, datetime.now(UTC))

    # The profile returns the sign-in username and trimmed display name.
    def testProfileReturnsUsernameAndDisplayName(self):
        token = self.register()

        response = self.client.get("/me", headers={"Authorization": f"Bearer {token}"})

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            response.json(),
            {"username": self.username, "display_name": self.display_name},
        )

    # The account profile requires a valid session.
    def testProfileRequiresASession(self):
        self.assertEqual(self.client.get("/me").status_code, 401)

    # An account without password credentials has no sign-in username.
    def testProfileReturnsNullWithoutPasswordCredentials(self):
        token = self.register()

        def delete_user(user_id):
            with self.engine.begin() as connection:
                connection.execute(delete(User).where(User.id == user_id))

        with self.engine.begin() as connection:
            user_id = connection.scalar(
                delete(PasswordCredential)
                .where(PasswordCredential.username == self.username)
                .returning(PasswordCredential.user_id)
            )
        self.addCleanup(delete_user, user_id)

        response = self.client.get("/me", headers={"Authorization": f"Bearer {token}"})

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            response.json(), {"username": None, "display_name": self.display_name}
        )

    # Registration works without a display name and the profile returns null.
    def testRegistrationAllowsNoDisplayName(self):
        registration = self.client.post("/auth/register", json=self.credentials)
        self.assertEqual(registration.status_code, 201, registration.text)
        token = registration.json()["access_token"]

        profile = self.client.get("/me", headers={"Authorization": f"Bearer {token}"})

        self.assertEqual(profile.status_code, 200, profile.text)
        self.assertEqual(
            profile.json(), {"username": self.username, "display_name": None}
        )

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

    # Registration rejects seven characters and accepts eight.
    def testRegistrationRequiresEightCharacters(self):
        for password, status_code in [("1234567", 422), ("12345678", 201)]:
            with self.subTest(length=len(password)):
                response = self.client.post(
                    "/auth/register", json=self.registration | {"password": password}
                )
                self.assertEqual(response.status_code, status_code, response.text)

    # A different capitalization cannot register the same username again.
    def testDuplicateUsernamesIgnoreCase(self):
        self.register()

        response = self.client.post(
            "/auth/register",
            json=self.registration | {"username": self.username.upper()},
        )

        self.assertEqual(response.status_code, 409)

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
            "/auth/sign-in", json=self.credentials | {"password": "wrong"}
        )

        self.assertEqual(unknown.status_code, 401)
        self.assertEqual(wrong.status_code, 401)
        self.assertEqual(unknown.json(), wrong.json())
        self.assertEqual(unknown.headers["WWW-Authenticate"], "Bearer")
        self.assertEqual(wrong.headers["WWW-Authenticate"], "Bearer")

    # A client that runs out of attempts can try again after the window expires.
    def testSignInLimitResets(self):
        self.register()
        for _ in range(MAX_SIGN_IN_ATTEMPTS):
            response = self.client.post(
                "/auth/sign-in", json=self.credentials | {"password": "wrong"}
            )
            self.assertEqual(response.status_code, 401)

        self.assertEqual(
            self.client.post("/auth/sign-in", json=self.credentials).status_code, 429
        )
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
                .where(AuthSession.token_hash == sha256(token.encode()).hexdigest())
                .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
            )

        self.assertEqual(self.client.post("/auth/sign-out").status_code, 401)
        self.assertEqual(self.sign_out("unknown-token").status_code, 401)
        self.assertEqual(self.sign_out(token).status_code, 401)

    # Signing out revokes only the session used to make the request.
    def testSignOutLeavesOtherSessionsActive(self):
        first = self.register()
        response = self.client.post("/auth/sign-in", json=self.credentials)
        self.assertEqual(response.status_code, 200, response.text)
        second = response.json()["access_token"]

        signed_out = self.sign_out(first)

        self.assertEqual(signed_out.status_code, 204)
        self.assertEqual(signed_out.content, b"")
        self.assertEqual(self.sign_out(first).status_code, 401)
        self.assertEqual(self.sign_out(second).status_code, 204)
