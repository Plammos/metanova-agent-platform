"""Tests for kpi_engine.py — standalone KPI computation."""

import json
import pytest

from app.services.kpi_engine import compute_run_kpis, compute_epoch_agnostic


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _v_series_iters(n=3):
    """Generate basic V-series iterations."""
    return [
        {
            "pool_max": 2.5 + i * 0.2,
            "pool_avg": 2.3 + i * 0.15,
            "mol_generated": 500,
            "mode": ["GA", "SYNTHON", "EXPLOIT"][i % 3],
            "pool_max_delta": 0.2 if i > 0 else 0.0,
            "exploit_yield": 0.8 if "EXPLOIT" == ["GA", "SYNTHON", "EXPLOIT"][i % 3] else None,
            "dup_ratio": 0.1 + i * 0.05,
            "mutation_prob": 0.25 - i * 0.02,
            "elite_frac": 0.7,
            "duration_s": 15.0,
            "gen_time_s": 3.0,
            "score_time_s": 10.0,
            "scaffold_diversity": 80 + i * 5,
        }
        for i in range(n)
    ]


def _b_series_iters():
    """Generate B-series iterations with FILTER/SURROGATE/DIVERSIFY modes."""
    return [
        {
            "pool_max": 1.0, "pool_avg": 0.8, "mol_generated": 300,
            "mode": "FILTER", "pool_max_delta": 0.1,
            "budget_util": 0.3, "surrogate_r2": None,
            "pool_entropy": 0.5, "duration_s": 12.0,
        },
        {
            "pool_max": 1.2, "pool_avg": 1.0, "mol_generated": 400,
            "mode": "SURROGATE_GUIDED", "pool_max_delta": 0.2,
            "budget_util": 0.6, "surrogate_r2": 0.85,
            "pool_entropy": 0.45, "duration_s": 14.0,
        },
        {
            "pool_max": 1.3, "pool_avg": 1.1, "mol_generated": 200,
            "mode": "DIVERSIFY", "pool_max_delta": 0.0,
            "budget_util": 0.9, "surrogate_r2": 0.88,
            "pool_entropy": 0.6, "duration_s": 10.0,
        },
    ]


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestEmptyIterations:
    def test_returns_minimal_dict(self):
        result = compute_run_kpis([])
        assert result["pool_max"] is None
        assert result["pool_avg"] is None
        assert result["iteration_count"] == 0
        assert result["total_molecules"] == 0
        assert result["duracao_min"] is None

    def test_epoch_agnostic_empty(self):
        ea = compute_epoch_agnostic([])
        assert ea == {}


class TestSingleIteration:
    def test_single_iter_basic(self):
        iters = [{"pool_max": 2.5, "pool_avg": 2.3, "mol_generated": 500,
                   "mode": "GA", "pool_max_delta": 0.0, "duration_s": 15.0}]
        result = compute_run_kpis(iters)
        assert result["pool_max"] == 2.5
        assert result["pool_avg"] == 2.3
        assert result["iteration_count"] == 1
        assert result["total_molecules"] == 500
        # score_gain_per_min needs >= 4 iters
        assert result["score_gain_per_min"] is None

    def test_single_iter_stagnation_run(self):
        iters = [{"pool_max": 2.5, "pool_max_delta": 0.0, "mode": "GA"}]
        result = compute_run_kpis(iters)
        assert result["pool_max_stagnation_run"] == 1


