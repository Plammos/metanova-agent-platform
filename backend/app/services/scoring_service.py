"""Scoring service — wraps calculate/validate score scripts."""

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.benchmark import BenchmarkRun, RunStatus

logger = logging.getLogger(__name__)


class ScoringService:
    async def get_summary(self, db: AsyncSession) -> dict:
        result = await db.execute(
            select(BenchmarkRun)
            .where(BenchmarkRun.score.isnot(None))
            .order_by(BenchmarkRun.id.desc())
            .options(selectinload(BenchmarkRun.miner_version))
        )
        runs = list(result.scalars().all())

        if not runs:
            return {"message": "No scored runs found", "runs": []}

        scores = [r.score for r in runs if r.score is not None]
        return {
            "runs": [
                {
                    "id": r.id,
                    "epoch": r.epoch_number,
                    "score": r.score,
                    "miner_version": r.miner_version.name if r.miner_version else None,
                    "validated": bool(r.is_valid),
                    "status": r.status.value if r.status else None,
                    "started_at": r.started_at.isoformat() if r.started_at else None,
                    "molecules_processed": r.molecules_processed,
                }
                for r in runs
            ],
            "best_score": max(scores) if scores else None,
            "avg_score": sum(scores) / len(scores) if scores else None,
        }

    async def check_integrity(self, db: AsyncSession, run_id: int) -> dict:
        result = await db.execute(select(BenchmarkRun).where(BenchmarkRun.id == run_id))
        run = result.scalar_one_or_none()
        if not run:
            return {"status": "not_found"}

        checks = {
            "has_score": run.score is not None,
            "has_results": run.results_path is not None,
            "status_valid": run.status in [RunStatus.COMPLETED, RunStatus.ARCHIVED, RunStatus.VALIDATING],
        }
        return {"run_id": run_id, "integrity": checks, "passed": all(checks.values())}


scoring_service = ScoringService()
