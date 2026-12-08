"""Log parser service for benchmark run logs.

Handles two realities:
1. Our miner format:  bt.logging.info() with explicit timing/score data
2. Winner miner in sandbox: bt.logging.info() is SUPPRESSED by bittensor
   (console logger hardcoded to WARNING level).  Only WARNING lines appear
   in docker logs.  We extract what we can:
   - Iteration duplicate counts from WARNING lines
   - Iteration timing computed from WARNING timestamps
   - High-duplication adaptive params from WARNING lines
"""

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from app.config import settings

PARSER_VERSION = "1.2"  # 1.2: C-series log format support (mol_scored KV, gen/score without iter prefix)

logger = logging.getLogger(__name__)

ANSI_ESCAPE = re.compile(r'\x1b\[[0-9;]*m')

# Flexible prefix: matches [Miner], [Solution], or any [Tag]
_PREFIX = r'\[(?:Miner|Solution)\]'

# --- Our miner format ---
ITER_START = re.compile(rf'{_PREFIX} === Starting iteration (\d+) ===')
ITER_GEN = re.compile(rf'{_PREFIX} Iteration (\d+): (\d+) molecules generated in ([\d.]+)s')
ITER_SCORE = re.compile(rf'{_PREFIX} Iteration (\d+): PSICHIC scoring done in ([\d.]+)s')
ITER_SEEN = re.compile(rf'{_PREFIX} Iteration (\d+): (\d+) molecules were previously seen')
POOL_STATS = re.compile(
    r'Iter (\d+) \| ([\d.]+)s \| Total: ([\d.]+)s \| '
    r'Pool(?:A|\(\d+\)): avg=([\d.]+) max=([\d.]+)'
    r'(?:\s+min=[\d.]+)?'
    r'\s+ent=([\d.]+)'
)
EXPLOIT_ERROR = re.compile(r'\[Exploit\] ERROR: (.+)')
FUTURE_WARNING = re.compile(r'FutureWarning: (.+)')

# --- Winner miner format: INFO lines (appear only if logging level is enabled) ---
WINNER_ITER_SUMMARY = re.compile(
    r'Iteration (\d+) \|\| Time: ([\d.]+)s \| Total: ([\d.]+)s \| '
    r'Avg: ([\d.]+) \| Max: ([\d.]+)'
    r'(?:\s*\| Min: [\d.]+)?'
    r'(?:\s*\| Elite: ([\d.]+))?'
    r'(?:\s*\| Mut: ([\d.]+))?'
)
WINNER_ITER_GEN = re.compile(
    rf'{_PREFIX} Iteration (\d+): (\d+) Samples Generated in ~?([\d.]+)s'
)
WINNER_ITER_GPU = re.compile(
    rf'{_PREFIX} Iteration (\d+): GPU scoring time ~?([\d.]+)s'
)
# --- DPEX-DJA format: "candidates generated" instead of "molecules generated" ---
DPEX_ITER_GEN = re.compile(
    rf'{_PREFIX} Iteration (\d+): (\d+) candidates generated in ([\d.]+)s'
)
# "Scoring X molecules on GPU ..." (no iteration number prefix)
DPEX_GPU_SCORING = re.compile(
    rf'{_PREFIX} Scoring (\d+) molecules on GPU'
)
# "GPU scoring time: Xs" (no iteration number prefix)
DPEX_GPU_TIME = re.compile(
    rf'{_PREFIX} GPU scoring time: ([\d.]+)s'
)
# --- C-series format: no iteration prefix in gen/score lines ---
# "[Miner] 800 candidates generated in 12.75s"
C_GEN_NO_ITER = re.compile(
    rf'{_PREFIX} (\d+) candidates generated in ([\d.]+)s'
)
# "[Miner] GPU scoring: 9.06s"
C_GPU_SCORE = re.compile(
    rf'{_PREFIX} GPU scoring: ([\d.]+)s'
)
# "[Miner] Scoring 400 molecules with PSICHIC..."
C_PSICHIC_SCORE = re.compile(
    rf'{_PREFIX} Scoring (\d+) molecules with PSICHIC'
)
# Winner summary with Mode/NI format (epoch_20497+)
WINNER_ITER_SUMMARY_V2 = re.compile(
    r'Iteration (\d+) \| ([\d.]+)s \| Total: ([\d.]+)s \|'
    r'.*?Pool: avg=([\d.]+) max=([\d.]+) ent=([\d.]+)'
)

# --- Structured metrics line (V10, V26, V27, V28, ..., B01, B02, ..., G01, ...) ---
# Captures the "[Miner] V<N> Metrics | ..." or "[Miner] B<N>/C<N>/F<N>/G<N> Metrics | ..."
# prefix + iter number, then uses key=value extraction for all remaining fields.
VERSIONED_METRICS_PREFIX = re.compile(
    r'\[Miner\] \w+ Metrics \| iter=(\d+)\s+(.*)'
)
# Extracts key=value pairs from the tail.  Values may contain
# parentheses, e.g. mode=SYNTHON_R(0.3) or backoff_state=0/1.
KV_PAIR = re.compile(r'(\w+)=(\S+)')

# --- V10 Miner: scaffold diversity line ---
# "[Miner] Scaffold diversity | iter=5 unique_scaffolds=42"
SCAFFOLD_DIV = re.compile(
    r'\[Miner\] Scaffold diversity \| iter=(\d+) unique_scaffolds=(\d+)'
)

# --- Monkey-patch output prefix (from _bt_wrapper.py) ---
BT_INFO_PREFIX = re.compile(r'^\[BT-INFO\] ')

# Matches the log-level field in bittensor-style lines: "... |     WARNING      | ..."
# Captures the level name so it takes priority over keyword inference.
BT_LOG_LEVEL = re.compile(r'\|\s+(ERROR|CRITICAL|WARNING|SUCCESS|INFO|DEBUG)\s+\|')

# --- Winner miner: WARNING lines (ALWAYS available in docker logs) ---
# Bittensor timestamp format: "2026-02-10 01:23:23.299 |     WARNING      | ..."
BT_TIMESTAMP = re.compile(
    r'(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d+)\s*\|'
)
# "[Miner] High duplication (53.72%), mut=0.70, elite=0.20"
HIGH_DUP = re.compile(
    rf'{_PREFIX} High duplication \(([\d.]+)%\),\s*mut=([\d.]+),\s*elite=([\d.]+)'
)

# --- tqdm progress bar: completed line (100%) ---
# Matches: "100%|██████████| 800/800 [00:07<00:00, 409.59it/s]"
# Group 1: total items, Group 2: elapsed time string (MM:SS or H:MM:SS)
TQDM_COMPLETE = re.compile(
    r'100%\|[^|]*\|\s*(\d+)/(\d+)\s*\[(\d+:\d+(?::\d+)?)'
)

# --- tqdm iteration boundary detection (Phase 2) ---
# Matches: "[Miner] Iteration 5: 123 molecules were previously seen"
_TQDM_WARN_PATTERN = re.compile(
    r'\[Miner\] Iteration (\d+): \d+ molecules were previously seen'
)
# X-series uses Metrics line as iteration boundary
# Matches: "[Miner] V46 Metrics | iter=5 ..."
_TQDM_METRICS_PATTERN = re.compile(
    r'\[Miner\] \w+ Metrics \| iter=(\d+)'
)

