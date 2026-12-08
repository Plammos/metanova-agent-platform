"""Tests for error paths and edge cases."""

import pytest


@pytest.mark.asyncio
async def test_invalid_epoch_id(client):
    """Non-numeric epoch ID should return 422."""
    resp = await client.get("/api/epochs/abc")
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_adopt_missing_ip(client):
    """Adopt without IP should return 422."""
    resp = await client.post("/api/instances/adopt", json={"name": "test"})
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_delete_nonexistent_instance(client):
    """Delete nonexistent instance should return 404."""
    resp = await client.delete("/api/instances/99999")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_benchmark_run_missing_fields(client):
    """Run benchmark without required fields should return 422."""
    resp = await client.post("/api/benchmarks/run", json={})
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_score_nonexistent_run(client):
    """Score a nonexistent run should return 404."""
    resp = await client.post("/api/benchmarks/99999/score?score=0.5")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_collect_all_endpoint(client):
    """Verify /api/collect/all endpoint exists and returns expected shape."""
    resp = await client.post("/api/collect/all?epoch_number=1")
    assert resp.status_code == 200
    data = resp.json()
    assert "epoch" in data


@pytest.mark.asyncio
async def test_integrity_check_not_found(client):
    """Verify /api/scores/integrity/{run_id} returns status: not_found for missing run."""
    resp = await client.post("/api/scores/integrity/99999")
    assert resp.status_code == 200
    assert resp.json()["status"] == "not_found"
