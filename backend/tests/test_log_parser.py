"""Tests for log_parser tqdm extraction and iteration parsing."""
import tempfile
from pathlib import Path

import pytest

from app.services.log_parser import LogParser


@pytest.fixture
def parser():
    return LogParser()


SAMPLE_LOG = """\
PyTorch configured for deterministic execution
\r  0%|          | 0/3200 [00:00<?, ?it/s]\r100%|██████████| 3200/3200 [00:07<00:00, 409.59it/s]\r
\r  0%|          | 0/25 [00:00<?, ?it/s]\r100%|██████████| 25/25 [00:20<00:00,  1.23it/s]\r
\r  0%|          | 0/25 [00:00<?, ?it/s]\r100%|██████████| 25/25 [00:14<00:00,  1.69it/s]\r
\r  0%|          | 0/25 [00:00<?, ?it/s]\r100%|██████████| 25/25 [00:14<00:00,  1.69it/s]\r
\r  0%|          | 0/800 [00:00<?, ?it/s]\r100%|██████████| 800/800 [00:01<00:00, 430.82it/s]\r
\r  0%|          | 0/7 [00:00<?, ?it/s]\r100%|██████████| 7/7 [00:04<00:00,  1.40it/s]\r
\r  0%|          | 0/7 [00:00<?, ?it/s]\r100%|██████████| 7/7 [00:03<00:00,  1.97it/s]\r
\r  0%|          | 0/7 [00:00<?, ?it/s]\r100%|██████████| 7/7 [00:03<00:00,  1.79it/s]\r
\x1b[34m2026-02-10 01:23:23.299\x1b[39m | \x1b[1m\x1b[33m    WARNING     \x1b[0m | [Miner] Iteration 4: 25 molecules were previously seen
\r  0%|          | 0/742 [00:00<?, ?it/s]\r100%|██████████| 742/742 [00:01<00:00, 482.65it/s]\r
\r  0%|          | 0/6 [00:00<?, ?it/s]\r100%|██████████| 6/6 [00:04<00:00,  1.30it/s]\r
\r  0%|          | 0/6 [00:00<?, ?it/s]\r100%|██████████| 6/6 [00:03<00:00,  1.68it/s]\r
\r  0%|          | 0/6 [00:00<?, ?it/s]\r100%|██████████| 6/6 [00:03<00:00,  1.67it/s]\r
\x1b[34m2026-02-10 01:23:46.369\x1b[39m | \x1b[1m\x1b[33m    WARNING     \x1b[0m | [Miner] Iteration 5: 41 molecules were previously seen
"""


class TestTqdmParsing:
    def test_parse_tqdm_time_mm_ss(self, parser):
        assert parser._parse_tqdm_time("00:07") == 7
        assert parser._parse_tqdm_time("01:30") == 90
        assert parser._parse_tqdm_time("00:00") == 0

    def test_parse_tqdm_time_h_mm_ss(self, parser):
        assert parser._parse_tqdm_time("1:05:30") == 3930

    def test_extract_tqdm_bars_finds_completed_bars(self, parser):
        bars = parser._extract_tqdm_bars(SAMPLE_LOG)
        totals = [b[0] for b in bars]
        assert 3200 in totals  # initial pool
        assert 800 in totals   # iter 4 gen
        assert 742 in totals   # iter 5 gen
        assert 7 in totals     # scoring
        assert 6 in totals     # scoring

    def test_parse_iterations_extracts_mol_generated(self, parser):
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".txt", delete=False, encoding="utf-8"
        ) as f:
            f.write(SAMPLE_LOG)
            f.flush()
            iters = parser.parse_iterations(Path(f.name))

        assert len(iters) == 2
        # Iteration 4: should get the LAST gen bar (800), not the setup bar (3200)
        it4 = iters[0]
        assert it4.iteration == 4
        assert it4.mol_generated == 800
        assert it4.gen_time_s == 1.0
        assert it4.score_time_s > 0
        assert it4.mol_seen_before == 25

        # Iteration 5
        it5 = iters[1]
        assert it5.iteration == 5
        assert it5.mol_generated == 742
        assert it5.gen_time_s == 1.0
        assert it5.mol_seen_before == 41

    def test_first_iteration_skips_setup_bars(self, parser):
        """The first chunk includes initial pool seeding (3200). Parser should use the last gen bar (800)."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".txt", delete=False, encoding="utf-8"
        ) as f:
            f.write(SAMPLE_LOG)
            f.flush()
            iters = parser.parse_iterations(Path(f.name))

        it4 = iters[0]
        # Must NOT be 3200 (setup bar)
        assert it4.mol_generated != 3200
        assert it4.mol_generated == 800

    def test_scoring_time_uses_last_3_bars(self, parser):
        """First iteration chunk has 6 scoring bars (3 setup + 3 iteration). Only last 3 should be used."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".txt", delete=False, encoding="utf-8"
        ) as f:
            f.write(SAMPLE_LOG)
            f.flush()
            iters = parser.parse_iterations(Path(f.name))

        it4 = iters[0]
        # After dedup: setup has 25/25[20s] + 25/25[14s], iter4 has 7/7[4s] + 7/7[3s]
        # Last 3 scoring bars: 25/25[14s], 7/7[4s], 7/7[3s] = 21s
        assert it4.score_time_s <= 25  # reasonable for 3 scoring phases