# --- Done. summary line: "[Miner] X89 Done. pool_avg=0.94 pool_max=1.04 entropy=0.19 ..." ---
DONE_SUMMARY = re.compile(
    r'\[Miner\] \w+ Done\. pool_avg=([\d.]+) pool_max=([\d.]+) entropy=([\d.]+)'
)

# --- LastResortEntropy: "[Miner] X93 LastResortEntropy: before=0.18 after=0.25 n_swapped=5" ---
LAST_RESORT_ENTROPY = re.compile(
    r'\[Miner\] \w+ LastResortEntropy: before=([\d.]+) after=([\d.]+) n_swapped=(\d+)'
)

# --- Structured error patterns for issue extraction ---
CUDA_OOM = re.compile(
    r'CUDA out of memory\. Tried to allocate ([\d.]+ [A-Za-z]+)'
)
SCORING_ERROR = re.compile(
    r'(Target|Antitarget) scoring error: (.+)'
)
SCORING_FAILED = re.compile(
    rf'{_PREFIX} Iteration (\d+): Scoring failed'
)
ATTRIBUTE_ERROR = re.compile(
    r"'(\w+)' object has no attribute '(\w+)'"
)

# Fingerprint overflow keys — captured into fp_extra JSON
FP_EXTRA_KEYS = {"faiss_neighbors", "gen_faiss", "gen_crossover", "gen_random", "tversky",
                 "pop_a", "pop_b", "tabu_total", "dja_cands", "tabu_cands",
                 "pop_c", "pop_c_refreshed", "pop_c_injected", "pop_c_activations",
                 "surrogate_tau", "batch_pre_filter"}

# All keys the parser explicitly handles — anything else goes to extra_metrics
_KNOWN_KV_KEYS = frozenset({
    "iter", "mode", "ni", "dup_ratio", "exploit_yield", "pool_max_delta",
    "exploitability", "exploitability_raw", "failure_decay",
    "reinforce_intensity", "reinforce_floor_active", "exploit_decision",
    "elite_sig_changed", "backoff_state", "quality_fast", "novelty_ratio",
    "sim_decay_factor", "cooldown_entries", "ensemble_mode",
    "pool_max_ni",
    "vel_ema", "vel_peak", "consec_low_vel", "ni_ref", "g4_tier",
    "surrogate_r2", "surrogate_samples", "budget_util", "budget_remaining",
    "tabu_size", "rescore_gain", "tabu_reject_ratio",
    "phase", "exploit_reactants", "pool_max_flat",
    "mutation_prob", "elite_frac",
    "target_avg", "antitarget_avg", "anti_w",
    "budget_pct", "isim_diversity",
    "rxn_type", "difficulty", "ratio", "rf_active", "rf_filtered_pct",
    "rf_anti_r2", "frag_penalties", "frag_worst_delta", "entropy_guard_triggered",
    "synthon_sim", "exploit_morgan_avg", "exploit_fcfp_avg",
    "exploit_composite_avg", "exploit_stage1_count", "surrogate_filtered",
    "pool_max", "pool_avg", "pool_entropy", "n_scored", "mol_scored",
    "gen_time", "score_time", "iter_time",
    "tversky", "consensus",
    # X01+ fields
    "ts_coverage", "surrogate_tau", "surrogate_swept",
    "blocks_explored_A", "blocks_explored_B", "blocks_explored_C",
    # X23+ fields
    "velocity_reanneal",
    # C83+ fields
    "mode_eff", "polish_pass", "polish_radius",
    # X42+/C62+ HA observability
    "ha_avg", "ha_min", "ha_max",
}) | FP_EXTRA_KEYS

# --- B03 supplementary log lines (appear before Metrics line for same iter) ---
# "[TverskyFilter] filter_candidates: 327 input → ... → 249 final ..."
B03_TVERSKY_STATS = re.compile(
    r'\[TverskyFilter\] filter_candidates: (\d+) input .+?(\d+) final'
)
# "[Consensus] Agreement scores: mean=0.823 ..."
B03_CONSENSUS = re.compile(
    r'\[Consensus\] Agreement scores: mean=([\d.]+)'
)


@dataclass
class LogEntry:
    line_num: int
    level: str  # info, warning, error
    source: str  # miner, molgen, exploit, system
    message: str

    def to_dict(self):
        return {"line": self.line_num, "level": self.level, "source": self.source, "message": self.message}


