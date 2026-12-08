"""Tests for instance endpoints — including mutations."""

import pytest


@pytest.mark.asyncio
async def test_list_instances_empty(client):
    resp = await client.get("/api/instances/")
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 0
    assert data["instances"] == []


@pytest.mark.asyncio
async def test_get_instance_not_found(client):
    resp = await client.get("/api/instances/99999")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_adopt_instance(client):
    resp = await client.post("/api/instances/adopt", json={
        "ip": "192.168.1.50",
        "name": "test-node",
        "gpu_type": "RTX4090",
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["ip"] == "192.168.1.50"
    assert data["status"] == "active"
    assert data["provider"] == "manual"


@pytest.mark.asyncio
async def test_adopt_and_delete_instance(client):
    # Adopt
    adopt = await client.post("/api/instances/adopt", json={"ip": "10.0.0.100"})
    instance_id = adopt.json()["id"]

    # Verify it exists
    list_resp = await client.get("/api/instances/")
    assert list_resp.json()["count"] == 1

    # Delete
    del_resp = await client.delete(f"/api/instances/{instance_id}")
    assert del_resp.status_code == 200
    assert del_resp.json()["status"] == "deleted"

    # Verify count is 0 (deleted instances excluded)
    list_resp2 = await client.get("/api/instances/")
    assert list_resp2.json()["count"] == 0


@pytest.mark.asyncio
async def test_check_status_not_found(client):
    resp = await client.get("/api/instances/9999/status")
    assert resp.status_code == 200
    assert resp.json()["status"] == "not_found"
