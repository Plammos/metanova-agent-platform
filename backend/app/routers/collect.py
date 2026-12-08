"""Collection router — aggregate data collection endpoints."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies.auth import require_api_key
from app.dependencies.db import get_db
from app.middleware.provenance import log_action
from app.services.epoch_service import epoch_service

router = APIRouter(prefix="/api/collect", tags=["collection"])


@router.post("/all")
async def collect_all(
    epoch_number: int = 0,
    db: AsyncSession = Depends(get_db),
    _key: str = Depends(require_api_key),
):
    """Run epoch collection."""
    target = epoch_number or (await epoch_service.count(db)) + 1
    epoch_result = await epoch_service.collect_epoch(db, target)
    await log_action(db, action="collect_all", entity_type="epoch", entity_id=str(target))
    return {"epoch": epoch_result}
