"""Tests for benchmark endpoints."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.models.benchmark import BenchmarkRun, RunStatus
from app.config import settings
from app.models.instance import Instance, InstanceStatus
from app.models.miner_version import MinerVersion, VersionStatus
from app.main import _recover_orphaned_runs

@pytest.mark.asyncio
async def test_list_benchmarks_empty(client):
    resp = await client.get("/api/benchmarks/")
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 0
    assert data["runs"] == []


@pytest.mark.asyncio
async def test_get_benchmark_not_found(client):
    resp = await client.get("/api/benchmarks/99999")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_score_summary_empty(client):
    resp = await client.get("/api/scores/summary")
    assert resp.status_code == 200
    data = resp.json()
    assert data["runs"] == []


@pytest.mark.asyncio
async def test_preflight_check(client, db_session):
    instance = Instance(
        ip="10.0.0.50",
        name="preflight-test",
        gpu_type="A100",
        status=InstanceStatus.ACTIVE,
        provider="manual",
    )
    db_session.add(instance)
    await db_session.commit()
    await db_session.refresh(instance)

    resp = await client.post("/api/benchmarks/preflight", json={"instance_id": instance.id})
    assert resp.status_code == 200
    data = resp.json()
    assert data["passed"] is True
    assert len(data["checks"]) == 9
    assert any(c["name"] == "instance_exists" and c["passed"] for c in data["checks"])
    assert any(c["name"] == "instance_active" and c["detail"] == "active" for c in data["checks"])


@pytest.mark.asyncio
async def test_dry_run_with_instance(client, db_session):
    """Create an instance first, then run a dry benchmark against it."""
    instance = Instance(
        ip="192.168.1.100",
        name="test-gpu",
        gpu_type="A100",
        status=InstanceStatus.ACTIVE,
        provider="manual",
    )
    db_session.add(instance)
    await db_session.commit()
    await db_session.refresh(instance)

    # Dry run benchmark
    resp = await client.post("/api/benchmarks/run", json={
        "instance_id": instance.id,
        "epoch_number": 20000,
        "dry_run": True,
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "completed"
    assert data["instance_id"] == instance.id


@pytest.mark.asyncio
async def test_benchmark_lifecycle(client, db_session):
    """Full lifecycle: adopt instance → preflight → run → score → validate → archive."""
    # 1. Create an active instance
    instance = Instance(
        ip="10.0.0.1",
        status=InstanceStatus.ACTIVE,
        provider="manual",
    )
    db_session.add(instance)
    await db_session.commit()
    await db_session.refresh(instance)

    # 2. Start run
    run_resp = await client.post("/api/benchmarks/run", json={
        "instance_id": instance.id,
        "epoch_number": 99999,
        "dry_run": True,
    })
    assert run_resp.status_code == 200
    run_id = run_resp.json()["id"]

    # 3. Score
    score_resp = await client.post(f"/api/benchmarks/{run_id}/score?score=0.85")
    assert score_resp.status_code == 200

    # 4. Validate
    val_resp = await client.post(f"/api/benchmarks/{run_id}/validate?ground_truth=0.84")
    assert val_resp.status_code == 200
    val_data = val_resp.json()
    assert val_data["is_valid"] is True

    # 5. Archive
    arch_resp = await client.post(f"/api/benchmarks/{run_id}/archive")
    assert arch_resp.status_code == 200
    assert arch_resp.json()["status"] == "archived"


@pytest.mark.asyncio
async def test_start_run_blocks_when_preflight_fails(client, db_session):
    pending_instance = Instance(
        name="pending-node",
        status=InstanceStatus.PENDING,
        provider="manual",
    )
    db_session.add(pending_instance)
    await db_session.commit()
    await db_session.refresh(pending_instance)

    resp = await client.post("/api/benchmarks/run", json={
        "instance_id": pending_instance.id,
        "epoch_number": 20492,
    })
    assert resp.status_code == 400
    assert "Preflight failed" in resp.json()["detail"]

    list_resp = await client.get("/api/benchmarks/")
    assert list_resp.status_code == 200
    assert list_resp.json()["count"] == 0


@pytest.mark.asyncio
async def test_list_runs_auto_fails_stale_transient_run(client, db_session):
    active_instance = Instance(
        name="active-node",
        ip="10.20.30.40",
        status=InstanceStatus.ACTIVE,
        provider="manual",
    )
    db_session.add(active_instance)
    await db_session.flush()

    stale_run = BenchmarkRun(
        instance_id=active_instance.id,
        epoch_number=20492,
        status=RunStatus.PREFLIGHT,
        started_at=datetime.now(timezone.utc) - timedelta(minutes=10),
    )
    db_session.add(stale_run)
    await db_session.commit()

    resp = await client.get("/api/benchmarks/")
    assert resp.status_code == 200

    payload = resp.json()
    assert payload["count"] == 1
    run = payload["runs"][0]
    assert run["status"] == "failed"
    assert run["completed_at"] is not None
    assert "Auto-failed" in (run["error_message"] or "")


@pytest.mark.asyncio
async def test_dry_run_with_miner_version_source(client, db_session, monkeypatch, tmp_path):
    instance = Instance(
        ip="10.0.0.70",
        name="version-source-test",
        gpu_type="A100",
        status=InstanceStatus.ACTIVE,
        provider="manual",
    )
    db_session.add(instance)

    monkeypatch.setattr(settings, "data_dir", tmp_path)

    version_dir = tmp_path / "miners" / "test_v20501"
    version_dir.mkdir(parents=True, exist_ok=True)
    (version_dir / "miner.py").write_text("print('my miner version')\n", encoding="utf-8")

    version = MinerVersion(
        name="test_v20501",
        status=VersionStatus.CANDIDATE,
        path="test_v20501",
    )
    db_session.add(version)
    await db_session.commit()
    await db_session.refresh(instance)
    await db_session.refresh(version)

    resp = await client.post("/api/benchmarks/run", json={
        "instance_id": instance.id,
        "epoch_number": 20501,
        "code_source": "miner_version",
        "miner_version_id": version.id,
        "dry_run": True,
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "completed"
    assert data["miner_version_id"] == version.id


# ── _recover_orphaned_runs regression ──────────────────────────────────────────

@pytest.mark.asyncio
async def test_recover_orphaned_covers_deploying(db_session):
    """Regression: hot-reload race leaves run in DEPLOYING — must be recovered."""
    from unittest.mock import patch
    from sqlalchemy import select
    from tests.conftest import TestSession

    for status in (RunStatus.DEPLOYING, RunStatus.PREFLIGHT, RunStatus.SCORING, RunStatus.RUNNING):
        run = BenchmarkRun(
            instance_id=None,
            miner_version_id=None,
            epoch_number=99999,
            status=status,
            started_at=datetime.now(timezone.utc),
        )
        db_session.add(run)
    await db_session.commit()

    # Patch app.main.async_session to use the test DB so _recover_orphaned_runs
    # operates on the same in-memory DB as the test session.
    with patch("app.main.async_session", new=TestSession):
        await _recover_orphaned_runs()

    db_session.expire_all()
    rows = (await db_session.execute(
        select(BenchmarkRun).where(BenchmarkRun.epoch_number == 99999)
    )).scalars().all()
    assert len(rows) == 4
    for row in rows:
        assert row.status == RunStatus.INTERRUPTED, (
            f"Expected INTERRUPTED, got {row.status}"
        )


@pytest.mark.asyncio
async def test_recover_orphaned_stops_docker_containers(db_session):
    """Orphan recovery checks container status; dead containers → INTERRUPTED."""
    from unittest.mock import patch, AsyncMock
    from tests.conftest import TestSession

    instance = Instance(
        ip="10.99.0.1",
        name="orphan-test",
        gpu_type="A100",
        status=InstanceStatus.ACTIVE,
        provider="manual",
    )
    db_session.add(instance)
    await db_session.flush()

    run = BenchmarkRun(
        instance_id=instance.id,
        miner_version_id=None,
        epoch_number=88888,
        status=RunStatus.RUNNING,
        started_at=datetime.now(timezone.utc) - timedelta(minutes=60),
    )
    db_session.add(run)
    await db_session.commit()
    run_id = run.id

    # Mock SSH: container is NOT running (inspect returns "false")
    mock_ssh_instance = AsyncMock()
    mock_ssh_instance.run_command = AsyncMock(return_value=("false", "", 0))

    with patch("app.main.async_session", new=TestSession), \
         patch("app.clients.ssh.SSHClient", return_value=mock_ssh_instance) as mock_ssh_cls:
        await _recover_orphaned_runs()

    # Verify SSH was called to inspect container status
    mock_ssh_cls.assert_called_once()
    call_args = mock_ssh_cls.call_args
    assert call_args[0][0] == "10.99.0.1"  # host

    mock_ssh_instance.run_command.assert_called_once()
    cmd = mock_ssh_instance.run_command.call_args[0][0]
    assert "docker inspect" in cmd
    assert f"benchmark_{run_id}" in cmd

    # Verify run was marked INTERRUPTED (container was dead)
    db_session.expire_all()
    from sqlalchemy import select
    refreshed = (await db_session.execute(
        select(BenchmarkRun).where(BenchmarkRun.id == run_id)
    )).scalar_one()
    assert refreshed.status == RunStatus.INTERRUPTED


# ── _iteration_row_to_dict field coverage ──────────────────────────────────────

from app.routers.benchmarks import _iteration_row_to_dict
from app.models.benchmark_iteration import BenchmarkIteration
from app.schemas.benchmark import IterationSummarySchema


def test_iteration_row_to_dict_covers_all_schema_fields():
    """_iteration_row_to_dict must include every field in IterationSummarySchema."""
    row = BenchmarkIteration(
        iteration=1, duration_s=1.0, total_time_s=2.0, gen_time_s=0.5, score_time_s=0.5,
        mol_generated=100, mol_scored=80, mol_seen_before=10,
        pool_avg=0.5, pool_max=0.8, pool_entropy=1.2,
        dup_percent=5.0, mutation_prob=0.1, elite_frac=0.2,
        mode="GA", no_improvement_counter=3,
        dup_ratio=0.05, exploit_yield=0.3, pool_max_delta=0.01, scaffold_diversity=42,
        # V26+
        exploitability=0.7, exploitability_raw=0.6, failure_decay=0.9,
        reinforce_intensity=0.4, reinforce_floor_active=False,
        exploit_decision="EXPLOIT", elite_sig_changed=True,
        backoff_state="1/2", quality_fast=True, novelty_ratio=0.8,
        # V29+
        sim_decay_factor=0.95, cooldown_entries=2, ensemble_mode=False,
        # V33+
        pool_max_ni=5,
        # V34+
        vel_ema=0.01, vel_peak=0.05, consec_low_vel=0, ni_ref=10, g4_tier="T2",
        # B01+
        surrogate_r2=0.85, surrogate_samples=50, budget_util=0.6, budget_remaining=120.0,
        # V35+
        phase="EXPLOIT", exploit_reactants=3,
        # Fingerprint
        synthon_sim=0.45, exploit_morgan_avg=0.62, exploit_fcfp_avg=0.55,
        exploit_composite_avg=0.59, exploit_stage1_count=12,
        surrogate_filtered=8, fp_extra='{"test": 1}',
    )
    result = _iteration_row_to_dict(row)
    schema_fields = set(IterationSummarySchema.model_fields.keys())
    missing = schema_fields - set(result.keys())
    assert not missing, f"Missing fields in _iteration_row_to_dict: {sorted(missing)}"


# ── Duplicate run guard ──────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_start_run_rejects_duplicate_on_same_instance(client, db_session):
    """start_run rejects when instance already has an active benchmark run."""
    instance = Instance(
        ip="10.0.0.1",
        status=InstanceStatus.ACTIVE,
        provider="manual",
    )
    db_session.add(instance)
    await db_session.commit()
    await db_session.refresh(instance)

    # First run — create an existing RUNNING benchmark
    existing_run = BenchmarkRun(
        instance_id=instance.id,
        epoch_number=1,
        status=RunStatus.RUNNING,
    )
    db_session.add(existing_run)
    await db_session.commit()

    # Second run — should be rejected with 409
    resp = await client.post("/api/benchmarks/run", json={
        "instance_id": instance.id,
        "epoch_number": 2,
        "dry_run": True,
    })
    assert resp.status_code == 409
    assert "active benchmark" in resp.json()["detail"].lower()


def test_parse_dpex_dja_log_format(tmp_path):
    """DPEX-DJA winner logs use 'candidates generated' instead of 'molecules generated'."""
    from app.services.log_parser import LogParser

    log_content = """\
