import pytest
from app.models.benchmark import BenchmarkRun, RunStatus
from app.services import hypothesis_service
from app.schemas.hypothesis import HypothesisCreate, HypothesisPatch


async def _seed_run(db) -> BenchmarkRun:
    run = BenchmarkRun(epoch_number=1, status=RunStatus.COMPLETED)
    db.add(run)
    await db.flush()
    return run


@pytest.fixture
async def h_create(db_session):
    run = await _seed_run(db_session)
    return HypothesisCreate(
        origin_run_id=run.id,
        text="exploit_roi > 0 implies convergence_speed < 35",
        symptom="exploit_roi < 0.001 in last 5 runs",
        root_cause="failure_decay floor too aggressive",
        mechanism="lower floor → more exploit triggers → faster convergence",
    )


async def test_create_hypothesis(db_session, h_create):
    h = await hypothesis_service.create(db_session, h_create)
    assert h.h_id == "H1"
    assert h.status == "PENDING"


async def test_h_id_auto_increments(db_session, h_create):
    h1 = await hypothesis_service.create(db_session, h_create)
    h2 = await hypothesis_service.create(db_session, h_create)
    assert h1.h_id == "H1"
    assert h2.h_id == "H2"


async def test_list_by_status(db_session, h_create):
    await hypothesis_service.create(db_session, h_create)
    results = await hypothesis_service.list_by_status(db_session, "PENDING")
    assert len(results) == 1


async def test_patch_status(db_session, h_create):
    run = await _seed_run(db_session)
    h = await hypothesis_service.create(db_session, h_create)
    patched = await hypothesis_service.patch(
        db_session, h.h_id,
        HypothesisPatch(status="VALIDATED", resolved_run_id=run.id, evidence={"exploit_roi": 0.005})
    )
    assert patched.status == "VALIDATED"
    assert patched.resolved_run_id == run.id


async def test_patch_unknown_h_id_raises(db_session):
    with pytest.raises(ValueError, match="H99 not found"):
        await hypothesis_service.patch(db_session, "H99", HypothesisPatch(status="VALIDATED"))
