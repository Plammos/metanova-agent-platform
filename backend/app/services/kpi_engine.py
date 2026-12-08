"""
Reusable KPI computation engine for MetaNova.

Extracts all KPI logic from scripts/compute_kpis.py into a standalone module
that can be imported by benchmark_service.py (DB persistence) and by
compute_kpis.py (markdown/JSON reports).

Usage:
    from app.services.kpi_engine import compute_run_kpis

    kpis = compute_run_kpis(iterations, duration_min=14.5)
    # => {"pool_max": 3.021, "mol_per_min": 45.2, ...}
"""

from __future__ import annotations

import json
from statistics import mean


def _real_total_scored(iters: list) -> int:
    """Compute real total molecules GPU-scored, handling cumulative n_scored.

    mol_scored may be cumulative (X-series n_scored) or per-iteration
    (V/C/S-series progress bars). Detect by checking monotonicity.
    Falls back to sum(mol_generated) for legacy miners.
    """
    scored_vals = [i.get("mol_scored", 0) or 0 for i in iters if (i.get("mol_scored", 0) or 0) > 0]
    if len(scored_vals) >= 2:
        is_cumulative = all(scored_vals[j] <= scored_vals[j + 1] for j in range(len(scored_vals) - 1))
        if is_cumulative:
            return max(scored_vals)
        return sum(scored_vals)
    if scored_vals:
        return scored_vals[0]
    return sum(i.get("mol_generated", 0) or 0 for i in iters)


# ---------------------------------------------------------------------------
# Helper utilities (no external deps)
# ---------------------------------------------------------------------------

def _safe_max(values: list) -> float | None:
    filtered = [v for v in values if v is not None]
    return max(filtered) if filtered else None


def _max_streak(values: list, predicate) -> tuple[int, int | None]:
    """Longest consecutive streak; returns (length, start_index)."""
    best = cur = 0
    start = best_start = None
    for i, v in enumerate(values):
        if predicate(v):
            if cur == 0:
                start = i
            cur += 1
            if cur > best:
                best = cur
                best_start = start
        else:
            cur = 0
    return best, best_start


def _detect_series(iterations: list[dict]) -> str:
    """Detect miner series from iteration modes: 'v', 'b', or 'c'."""
    for it in iterations:
        mode = (it.get("mode") or "").upper()
        if any(kw in mode for kw in ("FILTER", "SURROGATE", "DIVERSIFY")):
            return "b"
        if any(kw in mode for kw in ("BOOTSTRAP", "GUIDED_SEARCH", "REFINE_S",
                                      "MEMETIC_SEARCH", "MEMETIC", "TAIL_POLISH",
                                      "GA_SEARCH")):
            return "c"
    return "v"


def _has_fields(iterations: list[dict], fields: list[str]) -> bool:
    """Check if at least one iteration has all specified fields non-None."""
    return any(
        all(it.get(f) is not None for f in fields)
        for it in iterations
    )


def _get_extra(it: dict) -> dict | None:
    """Parse extra_metrics field (str or dict).

    Handles both unparsed strings (legacy) and already-parsed dicts
    (when pre-parsed in compute_run_kpis).
    """
    raw = it.get("extra_metrics")
    if not raw:
        return None
    if isinstance(raw, dict):
        return raw
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None


def _get_fp_extra(it: dict) -> dict | None:
    """Parse fp_extra field (str or dict).

    Handles both unparsed strings (legacy) and already-parsed dicts
    (when pre-parsed in compute_run_kpis).
    """
    raw = it.get("fp_extra")
    if not raw:
        return None
    if isinstance(raw, dict):
        return raw
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None


# ---------------------------------------------------------------------------
# Individual KPI compute functions — each takes (iters) -> value | None
# For KPIs that need duration_min, it's injected via closure in the registry.
# ---------------------------------------------------------------------------

def _kpi_pool_max(iters):
    return iters[-1].get("pool_max") if iters else None


def _kpi_pool_avg(iters):
    return iters[-1].get("pool_avg") if iters else None


def _kpi_iteration_count(iters):
    return len(iters)


def _kpi_total_molecules(iters):
    return _real_total_scored(iters)