class TestVersionedMetrics:
    """Test that VERSIONED_METRICS_PREFIX + KV_PAIR matches V10, V26, V27, V28 lines."""

    def _parse(self, line: str) -> dict | None:
        from app.services.log_parser import VERSIONED_METRICS_PREFIX, KV_PAIR
        m = VERSIONED_METRICS_PREFIX.search(line)
        if m is None:
            return None
        kv = dict(KV_PAIR.findall(m.group(2)))
        kv["iter"] = m.group(1)
        return kv

    def test_v10_metrics_match(self):
        line = "[Miner] V10 Metrics | iter=5 mode=EXPLOIT ni=3 dup_ratio=0.720 exploit_yield=1.4801 pool_max_delta=0.0000"
        kv = self._parse(line)
        assert kv is not None
        assert kv["iter"] == "5"
        assert kv["mode"] == "EXPLOIT"
        assert kv["ni"] == "3"
        assert kv["exploit_yield"] == "1.4801"

    def test_v26_metrics_match(self):
        line = "[Miner] V26 Metrics | iter=12 mode=SYNTHON ni=0 dup_ratio=0.150 exploit_yield=0.0000 pool_max_delta=0.0312"
        kv = self._parse(line)
        assert kv is not None
        assert kv["iter"] == "12"
        assert kv["mode"] == "SYNTHON"
        assert kv["pool_max_delta"] == "0.0312"

    def test_v27_metrics_match(self):
        line = "[Miner] V10 Metrics | iter=8 mode=SYNTHON_R ni=4 dup_ratio=0.320 exploit_yield=0.5200 pool_max_delta=0.0001"
        kv = self._parse(line)
        assert kv is not None
        assert kv["iter"] == "8"
        assert kv["mode"] == "SYNTHON_R"

    def test_v28_metrics_match(self):
        """V28 has extra fields like pool_max_ni, exploitability, failure_decay, etc."""
        line = (
            "[Miner] V28 Metrics | iter=1 mode=GA ni=0 pool_max_ni=0 "
            "dup_ratio=0.000 pool_max_delta=1.7638 exploitability=0.000 "
            "exploitability_raw=0.000 failure_decay=0.00 reinforce_intensity=0.000 "
            "reinforce_floor_active=False exploit_decision=SKIP_ITERATION_TOO_EARLY "
            "exploit_zero_streak=0 elite_sig_changed=False backoff_state=0/1 "
            "quality_fast=False novelty_ratio=0.000"
        )
        kv = self._parse(line)
        assert kv is not None
        assert kv["iter"] == "1"
        assert kv["mode"] == "GA"
        assert kv["ni"] == "0"
        assert kv["pool_max_delta"] == "1.7638"
        assert kv["exploitability"] == "0.000"
        assert kv["exploit_decision"] == "SKIP_ITERATION_TOO_EARLY"

    def test_mode_with_parens_now_matches(self):
        """SYNTHON_R(0.3) now matches thanks to \\S+ in KV_PAIR (was broken with \\w+)."""
        line = "[Miner] V26 Metrics | iter=5 mode=SYNTHON_R(0.3) ni=2 dup_ratio=0.100 pool_max_delta=0.0100"
        kv = self._parse(line)
        assert kv is not None
        assert kv["mode"] == "SYNTHON_R(0.3)"

    def test_v33_pool_max_ni_parsed(self):
        """V33 adds pool_max_ni — must be captured in IterationSummary, not silently dropped."""
        import tempfile
        from pathlib import Path
        from app.services.log_parser import LogParser

        log_line = (
            "[BT-INFO] [Miner] V33 Metrics | iter=1 mode=GA ni=0 dup_ratio=0.000 "
            "pool_max_delta=0.6902 exploitability=0.000 exploitability_raw=0.000 "
            "failure_decay=0.00 reinforce_intensity=0.000 reinforce_floor_active=False "
            "exploit_decision=SKIP_ITERATION_TOO_EARLY elite_sig_changed=False "
            "backoff_state=0/1 quality_fast=False novelty_ratio=0.000 pool_max_ni=7\n"
        )
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".txt", delete=False, encoding="utf-8"
        ) as f:
            f.write(log_line)
            f.flush()
            parser = LogParser()
            iters = parser.parse_iterations(Path(f.name))

        assert len(iters) == 1
        it = iters[0]
        assert it.pool_max_ni == 7, f"Expected pool_max_ni=7, got {it.pool_max_ni}"
        assert it.exploit_decision == "SKIP_ITERATION_TOO_EARLY"


