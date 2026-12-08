from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies.auth import require_api_key
from app.dependencies.db import get_db
from app.schemas.hypothesis import HypothesisCreate, HypothesisPatch, HypothesisRead
from app.services import hypothesis_service

router = APIRouter(prefix="/api/hypotheses", tags=["hypothesis"])


@router.post("", response_model=HypothesisRead, status_code=201)
async def create_hypothesis(
    data: HypothesisCreate,
    db: AsyncSession = Depends(get_db),
    _key: str = Depends(require_api_key),
):
    return await hypothesis_service.create(db, data)


@router.get("", response_model=list[HypothesisRead])
async def list_hypotheses(
    status: str | None = None,
    db: AsyncSession = Depends(get_db),
    _key: str = Depends(require_api_key),
):
    return await hypothesis_service.list_by_status(db, status)


@router.patch("/{h_id}", response_model=HypothesisRead)
async def patch_hypothesis(
    h_id: str,
    data: HypothesisPatch,
    db: AsyncSession = Depends(get_db),
    _key: str = Depends(require_api_key),
):
    try:
        return await hypothesis_service.patch(db, h_id, data)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
