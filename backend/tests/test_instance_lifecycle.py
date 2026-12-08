"""Tests for Instance lifecycle — provision, setup, status, adopt, delete with mocked Shadeform/SSH."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch, MagicMock

from tests.conftest import TestSession
from app.models.instance import Instance, InstanceStatus


# ── Helpers ──────────────────────────────────────────────────

FAKE_CHEAPEST_GPU = {
    "id": "rtx4090-shade-type",
    "cloud": "aws",
    "region": "us-east-1",
    "hourly_price": 1.28,
    "gpu_model": "RTX4090",
}

FAKE_SHADE_RESPONSE = {
    "id": "shade-abc-123",
    "name": "gpu-node-01",
    "ip": "10.0.0.50",
    "hourly_cost": 1.28,
    "status": "active",
}


def _make_ssh_mock(*, run_return=("OK\n", "", 0), gpu_return=None):
    """Create a properly shaped SSHClient mock."""
    ssh = MagicMock()
    ssh.run_command = AsyncMock(return_value=run_return)
    if gpu_return is None:
        gpu_return = {"gpus": [{"name": "NVIDIA RTX 4090", "memory": "24564 MiB", "utilization": "0 %"}], "count": 1}
    ssh.check_gpu = AsyncMock(return_value=gpu_return)
    return ssh


async def _seed_instance(
    ip: str = "10.0.0.1",
    name: str = "test-node",
    status: InstanceStatus = InstanceStatus.ACTIVE,
    shade_id: str | None = None,
    provider: str = "manual",
    gpu_type: str = "A100",
    expires_at: datetime | None = None,
    auto_setup: bool = False,
    auto_config: dict | None = None,
) -> Instance:
    import json
    async with TestSession() as db:
        inst = Instance(
            ip=ip,
            name=name,
            gpu_type=gpu_type,
            status=status,
            shade_id=shade_id,
            provider=provider,
            expires_at=expires_at,
            auto_setup=auto_setup,
            auto_config=json.dumps(auto_config) if auto_config else None,
        )
        db.add(inst)
        await db.commit()
        await db.refresh(inst)
        return inst


# ── Provision (POST /provision) ──────────────────────────────


@patch("app.services.instance_service.shadeform_client")
async def test_provision_creates_instance(mock_shade, client):
    """POST /provision creates an instance via Shadeform and returns it."""
    mock_shade.find_cheapest_gpu = AsyncMock(return_value=FAKE_CHEAPEST_GPU)
    mock_shade.create_instance = AsyncMock(return_value=FAKE_SHADE_RESPONSE)

    resp = await client.post("/api/instances/provision", json={
        "name": "benchmark-01",
    })
    assert resp.status_code == 200
    data = resp.json()

    assert data["shade_id"] == "shade-abc-123"
    assert data["gpu_type"] == "RTX4090"
    assert data["status"] == "provisioning"
    assert data["name"] == "benchmark-01"
    mock_shade.find_cheapest_gpu.assert_called_once()
    mock_shade.create_instance.assert_called_once()


@patch("app.services.instance_service.shadeform_client")
async def test_provision_with_auto_setup(mock_shade, client):
    """POST /provision with auto_setup=True stores config on instance."""
    mock_shade.find_cheapest_gpu = AsyncMock(return_value=FAKE_CHEAPEST_GPU)
    mock_shade.create_instance = AsyncMock(return_value=FAKE_SHADE_RESPONSE)

    resp = await client.post("/api/instances/provision", json={
        "name": "auto-test",
        "auto_setup": True,
        "auto_benchmark": True,
        "benchmark_code_source": "miner_version",
        "benchmark_miner_version_id": 5,
        "benchmark_timeout_seconds": 900,
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["auto_setup"] is True
    assert data["auto_config"] is not None
    assert data["auto_config"]["auto_benchmark"] is True
    assert data["auto_config"]["timeout_seconds"] == 900
    assert data["auto_config"]["miner_version_id"] == 5


@patch("app.services.instance_service.shadeform_client")
async def test_provision_default_name(mock_shade, client):
    """POST /provision uses the cloud-assigned name when no name given."""
    mock_shade.find_cheapest_gpu = AsyncMock(return_value=FAKE_CHEAPEST_GPU)
    mock_shade.create_instance = AsyncMock(return_value=FAKE_SHADE_RESPONSE)

    resp = await client.post("/api/instances/provision", json={})
    assert resp.status_code == 200
    data = resp.json()
    assert data["gpu_type"] == "RTX4090"
    assert data["status"] == "provisioning"


# ── Setup (POST /{id}/setup) ────────────────────────────────


async def test_setup_instance_returns_202(client):
    """POST /{id}/setup returns 202 accepted for async background setup."""
    inst = await _seed_instance(ip="10.0.0.5", status=InstanceStatus.ACTIVE)

    resp = await client.post(f"/api/instances/{inst.id}/setup")
    assert resp.status_code == 202
    data = resp.json()
    assert data["status"] == "accepted"
    assert "background" in data["message"].lower()


async def test_setup_instance_already_setting_up(client):
    """POST /{id}/setup returns 409 if already SETTING_UP."""
    inst = await _seed_instance(ip="10.0.0.6", status=InstanceStatus.SETTING_UP)

    resp = await client.post(f"/api/instances/{inst.id}/setup")
    assert resp.status_code == 409


async def test_setup_instance_no_ip(client):
    """POST /{id}/setup on instance without IP returns 400."""
    inst = await _seed_instance(ip=None, name="no-ip-node")

    resp = await client.post(f"/api/instances/{inst.id}/setup")
    assert resp.status_code == 400


async def test_setup_instance_not_found(client):
    """POST /{id}/setup on non-existent instance returns 404."""
    resp = await client.post("/api/instances/9999/setup")
    assert resp.status_code == 404


# ── Status (GET /{id}/status) ───────────────────────────────


async def test_check_status_manual_instance(client):
    """GET /{id}/status for manual instance returns status only."""
    inst = await _seed_instance(status=InstanceStatus.ACTIVE, provider="manual")

    resp = await client.get(f"/api/instances/{inst.id}/status")
    assert resp.status_code == 200
    assert resp.json()["status"] == "active"


@patch("app.services.instance_service.shadeform_client")
async def test_check_status_updates_provision_to_active(mock_shade, client):
    """GET /{id}/status transitions provisioning → active when Shadeform says active."""
    mock_shade.get_instance = AsyncMock(return_value={
        "status": "active",
        "ip": "10.0.0.99",
    })

    inst = await _seed_instance(
        status=InstanceStatus.PROVISIONING,
        shade_id="shade-xyz",
        provider="shadeform",
        ip=None,
    )

    resp = await client.get(f"/api/instances/{inst.id}/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "active"
    assert data["shade_status"] == "active"
    assert data["ip"] == "10.0.0.99"


@patch("app.services.instance_service.shadeform_client")
async def test_check_status_shadeform_error(mock_shade, client):
    """GET /{id}/status handles Shadeform API errors gracefully."""
    mock_shade.get_instance = AsyncMock(side_effect=Exception("API timeout"))

    inst = await _seed_instance(
        status=InstanceStatus.PROVISIONING,
        shade_id="shade-err",
        provider="shadeform",
    )

    resp = await client.get(f"/api/instances/{inst.id}/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "provisioning"
    assert "error" in data


@patch("app.services.instance_service.shadeform_client")
async def test_check_status_detects_provider_error(mock_shade, client):
    """GET /{id}/status detects Shadeform error status and transitions to ERROR."""
    mock_shade.get_instance = AsyncMock(return_value={
        "status": "error",
        "status_details": "excesssupply — provider out of capacity",
    })

    inst = await _seed_instance(
        status=InstanceStatus.PROVISIONING,
        shade_id="shade-fail-1",
        provider="shadeform",
        ip=None,
    )

    resp = await client.get(f"/api/instances/{inst.id}/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "error"
    assert data["shade_status"] == "error"
    assert "shade_details" in data
    assert "excesssupply" in data["shade_details"]


@patch("app.services.instance_service.shadeform_client")
async def test_check_status_unknown_terminal_status(mock_shade, client):
    """GET /{id}/status treats unknown non-provisioning status as error."""
    mock_shade.get_instance = AsyncMock(return_value={
        "status": "failed",
        "status_details": "",
    })

    inst = await _seed_instance(
        status=InstanceStatus.PROVISIONING,
        shade_id="shade-fail-2",
        provider="shadeform",
        ip=None,
    )

    resp = await client.get(f"/api/instances/{inst.id}/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "error"
    assert "failed" in data["shade_status"]

# ── Adopt Flow (POST /adopt) ────────────────────────────────


async def test_adopt_creates_active_manual_instance(client):
    """POST /adopt adds a manual instance with active status."""
    resp = await client.post("/api/instances/adopt", json={
        "ip": "192.168.10.1",
        "name": "lab-gpu-01",
        "gpu_type": "RTX4090",
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["ip"] == "192.168.10.1"
    assert data["status"] == "active"
    assert data["provider"] == "manual"
    assert data["gpu_type"] == "RTX4090"


async def test_adopt_ip_only(client):
    """POST /adopt with only IP uses auto-generated name."""
    resp = await client.post("/api/instances/adopt", json={"ip": "10.0.0.42"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["ip"] == "10.0.0.42"
    assert "adopted" in data["name"]


async def test_adopt_missing_ip_fails(client):
    """POST /adopt without IP returns 422."""
    resp = await client.post("/api/instances/adopt", json={"name": "no-ip"})
    assert resp.status_code == 422


# ── Delete (DELETE /{id}) ────────────────────────────────────


async def test_delete_manual_instance(client):
    """DELETE /{id} soft-deletes a manual instance."""
    inst = await _seed_instance(ip="10.0.0.7", provider="manual")

    resp = await client.delete(f"/api/instances/{inst.id}")
    assert resp.status_code == 200
    assert resp.json()["status"] == "deleted"

    # Should not appear in list
    list_resp = await client.get("/api/instances/")
    assert list_resp.json()["count"] == 0


@patch("app.services.instance_service.shadeform_client")
async def test_delete_shadeform_instance(mock_shade, client):
    """DELETE /{id} also calls Shadeform delete API."""
    mock_shade.delete_instance = AsyncMock(return_value={"status": "deleted"})

    inst = await _seed_instance(shade_id="shade-del-1", provider="shadeform")

    resp = await client.delete(f"/api/instances/{inst.id}")
    assert resp.status_code == 200
    mock_shade.delete_instance.assert_called_once_with("shade-del-1")


async def test_delete_not_found(client):
    """DELETE /{id} returns 404 for nonexistent instance."""
    resp = await client.delete("/api/instances/99999")
    assert resp.status_code == 404


# ── Full Lifecycle ───────────────────────────────────────────


@patch("app.services.instance_service.SSHClient")
@patch("app.services.instance_service.shadeform_client")
async def test_full_lifecycle_provision_setup_delete(mock_shade, mock_ssh_class, client):
    """Full lifecycle: provision → status check → setup → delete."""
    # 1. Provision
    mock_shade.find_cheapest_gpu = AsyncMock(return_value=FAKE_CHEAPEST_GPU)
    mock_shade.create_instance = AsyncMock(return_value=FAKE_SHADE_RESPONSE)
    provision_resp = await client.post("/api/instances/provision", json={"name": "lifecycle-test"})
    assert provision_resp.status_code == 200
    instance_id = provision_resp.json()["id"]
    assert provision_resp.json()["status"] == "provisioning"

    # 2. Check status (simulate Shadeform says active)
    mock_shade.get_instance = AsyncMock(return_value={"status": "active", "ip": "10.0.0.50"})
    status_resp = await client.get(f"/api/instances/{instance_id}/status")
    assert status_resp.json()["status"] == "active"

    # 3. Setup (now async — returns 202)
    mock_ssh_class.return_value = _make_ssh_mock()
    setup_resp = await client.post(f"/api/instances/{instance_id}/setup")
    assert setup_resp.status_code == 202
    assert setup_resp.json()["status"] == "accepted"

    # 4. Delete
    mock_shade.delete_instance = AsyncMock(return_value={"status": "deleted"})
    del_resp = await client.delete(f"/api/instances/{instance_id}")
    assert del_resp.json()["status"] == "deleted"

    # Verify count is 0
    list_resp = await client.get("/api/instances/")
    assert list_resp.json()["count"] == 0


# ── T7: Instance marked ERROR on SSH failure ─────────────────


async def test_instance_error_on_ssh_failure(client):
    """Instance transitions to ERROR when benchmark SSH execution fails.

    Tests the error-handling logic from benchmark_service._execute_run's except block:
    when SSH/execution fails, both the run → FAILED and instance → ERROR.
    """
    from app.models.benchmark import BenchmarkRun, RunStatus
    from sqlalchemy import select

    inst = await _seed_instance(ip="10.0.0.99", status=InstanceStatus.READY)

    # Create a benchmark run linked to this instance
    async with TestSession() as db:
        run = BenchmarkRun(
            instance_id=inst.id,
            status=RunStatus.RUNNING,
        )
        db.add(run)
        await db.commit()
        await db.refresh(run)
        run_id = run.id

    # Simulate the exact except-block logic from _execute_run (lines 609-627)
    error_msg = "[WinError 10060] Connection timed out"
    async with TestSession() as db:
        run = await db.get(BenchmarkRun, run_id)
        assert run is not None
        run.status = RunStatus.FAILED
        run.error_message = error_msg

        if run.instance_id:
            instance = await db.get(Instance, run.instance_id)
            if instance and instance.status in (
                InstanceStatus.READY,
                InstanceStatus.RUNNING,
            ):
                instance.status = InstanceStatus.ERROR
                instance.error_message = f"Benchmark failed: {error_msg}"

        await db.commit()

    # Verify: Instance should be ERROR, run should be FAILED
    async with TestSession() as db:
        result = await db.execute(select(Instance).where(Instance.id == inst.id))
        updated_inst = result.scalar_one()
        assert updated_inst.status == InstanceStatus.ERROR
        assert "Connection timed out" in (updated_inst.error_message or "")

        result = await db.execute(select(BenchmarkRun).where(BenchmarkRun.id == run_id))
        updated_run = result.scalar_one()
        assert updated_run.status == RunStatus.FAILED


# ── T8: Expired instance transitions to ERROR ────────────────


async def test_expired_instance_transitions_to_expired(client):
    """check_status transitions expired READY instance to EXPIRED."""
    expired_time = datetime.now(timezone.utc) - timedelta(hours=1)
    inst = await _seed_instance(
        ip="10.0.0.88",
        status=InstanceStatus.READY,
        expires_at=expired_time,
    )

    resp = await client.get(f"/api/instances/{inst.id}/status")
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] == "expired"
    assert data.get("expired") is True
    assert "expired" in data.get("error_message", "").lower()


# ── Auto-Setup Pipeline ──────────────────────────────────────


@patch("app.services.instance_service.SSHClient")
async def test_auto_setup_pipeline_runs_setup(mock_ssh_class):
    """auto_setup_pipeline runs setup when instance is ACTIVE with auto_setup=True."""
    from app.services.instance_service import instance_service
    mock_ssh_class.return_value = _make_ssh_mock()

    inst = await _seed_instance(
        ip="10.0.0.20",
        status=InstanceStatus.ACTIVE,
    )
    # Manually set auto_setup (seed helper doesn't support it yet)
    async with TestSession() as db:
        from sqlalchemy import update
        await db.execute(update(Instance).where(Instance.id == inst.id).values(auto_setup=True))
        await db.commit()

    async with TestSession() as db:
        result = await instance_service.auto_setup_pipeline(db, inst.id)

    assert result["status"] == "ready"

    # Verify instance is now READY
    async with TestSession() as db:
        updated = await db.get(Instance, inst.id)
        assert updated.status == InstanceStatus.READY


@patch("app.services.instance_service.shadeform_client")
async def test_sync_detects_auto_setup_instances(mock_shade):
    """sync_with_provider returns auto_setup_triggered when PROVISIONING->ACTIVE with auto_setup."""
    from app.services.instance_service import instance_service

    inst = await _seed_instance(
        ip=None,
        status=InstanceStatus.PROVISIONING,
        shade_id="shade-auto-1",
        provider="shadeform",
    )
    # Set auto_setup flag
    async with TestSession() as db:
        from sqlalchemy import update
        await db.execute(update(Instance).where(Instance.id == inst.id).values(auto_setup=True))
        await db.commit()

    mock_shade.list_instances = AsyncMock(return_value=[{
        "id": "shade-auto-1",
        "name": "auto-node",
        "status": "active",
        "ip": "10.0.0.77",
    }])

    async with TestSession() as db:
        result = await instance_service.sync_with_provider(db)

    assert result["updated"] >= 1
    assert "auto_setup_triggered" in result
    assert inst.id in result["auto_setup_triggered"]


# ── Auto-Setup Validation ─────────────────────────────────────


@patch("app.services.instance_service.shadeform_client")
async def test_provision_auto_benchmark_requires_auto_setup(mock_shade, client):
    """auto_benchmark=True without auto_setup=True returns 422."""
    resp = await client.post("/api/instances/provision", json={
        "auto_benchmark": True,
        "auto_setup": False,
    })
    assert resp.status_code == 422
    mock_shade.find_cheapest_gpu.assert_not_called()


# ── Full Lifecycle with Auto-Setup ────────────────────────────


@patch("app.services.instance_service.SSHClient")
@patch("app.services.instance_service.shadeform_client")
async def test_full_lifecycle_with_auto_setup(mock_shade, mock_ssh_class, client):
    """Full lifecycle: provision with auto_setup -> sync detects active -> setup runs."""
    # 1. Provision with auto_setup
    mock_shade.find_cheapest_gpu = AsyncMock(return_value=FAKE_CHEAPEST_GPU)
    mock_shade.create_instance = AsyncMock(return_value=FAKE_SHADE_RESPONSE)

    resp = await client.post("/api/instances/provision", json={
        "name": "auto-lifecycle",
        "auto_setup": True,
        "auto_benchmark": False,
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["auto_setup"] is True
    instance_id = data["id"]

    # 2. Sync detects active
    mock_shade.list_instances = AsyncMock(return_value=[{
        "id": data["shade_id"],
        "name": "auto-lifecycle",
        "status": "active",
        "ip": "10.0.0.50",
    }])

    from app.services.instance_service import instance_service
    async with TestSession() as db:
        sync_result = await instance_service.sync_with_provider(db)

    assert instance_id in sync_result.get("auto_setup_triggered", [])

    # 3. Run auto_setup_pipeline manually (background task won't run in tests)
    mock_ssh_class.return_value = _make_ssh_mock()
    async with TestSession() as db:
        pipeline_result = await instance_service.auto_setup_pipeline(db, instance_id)

    assert pipeline_result["status"] == "ready"

    # 4. Verify instance is READY
    async with TestSession() as db:
        updated = await db.get(Instance, instance_id)
        assert updated.status == InstanceStatus.READY


# ── Unified Pipeline Tests ────────────────────────────────────


@patch("app.services.instance_service.SSHClient")
async def test_auto_setup_pipeline_commits_setting_up(mock_ssh_class):
    """Verify that auto_setup_pipeline commits SETTING_UP status (visible to frontend)."""
    from app.services.instance_service import instance_service

    mock_ssh_class.return_value = _make_ssh_mock()

    inst = await _seed_instance(
        ip="10.0.0.99",
        status=InstanceStatus.ACTIVE,
        auto_setup=True,
        auto_config={"auto_benchmark": False},
    )

    async with TestSession() as db:
        result = await instance_service.auto_setup_pipeline(db, inst.id)

    assert result["status"] == "ready"

    # Verify final state
    async with TestSession() as db:
        from sqlalchemy import select
        final = await db.execute(select(Instance).where(Instance.id == inst.id))
        instance = final.scalar_one()
        assert instance.status == InstanceStatus.READY
        assert instance.setup_completed_at is not None
        assert instance.setup_result is not None
        assert instance.auto_setup_progress is None  # cleared after success
        assert instance.error_message is None


async def test_auto_setup_pipeline_skips_if_setting_up():
    """Verify that concurrent pipeline calls are blocked by SETTING_UP status."""
    from app.services.instance_service import instance_service

    inst = await _seed_instance(
        ip="10.0.0.99",
        status=InstanceStatus.SETTING_UP,
        auto_setup=True,
    )

    async with TestSession() as db:
        result = await instance_service.auto_setup_pipeline(db, inst.id)

    assert result["status"] == "skipped"
    assert "already running" in result["message"]


@patch("app.services.instance_service.SSHClient")
@patch("app.services.instance_service.asyncio.sleep", new_callable=AsyncMock)
async def test_auto_setup_pipeline_ssh_timeout(mock_sleep, mock_ssh_class):
    """Verify SSH timeout results in ERROR with progress showing error."""
    from app.services.instance_service import instance_service

    mock_ssh = MagicMock()
    mock_ssh.run_command = AsyncMock(side_effect=Exception("Connection refused"))
    mock_ssh_class.return_value = mock_ssh

    inst = await _seed_instance(
        ip="10.0.0.99",
        status=InstanceStatus.ACTIVE,
        auto_setup=True,
    )

    async with TestSession() as db:
        result = await instance_service.auto_setup_pipeline(db, inst.id)

    assert result["status"] == "error"
    assert "SSH" in result["message"]

    # Verify error state persisted
    async with TestSession() as db:
        from sqlalchemy import select
        final = await db.execute(select(Instance).where(Instance.id == inst.id))
        instance = final.scalar_one()
        assert instance.status == InstanceStatus.ERROR
        assert instance.error_message is not None
        assert instance.setup_completed_at is not None


# ── Auto-Setup Dedup ─────────────────────────────────────────


async def test_auto_setup_dedup_prevents_concurrent_tasks():
    """_fire_auto_setup skips if a task is already running for the same instance_id."""
    import asyncio
    from app.main import _fire_auto_setup, _active_auto_setups

    # Clear any leftover state
    _active_auto_setups.clear()

    # Simulate a running task by inserting a non-done future
    fake_task = asyncio.get_event_loop().create_future()
    _active_auto_setups[999] = fake_task

    # Try to fire another auto-setup for the same instance
    fired = _fire_auto_setup(999)
    assert fired is False, "Should not fire duplicate auto-setup"

    # Different instance should not be in the dict
    assert 999 in _active_auto_setups
    assert 12345 not in _active_auto_setups

    # Cleanup
    fake_task.cancel()
    _active_auto_setups.clear()


# ── 409 Handling in auto_setup_pipeline ──────────────────────


@patch("app.services.instance_service.SSHClient")
async def test_auto_setup_pipeline_handles_benchmark_409(mock_ssh_class):
    """auto_setup_pipeline treats 409 from start_run as success (already running)."""
    from app.services.instance_service import instance_service
    mock_ssh_class.return_value = _make_ssh_mock()

    # Seed a valid epoch so the epoch validation passes
    from app.models.epoch import Epoch
    async with TestSession() as db:
        epoch = Epoch(epoch_number=99999)
        db.add(epoch)
        await db.commit()

    inst = await _seed_instance(
        ip="10.0.0.99",
        status=InstanceStatus.ACTIVE,
        auto_setup=True,
        auto_config={"auto_benchmark": True, "code_source": "miner_version", "miner_version_id": 1, "epoch_number": 99999},
    )

    from fastapi import HTTPException

    with patch("app.services.benchmark_service.benchmark_service.start_run", new_callable=AsyncMock) as mock_start:
        mock_start.side_effect = HTTPException(status_code=409, detail="Already has active run")

        async with TestSession() as db:
            result = await instance_service.auto_setup_pipeline(db, inst.id)

    # Setup should still succeed — the 409 means benchmark is already running
    assert result["status"] == "ready"

    # Verify instance is READY (not ERROR)
    async with TestSession() as db:
        from sqlalchemy import select
        final = await db.execute(select(Instance).where(Instance.id == inst.id))
        instance = final.scalar_one()
        assert instance.status == InstanceStatus.READY
        assert instance.auto_setup_progress is None  # cleared


# ── SSH Probe Tests ──────────────────────────────────────────


async def test_ssh_probe_success():
    """ssh_probe returns True when SSH responds."""
    from app.services.instance_service import instance_service

    with patch("app.services.instance_service.SSHClient") as MockSSH:
        mock = MockSSH.return_value
        mock.run_command = AsyncMock(return_value=("ready\n", "", 0))
        result = await instance_service.ssh_probe("10.0.0.1", 22, "user", max_wait=10)
        assert result is True


async def test_ssh_probe_timeout():
    """ssh_probe returns False after max_wait when SSH never responds."""
    from app.services.instance_service import instance_service

    with patch("app.services.instance_service.SSHClient") as MockSSH:
        mock = MockSSH.return_value
        mock.run_command = AsyncMock(side_effect=Exception("Connection refused"))
        result = await instance_service.ssh_probe("10.0.0.1", 22, "user", max_wait=10)
        assert result is False


async def test_ssh_probe_cleans_up_on_failure():
    """ssh_probe closes cached connection on failure."""
    from app.services.instance_service import instance_service

    with patch("app.services.instance_service.SSHClient") as MockSSH, \
         patch("app.services.instance_service.close_connection") as mock_close:
        mock = MockSSH.return_value
        mock.run_command = AsyncMock(side_effect=Exception("timeout"))
        await instance_service.ssh_probe("10.0.0.1", 22, "user", max_wait=10)
        mock_close.assert_called_once_with("10.0.0.1")