def test_parse_v34_metrics():
    """V34 adds vel_ema, vel_peak, consec_low_vel, ni_ref, g4_tier."""
    log_line = (
        "[BT-INFO] [Miner] V34 Metrics | iter=5 mode=SYNTHON ni=3 ni_ref=10 "
        "dup_ratio=0.250 pool_max_delta=0.0000 exploitability=0.650 "
        "exploitability_raw=0.640 failure_decay=0.00 reinforce_intensity=0.120 "
        "reinforce_floor_active=True exploit_decision=SKIP_DYNAMIC_STAGNATION "
        "elite_sig_changed=False backoff_state=0/3 quality_fast=False "
        "novelty_ratio=0.200 vel_ema=0.0050 vel_peak=0.1357 consec_low_vel=4 "
        "g4_tier=MULTI_RANGE synthon_sim=0.720\n"
    )
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt",
                                     delete=False, encoding="utf-8") as f:
        f.write(log_line)
        tmp_path = Path(f.name)
    iters = LogParser().parse_iterations(tmp_path)
    tmp_path.unlink(missing_ok=True)
    assert len(iters) == 1
    it = iters[0]
    assert it.exploit_decision == "SKIP_DYNAMIC_STAGNATION"
    assert it.vel_ema == pytest.approx(0.0050)
    assert it.vel_peak == pytest.approx(0.1357)
    assert it.consec_low_vel == 4
    assert it.ni_ref == 10
    assert it.g4_tier == "MULTI_RANGE"


def test_parse_v35_metrics():
    """V35 adds phase and exploit_reactants fields."""
    log_line = (
        "[BT-INFO] [Miner] V35 Metrics | iter=12 mode=EXPLOIT ni=2 ni_ref=10 "
        "dup_ratio=0.180 pool_max_delta=0.0015 exploitability=0.580 "
        "exploitability_raw=0.560 failure_decay=0.00 reinforce_intensity=0.150 "
        "reinforce_floor_active=True exploit_decision=NOT_EVALUATED "
        "elite_sig_changed=False backoff_state=0/1 quality_fast=False "
        "novelty_ratio=0.220 vel_ema=0.0030 vel_peak=0.1200 consec_low_vel=5 "
        "g4_tier=MULTI_RANGE synthon_sim=0.700 "
        "phase=EXPLOIT exploit_reactants=3\n"
    )
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt",
                                     delete=False, encoding="utf-8") as f:
        f.write(log_line)
        tmp_path = Path(f.name)
    iters = LogParser().parse_iterations(tmp_path)
    tmp_path.unlink(missing_ok=True)
    assert len(iters) == 1
    it = iters[0]
    assert it.mode == "EXPLOIT"
    assert it.phase == "EXPLOIT"
    assert it.exploit_reactants == 3
    assert it.vel_ema == pytest.approx(0.0030)
    assert it.vel_peak == pytest.approx(0.1200)
    assert it.consec_low_vel == 5
    assert it.g4_tier == "MULTI_RANGE"


