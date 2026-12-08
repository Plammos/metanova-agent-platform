"""Benchmark pipeline router with WebSocket monitoring."""

import logging
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.dependencies.auth import require_api_key
from app.dependencies.db import get_db
from app.middleware.provenance import log_action
from app.middleware.veto import veto_gate
from app.models.benchmark_iteration import BenchmarkIteration
from app.schemas.benchmark import (
    AnalysisResultRequest,
    BenchmarkListResponse,
    BenchmarkRunRequest,
    BenchmarkRunResponse,
    LogsResponse,
    PreflightRequest,
    PreflightResponse,
)
from app.services.benchmark_service import benchmark_service
from app.services.kpi_engine import _real_total_scored
from app.services.log_parser import log_parser
from app.services.monitor_service import monitor_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/benchmarks", tags=["benchmarks"])



def _iteration_row_to_dict(row: BenchmarkIteration) -> dict:
    """Convert a BenchmarkIteration ORM row to the dict format expected by the frontend."""
    return {
        # Core timing
        "iteration": row.iteration,
        "duration_s": row.duration_s,
        "total_time_s": row.total_time_s,
        "gen_time_s": row.gen_time_s,
        "score_time_s": row.score_time_s,
        # Throughput
        "mol_generated": row.mol_generated,
        "mol_scored": row.mol_scored,
        "mol_seen_before": row.mol_seen_before,
        # Pool
        "pool_avg": row.pool_avg,
        "pool_max": row.pool_max,
        "pool_entropy": row.pool_entropy,
        # GA
        "dup_percent": row.dup_percent,
        "mutation_prob": row.mutation_prob,
        "elite_frac": row.elite_frac,
        # Strategy state (V10)
        "mode": row.mode,
        "no_improvement_counter": row.no_improvement_counter,
        "dup_ratio": row.dup_ratio,
        "exploit_yield": row.exploit_yield,
        "pool_max_delta": row.pool_max_delta,
        "scaffold_diversity": row.scaffold_diversity,
        # V26+
        "exploitability": row.exploitability,
        "exploitability_raw": row.exploitability_raw,
        "failure_decay": row.failure_decay,
        "reinforce_intensity": row.reinforce_intensity,
        "reinforce_floor_active": row.reinforce_floor_active,
        "exploit_decision": row.exploit_decision,
        "elite_sig_changed": row.elite_sig_changed,
        "backoff_state": row.backoff_state,
        "quality_fast": row.quality_fast,
        "novelty_ratio": row.novelty_ratio,
        # V29+
        "sim_decay_factor": row.sim_decay_factor,
        "cooldown_entries": row.cooldown_entries,
        "ensemble_mode": row.ensemble_mode,
        # V33+
        "pool_max_ni": row.pool_max_ni,
        # V34+
        "vel_ema": row.vel_ema,
        "vel_peak": row.vel_peak,
        "consec_low_vel": row.consec_low_vel,
        "ni_ref": row.ni_ref,
        "g4_tier": row.g4_tier,
        # B01+
        "surrogate_r2": row.surrogate_r2,
        "surrogate_samples": row.surrogate_samples,
        "budget_util": row.budget_util,
        "budget_remaining": row.budget_remaining,
        # C01+
        "tabu_size": row.tabu_size,
        "rescore_gain": row.rescore_gain,
        "tabu_reject_ratio": row.tabu_reject_ratio,
        # V35+
        "phase": row.phase,
        "exploit_reactants": row.exploit_reactants,
        "pool_max_flat": row.pool_max_flat,
        # Score decomposition (C09+)
        "target_avg": row.target_avg,
        "antitarget_avg": row.antitarget_avg,
        # C10+ observability
        "budget_pct": row.budget_pct,
        "isim_diversity": row.isim_diversity,
        # Fingerprint observability
        "synthon_sim": row.synthon_sim,
        "exploit_morgan_avg": row.exploit_morgan_avg,
        "exploit_fcfp_avg": row.exploit_fcfp_avg,
        "exploit_composite_avg": row.exploit_composite_avg,
        "exploit_stage1_count": row.exploit_stage1_count,
        "surrogate_filtered": row.surrogate_filtered,
        "fp_extra": row.fp_extra,
        # X23+ fields
        "velocity_reanneal": row.velocity_reanneal,
        # C83+ fields
        "mode_eff": row.mode_eff,
        "polish_pass": row.polish_pass,
        "polish_radius": row.polish_radius,
        "extra_metrics": row.extra_metrics,
    }


