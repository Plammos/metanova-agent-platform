"""Integration test: TensorDock provision retry on SSH failure."""

import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch, MagicMock

import pytest

from app.clients import tensordock as td_module
from app.models.instance import Instance, InstanceStatus
from tests.conftest import TestSession


FAKE_TD_CHEAPEST = {
    "location_id": "loc-bad",
    "city": "BadCity",
    "country": "US",
    "tier": 1,
    "hourly_price": 0.40,
    "gpu_v0name": "geforcertx4090-pcie-24gb",
    "dedicated_ip_available": True,
}

FAKE_TD_CHEAPEST_ALT = {
    "location_id": "loc-good",
    "city": "GoodCity",
    "country": "US",
    "tier": 2,
    "hourly_price": 0.35,
    "gpu_v0name": "geforcertx4090-pcie-24gb",
    "dedicated_ip_available": False,
}


@pytest.fixture(autouse=True)
def _clear_td_state():
    td_module._location_blacklist.clear()
    td_module._gpu_candidates_cache = None
    td_module._gpu_cache_ts = 0
    yield
    td_module._location_blacklist.clear()
    td_module._gpu_candidates_cache = None
    td_module._gpu_cache_ts = 0


async def _seed_td_placeholder(name="test-retry") -> int:
    async with TestSession() as db:
        inst = Instance(
            name=name,
            gpu_type="RTX4090",
            status=InstanceStatus.PROVISIONING,
            provider="tensordock",
            auto_setup=False,
        )
        db.add(inst)
        await db.flush()
        instance_id = inst.id
        await db.commit()
    return instance_id


async def test_provision_retries_on_ssh_failure():
    """When SSH fails on first location, should blacklist and succeed on second."""
    from app.services.instance_service import instance_service

    instance_id = await _seed_td_placeholder()

    call_count = {"n": 0}

    async def fake_find(exclude_locations=None, **kwargs):
        if exclude_locations and "loc-bad" in exclude_locations:
            return FAKE_TD_CHEAPEST_ALT
        return FAKE_TD_CHEAPEST

    async def fake_create(**kwargs):
        call_count["n"] += 1
        return {"id": f"td-{call_count['n']}"}

    async def fake_get(instance_id_str):
        return {
            "ipAddress": f"10.0.0.{call_count['n']}",
            "portForwards": [],
            "rateHourly": 0.40,
            "status": "running",
        }

    async def fake_delete(instance_id_str):
        return {"status": "deleted"}

    # SSH fails on first call, succeeds on second
    ssh_results = [False, True]
    ssh_call = {"n": 0}

    async def fake_ssh_probe(ip, port, user, max_wait=60, **kwargs):
        idx = ssh_call["n"]
        ssh_call["n"] += 1
        return ssh_results[idx]

    # Mock SSHClient used in Docker health check
    mock_ssh_instance = MagicMock()
    mock_ssh_instance.run_command = AsyncMock(return_value=("Docker version 24.0.7, build afdd53b", "", 0))
    mock_ssh_cls = MagicMock(return_value=mock_ssh_instance)

    with patch.object(td_module.tensordock_client, "find_cheapest_gpu", side_effect=fake_find), \
         patch.object(td_module.tensordock_client, "create_instance", side_effect=fake_create), \
         patch.object(td_module.tensordock_client, "get_instance", side_effect=fake_get), \
         patch.object(td_module.tensordock_client, "delete_instance", side_effect=fake_delete), \
         patch.object(td_module.tensordock_client, "get_ssh_public_key", return_value="ssh-rsa AAAA"), \
         patch.object(td_module.tensordock_client, "extract_ssh_info", side_effect=lambda d: {"ip": d["ipAddress"], "port": 22, "user": "user"}), \
         patch.object(instance_service, "ssh_probe", side_effect=fake_ssh_probe), \
         patch("app.main.async_session", TestSession), \
         patch("app.clients.ssh.SSHClient", mock_ssh_cls), \
         patch("asyncio.sleep", new_callable=AsyncMock):

        from app.main import _run_tensordock_provision
        await _run_tensordock_provision(instance_id, auto_setup=False)

    # Verify: instance should be ACTIVE with second attempt's data
    async with TestSession() as db:
        from sqlalchemy import select
        result = await db.execute(select(Instance).where(Instance.id == instance_id))
        inst = result.scalar_one()
        assert inst.status == InstanceStatus.ACTIVE
        assert inst.shade_id == "td-2"
        assert inst.ip == "10.0.0.2"

    # Verify: bad location was blacklisted
    assert "loc-bad" in td_module.get_blacklisted_locations()


async def test_provision_fails_after_max_attempts():
    """All attempts fail SSH → instance should be ERROR."""
    from app.services.instance_service import instance_service

    instance_id = await _seed_td_placeholder()

    call_count = {"n": 0}

    async def fake_find(exclude_locations=None, **kwargs):
        call_count["n"] += 1
        return {
            "location_id": f"loc-{call_count['n']}",
            "city": f"City{call_count['n']}",
            "country": "US",
            "tier": 1,
            "hourly_price": 0.40,
            "gpu_v0name": "geforcertx4090-pcie-24gb",
            "dedicated_ip_available": True,
        }

    async def fake_create(**kwargs):
        return {"id": f"td-{call_count['n']}"}

    async def fake_get(iid):
        return {"ipAddress": f"10.0.{call_count['n']}.1", "portForwards": [], "rateHourly": 0.40, "status": "running"}

    async def fake_delete(iid):
        return {"status": "deleted"}

    with patch.object(td_module.tensordock_client, "find_cheapest_gpu", side_effect=fake_find), \
         patch.object(td_module.tensordock_client, "create_instance", side_effect=fake_create), \
         patch.object(td_module.tensordock_client, "get_instance", side_effect=fake_get), \
         patch.object(td_module.tensordock_client, "delete_instance", side_effect=fake_delete), \
         patch.object(td_module.tensordock_client, "get_ssh_public_key", return_value="ssh-rsa AAAA"), \
         patch.object(td_module.tensordock_client, "extract_ssh_info", side_effect=lambda d: {"ip": d["ipAddress"], "port": 22, "user": "user"}), \
         patch.object(instance_service, "ssh_probe", return_value=False), \
         patch("app.main.async_session", TestSession), \
         patch("asyncio.sleep", new_callable=AsyncMock):

        from app.main import _run_tensordock_provision
        await _run_tensordock_provision(instance_id, auto_setup=False)

    async with TestSession() as db:
        from sqlalchemy import select
        result = await db.execute(select(Instance).where(Instance.id == instance_id))
        inst = result.scalar_one()
        assert inst.status == InstanceStatus.ERROR
        assert "attempts" in inst.error_message
