"""Tests for score calculation, self-healing, and rescore logic.

Covers:
- benchmark_service scored_iter fallback on timeout
- /detail endpoint self-healing (stale pool_avg=0 → auto-correct)
- /rescore endpoint using last scored iteration instead of iters[-1]
- Edge cases: all-zero iters, single iter, no iters, normal completion
"""

import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from app.config import settings
from app.models.benchmark import BenchmarkRun, RunStatus
from app.models.instance import Instance, InstanceStatus


# ─── Helpers ────────────────────────────────────────────────────────

def make_iteration(
    iteration: int,
    pool_avg: float = 0.0,
    pool_max: float = 0.0,
    mol_generated: int = 100,
    mol_seen_before: int = 0,
    duration_s: float = 30.0,
    gen_time_s: float = 10.0,
    score_time_s: float = 15.0,
    pool_entropy: float = 1.0,
    total_time_s: float = 60.0,
):
    return {
        "iteration": iteration,
        "pool_avg": pool_avg,
        "pool_max": pool_max,
        "mol_generated": mol_generated,
        "mol_seen_before": mol_seen_before,
        "duration_s": duration_s,
        "gen_time_s": gen_time_s,
        "score_time_s": score_time_s,
        "pool_entropy": pool_entropy,
        "total_time_s": total_time_s,
    }


ITERS_WITH_TRAILING_ZEROS = [
    make_iteration(1, pool_avg=0.8, pool_max=0.9, mol_generated=3200),
    make_iteration(2, pool_avg=0.9, pool_max=1.0, mol_generated=800),
    make_iteration(3, pool_avg=1.0, pool_max=1.1, mol_generated=750),
    make_iteration(4, pool_avg=1.2637, pool_max=1.2857, mol_generated=700),
    make_iteration(5, pool_avg=0.0, pool_max=0.0, mol_generated=0),  # timeout
]

ITERS_ALL_SCORED = [
    make_iteration(1, pool_avg=0.8, pool_max=0.9, mol_generated=3200),
    make_iteration(2, pool_avg=0.9, pool_max=1.0, mol_generated=800),
    make_iteration(3, pool_avg=1.0, pool_max=1.1, mol_generated=750),
]

ITERS_ALL_ZERO = [
    make_iteration(1, pool_avg=0.0, pool_max=0.0, mol_generated=0),
    make_iteration(2, pool_avg=0.0, pool_max=0.0, mol_generated=0),
]

ITERS_SINGLE_SCORED = [
    make_iteration(1, pool_avg=0.5, pool_max=0.6, mol_generated=3200),
]

MOCK_DETAIL_BASE = {
    "iterations": [],
    "warnings": 0,
    "errors": 0,
    "issues": [],
    "result": {},
    "log_dir": "/tmp/logs",
}


async def _seed_run(db_session, pool_avg=0.0, pool_max=0.0, score=0.0, epoch=20494, status=RunStatus.COMPLETED):
    """Create instance + benchmark run in DB."""
    instance = Instance(
        ip="10.0.0.1", name="test-gpu", status=InstanceStatus.ACTIVE, provider="manual"
    )
    db_session.add(instance)
    await db_session.flush()

    run = BenchmarkRun(
        instance_id=instance.id,
        epoch_number=epoch,
        status=status,
        pool_avg=pool_avg,
        pool_max=pool_max,
        score=score,
        started_at=datetime.now(timezone.utc),
    )
    db_session.add(run)
    await db_session.commit()
    await db_session.refresh(run)
    return run


def _setup_run_log_dir(tmp_dir: Path, run_id: int):
    """Create a fake per-run log dir with a dummy log.txt so the endpoint finds it."""
    run_dir = tmp_dir / "runs" / f"run_{run_id}"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "log.txt").write_text("dummy log for testing", encoding="utf-8")
    return run_dir


# ─── Self-Healing Tests (GET /detail) ──────────────────────────────

