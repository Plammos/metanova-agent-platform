"""Instance Pydantic schemas."""

import json
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, field_serializer, field_validator, model_validator

from app.schemas.common import serialize_utc


class InstanceResponse(BaseModel):
    id: int
    shade_id: str | None = None
    name: str | None = None
    ip: str | None = None
    gpu_type: str | None = None
    gpu_count: int | None = None
    status: str
    hourly_cost: float | None = None
    provider: str | None = None
    ssh_port: int = 22
    created_at: datetime | None = None
    activated_at: datetime | None = None
    setup_completed_at: datetime | None = None
    setup_result: dict | None = None
    expires_at: datetime | None = None
    error_message: str | None = None
    auto_setup: bool = False
    auto_config: dict | None = None
    auto_setup_progress: dict | None = None

    model_config = {"from_attributes": True}

    @field_serializer("created_at", "activated_at", "setup_completed_at", "expires_at")
    @classmethod
    def serialize_dt(cls, v: datetime | None) -> str | None:
        return serialize_utc(v)

    @field_validator("setup_result", "auto_config", "auto_setup_progress", mode="before")
    @classmethod
    def parse_json_fields(cls, v):
        if isinstance(v, str):
            try:
                return json.loads(v)
            except (json.JSONDecodeError, ValueError):
                return {"status": v}  # wrap plain string as dict
        return v


class InstanceListResponse(BaseModel):
    count: int
    instances: list[InstanceResponse]


class ProvisionRequest(BaseModel):
    """GPU/OS/SSH are immutable validator config. Auto-setup controls post-provision behavior."""
    provider: Literal["shadeform", "tensordock"] = "shadeform"
    name: str | None = None
    gpu_model: str | None = None  # Override GPU model (e.g. "A5000"). None = default per provider
    time_limit_hours: float | None = None
    auto_setup: bool = False
    auto_benchmark: bool = False
    benchmark_code_source: Literal["instance", "miner_version"] = "miner_version"
    benchmark_miner_version_id: int | None = None
    benchmark_epoch_number: int | None = None  # None = resolve to latest epoch
    benchmark_timeout_seconds: Literal[300, 900, 1800] = 900

    @model_validator(mode="after")
    def validate_auto_fields(self):
        if self.auto_benchmark and not self.auto_setup:
            raise ValueError("auto_benchmark requires auto_setup=True")
        return self


class ExtendRequest(BaseModel):
    extra_hours: float  # hours to add (min 0.5)


class AdoptRequest(BaseModel):
    ip: str
    name: str | None = None
    gpu_type: str | None = None
    provider: str | None = None
    shade_id: str | None = None
    hourly_cost: float | None = None
