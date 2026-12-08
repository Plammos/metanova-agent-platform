import json
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.experiment import Experiment
from app.schemas.experiment import ExperimentCreate, ExperimentPatch

logger = logging.getLogger(__name__)


async def create(db: AsyncSession, data: ExperimentCreate) -> Experiment:
    row = Experiment(
        name=data.name,
        description=data.description,
        priority=data.priority,
        confidence_pct=data.confidence_pct,
        effort_min=data.effort_min,
        is_contrarian=data.is_contrarian,
        mutation_type=data.mutation_type,
        source=data.source,
        expected_metrics=json.dumps([m.model_dump() for m in data.expected_metrics])
            if data.expected_metrics else None,
        origin_run_id=data.origin_run_id,
        origin_miner=data.origin_miner,
        parent_experiment_id=data.parent_experiment_id,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    logger.info("experiment created: id=%d name=%s origin=%s", row.id, row.name, row.origin_miner)
    return row


async def patch(db: AsyncSession, exp_id: int, data: ExperimentPatch) -> Experiment:
    result = await db.execute(select(Experiment).where(Experiment.id == exp_id))
    row = result.scalar_one_or_none()
    if not row:
        raise ValueError(f"Experiment {exp_id} not found")
    for field in ("status", "failure_reason", "impl_miner", "impl_run_id",
                  "epoch_tested", "lesson", "confidence_pct",
                  "failure_category", "success_mechanism"):
        val = getattr(data, field)
        if val is not None:
            setattr(row, field, val)
    if data.actual_metrics is not None:
        row.actual_metrics = json.dumps(data.actual_metrics)
    await db.commit()
    await db.refresh(row)
    return row


async def list_experiments(
    db: AsyncSession,
    status: str | None = None,
    mutation_type: str | None = None,
    origin_miner: str | None = None,
) -> list[Experiment]:
    q = select(Experiment)
    if status:
        q = q.where(Experiment.status == status)
    if mutation_type:
        q = q.where(Experiment.mutation_type == mutation_type)
    if origin_miner:
        q = q.where(Experiment.origin_miner == origin_miner)
    result = await db.execute(q.order_by(Experiment.id.desc()))
    return list(result.scalars().all())


async def get(db: AsyncSession, exp_id: int) -> Experiment | None:
    result = await db.execute(select(Experiment).where(Experiment.id == exp_id))
    return result.scalar_one_or_none()


async def stats(db: AsyncSession) -> dict[str, Any]:
    all_rows = await list_experiments(db)

    by_status: dict[str, int] = {}
    by_type: dict[str, dict] = {}
    high_conf_tried = 0
    high_conf_success = 0
    low_conf_tried = 0
    low_conf_success = 0

    for row in all_rows:
        by_status[row.status] = by_status.get(row.status, 0) + 1

        t = row.mutation_type
        if t not in by_type:
            by_type[t] = {"total": 0, "success": 0, "failure": 0}
        by_type[t]["total"] += 1
        if row.status == "SUCCESS":
            by_type[t]["success"] += 1
        elif row.status == "FAILURE":
            by_type[t]["failure"] += 1

        if row.status in ("SUCCESS", "FAILURE", "NEUTRAL"):
            if row.confidence_pct >= 70:
                high_conf_tried += 1
                if row.status == "SUCCESS":
                    high_conf_success += 1
            else:
                low_conf_tried += 1
                if row.status == "SUCCESS":
                    low_conf_success += 1

    for t_data in by_type.values():
        evaluated = t_data["success"] + t_data["failure"]
        t_data["rate"] = round(t_data["success"] / evaluated, 2) if evaluated > 0 else None

    by_failure_cat: dict[str, int] = {}
    for row in all_rows:
        if row.failure_category:
            by_failure_cat[row.failure_category] = by_failure_cat.get(row.failure_category, 0) + 1

    return {
        "total": len(all_rows),
        "by_status": by_status,
        "by_type": by_type,
        "confidence_calibration": {
            "high_conf_success_rate": round(high_conf_success / high_conf_tried, 2) if high_conf_tried else None,
            "low_conf_success_rate": round(low_conf_success / low_conf_tried, 2) if low_conf_tried else None,
        },
        "by_failure_category": by_failure_cat,
    }
