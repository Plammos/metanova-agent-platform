"""Tests for API key authentication enforcement on all protected endpoints."""

import pytest
from unittest.mock import patch


PROTECTED_ENDPOINTS = [
    ("POST", "/api/instances/provision", {"name": "test-instance"}),
    ("DELETE", "/api/instances/999", None),
    ("POST", "/api/benchmarks/run", {"instance_id": 1, "epoch_number": 20491}),
    ("POST", "/api/epochs/collect", {"epoch_number": 20491}),
    ("POST", "/api/miners/", {"name": "test-v1", "status": "candidate"}),
    ("POST", "/api/sync/blueprint", None),
    ("POST", "/api/sync/full", None),
    ("POST", "/api/collect/all", None),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path,body", PROTECTED_ENDPOINTS)
async def test_protected_endpoint_rejects_without_key(raw_client, method, path, body):
    """All protected endpoints must return 401/403 without API key (prod mode)."""
    with patch("app.dependencies.auth.settings") as mock_settings:
        mock_settings.debug = False
        mock_settings.governance_api_key = "secret-key"
        if method == "POST":
            resp = await raw_client.post(path, json=body)
        elif method == "DELETE":
            resp = await raw_client.delete(path)
        assert resp.status_code in (401, 403), f"{method} {path} returned {resp.status_code} without key"


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path,body", PROTECTED_ENDPOINTS)
async def test_protected_endpoint_rejects_invalid_key(raw_client, method, path, body):
    """All protected endpoints must return 401 with invalid API key."""
    with patch("app.dependencies.auth.settings") as mock_settings:
        mock_settings.debug = False
        mock_settings.governance_api_key = "secret-key"
        headers = {"X-API-Key": "wrong-key"}
        if method == "POST":
            resp = await raw_client.post(path, json=body, headers=headers)
        elif method == "DELETE":
            resp = await raw_client.delete(path, headers=headers)
        assert resp.status_code == 401, f"{method} {path} returned {resp.status_code} with invalid key"


READ_ENDPOINTS = [
    "/api/epochs/",
    "/api/instances/",
    "/api/benchmarks/",
    "/api/miners/",
    "/api/governance/gates",
    "/api/governance/audit",
]


@pytest.mark.asyncio
@pytest.mark.parametrize("path", READ_ENDPOINTS)
async def test_read_endpoints_remain_public(client, path):
    """GET endpoints must not require authentication."""
    resp = await client.get(path)
    assert resp.status_code == 200, f"GET {path} should be public but returned {resp.status_code}"
