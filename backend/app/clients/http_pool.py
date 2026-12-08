"""Shared httpx connection pool for all HTTP clients."""

import httpx

_client: httpx.AsyncClient | None = None


def get_http_client() -> httpx.AsyncClient:
    """Return the shared httpx client. Falls back to a default if not initialized."""
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=30.0, limits=httpx.Limits(max_connections=20))
    return _client


async def init_http_client() -> None:
    """Initialize the shared httpx client (call at startup)."""
    global _client
    _client = httpx.AsyncClient(timeout=30.0, limits=httpx.Limits(max_connections=20))


async def close_http_client() -> None:
    """Close the shared httpx client (call at shutdown)."""
    global _client
    if _client:
        await _client.aclose()
        _client = None
