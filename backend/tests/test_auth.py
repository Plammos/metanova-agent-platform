"""Tests for API key authentication — unit tests for require_api_key function."""

import pytest
from unittest.mock import patch
from fastapi import HTTPException

from app.dependencies.auth import require_api_key


@pytest.mark.asyncio
async def test_dev_mode_bypass():
    """In debug mode with no key configured, returns 'dev-mode'."""
    with patch("app.dependencies.auth.settings") as mock_settings:
        mock_settings.debug = True
        mock_settings.governance_api_key = ""
        result = await require_api_key(api_key=None)
        assert result == "dev-mode"


@pytest.mark.asyncio
async def test_valid_key():
    """With valid API key, returns the key."""
    with patch("app.dependencies.auth.settings") as mock_settings:
        mock_settings.debug = False
        mock_settings.governance_api_key = "test-secret-key"
        result = await require_api_key(api_key="test-secret-key")
        assert result == "test-secret-key"


@pytest.mark.asyncio
async def test_invalid_key_returns_401():
    """With invalid API key, raises 401."""
    with patch("app.dependencies.auth.settings") as mock_settings:
        mock_settings.debug = False
        mock_settings.governance_api_key = "real-secret"
        with pytest.raises(HTTPException) as exc_info:
            await require_api_key(api_key="wrong-key")
        assert exc_info.value.status_code == 401


@pytest.mark.asyncio
async def test_missing_key_returns_401():
    """With no API key header when required, raises 401."""
    with patch("app.dependencies.auth.settings") as mock_settings:
        mock_settings.debug = False
        mock_settings.governance_api_key = "real-secret"
        with pytest.raises(HTTPException) as exc_info:
            await require_api_key(api_key=None)
        assert exc_info.value.status_code == 401


@pytest.mark.asyncio
async def test_no_key_configured_prod_returns_503():
    """In production without governance_api_key configured, raises 503."""
    with patch("app.dependencies.auth.settings") as mock_settings:
        mock_settings.debug = False
        mock_settings.governance_api_key = ""
        with pytest.raises(HTTPException) as exc_info:
            await require_api_key(api_key=None)
        assert exc_info.value.status_code == 503


@pytest.mark.asyncio
async def test_read_endpoints_no_auth(client):
    """Read-only governance endpoints require no authentication."""
    resp = await client.get("/api/governance/gates")
    assert resp.status_code == 200

    resp = await client.get("/api/governance/audit")
    assert resp.status_code == 200

    resp = await client.get("/api/governance/workflow/state")
    assert resp.status_code == 200