def test_parse_fingerprint_all_fields():
    """V35 line with ALL fingerprint fields + fp_extra (faiss_neighbors, tversky)."""
    log_line = (
        "[BT-INFO] [Miner] V35 Metrics | iter=8 mode=EXPLOIT ni=1 ni_ref=10 "
        "dup_ratio=0.100 pool_max_delta=0.0050 exploitability=0.700 "
        "exploitability_raw=0.680 failure_decay=0.00 reinforce_intensity=0.100 "
        "reinforce_floor_active=True exploit_decision=NOT_EVALUATED "
        "elite_sig_changed=False backoff_state=0/1 quality_fast=False "
        "novelty_ratio=0.150 vel_ema=0.0040 vel_peak=0.1100 consec_low_vel=2 "
        "g4_tier=MULTI_RANGE synthon_sim=0.750 "
        "exploit_morgan_avg=0.420 exploit_fcfp_avg=0.380 "
        "exploit_composite_avg=0.520 exploit_stage1_count=15 "
        "faiss_neighbors=50 tversky=0.650 "
        "phase=EXPLOIT exploit_reactants=4\n"
    )
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt",
                                     delete=False, encoding="utf-8") as f:
        f.write(log_line)
        tmp_path = Path(f.name)
    iters = LogParser().parse_iterations(tmp_path)
    tmp_path.unlink(missing_ok=True)
    assert len(iters) == 1
    it = iters[0]
    assert it.synthon_sim == pytest.approx(0.750)
    assert it.exploit_morgan_avg == pytest.approx(0.420)
    assert it.exploit_fcfp_avg == pytest.approx(0.380)
    assert it.exploit_composite_avg == pytest.approx(0.520)
    assert it.exploit_stage1_count == 15
    assert it.fp_extra is not None
    assert it.fp_extra["faiss_neighbors"] == 50
    assert it.fp_extra["tversky"] == pytest.approx(0.650)


def test_parse_fingerprint_partial():
    """V35 line with only synthon_sim — other FP fields should be None, fp_extra None."""
    log_line = (
        "[BT-INFO] [Miner] V35 Metrics | iter=3 mode=SYNTHON ni=0 ni_ref=10 "
        "dup_ratio=0.050 pool_max_delta=0.0200 exploitability=0.300 "
        "exploitability_raw=0.280 failure_decay=0.00 reinforce_intensity=0.050 "
        "reinforce_floor_active=False exploit_decision=SKIP_ITERATION_TOO_EARLY "
        "elite_sig_changed=False backoff_state=0/1 quality_fast=False "
        "novelty_ratio=0.100 vel_ema=0.0020 vel_peak=0.0800 consec_low_vel=1 "
        "g4_tier=SINGLE_RANGE synthon_sim=0.680\n"
    )
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt",
                                     delete=False, encoding="utf-8") as f:
        f.write(log_line)
        tmp_path = Path(f.name)
    iters = LogParser().parse_iterations(tmp_path)
    tmp_path.unlink(missing_ok=True)
    assert len(iters) == 1
    it = iters[0]
    assert it.synthon_sim == pytest.approx(0.680)
    assert it.exploit_morgan_avg is None
    assert it.exploit_fcfp_avg is None
    assert it.exploit_composite_avg is None
    assert it.exploit_stage1_count is None
    assert it.fp_extra is None