def _kpi_exploit_yield_max(iters):
    vals = [i.get("exploit_yield") for i in iters
            if (i.get("mode") or "").upper().startswith("EXPLOIT")
            and i.get("exploit_yield") is not None]
    return max(vals) if vals else None


def _kpi_synthon_pct(iters):
    if not iters:
        return None
    n = sum(1 for i in iters if (i.get("mode") or "").upper().startswith("SYNTHON"))
    return round(n / len(iters), 3)


def _kpi_exploit_roi(iters):
    vals = [i.get("pool_max_delta") for i in iters
            if (i.get("mode") or "").upper().startswith("EXPLOIT")
            and i.get("pool_max_delta") is not None]
    return round(mean(vals), 6) if vals else None


def _kpi_stagnation_run(iters):
    deltas = [i.get("pool_max_delta") for i in iters
              if i.get("pool_max_delta") is not None]
    return _max_streak(deltas, lambda d: d == 0)[0]


def _kpi_reinforce_active_pct(iters):
    vals = [i.get("reinforce_intensity") for i in iters
            if i.get("reinforce_intensity") is not None]
    if not vals:
        return None
    return round(sum(1 for v in vals if v > 0.10) / len(vals), 3)


def _kpi_reinforce_max(iters):
    return _safe_max([i.get("reinforce_intensity") for i in iters])


def _kpi_exploit_gating_eff(iters):
    exploit = [i for i in iters
               if (i.get("mode") or "").upper().startswith("EXPLOIT")]
    if not exploit:
        return None
    pos = [i for i in exploit
           if i.get("pool_max_delta") is not None and i["pool_max_delta"] > 0]
    return round(len(pos) / len(exploit), 3)


def _kpi_sim_decay_active_pct(iters):
    vals = [i.get("sim_decay_factor") for i in iters
            if i.get("sim_decay_factor") is not None]
    if not vals:
        return None
    return round(sum(1 for v in vals if v < 0.95) / len(vals), 3)


def _kpi_cooldown_max(iters):
    return _safe_max([i.get("cooldown_entries") for i in iters])


def _kpi_ensemble_pct(iters):
    vals = [i.get("ensemble_mode") for i in iters
            if i.get("ensemble_mode") is not None]
    if not vals:
        return None
    return round(sum(1 for v in vals if v) / len(vals), 3)


# B-series adaptations
def _kpi_surrogate_pmd_max(iters):
    vals = [i.get("pool_max_delta") for i in iters
            if "SURROGATE" in (i.get("mode") or "").upper()
            and i.get("pool_max_delta") is not None]
    return max(vals) if vals else None


def _kpi_surrogate_pct(iters):
    if not iters:
        return None
    n = sum(1 for i in iters if "SURROGATE" in (i.get("mode") or "").upper())
    return round(n / len(iters), 3)


def _kpi_surrogate_roi(iters):
    vals = [i.get("pool_max_delta") for i in iters
            if "SURROGATE" in (i.get("mode") or "").upper()
            and i.get("pool_max_delta") is not None]
    return round(mean(vals), 6) if vals else None


def _kpi_budget_util_final(iters):
    return iters[-1].get("budget_util") if iters else None


def _kpi_surrogate_r2_peak(iters):
    return _safe_max([i.get("surrogate_r2") for i in iters])


def _kpi_composite_avg_peak(iters):
    return _safe_max([i.get("exploit_composite_avg") for i in iters])


def _kpi_diversify_pool_avg_delta(iters):
    div = [i for i in iters if "DIVERSIFY" in (i.get("mode") or "").upper()]
    if not div:
        return None
    first_pa = div[0].get("pool_avg")
    last_pa = div[-1].get("pool_avg")
    if first_pa is None or last_pa is None:
        return None
    return round(last_pa - first_pa, 6)


def _kpi_pre_diversify_pool_avg(iters):
    surr = [i for i in iters if "SURROGATE" in (i.get("mode") or "").upper()]
    return surr[-1].get("pool_avg") if surr else None


def _kpi_filter_throughput(iters):
    f_iters = [i for i in iters if "FILTER" in (i.get("mode") or "").upper()]
    if not f_iters:
        return None
    return round(mean(i.get("mol_generated", 0) or 0 for i in f_iters), 1)


