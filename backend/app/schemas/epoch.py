"""Pydantic schemas for Epoch domain."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, field_serializer, model_validator

from app.schemas.common import serialize_utc


class EpochBase(BaseModel):
    epoch_number: int
    competition_id: int | None = None
    block: int | None = None
    tempo: int | None = None
    allowed_reaction: str | None = None

    target_proteins: list[str] | None = None
    antitarget_proteins: list[str] | None = None

    antitarget_weight: float | None = None
    num_molecules: int | None = None
    entropy_threshold: float | None = None
    threshold_to_win: float | None = None
    min_heavy_atoms: int | None = None
    min_rotatable_bonds: int | None = None
    max_rotatable_bonds: int | None = None
    time_budget: int | None = None

    best_score: float | None = None
    best_uid: int | None = None
    miner_count: int | None = None


class EpochCreate(EpochBase):
    pass


class EpochResponse(EpochBase):
    id: int
    competition_created_at: datetime | None = None
    collected_at: datetime | None = None
    source: str | None = None
    has_input_data: bool = False

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("competition_created_at", "collected_at")
    @classmethod
    def serialize_dt(cls, v: datetime | None) -> str | None:
        return serialize_utc(v)

    @model_validator(mode="before")
    @classmethod
    def compute_has_input(cls, data: Any) -> Any:
        if hasattr(data, "challenge_data"):
            # ORM object — convert to dict that Pydantic can handle
            has_data = data.challenge_data is not None
            # We need to let Pydantic handle the ORM conversion,
            # but inject our computed flag
            data.__dict__["has_input_data"] = has_data
        return data


class EpochListResponse(BaseModel):
    count: int
    epochs: list[EpochResponse]


class EpochCollectRequest(BaseModel):
    epoch_number: int | None = None
    force: bool = False


class EpochCollectResponse(BaseModel):
    status: str
    epoch: int | None = None
    allowed_reaction: str | None = None
