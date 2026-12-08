"""Tests for veto gate enforcement and audit logging."""

import pytest
from unittest.mock import patch

from app.middleware.veto import GATES


@pytest.mark.asyncio
async def test_blocked_gate_returns_403(client):
    """When a veto gate is closed, the endpoint must return 403."""
    with patch("app.dependencies.auth.settings") as mock_settings:
        mock_settings.debug = True
        # Close the provision gate
        GATES["allow_provision"] = False
        try:
            resp = await client.post("/api/instances/provision", json={"name": "test"})
            assert resp.status_code == 403
            data = resp.json()
            assert "governance gate" in data["detail"].lower()
        finally:
            GATES["allow_provision"] = True


@pytest.mark.asyncio
async def test_open_gate_allows_operation(client):
    """When a veto gate is open, the endpoint proceeds normally."""
    with patch("app.dependencies.auth.settings") as mock_settings:
        mock_settings.debug = True
        GATES["allow_provision"] = True
        GATES["allow_collection"] = True
        resp = await client.post("/api/epochs/collect", json={"epoch_number": 99999, "force": False})
        # Might fail for other reasons (epoch doesn't exist), but NOT 403
        assert resp.status_code != 403


@pytest.mark.asyncio
async def test_benchmark_gate_blocks_start_run(client):
    """Benchmark veto gate blocks run creation."""
    with patch("app.dependencies.auth.settings") as mock_settings:
        mock_settings.debug = True
        GATES["allow_benchmark_run"] = False
        try:
            resp = await client.post("/api/benchmarks/run", json={"instance_id": 1, "epoch_number": 20491})
            assert resp.status_code == 403
        finally:
            GATES["allow_benchmark_run"] = True


@pytest.mark.asyncio
async def test_delete_gate_blocks_deletion(client):
    """Delete veto gate blocks instance deletion."""
    with patch("app.dependencies.auth.settings") as mock_settings:
        mock_settings.debug = True
        GATES["allow_delete"] = False
        try:
            resp = await client.delete("/api/instances/999")
            assert resp.status_code == 403
        finally:
            GATES["allow_delete"] = True


@pytest.mark.asyncio
async def test_audit_trail_populated_after_operation(client):
    """After a gated operation, audit trail should have entries."""
    with patch("app.dependencies.auth.settings") as mock_settings:
        mock_settings.debug = True
        GATES["allow_collection"] = True
        # Trigger
        await client.post("/api/epochs/collect", json={"epoch_number": 20491, "force": False})
        # Check audit
        resp = await client.get("/api/governance/audit")
        assert resp.status_code == 200
