"""Tests for the real MonitorService (DB-backed, not fake progress)."""

import json

import pytest
from sqlalchemy import select

from app.models.benchmark import BenchmarkRun, RunStatus
from app.models.benchmark_iteration import BenchmarkIteration
from app.models.instance import Instance, InstanceStatus
from app.services.monitor_service import MonitorService, TERMINAL_STATES


# ---- helpers ----

async def _seed_instance(db) -> Instance:
    inst = Instance(
        shade_id="test-shade",
        name="test-instance",
        ip="1.2.3.4",
        gpu_type="A100",
        status=InstanceStatus.READY,
    )
    db.add(inst)
    await db.flush()
    return inst


async def _seed_run(db, instance_id: int, *, status=RunStatus.RUNNING, score=None, pool_avg=None) -> BenchmarkRun:
    run = BenchmarkRun(
        instance_id=instance_id,
        epoch_number=1,
        status=status,
        score=score,
        pool_avg=pool_avg,
        timeout_seconds=180,
    )
    db.add(run)
    await db.flush()
    return run


async def _seed_iterations(db, run_id: int, count: int = 3):
    for i in range(1, count + 1):
        it = BenchmarkIteration(
            run_id=run_id,
            iteration=i,
            pool_avg=0.5 + i * 0.01,
            pool_max=0.6 + i * 0.01,
            mol_generated=100 + i * 10,
            mode="exploit" if i > 1 else "explore",
        )
        db.add(it)
    await db.flush()


# ---- tests ----

class TestTerminalStates:
    """Verify terminal state enum matches expected values."""

    def test_completed_is_terminal(self):
        assert RunStatus.COMPLETED in TERMINAL_STATES

    def test_failed_is_terminal(self):
        assert RunStatus.FAILED in TERMINAL_STATES

    def test_interrupted_is_terminal(self):
        assert RunStatus.INTERRUPTED in TERMINAL_STATES

    def test_running_not_terminal(self):
        assert RunStatus.RUNNING not in TERMINAL_STATES


@pytest.mark.asyncio
class TestMonitorServiceUnit:
    """Unit tests for MonitorService logic (no WebSocket connection needed)."""

    async def test_seed_and_query_run(self, db_session):
        """Verify we can seed and find a run in the test DB."""
        inst = await _seed_instance(db_session)
        run = await _seed_run(db_session, inst.id)
        await db_session.commit()

        result = await db_session.execute(
            select(BenchmarkRun).where(BenchmarkRun.id == run.id)
        )
        found = result.scalar_one_or_none()
        assert found is not None
        assert found.status == RunStatus.RUNNING

    async def test_iteration_count(self, db_session):
        """Verify iteration seeding and counting works."""
        inst = await _seed_instance(db_session)
        run = await _seed_run(db_session, inst.id)
        await _seed_iterations(db_session, run.id, count=5)
        await db_session.commit()

        from sqlalchemy import func
        count = (
            await db_session.execute(
                select(func.count()).select_from(BenchmarkIteration).where(
                    BenchmarkIteration.run_id == run.id
                )
            )
        ).scalar()
        assert count == 5

    async def test_latest_iteration_order(self, db_session):
        """Verify latest iteration is the highest-numbered one."""
        inst = await _seed_instance(db_session)
        run = await _seed_run(db_session, inst.id)
        await _seed_iterations(db_session, run.id, count=3)
        await db_session.commit()

        latest = (
            await db_session.execute(
                select(BenchmarkIteration)
                .where(BenchmarkIteration.run_id == run.id)
                .order_by(BenchmarkIteration.iteration.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        assert latest is not None
        assert latest.iteration == 3

    async def test_completed_run_is_terminal(self, db_session):
        """Verify a completed run is detected as terminal."""
        inst = await _seed_instance(db_session)
        run = await _seed_run(db_session, inst.id, status=RunStatus.COMPLETED, score=0.72)
        await db_session.commit()

        result = await db_session.execute(
            select(BenchmarkRun).where(BenchmarkRun.id == run.id)
        )
        found = result.scalar_one()
        status = found.status if isinstance(found.status, RunStatus) else RunStatus(found.status)
        assert status in TERMINAL_STATES

    async def test_fk_constraint_enforced(self, db_session):
        """Verify FK pragma works — inserting an iteration for a nonexistent run should fail."""
        bad_iteration = BenchmarkIteration(
            run_id=999999,
            iteration=1,
            pool_avg=0.5,
        )
        db_session.add(bad_iteration)
        with pytest.raises(Exception):
            await db_session.flush()