async def _get_iterations_for_run(db: AsyncSession, run, run_id: int) -> list[dict]:
    """DB-first iteration retrieval with log fallback."""
    if getattr(run, "iterations_persisted", False):
        result = await db.execute(
            select(BenchmarkIteration)
            .where(BenchmarkIteration.run_id == run_id)
            .order_by(BenchmarkIteration.iteration)
        )
        rows = result.scalars().all()
        if rows:
            return [_iteration_row_to_dict(r) for r in rows]

    # Fallback: parse from log files
    run_log_dir = Path(settings.data_dir) / "runs" / f"run_{run_id}"
    if run_log_dir.exists() and (run_log_dir / "log.txt").exists():
        detail = log_parser.get_detail_by_dir(run_log_dir)
        return detail.get("iterations", [])
    return []


@router.get("/", response_model=BenchmarkListResponse)
async def list_runs(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    miner_version: str | None = Query(None, description="Filter by miner version name"),
    classification: str | None = Query(None, description="Filter by run_classification"),
    decision: str | None = Query(None, description="Filter by decision"),
    db: AsyncSession = Depends(get_db),
):
    runs = await benchmark_service.list_runs(db, skip=skip, limit=limit, miner_version=miner_version)
    # Apply optional post-query filters for classification and decision
    if classification:
        runs = [r for r in runs if getattr(r, "run_classification", None) == classification]
    if decision:
        runs = [r for r in runs if getattr(r, "decision", None) == decision]
    count = await benchmark_service.count(db)
    return BenchmarkListResponse(count=count, runs=[BenchmarkRunResponse.model_validate(r) for r in runs])


@router.get("/compare")
async def compare_runs(
    ids: str = Query(..., description="Comma-separated run IDs"),
    db: AsyncSession = Depends(get_db),
):
    """Compare iteration-level data for multiple runs."""
    run_ids = [int(x.strip()) for x in ids.split(",") if x.strip().isdigit()]
    if len(run_ids) < 2:
        raise HTTPException(400, "Need at least 2 run IDs")

    # Batch fetch all runs (1 query instead of N)
    from app.models.benchmark import BenchmarkRun
    runs_result = await db.execute(
        select(BenchmarkRun).where(BenchmarkRun.id.in_(run_ids))
    )
    runs_list = runs_result.scalars().all()
    runs_by_id = {r.id: r for r in runs_list}

    # Batch fetch all iterations (1 query instead of N)
    iters_result = await db.execute(
        select(BenchmarkIteration).where(BenchmarkIteration.run_id.in_(run_ids))
        .order_by(BenchmarkIteration.run_id, BenchmarkIteration.iteration)
    )
    all_iterations = iters_result.scalars().all()
    iters_by_run_id = {}
    for it in all_iterations:
        if it.run_id not in iters_by_run_id:
            iters_by_run_id[it.run_id] = []
        iters_by_run_id[it.run_id].append(it)

    runs_data = {}
    for rid in run_ids:
        run = runs_by_id.get(rid)
        if not run:
            continue
        # Convert batch-fetched iterations to dicts
        iters_list = [_iteration_row_to_dict(it) for it in iters_by_run_id.get(rid, [])]
        # Fallback to log if no persisted iterations in DB
        if not iters_list:
            iters_list = await _get_iterations_for_run(db, run, rid)

        # Filter out trailing zero-score iterations (incomplete due to timeout)
        scored_iters = list(iters_list)
        while scored_iters and scored_iters[-1].get("pool_avg", 0) <= 0 and scored_iters[-1].get("pool_max", 0) <= 0:
            scored_iters.pop()
        if not scored_iters:
            scored_iters = iters_list

        total_mols = _real_total_scored(scored_iters)
        total_dups = sum(it.get("mol_seen_before", 0) for it in scored_iters)
        # Sum individual durations (reliable) — cumulative total_time_s resets mid-run
        active_time = sum(it.get("duration_s", 0) for it in scored_iters)

        # Wall-clock duration from DB timestamps
        wall_time_s = 0.0
        if run.started_at and run.completed_at:
            wall_time_s = (run.completed_at - run.started_at).total_seconds()

        # Use scored (non-zero) iterations for final score, fall back to DB value
        final_avg = scored_iters[-1].get("pool_avg", 0) if scored_iters else 0
        if final_avg <= 0:
            final_avg = run.pool_avg or run.score or 0
        threshold = final_avg * 0.95
        conv_iter = None
        for it in scored_iters:
            if it.get("pool_avg", 0) >= threshold:
                conv_iter = it.get("iteration")
                break

        pfr = run.preflight_results or {}
        runs_data[str(rid)] = {
            "run": {
                "id": run.id,
                "epoch_number": run.epoch_number,
                "status": run.status,
                "score": run.score,
                "pool_avg": run.pool_avg,
                "pool_max": run.pool_max,
                "code_source": pfr.get("code_source", "unknown"),
                "started_at": run.started_at.isoformat() if run.started_at else None,
                "completed_at": run.completed_at.isoformat() if run.completed_at else None,
            },
            "iterations": scored_iters,
            "summary": {
                "convergence_iter": conv_iter,
                "total_mols": total_mols,
                "total_dups": total_dups,
                "final_dup_rate": float(f"{total_dups / total_mols * 100:.1f}") if total_mols else 0.0,
                "avg_mol_per_sec": float(f"{total_mols / active_time:.1f}") if active_time else 0.0,
                "total_time_s": float(f"{wall_time_s:.1f}"),
                "iteration_count": len(scored_iters),
                "final_pool_avg": final_avg,
            },
        }
    return {"runs": runs_data}


