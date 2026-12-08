import pytest


@pytest.fixture
def experiment_payload():
    return {
        "name": "Surrogate Pre-Filter",
        "description": "Train RF on first 3-5 iters to pre-rank candidates",
        "priority": "P0",
        "confidence_pct": 55,
        "effort_min": 60,
        "is_contrarian": False,
        "mutation_type": "ML_SURROGATE",
        "source": "ANALYSIS",
        "expected_metrics": [
            {"metric": "pool_avg", "op": ">=", "value": 1.39}
        ],
        "origin_run_id": 123,
        "origin_miner": "v43",
    }


async def test_create_experiment(client, experiment_payload):
    resp = await client.post("/api/experiments", json=experiment_payload)
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "Surrogate Pre-Filter"
    assert data["status"] == "PROPOSED"
    assert data["mutation_type"] == "ML_SURROGATE"
    assert data["expected_metrics"][0]["metric"] == "pool_avg"


async def test_list_experiments(client, experiment_payload):
    await client.post("/api/experiments", json=experiment_payload)
    resp = await client.get("/api/experiments")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) >= 1


async def test_filter_by_status(client, experiment_payload):
    await client.post("/api/experiments", json=experiment_payload)
    resp = await client.get("/api/experiments?status=PROPOSED")
    assert resp.status_code == 200
    assert all(e["status"] == "PROPOSED" for e in resp.json())

    resp = await client.get("/api/experiments?status=SUCCESS")
    assert resp.status_code == 200
    assert len(resp.json()) == 0


async def test_patch_experiment_lifecycle(client, experiment_payload):
    resp = await client.post("/api/experiments", json=experiment_payload)
    exp_id = resp.json()["id"]

    # Mark as implemented
    resp = await client.patch(f"/api/experiments/{exp_id}", json={
        "status": "IMPLEMENTED",
        "impl_miner": "v44",
        "impl_run_id": 124,
        "epoch_tested": 20521,
    })
    assert resp.status_code == 200
    assert resp.json()["status"] == "IMPLEMENTED"
    assert resp.json()["impl_miner"] == "v44"

    # Mark as success with lesson
    resp = await client.patch(f"/api/experiments/{exp_id}", json={
        "status": "SUCCESS",
        "actual_metrics": [{"metric": "pool_avg", "value": 1.41}],
        "lesson": "Surrogate RF reduces iter time by 40%",
    })
    assert resp.status_code == 200
    assert resp.json()["status"] == "SUCCESS"
    assert resp.json()["lesson"] is not None


async def test_patch_failure_with_reason(client, experiment_payload):
    resp = await client.post("/api/experiments", json=experiment_payload)
    exp_id = resp.json()["id"]

    resp = await client.patch(f"/api/experiments/{exp_id}", json={
        "status": "FAILURE",
        "failure_reason": "OVER_AGGRESSIVE",
        "actual_metrics": [{"metric": "pool_avg", "value": 1.32}],
        "lesson": "Delay too long in SYNTHON phase",
    })
    assert resp.status_code == 200
    assert resp.json()["failure_reason"] == "OVER_AGGRESSIVE"


async def test_stats_endpoint(client, experiment_payload):
    resp1 = await client.post("/api/experiments", json=experiment_payload)
    exp_id = resp1.json()["id"]

    payload2 = {**experiment_payload, "name": "Remove SYNTHON", "mutation_type": "SIMPLIFICATION",
                "is_contrarian": True, "confidence_pct": 40}
    await client.post("/api/experiments", json=payload2)

    await client.patch(f"/api/experiments/{exp_id}", json={
        "status": "SUCCESS",
        "actual_metrics": [{"metric": "pool_avg", "value": 1.41}],
    })

    resp = await client.get("/api/experiments/stats")
    assert resp.status_code == 200
    stats = resp.json()
    assert stats["total"] == 2
    assert stats["by_status"]["SUCCESS"] == 1
    assert stats["by_status"]["PROPOSED"] == 1
    assert "ML_SURROGATE" in stats["by_type"]


async def test_parent_experiment_link(client, experiment_payload):
    resp = await client.post("/api/experiments", json=experiment_payload)
    parent_id = resp.json()["id"]

    child_payload = {**experiment_payload, "name": "Surrogate v2",
                     "parent_experiment_id": parent_id}
    resp = await client.post("/api/experiments", json=child_payload)
    assert resp.status_code == 201
    assert resp.json()["parent_experiment_id"] == parent_id


async def test_patch_nonexistent_returns_404(client):
    resp = await client.patch("/api/experiments/9999", json={"status": "SUCCESS"})
    assert resp.status_code == 404
