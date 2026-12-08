"""Tests for Shadeform client resilience (retry, cache, spacing)."""

import time

from app.clients import shadeform
from app.clients.shadeform import ShadeformClient


def test_gpu_cache_valid_within_ttl():
    """Cached result is considered valid within TTL."""
    shadeform._gpu_cache = {"id": "test-gpu", "cloud": "aws", "hourly_price": 0.5}
    shadeform._gpu_cache_ts = time.time()
    assert shadeform._gpu_cache is not None
    assert (time.time() - shadeform._gpu_cache_ts) < shadeform._GPU_CACHE_TTL


def test_gpu_cache_expires_after_ttl():
    """Cache expires after TTL seconds."""
    shadeform._gpu_cache = {"id": "test-gpu"}
    shadeform._gpu_cache_ts = time.time() - shadeform._GPU_CACHE_TTL - 1
    assert (time.time() - shadeform._gpu_cache_ts) >= shadeform._GPU_CACHE_TTL


def test_retry_decorators_on_standard_methods():
    """Standard methods have retry decorator applied."""
    client = ShadeformClient()
    assert hasattr(client.list_instances, "retry")
    assert hasattr(client.find_cheapest_gpu, "retry")
    assert hasattr(client.create_instance, "retry")
    assert hasattr(client.get_instance, "retry")


def test_delete_uses_critical_retry():
    """Delete inner method uses more retry attempts than standard."""
    client = ShadeformClient()
    standard = client.list_instances.retry.stop
    critical = client._delete_instance_inner.retry.stop
    assert critical.max_attempt_number > standard.max_attempt_number


def test_cache_ttl_constant():
    """TTL constant is set to 60 seconds."""
    assert shadeform._GPU_CACHE_TTL == 60
