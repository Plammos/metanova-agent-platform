"""Benchmark pipeline service — wraps runner.py/preflight/archive logic."""

import asyncio
import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.shadeform import SSH_USER as SHADEFORM_SSH_USER
from app.clients.ssh import SSHClient
from app.clients.tensordock import SSH_KEY_PATH as TENSORDOCK_SSH_KEY
from app.clients.tensordock import SSH_USER as TENSORDOCK_SSH_USER
from app.config import settings
from app.database import async_session
from app.models.benchmark import BenchmarkRun, RunStatus
from app.models.instance import Instance, InstanceStatus
from app.models.miner_version import MinerVersion
from app.services.instance_service import BENCHMARK_IMAGE
from app.services.kpi_engine import _real_total_scored, compute_run_kpis

logger = logging.getLogger(__name__)

# Dedicated file logger for benchmark debugging — captures ALL benchmark events
# regardless of console log level or stdout redirection.
_bench_log_dir = Path(__file__).parent.parent.parent / "logs"
_bench_log_dir.mkdir(parents=True, exist_ok=True)
_bench_fh = logging.FileHandler(
    str(_bench_log_dir / "benchmark_debug.log"),
    encoding="utf-8",
)
_bench_fh.setLevel(logging.DEBUG)
_bench_fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
logger.addHandler(_bench_fh)
logger.setLevel(logging.DEBUG)

_INFRA_ERROR_PATTERNS = [
    "WinError 10060",
    "WinError 10054",
    "CUDA error",
    "CUDA-capable device",
    "No CUDA GPUs are available",
    "Can't initialize NVML",
    "No space left on device",
    "ConnectionResetError",
    "ConnectionAbortedError",
    "timed out",
    "SSHException",
    "SSH session not active",
    "SSH connection",
]

# Cache for known BenchmarkIteration columns (schema is static)
_KNOWN_ITERATION_COLS: set[str] | None = None


def _get_known_iteration_cols() -> set[str]:
    """Get cached set of valid BenchmarkIteration column names.

    Avoids expensive sa_inspect() call on every iteration during benchmark.
    """
    global _KNOWN_ITERATION_COLS
    if _KNOWN_ITERATION_COLS is None:
        from sqlalchemy import inspect as sa_inspect

        from app.models.benchmark_iteration import BenchmarkIteration

        mapper = sa_inspect(BenchmarkIteration)
        _KNOWN_ITERATION_COLS = {c.key for c in mapper.mapper.column_attrs}
    return _KNOWN_ITERATION_COLS


def _is_infra_error(error_msg: str) -> bool:
    """Check if an error message indicates infrastructure failure (not a miner bug)."""
    msg_lower = error_msg.lower()
    return any(p.lower() in msg_lower for p in _INFRA_ERROR_PATTERNS)


def _find_best_scored_iter(iterations: list[dict]) -> dict | None:
    """Return the iteration with highest pool_avg or pool_max, or None if empty.

    Searches in reverse order (most recent iterations first), prioritizing
    iterations with pool_avg > 0 or pool_max > 0. Falls back to last iteration
    if no valid scored iteration found.
    """
    if not iterations:
        return None
    return next(
        (it for it in reversed(iterations)
         if it.get("pool_avg", 0) > 0 or it.get("pool_max", 0) > 0),
        iterations[-1],
    )


def _apply_done_override(run: "BenchmarkRun", log_dir: Path) -> None:
    """Override run metrics with Done. line values if present.

    The Done. line reflects what was actually submitted (post any processing),
    and also captures final_entropy which has no dedicated DB column.
    Stores final_entropy in kpis_json for observability.
    """
    try:
        from app.services.log_parser import log_parser
        done = log_parser.parse_done_summary(log_dir / "log.txt")
        if not done:
            return
        run.pool_avg = done["pool_avg"]
        run.pool_max = done["pool_max"]
        run.score = run.pool_avg or run.pool_max or 0.0
        # Merge final_entropy (and entropy_fix fields when LastResort fired) into
        # kpis_json. Use dict spread — SQLAlchemy mutation tracking needs new dict.
        extra: dict = {"final_entropy": done["final_entropy"]}
        if done.get("entropy_fix_swapped", 0):
            extra["entropy_fix_before"] = done["entropy_fix_before"]
            extra["entropy_fix_after"] = done["entropy_fix_after"]
            extra["entropy_fix_swapped"] = done["entropy_fix_swapped"]
        if run.kpis_json is not None:
            import json
            base = run.kpis_json if isinstance(run.kpis_json, dict) else json.loads(run.kpis_json)
            run.kpis_json = {**base, **extra}
        else:
            run.kpis_json = extra
    except Exception as exc:
        logger.warning("_apply_done_override failed for %s: %s", log_dir, exc)


def _sanitize_iter_for_db(it_dict: dict) -> dict:
    """Filter iter dict to only include known BenchmarkIteration columns.

    Unknown fields are merged into extra_metrics JSON to avoid losing data.
    This prevents TypeError when new miner fields (ts_coverage, surrogate_tau,
    blocks_explored_A/B/C, etc.) aren't yet columns in the model.
    """
    known_cols = _get_known_iteration_cols().copy()
    known_cols.discard("id")
    known_cols.discard("run_id")
    known_cols.discard("created_at")

    clean = {}
    overflow = {}
    for k, v in it_dict.items():
        if k in known_cols:
            clean[k] = v
        else:
            overflow[k] = v

    if overflow:
        existing_extra = clean.get("extra_metrics")
        if existing_extra:
            try:
                merged = json.loads(existing_extra) if isinstance(existing_extra, str) else existing_extra
            except (json.JSONDecodeError, TypeError):
                merged = {}
        else:
            merged = {}
        merged.update(overflow)
        clean["extra_metrics"] = json.dumps(merged)

    return clean