def _kpi_surrogate_throughput(iters):
    s_iters = [i for i in iters if "SURROGATE" in (i.get("mode") or "").upper()]
    if not s_iters:
        return None
    return round(mean(i.get("mol_generated", 0) or 0 for i in s_iters), 1)


def _kpi_entropy_delta_diversify(iters):
    surr = [i for i in iters
            if "SURROGATE" in (i.get("mode") or "").upper()
            and i.get("pool_entropy") is not None]
    div = [i for i in iters
           if "DIVERSIFY" in (i.get("mode") or "").upper()
           and i.get("pool_entropy") is not None]
    if not surr or not div:
        return None
    return round(div[-1]["pool_entropy"] - surr[-1]["pool_entropy"], 6)


def _kpi_target_avg_final(iters):
    return iters[-1].get("target_avg") if iters else None


def _kpi_antitarget_avg_final(iters):
    return iters[-1].get("antitarget_avg") if iters else None


def _kpi_target_antitarget_ratio(iters):
    if not iters:
        return None
    t = iters[-1].get("target_avg")
    a = iters[-1].get("antitarget_avg")
    if t is None or a is None or a == 0:
        return None
    return round(t / a, 3)


def _kpi_pool_homogenization(iters):
    if not iters:
        return None
    avg = iters[-1].get("pool_avg")
    mx = iters[-1].get("pool_max")
    if avg is None or mx is None or mx == 0:
        return None
    return round(avg / mx, 4)


def _kpi_mutation_prob_final(iters):
    for i in reversed(iters):
        v = i.get("mutation_prob")
        if v is not None and v != 0:
            return round(v, 6)
    return None


def _kpi_mutation_prob_range(iters):
    vals = [i.get("mutation_prob") for i in iters
            if i.get("mutation_prob") is not None and i.get("mutation_prob") != 0]
    if len(vals) < 2:
        return None
    return round(max(vals) - min(vals), 6)


def _kpi_elite_frac_final(iters):
    for i in reversed(iters):
        v = i.get("elite_frac")
        if v is not None and v != 0:
            return round(v, 6)
    return None


def _kpi_scaffold_diversity_final(iters):
    return iters[-1].get("scaffold_diversity") if iters else None


def _kpi_scaffold_diversity_delta(iters):
    if not iters:
        return None
    first = iters[0].get("scaffold_diversity")
    last = iters[-1].get("scaffold_diversity")
    if first is None or last is None:
        return None
    return round(last - first, 6)


def _kpi_anti_w_final(iters):
    for i in reversed(iters):
        em = _get_extra(i)
        if em and "anti_w" in em and em["anti_w"] is not None:
            return round(float(em["anti_w"]), 6)
    return None


def _kpi_surrogate_tau_mean(iters):
    vals = []
    for i in iters:
        em = _get_extra(i)
        if em:
            v = em.get("ltr_kendall_tau")
            if v is not None:
                vals.append(float(v))
    return round(mean(vals), 6) if vals else None


def _kpi_n_niches_final(iters):
    for i in reversed(iters):
        em = _get_extra(i)
        if em and "n_niches" in em and em["n_niches"] is not None:
            return int(em["n_niches"])
    return None


def _kpi_dja_ratio_final(iters):
    for i in reversed(iters):
        em = _get_extra(i)
        if em and "dja_ratio" in em and em["dja_ratio"] is not None:
            return round(float(em["dja_ratio"]), 4)
    return None


def _kpi_pool_size_final(iters):
    for i in reversed(iters):
        em = _get_extra(i)
        if em and "pool_size" in em and em["pool_size"] is not None:
            return int(em["pool_size"])
    return None


def _kpi_tail_mode_pct(iters):
    vals = []
    for i in iters:
        em = _get_extra(i)
        if em and "tail_mode" in em and em["tail_mode"] is not None:
            vals.append(int(em["tail_mode"]))
    if not vals:
        return None
    return round(sum(vals) / len(vals), 3)


def _kpi_pop_ratio_final(iters):
    if not iters:
        return None
    parsed = _get_fp_extra(iters[-1])
    if not parsed:
        return None
    pop_a = parsed.get("pop_a")
    pop_b = parsed.get("pop_b")
    if pop_a is not None and pop_b is not None and (pop_a + pop_b) > 0:
        return round(pop_a / (pop_a + pop_b), 3)
    return None


