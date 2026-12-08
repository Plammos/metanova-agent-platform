"""Benchmark run domain model."""

import enum
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, Column, DateTime, Enum, Float, ForeignKey, Integer, String
from sqlalchemy.orm import relationship

from app.database import Base


class RunStatus(str, enum.Enum):
    PREFLIGHT = "preflight"
    DEPLOYING = "deploying"
    RUNNING = "running"
    SCORING = "scoring"
    VALIDATING = "validating"
    COMPLETED = "completed"
    FAILED = "failed"
    INTERRUPTED = "interrupted"
    ARCHIVED = "archived"


class BenchmarkRun(Base):
    __tablename__ = "benchmark_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    instance_id = Column(Integer, ForeignKey("instances.id"), index=True)
    miner_version_id = Column(Integer, ForeignKey("miner_versions.id"), nullable=True, index=True)
    epoch_number = Column(Integer, index=True)
    status = Column(Enum(RunStatus), default=RunStatus.PREFLIGHT, index=True)
    score = Column(Float)
    validated_score = Column(Float)
    ground_truth_score = Column(Float)
    is_valid = Column(Boolean, default=True)
    iteration_count = Column(Integer)
    molecules_processed = Column(Integer)
    gpu_utilization = Column(Float)
    pool_avg = Column(Float)
    pool_max = Column(Float)
    results_path = Column(String)
    archive_path = Column(String)
    preflight_results = Column(JSON)
    input_snapshot = Column(JSON)
    timeout_seconds = Column(Integer, default=900)
    error_message = Column(String)
    started_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    completed_at = Column(DateTime, index=True)

    # Iteration persistence tracking
    parser_version = Column(String, nullable=True)
    iterations_persisted = Column(Boolean, default=False)
    analysis_status = Column(String, default="pending")
    retry_eligible = Column(Boolean, default=False, nullable=True)

    # KPIs — computed on run completion (Tier 1)
    kpis_json = Column(JSON, nullable=True)
    mol_per_min = Column(Float, nullable=True)
    score_gain_per_min = Column(Float, nullable=True)
    stagnation_ratio = Column(Float, nullable=True)
    target_avg_final = Column(Float, nullable=True)
    antitarget_avg_final = Column(Float, nullable=True)
    convergence_speed = Column(Integer, nullable=True)

    # Analysis results — populated by analyze-run
    run_classification = Column(String(20), nullable=True)
    ceiling_type = Column(String(30), nullable=True)
    decision = Column(String(20), nullable=True)
    decision_confidence = Column(Integer, nullable=True)
    research_brief_path = Column(String, nullable=True)

    # ORM relationships
    instance = relationship("Instance", back_populates="benchmark_runs")
    miner_version = relationship("MinerVersion", back_populates="benchmark_runs")
    iterations = relationship("BenchmarkIteration", back_populates="run", cascade="all, delete-orphan")
    hypotheses = relationship("HypothesisLedger", back_populates="origin_run", cascade="all, delete-orphan", foreign_keys="[HypothesisLedger.origin_run_id]")

