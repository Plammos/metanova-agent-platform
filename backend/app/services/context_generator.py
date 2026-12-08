"""Context Generator — Layer 2 of the analytical intelligence pipeline.

Writes data/context/pre-analysis.md.
"""
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy import text as sa_text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import async_session
from app.models.hypothesis_ledger import HypothesisLedger

logger = logging.getLogger(__name__)

PRE_ANALYSIS_LINE_BUDGET = 90
PATTERN_THRESHOLD_RATIO = 0.65
PATTERN_THRESHOLD_N = 4


PATTERN_DEFINITIONS = {
    "pattern_early_exploit": {
        "description": "EXPLOIT antes de iter 15 → pool_max_delta final negativo",
        "check": lambda row: (
            row.get("first_exploit_iter") is not None
            and row["first_exploit_iter"] < 15
            and (row.get("final_pool_max_delta") or 0) < 0
        ),
    },
    "pattern_ensemble_speed": {
        "description": "ensemble_pct > 25% → convergence_speed baixo (< 40 iters)",
        "check": lambda row: (
            (row.get("ensemble_pct") or 0) > 0.25
            and (row.get("convergence_speed") or 999) < 40
        ),
    },
    "pattern_high_stagnation": {
        "description": "stagnation_ratio > 0.6 → exploit_roi negativo ou zero",
        "check": lambda row: (
            (row.get("stagnation_ratio") or 0) > 0.6
            and (row.get("exploit_roi") or 0) <= 0
        ),
    },
    "pattern_sim_decay_roi": {
        "description": "sim_decay_active_pct > 40% → exploit_roi positivo",
        "check": lambda row: (
            (row.get("sim_decay_active_pct") or 0) > 0.4
            and (row.get("exploit_roi") or 0) > 0
        ),
    },
    "pattern_low_reinforce": {
        "description": "reinforce_active_pct < 10% → stagnation_ratio alto (> 0.5)",
        "check": lambda row: (
            (row.get("reinforce_active_pct") or 0) < 0.10
            and (row.get("stagnation_ratio") or 0) > 0.5
        ),
    },
    "pattern_high_budget_stagnation": {
        "description": "budget_util > 90% + stagnation_ratio > 0.5 → orçamento gasto sem progresso",
        "check": lambda row: (
            (row.get("budget_util") or 0) > 0.90
            and (row.get("stagnation_ratio") or 0) > 0.5
        ),
    },
    "pattern_surrogate_overfit": {
        "description": "surrogate_r2 peak > 0.85 + stagnation_ratio > 0.4 → possível overfit",
        "check": lambda row: (
            (row.get("surrogate_r2_peak") or 0) > 0.85
            and (row.get("stagnation_ratio") or 0) > 0.4
        ),
    },
}