class TestDetailSelfHealing:
    """Tests for the self-healing mechanism in the detail endpoint."""

    @pytest.mark.asyncio
    async def test_self_heals_stale_zero_score(self, client, db_session, monkeypatch):
        """When pool_avg=0 but iterations have real scores, detail endpoint auto-fixes the DB."""
        run = await _seed_run(db_session, pool_avg=0.0, pool_max=0.0, score=0.0)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            monkeypatch.setattr(settings, "data_dir", tmp_path)
            _setup_run_log_dir(tmp_path, run.id)

            mock_detail = {**MOCK_DETAIL_BASE, "iterations": ITERS_WITH_TRAILING_ZEROS}
            with patch("app.routers.benchmarks.log_parser") as mock_lp:
                mock_lp.get_detail_by_dir.return_value = mock_detail
                resp = await client.get(f"/api/benchmarks/{run.id}/detail")

        assert resp.status_code == 200
        data = resp.json()
        # Self-healing should have updated pool_avg to last scored iter (iter 4)
        assert data["run"]["pool_avg"] == pytest.approx(1.2637)
        assert data["run"]["pool_max"] == pytest.approx(1.2857)
        assert data["run"]["score"] == pytest.approx(1.2637)

    @pytest.mark.asyncio
    async def test_self_heals_persists_to_db(self, client, db_session, monkeypatch):
        """After self-healing via detail, the list endpoint also returns the corrected score."""
        run = await _seed_run(db_session, pool_avg=0.0, pool_max=0.0, score=0.0)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            monkeypatch.setattr(settings, "data_dir", tmp_path)
            _setup_run_log_dir(tmp_path, run.id)

            mock_detail = {**MOCK_DETAIL_BASE, "iterations": ITERS_WITH_TRAILING_ZEROS}
            with patch("app.routers.benchmarks.log_parser") as mock_lp:
                mock_lp.get_detail_by_dir.return_value = mock_detail
                # First call triggers self-healing
                await client.get(f"/api/benchmarks/{run.id}/detail")

        # List endpoint (no mock needed — just DB read)
        list_resp = await client.get("/api/benchmarks/")
        list_runs = list_resp.json()["runs"]
        healed_run = next(r for r in list_runs if r["id"] == run.id)
        assert healed_run["pool_avg"] == pytest.approx(1.2637)
        assert healed_run["score"] == pytest.approx(1.2637)

    @pytest.mark.asyncio
    async def test_no_self_heal_when_score_already_set(self, client, db_session, monkeypatch):
        """If pool_avg > 0, self-healing should NOT trigger."""
        run = await _seed_run(db_session, pool_avg=1.5, pool_max=1.6, score=1.5)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            monkeypatch.setattr(settings, "data_dir", tmp_path)
            _setup_run_log_dir(tmp_path, run.id)

            mock_detail = {**MOCK_DETAIL_BASE, "iterations": ITERS_ALL_SCORED}
            with patch("app.routers.benchmarks.log_parser") as mock_lp:
                mock_lp.get_detail_by_dir.return_value = mock_detail
                resp = await client.get(f"/api/benchmarks/{run.id}/detail")

        assert resp.status_code == 200
        data = resp.json()
        # Should remain unchanged
        assert data["run"]["pool_avg"] == pytest.approx(1.5)
        assert data["run"]["pool_max"] == pytest.approx(1.6)

    @pytest.mark.asyncio
    async def test_no_self_heal_when_all_iters_zero(self, client, db_session, monkeypatch):
        """If all iterations have zero scores, self-healing should NOT produce a false positive."""
        run = await _seed_run(db_session, pool_avg=0.0, pool_max=0.0, score=0.0)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            monkeypatch.setattr(settings, "data_dir", tmp_path)
            _setup_run_log_dir(tmp_path, run.id)

            mock_detail = {**MOCK_DETAIL_BASE, "iterations": ITERS_ALL_ZERO}
            with patch("app.routers.benchmarks.log_parser") as mock_lp:
                mock_lp.get_detail_by_dir.return_value = mock_detail
                resp = await client.get(f"/api/benchmarks/{run.id}/detail")

        assert resp.status_code == 200
        data = resp.json()
        # Should remain zero — no scored iteration found
        assert data["run"]["pool_avg"] == 0.0
        assert data["run"]["pool_max"] == 0.0

    @pytest.mark.asyncio
    async def test_no_self_heal_when_no_iterations(self, client, db_session, monkeypatch):
        """If no iterations at all, self-healing should not crash."""
        run = await _seed_run(db_session, pool_avg=0.0, pool_max=0.0, score=0.0)

        # No per-run dir → endpoint returns empty detail, no crash
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            monkeypatch.setattr(settings, "data_dir", tmp_path)
            # Intentionally NOT creating per-run dir → empty iterations

            resp = await client.get(f"/api/benchmarks/{run.id}/detail")

        assert resp.status_code == 200
        data = resp.json()
        assert data["run"]["pool_avg"] == 0.0

    @pytest.mark.asyncio
    async def test_self_heal_iteration_count_and_molecules(self, client, db_session, monkeypatch):
        """Self-healing should also fix iteration_count and molecules_processed."""
        run = await _seed_run(db_session, pool_avg=0.0, pool_max=0.0, score=0.0)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            monkeypatch.setattr(settings, "data_dir", tmp_path)
            _setup_run_log_dir(tmp_path, run.id)

            mock_detail = {**MOCK_DETAIL_BASE, "iterations": ITERS_WITH_TRAILING_ZEROS}
            with patch("app.routers.benchmarks.log_parser") as mock_lp:
                mock_lp.get_detail_by_dir.return_value = mock_detail
                resp = await client.get(f"/api/benchmarks/{run.id}/detail")

        data = resp.json()
        # 5 iterations total (including the zero one)
        assert data["run"]["iteration_count"] == 5
        # Total molecules: 3200 + 800 + 750 + 700 + 0 = 5450
        assert data["run"]["molecules_processed"] == 5450


