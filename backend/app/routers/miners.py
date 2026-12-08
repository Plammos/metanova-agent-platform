"""Miner version management router."""

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies.auth import require_api_key
from app.dependencies.db import get_db
from app.middleware.provenance import log_action
from app.middleware.veto import check_gate
from app.models.miner_version import VersionStatus
from app.schemas.miner import (
    ChangelogResponse,
    MinerVersionCreate,
    MinerVersionListResponse,
    MinerVersionResponse,
    PerformanceMatrixResponse,
    RankingResponse,
)
from app.services.miner_service import miner_service

router = APIRouter(prefix="/api/miners", tags=["miners"])


@router.get("/", response_model=MinerVersionListResponse)
async def list_versions(db: AsyncSession = Depends(get_db)):
    # Auto-sync: import any new versions from registry.json (idempotent, skips existing)
    try:
        result = await miner_service.import_registry(db)
        if result.get("imported", 0) > 0:
            import logging
            logging.getLogger(__name__).info("Auto-synced %d new miner versions from registry", result["imported"])
    except Exception:
        pass  # Non-critical — don't block listing
    versions = await miner_service.list_versions(db)
    return {"count": len(versions), "versions": versions}


@router.get("/performance", response_model=PerformanceMatrixResponse)
async def performance_matrix(db: AsyncSession = Depends(get_db)):
    rows = await miner_service.get_performance_matrix(db)
    summary = {}
    if rows:
        scores = [r["our_score"] for r in rows if r["our_score"] is not None]
        summary = {
            "total_runs": len(rows),
            "best_score": max(scores) if scores else None,
            "avg_score": round(sum(scores) / len(scores), 6) if scores else None,
        }
    return {"rows": rows, "summary": summary}


@router.get("/changelog", response_model=ChangelogResponse)
async def changelog(db: AsyncSession = Depends(get_db)):
    entries = await miner_service.get_changelog(db)
    return {"entries": entries}


@router.get("/diff")
async def diff_versions(
    a: str = Query(..., description="Version A name"),
    b: str = Query(..., description="Version B name"),
    file: str = Query(..., description="Filename to diff"),
    db: AsyncSession = Depends(get_db),
):
    ver_a = await miner_service.get_version(db, a)
    ver_b = await miner_service.get_version(db, b)
    if not ver_a:
        raise HTTPException(status_code=404, detail=f"Version '{a}' not found")
    if not ver_b:
        raise HTTPException(status_code=404, detail=f"Version '{b}' not found")
    try:
        diff = miner_service.diff_versions(ver_a, ver_b, file)
        return PlainTextResponse(diff or "No differences found.")
    except ValueError:
        raise HTTPException(status_code=403, detail="Path traversal detected")
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/", response_model=MinerVersionResponse, status_code=201)
async def create_version(body: MinerVersionCreate, db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    check_gate("allow_miner_changes")
    existing = await miner_service.get_version(db, body.name)
    if existing:
        raise HTTPException(status_code=409, detail=f"Version '{body.name}' already exists")
    result = await miner_service.create_version(db, body.model_dump())
    await log_action(db, action="create_miner_version", entity_type="miner_version", entity_id=body.name)
    return result


@router.get("/ranking", response_model=RankingResponse)
async def epoch_ranking(
    epoch_number: int = Query(..., description="Epoch number to rank"),
    db: AsyncSession = Depends(get_db),
):
    result = await miner_service.get_epoch_ranking(db, epoch_number)
    if not result["entries"] and result["winner_score"] is None:
        raise HTTPException(status_code=404, detail=f"Epoch {epoch_number} not found")
    return result


@router.get("/{name}", response_model=MinerVersionResponse)
async def get_version(name: str, db: AsyncSession = Depends(get_db)):
    version = await miner_service.get_version(db, name, with_stats=True)
    if not version:
        raise HTTPException(status_code=404, detail=f"Version '{name}' not found")
    return version


@router.get("/{name}/files")
async def list_files(name: str, db: AsyncSession = Depends(get_db)):
    version = await miner_service.get_version(db, name)
    if not version:
        raise HTTPException(status_code=404, detail=f"Version '{name}' not found")
    try:
        files = miner_service.list_files(version)
        return {"version": name, "files": files}
    except ValueError:
        raise HTTPException(status_code=403, detail="Path traversal detected")


@router.get("/{name}/code/{filename:path}", response_class=PlainTextResponse)
async def get_code(name: str, filename: str, db: AsyncSession = Depends(get_db)):
    version = await miner_service.get_version(db, name)
    if not version:
        raise HTTPException(status_code=404, detail=f"Version '{name}' not found")
    try:
        content = miner_service.get_file_content(version, filename)
        return PlainTextResponse(content)
    except ValueError:
        raise HTTPException(status_code=403, detail="Path traversal detected")
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.patch("/{name}/status")
async def update_status(name: str, status: VersionStatus, db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    check_gate("allow_miner_changes")
    version = await miner_service.update_status(db, name, status.value)
    if not version:
        raise HTTPException(status_code=404, detail=f"Version '{name}' not found")
    await log_action(db, action="update_miner_status", entity_type="miner_version", entity_id=name, details=f"status={status.value}")
    return {"name": name, "status": version.status.value}


@router.post("/{name}/promote")
async def promote_version(name: str, db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    check_gate("allow_miner_changes")
    result = await miner_service.promote_version(db, name)
    if result["status"] == "not_found":
        raise HTTPException(status_code=404, detail=f"Version '{name}' not found")
    await log_action(db, action="promote_miner_version", entity_type="miner_version", entity_id=name)
    return result


@router.post("/import-registry")
async def import_registry(db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    result = await miner_service.import_registry(db)
    await log_action(db, action="import_miner_registry", entity_type="miner_version", details=f"imported={result.get('imported', 0)}")
    return result