class ContextGenerator:
    def __init__(
        self,
        pre_analysis_path: Path | None = None,
    ):
        self.pre_analysis_path = pre_analysis_path or (
            Path(settings.data_dir) / "context" / "pre-analysis.md"
        )

    async def generate(self, run_id: int, epoch_number: int | None = None) -> None:
        """Full pipeline: fetch → write pre-analysis.md."""
        async with async_session() as db:
            patterns = await self._fetch_patterns(db, epoch_number=epoch_number)
            hypotheses = await self._fetch_hypotheses(db)
            await self._resolve_pending_hypotheses(db, run_id)

        content = self._render_pre_analysis(run_id, patterns, hypotheses)

        lines = content.splitlines()
        if len(lines) > PRE_ANALYSIS_LINE_BUDGET:
            logger.warning(
                "context_generator: pre-analysis.md exceeded budget (%d lines) — truncating",
                len(lines),
            )
            content = "\n".join(lines[:PRE_ANALYSIS_LINE_BUDGET])

        self.pre_analysis_path.parent.mkdir(parents=True, exist_ok=True)
        self.pre_analysis_path.write_text(content, encoding="utf-8")
        logger.info("context_generator: wrote pre-analysis.md (%d lines)", len(lines))

    async def _fetch_patterns(
        self, db: AsyncSession, epoch_number: int | None = None
    ) -> list[dict]:
        sql = "SELECT id FROM benchmark_runs WHERE status='COMPLETED'"
        params = {}
        if epoch_number is not None:
            sql += " AND epoch_number = :epoch"
            params["epoch"] = epoch_number
        sql += " ORDER BY id DESC LIMIT 15"
        run_ids_result = await db.execute(sa_text(sql), params)
        run_ids = [row[0] for row in run_ids_result]
        if len(run_ids) < PATTERN_THRESHOLD_N:
            return []

        # Collect once, evaluate all patterns against the same data
        run_data = await self._collect_pattern_data(db, run_ids)
        published = []
        for pattern_id, defn in PATTERN_DEFINITIONS.items():
            result = self._evaluate_pattern(pattern_id, defn, run_data)
            if result["publish"]:
                published.append(result)
        return published

    async def _collect_pattern_data(self, db: AsyncSession, run_ids: list[int]) -> list[dict]:
        """Collect per-run epoch-agnostic metric aggregates for pattern detection.

        Uses a single GROUP BY query instead of N per-run queries.
        SUM(pool_max_delta) is correct: sum of sequential deltas = total change (telescoping).
        """
        if not run_ids:
            return []
        placeholders = ", ".join(f":rid_{i}" for i in range(len(run_ids)))
        params = {f"rid_{i}": rid for i, rid in enumerate(run_ids)}
        result = await db.execute(sa_text(f"""
            SELECT
                run_id,
                MIN(CASE WHEN mode LIKE 'EXPLOIT%' THEN iteration END) AS first_exploit_iter,
                SUM(pool_max_delta)                                    AS final_pool_max_delta,
                SUM(CASE WHEN ensemble_mode THEN 1 ELSE 0 END) * 1.0
                    / NULLIF(COUNT(*), 0)                             AS ensemble_pct,
                SUM(CASE WHEN pool_max_delta = 0 THEN 1 ELSE 0 END) * 1.0
                    / NULLIF(COUNT(*), 0)                             AS stagnation_ratio,
                SUM(CASE WHEN mode LIKE 'EXPLOIT%' THEN pool_max_delta ELSE 0 END)
                    / NULLIF(SUM(CASE WHEN mode LIKE 'EXPLOIT%' THEN 1 ELSE 0 END), 0)
                                                                      AS exploit_roi,
                SUM(CASE WHEN sim_decay_factor IS NOT NULL
                         AND sim_decay_factor < 0.95 THEN 1 ELSE 0 END) * 1.0
                    / NULLIF(COUNT(*), 0)                             AS sim_decay_active_pct,
                SUM(CASE WHEN reinforce_intensity IS NOT NULL
                         AND reinforce_intensity > 0.10 THEN 1 ELSE 0 END) * 1.0
                    / NULLIF(COUNT(*), 0)                             AS reinforce_active_pct,
                MAX(budget_util)                                      AS budget_util,
                MAX(surrogate_r2)                                     AS surrogate_r2_peak
            FROM benchmark_iterations
            WHERE run_id IN ({placeholders})
            GROUP BY run_id
        """), params)
        return [dict(row) for row in result.mappings()]

    def _evaluate_pattern(self, pattern_id: str, defn: dict, run_data: list[dict]) -> dict:
        hits = sum(1 for row in run_data if defn["check"](row))
        total = len(run_data)
        ratio = hits / total if total > 0 else 0.0
        return {
            "id": pattern_id,
            "description": defn["description"],
            "hits": hits,
            "total": total,
            "ratio": ratio,
            "publish": total >= PATTERN_THRESHOLD_N and ratio >= PATTERN_THRESHOLD_RATIO,
        }

    async def _fetch_hypotheses(self, db: AsyncSession) -> list[dict]:
        # Two separate queries to avoid missing PENDING due to LIMIT
        pending_result = await db.execute(
            select(HypothesisLedger)
            .where(HypothesisLedger.status == "PENDING")
            .order_by(HypothesisLedger.id.desc())
        )
        pending = list(pending_result.scalars().all())

        resolved_result = await db.execute(
            select(HypothesisLedger)
            .where(HypothesisLedger.status != "PENDING")
            .order_by(HypothesisLedger.id.desc())
            .limit(3)
        )
        resolved = list(resolved_result.scalars().all())

        combined = (pending + resolved)[:8]
        return [
            {"h_id": r.h_id, "text": r.text, "status": r.status,
             "origin_run_id": r.origin_run_id}
            for r in combined
        ]

    async def _resolve_pending_hypotheses(self, db: AsyncSession, run_id: int) -> None:
        """Auto-resolve hypotheses with simple predicates against this run's metrics."""
        from app.services.log_parser import log_parser as _log_parser

        log_path = Path(settings.data_dir) / "runs" / f"run_{run_id}" / "log.txt"
        iterations = _log_parser.parse_iterations(log_path)
        if not iterations:
            return

        # Compute basic metrics from iterations (replaces old strategy_analyzer._aggregate)
        pool_max_timeline = [it.pool_max or 0.0 for it in iterations]
        iter_count = len(iterations)

        # Stagnation ratio
        if iter_count > 1:
            stag_count = sum(
                1 for i, val in enumerate(pool_max_timeline[1:], start=1)
                if abs(val - pool_max_timeline[i - 1]) < 1e-6
            )
            stagnation_ratio = stag_count / iter_count
        else:
            stagnation_ratio = 0.0

        # Exploit ROI: average pool_max_delta during EXPLOIT iterations
        exploit_deltas = [
            it.pool_max_delta for it in iterations
            if it.mode and "EXPLOIT" in it.mode and it.pool_max_delta is not None
        ]
        exploit_roi = sum(exploit_deltas) / len(exploit_deltas) if exploit_deltas else 0.0

        # Pool avg growth rate
        first_avg = iterations[0].pool_avg or 0.0
        last_avg = iterations[-1].pool_avg or 0.0
        pool_avg_growth_rate = last_avg - first_avg

        run_metrics = {
            "exploit_roi":       exploit_roi,
            "stagnation_ratio":  stagnation_ratio,
            "mode_efficiency":   pool_avg_growth_rate,
            "convergence_speed": None,
            "pool_avg_gain":     pool_avg_growth_rate,
            "budget_util": iterations[-1].budget_util if iterations else None,
            "surrogate_r2_peak": max((i.surrogate_r2 for i in iterations if i.surrogate_r2), default=None),
            "composite_avg_peak": max((i.exploit_composite_avg for i in iterations if i.exploit_composite_avg is not None), default=None),
            "diversify_pool_avg_delta": (
                iterations[-1].pool_avg - next((i.pool_avg for i in reversed(iterations) if i.mode and 'SURROGATE' in i.mode), iterations[-1].pool_avg)
                if iterations and iterations[-1].pool_avg is not None else None
            ),
        }

        result = await db.execute(
            select(HypothesisLedger).where(HypothesisLedger.status == "PENDING")
        )
        pending = result.scalars().all()

        for h in pending:
            if not h.predicate:
                continue
            predicate = json.loads(h.predicate)
            resolution = evaluate_predicate(predicate, run_metrics)
            if resolution != "PENDING":
                h.status = resolution
                h.resolved_run_id = run_id
                h.evidence = json.dumps(
                    {k: v for k, v in run_metrics.items() if v is not None}
                )
                logger.info("context_generator: resolved %s → %s", h.h_id, resolution)

        await db.commit()

    def _render_pre_analysis(
        self,
        run_id: int,
        patterns: list[dict],
        hypotheses: list[dict],
    ) -> str:
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        lines = [
            f"# Pre-Analysis Context — Run {run_id} | {ts}",
            "> Auto-gerado por context_generator.py. Não editar manualmente.",
            "",
            "## Cross-Run Patterns (last 15 runs)",
            "",
        ]
        if patterns:
            for p in patterns[:8]:
                lines.append(
                    f"- [{p['id']}] {p['description']} ({p['hits']}/{p['total']} runs)"
                )
        else:
            lines.append("- Nenhum padrão com n≥4 e ratio≥0.65 detectado ainda.")

        lines += ["", "## Hypothesis Ledger (active + recent)", ""]
        if hypotheses:
            lines.append("| ID | Run | Status | Hipótese |")
            lines.append("|---|---|---|---|")
            for h in hypotheses:
                text_preview = h["text"][:60] + ("…" if len(h["text"]) > 60 else "")
                lines.append(
                    f"| {h['h_id']} | run_{h['origin_run_id']} | {h['status']} | {text_preview} |"
                )
        else:
            lines.append("_Nenhuma hipótese registrada ainda._")

        lines += [
            "",
            "> ⚠ Limitação: confidence mede correlação, não causalidade isolada.",
        ]
        return "\n".join(lines)


# ── Module-level helpers (also used in tests) ──────────────────────────────────

_OPS = {
    ">":  lambda a, b: a > b,
    "<":  lambda a, b: a < b,
    ">=": lambda a, b: a >= b,
    "<=": lambda a, b: a <= b,
    "==": lambda a, b: a == b,
}


def evaluate_predicate(predicate: dict, run_metrics: dict) -> str:
    """Returns VALIDATED, REFUTED, or PENDING (antecedent not met or data absent)."""
    if_c = predicate.get("if_clause", {})
    then_c = predicate.get("then_clause", {})
    if_val = run_metrics.get(if_c.get("metric"))
    then_val = run_metrics.get(then_c.get("metric"))
    if if_val is None or then_val is None:
        return "PENDING"
    if not _OPS[if_c["op"]](if_val, if_c["value"]):
        return "PENDING"
    return "VALIDATED" if _OPS[then_c["op"]](then_val, then_c["value"]) else "REFUTED"