# ─── Rescore Tests (POST /rescore) ─────────────────────────────────

class TestRescoreEndpoint:
    """Tests for POST /{run_id}/rescore using last scored iteration."""

    @pytest.mark.asyncio
    async def test_rescore_uses_last_scored_not_last_iter(self, client, db_session, monkeypatch):
        """Rescore should find the last scored iteration, not iters[-1]."""
        run = await _seed_run(db_session, pool_avg=0.0, epoch=30000)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            monkeypatch.setattr(settings, "data_dir", tmp_path)
            _setup_run_log_dir(tmp_path, run.id)

            mock_detail = {**MOCK_DETAIL_BASE, "iterations": ITERS_WITH_TRAILING_ZEROS}
            with patch("app.routers.benchmarks.log_parser") as mock_lp:
                mock_lp.get_detail_by_dir.return_value = mock_detail
                resp = await client.post(f"/api/benchmarks/{run.id}/rescore")

        assert resp.status_code == 200
        data = resp.json()
        assert data["pool_avg"] == pytest.approx(1.2637)
        assert data["pool_max"] == pytest.approx(1.2857)
        assert data["iteration_count"] == 5
        assert data["molecules_processed"] == 5450

    @pytest.mark.asyncio
    async def test_rescore_normal_completion(self, client, db_session, monkeypatch):
        """With all iterations scored, rescore picks the last one correctly."""
        run = await _seed_run(db_session, pool_avg=0.0, epoch=30001)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            monkeypatch.setattr(settings, "data_dir", tmp_path)
            _setup_run_log_dir(tmp_path, run.id)

            mock_detail = {**MOCK_DETAIL_BASE, "iterations": ITERS_ALL_SCORED}
            with patch("app.routers.benchmarks.log_parser") as mock_lp:
                mock_lp.get_detail_by_dir.return_value = mock_detail
                resp = await client.post(f"/api/benchmarks/{run.id}/rescore")

        assert resp.status_code == 200
        data = resp.json()
        assert data["pool_avg"] == pytest.approx(1.0)
        assert data["pool_max"] == pytest.approx(1.1)
        assert data["iteration_count"] == 3
        assert data["molecules_processed"] == 4750  # 3200 + 800 + 750

    @pytest.mark.asyncio
    async def test_rescore_all_zero_leaves_score_unchanged(self, client, db_session, monkeypatch):
        """If all iterations are zero, rescore should not set a false score."""
        run = await _seed_run(db_session, pool_avg=0.0, epoch=30002)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            monkeypatch.setattr(settings, "data_dir", tmp_path)
            _setup_run_log_dir(tmp_path, run.id)

            mock_detail = {**MOCK_DETAIL_BASE, "iterations": ITERS_ALL_ZERO}
            with patch("app.routers.benchmarks.log_parser") as mock_lp:
                mock_lp.get_detail_by_dir.return_value = mock_detail
                resp = await client.post(f"/api/benchmarks/{run.id}/rescore")

        assert resp.status_code == 200
        data = resp.json()
        # No scored iteration found → score stays 0 (or whatever it was)
        assert data["pool_avg"] == 0.0

    @pytest.mark.asyncio
    async def test_rescore_single_iteration(self, client, db_session, monkeypatch):
        """With a single scored iteration, rescore picks it correctly."""
        run = await _seed_run(db_session, pool_avg=0.0, epoch=30003)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            monkeypatch.setattr(settings, "data_dir", tmp_path)
            _setup_run_log_dir(tmp_path, run.id)

            mock_detail = {**MOCK_DETAIL_BASE, "iterations": ITERS_SINGLE_SCORED}
            with patch("app.routers.benchmarks.log_parser") as mock_lp:
                mock_lp.get_detail_by_dir.return_value = mock_detail
                resp = await client.post(f"/api/benchmarks/{run.id}/rescore")

        assert resp.status_code == 200
        data = resp.json()
        assert data["pool_avg"] == pytest.approx(0.5)
        assert data["pool_max"] == pytest.approx(0.6)

    @pytest.mark.asyncio
    async def test_rescore_fixes_stuck_status(self, client, db_session, monkeypatch):
        """Rescore should also mark stuck SCORING runs as COMPLETED."""
        run = await _seed_run(db_session, pool_avg=0.0, epoch=30004, status=RunStatus.SCORING)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            monkeypatch.setattr(settings, "data_dir", tmp_path)
            _setup_run_log_dir(tmp_path, run.id)

            mock_detail = {**MOCK_DETAIL_BASE, "iterations": ITERS_ALL_SCORED}
            with patch("app.routers.benchmarks.log_parser") as mock_lp:
                mock_lp.get_detail_by_dir.return_value = mock_detail
                resp = await client.post(f"/api/benchmarks/{run.id}/rescore")

        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "completed"

    @pytest.mark.asyncio
    async def test_rescore_rejects_pre_fix_run(self, client, db_session, monkeypatch):
        """Rescore should reject runs without per-run log dirs."""
        run = await _seed_run(db_session, pool_avg=0.0, epoch=30005)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            monkeypatch.setattr(settings, "data_dir", tmp_path)
            # Intentionally NOT creating per-run dir
            resp = await client.post(f"/api/benchmarks/{run.id}/rescore")

        assert resp.status_code == 400