class TestVSeriesKPIs:
    def test_base_kpis(self):
        iters = _v_series_iters(5)
        result = compute_run_kpis(iters, duration_min=1.25)

        assert result["pool_max"] == iters[-1]["pool_max"]
        assert result["pool_avg"] == iters[-1]["pool_avg"]
        assert result["iteration_count"] == 5
        assert result["total_molecules"] == 2500
        assert result["duracao_min"] == 1.2  # rounded

    def test_exploit_yield_max(self):
        iters = _v_series_iters(6)
        result = compute_run_kpis(iters)
        # EXPLOIT iters at index 2, 5 — exploit_yield=0.8
        assert result["exploit_yield_max"] == 0.8

    def test_synthon_pct(self):
        iters = _v_series_iters(6)
        result = compute_run_kpis(iters)
        # SYNTHON at index 1, 4 => 2/6
        assert result["synthon_pct"] == round(2 / 6, 3)

    def test_exploit_roi(self):
        iters = _v_series_iters(6)
        result = compute_run_kpis(iters)
        # EXPLOIT iters have pool_max_delta=0.2 (indices 2, 5)
        assert result["exploit_roi"] == 0.2

    def test_mol_per_min(self):
        iters = _v_series_iters(3)
        result = compute_run_kpis(iters, duration_min=5.0)
        # 1500 mol / 5 min = 300
        assert result["mol_per_min"] == 300.0

    def test_timing_kpis(self):
        iters = _v_series_iters(3)
        result = compute_run_kpis(iters)
        assert result["gen_time_avg"] == 3.0
        assert result["score_time_avg"] == 10.0
        # overhead: (15 - 3 - 10) / 15 * 100 = 13.33%
        assert abs(result["overhead_pct"] - 13.3) < 0.2
        # score dominance: 10/15 * 100 = 66.7%
        assert abs(result["score_dominance_pct"] - 66.7) < 0.2

    def test_pool_homogenization(self):
        iters = _v_series_iters(3)
        result = compute_run_kpis(iters)
        expected = round(iters[-1]["pool_avg"] / iters[-1]["pool_max"], 4)
        assert result["pool_homogenization"] == expected

    def test_mutation_prob_and_elite_frac(self):
        iters = _v_series_iters(3)
        result = compute_run_kpis(iters)
        assert result["mutation_prob_final"] is not None
        assert result["elite_frac_final"] == 0.7
        assert result["mutation_prob_range"] is not None

    def test_scaffold_diversity(self):
        iters = _v_series_iters(3)
        result = compute_run_kpis(iters)
        assert result["scaffold_diversity_final"] == 90  # 80 + 2*5
        assert result["scaffold_diversity_delta"] == 10  # 90 - 80

    def test_stagnation_run(self):
        iters = [
            {"pool_max_delta": 0.1, "mode": "GA"},
            {"pool_max_delta": 0.0, "mode": "GA"},
            {"pool_max_delta": 0.0, "mode": "GA"},
            {"pool_max_delta": 0.0, "mode": "GA"},
            {"pool_max_delta": 0.1, "mode": "GA"},
        ]
        result = compute_run_kpis(iters)
        assert result["pool_max_stagnation_run"] == 3

    def test_duracao_from_duration_s_fallback(self):
        iters = _v_series_iters(3)  # each has duration_s=15
        result = compute_run_kpis(iters)  # no duration_min
        # 3 * 15s = 45s = 0.75 min
        assert result["duracao_min"] == 0.8  # 0.75 rounded to 0.8


class TestScoreDecomposition:
    def test_target_antitarget(self):
        iters = [
            {"pool_max": 3.0, "pool_avg": 2.8, "mode": "GA",
             "target_avg": 3.85, "antitarget_avg": 0.78},
            {"pool_max": 3.1, "pool_avg": 2.9, "mode": "EXPLOIT",
             "target_avg": 3.90, "antitarget_avg": 0.75},
        ]
        result = compute_run_kpis(iters)
        assert result["target_avg_final"] == 3.90
        assert result["antitarget_avg_final"] == 0.75
        assert result["target_antitarget_ratio"] == round(3.90 / 0.75, 3)

    def test_missing_antitarget(self):
        iters = [{"pool_max": 3.0, "mode": "GA", "target_avg": 3.85}]
        result = compute_run_kpis(iters)
        assert result.get("target_antitarget_ratio") is None


class TestBSeriesKPIs:
    def test_detects_b_series(self):
        iters = _b_series_iters()
        result = compute_run_kpis(iters)
        # B-series should have budget_util_final, surrogate_r2_peak
        assert result["budget_util_final"] == 0.9
        assert result["surrogate_r2_peak"] == 0.88

    def test_surrogate_pct(self):
        iters = _b_series_iters()
        result = compute_run_kpis(iters)
        # 1 out of 3 has SURROGATE in mode
        assert result["surrogate_pct"] == round(1 / 3, 3)

    def test_no_v_series_kpis_in_b(self):
        iters = _b_series_iters()
        result = compute_run_kpis(iters)
        # V-series KPIs should not be present
        assert "exploit_yield_max" not in result
        assert "synthon_pct" not in result

    def test_entropy_delta_diversify(self):
        iters = _b_series_iters()
        result = compute_run_kpis(iters)
        # SURROGATE last entropy=0.45, DIVERSIFY last entropy=0.6
        assert result["entropy_delta_diversify"] == round(0.6 - 0.45, 6)

    def test_total_molecules_uses_mol_scored(self):
        """B-series should prefer mol_scored if present."""
        iters = [
            {"mode": "FILTER", "mol_generated": 1000, "mol_scored": 200},
            {"mode": "SURROGATE", "mol_generated": 800, "mol_scored": 150},
        ]
        result = compute_run_kpis(iters)
        assert result["total_molecules"] == 350  # mol_scored


