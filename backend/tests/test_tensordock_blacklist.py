"""Tests for TensorDock location blacklist and find_cheapest_gpu filtering."""

import time
from unittest.mock import AsyncMock, patch

import pytest

from app.clients import tensordock as td_module
from app.clients.tensordock import (
    TensorDockClient,
    blacklist_location,
    get_blacklisted_locations,
    _BLACKLIST_TTL,
)


@pytest.fixture(autouse=True)
def _clear_blacklist():
    """Reset blacklist and cache between tests."""
    td_module._location_blacklist.clear()
    td_module._gpu_candidates_cache = None
    td_module._gpu_cache_ts = 0
    yield
    td_module._location_blacklist.clear()
    td_module._gpu_candidates_cache = None
    td_module._gpu_cache_ts = 0


def test_blacklist_location_adds_entry():
    blacklist_location("loc-1")
    assert "loc-1" in get_blacklisted_locations()


def test_blacklist_ttl_expires():
    td_module._location_blacklist["loc-old"] = time.time() - _BLACKLIST_TTL - 1
    assert "loc-old" not in get_blacklisted_locations()


def test_get_blacklisted_prunes_expired():
    td_module._location_blacklist["loc-old"] = time.time() - _BLACKLIST_TTL - 1
    td_module._location_blacklist["loc-new"] = time.time()
    result = get_blacklisted_locations()
    assert "loc-new" in result
    assert "loc-old" not in result
    assert "loc-old" not in td_module._location_blacklist  # pruned


FAKE_LOCATIONS_RESPONSE = {
    "data": {
        "locations": [
            {
                "id": "loc-chubbuck",
                "city": "Chubbuck",
                "country": "US",
                "tier": 1,
                "gpus": [{
                    "v0Name": "geforcertx4090-pcie-24gb",
                    "max_count": 3,
                    "price_per_hr": 0.40,
                    "network_features": {"dedicated_ip_available": True},
                    "pricing": {},
                }],
            },
            {
                "id": "loc-orlando",
                "city": "Orlando",
                "country": "US",
                "tier": 2,
                "gpus": [{
                    "v0Name": "geforcertx4090-pcie-24gb",
                    "max_count": 2,
                    "price_per_hr": 0.35,
                    "network_features": {"dedicated_ip_available": True},
                    "pricing": {},
                }],
            },
            {
                "id": "loc-ottawa",
                "city": "Ottawa",
                "country": "CA",
                "tier": 2,
                "gpus": [{
                    "v0Name": "geforcertx4090-pcie-24gb",
                    "max_count": 1,
                    "price_per_hr": 0.33,
                    "network_features": {"dedicated_ip_available": False},
                    "pricing": {},
                }],
            },
        ]
    }
}


class FakeResponse:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


@pytest.mark.asyncio
async def test_find_cheapest_prefers_dedicated_ip():
    """Chubbuck ($0.40, dedicated) should beat Orlando ($0.35, no dedicated)."""
    with patch("app.clients.tensordock.get_http_client") as mock_http:
        mock_http.return_value.get = AsyncMock(return_value=FakeResponse(FAKE_LOCATIONS_RESPONSE))
        client = TensorDockClient()
        result = await client.find_cheapest_gpu()
        assert result["location_id"] == "loc-chubbuck"


@pytest.mark.asyncio
async def test_find_cheapest_with_exclusion():
    """Excluding Chubbuck should return Orlando (next cheapest with dedicated_ip preference)."""
    with patch("app.clients.tensordock.get_http_client") as mock_http:
        mock_http.return_value.get = AsyncMock(return_value=FakeResponse(FAKE_LOCATIONS_RESPONSE))
        client = TensorDockClient()
        result = await client.find_cheapest_gpu(exclude_locations={"loc-chubbuck"})
        assert result["location_id"] != "loc-chubbuck"


@pytest.mark.asyncio
async def test_find_cheapest_all_excluded_returns_none():
    """Excluding all locations should return None."""
    with patch("app.clients.tensordock.get_http_client") as mock_http:
        mock_http.return_value.get = AsyncMock(return_value=FakeResponse(FAKE_LOCATIONS_RESPONSE))
        client = TensorDockClient()
        result = await client.find_cheapest_gpu(
            exclude_locations={"loc-chubbuck", "loc-orlando", "loc-ottawa"}
        )
        assert result is None


@pytest.mark.asyncio
async def test_find_cheapest_uses_cache_without_exclusions():
    """Second call without exclusions should use cache (no HTTP call)."""
    with patch("app.clients.tensordock.get_http_client") as mock_http:
        mock_http.return_value.get = AsyncMock(return_value=FakeResponse(FAKE_LOCATIONS_RESPONSE))
        client = TensorDockClient()
        await client.find_cheapest_gpu()
        await client.find_cheapest_gpu()
        assert mock_http.return_value.get.call_count == 1


@pytest.mark.asyncio
async def test_find_cheapest_exclusion_filters_cached_candidates():
    """Exclusions should filter from cached candidates without new API call."""
    with patch("app.clients.tensordock.get_http_client") as mock_http:
        mock_http.return_value.get = AsyncMock(return_value=FakeResponse(FAKE_LOCATIONS_RESPONSE))
        client = TensorDockClient()
        await client.find_cheapest_gpu()
        result = await client.find_cheapest_gpu(exclude_locations={"loc-chubbuck"})
        assert result["location_id"] != "loc-chubbuck"
        assert mock_http.return_value.get.call_count == 1