def _kpi_gen_time_avg(iters):
    vals = [i.get("gen_time_s") for i in iters if i.get("gen_time_s") is not None]
    return round(mean(vals), 2) if vals else None


def _kpi_score_time_avg(iters):
    vals = [i.get("score_time_s") for i in iters if i.get("score_time_s") is not None]
    return round(mean(vals), 2) if vals else None


def _kpi_overhead_pct(iters):
    pcts = []
    for i in iters:
        d = i.get("duration_s")
        g = i.get("gen_time_s")
        s = i.get("score_time_s")
        if d and g is not None and s is not None and d > 0:
            overhead = max(0, d - g - s)
            pcts.append(overhead / d * 100)
    return round(mean(pcts), 1) if pcts else None


def _kpi_score_dominance_pct(iters):
    pcts = []
    for i in iters:
        d = i.get("duration_s")
        s = i.get("score_time_s")
        if d and s is not None and d > 0:
            pcts.append(s / d * 100)
    return round(mean(pcts), 1) if pcts else None


# ---------------------------------------------------------------------------
# Duration-dependent KPIs (need duration_min parameter)
# ---------------------------------------------------------------------------

def _kpi_duracao_min(iters, duration_min):
    if duration_min and duration_min > 0:
        return round(duration_min, 1)
    total_s = sum(i.get("duration_s", 0) or 0 for i in iters)
    return round(total_s / 60, 1) if total_s > 0 else None


def _kpi_score_gain_per_min(iters, duration_min):
    if len(iters) < 4:
        return None
    baseline_vals = [i.get("pool_avg") for i in iters[1:4]
                     if i.get("pool_avg") is not None]
    if not baseline_vals:
        return None
    baseline = min(baseline_vals)
    final = iters[-1].get("pool_avg")
    dur = _kpi_duracao_min(iters, duration_min)
    if final is None or not dur or dur == 0:
        return None
    return round((final - baseline) / dur, 6)


def _kpi_mol_per_min(iters, duration_min):
    dur = _kpi_duracao_min(iters, duration_min)
    total = _real_total_scored(iters)
    if not dur or dur == 0:
        return None
    return round(total / dur, 1)


def _kpi_score_gain_per_mol(iters):
    if len(iters) < 3:
        return None
    baseline = min(i.get("pool_avg", 0) or 0 for i in iters[0:3])
    final = iters[-1].get("pool_avg", 0) or 0
    total = _real_total_scored(iters)
    if total == 0:
        return None
    return round((final - baseline) / total * 1000, 4)


def _kpi_iter_throughput_sec(iters, duration_min):
    dur = _kpi_duracao_min(iters, duration_min)
    if not dur or not iters:
        return None
    return round(dur * 60 / len(iters), 1)


# ---------------------------------------------------------------------------
# Epoch-agnostic metrics
# ---------------------------------------------------------------------------

