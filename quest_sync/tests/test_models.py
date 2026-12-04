from unittest import TestCase
from uuid import UUID

from pydantic import ValidationError

from quest_sync.models import (
    PostLocalUpdatesRequest,
    QuestsBatchResponse,
    QuestToSave,
    SavedQuest,
)

VALID_QUEST = {
    "id": "b9ac744f-334b-465f-97a9-9b8905c680bc",
    "label": "Collect potions",
    "percentage": 10,
    "sketch": {"kind": "Preset", "preset": "Potion"},
    "xp": 42,
    "created_at": "2026-10-01T10:00:00Z",
}
DELETED_QUEST_ID = "bab1819b-a04d-4c54-aa23-1d776ac530aa"


class QuestToSaveTests(TestCase):
    # Rejects empty or long labels.
    def test_rejects_empty_or_long_labels(self):
        for label in ("", "a" * 33):
            with self.subTest(label=label), self.assertRaises(ValidationError):
                QuestToSave.model_validate(VALID_QUEST | {"label": label})

    # Progress must be an integer from zero to 100.
    def test_progress_must_be_an_integer_from_zero_to_100(self):
        for percentage in (-1, 101, True, "10"):
            with self.subTest(percentage=percentage):
                with self.assertRaises(ValidationError) as error:
                    QuestToSave.model_validate(VALID_QUEST | {"percentage": percentage})

                self.assertEqual(error.exception.errors()[0]["loc"], ("percentage",))

    # XP must fit in a nonnegative database integer.
    def test_xp_must_fit_in_a_nonnegative_database_integer(self):
        for xp in (-1, 2_147_483_648):
            with self.subTest(xp=xp), self.assertRaises(ValidationError):
                QuestToSave.model_validate(VALID_QUEST | {"xp": xp})

    # Accepts the maximum label length, progress, and XP.
    def test_accepts_maximum_label_length_progress_and_xp(self):
        fields = {"label": "a" * 32, "percentage": 100, "xp": 2_147_483_647}

        quest = QuestToSave.model_validate(VALID_QUEST | fields)

        self.assertEqual(quest.model_dump(include=set(fields)), fields)

    # The creation time requires a time zone.
    def test_created_at_requires_a_timezone(self):
        with self.assertRaises(ValidationError):
            QuestToSave.model_validate(
                VALID_QUEST | {"created_at": "2026-10-01T10:00:00"}
            )

    # A sketch must be an object.
    def test_sketch_must_be_an_object(self):
        with self.assertRaises(ValidationError):
            QuestToSave.model_validate(VALID_QUEST | {"sketch": "not an object"})

    # Ignores the update time sent by the app.
    def test_ignores_updated_at_sent_by_the_app(self):
        quest = QuestToSave.model_validate(VALID_QUEST | {"updated_at": "ignored"})

        self.assertNotIn("updated_at", quest.model_dump())


class SavedQuestTests(TestCase):
    # A saved quest requires an update time.
    def test_requires_updated_at(self):
        with self.assertRaises(ValidationError):
            SavedQuest.model_validate(VALID_QUEST)

    # The update time requires a time zone.
    def test_updated_at_requires_a_timezone(self):
        with self.assertRaises(ValidationError):
            SavedQuest.model_validate(
                VALID_QUEST | {"updated_at": "2026-10-02T10:00:00"}
            )


class PostLocalUpdatesRequestTests(TestCase):
    # Skips an invalid update and keeps the rest in order.
    def test_skips_invalid_update_and_keeps_the_rest_in_order(self):
        valid_save = {"type": "Upsert", "quest": VALID_QUEST}
        invalid_save = {"type": "Upsert", "quest": VALID_QUEST | {"percentage": 101}}
        valid_delete = {"type": "Delete", "id": DELETED_QUEST_ID}
        request = PostLocalUpdatesRequest(
            updates=[valid_save, invalid_save, valid_delete]
        )

        updates = list(request.iterate_valid_updates())

        self.assertEqual([update.type for update in updates], ["Upsert", "Delete"])

    # Requires a list of updates.
    def test_requires_an_updates_list(self):
        for body in ({}, {"updates": None}, {"updates": "[]"}, {"updates": {}}):
            with self.subTest(body=body), self.assertRaises(ValidationError):
                PostLocalUpdatesRequest.model_validate(body)

    # Accepts an empty list of updates.
    def test_accepts_an_empty_updates_list(self):
        request = PostLocalUpdatesRequest(updates=[])

        self.assertEqual(list(request.iterate_valid_updates()), [])

    # Skips an update that lacks required fields.
    def test_skips_an_update_that_lacks_required_fields(self):
        request = PostLocalUpdatesRequest(updates=[{"type": "Upsert"}])

        self.assertEqual(list(request.iterate_valid_updates()), [])

    # Skips a delete with an invalid ID.
    def test_skips_a_delete_with_an_invalid_id(self):
        request = PostLocalUpdatesRequest(
            updates=[{"type": "Delete", "id": "not-a-uuid"}]
        )

        self.assertEqual(list(request.iterate_valid_updates()), [])

    # Skips unknown update types.
    def test_skips_unknown_update_types(self):
        request = PostLocalUpdatesRequest(updates=[{"type": "Unknown"}])

        self.assertEqual(list(request.iterate_valid_updates()), [])

    # Skips items that are not objects.
    def test_skips_items_that_are_not_objects(self):
        request = PostLocalUpdatesRequest(updates=[None, 42])

        self.assertEqual(list(request.iterate_valid_updates()), [])


class QuestsBatchResponseTests(TestCase):
    # Serializes the batch for the client.
    def test_serializes_the_batch_for_the_client(self):
        quest_data = VALID_QUEST | {"updated_at": "2026-10-02T10:00:00Z"}
        batch = QuestsBatchResponse(
            quests=[SavedQuest.model_validate(quest_data)],
            deleted_ids=[UUID(DELETED_QUEST_ID)],
            next_sync_token="MTAw",
            has_more=True,
        )

        body = batch.model_dump(mode="json")

        self.assertEqual(
            body,
            {
                "quests": [quest_data | {"description": None}],
                "deleted_ids": [DELETED_QUEST_ID],
                "next_sync_token": "MTAw",
                "has_more": True,
            },
        )

    # Preserves client-defined sketch data.
    def test_preserves_client_defined_sketch_data(self):
        for sketch in (
            {"kind": "Drawn", "drawing": "aGVsbG8="},
            {"kind": "FutureKind", "preset": "FuturePreset"},
        ):
            with self.subTest(sketch=sketch):
                quest = SavedQuest.model_validate(
                    VALID_QUEST
                    | {"sketch": sketch, "updated_at": "2026-10-02T10:00:00Z"}
                )

                self.assertEqual(quest.model_dump(mode="json")["sketch"], sketch)
