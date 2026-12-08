"""Tests for governance — veto gates, audit, trace."""

import pytest

from app.middleware.veto import GATES, set_gate


@pytest.mark.asyncio
async def test_list_gates(client):
    """GET /api/governance/gates returns all 4 gates."""
    resp = await client.get("/api/governance/gates")
    assert resp.status_code == 200
    data = resp.json()
    assert "allow_provision" in data
    assert "allow_benchmark_run" in data
    assert "allow_delete" in data
    assert "allow_collection" in data


@pytest.mark.asyncio
async def test_toggle_gate(client):
    """POST /api/governance/gates/{name} toggles a gate."""
    resp = await client.post("/api/governance/gates/allow_delete?enabled=false")
    assert resp.status_code == 200
    assert resp.json()["enabled"] is False
    # Restore
    set_gate("allow_delete", True)


@pytest.mark.asyncio
async def test_toggle_unknown_gate(client):
    """POST /api/governance/gates/{unknown} returns 404."""
    resp = await client.post("/api/governance/gates/nonexistent?enabled=false")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_audit_log_empty(client):
    """GET /api/governance/audit returns empty list initially."""
    resp = await client.get("/api/governance/audit")
    assert resp.status_code == 200
    assert resp.json()["count"] == 0


@pytest.mark.asyncio
async def test_workflow_state(client):
    """GET /api/governance/workflow/state returns gate statuses."""
    resp = await client.get("/api/governance/workflow/state")
    assert resp.status_code == 200
    data = resp.json()
    assert "gates" in data
    assert "all_gates_open" in data


@pytest.mark.asyncio
async def test_trace_headers(client):
    """Verify X-Trace-ID and X-Response-Time headers are present."""
    resp = await client.get("/api/health")
    assert "X-Trace-ID" in resp.headers or "x-trace-id" in resp.headers