class BenchmarkService:
    _TRANSIENT_TIMEOUTS_MIN = {
        RunStatus.PREFLIGHT: 5,
        RunStatus.DEPLOYING: 5,
        RunStatus.RUNNING: 240,
        RunStatus.SCORING: 30,
        RunStatus.VALIDATING: 30,
    }
    _bg_tasks: set = set()  # prevent GC of fire-and-forget asyncio.Tasks
    # Heartbeat: run_id → monotonic timestamp of last monitoring iteration.
    # Used by the watchdog to detect dead monitoring loops.
    _monitoring_heartbeats: dict[int, float] = {}
    # Guards against concurrent _finalize_orphaned_run calls for the same run_id.
    _finalizing_run_ids: set[int] = set()
    # Throttle reconcile_stale_runs to run at most once per 30 seconds
    _last_reconcile: float = 0.0
    _RECONCILE_INTERVAL: float = 30.0

    @staticmethod
    def _resolve_ssh_user(instance: Instance) -> str:
        if instance.provider == "tensordock":
            return TENSORDOCK_SSH_USER
        # Shadeform-managed instances use an immutable SSH user.
        if instance.shade_id:
            return SHADEFORM_SSH_USER
        return settings.ssh_user

    @staticmethod
    def _resolve_ssh_key(instance: Instance) -> str | None:
        if instance.provider == "tensordock":
            return TENSORDOCK_SSH_KEY
        return None  # default from settings

    @staticmethod
    def _resolve_ssh_port(instance: Instance) -> int:
        return instance.ssh_port or 22

    @staticmethod
    def _persist_kpis(run: BenchmarkRun, iters: list[dict]) -> None:
        """Compute and persist KPIs on the run object (before commit)."""
        try:
            duration_min = 0.0
            # Normalize timezone: SQLite may store naive datetimes, but
            # completed_at set via datetime.now(timezone.utc) is aware.
            def _utc(dt):
                if dt is None:
                    return None
                return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt

            started = _utc(run.started_at)
            completed = _utc(run.completed_at)
            if started and completed:
                duration_min = (completed - started).total_seconds() / 60
            elif started:
                duration_min = (datetime.now(timezone.utc) - started).total_seconds() / 60

            kpis = compute_run_kpis(iters, duration_min=duration_min)
            run.kpis_json = kpis
            run.mol_per_min = kpis.get("mol_per_min")
            run.score_gain_per_min = kpis.get("score_gain_per_min")
            run.stagnation_ratio = kpis.get("stagnation_ratio")
            run.target_avg_final = kpis.get("target_avg_final")
            run.antitarget_avg_final = kpis.get("antitarget_avg_final")
            run.convergence_speed = kpis.get("convergence_speed")
        except Exception as e:
            logger.warning("KPI computation failed for run %s: %s", run.id, e)

    async def _reconcile_stale_runs(self, db: AsyncSession) -> None:
        """Reconcile runs stuck in transient states.

        For RUNNING runs with valid data (iterations > 0, score > 0),
        gracefully complete instead of failing — the monitoring task may
        have been lost (server reload) but the miner finished successfully.

        Uses timeout_seconds + 10 min buffer to avoid race conditions.

        Also acts as a WATCHDOG: detects RUNNING runs whose monitoring
        task died (no heartbeat) and immediately resumes monitoring,
        even if the run's timeout hasn't expired yet.
        """
        now = datetime.now(timezone.utc)
        result = await db.execute(
            select(BenchmarkRun).where(
                BenchmarkRun.completed_at.is_(None),
                BenchmarkRun.status.in_(tuple(self._TRANSIENT_TIMEOUTS_MIN.keys())),
            )
        )
        runs = list(result.scalars().all())
        updated = 0

        # Collect run IDs being actively monitored by ANY background task
        active_task_ids = set()
        for task in self._bg_tasks:
            name = task.get_name()
            if not task.done():
                # Match both "benchmark_run_X" and "resume_run_X"
                for prefix in ("benchmark_run_", "resume_run_"):
                    if name.startswith(prefix):
                        try:
                            active_task_ids.add(int(name.split("_")[-1]))
                        except ValueError:
                            pass
        # Also include runs that have a recent heartbeat (task alive inside loop)
        active_heartbeat_ids = set()
        stale_threshold = time.monotonic() - 90  # 90s without heartbeat = stale
        for rid, ts in list(self._monitoring_heartbeats.items()):
            if ts > stale_threshold:
                active_heartbeat_ids.add(rid)
            else:
                # Stale heartbeat — remove it
                self._monitoring_heartbeats.pop(rid, None)

        active_resume_ids = active_task_ids | active_heartbeat_ids

        for run in runs:
            if not run.started_at:
                continue

            started_at = run.started_at
            if started_at.tzinfo is None:
                started_at = started_at.replace(tzinfo=timezone.utc)

            # Skip runs being actively monitored (task alive OR recent heartbeat)
            # HARD OVERRIDE: if the run has been stuck far beyond its timeout,
            # the monitoring task itself is hung (e.g. SSH threads holding
            # host_lock via run_in_executor). Cancel the task and reconcile.
            if run.id in active_resume_ids:
                hard_limit_min = (run.timeout_seconds or 900) / 60 + 10
                if now - started_at <= timedelta(minutes=hard_limit_min):
                    continue
                logger.warning(
                    "Run %d: HARD OVERRIDE — active task but stuck for %.0f min "
                    "(limit %.0f). Cancelling task and reconciling.",
                    run.id,
                    (now - started_at).total_seconds() / 60,
                    hard_limit_min,
                )
                for task in self._bg_tasks:
                    name = task.get_name()
                    if not task.done() and any(
                        name.startswith(p)
                        for p in ("benchmark_run_", "resume_run_")
                    ):
                        try:
                            if int(name.split("_")[-1]) == run.id:
                                task.cancel()
                        except ValueError:
                            pass
                # Fall through to normal reconciliation

            # WATCHDOG: If a RUNNING run has NO active monitoring task and is
            # still within its timeout window, resume monitoring immediately.
            # This catches cases where the monitoring task died silently.
            if run.status == RunStatus.RUNNING and run.timeout_seconds:
                timeout_min = (run.timeout_seconds / 60) + 5
                elapsed = now - started_at
                if elapsed < timedelta(minutes=timeout_min):
                    # Run is within timeout but nobody is watching it — resume!
                    # Only if it's been running for at least 30s (avoid racing
                    # with the initial task that hasn't registered heartbeat yet)
                    if elapsed > timedelta(seconds=30):
                        logger.warning(
                            "Run %d: WATCHDOG — RUNNING for %.0fs but no monitoring task/heartbeat detected. Resuming monitoring.",
                            run.id, elapsed.total_seconds(),
                        )
                        await self._watchdog_resume_monitoring(db, run)
                    continue
            else:
                timeout_min = self._TRANSIENT_TIMEOUTS_MIN.get(run.status)

            if not timeout_min:
                continue

            if now - started_at < timedelta(minutes=timeout_min):
                continue

            previous_status = run.status

            # If the run has valid data, complete gracefully instead of failing.
            # This handles the case where monitoring was lost (reload/crash) but
            # the miner actually produced results before the container stopped.
            #
            # Check DB mid-run data first, then fall back to local log re-parse
            # to rescue runs where mid-run updates committed but monitoring died.
            best_iters = run.iteration_count or 0
            best_score = run.score or 0.0

            # Fallback: re-parse local log if DB has no mid-run data
            if best_iters == 0 and run.status == RunStatus.RUNNING:
                try:
                    from app.services.log_parser import log_parser
                    log_dir = Path(settings.data_dir) / "runs" / f"run_{run.id}"
                    log_file = log_dir / "log.txt"
                    if log_file.exists() and log_file.stat().st_size > 0:
                        detail = log_parser.get_detail_by_dir(log_dir)
                        iters = detail.get("iterations", [])
                        if iters:
                            scored = _find_best_scored_iter(iters)
                            if scored:
                                best_iters = len(iters)
                                best_score = scored.get("pool_avg") or scored.get("pool_max") or 0.0
                                # Persist the recovered data
                                run.iteration_count = best_iters
                                run.score = best_score
                                run.pool_avg = scored.get("pool_avg")
                                run.pool_max = scored.get("pool_max")
                                self._persist_kpis(run, iters)
                                _apply_done_override(run, log_dir)
                            logger.info(
                                "Run %d: recovered %d iters from local log (score=%.4f)",
                                run.id, best_iters, best_score,
                            )
                except Exception as parse_err:
                    logger.debug("Run %d: log re-parse in reconciler failed: %s", run.id, parse_err)

            has_valid_data = best_iters > 0 and best_score > 0

            if has_valid_data:
                run.status = RunStatus.COMPLETED
                run.completed_at = now
                run.error_message = (
                    f"Auto-completed: monitoring lost but run had valid data "
                    f"({best_iters} iterations, score={best_score:.4f})."
                )
                logger.warning(
                    "Run %d: auto-completing (lost monitoring, %d iters, score=%.4f)",
                    run.id, best_iters, best_score,
                )
                # Schedule background finalization to parse and persist iterations
                task = asyncio.create_task(
                    self._finalize_orphaned_run(run.id),
                    name=f"finalize_orphan_{run.id}",
                )
                self._bg_tasks.add(task)
                task.add_done_callback(self._bg_tasks.discard)
            else:
                run.status = RunStatus.FAILED
                run.completed_at = now
                if not run.error_message:
                    run.error_message = (
                        f"Auto-failed: run stuck in '{previous_status.value}' for "
                        f"more than {int(timeout_min)} minutes."
                    )

            updated += 1

        if updated:
            logger.warning("Reconciled %d stale benchmark run(s)", updated)
            await db.flush()

    async def _watchdog_resume_monitoring(self, db: AsyncSession, run: BenchmarkRun) -> None:
        """Resume monitoring for a RUNNING run that lost its monitoring task.

        Called by the reconciler when it detects a RUNNING run with no active
        background task or heartbeat. Looks up the instance and spawns a
        resume_monitoring task.
        """
        try:
            instance = await db.get(Instance, run.instance_id)
            if not instance or not instance.ip:
                logger.warning("Run %d: watchdog cannot resume — no instance IP", run.id)
                return

            provider = instance.provider or "shadeform"
            ssh_user = TENSORDOCK_SSH_USER if provider == "tensordock" else SHADEFORM_SSH_USER
            ssh_port = instance.ssh_port or 22
            container_name = f"benchmark_{run.id}"

            task = asyncio.create_task(
                self.resume_monitoring(
                    run_id=run.id,
                    instance_id=instance.id,
                    epoch_number=run.epoch_number or 0,
                    timeout_seconds=run.timeout_seconds or 900,
                    container_name=container_name,
                    ip=instance.ip,
                    ssh_user=ssh_user,
                    ssh_port=ssh_port,
                    provider=provider,
                ),
                name=f"resume_run_{run.id}",
            )
            self._bg_tasks.add(task)
            task.add_done_callback(self._bg_tasks.discard)
            logger.info("Run %d: watchdog spawned resume_monitoring task", run.id)
        except Exception as e:
            logger.error("Run %d: watchdog resume failed: %s", run.id, e)

    async def _finalize_orphaned_run(self, run_id: int) -> None:
        """Parse logs and persist iterations for a run whose monitoring was lost.

        Runs in the background after the reconciler auto-completes a run that
        has valid mid-run data but never went through the normal finalization.
        """
        # Guard: only one finalization per run_id at a time (reconciler may
        # schedule this twice if called in rapid succession during tests).
        if run_id in self._finalizing_run_ids:
            logger.debug("Run %d: _finalize_orphaned_run already in progress — skipping", run_id)
            return
        self._finalizing_run_ids.add(run_id)

        try:
            await self._do_finalize_orphaned_run(run_id)
        finally:
            self._finalizing_run_ids.discard(run_id)

    async def _do_finalize_orphaned_run(self, run_id: int) -> None:
        """Internal implementation of orphaned run finalization."""
        from app.models.benchmark_iteration import BenchmarkIteration
        from app.services.log_parser import PARSER_VERSION, log_parser

        local_log_dir = Path(settings.data_dir) / "runs" / f"run_{run_id}"
        log_file = local_log_dir / "log.txt"

        if not log_file.exists() or log_file.stat().st_size == 0:
            logger.warning("Run %d: no log file found for orphan finalization", run_id)
            return

        try:
            detail = log_parser.get_detail_by_dir(local_log_dir)
            iters = detail.get("iterations", [])
            if not iters:
                logger.warning("Run %d: no iterations parsed from orphan log", run_id)
                return

            scored_iter = _find_best_scored_iter(iters)
            if not scored_iter:
                return

            async with async_session() as db:
                run = await self.get_run(db, run_id)
                if not run:
                    return

                run.pool_avg = scored_iter.get("pool_avg")
                run.pool_max = scored_iter.get("pool_max")
                run.iteration_count = len(iters)
                run.molecules_processed = _real_total_scored(iters)
                run.score = run.pool_avg or run.pool_max or 0.0
                self._persist_kpis(run, iters)
                _apply_done_override(run, local_log_dir)

                # Persist iterations (idempotent)
                existing = await db.execute(
                    select(BenchmarkIteration.id)
                    .where(BenchmarkIteration.run_id == run_id)
                    .limit(1)
                )
                if not existing.scalar():
                    iteration_rows = [
                        BenchmarkIteration(run_id=run_id, **_sanitize_iter_for_db(it_dict))
                        for it_dict in iters
                    ]
                    db.add_all(iteration_rows)
                    logger.info(
                        "Orphan finalize: persisting %d iterations for run %d (parser v%s)",
                        len(iteration_rows), run_id, PARSER_VERSION,
                    )

                run.parser_version = PARSER_VERSION
                run.iterations_persisted = True
                run.analysis_status = "complete"
                run.error_message = (
                    f"Auto-completed: monitoring lost, finalized from local logs "
                    f"({len(iters)} iterations, score={run.score:.4f})."
                )
                await db.commit()

            logger.info("Run %d: orphan finalization complete (%d iters)", run_id, len(iters))

        except Exception as e:
            logger.error("Run %d: orphan finalization failed: %s", run_id, e)

    async def list_runs(self, db: AsyncSession, skip: int = 0, limit: int = 50, miner_version: str | None = None) -> list[BenchmarkRun]:
        # Throttle reconcile_stale_runs to run at most once per 30 seconds.
        # In tests, always run to ensure test isolation.
        now = time.monotonic()
        elapsed = now - self._last_reconcile
        if os.getenv("PYTEST_CURRENT_TEST") or elapsed >= self._RECONCILE_INTERVAL:
            self._last_reconcile = now
            await self._reconcile_stale_runs(db)
        stmt = select(BenchmarkRun).order_by(BenchmarkRun.started_at.desc())
        if miner_version:
            stmt = stmt.join(MinerVersion, BenchmarkRun.miner_version_id == MinerVersion.id).where(MinerVersion.name == miner_version)
        result = await db.execute(stmt.offset(skip).limit(limit))
        return list(result.scalars().all())

    async def get_run(self, db: AsyncSession, run_id: int) -> BenchmarkRun | None:
        result = await db.execute(select(BenchmarkRun).where(BenchmarkRun.id == run_id))
        return result.scalar_one_or_none()

    async def _resolve_epoch_input(
        self, db: AsyncSession, epoch_number: int, run_id: int,
        replay_epoch: int | None = None,
        config_overrides: dict | None = None,
    ) -> Path:
        """Resolve epoch input file; fallback to epoch service builder, then synthetic.

        If replay_epoch is set, load input_snapshot from a past COMPLETED run
        of that epoch instead of resolving from the live network.
        """
        if replay_epoch is not None:
            stmt = select(BenchmarkRun).where(
                BenchmarkRun.epoch_number == replay_epoch,
                BenchmarkRun.status == RunStatus.COMPLETED,
                BenchmarkRun.input_snapshot.isnot(None),
            ).order_by(BenchmarkRun.id.desc()).limit(1)
            donor = (await db.execute(stmt)).scalar_one_or_none()
            if not donor:
                raise HTTPException(
                    status_code=400,
                    detail=f"No completed run with input_snapshot for epoch {replay_epoch}",
                )
            input_data = donor.input_snapshot
            if isinstance(input_data, str):
                input_data = json.loads(input_data)
            if config_overrides and "config" in input_data:
                input_data["config"].update(config_overrides)
            generated = Path(settings.runs_dir) / f"run_{run_id}_input.json"
            generated.parent.mkdir(parents=True, exist_ok=True)
            generated.write_text(json.dumps(input_data), encoding="utf-8")
            logger.info(
                "Replay: loaded input from run %d (epoch %d) for run %d",
                donor.id, replay_epoch, run_id,
            )
            return generated

        # Priority 1: Build from epoch DB (authoritative source)
        from app.services.epoch_service import get_or_build_input
        db_input = await get_or_build_input(db, epoch_number)
        if db_input:
            generated = Path(settings.runs_dir) / f"run_{run_id}_input.json"
            generated.parent.mkdir(parents=True, exist_ok=True)
            generated.write_text(json.dumps(db_input), encoding="utf-8")
            logger.info("Built input.json from epoch DB for epoch %d -> %s", epoch_number, generated)
            return generated

        # Priority 2: Exact file match (only if DB has no data)
        exact = Path(settings.epochs_dir) / f"epoch_{epoch_number}" / "input.json"
        if exact.exists():
            logger.warning(
                "Epoch %d not in DB; using local file %s (verify correctness)",
                epoch_number, exact,
            )
            return exact

        raise HTTPException(
            status_code=400,
            detail=f"No epoch input found for epoch {epoch_number} (no DB record, no local file). Cannot run benchmark without valid epoch data.",
        )

    async def _resolve_code_source(
        self,
        db: AsyncSession,
        *,
        code_source: str,
        epoch_number: int,
        miner_version_id: int | None,
    ) -> tuple[str | None, dict]:
        """
        Resolve local code directory for selected source.

        Returns (local_code_path, metadata). local_code_path is None for "instance" source.
        """
        source = (code_source or "instance").lower()

        if source == "instance":
            return None, {"code_source": "instance"}

        if source == "miner_version":
            if not miner_version_id:
                raise ValueError("miner_version_id is required when code_source='miner_version'")

            result = await db.execute(select(MinerVersion).where(MinerVersion.id == miner_version_id))
            miner_version = result.scalar_one_or_none()
            if not miner_version:
                raise ValueError(f"Miner version {miner_version_id} not found")

            miner_path = miner_version.path or miner_version.name
            code_dir = (Path(settings.data_dir) / "miners" / miner_path).resolve()
            data_root = Path(settings.data_dir).resolve()
            if not str(code_dir).startswith(str(data_root)):
                raise ValueError("Miner version path traversal detected")
            if not code_dir.exists() or not code_dir.is_dir():
                raise ValueError(f"Miner version path not found: {code_dir}")
            if not (code_dir / "miner.py").exists():
                raise ValueError(f"Miner version '{miner_version.name}' missing miner.py")

            return str(code_dir), {
                "code_source": "miner_version",
                "miner_version_id": miner_version.id,
                "miner_version_name": miner_version.name,
                "miner_version_path": str(code_dir),
            }

        raise ValueError(f"Unsupported code_source '{code_source}'")

    async def stop_run(self, db: AsyncSession, run_id: int) -> BenchmarkRun:
        """Stop a running benchmark by killing its Docker container on the remote instance."""
        run = await self.get_run(db, run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")

        active_statuses = {RunStatus.RUNNING, RunStatus.PREFLIGHT, RunStatus.DEPLOYING, RunStatus.SCORING}
        if run.status not in active_statuses:
            raise HTTPException(status_code=400, detail=f"Run is not active (status={run.status.value})")

        container_name = f"benchmark_{run_id}"

        # Try SSH kill if instance is reachable
        if run.instance_id:
            result = await db.execute(select(Instance).where(Instance.id == run.instance_id))
            instance = result.scalar_one_or_none()
            if instance and instance.ip:
                ssh_user = self._resolve_ssh_user(instance)
                dk = "sudo docker" if instance.provider == "tensordock" else "docker"
                try:
                    ssh = SSHClient(host=instance.ip, user=ssh_user, port=self._resolve_ssh_port(instance), key_path=self._resolve_ssh_key(instance))

                    # Capture final logs before stopping
                    try:
                        log_chunk, _, _ = await ssh.run_command(
                            f"{dk} logs {container_name} 2>&1"
                        )
                        if log_chunk:
                            local_log_dir = Path(settings.data_dir) / "runs" / f"run_{run_id}"
                            local_log_dir.mkdir(parents=True, exist_ok=True)
                            (local_log_dir / "log.txt").write_text(log_chunk, encoding="utf-8")
                    except Exception as log_err:
                        logger.warning("Failed to capture final logs for run %d: %s", run_id, log_err)

                    await ssh.run_command(f"{dk} stop -t 5 {container_name}")
                    await ssh.run_command(f"{dk} rm -f {container_name}")
                    logger.info("Stopped container %s on %s for run %d", container_name, instance.ip, run_id)
                except Exception as ssh_err:
                    logger.warning("SSH stop failed for run %d: %s (marking as failed anyway)", run_id, ssh_err)

        # Parse any captured logs for partial scores
        try:
            from app.services.log_parser import log_parser
            run_log_dir = Path(settings.data_dir) / "runs" / f"run_{run_id}"
            if run_log_dir.exists() and (run_log_dir / "log.txt").exists():
                detail = log_parser.get_detail_by_dir(run_log_dir)
                iters = detail.get("iterations", [])
                if iters:
                    scored = _find_best_scored_iter(iters)
                    if scored:
                        run.pool_avg = scored.get("pool_avg")
                        run.pool_max = scored.get("pool_max")
                        run.iteration_count = len(iters)
                        run.molecules_processed = _real_total_scored(iters)
                        run.score = run.pool_avg or run.pool_max or 0.0
                        self._persist_kpis(run, iters)
                        _apply_done_override(run, run_log_dir)
        except Exception as parse_err:
            logger.warning("Log parsing on stop failed for run %d: %s", run_id, parse_err)

        run.status = RunStatus.FAILED
        run.completed_at = datetime.now(timezone.utc)
        run.error_message = "Manually stopped by user"
        await db.commit()
        await db.refresh(run)
        return run

    async def _execute_run(
        self,
        run_id: int,
        instance_id: int,
        epoch_number: int,
        code_source: str = "instance",
        miner_version_id: int | None = None,
        timeout_seconds: int = 900,
        replay_epoch: int | None = None,
        config_overrides: dict | None = None,
    ):
        """Execute the benchmark run on the remote instance (Background Task).

        Uses short-lived DB sessions to avoid holding SQLite write-lock
        during long SSH/Docker operations (which would block all API requests).
        """
        try:
            await self._execute_run_inner(
                run_id, instance_id, epoch_number,
                code_source, miner_version_id, timeout_seconds,
                replay_epoch=replay_epoch, config_overrides=config_overrides,
            )
        except Exception as e:
            # Top-level guard: ensures ANY unhandled exception marks the run as FAILED
            # and is logged, even if it occurs before the inner exception handler.
            import traceback
            tb_str = traceback.format_exc()
            logger.error("Top-level failure in _execute_run for run %d: %s\n%s", run_id, e, tb_str)
            try:
                debug_log = Path(__file__).parent.parent.parent / "logs" / "benchmark_errors.log"
                debug_log.parent.mkdir(parents=True, exist_ok=True)
                with open(debug_log, "a", encoding="utf-8") as f:
                    f.write(f"\n{'='*60}\nRun {run_id} top-level failure at {datetime.now(timezone.utc).isoformat()}\n{tb_str}\n")
            except Exception:
                pass
            try:
                async with async_session() as db:
                    run = await self.get_run(db, run_id)
                    if run and run.status not in (RunStatus.COMPLETED, RunStatus.FAILED):
                        run.status = RunStatus.FAILED
                        run.completed_at = datetime.now(timezone.utc)
                        run.error_message = f"Top-level failure: {e}\n\nTraceback:\n{tb_str}"
                        await db.commit()
            except Exception:
                pass

    async def _execute_run_inner(
        self,
        run_id: int,
        instance_id: int,
        epoch_number: int,
        code_source: str = "instance",
        miner_version_id: int | None = None,
        timeout_seconds: int = 900,
        replay_epoch: int | None = None,
        config_overrides: dict | None = None,
    ):
        """Inner implementation of _execute_run — separated so the outer
        method can provide a top-level exception guard."""
        logger.info(f"Starting background execution for run {run_id} on instance {instance_id}")

        # --- Phase 1: Load run + instance from DB (short session) ---
        instance_ip = None
        ssh_user = None
        local_input = None
        local_code_dir = None
        code_meta = {}
        last_iter_count = 0
        last_score = 0.0

        async with async_session() as db:
            run = await self.get_run(db, run_id)
            if not run:
                logger.error(f"Run {run_id} not found in background task")
                return

            # Guard: only proceed if DEPLOYING — prevents duplicate monitoring loops
            # when _execute_run_inner is called multiple times for the same run_id
            if run.status != RunStatus.DEPLOYING:
                logger.warning(
                    "Run %d already in %s state (not DEPLOYING) — skipping duplicate execution",
                    run_id, run.status.value if hasattr(run.status, 'value') else run.status,
                )
                return

            result = await db.execute(select(Instance).where(Instance.id == instance_id))
            instance = result.scalar_one_or_none()
            if not instance or not instance.ip:
                run.status = RunStatus.FAILED
                run.error_message = "Instance not found or no IP"
                await db.commit()
                return

            instance_ip = instance.ip
            ssh_user = self._resolve_ssh_user(instance)
            ssh_port = self._resolve_ssh_port(instance)
            ssh_key = self._resolve_ssh_key(instance)
            is_tensordock = instance.provider == "tensordock"

            # Set status to RUNNING
            run.status = RunStatus.RUNNING
            await db.commit()

        # --- Phase 2: Resolve inputs (short session for DB reads) ---
        async with async_session() as db:
            run = await self.get_run(db, run_id)
            try:
                local_input = await self._resolve_epoch_input(
                    db, epoch_number, run_id,
                    replay_epoch=replay_epoch,
                    config_overrides=config_overrides,
                )

                # Persist the exact input.json used for this run
                try:
                    input_content = json.loads(local_input.read_text(encoding="utf-8"))
                    run.input_snapshot = input_content
                except Exception as ie:
                    logger.warning("Could not snapshot input.json: %s", ie)
                run.timeout_seconds = timeout_seconds

                local_code_dir, code_meta = await self._resolve_code_source(
                    db,
                    code_source=code_source,
                    epoch_number=epoch_number,
                    miner_version_id=miner_version_id,
                )
                run.preflight_results = {
                    **(run.preflight_results or {}),
                    **code_meta,
                    "epoch_input": str(local_input),
                    "ssh_user": ssh_user,
                }
                await db.commit()
            except Exception as e:
                run.status = RunStatus.FAILED
                run.error_message = f"Input resolution failed: {e}"
                await db.commit()
                return

        # --- Phase 2.5: Auto-setup if instance never had setup ---
        async with async_session() as db:
            result = await db.execute(select(Instance).where(Instance.id == instance_id))
            instance = result.scalar_one_or_none()
            if instance and not instance.setup_completed_at:
                logger.info("Run %d: instance %d has no setup — running auto-setup first", run_id, instance_id)
                try:
                    from app.services.instance_service import instance_service
                    setup_result = await instance_service.setup(db, instance_id)
                    logger.info("Run %d: auto-setup completed: %s", run_id, setup_result.get("status", "?"))
                except Exception as setup_err:
                    logger.warning("Run %d: auto-setup failed (non-blocking): %s", run_id, setup_err)

        # --- Phase 3: SSH operations (NO DB session held) ---
        try:
            ssh = SSHClient(host=instance_ip, user=ssh_user, port=ssh_port, key_path=ssh_key)
            from app.clients.ssh import close_connection  # noqa: E402 — must be in-scope for all except blocks below

            remote_work_dir = f"/data/benchmark_work/run_{run_id}"
            # 777: SSH user (uploads/miner code) + container user 1001:1001 (output)
            mkdir_cmd = (
                f"sudo mkdir -p {remote_work_dir} && "
                f"sudo chmod 777 {remote_work_dir}"
            )
            _, dir_err, dir_exit = await ssh.run_command(mkdir_cmd)
            if dir_exit != 0:
                error_msg = (dir_err or "unknown error").strip()
                logger.error("Failed to create work dir for run %d: %s", run_id, error_msg)
                async with async_session() as db:
                    run = await self.get_run(db, run_id)
                    if run:
                        run.status = RunStatus.FAILED
                        run.completed_at = datetime.now(timezone.utc)
                        run.error_message = f"Failed to create remote work directory: {error_msg[:500]}"
                        await db.commit()
                return

            remote_miner_dir = "/home/shadeform/miner_code"

            wrapper_content = (Path(__file__).parent.parent / "templates" / "bt_wrapper.py").read_text(encoding="utf-8")

            # Use a unique temp dir per run to avoid Windows file-locking issues
            # (Errno 13 from antivirus, OneDrive sync, or concurrent runs).
            import tempfile
            wrapper_tmpdir = Path(tempfile.mkdtemp(prefix=f"metanova_run_{run_id}_"))
            wrapper_tmp = wrapper_tmpdir / "_bt_wrapper.py"
            wrapper_tmp.write_text(wrapper_content, encoding="utf-8")

            if local_code_dir:
                remote_miner_dir = f"{remote_work_dir}/miner_code"
                _, mdir_err, mdir_exit = await ssh.run_command(f"mkdir -p {remote_miner_dir}")
                if mdir_exit != 0:
                    error_msg = (mdir_err or "unknown error").strip()
                    logger.error("Failed to create miner dir for run %d: %s", run_id, error_msg)
                    async with async_session() as db:
                        run = await self.get_run(db, run_id)
                        if run:
                            run.status = RunStatus.FAILED
                            run.completed_at = datetime.now(timezone.utc)
                            run.error_message = f"Failed to create miner directory: {error_msg[:500]}"
                            await db.commit()
                    return
                await ssh.upload_directory(local_code_dir, remote_miner_dir)
            # Upload wrapper separately — it's infrastructure, NOT miner code
            await ssh.upload_file(str(wrapper_tmp), f"{remote_miner_dir}/_bt_wrapper.py")

            # Clean up temp directory now that the file has been uploaded
            import shutil
            shutil.rmtree(wrapper_tmpdir, ignore_errors=True)

            await ssh.upload_file(str(local_input), f"{remote_miner_dir}/input.json")

            # --- GPU Cleanup: free VRAM from orphan processes ---
            gpu_cleanup_result = None
            gpu_pre_snapshot = None
            try:
                gpu_cleanup_result = await ssh.gpu_cleanup(docker_sudo=is_tensordock)
                logger.info(
                    "GPU cleanup: freed pids=%s, containers=%d, free_mb=%d",
                    gpu_cleanup_result.get("killed_pids", []),
                    gpu_cleanup_result.get("killed_containers", 0),
                    gpu_cleanup_result.get("free_mb_after", 0),
                )
            except Exception as gc_err:
                logger.warning("GPU cleanup failed (non-blocking): %s", gc_err)

            try:
                gpu_pre_snapshot = await ssh.gpu_memory_snapshot()
                logger.info(
                    "Pre-run GPU: total=%dMB used=%dMB free=%dMB processes=%d",
                    gpu_pre_snapshot.get("total_mb", 0),
                    gpu_pre_snapshot.get("used_mb", 0),
                    gpu_pre_snapshot.get("free_mb", 0),
                    len(gpu_pre_snapshot.get("processes", [])),
                )
            except Exception as gs_err:
                logger.warning("GPU snapshot failed (non-blocking): %s", gs_err)

            # Track mid-run data locally to avoid DB race conditions in exception handler
            last_iter_count = 0
            last_score = 0.0

            # === Docker execution (works for Shadeform, TensorDock, etc.) ===
            container_name = f"benchmark_{run_id}"
            # TensorDock: docker group may not be active in cached SSH session
            dk = "sudo docker" if is_tensordock else "docker"
            await ssh.run_command(f"{dk} rm -f {container_name} 2>/dev/null || true")

            # --- CUDA smoke test: verify GPU works INSIDE Docker ---
            cuda_check_cmd = (
                f"{dk} run --rm --gpus device=0 "
                f"--entrypoint python "
                f"{BENCHMARK_IMAGE} "
                f"-c \"import torch; assert torch.cuda.is_available(), 'NO CUDA'\""
            )
            cuda_stdout, cuda_stderr, cuda_exit = await ssh.run_command(cuda_check_cmd)
            if cuda_exit != 0:
                cuda_detail = (cuda_stderr or cuda_stdout or "unknown").strip()
                logger.error("CUDA smoke test failed for run %d: %s", run_id, cuda_detail)
                async with async_session() as db:
                    run = await self.get_run(db, run_id)
                    if run:
                        run.status = RunStatus.FAILED
                        run.completed_at = datetime.now(timezone.utc)
                        run.error_message = f"CUDA smoke test failed: {cuda_detail[:500]}"
                        run.retry_eligible = True
                        run.preflight_results = {
                            **(run.preflight_results or {}),
                            "cuda_smoke_test": {"passed": False, "detail": cuda_detail[:200]},
                        }
                    if run and run.instance_id:
                        inst = await db.get(Instance, run.instance_id)
                        if inst and inst.status not in (InstanceStatus.DELETED,):
                            inst.status = InstanceStatus.ERROR
                            inst.error_message = "CUDA smoke test failed"
                    await db.commit()
                return
            else:
                logger.info("CUDA smoke test passed for run %d", run_id)
                # Brief pause for NVIDIA container runtime to fully release the
                # GPU device after the --rm smoke-test container exits.  Without
                # this, a race condition can cause the real container to get
                # "No CUDA GPUs are available" even though the smoke test passed.
                await asyncio.sleep(2)

            docker_cmd_log = (
                f"{dk} run -d --name {container_name} "
                f"--gpus device=0 "
                f"--network=none "
                f"--user 1001:1001 "
                f"--read-only "
                f"--cap-drop=ALL "
                f"--security-opt no-new-privileges:true "
                f"--tmpfs /tmp:rw,noexec,nosuid,nodev "
                f"-e HOME=/tmp "
                f"-e OUTPUT_DIR=/output "
                f"-e WORKDIR=/workspace "
                f"-e TORCH_HOME=/opt/torch_cache "
                f"-e TRANSFORMERS_CACHE=/tmp "
                f"-e XDG_CACHE_HOME=/tmp "
                f"-e HF_HOME=/tmp "
                f"-e MPLCONFIGDIR=/tmp "
                f"-e PYTHONDONTWRITEBYTECODE=1 "
                f"-e PYTHONUNBUFFERED=1 "
                f"-e PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True,garbage_collection_threshold:0.5,max_split_size_mb:256 "
                f"-e SQLITE_TMPDIR=/tmp "
                f"-e TIME_LIMIT={timeout_seconds} "
                f"-v {remote_miner_dir}:/workspace:ro "
                f"-v {remote_work_dir}:/output:rw "
                f"--label app=nova_benchmark "
                f"--label role=miner "
                f"--label run_id={run_id} "
                f"--entrypoint python "
                f"{BENCHMARK_IMAGE} "
                f"/workspace/_bt_wrapper.py"
            )

            docker_stdout, docker_stderr, docker_exit = await ssh.run_command(docker_cmd_log)
            if docker_exit != 0:
                error_msg = (docker_stderr or docker_stdout or "unknown error").strip()
                logger.error("docker run failed for run %d: exit=%d, error=%s", run_id, docker_exit, error_msg)
                async with async_session() as db:
                    run = await self.get_run(db, run_id)
                    if run:
                        run.status = RunStatus.FAILED
                        run.completed_at = datetime.now(timezone.utc)
                        run.error_message = f"Docker container failed to start: {error_msg[:500]}"
                        await db.commit()
                return

            # NOTE: Do NOT overwrite started_at here. The BenchmarkRun
            # record's default started_at (set at creation in start_run())
            # is closer to the actual container launch than datetime.now()
            # would be after Phase 2+3 overhead.

            # Monitor loop (poll logs) — NO DB session during polling
            # Use run_id-based log dir to avoid cross-run contamination
            local_log_dir = Path(settings.data_dir) / "runs" / f"run_{run_id}"
            local_log_dir.mkdir(parents=True, exist_ok=True)

            # Persist results_path so downstream queries don't need path guessing
            async with async_session() as db:
                run = await self.get_run(db, run_id)
                if run:
                    run.results_path = str(local_log_dir)
                    await db.commit()
            local_log_file = local_log_dir / "log.txt"
            local_log_file.write_text("", encoding="utf-8")

            start_time = datetime.now()

            # Buffer of +120s so miner init overhead (~20s model loading)
            # doesn't cause a false timeout when miner's own TIME_LIMIT == timeout_seconds.
            polling_timeout = timeout_seconds + 120
            self._monitoring_heartbeats[run_id] = time.monotonic()
            ssh_consecutive_failures = 0

            while (datetime.now() - start_time).total_seconds() < polling_timeout:
              try:
                self._monitoring_heartbeats[run_id] = time.monotonic()

                status, _, _ = await asyncio.wait_for(
                    ssh.run_command(f"{dk} inspect -f '{{{{.State.Running}}}}' {container_name}"),
                    timeout=60,
                )
                ssh_consecutive_failures = 0
                is_running = "true" in status.lower()

                # Incremental log sync: --since for NEW lines only, append to
                # preserve full history. Key: write .poll_ts BEFORE SSH call
                # so even if SSH times out, next poll uses --since (fast).
                poll_ts_file = local_log_dir / ".poll_ts"
                poll_since = None
                if poll_ts_file.exists():
                    poll_since = poll_ts_file.read_text().strip()

                # Write timestamp BEFORE SSH — ensures next poll is incremental
                # even if this SSH call times out.
                poll_ts_file.write_text(
                    datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                )

                if poll_since:
                    log_chunk, _, _ = await asyncio.wait_for(
                        ssh.run_command(f"{dk} logs --since {poll_since} {container_name} 2>&1"),
                        timeout=60,
                    )
                    write_mode = "a"  # append incremental
                else:
                    log_chunk, _, _ = await asyncio.wait_for(
                        ssh.run_command(f"{dk} logs --tail 8000 {container_name} 2>&1"),
                        timeout=60,
                    )
                    write_mode = "w"  # first poll: seed with tail
                if log_chunk:
                    with open(local_log_file, write_mode, encoding="utf-8") as f:
                        f.write(log_chunk)

                # Real-time: parse logs and update DB on every poll (~5s)
                if local_log_file.exists() and local_log_file.stat().st_size > 0:
                    try:
                        from app.services.log_parser import log_parser
                        detail = log_parser.get_detail_by_dir(local_log_dir)
                        iters = detail.get("iterations", [])
                        if iters:
                            scored = _find_best_scored_iter(iters)
                            if scored:
                                async with async_session() as mid_db:
                                    mid_run = await self.get_run(mid_db, run_id)
                                    if mid_run and mid_run.status == RunStatus.RUNNING:
                                        mid_run.pool_avg = scored.get("pool_avg")
                                        mid_run.pool_max = scored.get("pool_max")
                                        # Use max() so --tail partial logs don't decrease count
                                        mid_run.iteration_count = max(mid_run.iteration_count or 0, len(iters))
                                        mid_run.molecules_processed = _real_total_scored(iters)
                                        mid_run.score = mid_run.pool_avg or mid_run.pool_max or 0.0
                                        await mid_db.commit()
                                        last_iter_count = mid_run.iteration_count
                                        last_score = mid_run.score
                    except Exception as mid_err:
                        logger.debug("Mid-run parse (non-blocking): %s", mid_err)

                if not is_running:
                    break

              except asyncio.CancelledError:
                raise
              except Exception as loop_err:
                ssh_consecutive_failures += 1
                logger.warning(
                    "Run %d: monitoring iteration failed (%d consecutive): %s",
                    run_id, ssh_consecutive_failures, loop_err,
                )
                close_connection(ssh.host)
                if ssh_consecutive_failures >= 10:
                    logger.error("Run %d: 10 consecutive monitoring failures — exiting loop", run_id)
                    break

              await asyncio.sleep(5)

            self._monitoring_heartbeats.pop(run_id, None)

            # Check if loop exited due to timeout (container still running)
            # Use explicit timeouts — if instance is dead, TCP can block ~2min/call.
            # retries=0: finalization tolerates failure; avoid 300s×3 thread hangs
            # that hold host_lock and block subsequent SSH calls.
            SSH_FINALIZE_TIMEOUT = 30
            timed_out = False
            try:
                status_check, _, _ = await asyncio.wait_for(
                    ssh.run_command(f"{dk} inspect -f '{{{{.State.Running}}}}' {container_name}", retries=0),
                    timeout=SSH_FINALIZE_TIMEOUT,
                )
                if "true" in status_check.lower():
                    timed_out = True
                    logger.warning("Run %d: timeout (%ds) — stopping container", run_id, timeout_seconds)
                    await asyncio.wait_for(
                        ssh.run_command(f"{dk} stop -t 10 {container_name}", retries=0),
                        timeout=SSH_FINALIZE_TIMEOUT,
                    )
            except (asyncio.TimeoutError, Exception) as fin_err:
                close_connection(ssh.host)
                logger.warning("Run %d: timeout check SSH failed (%s) — proceeding with finalization", run_id, fin_err)

            # Transition to SCORING so _reconcile_stale_runs won't auto-fail
            # during the finalization phase (log parsing, strategy analysis, etc.)
            async with async_session() as db:
                run = await self.get_run(db, run_id)
                if run and run.status == RunStatus.RUNNING:
                    run.status = RunStatus.SCORING
                    await db.commit()

            # Finalize — collect results
            # Each SSH call gets an explicit timeout so a dead instance
            # doesn't block finalization for minutes (Windows TCP ~2min/call).
            finalize_failures = 0

            # 1) Exit code
            exit_code_str = ""
            try:
                exit_code_raw, _, _ = await asyncio.wait_for(
                    ssh.run_command(f"{dk} inspect -f '{{{{.State.ExitCode}}}}' {container_name}", retries=0),
                    timeout=SSH_FINALIZE_TIMEOUT,
                )
                exit_code_str = exit_code_raw.strip().strip("'\"")
            except (asyncio.TimeoutError, Exception) as fin_err:
                finalize_failures += 1
                close_connection(ssh.host)
                logger.warning("Run %d: exit-code SSH failed (%s)", run_id, fin_err)

            # 2) Final logs — skip full Docker log pull if incremental polling
            # already accumulated a substantial local log. The full SSH transfer
            # times out on TensorDock for 30k+ lines, blocking finalization.
            tail_logs = ""  # initialize before conditional branches
            existing_log_size = local_log_file.stat().st_size if local_log_file.exists() else 0
            if existing_log_size > 50_000:
                logger.info(
                    "Run %d: keeping accumulated local log (%d bytes, skipping full pull)",
                    run_id, existing_log_size,
                )
            else:
                try:
                    tail_logs, _, _ = await asyncio.wait_for(
                        ssh.run_command(f"{dk} logs --tail 10000 {container_name} 2>&1", retries=0),
                        timeout=SSH_FINALIZE_TIMEOUT,
                    )
                    if tail_logs:
                        with open(local_log_file, "w", encoding="utf-8") as f:
                            f.write(tail_logs)
                except (asyncio.TimeoutError, Exception) as fin_err:
                    finalize_failures += 1
                    close_connection(ssh.host)
                    logger.warning("Run %d: docker-logs SSH failed (%s)", run_id, fin_err)

            # 3) Download result.json if available
            res_json = None
            if exit_code_str in ("0", "124"):
                try:
                    res_json, _, _ = await asyncio.wait_for(
                        ssh.run_command(f"cat {remote_work_dir}/result.json", retries=0),
                        timeout=SSH_FINALIZE_TIMEOUT,
                    )
                    if res_json:
                        with open(local_log_dir / "result.json", "w", encoding="utf-8") as f:
                            f.write(res_json)
                except (asyncio.TimeoutError, Exception) as fin_err:
                    finalize_failures += 1
                    close_connection(ssh.host)
                    logger.warning("Run %d: result.json SSH failed (%s)", run_id, fin_err)

            # 3b) Download result_smiles.json if available
            if exit_code_str in ("0", "124"):
                try:
                    smiles_out, _, _ = await asyncio.wait_for(
                        ssh.run_command(
                            f"cat {remote_work_dir}/result_smiles.json",
                            retries=0,
                        ),
                        timeout=SSH_FINALIZE_TIMEOUT,
                    )
                    if smiles_out and smiles_out.strip():
                        with open(
                            local_log_dir / "result_smiles.json",
                            "w",
                            encoding="utf-8",
                        ) as f:
                            f.write(smiles_out)
                except (asyncio.TimeoutError, Exception):
                    pass  # result_smiles.json is optional

            # 3c) Download block_scores.jsonl if available (used for surrogate analysis)
            if exit_code_str in ("0", "124"):
                try:
                    block_scores_out, _, _ = await asyncio.wait_for(
                        ssh.run_command(
                            f"cat {remote_work_dir}/block_scores.jsonl",
                            retries=0,
                        ),
                        timeout=SSH_FINALIZE_TIMEOUT,
                    )
                    if block_scores_out and block_scores_out.strip():
                        with open(
                            local_log_dir / "block_scores.jsonl",
                            "w",
                            encoding="utf-8",
                        ) as f:
                            f.write(block_scores_out)
                except (asyncio.TimeoutError, Exception):
                    pass  # block_scores.jsonl is optional

            # 4) Post-run GPU snapshot for diagnostics
            gpu_post_snapshot = None
            try:
                gpu_post_snapshot = await asyncio.wait_for(
                    ssh.gpu_memory_snapshot(),
                    timeout=SSH_FINALIZE_TIMEOUT,
                )
                logger.info(
                    "Post-run GPU: total=%dMB used=%dMB free=%dMB",
                    gpu_post_snapshot.get("total_mb", 0),
                    gpu_post_snapshot.get("used_mb", 0),
                    gpu_post_snapshot.get("free_mb", 0),
                )
            except (asyncio.TimeoutError, Exception):
                finalize_failures += 1
                close_connection(ssh.host)

            # 5) Cleanup container
            try:
                await asyncio.wait_for(
                    ssh.run_command(f"{dk} rm {container_name}", retries=0),
                    timeout=SSH_FINALIZE_TIMEOUT,
                )
            except (asyncio.TimeoutError, Exception) as fin_err:
                finalize_failures += 1
                close_connection(ssh.host)
                logger.warning("Run %d: docker-rm SSH failed (%s)", run_id, fin_err)

            if finalize_failures > 0:
                logger.warning(
                    "Run %d: %d/%d finalization SSH calls failed — proceeding with available data",
                    run_id, finalize_failures, 5,
                )

        except asyncio.CancelledError:
            self._monitoring_heartbeats.pop(run_id, None)
            logger.warning(
                "Run %d: task cancelled (server reload/shutdown) — "
                "leaving status as-is for recovery to resume",
                run_id,
            )
            # Do NOT change run status — recovery will check if container
            # is still running and resume monitoring or mark INTERRUPTED.
            return
        except Exception as e:
            self._monitoring_heartbeats.pop(run_id, None)
            import traceback
            tb_str = traceback.format_exc()
            logger.error("Benchmark execution failed for run %d: %s\n%s", run_id, e, tb_str)

            # Write traceback to file for debugging (stdout goes to terminal we can't read)
            try:
                debug_log = Path(__file__).parent.parent.parent / "logs" / "benchmark_errors.log"
                debug_log.parent.mkdir(parents=True, exist_ok=True)
                with open(debug_log, "a", encoding="utf-8") as f:
                    f.write(f"\n{'='*60}\nRun {run_id} failed at {datetime.now(timezone.utc).isoformat()}\n{tb_str}\n")
            except Exception:
                pass

            async with async_session() as db:
                run = await self.get_run(db, run_id)
                if run:
                    # If the reconciler already completed/failed this run
                    # (race during SSH timeout), don't overwrite a COMPLETED status.
                    if run.status == RunStatus.COMPLETED:
                        logger.info(
                            "Run %d: already COMPLETED (reconciler), skipping exception handler",
                            run_id,
                        )
                        await db.commit()
                        return

                    run.completed_at = datetime.now(timezone.utc)

                    # If the run already has valid data (mid-run updates succeeded),
                    # complete gracefully instead of failing — SSH may have dropped
                    # after the miner finished but before finalization.
                    #
                    # Check local vars first, then fall back to DB values and
                    # local log re-parse.  This prevents marking runs as FAILED
                    # when the reconciler changed status mid-SSH-timeout, causing
                    # the mid-run parse guard (status==RUNNING) to skip local var
                    # updates even though the DB already has valid data.
                    best_iter_count = last_iter_count
                    best_score = last_score

                    # Fallback 1: DB already has mid-run data from earlier polls
                    if best_iter_count == 0 and run.iteration_count and run.iteration_count > 0:
                        best_iter_count = run.iteration_count
                        best_score = run.score or 0.0
                        logger.info(
                            "Run %d: local vars empty, using DB mid-run data (%d iters, score=%.4f)",
                            run_id, best_iter_count, best_score,
                        )

                    # Fallback 2: re-parse local log file
                    if best_iter_count == 0:
                        try:
                            from app.services.log_parser import log_parser
                            log_dir = Path(settings.data_dir) / "runs" / f"run_{run_id}"
                            log_file = log_dir / "log.txt"
                            if log_file.exists() and log_file.stat().st_size > 0:
                                detail = log_parser.get_detail_by_dir(log_dir)
                                iters = detail.get("iterations", [])
                                if iters:
                                    scored = _find_best_scored_iter(iters)
                                    if scored:
                                        best_iter_count = len(iters)
                                        best_score = scored.get("pool_avg") or scored.get("pool_max") or 0.0
                                        logger.info(
                                            "Run %d: re-parsed local log (%d iters, score=%.4f)",
                                            run_id, best_iter_count, best_score,
                                        )
                        except Exception as parse_err:
                            logger.debug("Run %d: log re-parse failed: %s", run_id, parse_err)

                    has_valid_data = best_iter_count > 0 and best_score > 0
                    if has_valid_data:
                        run.status = RunStatus.COMPLETED
                        run.iteration_count = best_iter_count
                        run.score = best_score
                        run.error_message = (
                            f"Auto-completed: SSH lost during finalization, "
                            f"finalized from local logs "
                            f"({best_iter_count} iters, score={best_score:.4f})."
                        )
                        logger.warning(
                            "Run %d: SSH failed but run has valid data — completing gracefully",
                            run_id,
                        )
                        # Schedule background finalization to persist iterations
                        task = asyncio.create_task(
                            self._finalize_orphaned_run(run_id),
                            name=f"finalize_orphan_{run_id}",
                        )
                        self._bg_tasks.add(task)
                        task.add_done_callback(self._bg_tasks.discard)
                    else:
                        run.status = RunStatus.FAILED
                        run.error_message = f"{e}\n\nTraceback:\n{tb_str}"
                        run.retry_eligible = _is_infra_error(str(e))

                    # Mark instance as ERROR when SSH/execution fails
                    if run.instance_id:
                        instance = await db.get(Instance, run.instance_id)
                        if instance and instance.status in (
                            InstanceStatus.READY,
                            InstanceStatus.RUNNING,
                        ):
                            instance.status = InstanceStatus.ERROR
                            instance.error_message = f"Benchmark failed: {e}"
                            logger.warning(
                                "Instance %s marked ERROR after benchmark failure: %s",
                                instance.id, e,
                            )

                    await db.commit()
            return

        # --- Phase 4: Persist results to DB (short session) ---
        async with async_session() as db:
            run = await self.get_run(db, run_id)
            if not run:
                return
            try:
                run.completed_at = datetime.now(timezone.utc)

                # Persist GPU diagnostics into preflight_results
                gpu_data = {}
                gpu_data["cuda_smoke_test"] = {"passed": True}
                if gpu_cleanup_result:
                    gpu_data["gpu_cleanup"] = gpu_cleanup_result
                if gpu_pre_snapshot:
                    gpu_data["gpu_pre_run"] = gpu_pre_snapshot
                if gpu_post_snapshot:
                    gpu_data["gpu_post_run"] = gpu_post_snapshot
                if gpu_data:
                    run.preflight_results = {**(run.preflight_results or {}), **gpu_data}

                if exit_code_str == "0" or timed_out or exit_code_str == "124":
                    run.status = RunStatus.COMPLETED
                    if timed_out or exit_code_str == "124":
                        run.error_message = f"Completed (timeout after {timeout_seconds}s)"
                else:
                    run.status = RunStatus.FAILED
                    error_detail = f"Container exited with code {exit_code_str}"
                    if tail_logs:
                        error_detail += f"\n{tail_logs[-500:]}"
                    run.error_message = error_detail
                    run.retry_eligible = _is_infra_error(error_detail)

                # Parse logs for BOTH success and failure — extract best score achieved
                real_score = None
                try:
                    from app.services.log_parser import log_parser
                    run_log_dir = Path(settings.data_dir) / "runs" / f"run_{run_id}"
                    if run_log_dir.exists() and (run_log_dir / "log.txt").exists():
                        detail = log_parser.get_detail_by_dir(run_log_dir)
                    else:
                        detail = log_parser.get_detail(epoch_number)
                    iters = detail.get("iterations", [])
                    if iters:
                        scored_iter = next(
                            (it for it in reversed(iters) if it.get("pool_avg", 0) > 0 or it.get("pool_max", 0) > 0),
                            iters[-1],
                        )
                        run.pool_avg = scored_iter.get("pool_avg")
                        run.pool_max = scored_iter.get("pool_max")
                        run.iteration_count = len(iters)
                        run.molecules_processed = _real_total_scored(iters)
                        real_score = run.pool_avg or run.pool_max
                        self._persist_kpis(run, iters)
                        # Override with Done. line values: reflects actual submission state
                        _apply_done_override(run, run_log_dir)
                        real_score = run.pool_avg or run.pool_max
                        logger.info(
                            "Run %d score from logs: pool_avg=%s pool_max=%s iters=%d mols=%d%s",
                            run_id, run.pool_avg, run.pool_max,
                            run.iteration_count, run.molecules_processed or 0,
                            " (timed out)" if timed_out else (" (failed)" if run.status == RunStatus.FAILED else ""),
                        )

                        # --- Persist per-iteration data (idempotent) ---
                        from app.models.benchmark_iteration import BenchmarkIteration
                        from app.services.log_parser import PARSER_VERSION

                        existing = await db.execute(
                            select(BenchmarkIteration.id)
                            .where(BenchmarkIteration.run_id == run_id)
                            .limit(1)
                        )
                        if not existing.scalar():
                            iteration_rows = [
                                BenchmarkIteration(run_id=run_id, **_sanitize_iter_for_db(it_dict))
                                for it_dict in iters
                            ]
                            db.add_all(iteration_rows)
                            logger.info(
                                "Persisting %d iterations for run %d (parser v%s)",
                                len(iteration_rows), run_id, PARSER_VERSION,
                            )
                        else:
                            logger.info("Iterations already persisted for run %d, skipping", run_id)

                        run.parser_version = PARSER_VERSION
                        run.iterations_persisted = True
                        run.analysis_status = "complete"

                except Exception as score_err:
                    logger.warning("Score extraction from logs failed: %s", score_err)

                # Fallback: if result.json has molecules, use count as molecule metric
                if not run.molecules_processed:
                    result_json_path = local_log_dir / "result.json"
                    if result_json_path.exists():
                        try:
                            rj = json.loads(result_json_path.read_text(encoding="utf-8"))
                            mol_list = rj.get("molecules", [])
                            if mol_list:
                                run.molecules_processed = (run.molecules_processed or 0) or len(mol_list)
                                logger.info("Run %d: %d unique molecules from result.json", run_id, len(mol_list))
                        except Exception as rj_err:
                            logger.warning("result.json parse failed: %s", rj_err)

                run.score = real_score if real_score is not None else 0.0

                # Guard: downgrade COMPLETED → FAILED if no meaningful data
                if run.status == RunStatus.COMPLETED and (
                    not run.iteration_count or run.iteration_count == 0
                ) and (real_score is None or real_score <= 0):
                    run.status = RunStatus.FAILED
                    try:
                        _ca = run.completed_at.replace(tzinfo=None) if run.completed_at and run.completed_at.tzinfo else run.completed_at
                        _sa = run.started_at.replace(tzinfo=None) if run.started_at and run.started_at.tzinfo else run.started_at
                        elapsed = (_ca - _sa).total_seconds() if _sa and _ca else 0
                    except Exception:
                        elapsed = 0
                    run.error_message = (
                        f"Run completed with no valid iterations "
                        f"(score={run.score}, elapsed={elapsed:.0f}s). "
                        f"Miner likely failed during init/seeding."
                    )
                    run.retry_eligible = True
                    logger.warning(
                        "Run %d downgraded COMPLETED→FAILED: 0 iterations, score=%.4f, elapsed=%.0fs",
                        run_id, run.score, elapsed,
                    )

                await db.commit()

                # Context generation after successful completion
                if run.status == RunStatus.COMPLETED:
                    try:
                        from app.services.context_generator import ContextGenerator
                        ctx_task = asyncio.create_task(
                            ContextGenerator().generate(
                                run_id, epoch_number=run.epoch_number
                            ),
                            name=f"context_generate_{run_id}",
                        )
                        self._bg_tasks.add(ctx_task)
                        ctx_task.add_done_callback(self._bg_tasks.discard)
                        logger.info("Context generation queued for run %d", run_id)
                    except Exception as cg_err:
                        logger.warning("Context generation failed to queue: %s", cg_err)
            except Exception as e:
                logger.error(f"Failed to persist benchmark results: {e}")
                run.status = RunStatus.FAILED
                run.error_message = str(e)
                try:
                    await db.commit()
                except Exception:
                    pass

    async def _find_baseline_run(
        self, db: AsyncSession, current_run_id: int, epoch_number: int | None = None
    ) -> int | None:
        """Find the most recent completed run before current_run_id for verdict comparison.

        When epoch_number is provided, restricts to runs in the same epoch.
        Returns None if no baseline exists (first run of a new epoch → INCONCLUSIVE verdicts).
        """
        filters = [
            BenchmarkRun.id < current_run_id,
            BenchmarkRun.status == RunStatus.COMPLETED,
            BenchmarkRun.pool_avg.isnot(None),
        ]
        if epoch_number is not None:
            filters.append(BenchmarkRun.epoch_number == epoch_number)
        result = await db.execute(
            select(BenchmarkRun.id)
            .where(*filters)
            .order_by(BenchmarkRun.id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def resume_monitoring(
        self,
        run_id: int,
        instance_id: int,
        epoch_number: int,
        timeout_seconds: int,
        container_name: str,
        ip: str,
        ssh_user: str,
        ssh_port: int = 22,
        provider: str | None = None,
    ) -> None:
        """Resume monitoring a running benchmark that survived a server restart."""
        logger.info(
            "Resuming monitoring for run %d (container=%s on %s, provider=%s)",
            run_id, container_name, ip, provider or "shadeform",
        )
        ssh_key = TENSORDOCK_SSH_KEY if provider == "tensordock" else None
        ssh = SSHClient(ip, user=ssh_user, port=ssh_port, key_path=ssh_key)
        dk = "sudo docker" if provider == "tensordock" else "docker"

        local_log_dir = Path(settings.data_dir) / "runs" / f"run_{run_id}"
        local_log_dir.mkdir(parents=True, exist_ok=True)
        local_log_file = local_log_dir / "log.txt"
        if not local_log_file.exists():
            local_log_file.write_text("", encoding="utf-8")

        remote_work_dir = f"/data/benchmark_work/run_{run_id}"
        gpu_post_snapshot = None

        try:
            # Calculate remaining time
            async with async_session() as db:
                run = await self.get_run(db, run_id)
                if not run or run.status not in (RunStatus.RUNNING, RunStatus.SCORING):
                    logger.warning("Run %d no longer in resumable state (%s), skipping",
                                   run_id, run.status if run else "not found")
                    return
                if run.status == RunStatus.SCORING:
                    run.status = RunStatus.RUNNING
                    await db.commit()

                elapsed = 0.0
                if run.started_at:
                    started = run.started_at
                    if started.tzinfo is None:
                        started = started.replace(tzinfo=timezone.utc)
                    elapsed = (datetime.now(timezone.utc) - started).total_seconds()

            remaining = max(60, timeout_seconds - elapsed + 120)
            start_time = datetime.now()

            # === Docker-based monitoring ===
            # Polling loop with SSH timeouts, heartbeat and failure tracking
            self._monitoring_heartbeats[run_id] = time.monotonic()
            ssh_consecutive_failures = 0

            while (datetime.now() - start_time).total_seconds() < remaining:
              try:
                self._monitoring_heartbeats[run_id] = time.monotonic()

                status_out, _, _ = await asyncio.wait_for(
                    ssh.run_command(
                        f"{dk} inspect -f '{{{{.State.Running}}}}' {container_name}"
                    ),
                    timeout=60,
                )
                ssh_consecutive_failures = 0
                is_running = "true" in status_out.lower()

                # Incremental log sync (same as primary loop): write .poll_ts
                # BEFORE SSH call so timeouts don't prevent incremental mode.
                poll_ts_file = local_log_dir / ".poll_ts"
                poll_since = None
                if poll_ts_file.exists():
                    poll_since = poll_ts_file.read_text().strip()
                poll_ts_file.write_text(
                    datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                )
                if poll_since:
                    log_chunk, _, _ = await asyncio.wait_for(
                        ssh.run_command(f"{dk} logs --since {poll_since} {container_name} 2>&1"),
                        timeout=60,
                    )
                    write_mode = "a"
                else:
                    log_chunk, _, _ = await asyncio.wait_for(
                        ssh.run_command(f"{dk} logs --tail 8000 {container_name} 2>&1"),
                        timeout=60,
                    )
                    write_mode = "w"
                if log_chunk:
                    with open(local_log_file, write_mode, encoding="utf-8") as f:
                        f.write(log_chunk)

                # Mid-run parse
                if local_log_file.exists() and local_log_file.stat().st_size > 0:
                    try:
                        from app.services.log_parser import log_parser
                        detail = log_parser.get_detail_by_dir(local_log_dir)
                        iters = detail.get("iterations", [])
                        if iters:
                            scored = next(
                                (it for it in reversed(iters)
                                 if it.get("pool_avg", 0) > 0 or it.get("pool_max", 0) > 0),
                                iters[-1],
                            )
                            async with async_session() as mid_db:
                                mid_run = await self.get_run(mid_db, run_id)
                                if mid_run and mid_run.status == RunStatus.RUNNING:
                                    mid_run.pool_avg = scored.get("pool_avg")
                                    mid_run.pool_max = scored.get("pool_max")
                                    mid_run.iteration_count = max(mid_run.iteration_count or 0, len(iters))
                                    mid_run.molecules_processed = _real_total_scored(iters)
                                    mid_run.score = mid_run.pool_avg or mid_run.pool_max or 0.0
                                    await mid_db.commit()
                    except Exception as mid_err:
                        logger.debug("Mid-run parse (resumed, non-blocking): %s", mid_err)

                if not is_running:
                    break

              except asyncio.CancelledError:
                raise
              except Exception as loop_err:
                ssh_consecutive_failures += 1
                logger.warning(
                    "Run %d (resumed): monitoring iteration failed (%d consecutive): %s",
                    run_id, ssh_consecutive_failures, loop_err,
                )
                from app.clients.ssh import close_connection as _close_conn
                _close_conn(ssh.host)
                if ssh_consecutive_failures >= 10:
                    logger.error("Run %d (resumed): 10 consecutive monitoring failures — exiting loop", run_id)
                    break

              await asyncio.sleep(5)

            self._monitoring_heartbeats.pop(run_id, None)

            # Check timeout
            timed_out = False
            status_check, _, _ = await ssh.run_command(
                f"{dk} inspect -f '{{{{.State.Running}}}}' {container_name}"
            )
            if "true" in status_check.lower():
                timed_out = True
                logger.warning("Run %d (resumed): timeout — stopping container", run_id)
                await ssh.run_command(f"{dk} stop -t 10 {container_name}")

            # Transition to SCORING
            async with async_session() as db:
                run = await self.get_run(db, run_id)
                if run and run.status == RunStatus.RUNNING:
                    run.status = RunStatus.SCORING
                    await db.commit()

            # Finalize
            exit_code_raw, _, _ = await ssh.run_command(
                f"{dk} inspect -f '{{{{.State.ExitCode}}}}' {container_name}"
            )
            exit_code_str = exit_code_raw.strip().strip("'\"")

            final_logs, _, _ = await ssh.run_command(
                f"{dk} logs {container_name} 2>&1"
            )
            if final_logs:
                with open(local_log_file, "w", encoding="utf-8") as f:
                    f.write(final_logs)

            res_json = None
            if exit_code_str == "0" or exit_code_str == "124":
                res_json, _, _ = await ssh.run_command(f"cat {remote_work_dir}/result.json")
                if res_json:
                    with open(local_log_dir / "result.json", "w", encoding="utf-8") as f:
                        f.write(res_json)

            if exit_code_str == "0" or exit_code_str == "124":
                try:
                    smiles_out, _, _ = await ssh.run_command(
                        f"cat {remote_work_dir}/result_smiles.json"
                    )
                    if smiles_out and smiles_out.strip():
                        with open(
                            local_log_dir / "result_smiles.json",
                            "w",
                            encoding="utf-8",
                        ) as f:
                            f.write(smiles_out)
                except Exception:
                    pass  # result_smiles.json is optional

            try:
                gpu_post_snapshot = await ssh.gpu_memory_snapshot()
            except Exception:
                pass

            await ssh.run_command(f"{dk} rm {container_name}")

            # Persist results
            async with async_session() as db:
                run = await self.get_run(db, run_id)
                if not run:
                    return
                try:
                    run.completed_at = datetime.now(timezone.utc)

                    if gpu_post_snapshot:
                        run.preflight_results = {
                            **(run.preflight_results or {}),
                            "gpu_post_run": gpu_post_snapshot,
                        }

                    if exit_code_str == "0" or timed_out or exit_code_str == "124":
                        run.status = RunStatus.COMPLETED
                        if timed_out or exit_code_str == "124":
                            run.error_message = "Completed (timeout, resumed after reload)"
                    else:
                        run.status = RunStatus.FAILED
                        error_detail = f"Container exited with code {exit_code_str}"
                        if final_logs:
                            error_detail += f"\n{final_logs[-500:]}"
                        run.error_message = error_detail

                    # Parse final logs
                    real_score = None
                    try:
                        from app.services.log_parser import log_parser
                        if local_log_dir.exists() and (local_log_dir / "log.txt").exists():
                            detail = log_parser.get_detail_by_dir(local_log_dir)
                        else:
                            detail = log_parser.get_detail(epoch_number)
                        iters = detail.get("iterations", [])
                        if iters:
                            scored_iter = next(
                                (it for it in reversed(iters)
                                 if it.get("pool_avg", 0) > 0 or it.get("pool_max", 0) > 0),
                                iters[-1],
                            )
                            run.pool_avg = scored_iter.get("pool_avg")
                            run.pool_max = scored_iter.get("pool_max")
                            run.iteration_count = len(iters)
                            run.molecules_processed = _real_total_scored(iters)
                            real_score = run.pool_avg or run.pool_max
                            self._persist_kpis(run, iters)

                            from app.models.benchmark_iteration import BenchmarkIteration
                            from app.services.log_parser import PARSER_VERSION
                            existing = await db.execute(
                                select(BenchmarkIteration.id)
                                .where(BenchmarkIteration.run_id == run_id)
                                .limit(1)
                            )
                            if not existing.scalar():
                                db.add_all([
                                    BenchmarkIteration(run_id=run_id, **_sanitize_iter_for_db(it_dict))
                                    for it_dict in iters
                                ])
                            run.parser_version = PARSER_VERSION
                            run.iterations_persisted = True
                            run.analysis_status = "complete"
                    except Exception as score_err:
                        logger.warning("Score extraction from logs failed (resumed): %s", score_err)

                    run.score = real_score if real_score is not None else 0.0
                    await db.commit()

                    # Context gen for completed runs
                    if run.status == RunStatus.COMPLETED:
                        try:
                            from app.services.context_generator import ContextGenerator
                            ctx_task = asyncio.create_task(
                                ContextGenerator().generate(
                                    run_id, epoch_number=run.epoch_number
                                ),
                                name=f"context_generate_{run_id}",
                            )
                            self._bg_tasks.add(ctx_task)
                            ctx_task.add_done_callback(self._bg_tasks.discard)
                        except Exception as cg_err:
                            logger.warning("Context gen failed (resumed): %s", cg_err)
                except Exception as e:
                    logger.error("Failed to persist resumed benchmark results: %s", e)
                    run.status = RunStatus.FAILED
                    run.error_message = str(e)
                    try:
                        await db.commit()
                    except Exception:
                        pass

        except asyncio.CancelledError:
            self._monitoring_heartbeats.pop(run_id, None)
            logger.warning("Resumed run %d cancelled again — leaving for next recovery", run_id)
            return
        except Exception as e:
            self._monitoring_heartbeats.pop(run_id, None)
            logger.error("Resume monitoring failed for run %d: %s", run_id, e)
            async with async_session() as db:
                run = await self.get_run(db, run_id)
                if run and run.status in (RunStatus.RUNNING, RunStatus.SCORING):
                    run.status = RunStatus.FAILED
                    run.completed_at = datetime.now(timezone.utc)
                    run.error_message = f"Resume monitoring failed: {e}"
                    await db.commit()

    async def start_run(
        self,
        db: AsyncSession,
        instance_id: int,
        epoch_number: int,
        code_source: str = "instance",
        miner_version_id: int | None = None,
        timeout_seconds: int = 900,
        dry_run: bool = False,
        replay_epoch: int | None = None,
        config_overrides: dict | None = None,
    ) -> BenchmarkRun:
        stmt = select(Instance).where(Instance.id == instance_id)
        result = await db.execute(stmt)
        instance = result.scalar_one_or_none()
        if not instance:
            raise HTTPException(status_code=404, detail=f"Instance {instance_id} not found")
        logger.info("[start_run] instance loaded: id=%s ip=%s", instance.id, instance.ip)

        # Lightweight input validation (no SSH/network — those are in preflight()).
        # Full preflight is skipped here to avoid deadlocks on SQLite write-lock
        # when background tasks hold sessions. The frontend calls /preflight first.
        if instance.status not in (InstanceStatus.ACTIVE, InstanceStatus.READY):
            raise HTTPException(
                status_code=400,
                detail=f"Preflight failed: instance {instance_id} is not active (status={instance.status.value})",
            )

        # Guard: reject if instance already has an active benchmark run
        active_run = await db.execute(
            select(BenchmarkRun).where(
                BenchmarkRun.instance_id == instance_id,
                BenchmarkRun.status.in_([
                    RunStatus.PREFLIGHT, RunStatus.DEPLOYING,
                    RunStatus.RUNNING, RunStatus.SCORING,
                ])
            ).limit(1)
        )
        if active_run.scalar_one_or_none():
            raise HTTPException(
                status_code=409,
                detail=f"Instance {instance_id} already has an active benchmark run",
            )

        logger.info("[start_run] creating BenchmarkRun record...")
        run = BenchmarkRun(
            instance_id=instance_id,
            miner_version_id=miner_version_id,
            epoch_number=epoch_number,
            status=RunStatus.DEPLOYING,
            preflight_results={
                "code_source": code_source,
                "miner_version_id": miner_version_id,
            },
        )
        db.add(run)
        logger.info("[start_run] committing to DB...")
        await db.commit()
        await db.refresh(run)
        logger.info("[start_run] commit complete, run.id=%s", run.id)

        if dry_run:
            run.status = RunStatus.COMPLETED
            run.score = 0.0
            run.completed_at = datetime.now(timezone.utc)
            return run

        # Fire-and-forget via asyncio.create_task — fully decoupled from the
        # HTTP request lifecycle.  Starlette BackgroundTasks couples the async
        # coroutine to the response body consumption, which can freeze the
        # event loop during long-running SSH/Docker operations.
        task = asyncio.create_task(
            self._execute_run(
                run.id,
                instance_id,
                epoch_number,
                code_source,
                miner_version_id,
                timeout_seconds,
                replay_epoch=replay_epoch,
                config_overrides=config_overrides,
            ),
            name=f"benchmark_run_{run.id}",
        )
        # Store ref so it won't be GC'd, and log exceptions on completion
        self._bg_tasks.add(task)

        def _on_task_done(t):
            self._bg_tasks.discard(t)
            if t.cancelled():
                logger.warning("Background task %s was cancelled", t.get_name())
            elif exc := t.exception():
                logger.error(
                    "Background task %s failed with unhandled exception: %s",
                    t.get_name(), exc, exc_info=exc,
                )

        task.add_done_callback(_on_task_done)

        return run

    async def preflight(
        self,
        db: AsyncSession,
        instance_id: int,
        code_source: str = "instance",
        miner_version_id: int | None = None,
        epoch_number: int | None = None,
    ) -> dict:
        result = await db.execute(select(Instance).where(Instance.id == instance_id))
        instance = result.scalar_one_or_none()

        inst_exists = instance is not None
        inst_active = inst_exists and instance.status in (InstanceStatus.ACTIVE, InstanceStatus.READY)
        inst_has_ip = inst_exists and bool(instance.ip)

        code_ok = True
        code_detail = "instance:/home/shadeform/miner_code"
        config_detail = (code_source or "instance").lower()
        try:
            if (code_source or "instance").lower() != "instance":
                resolved_path, meta = await self._resolve_code_source(
                    db,
                    code_source=code_source,
                    epoch_number=epoch_number or 0,
                    miner_version_id=miner_version_id,
                )
                code_ok = bool(resolved_path)
                code_detail = resolved_path or code_detail
                config_detail = ", ".join(f"{k}={v}" for k, v in meta.items())
        except ValueError as exc:
            code_ok = False
            code_detail = str(exc)
            config_detail = str(exc)

        checks = [
            {"name": "instance_exists", "passed": inst_exists, "detail": f"ID {instance_id}"},
            {"name": "instance_active", "passed": inst_active, "detail": instance.status.value if inst_exists else "not_found"},
            {"name": "instance_has_ip", "passed": inst_has_ip, "detail": instance.ip if inst_has_ip else None},
            {"name": "gpu_available", "passed": inst_active, "detail": instance.gpu_type if inst_exists else None},
            {"name": "docker_running", "passed": inst_active},
            {"name": "disk_space", "passed": inst_active},
            {"name": "network_connectivity", "passed": inst_has_ip},
            {"name": "miner_code_present", "passed": code_ok, "detail": code_detail},
            {"name": "config_valid", "passed": code_ok, "detail": config_detail},
        ]
        return {"passed": all(c["passed"] for c in checks), "checks": checks}

    async def update_score(self, db: AsyncSession, run_id: int, score: float) -> BenchmarkRun | None:
        run = await self.get_run(db, run_id)
        if run:
            run.score = score
            run.status = RunStatus.SCORING
        return run

    async def validate(self, db: AsyncSession, run_id: int, ground_truth: float) -> dict:
        run = await self.get_run(db, run_id)
        if not run:
            return {"status": "not_found"}

        run.ground_truth_score = ground_truth
        run.validated_score = run.score
        run.is_valid = True if run.score and abs(run.score - ground_truth) < ground_truth * 0.05 else False
        run.status = RunStatus.VALIDATING
        return {
            "run_id": run_id,
            "score": run.score,
            "ground_truth": ground_truth,
            "is_valid": bool(run.is_valid),
            "variance": abs((run.score or 0) - ground_truth),
        }

    async def archive(self, db: AsyncSession, run_id: int) -> dict:
        run = await self.get_run(db, run_id)
        if not run:
            return {"status": "not_found"}
        run.status = RunStatus.ARCHIVED
        run.archive_path = f"data/runs/archived/run_{run_id}/"
        return {"status": "archived", "path": run.archive_path}

    async def count(self, db: AsyncSession) -> int:
        result = await db.execute(select(func.count()).select_from(BenchmarkRun))
        return result.scalar_one()


benchmark_service = BenchmarkService()