class TestExtraMetrics:
    def test_anti_w_from_extra_metrics(self):
        iters = [
            {"mode": "GA", "extra_metrics": json.dumps({"anti_w": 0.45})},
            {"mode": "GA", "extra_metrics": json.dumps({"anti_w": 0.52})},
        ]
        result = compute_run_kpis(iters)
        assert result["anti_w_final"] == round(0.52, 6)

    def test_n_niches_from_extra_metrics(self):
        iters = [
            {"mode": "GA", "extra_metrics": {"n_niches": 5}},
            {"mode": "GA", "extra_metrics": {"n_niches": 8}},
        ]
        result = compute_run_kpis(iters)
        assert result["n_niches_final"] == 8

    def test_dja_ratio_from_extra_metrics(self):
        iters = [
            {"mode": "GA", "extra_metrics": json.dumps({"dja_ratio": 0.65})},
        ]
        result = compute_run_kpis(iters)
        assert result["dja_ratio_final"] == 0.65

    def test_pop_ratio_from_fp_extra(self):
        iters = [
            {"mode": "GA", "fp_extra": json.dumps({"pop_a": 60, "pop_b": 40})},
        ]
        result = compute_run_kpis(iters)
        assert result["pop_ratio_final"] == 0.6

    def test_tail_mode_pct(self):
        iters = [
            {"mode": "GA", "extra_metrics": json.dumps({"tail_mode": 0})},
            {"mode": "GA", "extra_metrics": json.dumps({"tail_mode": 1})},
            {"mode": "GA", "extra_metrics": json.dumps({"tail_mode": 1})},
        ]
        result = compute_run_kpis(iters)
        assert result["tail_mode_pct"] == round(2 / 3, 3)


class TestMissingFields:
    def test_missing_exploit_yield(self):
        """V-series without exploit_yield field should skip that KPI."""
        iters = [{"pool_max": 2.5, "mode": "GA"}]
        result = compute_run_kpis(iters)
        assert "exploit_yield_max" not in result or result.get("exploit_yield_max") is None

    def test_none_values_in_pool_max(self):
        """When pool_max/pool_avg are None, those KPIs are skipped (fields check fails)."""
        iters = [{"pool_max": None, "pool_avg": None, "mode": "GA"}]
        result = compute_run_kpis(iters)
        # Fields check skips KPIs whose required fields are all None
        assert result.get("pool_max") is None
        assert result.get("pool_avg") is None

    def test_no_timing_fields(self):
        iters = [{"pool_max": 2.5, "mode": "GA"}]
        result = compute_run_kpis(iters)
        assert result.get("gen_time_avg") is None or "gen_time_avg" not in result


class TestEpochAgnostic:
    def test_convergence_speed(self):
        # pool_avg grows: 1.0, 1.5, 2.0, 2.5, 3.0
        # 90% of final (3.0) = 2.7 => first >= 2.7 is index 4
        iters = [{"pool_avg": 1.0 + i * 0.5, "mode": "GA"} for i in range(5)]
        ea = compute_epoch_agnostic(iters)
        assert ea["convergence_speed"] == 4

    def test_stagnation_ratio(self):
        iters = [
            {"pool_max_delta": 0.1, "mode": "GA"},
            {"pool_max_delta": 0.0, "mode": "GA"},
            {"pool_max_delta": 0.0, "mode": "GA"},
            {"pool_max_delta": 0.1, "mode": "GA"},
        ]
        ea = compute_epoch_agnostic(iters)
        assert ea["stagnation_ratio"] == 0.5

    def test_dup_ratio_late(self):
        iters = [{"dup_ratio": 0.1 * i, "mode": "GA"} for i in range(10)]
        ea = compute_epoch_agnostic(iters)
        # last 5: 0.5, 0.6, 0.7, 0.8, 0.9 => mean = 0.7
        assert ea["dup_ratio_late"] == 0.7