def compute_epoch_agnostic(iterations: list[dict]) -> dict:
    """Compute epoch-agnostic metrics from iterations.

    Returns a dict with keys like convergence_speed, stagnation_onset,
    stagnation_ratio, mode_efficiency, dup_ratio_late, etc.
    """
    if not iterations:
        return {}

    series = _detect_series(iterations)
    metrics: dict = {}

    # Convergence speed: iters to reach 90% of final pool_avg
    pool_avgs = [i.get("pool_avg") for i in iterations
                 if i.get("pool_avg") is not None]
    if pool_avgs and len(pool_avgs) > 1:
        target = pool_avgs[-1] * 0.90
        for idx, pa in enumerate(pool_avgs):
            if pa >= target:
                metrics["convergence_speed"] = idx
                break

    # Stagnation onset — terminal stagnation
    deltas = [i.get("pool_max_delta") for i in iterations]
    if deltas:
        streak_end = len(deltas)
        for j in range(len(deltas) - 1, -1, -1):
            if deltas[j] is not None and deltas[j] != 0:
                break
            streak_end = j
        if streak_end < len(deltas) and (len(deltas) - streak_end) >= 3:
            metrics["stagnation_onset"] = streak_end

    # Stagnation ratio
    non_null = [d for d in deltas if d is not None]
    if non_null:
        metrics["stagnation_ratio"] = round(
            sum(1 for d in non_null if d == 0) / len(non_null), 3
        )

    # Mode efficiency: mean pool_avg_delta per mode
    mode_deltas: dict[str, list[float]] = {}
    for i, it in enumerate(iterations):
        mode = (it.get("mode") or "UNKNOWN").upper()
        for prefix in ("GA", "SYNTHON", "EXPLOIT", "FILTER", "SURROGATE", "DIVERSIFY"):
            if mode.startswith(prefix):
                mode = prefix
                break
        pa = it.get("pool_avg")
        prev_pa = iterations[i - 1].get("pool_avg") if i > 0 else None
        if pa is not None and prev_pa is not None:
            mode_deltas.setdefault(mode, []).append(pa - prev_pa)
    if mode_deltas:
        metrics["mode_efficiency"] = {
            m: round(mean(ds), 6) for m, ds in mode_deltas.items()
        }

    # Dup ratio late (last 5 iters)
    dup_vals = [
        i.get("dup_ratio")
        for i in iterations[-5:]
        if i.get("dup_ratio") is not None
    ]
    if dup_vals:
        metrics["dup_ratio_late"] = round(mean(dup_vals), 3)

    # B-series extras
    if series == "b":
        surr = [i for i in iterations
                if "SURROGATE" in (i.get("mode") or "").upper()]
        if surr:
            pre = surr[0].get("pool_max")
            post = surr[-1].get("pool_max")
            if pre is not None and post is not None:
                metrics["surrogate_roi"] = round((post - pre) / len(surr), 6)

        surr_ent = [i for i in iterations
                    if "SURROGATE" in (i.get("mode") or "").upper()
                    and i.get("pool_entropy") is not None]
        div_ent = [i for i in iterations
                   if "DIVERSIFY" in (i.get("mode") or "").upper()
                   and i.get("pool_entropy") is not None]
        if surr_ent and div_ent:
            pre_e = surr_ent[-1]["pool_entropy"]
            post_e = div_ent[-1]["pool_entropy"]
            if pre_e and pre_e > 0:
                metrics["diversify_efficiency"] = round(post_e / pre_e, 3)
            metrics["diversify_entropy_delta"] = round(post_e - pre_e, 6)

        total_pmd = sum(i.get("pool_max_delta", 0) or 0 for i in iterations)
        bu = iterations[-1].get("budget_util") if iterations else None
        if bu and bu > 0:
            metrics["budget_efficiency"] = round(total_pmd / bu, 6)

    # Throughput molecular (universal)
    total_dur_s = sum(i.get("duration_s", 0) or 0 for i in iterations)
    total_mol = _real_total_scored(iterations)
    if total_dur_s > 0 and total_mol > 0:
        metrics["mol_per_min"] = round(total_mol / (total_dur_s / 60), 1)

    return metrics


# ---------------------------------------------------------------------------
# KPI Registry — declarative, series-aware
# ---------------------------------------------------------------------------