def test_parse_b01_metrics():
    """B01 adds surrogate_r2, surrogate_samples, budget_util, budget_remaining,
    and embeds pool_max/pool_avg/pool_entropy/n_scored/gen_time/score_time in metrics line."""
    log_line = (
        "[BT-INFO] [Miner] B01 Metrics | iter=3 mode=GUIDED ni=0 "
        "dup_ratio=0.150 exploit_yield=0.0000 pool_max_delta=0.0234 "
        "pool_max=1.4567 pool_avg=1.2345 pool_entropy=0.3200 "
        "n_scored=2500 surrogate_r2=0.650 surrogate_samples=5000 "
        "budget_util=0.250 budget_remaining=1350 "
        "gen_time=8.5 score_time=15.2\n"
    )
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt",
                                     delete=False, encoding="utf-8") as f:
        f.write(log_line)
        tmp_path = Path(f.name)
    iters = LogParser().parse_iterations(tmp_path)
    tmp_path.unlink(missing_ok=True)
    assert len(iters) == 1
    it = iters[0]
    assert it.mode == "GUIDED"
    assert it.no_improvement_counter == 0
    assert it.dup_ratio == pytest.approx(0.150)
    assert it.pool_max_delta == pytest.approx(0.0234)
    # B01-specific fields
    assert it.surrogate_r2 == pytest.approx(0.650)
    assert it.surrogate_samples == 5000
    assert it.budget_util == pytest.approx(0.250)
    assert it.budget_remaining == pytest.approx(1350.0)
    # Embedded pool stats
    assert it.pool_max == pytest.approx(1.4567)
    assert it.pool_avg == pytest.approx(1.2345)
    assert it.pool_entropy == pytest.approx(0.3200)
    assert it.mol_scored == 2500
    assert it.gen_time_s == pytest.approx(8.5)
    assert it.score_time_s == pytest.approx(15.2)


def test_parse_c01_metrics():
    """C01 adds tabu_size, rescore_gain, tabu_reject_ratio on top of B01 fields."""
    log_line = (
        "[BT-INFO] [Miner] C01 Metrics | iter=5 mode=SURROGATE_GUIDED ni=2 "
        "dup_ratio=0.120 exploit_yield=0.0010 pool_max_delta=0.0150 "
        "pool_max=1.3800 pool_avg=1.1500 pool_entropy=0.2900 "
        "n_scored=1800 surrogate_r2=0.720 surrogate_samples=6000 "
        "budget_util=0.450 budget_remaining=990 "
        "gen_time=6.2 score_time=12.8"
        " tabu_size=237"
        " rescore_gain=0.0045"
        " tabu_reject_ratio=0.180\n"
    )
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt",
                                     delete=False, encoding="utf-8") as f:
        f.write(log_line)
        tmp_path = Path(f.name)
    iters = LogParser().parse_iterations(tmp_path)
    tmp_path.unlink(missing_ok=True)

    assert len(iters) == 1
    it = iters[0]
    assert it.mode == "SURROGATE_GUIDED"
    assert it.no_improvement_counter == 2
    # B01 fields still present
    assert it.surrogate_r2 == pytest.approx(0.720)
    assert it.surrogate_samples == 6000
    # C01-specific fields
    assert it.tabu_size == 237
    assert it.rescore_gain == pytest.approx(0.0045)
    assert it.tabu_reject_ratio == pytest.approx(0.180)
    # Embedded pool stats
    assert it.pool_max == pytest.approx(1.3800)
    assert it.pool_avg == pytest.approx(1.1500)


def test_unknown_fields_captured_in_extra_metrics():
    """Unknown miner series fields go to extra_metrics automatically."""
    log_line = (
        "[BT-INFO] [Miner] D01 Metrics | iter=1 mode=EXPLORE ni=0 "
        "dup_ratio=0.100 exploit_yield=0.0000 pool_max_delta=0.0100 "
        "pool_max=1.2000 pool_avg=1.0000 pool_entropy=0.2500 "
        "n_scored=1500 gen_time=5.0 score_time=10.0"
        " brand_new_field=42"
        " another_novel=0.999\n"
    )
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt",
                                     delete=False, encoding="utf-8") as f:
        f.write(log_line)
        tmp_path = Path(f.name)
    iters = LogParser().parse_iterations(tmp_path)
    tmp_path.unlink(missing_ok=True)
    assert len(iters) == 1
    it = iters[0]
    # Unknown fields captured in extra_metrics
    assert it.extra_metrics is not None
    assert it.extra_metrics["brand_new_field"] == 42
    assert it.extra_metrics["another_novel"] == pytest.approx(0.999)
    # Known fields still work normally
    assert it.pool_max == pytest.approx(1.2000)
    assert it.pool_avg == pytest.approx(1.0000)
    assert it.dup_ratio == pytest.approx(0.100)


