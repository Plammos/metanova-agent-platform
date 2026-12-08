import json
from typing import Any

from pydantic import BaseModel


class MetricExpectation(BaseModel):
    metric: str
    op: str
    value: float


class ExperimentCreate(BaseModel):
    name: str
    description: str
    priority: str
    confidence_pct: int
    effort_min: int | None = None
    is_contrarian: bool = False
    mutation_type: str
    source: str = "ANALYSIS"
    expected_metrics: list[MetricExpectation] | None = None
    origin_run_id: int
    origin_miner: str
    parent_experiment_id: int | None = None


class ExperimentPatch(BaseModel):
    status: str | None = None
    failure_reason: str | None = None
    impl_miner: str | None = None
    impl_run_id: int | None = None
    epoch_tested: int | None = None
    actual_metrics: list[dict[str, Any]] | None = None
    lesson: str | None = None
    confidence_pct: int | None = None
    failure_category: str | None = None
    success_mechanism: str | None = None


class ExperimentRead(BaseModel):
    id: int
    name: str
    description: str
    priority: str
    confidence_pct: int
    effort_min: int | None
    is_contrarian: bool
    mutation_type: str
    source: str
    expected_metrics: list[dict] | dict | None
    status: str
    failure_reason: str | None
    origin_run_id: int | None
    origin_miner: str
    impl_miner: str | None
    impl_run_id: int | None
    epoch_tested: int | None
    actual_metrics: list[dict] | dict | None
    lesson: str | None
    failure_category: str | None = None
    success_mechanism: str | None = None
    parent_experiment_id: int | None
    created_at: Any
    updated_at: Any

    model_config = {"from_attributes": True}

    @classmethod
    def from_orm_row(cls, row) -> "ExperimentRead":
        data = {c.name: getattr(row, c.name) for c in row.__table__.columns}
        for json_field in ("expected_metrics", "actual_metrics"):
            val = data.get(json_field)
            if isinstance(val, str):
                try:
                    data[json_field] = json.loads(val)
                except (json.JSONDecodeError, ValueError):
                    data[json_field] = None
        # SQLite stores booleans as 0/1
        if "is_contrarian" in data:
            data["is_contrarian"] = bool(data["is_contrarian"])
        return cls(**data)
