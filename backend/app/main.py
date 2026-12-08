"""MetaNova System — FastAPI Entry Point."""

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.database import async_session, init_db
from app.middleware.trace import TraceMiddleware
from app.version import __version__

logging.basicConfig(
    level=logging.DEBUG if settings.debug else logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

# Silence noisy third-party loggers
for _noisy in ("paramiko", "paramiko.transport", "aiosqlite", "sqlalchemy.engine", "httpcore", "httpx"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

logger = logging.getLogger(__name__)


async def _periodic_instance_sync():
    """Background task: sync instances with Shadeform.

    Adaptive interval: 1 min when PROVISIONING instances exist, 5 min otherwise.
    When sync detects auto_setup instances transitioning to ACTIVE, fires setup pipeline.
    """
    from app.models.instance import Instance, InstanceStatus
    from app.services.instance_service import instance_service

    base_interval = settings.instance_sync_interval_minutes
    fast_interval = 1  # minutes — used when instances are provisioning

    if base_interval <= 0:
        logger.info("Periodic instance sync disabled (interval=0)")
        return

    logger.info("Periodic instance sync started (base=%d min, fast=%d min)", base_interval, fast_interval)
    while True:
        # Determine interval: fast if any instances are provisioning
        try:
            async with async_session() as db:
                from sqlalchemy import func, select
                count = await db.execute(
                    select(func.count()).select_from(Instance).where(
                        Instance.status == InstanceStatus.PROVISIONING
                    )
                )
                provisioning_count = count.scalar_one()
                interval = fast_interval if provisioning_count > 0 else base_interval
        except Exception:
            interval = base_interval

        await asyncio.sleep(interval * 60)

        try:
            async with async_session() as db:
                result = await instance_service.sync_with_provider(db)
                logger.info("Periodic sync (interval=%dmin): %s", interval, result)

                # Fire auto-setup pipelines for newly-active instances
                for instance_id in result.get("auto_setup_triggered", []):
                    _fire_auto_setup(instance_id)
        except asyncio.CancelledError:
            break
        except Exception:
            logger.exception("Periodic instance sync failed")


async def _periodic_reconcile_runs():
    """Background task: reconcile stale benchmark runs every 60s.

    Catches runs stuck in transient states (RUNNING, SCORING, etc.) when
    the polling loop dies (e.g. uvicorn hot-reload) and no HTTP request
    triggers the passive reconcile in list_runs().
    """
    from app.services.benchmark_service import benchmark_service

    logger.info("Periodic run reconcile started (interval=60s)")
    while True:
        await asyncio.sleep(60)
        try:
            async with async_session() as db:
                await benchmark_service._reconcile_stale_runs(db)
                await db.commit()
        except asyncio.CancelledError:
            break
        except Exception:
            logger.exception("Periodic run reconcile failed")


_active_td_provisions: dict[int, asyncio.Task] = {}


def _fire_tensordock_provision(instance_id: int, auto_setup: bool = False) -> bool:
    """Background-provision a TensorDock instance (API calls + optional auto-setup).

    Returns True if task was created, False if skipped (already running).
    """
    existing = _active_td_provisions.get(instance_id)
    if existing is not None and not existing.done():
        logger.info("TensorDock provision already running for instance %d, skipping", instance_id)
        return False

    task = asyncio.create_task(
        _run_tensordock_provision(instance_id, auto_setup=auto_setup),
        name=f"td-provision-{instance_id}",
    )

    _active_td_provisions[instance_id] = task

    def _on_done(t):
        _active_td_provisions.pop(instance_id, None)

    task.add_done_callback(_on_done)
    return True


MAX_PROVISION_ATTEMPTS = 2


async def _run_tensordock_provision(instance_id: int, auto_setup: bool = False):
    """Background task: provision TensorDock instance with auto-retry on SSH failure.

    Attempts up to MAX_PROVISION_ATTEMPTS locations. On SSH failure, deletes the bad
    TensorDock instance, blacklists the location, and retries on a different one.
    The same DB placeholder is reused across retries.
    """
    # File-based debug logging for provision tasks
    # Use a single shared handler to avoid handler leak (each call was adding a new FileHandler)
    _plog = logging.getLogger(f"td_provision.{instance_id}")
    if not _plog.handlers:
        _fh = logging.FileHandler(Path(__file__).resolve().parent.parent / "logs" / "provision_debug.log")
        _fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
        _plog.addHandler(_fh)
        _plog.setLevel(logging.DEBUG)
    _plog.info("=== START provision task for instance %d (auto_setup=%s) ===", instance_id, auto_setup)

    from app.clients.tensordock import (
        SSH_KEY_PATH as TD_SSH_KEY,
    )
    from app.clients.tensordock import (
        SSH_USER as TD_SSH_USER,
    )
    from app.clients.tensordock import (
        blacklist_location,
        get_blacklisted_locations,
        tensordock_client,
    )
    from app.models.instance import InstanceStatus
    from app.services.instance_service import instance_service

    _plog.info("Imports successful, starting provision loop")
    ssh_ok = False

    for attempt in range(1, MAX_PROVISION_ATTEMPTS + 1):
        _plog.info("Attempt %d/%d for instance %d", attempt, MAX_PROVISION_ATTEMPTS, instance_id)
        logger.info(
            "TensorDock provision attempt %d/%d for instance %d",
            attempt, MAX_PROVISION_ATTEMPTS, instance_id,
        )

        # ── 1. Provision on TensorDock ──
        location_id = None
        try:
            _plog.info("Opening DB session...")
            async with async_session() as db:
                _plog.info("Calling complete_tensordock_provision...")
                instance, location_id = await instance_service.complete_tensordock_provision(
                    db, instance_id, exclude_locations=get_blacklisted_locations(),
                )
                ip = instance.ip
                ssh_port = instance.ssh_port
                shade_id = instance.shade_id
                _plog.info("Provision OK: ip=%s port=%s shade_id=%s loc=%s", ip, ssh_port, shade_id, location_id)
        except Exception as exc:
            _plog.exception("Provision attempt %d FAILED: %s", attempt, exc)
            logger.exception("TensorDock provision attempt %d failed for instance %d", attempt, instance_id)

            # Detect account-level errors that won't resolve by retrying a different location
            _exc_str = str(exc).lower()
            _NON_RETRYABLE = ("balance", "account", "unauthorized", "forbidden", "api key", "authentication")
            if any(kw in _exc_str for kw in _NON_RETRYABLE):
                _plog.error("Non-retryable account error detected, aborting retry loop: %s", exc)
                logger.error("TensorDock provision aborted (account error) for instance %d: %s", instance_id, exc)
                # Mark as ERROR immediately
                async with async_session() as err_db:
                    inst = await instance_service.get_instance(err_db, instance_id)
                    if inst:
                        inst.status = InstanceStatus.ERROR
                        inst.error_message = f"TensorDock account error: {str(exc)[:300]}"
                        await err_db.commit()
                break

            # Extract failed location from auto_setup_progress (set by complete_tensordock_provision)
            failed_loc = None
            try:
                async with async_session() as peek_db:
                    inst = await instance_service.get_instance(peek_db, instance_id)
                    if inst and inst.auto_setup_progress:
                        progress = json.loads(inst.auto_setup_progress) if isinstance(inst.auto_setup_progress, str) else inst.auto_setup_progress
                        failed_loc = progress.get("failed_location")
            except Exception:
                pass
            # Don't blacklist locations for transient API issues (timeouts) —
            # only blacklist when the location itself is the problem (SSH failures, empty ID)
            _is_transient = "transient api issue" in _exc_str or "timed out" in _exc_str
            if failed_loc and not _is_transient:
                blacklist_location(failed_loc)
                _plog.info("Blacklisted location %s, will retry on different location", failed_loc)
            elif _is_transient:
                _plog.info("Transient API error, NOT blacklisting location %s", failed_loc)
                # Clean up potential orphan VMs created during ReadTimeout.
                # create_instance may have succeeded server-side despite the timeout.
                try:
                    _plog.info("Searching for orphan VMs from timed-out attempt...")
                    async with async_session() as orphan_db:
                        inst = await instance_service.get_instance(orphan_db, instance_id)
                        _inst_name = inst.name if inst else ""
                    if _inst_name:
                        _all_td = await tensordock_client.list_instances()
                        for _td in _all_td:
                            if _td.get("name") == _inst_name and _td.get("status", "").lower() in ("running", "provisioning", "starting"):
                                _orphan_id = _td.get("id")
                                if _orphan_id:
                                    _plog.warning("Deleting orphan VM %s (name=%s) from timed-out attempt", _orphan_id, _inst_name)
                                    try:
                                        await tensordock_client.delete_instance(_orphan_id)
                                        _plog.info("Orphan VM %s deleted successfully", _orphan_id)
                                    except Exception as _del_err:
                                        _plog.error("BILLING RISK: Failed to delete orphan VM %s: %s", _orphan_id, _del_err)
                except Exception as _orphan_err:
                    _plog.warning("Orphan cleanup failed: %s", _orphan_err)
            if attempt >= MAX_PROVISION_ATTEMPTS:
                break  # All attempts exhausted
            # Reset placeholder for next attempt
            async with async_session() as retry_db:
                inst = await instance_service.get_instance(retry_db, instance_id)
                if inst:
                    inst.shade_id = None
                    inst.ip = None
                    inst.ssh_port = 22
                    inst.hourly_cost = None
                    inst.status = InstanceStatus.PROVISIONING
                    inst.error_message = None
                    inst.auto_setup_progress = None
                    await retry_db.commit()
            _plog.info("Reset placeholder, retrying on attempt %d", attempt + 1)
            continue

        # ── 2. SSH probe (300s) — TensorDock VMs can take 3-5 min to boot ──
        try:
            ssh_ok = await instance_service.ssh_probe(ip, ssh_port, TD_SSH_USER, max_wait=300, key_path=TD_SSH_KEY)
        except asyncio.CancelledError:
            logger.warning("Provision task cancelled during SSH probe for instance %d, cleaning up", instance_id)
            if shade_id:
                try:
                    await tensordock_client.delete_instance(shade_id)
                except Exception:
                    logger.critical("BILLING RISK: cancelled but failed to delete TensorDock %s", shade_id)
            raise

        if ssh_ok:
            # ── 3. Success → set ACTIVE ──
            async with async_session() as db:
                inst = await instance_service.get_instance(db, instance_id)
                if inst:
                    inst.status = InstanceStatus.ACTIVE
                    inst.activated_at = datetime.now(timezone.utc)
                    await db.commit()
            logger.info(
                "TensorDock provision succeeded for instance %d on attempt %d (ip=%s)",
                instance_id, attempt, ip,
            )
            break

        # ── 4. SSH failed → cleanup and retry ──
        logger.warning(
            "SSH unreachable for instance %d attempt %d (ip=%s, location=%s). Cleaning up.",
            instance_id, attempt, ip, location_id,
        )

        # Delete TensorDock instance to stop billing
        if shade_id:
            try:
                await tensordock_client.delete_instance(shade_id)
                logger.info("Deleted failed TensorDock instance %s", shade_id)
            except Exception as del_err:
                logger.critical(
                    "BILLING RISK: Failed to delete TensorDock instance %s: %s. "
                    "Manual cleanup required.",
                    shade_id, del_err,
                )

        # Blacklist this location
        if location_id:
            blacklist_location(location_id)

        # Reset placeholder for next attempt (or final ERROR)
        async with async_session() as db:
            inst = await instance_service.get_instance(db, instance_id)
            if not inst or inst.status == InstanceStatus.DELETED:
                logger.info("Instance %d was deleted during retry, stopping", instance_id)
                return

            if attempt < MAX_PROVISION_ATTEMPTS:
                inst.shade_id = None
                inst.ip = None
                inst.ssh_port = 22
                inst.hourly_cost = None
                inst.activated_at = None
                inst.status = InstanceStatus.PROVISIONING
                inst.auto_setup_progress = json.dumps({
                    "provision_attempt": attempt + 1,
                    "max_attempts": MAX_PROVISION_ATTEMPTS,
                    "last_failure": f"SSH unreachable at {ip}",
                    "current_status": "Trying alternative location...",
                })
            else:
                inst.status = InstanceStatus.ERROR
                inst.error_message = (
                    f"SSH unreachable after {MAX_PROVISION_ATTEMPTS} attempts "
                    f"across different locations"
                )
            await db.commit()

    # Final orphan sweep: delete any TensorDock VMs matching this instance name
    # that were created by timed-out attempts but never tracked in our DB
    if not ssh_ok:
        try:
            async with async_session() as orphan_db:
                inst = await instance_service.get_instance(orphan_db, instance_id)
                _inst_name = inst.name if inst else ""
            if _inst_name:
                _all_td = await tensordock_client.list_instances()
                for _td in _all_td:
                    if _td.get("name") == _inst_name and _td.get("status", "").lower() in ("running", "provisioning", "starting"):
                        _orphan_id = _td.get("id")
                        if _orphan_id:
                            _plog.warning("Final sweep: deleting orphan VM %s (name=%s)", _orphan_id, _inst_name)
                            try:
                                await tensordock_client.delete_instance(_orphan_id)
                                _plog.info("Orphan VM %s deleted in final sweep", _orphan_id)
                            except Exception as _del_err:
                                _plog.error("BILLING RISK: Failed to delete orphan VM %s: %s", _orphan_id, _del_err)
        except Exception as _sweep_err:
            _plog.warning("Final orphan sweep failed: %s", _sweep_err)

    # Auto-cleanup: if provision never got an IP (no billing), delete the placeholder
    # so the dashboard doesn't show useless ERROR entries
    if not ssh_ok:
        try:
            async with async_session() as cleanup_db:
                inst = await instance_service.get_instance(cleanup_db, instance_id)
                if inst and not inst.ip and inst.status == InstanceStatus.ERROR:
                    error_msg = inst.error_message or "unknown"
                    await cleanup_db.delete(inst)
                    await cleanup_db.commit()
                    logger.info(
                        "Auto-deleted TensorDock placeholder %d (never had IP, no billing): %s",
                        instance_id, error_msg,
                    )
                    _plog.info("Auto-deleted placeholder %d: %s", instance_id, error_msg)
        except Exception as del_err:
            _plog.warning("Auto-delete failed for instance %d: %s", instance_id, del_err)

    # Chain auto-setup if SSH succeeded
    if ssh_ok and auto_setup:
        logger.info("Chaining auto-setup for instance %d after TensorDock provision", instance_id)
        await _run_auto_setup(instance_id)


_active_auto_setups: dict[int, asyncio.Task] = {}


def _fire_auto_setup(instance_id: int) -> bool:
    """Create auto-setup task if not already running for this instance.

    Returns True if task was created, False if skipped (already running).
    """
    existing = _active_auto_setups.get(instance_id)
    if existing is not None and not existing.done():
        logger.info("Auto-setup already running for instance %d, skipping", instance_id)
        return False

    task = asyncio.create_task(
        _run_auto_setup(instance_id),
        name=f"auto-setup-{instance_id}",
    )

    _active_auto_setups[instance_id] = task

    def _on_done(t):
        _active_auto_setups.pop(instance_id, None)

    task.add_done_callback(_on_done)
    return True


async def _run_auto_setup(instance_id: int):
    """Background task wrapper for auto_setup_pipeline (needs its own DB session)."""
    from app.models.instance import InstanceStatus
    from app.services.instance_service import instance_service

    try:
        async with async_session() as db:
            result = await instance_service.auto_setup_pipeline(db, instance_id)
            logger.info("Auto-setup pipeline result for instance %d: %s", instance_id, result.get("status"))
    except Exception as e:
        logger.exception("Auto-setup pipeline crashed for instance %d", instance_id)
        # Mark instance as ERROR so it doesn't stay stuck in SETTING_UP
        try:
            async with async_session() as err_db:
                from sqlalchemy import select

                from app.models.instance import Instance
                result = await err_db.execute(select(Instance).where(Instance.id == instance_id))
                inst = result.scalar_one_or_none()
                if inst and inst.status in (InstanceStatus.SETTING_UP, InstanceStatus.ACTIVE):
                    inst.status = InstanceStatus.ERROR
                    inst.error_message = f"Auto-setup crashed: {str(e)[:300]}"
                    inst.auto_setup_progress = None
                    await err_db.commit()
                    logger.info("Marked instance %d as ERROR after pipeline crash", instance_id)
        except Exception:
            logger.exception("Failed to mark instance %d as ERROR after crash", instance_id)


_active_manual_setups: dict[int, asyncio.Task] = {}


def _fire_manual_setup(instance_id: int) -> bool:
    """Create manual setup task if not already running."""
    existing = _active_manual_setups.get(instance_id)
    if existing is not None and not existing.done():
        return False
    task = asyncio.create_task(
        _run_manual_setup(instance_id),
        name=f"manual-setup-{instance_id}",
    )
    _active_manual_setups[instance_id] = task
    task.add_done_callback(lambda t: _active_manual_setups.pop(instance_id, None))
    return True


async def _run_manual_setup(instance_id: int):
    """Background task wrapper for manual_setup_pipeline."""
    from app.models.instance import InstanceStatus
    from app.services.instance_service import instance_service

    try:
        async with async_session() as db:
            result = await instance_service.manual_setup_pipeline(db, instance_id)
            logger.info("Manual setup result for instance %d: %s", instance_id, result.get("status"))
    except Exception as e:
        logger.exception("Manual setup crashed for instance %d", instance_id)
        try:
            async with async_session() as err_db:
                from sqlalchemy import select

                from app.models.instance import Instance
                result = await err_db.execute(select(Instance).where(Instance.id == instance_id))
                inst = result.scalar_one_or_none()
                if inst and inst.status in (InstanceStatus.SETTING_UP, InstanceStatus.ACTIVE):
                    inst.status = InstanceStatus.ERROR
                    inst.error_message = f"Manual setup crashed: {str(e)[:300]}"
                    inst.auto_setup_progress = None
                    await err_db.commit()
        except Exception:
            logger.exception("Failed to mark instance %d as ERROR after manual setup crash", instance_id)


async def _recover_orphaned_runs():
    """Recover in-progress benchmark runs after server restart.

    For RUNNING runs with live Docker containers: resume monitoring
    instead of killing the container. This preserves miner work across
    hot-reloads.

    For other transient states (DEPLOYING, PREFLIGHT, SCORING without
    a live container): mark INTERRUPTED as before.
    """
    from sqlalchemy import text

    from app.clients.shadeform import SSH_USER as SHADEFORM_SSH_USER
    from app.clients.ssh import SSHClient
    from app.services.benchmark_service import benchmark_service

    # Phase 1: Collect RUNNING/SCORING runs that might have live containers/processes
    resumable_runs = []
    async with async_session() as db:
        result = await db.execute(
            text(
                "SELECT br.id, br.instance_id, br.timeout_seconds, br.epoch_number, "
                "       i.ip, i.shade_id, i.provider, i.ssh_port "
                "FROM benchmark_runs br "
                "LEFT JOIN instances i ON br.instance_id = i.id "
                "WHERE br.status IN ('RUNNING', 'running', 'SCORING', 'scoring')"
            )
        )
        for row in result.fetchall():
            run_id, instance_id, timeout_seconds, epoch_number, ip, shade_id, provider, ssh_port = row
            if ip:
                resumable_runs.append({
                    "run_id": run_id,
                    "instance_id": instance_id,
                    "timeout_seconds": timeout_seconds or 900,
                    "epoch_number": epoch_number or 0,
                    "ip": ip,
                    "shade_id": shade_id,
                    "provider": provider,
                    "ssh_port": ssh_port or 22,
                })

    # Phase 2: Check each run — resume if container/process alive, interrupt if dead
    resumed_count = 0
    interrupted_ids = []

    for run_info in resumable_runs:
        run_id = run_info["run_id"]
        ip = run_info["ip"]
        provider = run_info["provider"]
        ssh_port = run_info["ssh_port"]
        container_name = f"benchmark_{run_id}"

        if provider == "tensordock":
            ssh_user = "user"
        else:
            ssh_user = SHADEFORM_SSH_USER if run_info["shade_id"] else settings.ssh_user

        try:
            ssh = SSHClient(ip, user=ssh_user, port=ssh_port)
            status_out, _, exit_code = await ssh.run_command(
                f"docker inspect -f '{{{{.State.Running}}}}' {container_name}"
            )
            process_alive = exit_code == 0 and "true" in status_out.lower()
        except Exception as e:
            logger.warning("Could not check run %d on %s: %s", run_id, ip, e)
            process_alive = False

        if process_alive:
            logger.info(
                "Run %d: %s still alive on %s — resuming monitoring",
                run_id,
                f"container {container_name}",
                ip,
            )
            task = asyncio.create_task(
                benchmark_service.resume_monitoring(
                    run_id=run_id,
                    instance_id=run_info["instance_id"],
                    epoch_number=run_info["epoch_number"],
                    timeout_seconds=run_info["timeout_seconds"],
                    container_name=container_name,
                    ip=ip,
                    ssh_user=ssh_user,
                    ssh_port=ssh_port,
                    provider=provider,
                ),
                name=f"resume_run_{run_id}",
            )
            benchmark_service._bg_tasks.add(task)
            task.add_done_callback(benchmark_service._bg_tasks.discard)
            resumed_count += 1
        else:
            # Before marking INTERRUPTED, check if local log/DB has valid data
            # to auto-complete gracefully (miner may have finished before instance died).
            _auto_completed = False
            try:
                from app.services.log_parser import log_parser as _lp
                _log_dir = Path(settings.data_dir) / "runs" / f"run_{run_id}"
                _log_file = _log_dir / "log.txt"
                if _log_file.exists() and _log_file.stat().st_size > 0:
                    _detail = _lp.get_detail_by_dir(_log_dir)
                    _iters = _detail.get("iterations", [])
                    if _iters:
                        _scored = next(
                            (it for it in reversed(_iters)
                             if it.get("pool_avg", 0) > 0 or it.get("pool_max", 0) > 0),
                            _iters[-1],
                        )
                        _best_score = _scored.get("pool_avg") or _scored.get("pool_max") or 0.0
                        if len(_iters) > 0 and _best_score > 0:
                            _auto_completed = True
                            async with async_session() as _db:
                                _run = await _db.execute(
                                    text("SELECT id FROM benchmark_runs WHERE id = :rid AND status IN ('RUNNING', 'running')"),
                                    {"rid": run_id},
                                )
                                if _run.fetchone():
                                    await _db.execute(
                                        text(
                                            "UPDATE benchmark_runs SET status = 'COMPLETED', "
                                            "score = :score, iteration_count = :iters, "
                                            "pool_avg = :pool_avg, pool_max = :pool_max, "
                                            "completed_at = :now, "
                                            "error_message = :msg "
                                            "WHERE id = :rid"
                                        ),
                                        {
                                            "rid": run_id,
                                            "score": _best_score,
                                            "iters": len(_iters),
                                            "pool_avg": _scored.get("pool_avg"),
                                            "pool_max": _scored.get("pool_max"),
                                            "now": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f"),
                                            "msg": f"Auto-completed on recovery: container dead but log had "
                                                   f"{len(_iters)} iters (score={_best_score:.4f}).",
                                        },
                                    )
                                    await _db.commit()
                                    logger.warning(
                                        "Run %d: auto-completed on recovery (%d iters, score=%.4f)",
                                        run_id, len(_iters), _best_score,
                                    )
                                    # Schedule finalization to persist iterations
                                    task = asyncio.create_task(
                                        benchmark_service._finalize_orphaned_run(run_id),
                                        name=f"finalize_orphan_{run_id}",
                                    )
                                    benchmark_service._bg_tasks.add(task)
                                    task.add_done_callback(benchmark_service._bg_tasks.discard)
            except Exception as _parse_err:
                logger.debug("Run %d: recovery log parse failed: %s", run_id, _parse_err)

            # Always add to interrupted_ids to prevent Phase 3 from touching it again
            interrupted_ids.append(run_id)
            if not _auto_completed:
                logger.warning(
                    "Run %d: %s NOT found on %s — marking INTERRUPTED",
                    run_id,
                    f"container {container_name}",
                    ip,
                )

    # Phase 3: Mark non-resumable transient runs as INTERRUPTED
    async with async_session() as db:
        # DEPLOYING/PREFLIGHT runs can't be resumed (no container yet)
        result = await db.execute(
            text(
                "UPDATE benchmark_runs "
                "SET status = 'INTERRUPTED', "
                "    error_message = COALESCE(error_message, 'Server restarted while run was in progress'), "
                "    completed_at = :now "
                "WHERE status IN ('DEPLOYING', 'deploying', 'PREFLIGHT', 'preflight')"
            ),
            {"now": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")},
        )
        pre_container_interrupted = result.rowcount or 0

        # Mark dead RUNNING/SCORING runs as INTERRUPTED (includes runs with no IP)
        resumed_ids = {r["run_id"] for r in resumable_runs if r["run_id"] not in interrupted_ids}
        params = {"now": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")}
        exclude_clause = ""
        if resumed_ids:
            id_params = {f"rid_{i}": rid for i, rid in enumerate(resumed_ids)}
            placeholders = ",".join(f":rid_{i}" for i in range(len(resumed_ids)))
            exclude_clause = f" AND id NOT IN ({placeholders})"
            params.update(id_params)
        result2 = await db.execute(
            text(
                "UPDATE benchmark_runs "
                "SET status = 'INTERRUPTED', "
                "    error_message = COALESCE(error_message, 'Server restarted — container not found'), "
                "    completed_at = :now "
                "WHERE status IN ('RUNNING', 'running', 'SCORING', 'scoring')"
                + exclude_clause
            ),
            params,
        )
        pre_container_interrupted += result2.rowcount or 0

        await db.commit()

        total_interrupted = pre_container_interrupted
        if total_interrupted:
            logger.warning("Interrupted %d orphaned run(s)", total_interrupted)
        if resumed_count:
            logger.info("Resumed monitoring for %d run(s) with live containers", resumed_count)


async def _recover_orphaned_instances():
    """Mark instances stuck in SETTING_UP as ERROR on startup.

    If the server crashes during auto_setup_pipeline or setup_stream,
    instances stay in SETTING_UP forever. Clean them up at boot.
    """
    from sqlalchemy import text

    async with async_session() as db:
        result = await db.execute(
            text(
                "UPDATE instances "
                "SET status = 'error', "
                "    error_message = COALESCE(error_message, 'Server restarted during setup'), "
                "    auto_setup_progress = NULL "
                "WHERE status = 'setting_up'"
            ),
        )
        await db.commit()
        if result.rowcount:
            logger.warning(
                "Recovered %d orphaned instance(s) in SETTING_UP → ERROR", result.rowcount
            )


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.clients.http_pool import close_http_client, init_http_client

    for d in [settings.data_dir, settings.epochs_dir, settings.runs_dir]:
        d.mkdir(parents=True, exist_ok=True)
    await init_db()
    await init_http_client()

    # Recover orphaned state from previous server crash/restart
    try:
        await _recover_orphaned_runs()
    except Exception:
        logger.exception("Orphaned run recovery failed (non-fatal)")
    try:
        await _recover_orphaned_instances()
    except Exception:
        logger.exception("Orphaned instance recovery failed (non-fatal)")

    # Auto-import miner versions from registry.json
    try:
        from app.services.miner_service import miner_service
        async with async_session() as db:
            result = await miner_service.import_registry(db)
            if result.get("imported", 0) > 0:
                logger.info("Auto-imported %d miner versions from registry", result["imported"])
    except Exception:
        logger.exception("Miner registry auto-import failed")

    # Auto-sync instances with Shadeform on startup
    try:
        from app.services.instance_service import instance_service
        async with async_session() as db:
            result = await instance_service.sync_with_provider(db)
            logger.info("Startup instance sync: %s", result)
            # Process auto_setup triggers from startup sync
            for inst_id in result.get("auto_setup_triggered", []):
                _fire_auto_setup(inst_id)
    except Exception:
        logger.exception("Startup instance sync failed (non-fatal)")

    # Launch periodic background tasks
    sync_task = asyncio.create_task(_periodic_instance_sync())
    reconcile_task = asyncio.create_task(_periodic_reconcile_runs())

    yield

    reconcile_task.cancel()
    sync_task.cancel()
    # Close cached SSH connections before shutdown
    from app.clients.ssh import close_all_connections
    close_all_connections()
    await close_http_client()


app = FastAPI(
    title=settings.app_name,
    description="Agent-operated platform for optimizing ML workloads on a decentralized AI network",
    version=__version__,
    lifespan=lifespan,
)

app.add_middleware(TraceMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-API-Key", "Authorization"],
)


# --- Routers ---
from app.routers import (  # noqa: E402
    benchmarks,
    collect,
    epochs,
    experiment,
    governance,
    health,
    hypothesis,
    instances,
    miners,
    scores,
    sync,
)

app.include_router(health.router)
app.include_router(epochs.router)
app.include_router(instances.router)
app.include_router(benchmarks.router)
app.include_router(miners.router)
app.include_router(hypothesis.router)
app.include_router(scores.router)
app.include_router(governance.router)
app.include_router(sync.router)
app.include_router(collect.router)
app.include_router(experiment.router)