_KPI_REGISTRY = [
    # Base (all series)
    {"name": "pool_max",              "fields": ["pool_max"],               "series": "all", "compute": _kpi_pool_max},
    {"name": "pool_avg",              "fields": ["pool_avg"],               "series": "all", "compute": _kpi_pool_avg},
    {"name": "iteration_count",       "fields": [],                         "series": "all", "compute": _kpi_iteration_count},
    {"name": "total_molecules",       "fields": ["mol_generated"],          "series": "all", "compute": _kpi_total_molecules},
    # duracao_min handled separately (needs duration_min param)
    # V-series KPIs
    {"name": "exploit_yield_max",     "fields": ["exploit_yield", "mode"],  "series": "v",   "compute": _kpi_exploit_yield_max},
    {"name": "synthon_pct",           "fields": ["mode"],                   "series": "v",   "compute": _kpi_synthon_pct},
    {"name": "exploit_roi",           "fields": ["pool_max_delta", "mode"], "series": "v",   "compute": _kpi_exploit_roi},
    # B-series adaptations
    {"name": "surrogate_pmd_max",     "fields": ["pool_max_delta", "mode"], "series": "b",   "compute": _kpi_surrogate_pmd_max},
    {"name": "surrogate_pct",         "fields": ["mode"],                   "series": "b",   "compute": _kpi_surrogate_pct},
    {"name": "surrogate_roi",         "fields": ["pool_max_delta", "mode"], "series": "b",   "compute": _kpi_surrogate_roi},
    # Common
    {"name": "pool_max_stagnation_run", "fields": ["pool_max_delta"],       "series": "all", "compute": _kpi_stagnation_run},
    # V26+
    {"name": "reinforce_active_pct",  "fields": ["reinforce_intensity"],    "series": "v",   "compute": _kpi_reinforce_active_pct},
    {"name": "reinforce_max",         "fields": ["reinforce_intensity"],    "series": "v",   "compute": _kpi_reinforce_max},
    {"name": "exploit_gating_eff",    "fields": ["mode", "pool_max_delta"], "series": "v",   "compute": _kpi_exploit_gating_eff},
    # V29+
    {"name": "sim_decay_active_pct",  "fields": ["sim_decay_factor"],       "series": "v",   "compute": _kpi_sim_decay_active_pct},
    {"name": "cooldown_max",          "fields": ["cooldown_entries"],        "series": "v",   "compute": _kpi_cooldown_max},
    {"name": "ensemble_pct",          "fields": ["ensemble_mode"],           "series": "v",   "compute": _kpi_ensemble_pct},
    # B-series specific
    {"name": "budget_util_final",     "fields": ["budget_util"],             "series": "b",   "compute": _kpi_budget_util_final},
    {"name": "surrogate_r2_peak",     "fields": ["surrogate_r2"],            "series": "b",   "compute": _kpi_surrogate_r2_peak},
    {"name": "composite_avg_peak",    "fields": ["exploit_composite_avg"],   "series": "b",   "compute": _kpi_composite_avg_peak},
    {"name": "diversify_pool_avg_delta", "fields": ["pool_avg", "mode"],     "series": "b",   "compute": _kpi_diversify_pool_avg_delta},
    {"name": "pre_diversify_pool_avg", "fields": ["pool_avg", "mode"],       "series": "b",   "compute": _kpi_pre_diversify_pool_avg},
    {"name": "filter_throughput",     "fields": ["mol_generated", "mode"],   "series": "b",   "compute": _kpi_filter_throughput},
    {"name": "surrogate_throughput",  "fields": ["mol_generated", "mode"],   "series": "b",   "compute": _kpi_surrogate_throughput},
    {"name": "entropy_delta_diversify", "fields": ["pool_entropy", "mode"],  "series": "b",   "compute": _kpi_entropy_delta_diversify},
    # Throughput (all series)
    {"name": "score_gain_per_1k_mol", "fields": ["mol_generated", "pool_avg"], "series": "all", "compute": _kpi_score_gain_per_mol},
    # Score decomposition
    {"name": "target_avg_final",         "fields": ["target_avg"],                   "series": "all", "compute": _kpi_target_avg_final},
    {"name": "antitarget_avg_final",     "fields": ["antitarget_avg"],                "series": "all", "compute": _kpi_antitarget_avg_final},
    {"name": "target_antitarget_ratio",  "fields": ["target_avg", "antitarget_avg"],  "series": "all", "compute": _kpi_target_antitarget_ratio},
    # Timing
    {"name": "gen_time_avg",        "fields": ["gen_time_s"],                       "series": "all", "compute": _kpi_gen_time_avg},
    {"name": "score_time_avg",      "fields": ["score_time_s"],                     "series": "all", "compute": _kpi_score_time_avg},
    {"name": "overhead_pct",        "fields": ["gen_time_s", "score_time_s", "duration_s"], "series": "all", "compute": _kpi_overhead_pct},
    {"name": "score_dominance_pct", "fields": ["score_time_s", "duration_s"],       "series": "all", "compute": _kpi_score_dominance_pct},
    # Pool health
    {"name": "pool_homogenization",      "fields": ["pool_avg", "pool_max"],          "series": "all", "compute": _kpi_pool_homogenization},
    # GA parameters
    {"name": "mutation_prob_final",       "fields": ["mutation_prob"],                  "series": "all", "compute": _kpi_mutation_prob_final},
    {"name": "mutation_prob_range",       "fields": ["mutation_prob"],                  "series": "all", "compute": _kpi_mutation_prob_range},
    {"name": "elite_frac_final",          "fields": ["elite_frac"],                    "series": "all", "compute": _kpi_elite_frac_final},
    # Diversity
    {"name": "scaffold_diversity_final",  "fields": ["scaffold_diversity"],             "series": "all", "compute": _kpi_scaffold_diversity_final},
    {"name": "scaffold_diversity_delta",  "fields": ["scaffold_diversity"],             "series": "all", "compute": _kpi_scaffold_diversity_delta},
    # Extra metrics (JSON)
    {"name": "anti_w_final",              "fields": ["extra_metrics"],                  "series": "all", "compute": _kpi_anti_w_final},
    {"name": "surrogate_tau_mean",        "fields": ["extra_metrics"],                  "series": "all", "compute": _kpi_surrogate_tau_mean},
    {"name": "n_niches_final",            "fields": ["extra_metrics"],                  "series": "all", "compute": _kpi_n_niches_final},
    # C-series parameters
    {"name": "dja_ratio_final",     "fields": ["extra_metrics"],  "series": "all", "compute": _kpi_dja_ratio_final},
    {"name": "pool_size_final",     "fields": ["extra_metrics"],  "series": "all", "compute": _kpi_pool_size_final},
    {"name": "tail_mode_pct",       "fields": ["extra_metrics"],  "series": "all", "compute": _kpi_tail_mode_pct},
    {"name": "pop_ratio_final",     "fields": ["fp_extra"],       "series": "all", "compute": _kpi_pop_ratio_final},
]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def compute_run_kpis(iterations: list[dict], duration_min: float = 0) -> dict:
    """Compute all KPIs from iteration dicts.

    Args:
        iterations: List of iteration dicts (keys like "pool_max", "pool_avg",
                    "mol_generated", "mode", etc.). Order matters (first=iter 1).
        duration_min: Total run duration in minutes. If 0 or not provided,
                      falls back to summing iteration duration_s fields.

    Returns:
        Flat dict of KPI name -> value. Value is None for KPIs that can't
        be computed due to missing data.
    """
    if not iterations:
        return {
            "pool_max": None,
            "pool_avg": None,
            "iteration_count": 0,
            "total_molecules": 0,
            "duracao_min": None,
        }

    # Pre-parse extra_metrics and fp_extra once per iteration to avoid repeated json.loads().
    # Work on shallow copies to avoid mutating the caller's dicts in-place.
    parsed = []
    for it in iterations:
        it = dict(it)
        if "extra_metrics" in it and isinstance(it["extra_metrics"], str):
            try:
                it["extra_metrics"] = json.loads(it["extra_metrics"])
            except (json.JSONDecodeError, TypeError):
                it["extra_metrics"] = None
        if "fp_extra" in it and isinstance(it["fp_extra"], str):
            try:
                it["fp_extra"] = json.loads(it["fp_extra"])
            except (json.JSONDecodeError, TypeError):
                it["fp_extra"] = None
        parsed.append(it)
    iterations = parsed

    series = _detect_series(iterations)
    result: dict = {}

    # Registry-based KPIs (no duration dependency)
    for kpi in _KPI_REGISTRY:
        if kpi["series"] != "all" and kpi["series"] != series:
            continue
        if kpi["fields"] and not _has_fields(iterations, kpi["fields"]):
            continue
        try:
            value = kpi["compute"](iterations)
        except Exception:
            value = None
        result[kpi["name"]] = value

    # Duration-dependent KPIs
    result["duracao_min"] = _kpi_duracao_min(iterations, duration_min)
    result["score_gain_per_min"] = _kpi_score_gain_per_min(iterations, duration_min)
    result["mol_per_min"] = _kpi_mol_per_min(iterations, duration_min)
    result["iter_throughput_sec"] = _kpi_iter_throughput_sec(iterations, duration_min)

    # Epoch-agnostic metrics (flat merge of scalar values)
    ea = compute_epoch_agnostic(iterations)
    if "convergence_speed" in ea:
        result["convergence_speed"] = ea["convergence_speed"]
    if "stagnation_onset" in ea:
        result["stagnation_onset"] = ea["stagnation_onset"]
    if "stagnation_ratio" in ea:
        result["stagnation_ratio"] = ea["stagnation_ratio"]
    if "dup_ratio_late" in ea:
        result["dup_ratio_late"] = ea["dup_ratio_late"]

    return result
