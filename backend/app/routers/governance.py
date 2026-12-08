"""Governance router — gates, audit log, workflow state."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies.auth import require_api_key
from app.dependencies.db import get_db
from app.middleware.provenance import log_action
from app.middleware.veto import GATES, get_gate_status, set_gate
from app.models.audit import AuditLog

router = APIRouter(prefix="/api/governance", tags=["governance"])


@router.get("/gates")
async def list_gates():
    """Return current veto gate status."""
    return get_gate_status()


@router.post("/gates/{gate_name}")
async def toggle_gate(gate_name: str, enabled: bool = True, db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    """Toggle a veto gate on or off."""
    try:
        set_gate(gate_name, enabled)
        await log_action(db, action="toggle_gate", entity_type="gate", entity_id=gate_name, details=f"enabled={enabled}")
        return {"gate": gate_name, "enabled": enabled}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/audit")
async def list_audit(skip: int = 0, limit: int = 50, db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    """Return recent audit log entries."""
    result = await db.execute(
        select(AuditLog).order_by(AuditLog.timestamp.desc()).offset(skip).limit(limit)
    )
    entries = result.scalars().all()
    return {
        "count": len(entries),
        "entries": [
            {
                "id": e.id,
                "timestamp": str(e.timestamp),
                "trace_id": e.trace_id,
                "actor": e.actor,
                "action": e.action,
                "entity_type": e.entity_type,
                "entity_id": e.entity_id,
                "details": e.details,
            }
            for e in entries
        ],
    }


@router.get("/workflow/state")
async def workflow_state(db: AsyncSession = Depends(get_db)):
    """Return current workflow state: gates + recent audit summary."""
    return {
        "gates": get_gate_status(),
        "all_gates_open": all(GATES.values()),
    }
