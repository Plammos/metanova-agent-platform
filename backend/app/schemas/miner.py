"""Miner version Pydantic schemas."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, field_validator

from app.schemas.common import TimestampMixin


class MinerVersionBase(BaseModel):
    name: str
    status: str = "candidate"
    parent_name: str | None = None
    origin: str | None = None
    hypothesis: str | None = None
    mutation: str | None = None
    notes: str | None = None
    code_hash: dict[str, str] | None = None
    path: str | None = None

    @field_validator("code_hash", mode="before")
    @classmethod
    def _coerce_code_hash(cls, v: Any) -> dict[str, str] | None:
        if v is None or v == "null":
            return None
        if isinstance(v, str):
            return None  # plain string is not a valid hash dict
        return v


class MinerVersionCreate(MinerVersionBase):
    pass


class MinerVersionResponse(MinerVersionBase, TimestampMixin):
    id: int
    created_at: datetime | None = None
    run_count: int = 0
    best_score: float | None = None
    last_run_id: int | None = None
    model_config = {"from_attributes": True}


class MinerVersionListResponse(BaseModel):
    count: int
    versions: list[MinerVersionResponse]


class VersionPerformance(BaseModel):
    run_id: int | None = None
    version_name: str
    epoch_number: int
    our_score: float | None = None
    winner_score: float | None = None
    delta: float | None = None
    gpu_utilization: float | None = None
    started_at: str | None = None
    status: str | None = None
    iteration_count: int | None = None


class PerformanceMatrixResponse(BaseModel):
    rows: list[VersionPerformance]
    summary: dict[str, Any] = {}


class ChangelogEntry(TimestampMixin):
    version_name: str
    status: str
    parent_name: str | None = None
    hypothesis: str | None = None
    mutation: str | None = None
    notes: str | None = None
    created_at: datetime | None = None
    run_count: int = 0
    best_score: float | None = None


class ChangelogResponse(BaseModel):
    entries: list[ChangelogEntry]


class RankingEntry(BaseModel):
    rank: int
    name: str
    pool_avg: float | None = None
    pool_max: float | None = None
    run_count: int | None = None
    is_winner: bool = False


class RankingResponse(BaseModel):
    epoch_number: int
    winner_score: float | None = None
    entries: list[RankingEntry]