@dataclass
class IterationSummary:
    iteration: int
    duration_s: float = 0.0
    total_time_s: float = 0.0
    mol_generated: int = 0
    gen_time_s: float = 0.0
    mol_scored: int = 0
    score_time_s: float = 0.0
    mol_seen_before: int = 0
    pool_avg: float = 0.0
    pool_max: float = 0.0
    pool_entropy: float = 0.0
    dup_percent: float = 0.0
    mutation_prob: float = 0.0
    elite_frac: float = 0.0
    # V10: new observability fields
    mode: str = ""                   # GA | SYNTHON | EXPLOIT | ESCAPE | SIMILARITY | BROAD_RESET
    no_improvement_counter: int | None = None  # None = not logged (C-series, pre-v10)
    dup_ratio: float | None = None              # None = not logged (pre-v10)
    exploit_yield: float = 0.0        # best score from exploit this iter (0 = not exploited)
    pool_max_delta: float | None = None  # change in pool_max this iter (None = not logged)
    scaffold_diversity: int | None = None  # unique Murcko scaffolds (None = not logged)
    # V26+ fields
    exploitability: float | None = None
    exploitability_raw: float | None = None
    failure_decay: float | None = None
    reinforce_intensity: float | None = None
    reinforce_floor_active: bool | None = None
    exploit_decision: str | None = None
    elite_sig_changed: bool | None = None
    backoff_state: str | None = None
    quality_fast: bool | None = None
    novelty_ratio: float | None = None
    # V29+ fields
    sim_decay_factor: float | None = None
    cooldown_entries: int | None = None
    ensemble_mode: bool | None = None
    # V33+ fields
    pool_max_ni: int | None = None
    # V34+ fields
    vel_ema: float | None = None
    vel_peak: float | None = None
    consec_low_vel: int | None = None
    ni_ref: int | None = None
    g4_tier: str | None = None
    # B01+ fields
    surrogate_r2: float | None = None
    surrogate_samples: int | None = None
    budget_util: float | None = None
    budget_remaining: float | None = None
    # C01+ fields
    tabu_size: int | None = None
    rescore_gain: float | None = None
    tabu_reject_ratio: float | None = None
    # V35+ fields
    phase: str | None = None
    exploit_reactants: int | None = None
    pool_max_flat: int | None = None  # v37+: consecutive iters with pool_max_delta ≈ 0
    # Score decomposition (C09+)
    target_avg: float | None = None
    antitarget_avg: float | None = None
    # C10+ observability
    budget_pct: float | None = None
    isim_diversity: float | None = None
    # G01+ fields (G-series: cliff-ranking hybrid)
    rxn_type: int | None = None
    difficulty: str | None = None           # NORMAL / SURROGATE / FULL_DEFENSE
    ratio: float | None = None              # target/antitarget ratio
    rf_active: int | None = None            # 0/1 — random-forest surrogate active
    rf_filtered_pct: float | None = None
    rf_anti_r2: float | None = None
    frag_penalties: int | None = None
    frag_worst_delta: float | None = None
    entropy_guard_triggered: int | None = None  # 0/1
    # X01+ fields (X-series: active learning / combinatorial exploration)
    ts_coverage: float | None = None          # fraction of unique blocks tested vs total
    surrogate_tau: float | None = None        # Kendall tau of RF surrogate
    surrogate_swept: int | None = None        # total combinations evaluated by surrogate
    blocks_explored_A: int | None = None      # unique blocks tested in role A
    blocks_explored_B: int | None = None      # unique blocks tested in role B
    blocks_explored_C: int | None = None      # unique blocks tested in role C (optional)
    # X23+ fields
    velocity_reanneal: int | None = None      # 0/1 — pool velocity re-annealing active
    # C83+ fields
    mode_eff: float | None = None             # ECS iters only
    polish_pass: int | None = None            # POLISH iters only
    polish_radius: float | None = None        # POLISH iters only
    # X42+/C62+ HA observability
    ha_avg: float | None = None
    ha_min: int | None = None
    ha_max: int | None = None
    # Fingerprint observability
    synthon_sim: float | None = None
    exploit_morgan_avg: float | None = None
    exploit_fcfp_avg: float | None = None
    exploit_composite_avg: float | None = None
    exploit_stage1_count: int | None = None
    surrogate_filtered: int | None = None
    fp_extra: dict | None = None
    # Dynamic overflow for new miner series
    extra_metrics: dict | None = None

    def to_dict(self, exclude_none: bool = False) -> dict:
        d = {
            "iteration": self.iteration,
            "duration_s": self.duration_s,
            "total_time_s": self.total_time_s,
            "mol_generated": self.mol_generated,
            "gen_time_s": self.gen_time_s,
            "mol_scored": self.mol_scored,
            "score_time_s": self.score_time_s,
            "mol_seen_before": self.mol_seen_before,
            "pool_avg": self.pool_avg,
            "pool_max": self.pool_max,
            "pool_entropy": self.pool_entropy,
            "dup_percent": self.dup_percent,
            "mutation_prob": self.mutation_prob,
            "elite_frac": self.elite_frac,
            # V10 fields
            "mode": self.mode,
            "no_improvement_counter": self.no_improvement_counter,
            "dup_ratio": self.dup_ratio,
            "exploit_yield": self.exploit_yield,
            "pool_max_delta": self.pool_max_delta,
            "scaffold_diversity": self.scaffold_diversity,
            # V26+ fields
            "exploitability": self.exploitability,
            "exploitability_raw": self.exploitability_raw,
            "failure_decay": self.failure_decay,
            "reinforce_intensity": self.reinforce_intensity,
            "reinforce_floor_active": self.reinforce_floor_active,
            "exploit_decision": self.exploit_decision,
            "elite_sig_changed": self.elite_sig_changed,
            "backoff_state": self.backoff_state,
            "quality_fast": self.quality_fast,
            "novelty_ratio": self.novelty_ratio,
            # V29+ fields
            "sim_decay_factor": self.sim_decay_factor,
            "cooldown_entries": self.cooldown_entries,
            "ensemble_mode": self.ensemble_mode,
            # V33+ fields
            "pool_max_ni": self.pool_max_ni,
            # V34+ fields
            "vel_ema": self.vel_ema,
            "vel_peak": self.vel_peak,
            "consec_low_vel": self.consec_low_vel,
            "ni_ref": self.ni_ref,
            "g4_tier": self.g4_tier,
            # B01+ fields
            "surrogate_r2": self.surrogate_r2,
            "surrogate_samples": self.surrogate_samples,
            "budget_util": self.budget_util,
            "budget_remaining": self.budget_remaining,
            # C01+ fields
            "tabu_size": self.tabu_size,
            "rescore_gain": self.rescore_gain,
            "tabu_reject_ratio": self.tabu_reject_ratio,
            # V35+ fields
            "phase": self.phase,
            "exploit_reactants": self.exploit_reactants,
            "pool_max_flat": self.pool_max_flat,
            # Score decomposition
            "target_avg": self.target_avg,
            "antitarget_avg": self.antitarget_avg,
            # C10+ observability
            "budget_pct": self.budget_pct,
            "isim_diversity": self.isim_diversity,
            # G01+ fields
            "rxn_type": self.rxn_type,
            "difficulty": self.difficulty,
            "ratio": self.ratio,
            "rf_active": self.rf_active,
            "rf_filtered_pct": self.rf_filtered_pct,
            "rf_anti_r2": self.rf_anti_r2,
            "frag_penalties": self.frag_penalties,
            "frag_worst_delta": self.frag_worst_delta,
            "entropy_guard_triggered": self.entropy_guard_triggered,
            # X01+ fields
            "ts_coverage": self.ts_coverage,
            "surrogate_tau": self.surrogate_tau,
            "surrogate_swept": self.surrogate_swept,
            "blocks_explored_A": self.blocks_explored_A,
            "blocks_explored_B": self.blocks_explored_B,
            "blocks_explored_C": self.blocks_explored_C,
            # X23+ fields
            "velocity_reanneal": self.velocity_reanneal,
            # C83+ fields
            "mode_eff": self.mode_eff,
            "polish_pass": self.polish_pass,
            "polish_radius": self.polish_radius,
            # X42+/C62+ HA observability
            "ha_avg": self.ha_avg,
            "ha_min": self.ha_min,
            "ha_max": self.ha_max,
            # Fingerprint observability
            "synthon_sim": self.synthon_sim,
            "exploit_morgan_avg": self.exploit_morgan_avg,
            "exploit_fcfp_avg": self.exploit_fcfp_avg,
            "exploit_composite_avg": self.exploit_composite_avg,
            "exploit_stage1_count": self.exploit_stage1_count,
            "surrogate_filtered": self.surrogate_filtered,
            "fp_extra": json.dumps(self.fp_extra) if self.fp_extra else None,
            "extra_metrics": json.dumps(self.extra_metrics) if self.extra_metrics else None,
        }
        if exclude_none:
            return {k: v for k, v in d.items() if v is not None}
        return d


