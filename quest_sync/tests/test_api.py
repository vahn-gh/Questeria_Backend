import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from time import monotonic, sleep
from unittest import SkipTest, TestCase
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import Update, create_engine, delete, text, update
from sqlalchemy.orm import Session

from auth.utils.sessions import issue_session
from main import app
from quest_sync.models import UpsertLocalUpdate
from quest_sync.utils.quest_writer import QuestWriter
from quest_sync.utils.sync_tokens import decode_sync_token
from shared.database.schema import Quest, User
from shared.database.session import get_session

SYNC_PATH = "/sync/quests"


def new_quest(label: str = "Collect potions") -> dict:
    return {
        "id": str(uuid4()),
        "label": label,
        "description": None,
        "percentage": 10,
        "sketch": {"kind": "Preset", "preset": "Potion"},
        "xp": 42,
        "created_at": "2026-10-01T10:00:00Z",
    }


def upsert(quest: dict) -> dict:
    return {"type": "Upsert", "quest": quest}


def delete_quest(quest_id: str) -> dict:
    return {"type": "Delete", "id": quest_id}


def expiry_threshold_update(user_id: UUID, sync_number: int) -> Update:
    return (
        update(User)
        .where(User.id == user_id)
        .values(min_valid_quest_sync_number=sync_number)
    )