[BT-INFO] [Solution] --- Iteration 1 [DPEX-DJA] ---
[BT-INFO] [Solution] Init: generating 800 random molecules
[BT-INFO] [Solution] Iteration 1: 800 candidates generated in 28.64s (pre-score)
[BT-INFO] [Solution] Scoring 800 molecules on GPU ...
[BT-INFO] [Solution] GPU scoring time: 16.95s
[BT-INFO] Iteration 1 | 45.9s | Total: 67s | Mode: INIT | popA=200 popB=0 | Pool: avg=0.9277 max=1.1934 ent=0.478
[BT-INFO] [Miner] V35 Metrics | iter=1 mode=INIT ni=0 dup_ratio=0.000 exploit_yield=0 pool_max_delta=1.1934 pool_avg=0.9277 pool_entropy=0.478 pool_avg_delta=0.9277 pool_max=1.1934 exploit_morgan_avg=0.000 exploit_fcfp_avg=0.000 exploit_composite_avg=0.000 exploit_stage1_count=0 phase=DPEX_DJA exploit_reactants=0 pool_max_flat=0 pop_a=200 pop_b=0 tabu_total=0 dja_cands=0 tabu_cands=0
[BT-INFO] [Solution] --- Iteration 2 [DPEX-DJA] ---
[BT-INFO] [Solution] Iteration 2: 324 candidates generated in 1.29s (pre-score)
[BT-INFO] [Solution] Scoring 324 molecules on GPU ...
[BT-INFO] [Solution] GPU scoring time: 7.27s
[BT-INFO] Iteration 2 | 8.6s | Total: 75s | Mode: DJA_TABU | popA=200 popB=50 | Pool: avg=0.9500 max=1.2100 ent=0.500
[BT-INFO] [Miner] V35 Metrics | iter=2 mode=DJA_TABU ni=0 dup_ratio=0.100 exploit_yield=0 pool_max_delta=0.0166 pool_avg=0.9500 pool_entropy=0.500 pool_avg_delta=0.0223 pool_max=1.2100 exploit_morgan_avg=0.000 exploit_fcfp_avg=0.000 exploit_composite_avg=0.000 exploit_stage1_count=0 phase=DPEX_DJA exploit_reactants=0 pool_max_flat=0 pop_a=200 pop_b=50 tabu_total=0 dja_cands=240 tabu_cands=0
"""
    log_file = tmp_path / "log.txt"
    log_file.write_text(log_content, encoding="utf-8")

    parser = LogParser()
    iters = parser.parse_iterations(log_file)

    assert len(iters) == 2

    it1 = iters[0]
    assert it1.iteration == 1
    assert it1.mol_generated == 800
    assert it1.gen_time_s == 28.64
    assert it1.mol_scored == 800
    assert it1.score_time_s == 16.95
    assert it1.pool_avg == pytest.approx(0.9277)
    assert it1.pool_max == pytest.approx(1.1934)
    assert it1.mode == "INIT"

    it2 = iters[1]
    assert it2.iteration == 2
    assert it2.mol_generated == 324
    assert it2.gen_time_s == 1.29
    assert it2.mol_scored == 324
    assert it2.score_time_s == 7.27
    assert it2.mode == "DJA_TABU"


# ---------------------------------------------------------------------------
# _is_infra_error unit tests
# ---------------------------------------------------------------------------
from app.services.benchmark_service import _is_infra_error


def test_is_infra_error_ssh_timeout():
    assert _is_infra_error("[WinError 10060] connection timed out") is True


def test_is_infra_error_cuda():
    assert _is_infra_error("RuntimeError: CUDA error: device unavailable") is True


def test_is_infra_error_code_bug():
    assert _is_infra_error("NameError: name 'foo' is not defined") is False


def test_is_infra_error_nvml():
    assert _is_infra_error("Can't initialize NVML") is True