def test_known_fields_not_duplicated_in_extra_metrics():
    """Known fields should NOT appear in extra_metrics."""
    log_line = (
        "[BT-INFO] [Miner] C01 Metrics | iter=1 mode=GA ni=0 "
        "dup_ratio=0.050 exploit_yield=0.0000 pool_max_delta=0.0200 "
        "tabu_size=100 rescore_gain=0.005 tabu_reject_ratio=0.10\n"
    )
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt",
                                     delete=False, encoding="utf-8") as f:
        f.write(log_line)
        tmp_path = Path(f.name)
    iters = LogParser().parse_iterations(tmp_path)
    tmp_path.unlink(missing_ok=True)
    assert len(iters) == 1
    it = iters[0]
    assert it.tabu_size == 100
    assert it.extra_metrics is None  # no unknown fields → None


def test_parse_scores_split():
    """Miner logs target_avg and antitarget_avg in Metrics line."""
    log_line = (
        "[BT-INFO] [Miner] C09 Metrics | iter=5 mode=SURROGATE_GUIDED ni=2 "
        "dup_ratio=0.120 exploit_yield=0.0010 pool_max_delta=0.0150 "
        "pool_max=1.3800 pool_avg=1.1500 pool_entropy=0.2900 "
        "n_scored=1800 surrogate_r2=0.720 surrogate_samples=6000 "
        "budget_util=0.450 budget_remaining=990 "
        "gen_time=6.2 score_time=12.8"
        " tabu_size=237 rescore_gain=0.0045 tabu_reject_ratio=0.180"
        " target_avg=1.8500 antitarget_avg=0.7778\n"
    )
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt",
                                     delete=False, encoding="utf-8") as f:
        f.write(log_line)
        tmp_path = Path(f.name)
    iters = LogParser().parse_iterations(tmp_path)
    tmp_path.unlink(missing_ok=True)
    assert len(iters) == 1
    it = iters[0]
    assert it.target_avg == pytest.approx(1.8500)
    assert it.antitarget_avg == pytest.approx(0.7778)
    d = it.to_dict()
    assert d["target_avg"] == pytest.approx(1.8500)
    assert d["antitarget_avg"] == pytest.approx(0.7778)


def test_parse_without_scores_split():
    """Existing miners without target_avg/antitarget_avg still parse correctly."""
    log_line = (
        "[BT-INFO] [Miner] C05 Metrics | iter=1 mode=GA ni=0 "
        "dup_ratio=0.050 exploit_yield=0.0000 pool_max_delta=0.0200 "
        "pool_max=1.2000 pool_avg=1.0000 pool_entropy=0.2500 "
        "n_scored=1500 gen_time=5.0 score_time=10.0\n"
    )
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt",
                                     delete=False, encoding="utf-8") as f:
        f.write(log_line)
        tmp_path = Path(f.name)
    iters = LogParser().parse_iterations(tmp_path)
    tmp_path.unlink(missing_ok=True)
    assert len(iters) == 1
    it = iters[0]
    assert it.target_avg is None
    assert it.antitarget_avg is None


