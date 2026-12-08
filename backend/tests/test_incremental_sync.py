"""Tests for Incremental Sync — skip-if-exists logic with force parameter."""

from unittest.mock import AsyncMock, patch

from tests.conftest import TestSession
from app.models.epoch import Epoch


# ── Helpers ──────────────────────────────────────────────────

FAKE_COMPETITIONS = [
    {"id": 1, "epoch": 20490, "block": 100, "tempo": 360},
    {"id": 2, "epoch": 20491, "block": 101, "tempo": 360},
    {"id": 3, "epoch": 20492, "block": 102, "tempo": 360},
]

FAKE_LEADERBOARD = [
    {"neuronUid": 1, "score": 3.5, "gitHub": "user/repo@main"},
]


async def _seed_epoch(epoch_number: int, miner_count: int = 0):
    async with TestSession() as db:
        epoch = Epoch(epoch_number=epoch_number, miner_count=miner_count, source="test")
        db.add(epoch)
        await db.commit()


# ── Epoch Sync ───────────────────────────────────────────────


@patch("app.services.epoch_service.blueprint_client")
async def test_sync_epochs_skips_existing(mock_bp, client):
    """Epochs with miner_count > 0 are skipped when force=false."""
    mock_bp.get_competitions = AsyncMock(return_value=FAKE_COMPETITIONS)
    mock_bp.get_leaderboard = AsyncMock(return_value=FAKE_LEADERBOARD)

    await _seed_epoch(20490, miner_count=32)
    await _seed_epoch(20491, miner_count=28)

    resp = await client.post("/api/sync/blueprint/epochs?force=false")
    assert resp.status_code == 200
    data = resp.json()

    assert data["skipped"] == 2
    assert data["created"] == 1
    assert data["total"] == 3
    assert mock_bp.get_leaderboard.call_count == 1


@patch("app.services.epoch_service.blueprint_client")
async def test_sync_epochs_force_reprocesses(mock_bp, client):
    """force=true re-processes all epochs even if already synced."""
    mock_bp.get_competitions = AsyncMock(return_value=FAKE_COMPETITIONS)
    mock_bp.get_leaderboard = AsyncMock(return_value=FAKE_LEADERBOARD)

    await _seed_epoch(20490, miner_count=32)
    await _seed_epoch(20491, miner_count=28)
    await _seed_epoch(20492, miner_count=15)

    resp = await client.post("/api/sync/blueprint/epochs?force=true")
    assert resp.status_code == 200
    data = resp.json()

    assert data["skipped"] == 0
    assert data["updated"] == 3
    assert mock_bp.get_leaderboard.call_count == 3


@patch("app.services.epoch_service.blueprint_client")
async def test_sync_epochs_no_miner_count_not_skipped(mock_bp, client):
    """Epochs without miner_count are NOT skipped (need enrichment)."""
    mock_bp.get_competitions = AsyncMock(return_value=FAKE_COMPETITIONS[:1])
    mock_bp.get_leaderboard = AsyncMock(return_value=FAKE_LEADERBOARD)

    await _seed_epoch(20490, miner_count=0)

    resp = await client.post("/api/sync/blueprint/epochs?force=false")
    data = resp.json()

    assert data["skipped"] == 0
    assert data["updated"] == 1
    assert mock_bp.get_leaderboard.call_count == 1


# ── Router: force parameter ─────────────────────────────────


async def test_sync_endpoints_accept_force_param(client):
    """All sync endpoints accept the force query parameter."""
    with patch("app.services.epoch_service.blueprint_client") as mock_bp:
        mock_bp.get_competitions = AsyncMock(return_value=[])
        mock_bp.get_leaderboard = AsyncMock(return_value=[])

        resp = await client.post("/api/sync/blueprint/epochs?force=true")
        assert resp.status_code == 200

        resp = await client.post("/api/sync/blueprint/epochs?force=false")
        assert resp.status_code == 200


async def test_sync_default_is_incremental(client):
    """Default sync (no force param) is incremental."""
    with patch("app.services.epoch_service.blueprint_client") as mock_bp:
        mock_bp.get_competitions = AsyncMock(return_value=[])
        mock_bp.get_leaderboard = AsyncMock(return_value=[])

        resp = await client.post("/api/sync/blueprint/epochs")
        assert resp.status_code == 200
        data = resp.json()
        assert data["skipped"] == 0
        assert data["created"] == 0
