"""Score analytics and integrity router."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies.auth import require_api_key
from app.dependencies.db import get_db
from app.middleware.provenance import log_action
from app.schemas.benchmark import ScoreSummaryResponse
from app.services.scoring_service import scoring_service

router = APIRouter(prefix="/api/scores", tags=["scores"])


@router.get("/summary", response_model=ScoreSummaryResponse)
async def score_summary(db: AsyncSession = Depends(get_db)):
    return await scoring_service.get_summary(db)


@router.post("/integrity/{run_id}")
async def check_integrity(run_id: int, db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    result = await scoring_service.check_integrity(db, run_id)
    await log_action(db, action="check_integrity", entity_type="run", entity_id=str(run_id))
    return result
