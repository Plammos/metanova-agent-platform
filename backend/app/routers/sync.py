"""Blueprint sync router — bulk import from Blueprint API."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies.auth import require_api_key
from app.dependencies.db import get_db
from app.middleware.provenance import log_action
from app.middleware.veto import veto_gate
from app.services.epoch_service import epoch_service

router = APIRouter(prefix="/api/sync", tags=["sync"])


@router.post("/blueprint")
@veto_gate("allow_collection")
async def sync_blueprint(
    force: bool = Query(False, description="Force re-sync of all epochs even if already synced"),
    db: AsyncSession = Depends(get_db),
    _key: str = Depends(require_api_key),
):
    """Sync all competitions from Blueprint API into DB."""
    epochs_result = await epoch_service.sync_all(db, force=force)
    await log_action(db, action="sync_blueprint", entity_type="system", details=f"epochs={epochs_result.get('created',0)}")
    return {"epochs": epochs_result}


@router.post("/blueprint/epochs")
@veto_gate("allow_collection")
async def sync_blueprint_epochs(
    force: bool = Query(False, description="Force re-sync even if epochs already exist"),
    db: AsyncSession = Depends(get_db),
    _key: str = Depends(require_api_key),
):
    """Sync only epochs/competitions from Blueprint API."""
    result = await epoch_service.sync_all(db, force=force)
    await log_action(db, action="sync_epochs", entity_type="epoch", details=str(result))
    return result


@router.post("/grafana/reactions")
@veto_gate("allow_collection")
async def sync_grafana_reactions(db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    """Enrich epochs with allowed_reaction from Grafana Loki logs."""
    result = await epoch_service.enrich_with_grafana(db)
    await log_action(db, action="sync_grafana_reactions", entity_type="epoch", details=str(result))
    return result


@router.post("/full")
@veto_gate("allow_collection")
async def sync_full(
    force: bool = Query(False, description="Force re-sync of everything"),
    db: AsyncSession = Depends(get_db),
    _key: str = Depends(require_api_key),
):
    """Full pipeline: Blueprint epochs → Grafana reactions."""
    epochs = await epoch_service.sync_all(db, force=force)
    reactions = await epoch_service.enrich_with_grafana(db)
    await log_action(db, action="sync_full", entity_type="system", details=f"epochs={epochs.get('created',0)}")
    return {"epochs": epochs, "reactions": reactions}