class LogParser:
    def _resolve_log_dir(self, epoch_number: int) -> Path | None:
        base = Path(settings.epochs_dir) / f"epoch_{epoch_number}"
        for subdir_name in ["benchmark_10min", "benchmark_5min", "benchmark"]:
            candidate = base / subdir_name
            if candidate.exists():
                return candidate
        if base.exists():
            return base
        return None

    def _clean_line(self, raw: str) -> str:
        cleaned = ANSI_ESCAPE.sub('', raw)
        if '\r' in cleaned:
            parts = cleaned.split('\r')
            cleaned = parts[-1].strip()
        return cleaned.strip()

    def _classify_line(self, line: str, line_num: int) -> LogEntry | None:
        if not line or line.startswith('\r'):
            return None

        cleaned = self._clean_line(line)
        if not cleaned:
            return None

        if cleaned.startswith('[MolGen] Generating:') or re.match(r'^\s*\d+%\|', cleaned):
            return None

        level = "info"
        source = "system"

        # Priority 1: explicit log-level markers override keyword inference.
        # Handles [BT-ERROR]/[BT-WARNING] prefixes and bittensor-style "| WARNING |" fields.
        if '[BT-ERROR]' in cleaned:
            level = "error"
        elif '[BT-WARNING]' in cleaned:
            level = "warning"
        else:
            m_bt = BT_LOG_LEVEL.search(cleaned)
            if m_bt:
                bt_lvl = m_bt.group(1)
                if bt_lvl in ('ERROR', 'CRITICAL'):
                    level = "error"
                elif bt_lvl == 'WARNING':
                    level = "warning"
                # INFO/DEBUG/SUCCESS stay as "info" (default)
            else:
                # Priority 2: keyword-based inference for lines without explicit markers
                if 'ERROR' in cleaned or 'Error' in cleaned:
                    level = "error"
                elif 'WARNING' in cleaned or 'FutureWarning' in cleaned:
                    level = "warning"

        if '[Miner]' in cleaned:
            source = "miner"
        elif '[MolGen]' in cleaned:
            source = "molgen"
        elif '[ExploitWorker]' in cleaned or '[Exploit]' in cleaned:
            source = "exploit"

        return LogEntry(line_num=line_num, level=level, source=source, message=cleaned)

    def parse_log_file(self, filepath: Path, source_name: str = "main") -> list[LogEntry]:
        if not filepath.exists():
            return []

        entries = []
        try:
            content = filepath.read_text(encoding="utf-8", errors="replace")
            for i, raw_line in enumerate(content.split('\n'), 1):
                entry = self._classify_line(raw_line, i)
                if entry:
                    if source_name == "exploit":
                        entry.source = "exploit"
                    entries.append(entry)
        except Exception as e:
            logger.error(f"Failed to parse {filepath}: {e}")

        return entries

    @staticmethod
    def _parse_tqdm_time(time_str: str) -> float:
        """Convert tqdm time string (MM:SS or H:MM:SS) to seconds."""
        parts = time_str.split(':')
        if len(parts) == 2:
            return int(parts[0]) * 60 + int(parts[1])
        elif len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
        return 0.0

    def _extract_tqdm_bars(self, raw_content: str) -> list[tuple[int, float]]:
        """Extract all completed tqdm bars from raw content.

        Returns list of (total_items, elapsed_seconds) from 100% bars.
        We parse from the raw (un-cleaned) content splitting on \r to get
        the final snapshot of each progress bar.
        """
        bars = []
        for raw_line in raw_content.split('\n'):
            # tqdm writes \r-separated updates; take the last segment
            segments = raw_line.split('\r')
            for seg in reversed(segments):
                seg_clean = ANSI_ESCAPE.sub('', seg).strip()
                m = TQDM_COMPLETE.search(seg_clean)
                if m:
                    total = int(m.group(2))
                    elapsed = self._parse_tqdm_time(m.group(3))
                    # Deduplicate: skip if same (total, elapsed) as the previous bar
                    if not bars or bars[-1] != (total, elapsed):
                        bars.append((total, elapsed))
                    break  # only need the final snapshot per line
        return bars

    def _assign_tqdm_to_iteration(
        self, bars: list[tuple[int, float]], summary: IterationSummary,
    ) -> None:
        """Assign tqdm bars to an iteration.

        Heuristic: bars with total > 30 are generation, bars with total <= 30
        are scoring phases. The winner miner has 3 scoring phases per iteration.
        """
        gen_bars = [b for b in bars if b[0] > 30]
        score_bars = [b for b in bars if b[0] <= 30]

        if gen_bars:
            # Use the LAST generation bar (the one closest to the WARNING line).
            # For the first iteration, earlier bars may include initial pool seeding.
            best = gen_bars[-1]
            if summary.mol_generated == 0:
                summary.mol_generated = best[0]
            if summary.gen_time_s == 0.0:
                summary.gen_time_s = best[1]

        if score_bars and summary.score_time_s == 0.0:
            # Only take the last 3 scoring bars (the winner miner has 3 scoring
            # phases per iteration). For the first chunk, earlier scoring bars
            # may belong to initial setup.
            relevant_scores = score_bars[-3:] if len(score_bars) > 3 else score_bars
            summary.score_time_s = sum(b[1] for b in relevant_scores)

    def parse_iterations(self, filepath: Path) -> list[IterationSummary]:
        if not filepath.exists():
            return []

        iters: dict[int, IterationSummary] = {}
        content = filepath.read_text(encoding="utf-8", errors="replace")
        raw_content = content  # keep raw for tqdm parsing
        cleaned = ANSI_ESCAPE.sub('', content)

        # Track timestamps per iteration for computing duration
        iter_timestamps: dict[int, datetime] = {}
        first_timestamp: datetime | None = None

        # B03 pending buffers: TverskyFilter/Consensus appear before Metrics line
        _pending_tversky: float | None = None
        _pending_consensus: float | None = None
        # C-series pending buffers: gen/score lines appear before Metrics line
        _pending_gen: tuple[int, float] | None = None  # (mol_count, gen_time)
        _pending_score_time: float | None = None
        _pending_mol_scoring: int | None = None  # from "Scoring N molecules with PSICHIC"

        for raw_line in cleaned.split('\n'):
            # Strip [BT-INFO] prefix from monkey-patched bt.logging.info output
            line = BT_INFO_PREFIX.sub('', raw_line)
            # --- Our miner format ---
            m = ITER_GEN.search(line)
            if m:
                it = int(m.group(1))
                iters.setdefault(it, IterationSummary(iteration=it))
                iters[it].mol_generated = int(m.group(2))
                iters[it].gen_time_s = float(m.group(3))
                continue

            m = ITER_SCORE.search(line)
            if m:
                it = int(m.group(1))
                iters.setdefault(it, IterationSummary(iteration=it))
                iters[it].score_time_s = float(m.group(3)) if m.lastindex >= 3 else float(m.group(2))
                continue

            m = POOL_STATS.search(line)
            if m:
                it = int(m.group(1))
                iters.setdefault(it, IterationSummary(iteration=it))
                iters[it].duration_s = float(m.group(2))
                iters[it].total_time_s = float(m.group(3))
                iters[it].pool_avg = float(m.group(4))
                iters[it].pool_max = float(m.group(5))
                iters[it].pool_entropy = float(m.group(6))
                continue

            # --- Winner miner format: INFO lines (if logging level was enabled) ---
            m = WINNER_ITER_GEN.search(line)
            if m:
                it = int(m.group(1))
                iters.setdefault(it, IterationSummary(iteration=it))
                iters[it].mol_generated = int(m.group(2))
                iters[it].gen_time_s = float(m.group(3))
                continue

            # --- DPEX-DJA format: "candidates generated" ---
            m = DPEX_ITER_GEN.search(line)
            if m:
                it = int(m.group(1))
                iters.setdefault(it, IterationSummary(iteration=it))
                iters[it].mol_generated = int(m.group(2))
                iters[it].gen_time_s = float(m.group(3))
                continue

            m = WINNER_ITER_GPU.search(line)
            if m:
                it = int(m.group(1))
                iters.setdefault(it, IterationSummary(iteration=it))
                iters[it].score_time_s = float(m.group(2))
                continue

            # --- DPEX-DJA format: "Scoring N molecules on GPU" (no iter prefix) ---
            m = DPEX_GPU_SCORING.search(line)
            if m:
                # Associate with most recent iteration
                if iters:
                    last_it = max(iters.keys())
                    iters[last_it].mol_scored = int(m.group(1))
                continue

            # --- DPEX-DJA format: "GPU scoring time: Xs" (no iter prefix) ---
            m = DPEX_GPU_TIME.search(line)
            if m:
                if iters:
                    last_it = max(iters.keys())
                    iters[last_it].score_time_s = float(m.group(1))
                continue

            # --- C-series format: gen/score lines without iteration prefix ---
            # These appear BEFORE the Metrics line, so we buffer them.
            m = C_GEN_NO_ITER.search(line)
            if m:
                _pending_gen = (int(m.group(1)), float(m.group(2)))
                continue

            m = C_GPU_SCORE.search(line)
            if m:
                _pending_score_time = float(m.group(1))
                continue

            m = C_PSICHIC_SCORE.search(line)
            if m:
                _pending_mol_scoring = int(m.group(1))
                continue

            m = WINNER_ITER_SUMMARY.search(line)
            if m:
                it = int(m.group(1))
                iters.setdefault(it, IterationSummary(iteration=it))
                iters[it].duration_s = float(m.group(2))
                iters[it].total_time_s = float(m.group(3))
                iters[it].pool_avg = float(m.group(4))
                iters[it].pool_max = float(m.group(5))
                if m.group(6):
                    iters[it].elite_frac = float(m.group(6))
                if m.group(7):
                    iters[it].mutation_prob = float(m.group(7))
                continue

            # Winner summary V2: "Iteration X | Xs | Total: Xs | Mode: ... | Pool: avg=... max=... ent=..."
            m = WINNER_ITER_SUMMARY_V2.search(line)
            if m:
                it = int(m.group(1))
                iters.setdefault(it, IterationSummary(iteration=it))
                iters[it].duration_s = float(m.group(2))
                iters[it].total_time_s = float(m.group(3))
                iters[it].pool_avg = float(m.group(4))
                iters[it].pool_max = float(m.group(5))
                iters[it].pool_entropy = float(m.group(6))
                continue

            # --- B03 supplementary lines (buffered until next Metrics line) ---
            m = B03_TVERSKY_STATS.search(line)
            if m:
                inp, out = int(m.group(1)), int(m.group(2))
                _pending_tversky = round(out / inp, 3) if inp > 0 else None
                continue

            m = B03_CONSENSUS.search(line)
            if m:
                _pending_consensus = round(float(m.group(1)), 3)
                continue

            # --- Structured metrics line (V10/V26/V27/V28/...) ---
            m = VERSIONED_METRICS_PREFIX.search(line)
            if m:
                it = int(m.group(1))
                iters.setdefault(it, IterationSummary(iteration=it))
                kv = dict(KV_PAIR.findall(m.group(2)))
                # Capture Bittensor timestamp for wall-clock duration
                ts_m = BT_TIMESTAMP.search(line)
                if ts_m:
                    try:
                        ts = datetime.strptime(ts_m.group(1)[:23], "%Y-%m-%d %H:%M:%S.%f")
                        iter_timestamps[it] = ts
                        if first_timestamp is None:
                            first_timestamp = ts
                    except ValueError:
                        pass

                def _safe_float(key: str) -> float | None:
                    try:
                        return float(kv[key])
                    except (ValueError, KeyError):
                        return None

                def _safe_int(key: str) -> int | None:
                    try:
                        return int(kv[key])
                    except (ValueError, KeyError):
                        return None

                if "mode" in kv:
                    iters[it].mode = kv["mode"]
                v = _safe_int("ni")
                if v is not None:
                    iters[it].no_improvement_counter = v
                v = _safe_float("dup_ratio")
                if v is not None:
                    iters[it].dup_ratio = v
                v = _safe_float("mutation_prob")
                if v is not None:
                    iters[it].mutation_prob = v
                v = _safe_float("elite_frac")
                if v is not None:
                    iters[it].elite_frac = v
                v = _safe_float("exploit_yield")
                if v is not None:
                    iters[it].exploit_yield = v
                v = _safe_float("pool_max_delta")
                if v is not None:
                    iters[it].pool_max_delta = v
                # V26+ fields
                v = _safe_float("exploitability")
                if v is not None:
                    iters[it].exploitability = v
                v = _safe_float("exploitability_raw")
                if v is not None:
                    iters[it].exploitability_raw = v
                v = _safe_float("failure_decay")
                if v is not None:
                    iters[it].failure_decay = v
                v = _safe_float("reinforce_intensity")
                if v is not None:
                    iters[it].reinforce_intensity = v
                if "reinforce_floor_active" in kv:
                    iters[it].reinforce_floor_active = kv["reinforce_floor_active"] == "True"
                if "exploit_decision" in kv:
                    iters[it].exploit_decision = kv["exploit_decision"]
                if "elite_sig_changed" in kv:
                    iters[it].elite_sig_changed = kv["elite_sig_changed"] == "True"
                if "backoff_state" in kv:
                    iters[it].backoff_state = kv["backoff_state"]
                if "quality_fast" in kv:
                    iters[it].quality_fast = kv["quality_fast"] == "True"
                v = _safe_float("novelty_ratio")
                if v is not None:
                    iters[it].novelty_ratio = v
                # V29+ fields
                v = _safe_float("sim_decay_factor")
                if v is not None:
                    iters[it].sim_decay_factor = v
                v = _safe_int("cooldown_entries")
                if v is not None:
                    iters[it].cooldown_entries = v
                if "ensemble_mode" in kv:
                    iters[it].ensemble_mode = kv["ensemble_mode"] == "True"
                # V33+ fields
                v = _safe_int("pool_max_ni")
                if v is not None:
                    iters[it].pool_max_ni = v
                # V34+ fields
                v = _safe_float("vel_ema")
                if v is not None:
                    iters[it].vel_ema = v
                v = _safe_float("vel_peak")
                if v is not None:
                    iters[it].vel_peak = v
                v = _safe_int("consec_low_vel")
                if v is not None:
                    iters[it].consec_low_vel = v
                v = _safe_int("ni_ref")
                if v is not None:
                    iters[it].ni_ref = v
                if "g4_tier" in kv:
                    iters[it].g4_tier = kv["g4_tier"]
                # B01+ fields
                v = _safe_float("surrogate_r2")
                if v is not None:
                    iters[it].surrogate_r2 = v
                v = _safe_int("surrogate_samples")
                if v is not None:
                    iters[it].surrogate_samples = v
                v = _safe_float("budget_util")
                if v is not None:
                    iters[it].budget_util = v
                v = _safe_float("budget_remaining")
                if v is not None:
                    iters[it].budget_remaining = v
                # C01+ fields
                v = _safe_int("tabu_size")
                if v is not None:
                    iters[it].tabu_size = v
                v = _safe_float("rescore_gain")
                if v is not None:
                    iters[it].rescore_gain = v
                v = _safe_float("tabu_reject_ratio")
                if v is not None:
                    iters[it].tabu_reject_ratio = v
                # V35+ fields
                if "phase" in kv:
                    iters[it].phase = kv["phase"]
                v = _safe_int("exploit_reactants")
                if v is not None:
                    iters[it].exploit_reactants = v
                v = _safe_int("pool_max_flat")
                if v is not None:
                    iters[it].pool_max_flat = v
                # Score decomposition (C09+)
                v = _safe_float("target_avg")
                if v is not None:
                    iters[it].target_avg = v
                v = _safe_float("antitarget_avg")
                if v is not None:
                    iters[it].antitarget_avg = v
                # C10+ observability
                v = _safe_float("budget_pct")
                if v is not None:
                    iters[it].budget_pct = v
                v = _safe_float("isim_diversity")
                if v is not None:
                    iters[it].isim_diversity = v
                # G01+ fields (G-series)
                v = _safe_int("rxn_type")
                if v is not None:
                    iters[it].rxn_type = v
                if "difficulty" in kv:
                    iters[it].difficulty = kv["difficulty"]
                v = _safe_float("ratio")
                if v is not None:
                    iters[it].ratio = v
                v = _safe_int("rf_active")
                if v is not None:
                    iters[it].rf_active = v
                v = _safe_float("rf_filtered_pct")
                if v is not None:
                    iters[it].rf_filtered_pct = v
                v = _safe_float("rf_anti_r2")
                if v is not None:
                    iters[it].rf_anti_r2 = v
                v = _safe_int("frag_penalties")
                if v is not None:
                    iters[it].frag_penalties = v
                v = _safe_float("frag_worst_delta")
                if v is not None:
                    iters[it].frag_worst_delta = v
                v = _safe_int("entropy_guard_triggered")
                if v is not None:
                    iters[it].entropy_guard_triggered = v
                # X01+ fields (X-series: active learning / combinatorial exploration)
                v = _safe_float("ts_coverage")
                if v is not None:
                    iters[it].ts_coverage = v
                v = _safe_float("surrogate_tau")
                if v is not None:
                    iters[it].surrogate_tau = v
                v = _safe_int("surrogate_swept")
                if v is not None:
                    iters[it].surrogate_swept = v
                v = _safe_int("blocks_explored_A")
                if v is not None:
                    iters[it].blocks_explored_A = v
                v = _safe_int("blocks_explored_B")
                if v is not None:
                    iters[it].blocks_explored_B = v
                v = _safe_int("blocks_explored_C")
                if v is not None:
                    iters[it].blocks_explored_C = v
                # X23+ fields
                v = _safe_int("velocity_reanneal")
                if v is not None:
                    iters[it].velocity_reanneal = v
                # C83+ fields
                v = _safe_float("mode_eff")
                if v is not None:
                    iters[it].mode_eff = v
                v = _safe_int("polish_pass")
                if v is not None:
                    iters[it].polish_pass = v
                v = _safe_float("polish_radius")
                if v is not None:
                    iters[it].polish_radius = v
                # X42+/C62+ HA observability
                v = _safe_float("ha_avg")
                if v is not None:
                    iters[it].ha_avg = v
                v = _safe_int("ha_min")
                if v is not None:
                    iters[it].ha_min = v
                v = _safe_int("ha_max")
                if v is not None:
                    iters[it].ha_max = v
                # Fingerprint observability
                v = _safe_float("synthon_sim")
                if v is not None:
                    iters[it].synthon_sim = v
                v = _safe_float("exploit_morgan_avg")
                if v is not None:
                    iters[it].exploit_morgan_avg = v
                v = _safe_float("exploit_fcfp_avg")
                if v is not None:
                    iters[it].exploit_fcfp_avg = v
                v = _safe_float("exploit_composite_avg")
                if v is not None:
                    iters[it].exploit_composite_avg = v
                v = _safe_int("exploit_stage1_count")
                if v is not None:
                    iters[it].exploit_stage1_count = v
                v = _safe_int("surrogate_filtered")
                if v is not None:
                    iters[it].surrogate_filtered = v
                # B03 inline fingerprint fields (emitted in Metrics line)
                v = _safe_float("tversky")
                if v is not None and iters[it].synthon_sim is None:
                    iters[it].synthon_sim = v
                v = _safe_float("consensus")
                if v is not None and iters[it].exploit_composite_avg is None:
                    iters[it].exploit_composite_avg = v
                # fp_extra overflow
                _FP_FLOAT_KEYS = {"tversky", "surrogate_tau"}
                fp_extra = {}
                for fk in FP_EXTRA_KEYS:
                    fv = _safe_float(fk) if fk in _FP_FLOAT_KEYS else _safe_int(fk)
                    if fv is not None:
                        fp_extra[fk] = fv
                v = _safe_float("consensus")
                if v is not None:
                    fp_extra["consensus"] = v
                if fp_extra:
                    iters[it].fp_extra = fp_extra
                # B01 embeds pool stats in metrics line — parse if present
                v = _safe_float("pool_max")
                if v is not None:
                    iters[it].pool_max = v
                v = _safe_float("pool_avg")
                if v is not None:
                    iters[it].pool_avg = v
                # C37+: progressive anti_w — recalculate pool_avg with SN68's real 0.9 weight
                anti_w = _safe_float("anti_w")
                if (
                    anti_w is not None
                    and abs(anti_w - 0.9) > 0.01
                    and iters[it].target_avg is not None
                    and iters[it].antitarget_avg is not None
                ):
                    iters[it].pool_avg = round(
                        iters[it].target_avg - 0.9 * iters[it].antitarget_avg, 4
                    )
                v = _safe_float("pool_entropy")
                if v is not None:
                    iters[it].pool_entropy = v
                v = _safe_int("n_scored")
                if v is not None:
                    iters[it].mol_scored = v
                # C-series uses "mol_scored" instead of "n_scored"
                if iters[it].mol_scored == 0:
                    v = _safe_int("mol_scored")
                    if v is not None:
                        iters[it].mol_scored = v
                v = _safe_float("gen_time")
                if v is not None:
                    iters[it].gen_time_s = v
                v = _safe_float("score_time")
                if v is not None:
                    iters[it].score_time_s = v
                # b06: iter_time is full wall-clock iteration time (includes overhead
                # from merge_pool, surrogate.update, write_result, etc.)
                v = _safe_float("iter_time")
                if v is not None:
                    iters[it].duration_s = v
                # Apply pending buffers FIRST (C-series gen/score lines + B03 fingerprint)
                # before fallback compatibility logic.
                s = iters[it]
                # C-series pending: gen/score lines that appeared before Metrics
                if _pending_gen is not None:
                    if s.mol_generated == 0:
                        s.mol_generated = _pending_gen[0]
                    if s.gen_time_s == 0.0:
                        s.gen_time_s = _pending_gen[1]
                    _pending_gen = None
                if _pending_score_time is not None:
                    if s.score_time_s == 0.0:
                        s.score_time_s = _pending_score_time
                    _pending_score_time = None
                if _pending_mol_scoring is not None:
                    if s.mol_scored == 0:
                        s.mol_scored = _pending_mol_scoring
                    _pending_mol_scoring = None
                # B03 fingerprint: apply pending TverskyFilter / Consensus data
                if _pending_tversky is not None:
                    if s.fp_extra is None:
                        s.fp_extra = {}
                    s.fp_extra["tversky"] = _pending_tversky
                    if s.synthon_sim is None:
                        s.synthon_sim = _pending_tversky
                    _pending_tversky = None
                if _pending_consensus is not None:
                    if s.fp_extra is None:
                        s.fp_extra = {}
                    s.fp_extra["consensus"] = _pending_consensus
                    if s.exploit_composite_avg is None:
                        s.exploit_composite_avg = _pending_consensus
                    _pending_consensus = None
                # Fallback compatibility: fill legacy fields from available data.
                # Runs AFTER pending buffers so actual gen/score data takes priority.
                if s.mol_generated == 0 and (s.mol_scored or 0) > 0:
                    s.mol_generated = s.mol_scored
                if s.duration_s == 0.0 and ((s.gen_time_s or 0) > 0 or (s.score_time_s or 0) > 0):
                    s.duration_s = round((s.gen_time_s or 0) + (s.score_time_s or 0), 1)
                if s.mol_seen_before == 0 and (s.dup_ratio or 0) > 0 and (s.mol_scored or 0) > 0:
                    s.mol_seen_before = int(s.dup_ratio * s.mol_scored)
                # Dynamic capture — unknown fields go to extra_metrics
                _extra = {}
                for k, raw_v in kv.items():
                    if k not in _KNOWN_KV_KEYS:
                        try:
                            _extra[k] = int(raw_v)
                            continue
                        except ValueError:
                            pass
                        try:
                            _extra[k] = float(raw_v)
                            continue
                        except ValueError:
                            pass
                        if raw_v in ("True", "False"):
                            _extra[k] = raw_v == "True"
                        else:
                            _extra[k] = raw_v
                if _extra:
                    iters[it].extra_metrics = _extra
                continue

            # --- V10 Miner: scaffold diversity line ---
            m = SCAFFOLD_DIV.search(line)
            if m:
                it = int(m.group(1))
                iters.setdefault(it, IterationSummary(iteration=it))
                iters[it].scaffold_diversity = int(m.group(2))
                continue

            # --- Winner miner: WARNING lines (always available) ---
            # Duplicate count: "[Miner] Iteration X: Y molecules were previously seen"
            m = ITER_SEEN.search(line)
            if m:
                it = int(m.group(1))
                iters.setdefault(it, IterationSummary(iteration=it))
                iters[it].mol_seen_before = int(m.group(2))
                # Extract timestamp for this iteration
                ts_m = BT_TIMESTAMP.search(line)
                if ts_m:
                    try:
                        ts = datetime.strptime(ts_m.group(1)[:23], "%Y-%m-%d %H:%M:%S.%f")
                        iter_timestamps[it] = ts
                        if first_timestamp is None:
                            first_timestamp = ts
                    except ValueError:
                        pass
                continue

            # High duplication adaptive params
            m = HIGH_DUP.search(line)
            if m:
                # This line appears after the ITER_SEEN for the same iteration
                # Find the most recent iteration
                dup_pct = float(m.group(1))
                mut = float(m.group(2))
                elite = float(m.group(3))
                # Attach to the last known iteration
                if iters:
                    last_it = max(iters.keys())
                    iters[last_it].dup_percent = dup_pct
                    iters[last_it].mutation_prob = mut
                    iters[last_it].elite_frac = elite
                continue

        # Post-process: compute wall-clock duration_s from timestamps.
        # For iterations whose duration_s was set from POOL_STATS (which already
        # reports wall-clock time), we keep that value.  For B-series iterations
        # whose duration_s was derived as gen_time+score_time (a known under-count),
        # we overwrite with the more accurate timestamp delta.
        if iter_timestamps and first_timestamp:
            sorted_iters = sorted(iter_timestamps.keys())
            for i, it in enumerate(sorted_iters):
                ts = iter_timestamps[it]
                if it not in iters:
                    continue
                s = iters[it]
                # Compute wall-clock delta between consecutive Metrics timestamps
                if i > 0:
                    prev_ts = iter_timestamps[sorted_iters[i - 1]]
                    wall_clock = round((ts - prev_ts).total_seconds(), 1)
                else:
                    wall_clock = 0.0
                # Always set total_time_s from timestamps when available.
                # Only overwrite duration_s when wall_clock is significantly
                # larger (>20%) — this corrects the gen+score undercount for
                # older B-series miners, but preserves iter_time-based values
                # (B06+) which already include overhead.
                if s.total_time_s == 0.0:
                    s.total_time_s = round((ts - first_timestamp).total_seconds(), 1)
                if wall_clock > 0 and wall_clock > s.duration_s * 1.2:
                    s.duration_s = wall_clock
                    s.total_time_s = round((ts - first_timestamp).total_seconds(), 1)

        # --- Phase 2: Extract mol counts & timing from tqdm progress bars ---
        # Split raw content by iteration markers to assign tqdm bars
        # to the correct iteration.
        # Split raw content into chunks between iteration markers
        raw_lines = raw_content.split('\n')
        current_chunk_lines: list[str] = []

        for raw_line in raw_lines:
            cleaned_line = ANSI_ESCAPE.sub('', raw_line)
            m = _TQDM_WARN_PATTERN.search(cleaned_line)
            if not m:
                m = _TQDM_METRICS_PATTERN.search(cleaned_line)
            if m:
                iter_num = int(m.group(1))
                # Assign accumulated tqdm bars to this iteration
                if current_chunk_lines and iter_num in iters:
                    chunk_text = '\n'.join(current_chunk_lines)
                    bars = self._extract_tqdm_bars(chunk_text)
                    self._assign_tqdm_to_iteration(bars, iters[iter_num])
                current_chunk_lines = []
            else:
                current_chunk_lines.append(raw_line)

        # Handle the last chunk (after the final WARNING line) — usually
        # belongs to the next iteration that never got a WARNING
        # (no action needed since we don't have an iteration for it)

        # Post-process: fill duration_s from tqdm-derived gen_time + score_time
        # (must run AFTER tqdm assignment, which populates gen_time_s/score_time_s)
        sorted_iters = sorted(iters.values(), key=lambda x: x.iteration)
        for s in sorted_iters:
            if s.duration_s == 0.0 and (s.gen_time_s > 0 or s.score_time_s > 0):
                s.duration_s = round(s.gen_time_s + s.score_time_s, 1)

        # Fill total_time_s cumulatively for iterations that
        # have duration_s but no total_time_s (B-series / X-series miners).
        cumulative = 0.0
        for s in sorted_iters:
            if s.total_time_s == 0.0 and s.duration_s > 0:
                cumulative += s.duration_s
                s.total_time_s = round(cumulative, 1)
            elif s.total_time_s > 0:
                cumulative = s.total_time_s

        # Inject synthetic ENTROPY_FIX iteration when LastResortEntropy fired.
        # This makes the post-fix pool_avg visible in the dashboard iteration table,
        # explaining the gap between the last AL iteration and the final run score.
        lre_m = LAST_RESORT_ENTROPY.search(cleaned)
        done_m = DONE_SUMMARY.search(cleaned)
        if lre_m and done_m and sorted_iters:
            last_iter = sorted_iters[-1].iteration
            entropy_fix = IterationSummary(
                iteration=last_iter + 1,
                mode="ENTROPY_FIX",
                pool_avg=float(done_m.group(1)),
                pool_max=float(done_m.group(2)),
                pool_entropy=float(done_m.group(3)),
                extra_metrics={
                    "entropy_before_fix": float(lre_m.group(1)),
                    "n_swapped": int(lre_m.group(3)),
                },
            )
            sorted_iters.append(entropy_fix)

        return sorted_iters

    def get_logs(
        self,
        epoch_number: int,
        source: str = "all",
        level: str = "all",
        tail: int | None = None,
    ) -> dict:
        log_dir = self._resolve_log_dir(epoch_number)
        if not log_dir:
            return {"entries": [], "total": 0, "filtered": 0, "log_dir": None}

        entries: list[LogEntry] = []

        if source in ("all", "main"):
            entries.extend(self.parse_log_file(log_dir / "log.txt", "main"))
        if source in ("all", "exploit"):
            entries.extend(self.parse_log_file(log_dir / "exploit_worker.log", "exploit"))

        total = len(entries)

        if level != "all":
            entries = [e for e in entries if e.level == level]

        filtered = len(entries)

        if tail and tail > 0:
            entries = entries[-tail:]

        return {
            "entries": [e.to_dict() for e in entries],
            "total": total,
            "filtered": filtered,
            "log_dir": str(log_dir),
        }

    def extract_issues(self, entries: list[LogEntry]) -> list[dict]:
        """Extract structured issues from error log entries.

        Groups repeated errors by category and returns actionable summaries.
        """
        issue_map: dict[str, dict] = {}

        for entry in entries:
            if entry.level != "error":
                continue

            msg = entry.message
            category = "unknown_error"
            detail = msg
            suggestion = None

            m_cuda = CUDA_OOM.search(msg)
            m_scoring = SCORING_ERROR.search(msg)
            m_failed = SCORING_FAILED.search(msg)
            m_attr = ATTRIBUTE_ERROR.search(msg)

            if m_cuda:
                category = "cuda_oom"
                detail = f"Tried to allocate {m_cuda.group(1)}"
                suggestion = "PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True is now set. If OOM persists, reduce batch size or use a larger GPU."
            elif m_scoring:
                scoring_type = m_scoring.group(1)
                inner_error = m_scoring.group(2).strip()
                category = f"{scoring_type.lower()}_scoring_error"
                detail = inner_error
                if m_attr:
                    suggestion = f"Class '{m_attr.group(1)}' missing attribute '{m_attr.group(2)}' — likely a miner code / Docker image version mismatch."
            elif m_failed:
                category = "scoring_nan"
                detail = "All scores returned NaN"
                suggestion = "Check target/antitarget scoring errors above — NaN is a consequence of upstream failures."
            elif m_attr:
                category = "attribute_error"
                detail = f"'{m_attr.group(1)}' has no attribute '{m_attr.group(2)}'"
                suggestion = "Miner code references an attribute that doesn't exist in this Docker image version."

            if category not in issue_map:
                issue_map[category] = {
                    "category": category,
                    "detail": detail,
                    "count": 0,
                    "suggestion": suggestion,
                }
            issue_map[category]["count"] += 1

        return sorted(issue_map.values(), key=lambda x: x["count"], reverse=True)

    def parse_done_summary(self, filepath: Path) -> dict | None:
        """Parse the final Done. line for submitted pool_avg, pool_max, and entropy.

        Also captures LastResortEntropy fields when present.
        Returns {pool_avg, pool_max, final_entropy, entropy_fix_before?,
                 entropy_fix_after?, entropy_fix_swapped?} or None if Done. not found.
        """
        try:
            with open(filepath, encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
            tail = lines[-50:]
            result: dict | None = None
            for line in reversed(tail):
                if result is None:
                    m = DONE_SUMMARY.search(line)
                    if m:
                        result = {
                            "pool_avg": float(m.group(1)),
                            "pool_max": float(m.group(2)),
                            "final_entropy": float(m.group(3)),
                        }
            if result is None:
                return None
            for line in tail:
                m = LAST_RESORT_ENTROPY.search(line)
                if m:
                    result["entropy_fix_before"] = float(m.group(1))
                    result["entropy_fix_after"] = float(m.group(2))
                    result["entropy_fix_swapped"] = int(m.group(3))
                    break
            return result
        except Exception:
            pass
        return None

    def get_detail(self, epoch_number: int) -> dict:
        log_dir = self._resolve_log_dir(epoch_number)
        return self._get_detail_from_dir(log_dir)

    def get_detail_by_dir(self, log_dir: str | Path) -> dict:
        """Get detail from an explicit log directory (per-run isolation)."""
        p = Path(log_dir) if isinstance(log_dir, str) else log_dir
        return self._get_detail_from_dir(p if p.exists() else None)

    def _get_detail_from_dir(self, log_dir: Path | None) -> dict:
        if not log_dir:
            return {"iterations": [], "warnings": 0, "errors": 0, "issues": [], "result": None, "log_dir": None}

        log_file = log_dir / "log.txt"
        exploit_file = log_dir / "exploit_worker.log"

        iterations = self.parse_iterations(log_file)

        all_entries = self.parse_log_file(log_file, "main")
        all_entries.extend(self.parse_log_file(exploit_file, "exploit"))

        warnings = sum(1 for e in all_entries if e.level == "warning")
        errors = sum(1 for e in all_entries if e.level == "error")
        issues = self.extract_issues(all_entries)

        # Parse result.json if exists
        result = None
        result_file = log_dir / "result.json"
        if result_file.exists():
            try:
                result = json.loads(result_file.read_text(encoding="utf-8"))
                if isinstance(result, dict) and "molecules" in result:
                    result = {"molecule_count": len(result["molecules"])}
            except Exception:
                pass

        return {
            "iterations": [it.to_dict() for it in iterations],
            "warnings": warnings,
            "errors": errors,
            "issues": issues,
            "result": result,
            "log_dir": str(log_dir),
        }

    def get_logs_by_dir(self, log_dir: str | Path, source: str = "all", level: str = "all", tail: int | None = None) -> dict:
        """Get logs from an explicit log directory (per-run isolation)."""
        p = Path(log_dir) if isinstance(log_dir, str) else log_dir
        if not p.exists():
            return {"entries": [], "total": 0, "filtered": 0, "log_dir": None}

        entries: list[LogEntry] = []
        if source in ("all", "main"):
            entries.extend(self.parse_log_file(p / "log.txt", "main"))
        if source in ("all", "exploit"):
            entries.extend(self.parse_log_file(p / "exploit_worker.log", "exploit"))

        total = len(entries)
        if level != "all":
            entries = [e for e in entries if e.level == level]
        filtered = len(entries)
        if tail and tail > 0:
            entries = entries[-tail:]

        return {
            "entries": [e.to_dict() for e in entries],
            "total": total,
            "filtered": filtered,
            "log_dir": str(p),
        }


log_parser = LogParser()