# ─── Source of Truth / Semantics Tests ─────────────────────────────

class TestScoreSourceOfTruth:
    """Verify that the score 'source of truth' chain is consistent:
    log_parser → iterations → backend score extraction → DB → API → frontend.
    """

    @pytest.mark.asyncio
    async def test_detail_iterations_match_self_healed_score(self, client, db_session, monkeypatch):
        """The score in 'run' should match the last scored iteration in 'iterations'."""
        run = await _seed_run(db_session, pool_avg=0.0)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            monkeypatch.setattr(settings, "data_dir", tmp_path)
            _setup_run_log_dir(tmp_path, run.id)

            mock_detail = {**MOCK_DETAIL_BASE, "iterations": ITERS_WITH_TRAILING_ZEROS}
            with patch("app.routers.benchmarks.log_parser") as mock_lp:
                mock_lp.get_detail_by_dir.return_value = mock_detail
                resp = await client.get(f"/api/benchmarks/{run.id}/detail")

        data = resp.json()
        iters = data["iterations"]

        # Find last scored iteration from API response
        scored = [it for it in iters if it["pool_avg"] > 0 or it["pool_max"] > 0]
        assert len(scored) > 0, "Should have at least one scored iteration"
        last_scored = scored[-1]

        # Must match the run-level score
        assert data["run"]["pool_avg"] == pytest.approx(last_scored["pool_avg"])
        assert data["run"]["pool_max"] == pytest.approx(last_scored["pool_max"])

    @pytest.mark.asyncio
    async def test_list_and_detail_scores_agree(self, client, db_session, monkeypatch):
        """After self-healing, GET /benchmarks/ and GET /benchmarks/{id}/detail must agree."""
        run = await _seed_run(db_session, pool_avg=0.0)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            monkeypatch.setattr(settings, "data_dir", tmp_path)
            _setup_run_log_dir(tmp_path, run.id)

            mock_detail = {**MOCK_DETAIL_BASE, "iterations": ITERS_WITH_TRAILING_ZEROS}
            with patch("app.routers.benchmarks.log_parser") as mock_lp:
                mock_lp.get_detail_by_dir.return_value = mock_detail
                # Trigger healing
                detail_resp = await client.get(f"/api/benchmarks/{run.id}/detail")

        detail_score = detail_resp.json()["run"]["pool_avg"]

        list_resp = await client.get("/api/benchmarks/")
        list_run = next(r for r in list_resp.json()["runs"] if r["id"] == run.id)

        assert list_run["pool_avg"] == pytest.approx(detail_score)
        assert list_run["score"] == pytest.approx(detail_score)

    @pytest.mark.asyncio
    async def test_rescore_and_detail_agree(self, client, db_session, monkeypatch):
        """POST /rescore and GET /detail should produce the same final score."""
        run = await _seed_run(db_session, pool_avg=0.0, epoch=40000)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            monkeypatch.setattr(settings, "data_dir", tmp_path)
            _setup_run_log_dir(tmp_path, run.id)

            mock_detail = {**MOCK_DETAIL_BASE, "iterations": ITERS_WITH_TRAILING_ZEROS}
            with patch("app.routers.benchmarks.log_parser") as mock_lp:
                mock_lp.get_detail_by_dir.return_value = mock_detail
                rescore_resp = await client.post(f"/api/benchmarks/{run.id}/rescore")
                detail_resp = await client.get(f"/api/benchmarks/{run.id}/detail")

        assert rescore_resp.json()["pool_avg"] == detail_resp.json()["run"]["pool_avg"]
        assert rescore_resp.json()["pool_max"] == detail_resp.json()["run"]["pool_max"]


