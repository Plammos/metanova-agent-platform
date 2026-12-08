"""Tests for input validation — instance_id, status enum, filename sanitization."""

import pytest
from unittest.mock import patch


@pytest.mark.asyncio
async def test_benchmark_invalid_instance_id(client):
    """Starting a benchmark with non-existent instance_id returns 404."""
    with patch("app.dependencies.auth.settings") as mock_settings:
        mock_settings.debug = True
        from app.middleware.veto import GATES
        GATES["allow_benchmark_run"] = True
        resp = await client.post("/api/benchmarks/run", json={
            "instance_id": 999999,
            "epoch_number": 20491,
            "dry_run": True,
        })
        assert resp.status_code == 404
        assert "not found" in resp.json()["detail"].lower()


@pytest.mark.asyncio
async def test_miner_invalid_status_enum(client):
    """Patching miner status with invalid enum value returns 422."""
    with patch("app.dependencies.auth.settings") as mock_settings:
        mock_settings.debug = True
        resp = await client.patch("/api/miners/v1/status?status=invalid_status")
        assert resp.status_code == 422


@pytest.mark.asyncio
async def test_miner_valid_status_enum(client):
    """Patching miner with valid enum value is accepted (404 if version doesn't exist)."""
    with patch("app.dependencies.auth.settings") as mock_settings:
        mock_settings.debug = True
        resp = await client.patch("/api/miners/nonexistent/status?status=baseline")
        # 404 = version not found, but NOT 422 (valid enum)
        assert resp.status_code == 404