def test_mutation_prob_elite_frac_from_metrics_kv():
    """mutation_prob and elite_frac should be parsed from Metrics KV line."""
    log_line = (
        "2026-03-10 10:00:01.000 |     INFO      | "
        "[Miner] C47 Metrics | iter=1 mode=DJA+TABU dup_ratio=0.150 "
        "pool_max=3.0210 pool_avg=2.8500 pool_entropy=0.4500 n_scored=500 "
        "mutation_prob=0.250 elite_frac=0.700 target_avg=3.8500 "
        "antitarget_avg=0.7778 pop_a=400 pop_b=400 pool_size=800 "
        "dja_ratio=0.50 tail_mode=0\n"
    )
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt",
                                     delete=False, encoding="utf-8") as f:
        f.write(log_line)
        tmp_path = Path(f.name)
    iters = LogParser().parse_iterations(tmp_path)
    tmp_path.unlink(missing_ok=True)
    assert len(iters) == 1
    it = iters[0]
    assert it.mutation_prob == 0.25
    assert it.elite_frac == 0.70
    # Should NOT leak into extra_metrics
    if it.extra_metrics:
        assert "mutation_prob" not in it.extra_metrics
        assert "elite_frac" not in it.extra_metrics


def test_parse_c83_polish_fields():
    """C83 adds mode_eff (ECS iters), polish_pass, polish_radius (POLISH iters), budget_util (every iter)."""
    # ECS iteration with mode_eff + budget_util
    log_ecs = (
        "[BT-INFO] [Miner] C83 Metrics | iter=3 mode=ECS ni=1 "
        "dup_ratio=0.120 pool_max=1.5000 pool_avg=1.3000 pool_entropy=0.3500 "
        "n_scored=2000 gen_time=7.0 score_time=11.0 "
        "mode_eff=0.850 budget_util=0.420\n"
    )
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt",
                                     delete=False, encoding="utf-8") as f:
        f.write(log_ecs)
        tmp_path = Path(f.name)
    iters = LogParser().parse_iterations(tmp_path)
    tmp_path.unlink(missing_ok=True)
    assert len(iters) == 1
    it = iters[0]
    assert it.mode_eff == pytest.approx(0.850)
    assert it.budget_util == pytest.approx(0.420)
    assert it.polish_pass is None
    assert it.polish_radius is None
    d = it.to_dict()
    assert d["mode_eff"] == pytest.approx(0.850)
    assert d["budget_util"] == pytest.approx(0.420)

    # POLISH iteration with polish_pass + polish_radius + budget_util
    log_polish = (
        "[BT-INFO] [Miner] C83 Metrics | iter=8 mode=POLISH ni=0 "
        "dup_ratio=0.050 pool_max=1.6000 pool_avg=1.4500 pool_entropy=0.3000 "
        "n_scored=1500 gen_time=5.0 score_time=9.0 "
        "polish_pass=3 polish_radius=0.150 budget_util=0.780\n"
    )
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt",
                                     delete=False, encoding="utf-8") as f:
        f.write(log_polish)
        tmp_path = Path(f.name)
    iters = LogParser().parse_iterations(tmp_path)
    tmp_path.unlink(missing_ok=True)
    assert len(iters) == 1
    it = iters[0]
    assert it.polish_pass == 3
    assert it.polish_radius == pytest.approx(0.150)
    assert it.budget_util == pytest.approx(0.780)
    assert it.mode_eff is None
    d = it.to_dict()
    assert d["polish_pass"] == 3
    assert d["polish_radius"] == pytest.approx(0.150)


def test_parse_x23_velocity_reanneal():
    """X23 adds velocity_reanneal field (0/1 int)."""
    log_line = (
        "[Miner] X23 Metrics | iter=5 mode=ACTIVE_LEARNING "
        "pool_max=1.0500 pool_avg=0.9900 n_scored=2000 "
        "mutation_prob=0.300 elite_frac=0.700 dup_ratio=0.800 "
        "pool_entropy=0.3500 velocity_reanneal=1\n"
    )
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt",
                                     delete=False, encoding="utf-8") as f:
        f.write(log_line)
        tmp_path = Path(f.name)
    iters = LogParser().parse_iterations(tmp_path)
    tmp_path.unlink(missing_ok=True)
    assert len(iters) == 1
    it = iters[0]
    assert it.velocity_reanneal == 1
    # Verify it appears in to_dict output
    d = it.to_dict()
    assert d["velocity_reanneal"] == 1
    # Should NOT leak into extra_metrics
    assert it.extra_metrics is None or "velocity_reanneal" not in it.extra_metrics

