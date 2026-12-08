"""Per-iteration benchmark data – persisted time-series for each run."""

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.database import Base


class BenchmarkIteration(Base):
    __tablename__ = "benchmark_iterations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(Integer, ForeignKey("benchmark_runs.id"), nullable=False)
    iteration = Column(Integer, nullable=False)

    # Timing
    duration_s = Column(Float)
    total_time_s = Column(Float)
    gen_time_s = Column(Float)
    score_time_s = Column(Float)

    # Throughput
    mol_generated = Column(Integer)
    mol_scored = Column(Integer)
    mol_seen_before = Column(Integer)

    # Pool metrics
    pool_avg = Column(Float)
    pool_max = Column(Float)
    pool_entropy = Column(Float)

    # GA metrics
    dup_percent = Column(Float)
    mutation_prob = Column(Float)
    elite_frac = Column(Float)

    # Strategy state
    mode = Column(String)
    no_improvement_counter = Column(Integer)

    # Exploration / diversity (V10)
    dup_ratio = Column(Float)
    exploit_yield = Column(Float)
    pool_max_delta = Column(Float)
    scaffold_diversity = Column(Integer)

    # V26+ metrics
    exploitability = Column(Float, nullable=True)
    exploitability_raw = Column(Float, nullable=True)
    failure_decay = Column(Float, nullable=True)
    reinforce_intensity = Column(Float, nullable=True)
    reinforce_floor_active = Column(Boolean, nullable=True)
    exploit_decision = Column(String, nullable=True)
    elite_sig_changed = Column(Boolean, nullable=True)
    backoff_state = Column(String, nullable=True)
    quality_fast = Column(Boolean, nullable=True)
    novelty_ratio = Column(Float, nullable=True)

    # V29+ metrics
    sim_decay_factor = Column(Float, nullable=True)
    cooldown_entries = Column(Integer, nullable=True)
    ensemble_mode = Column(Boolean, nullable=True)

    # V33+ metrics
    pool_max_ni = Column(Integer, nullable=True)

    # V34+ metrics
    vel_ema = Column(Float, nullable=True)
    vel_peak = Column(Float, nullable=True)
    consec_low_vel = Column(Integer, nullable=True)
    ni_ref = Column(Integer, nullable=True)
    g4_tier = Column(String, nullable=True)

    # B01+ metrics
    surrogate_r2 = Column(Float, nullable=True)
    surrogate_samples = Column(Integer, nullable=True)
    budget_util = Column(Float, nullable=True)
    budget_remaining = Column(Float, nullable=True)

    # C01+ metrics
    tabu_size = Column(Integer, nullable=True)
    rescore_gain = Column(Float, nullable=True)
    tabu_reject_ratio = Column(Float, nullable=True)

    # V35+ metrics
    phase = Column(String, nullable=True)
    exploit_reactants = Column(Integer, nullable=True)
    pool_max_flat = Column(Integer, nullable=True)  # v37+: consecutive iters with pool_max_delta ≈ 0

    # Score decomposition (C09+)
    target_avg = Column(Float, nullable=True)
    antitarget_avg = Column(Float, nullable=True)

    # C10+ observability
    budget_pct = Column(Float, nullable=True)       # % of budget consumed at this iteration
    isim_diversity = Column(Float, nullable=True)    # O(N) intrinsic similarity diversity metric

    # Fingerprint observability
    synthon_sim = Column(Float, nullable=True)
    exploit_morgan_avg = Column(Float, nullable=True)
    exploit_fcfp_avg = Column(Float, nullable=True)
    exploit_composite_avg = Column(Float, nullable=True)
    exploit_stage1_count = Column(Integer, nullable=True)
    surrogate_filtered = Column(Integer, nullable=True)
    fp_extra = Column(Text, nullable=True)  # JSON string
    # G-series / C-series metrics
    rxn_type = Column(Integer, nullable=True)
    difficulty = Column(String, nullable=True)       # NORMAL / SURROGATE / FULL_DEFENSE
    ratio = Column(Float, nullable=True)             # target/antitarget ratio
    rf_active = Column(Integer, nullable=True)       # 0/1 — random-forest surrogate active
    rf_filtered_pct = Column(Float, nullable=True)
    rf_anti_r2 = Column(Float, nullable=True)
    frag_penalties = Column(Integer, nullable=True)
    frag_worst_delta = Column(Float, nullable=True)
    entropy_guard_triggered = Column(Integer, nullable=True)  # 0/1

    # X23+ fields
    velocity_reanneal = Column(Integer, nullable=True)  # 0/1 — pool velocity re-annealing active

    # C83+ fields
    mode_eff = Column(Float, nullable=True)
    polish_pass = Column(Integer, nullable=True)
    polish_radius = Column(Float, nullable=True)

    # X42+/C62+ HA observability
    ha_avg = Column(Float, nullable=True)
    ha_min = Column(Integer, nullable=True)
    ha_max = Column(Integer, nullable=True)

    # Dynamic overflow for new miner series
    extra_metrics = Column(Text, nullable=True)  # JSON string

    # Audit
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    # Relationships
    run = relationship("BenchmarkRun", back_populates="iterations")

    __table_args__ = (
        UniqueConstraint("run_id", "iteration", name="uq_run_iteration"),
        Index("idx_iterations_run_id", "run_id"),
        Index("idx_iterations_run_iteration", "run_id", "iteration"),
    )
