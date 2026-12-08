"""Tests for skill_eval fields in the PATCH /analysis-result endpoint."""

import json

import pytest
from sqlalchemy import select

from app.models.benchmark import BenchmarkRun, RunStatus
from app.models.instance import Instance, InstanceStatus


@pytest.fixture
async def seeded_run_id(db_session):
    """Create an Instance + BenchmarkRun and return the run ID."""
    instance = Instance(
        shade_id="test-shade-001",
        name="test-instance",
        ip="1.2.3.4",
        gpu_type="RTX_4090",
        status=InstanceStatus.ACTIVE,
        hourly_cost=0.50,
        provider="shadeform",
    )
    db_session.add(instance)
    await db_session.flush()

    run = BenchmarkRun(
        instance_id=instance.id,
        epoch_number=99999,
        status=RunStatus.COMPLETED,
        pool_avg=2.85,
        pool_max=3.02,
        kpis_json=json.dumps({
            "mol_per_min": 120.5,
            "stagnation_ratio": 0.25,
        }),
    )
    db_session.add(run)
    await db_session.commit()
    return run.id


async def test_patch_analysis_result_with_skill_eval(client, seeded_run_id):
    """PATCH with all skill_eval fields stores them in kpis_json['skill_eval']."""
    resp = await client.patch(
        f"/api/benchmarks/{seeded_run_id}/analysis-result",
        json={
            "run_classification": "STRONG",
            "decision": "PROMOTE",
            "decision_confidence": 85,
            "ceiling_type": "scoring_ceiling",
            "anomalies_detected": ["AC1_stagnation", "AC7_antitarget_drag"],
            "top_proposal_mutation_type": "TWEAK",
            "top_proposal_summary": "Increase elite_frac to 0.80",
            "prediction_binary": True,
            "prediction_confidence": 0.72,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["status"] == "ok"

    # Verify stored in DB
    resp2 = await client.get(f"/api/benchmarks/{seeded_run_id}")
    assert resp2.status_code == 200
    run_data = resp2.json()

    # Core analysis fields
    assert run_data["run_classification"] == "STRONG"
    assert run_data["decision"] == "PROMOTE"
    assert run_data["decision_confidence"] == 85

    # skill_eval stored inside kpis_json
    kpis = run_data["kpis_json"]
    assert kpis is not None
    assert "skill_eval" in kpis
    se = kpis["skill_eval"]
    assert se["anomalies_detected"] == ["AC1_stagnation", "AC7_antitarget_drag"]
    assert se["top_proposal_mutation_type"] == "TWEAK"
    assert se["top_proposal_summary"] == "Increase elite_frac to 0.80"
    assert se["prediction_binary"] is True
    assert se["prediction_confidence"] == 0.72


async def test_patch_analysis_result_without_skill_eval(client, seeded_run_id):
    """PATCH without skill_eval fields still works (backward compatible)."""
    resp = await client.patch(
        f"/api/benchmarks/{seeded_run_id}/analysis-result",
        json={
            "run_classification": "WEAK",
            "decision": "RETIRE",
            "decision_confidence": 90,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"

    # Verify analysis fields stored
    resp2 = await client.get(f"/api/benchmarks/{seeded_run_id}")
    run_data = resp2.json()
    assert run_data["run_classification"] == "WEAK"
    assert run_data["decision"] == "RETIRE"

    # kpis_json should still have original data, no skill_eval key
    kpis = run_data["kpis_json"]
    assert kpis is not None
    assert "mol_per_min" in kpis  # original data preserved
    assert "skill_eval" not in kpis


async def test_patch_preserves_existing_kpis(client, seeded_run_id):
    """PATCH with skill_eval doesn't overwrite existing kpis_json data."""
    resp = await client.patch(
        f"/api/benchmarks/{seeded_run_id}/analysis-result",
        json={
            "run_classification": "MODERATE",
            "decision": "ITERATE",
            "decision_confidence": 60,
            "anomalies_detected": ["AC3_dup_explosion"],
            "prediction_binary": False,
            "prediction_confidence": 0.45,
        },
    )
    assert resp.status_code == 200

    # Verify BOTH original KPIs and skill_eval coexist
    resp2 = await client.get(f"/api/benchmarks/{seeded_run_id}")
    run_data = resp2.json()
    kpis = run_data["kpis_json"]
    assert kpis is not None

    # Original KPIs preserved
    assert kpis["mol_per_min"] == 120.5
    assert kpis["stagnation_ratio"] == 0.25

    # skill_eval added
    assert "skill_eval" in kpis
    se = kpis["skill_eval"]
    assert se["anomalies_detected"] == ["AC3_dup_explosion"]
    assert se["prediction_binary"] is False
    assert se["prediction_confidence"] == 0.45
