from collections.abc import Iterator
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    Field,
    JsonValue,
    TypeAdapter,
    ValidationError,
)

# TODO: Refactor rename — when routes are ready —


class QuestToSave(BaseModel):
    id: UUID
    label: str = Field(min_length=1, max_length=32)
    description: str | None = None
    percentage: int = Field(strict=True, ge=0, le=100)
    sketch: dict[str, str] = Field(description="Sketch data defined by the client.")
    xp: int = Field(strict=True, ge=0, le=2_147_483_647)
    created_at: AwareDatetime


class SavedQuest(QuestToSave):
    updated_at: AwareDatetime


class UpsertLocalUpdate(BaseModel):
    type: Literal["Upsert"]
    quest: QuestToSave


class DeleteLocalUpdate(BaseModel):
    type: Literal["Delete"]
    id: UUID


LocalUpdate = Annotated[
    UpsertLocalUpdate | DeleteLocalUpdate, Field(discriminator="type")
]
local_update_adapter = TypeAdapter(LocalUpdate)


class PostLocalUpdatesRequest(BaseModel):
    updates: list[JsonValue] = Field(
        strict=True, description="Local updates in order. Invalid items are skipped."
    )

    def iter_valid_updates(self) -> Iterator[LocalUpdate]:
        for item in self.updates:
            try:
                update = local_update_adapter.validate_python(item)
            except ValidationError:
                continue
            yield update


class QuestsBatchResponse(BaseModel):
    quests: list[SavedQuest]
    deleted_ids: list[UUID]
    next_sync_token: str
    has_more: bool