@router.get("/{run_id}", response_model=BenchmarkRunResponse)
async def get_run(run_id: int, db: AsyncSession = Depends(get_db)):
    run = await benchmark_service.get_run(db, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return BenchmarkRunResponse.model_validate(run)


@router.patch("/{run_id}/analysis-result")
async def update_analysis_result(
    run_id: int,
    body: AnalysisResultRequest,
    db: AsyncSession = Depends(get_db),
):
    from app.models.benchmark import BenchmarkRun

    result = await db.execute(
        select(BenchmarkRun).where(BenchmarkRun.id == run_id)
    )
    run = result.scalar_one_or_none()
    if not run:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")

    run.run_classification = body.run_classification
    run.ceiling_type = body.ceiling_type
    run.decision = body.decision
    run.decision_confidence = body.decision_confidence
    run.research_brief_path = body.research_brief_path

    # Build skill_eval dict from non-None skill evolution fields
    skill_eval_fields = {
        "anomalies_detected": body.anomalies_detected,
        "top_proposal_mutation_type": body.top_proposal_mutation_type,
        "top_proposal_summary": body.top_proposal_summary,
        "prediction_binary": body.prediction_binary,
        "prediction_confidence": body.prediction_confidence,
    }
    skill_eval = {k: v for k, v in skill_eval_fields.items() if v is not None}

    if skill_eval:
        import json as _json

        # Parse existing kpis_json (may be None, str, or dict)
        existing = run.kpis_json
        if existing is None:
            existing = {}
        elif isinstance(existing, str):
            try:
                existing = _json.loads(existing)
            except (_json.JSONDecodeError, TypeError):
                existing = {}
        # Merge skill_eval into existing kpis
        existing["skill_eval"] = skill_eval
        run.kpis_json = existing

    await db.commit()
    return {"status": "ok", "run_id": run_id}


@router.post("/run", response_model=BenchmarkRunResponse)
@veto_gate("allow_benchmark_run")
async def start_run(
    req: BenchmarkRunRequest,
    db: AsyncSession = Depends(get_db),
    _key: str = Depends(require_api_key)
):
    run = await benchmark_service.start_run(
        db,
        instance_id=req.instance_id,
        epoch_number=req.epoch_number,
        code_source=req.code_source,
        miner_version_id=req.miner_version_id,
        timeout_seconds=req.timeout_seconds,
        dry_run=req.dry_run,
        replay_epoch=req.replay_epoch,
        config_overrides=req.config_overrides,
    )
    await log_action(
        db,
        action="start_benchmark",
        entity_type="benchmark_run",
        entity_id=str(run.id),
        details=(
            f"instance={req.instance_id} epoch={req.epoch_number} "
            f"source={req.code_source} "
            f"miner_version_id={req.miner_version_id}"
        ),
    )
    return BenchmarkRunResponse.model_validate(run)


@router.post("/preflight", response_model=PreflightResponse)
async def preflight(req: PreflightRequest, db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    result = await benchmark_service.preflight(
        db,
        instance_id=req.instance_id,
        code_source=req.code_source,
        miner_version_id=req.miner_version_id,
        epoch_number=req.epoch_number,
    )
    return PreflightResponse(**result)


@router.post("/{run_id}/score")
async def update_score(run_id: int, score: float = Query(...), db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    run = await benchmark_service.update_score(db, run_id=run_id, score=score)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    await log_action(db, action="update_score", entity_type="benchmark_run", entity_id=str(run_id), details=f"score={score}")
    return BenchmarkRunResponse.model_validate(run)


@router.post("/{run_id}/validate")
async def validate_run(run_id: int, ground_truth: float = Query(...), db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    result = await benchmark_service.validate(db, run_id=run_id, ground_truth=ground_truth)
    await log_action(db, action="validate_run", entity_type="benchmark_run", entity_id=str(run_id), details=f"ground_truth={ground_truth}")
    return result


@router.get("/{run_id}/input")
async def get_run_input(run_id: int, db: AsyncSession = Depends(get_db)):
    run = await benchmark_service.get_run(db, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return {"run_id": run_id, "input_snapshot": run.input_snapshot}


@router.post("/{run_id}/archive")
async def archive_run(run_id: int, db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    result = await benchmark_service.archive(db, run_id=run_id)
    await log_action(db, action="archive_run", entity_type="benchmark_run", entity_id=str(run_id))
    return result


@router.post("/{run_id}/stop")
async def stop_run(run_id: int, db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    """Stop a running benchmark — kills the Docker container and marks as FAILED."""
    run = await benchmark_service.stop_run(db, run_id)
    await log_action(db, action="stop_benchmark", entity_type="benchmark_run", entity_id=str(run_id))
    return BenchmarkRunResponse.model_validate(run)


@router.get("/{run_id}/logs", response_model=LogsResponse)
async def get_run_logs(
    run_id: int,
    source: str = Query("all", pattern="^(all|main|exploit)$"),
    level: str = Query("all", pattern="^(all|info|warning|error)$"),
    tail: int | None = Query(None, ge=1, le=5000),
    db: AsyncSession = Depends(get_db),
):
    run = await benchmark_service.get_run(db, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    if not run.epoch_number:
        raise HTTPException(status_code=404, detail="No epoch data for this run")
    # Only use per-run log dir — epoch-based fallback is unreliable (cross-run contamination)
    run_log_dir = Path(settings.data_dir) / "runs" / f"run_{run_id}"
    if run_log_dir.exists() and (run_log_dir / "log.txt").exists():
        result = log_parser.get_logs_by_dir(run_log_dir, source=source, level=level, tail=tail)
    else:
        # No per-run log available (pre-fix run) — return empty
        result = {"entries": [], "total": 0}
    return LogsResponse(**result)


@router.get("/{run_id}/detail")
async def get_run_detail(
    run_id: int,
    sparse: bool = Query(False, description="Omit None fields from iterations (for LLM analysis)"),
    db: AsyncSession = Depends(get_db),
):
    run = await benchmark_service.get_run(db, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    if not run.epoch_number:
        run_resp = BenchmarkRunResponse.model_validate(run)
        return {"run": run_resp.model_dump(), "iterations": [], "warnings": 0, "errors": 0, "issues": [], "result": None, "log_dir": None, "input_snapshot": None}

    # DB-first iteration read with log fallback
    iters_from_db = await _get_iterations_for_run(db, run, run_id)

    # For log-level metadata (warnings, errors, issues), still parse if log exists
    run_log_dir = Path(settings.data_dir) / "runs" / f"run_{run_id}"
    if run_log_dir.exists() and (run_log_dir / "log.txt").exists():
        detail = log_parser.get_detail_by_dir(run_log_dir)
        if iters_from_db:
            detail["iterations"] = iters_from_db  # prefer DB iterations
    else:
        detail = {"iterations": iters_from_db, "warnings": 0, "errors": 0, "issues": [], "result": None, "log_dir": None}

    # Self-healing: fix stale pool_avg=0 from old code when iterations have real scores
    iters = detail.get("iterations", [])
    if iters and (not run.pool_avg or run.pool_avg <= 0):
        scored = next(
            (it for it in reversed(iters) if it.get("pool_avg", 0) > 0 or it.get("pool_max", 0) > 0),
            None,
        )
        if scored:
            from sqlalchemy import update

            from app.models.benchmark import BenchmarkRun
            new_avg = scored["pool_avg"]
            new_max = scored.get("pool_max", 0.0)
            new_score = new_avg or new_max
            new_mols = _real_total_scored(iters)
            await db.execute(
                update(BenchmarkRun).where(BenchmarkRun.id == run_id).values(
                    pool_avg=new_avg,
                    pool_max=new_max,
                    score=new_score,
                    iteration_count=len(iters),
                    molecules_processed=new_mols,
                )
            )
            await db.commit()
            # Re-fetch the updated run
            run = await benchmark_service.get_run(db, run_id)

    run_resp = BenchmarkRunResponse.model_validate(run)
    # Return as plain dict — avoids Pydantic schema filtering V10 fields (mode, ni, dup_ratio, etc.)
    iterations_data = detail["iterations"]
    if sparse:
        iterations_data = [
            {k: v for k, v in it.items() if v is not None}
            for it in iterations_data
        ]
    return {
        "run": run_resp.model_dump(),
        "iterations": iterations_data,  # raw dicts with all V10 fields intact
        "warnings": detail["warnings"],
        "errors": detail["errors"],
        "issues": detail.get("issues", []),
        "result": detail["result"],
        "log_dir": detail["log_dir"],
        "input_snapshot": run.input_snapshot,
    }



@router.post("/{run_id}/rescore")
async def rescore_run(run_id: int, db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    """Re-parse logs and update iteration count, molecules, score, and status."""
    run = await benchmark_service.get_run(db, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    if not run.epoch_number:
        raise HTTPException(status_code=400, detail="No epoch data for this run")
    # Only use per-run log dir — epoch-based fallback is unreliable (cross-run contamination)
    run_log_dir = Path(settings.data_dir) / "runs" / f"run_{run_id}"
    if run_log_dir.exists() and (run_log_dir / "log.txt").exists():
        detail = log_parser.get_detail_by_dir(run_log_dir)
    else:
        raise HTTPException(status_code=400, detail="No per-run log available for this run (pre-fix run)")
    iters = detail.get("iterations", [])
    if iters:
        # Guard: don't downgrade if DB already has more iterations (incomplete log sync)
        from sqlalchemy import func as sqlfunc

        from app.models.benchmark_iteration import BenchmarkIteration
        from app.services.log_parser import PARSER_VERSION

        db_iter_count_result = await db.execute(
            select(sqlfunc.count()).where(BenchmarkIteration.run_id == run_id)
        )
        db_iter_count = db_iter_count_result.scalar() or 0

        if len(iters) >= db_iter_count:
            # Log has same or more data — safe to update
            run.iteration_count = len(iters)
            run.molecules_processed = _real_total_scored(iters)
            scored = next(
                (it for it in reversed(iters) if it.get("pool_avg", 0) > 0 or it.get("pool_max", 0) > 0),
                None,
            )
            if scored:
                run.pool_avg = scored["pool_avg"]
                run.pool_max = scored.get("pool_max", 0.0)
                run.score = run.pool_avg or run.pool_max

            # Re-persist iterations (delete old + insert fresh)
            await db.execute(
                select(BenchmarkIteration).where(BenchmarkIteration.run_id == run_id).execution_options(synchronize_session="fetch")
            )
            await db.execute(
                BenchmarkIteration.__table__.delete().where(BenchmarkIteration.run_id == run_id)
            )
            iteration_rows = [BenchmarkIteration(run_id=run_id, **it_dict) for it_dict in iters]
            db.add_all(iteration_rows)
            run.parser_version = PARSER_VERSION
            run.iterations_persisted = True
        else:
            # DB has more iterations than log — keep DB data, only update iters from log
            logger.warning(
                "Rescore run %d: log has %d iters but DB has %d — keeping DB iterations",
                run_id, len(iters), db_iter_count,
            )
            iters = None  # signal to skip KPI recompute from log iters

    # If stuck in scoring/running, mark as completed
    from datetime import datetime, timezone

    from app.models.benchmark import RunStatus
    if run.status in (RunStatus.SCORING, RunStatus.RUNNING, RunStatus.VALIDATING):
        run.status = RunStatus.COMPLETED
    # Fix: always set completed_at if missing (root cause of stale dashboard KPIs)
    if not run.completed_at:
        run.completed_at = datetime.now(timezone.utc)

    # Recompute KPIs from fresh iterations (fixes kpis_json/mol_per_min/duration inconsistencies)
    if iters:
        from app.services.kpi_engine import compute_run_kpis
        duration_min = 0.0
        if run.started_at and run.completed_at:
            s = run.started_at if run.started_at.tzinfo else run.started_at.replace(tzinfo=timezone.utc)
            c = run.completed_at if run.completed_at.tzinfo else run.completed_at.replace(tzinfo=timezone.utc)
            duration_min = (c - s).total_seconds() / 60
        kpis = compute_run_kpis(iters, duration_min=duration_min)
        run.kpis_json = kpis
        run.mol_per_min = kpis.get("mol_per_min")
        run.score_gain_per_min = kpis.get("score_gain_per_min")
        run.stagnation_ratio = kpis.get("stagnation_ratio")
        run.target_avg_final = kpis.get("target_avg_final")
        run.antitarget_avg_final = kpis.get("antitarget_avg_final")
        run.convergence_speed = kpis.get("convergence_speed")

    await db.commit()
    await db.refresh(run)
    await log_action(db, action="rescore_benchmark", entity_type="benchmark_run", entity_id=str(run_id))

    return BenchmarkRunResponse.model_validate(run)



@router.post("/{run_id}/regenerate-context")
async def regenerate_context(
    run_id: int,
    db: AsyncSession = Depends(get_db),
    _key: str = Depends(require_api_key),
):
    """Manually regenerate pre-analysis.md and MEMORY.md for a completed run.

    Useful after manual strategy edits or to refresh context without re-analyzing.
    """
    from app.models.benchmark import BenchmarkRun
    from app.services.context_generator import ContextGenerator

    result = await db.execute(select(BenchmarkRun).where(BenchmarkRun.id == run_id))
    run = result.scalar_one_or_none()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")

    await ContextGenerator().generate(run_id, epoch_number=run.epoch_number)
    await log_action(
        db,
        action="regenerate_context",
        entity_type="benchmark_run",
        entity_id=str(run_id),
    )
    return {"run_id": run_id, "status": "context regenerated"}


@router.delete("/batch")
async def delete_runs(
    run_ids: list[int],
    db: AsyncSession = Depends(get_db),
    _key: str = Depends(require_api_key),
):
    """Delete multiple benchmark runs by ID (skips active runs)."""
    import shutil

    from sqlalchemy import select

    from app.models.benchmark import BenchmarkRun

    active = {"preflight", "deploying", "running", "scoring", "validating"}
    deleted, skipped = [], []
    for rid in run_ids:
        run = (await db.execute(select(BenchmarkRun).where(BenchmarkRun.id == rid))).scalar_one_or_none()
        if not run:
            continue
        if (run.status or "").lower() in active:
            skipped.append(rid)
            continue
        await db.delete(run)
        deleted.append(rid)
    await db.commit()
    # Cleanup log directories on disk
    for rid in deleted:
        log_dir = Path(settings.data_dir) / "runs" / f"run_{rid}"
        if log_dir.exists():
            shutil.rmtree(log_dir, ignore_errors=True)
        await log_action(db, action="delete_benchmark", entity_type="benchmark_run", entity_id=str(rid))
    return {"deleted": deleted, "skipped": skipped, "count": len(deleted)}


@router.websocket("/{run_id}/monitor")
async def monitor_run(websocket: WebSocket, run_id: int):
    from app.config import settings
    if not settings.debug:
        key = websocket.query_params.get("api_key", "")
        if not settings.governance_api_key or key != settings.governance_api_key:
            await websocket.close(code=4001, reason="Unauthorized")
            return
    await monitor_service.stream_progress(websocket, run_id)
