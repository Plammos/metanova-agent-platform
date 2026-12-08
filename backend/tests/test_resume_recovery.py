"""Integration tests for smart orphan recovery (_recover_orphaned_runs)."""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import select

from app.models.benchmark import BenchmarkRun, RunStatus
from app.models.instance import Instance, InstanceStatus
from tests.conftest import TestSession


@pytest.mark.asyncio
async def test_recover_resumes_live_container(db_session):
    """When a RUNNING run has a live Docker container, recovery resumes monitoring."""
    # Setup: create instance + running benchmark
    instance = Instance(
        ip="10.0.0.1",
        status=InstanceStatus.ACTIVE,
        gpu_type="A100",
        hourly_cost=0.5,
        shade_id="shade-test-1",
    )
    db_session.add(instance)
    await db_session.flush()

    run = BenchmarkRun(
        instance_id=instance.id,
        status=RunStatus.RUNNING,
        timeout_seconds=1800,
        started_at=datetime.now(timezone.utc),
        epoch_number=1,
    )
    db_session.add(run)
    await db_session.commit()

    run_id = run.id

    # Mock SSH — container alive
    mock_ssh_instance = MagicMock()
    mock_ssh_instance.run_command = AsyncMock(return_value=("true\n", "", 0))

    mock_benchmark_service = MagicMock()
    mock_benchmark_service.resume_monitoring = AsyncMock()
    mock_benchmark_service._bg_tasks = set()

    with patch("app.clients.ssh.SSHClient", return_value=mock_ssh_instance), \
         patch("app.services.benchmark_service.benchmark_service", mock_benchmark_service), \
         patch("app.main.async_session", TestSession):
        from app.main import _recover_orphaned_runs
        await _recover_orphaned_runs()

    # Assert resume_monitoring was called with matching run_id
    mock_benchmark_service.resume_monitoring.assert_called_once()
    call_kwargs = mock_benchmark_service.resume_monitoring.call_args
    # resume_monitoring is called with keyword args
    actual_run_id = call_kwargs.kwargs.get("run_id") if call_kwargs.kwargs else call_kwargs[1].get("run_id")
    assert actual_run_id == run_id

    # Assert run is still RUNNING
    async with TestSession() as check_db:
        result = await check_db.execute(select(BenchmarkRun).where(BenchmarkRun.id == run_id))
        db_run = result.scalar_one()
        assert db_run.status == RunStatus.RUNNING


@pytest.mark.asyncio
async def test_recover_interrupts_dead_container(db_session):
    """When a RUNNING run has NO live container, recovery marks INTERRUPTED."""
    # Setup: create instance + running benchmark
    instance = Instance(
        ip="10.0.0.1",
        status=InstanceStatus.ACTIVE,
        gpu_type="A100",
        hourly_cost=0.5,
        shade_id="shade-test-2",
    )
    db_session.add(instance)
    await db_session.flush()

    run = BenchmarkRun(
        instance_id=instance.id,
        status=RunStatus.RUNNING,
        timeout_seconds=1800,
        started_at=datetime.now(timezone.utc),
        epoch_number=1,
    )
    db_session.add(run)
    await db_session.commit()

    run_id = run.id

    # Mock SSH — container dead
    mock_ssh_instance = MagicMock()
    mock_ssh_instance.run_command = AsyncMock(return_value=("false\n", "", 1))

    mock_benchmark_service = MagicMock()
    mock_benchmark_service.resume_monitoring = AsyncMock()
    mock_benchmark_service._bg_tasks = set()

    with patch("app.clients.ssh.SSHClient", return_value=mock_ssh_instance), \
         patch("app.services.benchmark_service.benchmark_service", mock_benchmark_service), \
         patch("app.main.async_session", TestSession):
        from app.main import _recover_orphaned_runs
        await _recover_orphaned_runs()

    # Assert resume_monitoring was NOT called
    mock_benchmark_service.resume_monitoring.assert_not_called()

    # Assert run is now INTERRUPTED
    async with TestSession() as check_db:
        result = await check_db.execute(select(BenchmarkRun).where(BenchmarkRun.id == run_id))
        db_run = result.scalar_one()
        assert db_run.status == RunStatus.INTERRUPTED
