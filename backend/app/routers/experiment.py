from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies.auth import require_api_key
from app.dependencies.db import get_db
from app.schemas.experiment import ExperimentCreate, ExperimentPatch, ExperimentRead
from app.services import experiment_service

router = APIRouter(prefix="/api/experiments", tags=["experiments"])


@router.get("", response_model=list[ExperimentRead])
async def list_experiments(
    status: str | None = Query(None),
    mutation_type: str | None = Query(None),
    origin_miner: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    rows = await experiment_service.list_experiments(db, status, mutation_type, origin_miner)
    return [ExperimentRead.from_orm_row(r) for r in rows]


@router.get("/stats")
async def get_stats(
    db: AsyncSession = Depends(get_db),
):
    return await experiment_service.stats(db)


@router.get("/{exp_id}", response_model=ExperimentRead)
async def get_experiment(
    exp_id: int,
    db: AsyncSession = Depends(get_db),
):
    row = await experiment_service.get(db, exp_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"Experiment {exp_id} not found")
    return ExperimentRead.from_orm_row(row)


@router.post("", response_model=ExperimentRead, status_code=201)
async def create_experiment(
    data: ExperimentCreate,
    db: AsyncSession = Depends(get_db),
    _key: str = Depends(require_api_key),
):
    row = await experiment_service.create(db, data)
    return ExperimentRead.from_orm_row(row)


@router.patch("/{exp_id}", response_model=ExperimentRead)
async def patch_experiment(
    exp_id: int,
    data: ExperimentPatch,
    db: AsyncSession = Depends(get_db),
    _key: str = Depends(require_api_key),
):
    try:
        row = await experiment_service.patch(db, exp_id, data)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return ExperimentRead.from_orm_row(row)
