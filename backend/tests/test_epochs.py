"""Tests for epoch endpoints."""

import pytest


@pytest.mark.asyncio
async def test_list_epochs_empty(client):
    resp = await client.get("/api/epochs/")
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 0
    assert data["epochs"] == []


@pytest.mark.asyncio
async def test_get_epoch_not_found(client):
    resp = await client.get("/api/epochs/99999")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_health(client):
    resp = await client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
