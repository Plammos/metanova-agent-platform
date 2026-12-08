"""Epoch collection router."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies.auth import require_api_key
from app.dependencies.db import get_db
from app.middleware.provenance import log_action
from app.middleware.veto import veto_gate
from app.schemas.epoch import EpochCollectRequest, EpochCollectResponse, EpochListResponse, EpochResponse
from app.services.epoch_service import epoch_service

router = APIRouter(prefix="/api/epochs", tags=["epochs"])


@router.get("/", response_model=EpochListResponse)
async def list_epochs(skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200), db: AsyncSession = Depends(get_db)):
    epochs = await epoch_service.list_epochs(db, skip=skip, limit=limit)
    count = await epoch_service.count(db)
    return EpochListResponse(count=count, epochs=[EpochResponse.model_validate(e) for e in epochs])


@router.get("/{epoch_number}", response_model=EpochResponse)
async def get_epoch(epoch_number: int, db: AsyncSession = Depends(get_db)):
    epoch = await epoch_service.get_epoch(db, epoch_number)
    if not epoch:
        raise HTTPException(status_code=404, detail=f"Epoch {epoch_number} not found")
    return EpochResponse.model_validate(epoch)


@router.post("/collect", response_model=EpochCollectResponse)
@veto_gate("allow_collection")
async def collect_epoch(req: EpochCollectRequest, db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    epoch_number = req.epoch_number
    if epoch_number is None:
        from app.clients.blueprint_api import blueprint_client
        epoch_number = await blueprint_client.get_latest_epoch()
    result = await epoch_service.collect_epoch(db, epoch_number=epoch_number, force=req.force)
    await log_action(db, action="collect_epoch", entity_type="epoch", entity_id=str(epoch_number), details=result.get("status", ""))
    return EpochCollectResponse(**result)


@router.get("/{epoch_number}/input")
async def get_epoch_input(epoch_number: int, db: AsyncSession = Depends(get_db)):
    """Get or build the miner input.json for a specific epoch."""
    data = await epoch_service.get_or_build_input(db, epoch_number)
    if data is None:
        raise HTTPException(status_code=404, detail=f"Epoch {epoch_number} not found")
    return data


@router.delete("/{epoch_number}")
async def delete_epoch(epoch_number: int, db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    result = await epoch_service.delete_epoch(db, epoch_number)
    if not result:
        raise HTTPException(status_code=404, detail=f"Epoch {epoch_number} not found")
    await log_action(db, action="delete_epoch", entity_type="epoch", entity_id=str(epoch_number))
    return result

