import pytest
from app.models.benchmark import BenchmarkRun, RunStatus
from app.dependencies.db import get_db
from tests.conftest import TestSession


async def _seed_run_via_db() -> int:
    async with TestSession() as db:
        run = BenchmarkRun(epoch_number=1, status=RunStatus.COMPLETED)
        db.add(run)
        await db.flush()
        run_id = run.id
        await db.commit()
    return run_id


@pytest.fixture
async def run_id():
    return await _seed_run_via_db()


@pytest.fixture
def h_payload(run_id):
    return {
        "origin_run_id": run_id,
        "text": "test hypothesis",
        "symptom": "exploit_roi < 0.001",
        "root_cause": "failure_decay too aggressive",
        "mechanism": "lower floor → more triggers",
    }


async def test_post_hypothesis(client, h_payload):
    resp = await client.post("/api/hypotheses", json=h_payload)
    assert resp.status_code == 201
    data = resp.json()
    assert data["h_id"] == "H1"
    assert data["status"] == "PENDING"


async def test_post_hypothesis_invalid_predicate_metric(client, h_payload):
    h_payload["predicate"] = {
        "if_clause":   {"metric": "pool_avg", "op": ">", "value": 1.4},
        "then_clause": {"metric": "exploit_roi", "op": ">", "value": 0},
    }
    resp = await client.post("/api/hypotheses", json=h_payload)
    assert resp.status_code == 422
    assert "epoch-dependent" in resp.text


async def test_get_hypotheses(client, h_payload):
    await client.post("/api/hypotheses", json=h_payload)
    resp = await client.get("/api/hypotheses?status=PENDING")
    assert resp.status_code == 200
    assert len(resp.json()) == 1


async def test_patch_hypothesis(client, h_payload):
    post = await client.post("/api/hypotheses", json=h_payload)
    h_id = post.json()["h_id"]
    resp = await client.patch(f"/api/hypotheses/{h_id}", json={
        "status": "VALIDATED", "resolved_run_id": h_payload["origin_run_id"],
        "evidence": {"exploit_roi": 0.005}
    })
    assert resp.status_code == 200
    assert resp.json()["status"] == "VALIDATED"


async def test_patch_unknown_hypothesis(client):
    resp = await client.patch("/api/hypotheses/H99", json={"status": "VALIDATED"})
    assert resp.status_code == 404
