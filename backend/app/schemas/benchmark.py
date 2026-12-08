"""Benchmark Pydantic schemas."""

import json
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, field_validator, model_validator

from app.schemas.common import TimestampMixin


class BenchmarkRunResponse(TimestampMixin):
    id: int
    instance_id: int | None = None
    miner_version_id: int | None = None
    epoch_number: int | None = None
    status: str
    score: float | None = None
    validated_score: float | None = None
    ground_truth_score: float | None = None
    is_valid: bool | None = None
    iteration_count: int | None = None
    molecules_processed: int | None = None
    gpu_utilization: float | None = None
    pool_avg: float | None = None
    pool_max: float | None = None
    results_path: str | None = None
    archive_path: str | None = None
    timeout_seconds: int | None = None
    preflight_results: dict[str, Any] | None = None
    error_message: str | None = None
    retry_eligible: bool | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None

    # KPIs
    kpis_json: dict[str, Any] | None = None
    mol_per_min: float | None = None
    score_gain_per_min: float | None = None
    stagnation_ratio: float | None = None
    target_avg_final: float | None = None
    antitarget_avg_final: float | None = None
    convergence_speed: int | None = None

    # Analysis results
    run_classification: str | None = None
    ceiling_type: str | None = None
    decision: str | None = None
    decision_confidence: int | None = None
    research_brief_path: str | None = None

    model_config = {"from_attributes": True}

    @field_validator("kpis_json", mode="before")
    @classmethod
    def _parse_kpis_json(cls, v):
        if isinstance(v, str):
            try:
                return json.loads(v)
            except (json.JSONDecodeError, TypeError):
                return None
        return v


class BenchmarkListResponse(BaseModel):
    count: int
    runs: list[BenchmarkRunResponse]


class AnalysisResultRequest(BaseModel):
    run_classification: str
    ceiling_type: str | None = None
    decision: str
    decision_confidence: int
    research_brief_path: str | None = None

    # Skill evolution fields (stored in kpis_json["skill_eval"])
    anomalies_detected: list[str] | None = None
    top_proposal_mutation_type: str | None = None
    top_proposal_summary: str | None = None
    prediction_binary: bool | None = None
    prediction_confidence: float | None = None


class BenchmarkRunRequest(BaseModel):
    instance_id: int
    epoch_number: int
    code_source: Literal["instance", "miner_version"] | None = None
    miner_version_id: int | None = None
    timeout_seconds: int = 900
    dry_run: bool = False
    replay_epoch: int | None = None
    config_overrides: dict[str, Any] | None = None

    @model_validator(mode="after")
    def infer_code_source(self):
        if self.code_source is None:
            if self.miner_version_id is not None:
                self.code_source = "miner_version"
            else:
                self.code_source = "instance"
        return self


class PreflightRequest(BaseModel):
    instance_id: int
    code_source: Literal["instance", "miner_version"] | None = None
    miner_version_id: int | None = None
    epoch_number: int | None = None

    @model_validator(mode="after")
    def infer_code_source(self):
        if self.code_source is None:
            if self.miner_version_id is not None:
                self.code_source = "miner_version"
            else:
                self.code_source = "instance"
        return self


class PreflightResponse(BaseModel):
    passed: bool
    checks: list[dict[str, Any]]


class ScoreSummaryResponse(BaseModel):
    message: str | None = None
    runs: list[dict[str, Any]] = []
    best_score: float | None = None
    avg_score: float | None = None


class LogEntrySchema(BaseModel):
    line: int
    level: str
    source: str
    message: str


class LogsResponse(BaseModel):
    entries: list[LogEntrySchema] = []
    total: int = 0
    filtered: int = 0
    log_dir: str | None = None


class IterationSummarySchema(BaseModel):
    iteration: int
    duration_s: float = 0.0
    total_time_s: float = 0.0
    mol_generated: int = 0
    gen_time_s: float = 0.0
    score_time_s: float = 0.0
    mol_seen_before: int = 0
    pool_avg: float = 0.0
    pool_max: float = 0.0
    pool_entropy: float = 0.0
    dup_percent: float = 0.0
    mutation_prob: float = 0.0
    elite_frac: float = 0.0
    # V10 observability fields
    mode: str = ""
    no_improvement_counter: int | None = None
    dup_ratio: float | None = None
    exploit_yield: float = 0.0
    pool_max_delta: float | None = None
    scaffold_diversity: int | None = None
    # V26+ observability fields
    exploitability: float | None = None
    exploitability_raw: float | None = None
    failure_decay: float | None = None
    reinforce_intensity: float | None = None
    reinforce_floor_active: bool | None = None
    exploit_decision: str | None = None
    elite_sig_changed: bool | None = None
    backoff_state: str | None = None
    quality_fast: bool | None = None
    novelty_ratio: float | None = None
    # V29+ observability fields
    sim_decay_factor: float | None = None
    cooldown_entries: int | None = None
    ensemble_mode: bool | None = None
    # V33+ fields
    pool_max_ni: int | None = None
    # V34+ fields
    vel_ema: float | None = None
    vel_peak: float | None = None
    consec_low_vel: int | None = None
    ni_ref: int | None = None
    g4_tier: str | None = None
    # B01+ fields
    surrogate_r2: float | None = None
    surrogate_samples: int | None = None
    budget_util: float | None = None
    budget_remaining: float | None = None
    # V35+ fields
    phase: str | None = None
    exploit_reactants: int | None = None
    # Score decomposition (C09+)
    target_avg: float | None = None
    antitarget_avg: float | None = None
    # C10+ observability
    budget_pct: float | None = None
    isim_diversity: float | None = None
    # Fingerprint observability
    synthon_sim: float | None = None
    exploit_morgan_avg: float | None = None
    exploit_fcfp_avg: float | None = None
    exploit_composite_avg: float | None = None
    exploit_stage1_count: int | None = None
    surrogate_filtered: int | None = None
    fp_extra: dict | None = None

    @field_validator("fp_extra", mode="before")
    @classmethod
    def _parse_fp_extra(cls, v):
        if isinstance(v, str):
            try:
                return json.loads(v)
            except (json.JSONDecodeError, TypeError):
                return None
        return v


class RunDetailResponse(BaseModel):
    run: BenchmarkRunResponse | None = None
    iterations: list[IterationSummarySchema] = []
    warnings: int = 0
    errors: int = 0
    issues: list[dict[str, Any]] = []
    result: dict[str, Any] | None = None
    log_dir: str | None = None
    input_snapshot: dict[str, Any] | None = None