# ─── Duplicate Logic Analysis Tests ────────────────────────────────

class TestDuplicateFilteringConsistency:
    """Verify that the 'trailing zero' filtering in detail and rescore
    endpoints produce equivalent results for the same input data."""

    @pytest.mark.asyncio
    async def test_trailing_zeros_skipped_equivalently(self, client, db_session, monkeypatch):
        """Both /rescore and /detail should resolve to the same scored iteration."""
        run_a = await _seed_run(db_session, pool_avg=0.0, epoch=50000)
        run_b = await _seed_run(db_session, pool_avg=0.0, epoch=50001)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            monkeypatch.setattr(settings, "data_dir", tmp_path)
            _setup_run_log_dir(tmp_path, run_a.id)
            _setup_run_log_dir(tmp_path, run_b.id)

            mock_detail = {**MOCK_DETAIL_BASE, "iterations": ITERS_WITH_TRAILING_ZEROS}
            with patch("app.routers.benchmarks.log_parser") as mock_lp:
                mock_lp.get_detail_by_dir.return_value = mock_detail

                detail_resp = await client.get(f"/api/benchmarks/{run_a.id}/detail")
                rescore_resp = await client.post(f"/api/benchmarks/{run_b.id}/rescore")

        assert detail_resp.json()["run"]["pool_avg"] == rescore_resp.json()["pool_avg"]
        assert detail_resp.json()["run"]["pool_max"] == rescore_resp.json()["pool_max"]