class QuestSyncApiTests(TestCase):
    @classmethod
    def setUpClass(cls):
        database_url = os.getenv("TEST_DATABASE_URL")
        if not database_url:
            raise SkipTest("Set TEST_DATABASE_URL to run the PostgreSQL tests")

        cls.engine = create_engine(database_url)
        cls.addClassCleanup(cls.engine.dispose)

    def setUp(self):
        self.user_id, token = self.create_signed_in_user()

        def get_test_session() -> Iterator[Session]:
            with Session(self.engine) as session:
                yield session

        self.enterContext(
            patch.dict(app.dependency_overrides, {get_session: get_test_session})
        )
        self.client = self.enterContext(
            TestClient(app, headers={"Authorization": f"Bearer {token}"})
        )

    def create_signed_in_user(self) -> tuple[UUID, str]:
        user_id = uuid4()
        with Session(self.engine) as session:
            session.add(User(id=user_id))
            session.flush()
            token = issue_session(session, user_id).access_token
        self.addCleanup(self.delete_test_user, user_id)
        return user_id, token

    def delete_test_user(self, user_id: UUID):
        with self.engine.begin() as connection:
            connection.execute(delete(Quest).where(Quest.user_id == user_id))
            connection.execute(delete(User).where(User.id == user_id))

    def post_updates(self, *updates: dict, headers: dict[str, str] | None = None):
        response = self.client.post(
            SYNC_PATH, json={"updates": list(updates)}, headers=headers
        )

        self.assertEqual(response.status_code, 204, response.text)
        self.assertEqual(response.content, b"")

    def fetch_batch(
        self, sync_token: str | None = None, *, headers: dict[str, str] | None = None
    ) -> dict:
        params = {} if sync_token is None else {"sync_token": sync_token}
        response = self.client.get(SYNC_PATH, params=params, headers=headers)

        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    # Neither sync endpoint accepts a missing or invalid session token.
    def testQuestSyncRequiresAValidSession(self):
        del self.client.headers["Authorization"]
        for headers in ({}, {"Authorization": "Bearer invalid"}):
            with self.subTest(headers=headers):
                read = self.client.get(SYNC_PATH, headers=headers)
                write = self.client.post(
                    SYNC_PATH, json={"updates": [upsert(new_quest())]}, headers=headers
                )
                for response in (read, write):
                    self.assertEqual(response.status_code, 401, response.text)
                    self.assertEqual(response.json(), {"slug": "invalid_access_token"})
                    self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")

    # Users can read, edit, and delete quests with the same ID independently.
    def testUsersSyncTheSameQuestIdIndependently(self):
        _, other_token = self.create_signed_in_user()
        other_headers = {"Authorization": f"Bearer {other_token}"}
        quest = new_quest("First user's quest")
        quest_id = quest["id"]

        self.post_updates(upsert(quest))
        self.assertEqual(self.fetch_batch(headers=other_headers)["quests"], [])

        # An unknown quest ID for the second user cannot delete the first user's quest.
        self.post_updates(delete_quest(quest_id), headers=other_headers)
        self.assertEqual(self.fetch_batch()["quests"][0]["label"], quest["label"])

        other_quest = quest | {
            "label": "Second user's quest",
            "user_id": str(self.user_id),
        }
        self.post_updates(upsert(other_quest), headers=other_headers)
        self.post_updates(upsert(quest | {"label": "First user's edit"}))
        self.assertEqual(
            self.fetch_batch(headers=other_headers)["quests"][0]["label"],
            other_quest["label"],
        )

        self.post_updates(delete_quest(quest_id), headers=other_headers)
        other_batch = self.fetch_batch(headers=other_headers)
        self.assertEqual(other_batch["quests"], [])
        self.assertEqual(other_batch["deleted_ids"], [quest_id])

        first_batch = self.fetch_batch()
        self.assertEqual(first_batch["quests"][0]["label"], "First user's edit")
        self.assertEqual(first_batch["deleted_ids"], [])

    # POST returns 204 and GET returns the saved quest.
    def test_post_returns_204_and_get_returns_the_saved_quest(self):
        quest = new_quest()

        self.post_updates(upsert(quest))
        batch = self.fetch_batch()

        self.assertEqual(len(batch["quests"]), 1)
        saved = batch["quests"][0]
        self.assertEqual(saved, quest | {"updated_at": saved["updated_at"]})
        self.assertEqual(batch["deleted_ids"], [])

    # Valid updates before and after an invalid update apply in order.
    def test_valid_updates_on_both_sides_of_an_invalid_update_apply_in_order(self):
        first = new_quest("First")
        invalid = new_quest() | {"percentage": 101}
        last = new_quest("Last")

        self.post_updates(upsert(first), upsert(invalid), upsert(last))

        self.assertEqual(
            [quest["id"] for quest in self.fetch_batch()["quests"]],
            [first["id"], last["id"]],
        )

    # An all-invalid batch returns 204 and saves nothing.
    def test_all_invalid_batch_returns_204_and_saves_nothing(self):
        before = self.fetch_batch()

        self.post_updates(
            upsert(new_quest() | {"percentage": 101}), delete_quest("bad-id")
        )

        self.assertEqual(self.fetch_batch(), before)

    # A malformed request returns 422 and saves nothing.
    def test_malformed_request_returns_422_and_saves_nothing(self):
        before = self.fetch_batch()

        for body in ('{"updates": [', '{"updates": {}}'):
            with self.subTest(body=body):
                response = self.client.post(
                    SYNC_PATH,
                    content=body,
                    headers={"Content-Type": "application/json"},
                )

                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json(), {"slug": "validation_failed"})
                self.assertEqual(self.fetch_batch(), before)

    # Repeated updates return only the latest quest state.
    def test_repeated_updates_return_only_the_latest_quest_state(self):
        quest = new_quest()
        self.post_updates(upsert(quest))
        before = self.fetch_batch()

        self.post_updates(
            upsert(quest),
            upsert(quest | {"label": "Edited"}),
            upsert(quest | {"label": "Latest"}),
        )

        batch = self.fetch_batch(before["next_sync_token"])
        self.assertEqual(
            [(saved["id"], saved["label"]) for saved in batch["quests"]],
            [(quest["id"], "Latest")],
        )
        self.assertNotEqual(batch["next_sync_token"], before["next_sync_token"])
        self.assertEqual(self.fetch_batch(), batch)

    # Deleting a quest returns its ID in the list of deletions.
    def test_deleting_a_quest_returns_its_id_in_deleted_ids(self):
        quest = new_quest()
        self.post_updates(upsert(quest))
        before = self.fetch_batch()

        self.post_updates(delete_quest(quest["id"]))
        batch = self.fetch_batch(before["next_sync_token"])

        self.assertEqual(batch["quests"], [])
        self.assertEqual(batch["deleted_ids"], [quest["id"]])

    # Upserting a deleted quest makes it active again.
    def test_upserting_a_deleted_quest_makes_it_active_again(self):
        quest = new_quest()
        self.post_updates(upsert(quest), delete_quest(quest["id"]))
        deleted = self.fetch_batch()
        self.assertEqual(deleted["deleted_ids"], [quest["id"]])

        self.post_updates(upsert(quest | {"label": "Restored"}))
        batch = self.fetch_batch(deleted["next_sync_token"])

        self.assertEqual(
            [(saved["id"], saved["label"]) for saved in batch["quests"]],
            [(quest["id"], "Restored")],
        )
        self.assertEqual(batch["deleted_ids"], [])
        self.assertEqual(self.fetch_batch(), batch)

    # Deleting an unknown quest produces no change.
    def test_deleting_an_unknown_quest_produces_no_change(self):
        self.post_updates(upsert(new_quest()))
        before = self.fetch_batch()

        self.post_updates(delete_quest(str(uuid4())))

        self.assertEqual(self.fetch_batch(), before)

    # A full fetch pages through quests and deletions without gaps or duplicates.
    def test_full_fetch_paginates_quests_and_deletions_without_gaps_or_duplicates(self):
        quests = [new_quest() for _ in range(201)]
        deleted_ids = {quest["id"] for quest in quests[::3]}
        updates = []
        for quest in quests:
            updates.append(upsert(quest))
            if quest["id"] in deleted_ids:
                updates.append(delete_quest(quest["id"]))
        self.post_updates(*updates)

        token = None
        for start in range(0, len(quests), 100):
            with self.subTest(start=start):
                batch = self.fetch_batch(token)
                page_ids = [quest["id"] for quest in quests[start : start + 100]]
                self.assertEqual(
                    [quest["id"] for quest in batch["quests"]],
                    [quest_id for quest_id in page_ids if quest_id not in deleted_ids],
                )
                self.assertEqual(
                    batch["deleted_ids"],
                    [quest_id for quest_id in page_ids if quest_id in deleted_ids],
                )
                self.assertIs(batch["has_more"], start + 100 < len(quests))
                token = batch["next_sync_token"]

    # An empty page keeps the sync token unchanged.
    def test_empty_page_keeps_the_sync_token_unchanged(self):
        self.post_updates(upsert(new_quest()), upsert(new_quest()))
        token = self.fetch_batch()["next_sync_token"]

        self.assertEqual(
            self.fetch_batch(token),
            {
                "quests": [],
                "deleted_ids": [],
                "next_sync_token": token,
                "has_more": False,
            },
        )

    # A malformed token returns 400.
    def test_malformed_token_returns_400(self):
        response = self.client.get(SYNC_PATH, params={"sync_token": "%%%"})

        self.assertEqual(response.status_code, 400, response.text)
        self.assertEqual(response.json(), {"slug": "invalid_sync_token"})

    # A token below the expiry threshold returns 410.
    def test_token_below_expiry_threshold_returns_410(self):
        self.post_updates(upsert(new_quest()))
        token = self.fetch_batch()["next_sync_token"]
        with self.engine.begin() as connection:
            connection.execute(
                expiry_threshold_update(self.user_id, decode_sync_token(token) + 1)
            )

        response = self.client.get(SYNC_PATH, params={"sync_token": token})

        self.assertEqual(response.status_code, 410, response.text)
        self.assertEqual(response.json(), {"slug": "sync_token_expired"})

    # A fetch without a token starts from the beginning despite the expiry threshold.
    def test_fetch_without_a_token_starts_from_the_beginning_despite_expiry_threshold(
        self,
    ):
        self.post_updates(upsert(new_quest()))
        before = self.fetch_batch()
        with self.engine.begin() as connection:
            connection.execute(
                expiry_threshold_update(
                    self.user_id, decode_sync_token(before["next_sync_token"]) + 1
                )
            )

        self.assertEqual(self.fetch_batch(), before)

    # The second writer waits for the first to commit; changes appear in sync order.
    def test_second_writer_waits_for_first_commit_and_changes_fetch_in_sync_order(self):
        first = UpsertLocalUpdate.model_validate(upsert(new_quest("First")))
        second = UpsertLocalUpdate.model_validate(upsert(new_quest("Second")))
        second_pid = Queue[int]()

        def save_second_quest():
            with self.engine.begin() as connection, Session(bind=connection) as session:
                connection.execute(text("SET LOCAL statement_timeout = '10s'"))
                second_pid.put(connection.scalar(text("SELECT pg_backend_pid()")))
                QuestWriter(session).save_local_updates(self.user_id, [second])

        with ThreadPoolExecutor(max_workers=1) as executor:
            # Keep the first write and its lock uncommitted after QuestWriter returns.
            with self.engine.begin() as connection, Session(bind=connection) as session:
                QuestWriter(session).save_local_updates(self.user_id, [first])
                first_pid = connection.scalar(text("SELECT pg_backend_pid()"))
                pending = executor.submit(save_second_quest)
                pid = second_pid.get(timeout=5)

                deadline = monotonic() + 5
                while first_pid not in connection.scalar(
                    text("SELECT pg_blocking_pids(:pid)"), {"pid": pid}
                ):
                    if pending.done():
                        pending.result()
                        self.fail("Second writer committed before the first")
                    if monotonic() >= deadline:
                        self.fail("Second writer did not wait for the first")
                    sleep(0.01)

                before = self.fetch_batch()
                self.assertEqual(before["quests"], [])

            pending.result(timeout=5)

        self.assertEqual(
            [
                quest["id"]
                for quest in self.fetch_batch(before["next_sync_token"])["quests"]
            ],
            [str(first.quest.id), str(second.quest.id)],
        )
