import json
from typing import Any

from pydantic import BaseModel, field_validator

# Metrics valid in predicates — epoch-safe only (never pool_max, pool_avg, score)
EPOCH_SAFE_METRICS = {
    "exploit_roi", "convergence_speed", "stagnation_ratio",
    "mode_efficiency", "pool_avg_gain", "pool_max_delta",
    "reinforce_active_pct", "exploit_gating_efficiency",
    "sim_decay_active_pct", "ensemble_pct",
    # B-series epoch-safe metrics
    "budget_util", "surrogate_r2_peak",
    "composite_avg_peak", "diversify_pool_avg_delta",
}


class PredicateClause(BaseModel):
    metric: str
    op: str        # ">", "<", ">=", "<=", "=="
    value: float

    @field_validator("metric")
    @classmethod
    def metric_must_be_epoch_safe(cls, v: str) -> str:
        if v not in EPOCH_SAFE_METRICS:
            raise ValueError(
                f"'{v}' is epoch-dependent. "
                f"Use epoch-agnostic metrics: {sorted(EPOCH_SAFE_METRICS)}"
            )
        return v

    @field_validator("op")
    @classmethod
    def op_must_be_valid(cls, v: str) -> str:
        if v not in {">", "<", ">=", "<=", "=="}:
            raise ValueError(f"Invalid operator '{v}'. Use: >, <, >=, <=, ==")
        return v


class HypothesisPredicate(BaseModel):
    if_clause: PredicateClause
    then_clause: PredicateClause


class HypothesisCreate(BaseModel):
    origin_run_id:       int
    text:                str
    symptom:             str
    root_cause:          str
    mechanism:           str
    counter_hypothesis:  str | None = None
    quantified_estimate: str | None = None
    predicate:           HypothesisPredicate | None = None
    target_run_id:       int | None = None


class HypothesisPatch(BaseModel):
    status:          str | None = None   # VALIDATED | REFUTED | SUPERSEDED
    resolved_run_id: int | None = None
    evidence:        dict[str, Any] | None = None


class HypothesisRead(BaseModel):
    h_id:                str
    origin_run_id:       int
    text:                str
    symptom:             str
    root_cause:          str
    mechanism:           str
    counter_hypothesis:  str | None
    quantified_estimate: str | None
    status:              str
    predicate:           dict | None
    target_run_id:       int | None
    resolved_run_id:     int | None
    evidence:            dict | None

    model_config = {"from_attributes": True}

    @field_validator("predicate", "evidence", mode="before")
    @classmethod
    def parse_json_string(cls, v: Any) -> Any:
        if isinstance(v, str):
            try:
                return json.loads(v)
            except (json.JSONDecodeError, ValueError):
                return None
        return v
