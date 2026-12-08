import json
import logging
import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.hypothesis_ledger import HypothesisLedger
from app.schemas.hypothesis import HypothesisCreate, HypothesisPatch

logger = logging.getLogger(__name__)


async def _next_h_id(db: AsyncSession) -> str:
    result = await db.execute(select(HypothesisLedger.h_id))
    all_ids = [r[0] for r in result.all()]
    max_num = 0
    for hid in all_ids:
        match = re.match(r"^H(\d+)", hid)
        if match:
            max_num = max(max_num, int(match.group(1)))
    return f"H{max_num + 1}"


async def create(db: AsyncSession, data: HypothesisCreate) -> HypothesisLedger:
    h_id = await _next_h_id(db)
    row = HypothesisLedger(
        h_id=h_id,
        origin_run_id=data.origin_run_id,
        text=data.text,
        symptom=data.symptom,
        root_cause=data.root_cause,
        mechanism=data.mechanism,
        counter_hypothesis=data.counter_hypothesis,
        quantified_estimate=data.quantified_estimate,
        predicate=json.dumps(data.predicate.model_dump()) if data.predicate else None,
        target_run_id=data.target_run_id,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    logger.info("hypothesis_service: created %s for run_id=%s", h_id, data.origin_run_id)
    return row


async def list_by_status(db: AsyncSession, status: str | None = None) -> list[HypothesisLedger]:
    q = select(HypothesisLedger)
    if status:
        q = q.where(HypothesisLedger.status == status)
    result = await db.execute(q.order_by(HypothesisLedger.id.desc()))
    return list(result.scalars().all())


async def patch(db: AsyncSession, h_id: str, data: HypothesisPatch) -> HypothesisLedger:
    result = await db.execute(select(HypothesisLedger).where(HypothesisLedger.h_id == h_id))
    row = result.scalar_one_or_none()
    if not row:
        raise ValueError(f"{h_id} not found")
    if data.status is not None:
        row.status = data.status
    if data.resolved_run_id is not None:
        row.resolved_run_id = data.resolved_run_id
    if data.evidence is not None:
        row.evidence = json.dumps(data.evidence)
    await db.commit()
    await db.refresh(row)
    return row
