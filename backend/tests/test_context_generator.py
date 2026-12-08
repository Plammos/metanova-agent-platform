import pytest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from app.services.context_generator import (
    ContextGenerator, PRE_ANALYSIS_LINE_BUDGET,
    evaluate_predicate,
)


@pytest.fixture
def generator(tmp_path):
    return ContextGenerator(
        pre_analysis_path=tmp_path / "pre-analysis.md",
    )


def _make_mock_session_ctx():
    """Return a mock async context manager for async_session()."""
    mock_db = AsyncMock()
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=mock_db)
    ctx.__aexit__ = AsyncMock(return_value=None)
    return ctx


async def test_pre_analysis_created(generator):
    with patch("app.services.context_generator.async_session", return_value=_make_mock_session_ctx()), \
         patch.object(generator, "_fetch_patterns", AsyncMock(return_value=[])), \
         patch.object(generator, "_fetch_hypotheses", AsyncMock(return_value=[])), \
         patch.object(generator, "_resolve_pending_hypotheses", AsyncMock(return_value=None)):
        await generator.generate(run_id=42)
    assert generator.pre_analysis_path.exists()


async def test_pre_analysis_bounded(generator):
    with patch("app.services.context_generator.async_session", return_value=_make_mock_session_ctx()), \
         patch.object(generator, "_fetch_patterns", AsyncMock(return_value=[])), \
         patch.object(generator, "_fetch_hypotheses", AsyncMock(return_value=[])), \
         patch.object(generator, "_resolve_pending_hypotheses", AsyncMock(return_value=None)):
        await generator.generate(run_id=42)
    lines = generator.pre_analysis_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) <= PRE_ANALYSIS_LINE_BUDGET


# ── evaluate_predicate ─────────────────────────────────────────────────────────

def test_predicate_validated():
    pred = {
        "if_clause":   {"metric": "exploit_roi",      "op": ">", "value": 0},
        "then_clause": {"metric": "convergence_speed", "op": "<", "value": 35},
    }
    assert evaluate_predicate(pred, {"exploit_roi": 0.005, "convergence_speed": 28}) == "VALIDATED"


def test_predicate_refuted():
    pred = {
        "if_clause":   {"metric": "exploit_roi",      "op": ">", "value": 0},
        "then_clause": {"metric": "convergence_speed", "op": "<", "value": 35},
    }
    assert evaluate_predicate(pred, {"exploit_roi": 0.005, "convergence_speed": 50}) == "REFUTED"


def test_predicate_pending_antecedent_false():
    pred = {
        "if_clause":   {"metric": "exploit_roi",      "op": ">", "value": 0},
        "then_clause": {"metric": "convergence_speed", "op": "<", "value": 35},
    }
    assert evaluate_predicate(pred, {"exploit_roi": 0.0, "convergence_speed": 28}) == "PENDING"


def test_predicate_pending_metric_none():
    pred = {
        "if_clause":   {"metric": "exploit_roi",      "op": ">", "value": 0},
        "then_clause": {"metric": "convergence_speed", "op": "<", "value": 35},
    }
    assert evaluate_predicate(pred, {"exploit_roi": None, "convergence_speed": 28}) == "PENDING"
