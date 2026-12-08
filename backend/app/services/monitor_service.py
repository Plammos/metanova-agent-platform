"""WebSocket monitor service — streams real benchmark progress from the database."""

import asyncio
import json
import logging

from fastapi import WebSocket
from sqlalchemy import func, select

from app.database import async_session
from app.models.benchmark import BenchmarkRun, RunStatus
from app.models.benchmark_iteration import BenchmarkIteration

logger = logging.getLogger(__name__)

POLL_INTERVAL_S = 2.0
TERMINAL_STATES = {RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.INTERRUPTED, RunStatus.ARCHIVED}


class MonitorService:
    async def stream_progress(self, websocket: WebSocket, run_id: int):
        """Stream real-time benchmark progress from DB to WebSocket client.

        Polls the database every POLL_INTERVAL_S seconds for:
         - BenchmarkRun status and summary metrics
         - Latest BenchmarkIteration count and scores
        Stops when the run reaches a terminal state.
        """
        await websocket.accept()
        try:
            while True:
                async with async_session() as db:
                    run = (
                        await db.execute(
                            select(BenchmarkRun).where(BenchmarkRun.id == run_id)
                        )
                    ).scalar_one_or_none()

                    if not run:
                        await websocket.send_text(
                            json.dumps({"run_id": run_id, "status": "not_found", "error": "Run does not exist"})
                        )
                        break

                    # Count persisted iterations
                    iter_count = (
                        await db.execute(
                            select(func.count()).select_from(BenchmarkIteration).where(
                                BenchmarkIteration.run_id == run_id
                            )
                        )
                    ).scalar() or 0

                    # Latest iteration metrics
                    latest = None
                    if iter_count > 0:
                        latest = (
                            await db.execute(
                                select(BenchmarkIteration)
                                .where(BenchmarkIteration.run_id == run_id)
                                .order_by(BenchmarkIteration.iteration.desc())
                                .limit(1)
                            )
                        ).scalar_one_or_none()

                    total_expected = run.timeout_seconds // 18 if run.timeout_seconds else 100  # ~18s per iteration

                    progress = {
                        "run_id": run_id,
                        "status": run.status.value if isinstance(run.status, RunStatus) else str(run.status),
                        "iteration": iter_count,
                        "total": total_expected,
                        "progress_pct": min(round(iter_count / max(total_expected, 1) * 100, 1), 100),
                        "pool_avg": run.pool_avg,
                        "pool_max": run.pool_max,
                        "molecules_processed": run.molecules_processed or 0,
                        "score": run.score,
                    }

                    if latest:
                        progress.update({
                            "latest_pool_avg": latest.pool_avg,
                            "latest_pool_max": latest.pool_max,
                            "latest_mol_generated": latest.mol_generated,
                            "latest_mode": latest.mode,
                        })

                    await websocket.send_text(json.dumps(progress))

                    # Check terminal state
                    current_status = run.status if isinstance(run.status, RunStatus) else RunStatus(run.status)
                    if current_status in TERMINAL_STATES:
                        await websocket.send_text(
                            json.dumps({
                                "run_id": run_id,
                                "status": current_status.value,
                                "final": True,
                                "score": run.score,
                                "pool_avg": run.pool_avg,
                                "pool_max": run.pool_max,
                                "iteration_count": run.iteration_count,
                            })
                        )
                        break

                await asyncio.sleep(POLL_INTERVAL_S)

        except Exception as e:
            logger.error("Monitor error for run %d: %s", run_id, e)
        finally:
            try:
                await websocket.close()
            except Exception:
                pass


monitor_service = MonitorService()
