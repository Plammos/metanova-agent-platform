"""GPU Instance lifecycle router."""

import json as _json
import logging
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import StreamingResponse

from app.clients.shadeform import shadeform_client
from app.dependencies.auth import require_api_key
from app.dependencies.db import get_db
from app.middleware.provenance import log_action
from app.middleware.veto import veto_gate
from app.schemas.instance import AdoptRequest, ExtendRequest, InstanceListResponse, InstanceResponse, ProvisionRequest
from app.services.instance_service import instance_service

logger = logging.getLogger(__name__)

DEFAULT_HOURLY_RATE = 0.60
BALANCE_FILE = Path(__file__).resolve().parent.parent.parent / "data" / "credit_balance.json"

router = APIRouter(prefix="/api/instances", tags=["instances"])


# --- Credit balance helpers ---

def _read_balance() -> dict:
    if BALANCE_FILE.exists():
        try:
            return _json.loads(BALANCE_FILE.read_text())
        except Exception:
            pass
    return {"balance": None, "updated_at": None, "cost_baseline": 0.0}


def _write_balance(balance: float, cost_baseline: float = 0.0, hours_baseline: float = 0.0) -> dict:
    BALANCE_FILE.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "balance": balance,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "cost_baseline": cost_baseline,
        "hours_baseline": hours_baseline,
    }
    BALANCE_FILE.write_text(_json.dumps(data, indent=2))
    return data


class BalanceUpdate(BaseModel):
    balance: float


@router.get("/balance")
async def get_balance(_key: str = Depends(require_api_key)):
    """Get manually-set credit balance."""
    return _read_balance()


@router.post("/balance")
async def set_balance(req: BalanceUpdate, db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    """Set credit balance manually. Snapshots current total_cost as baseline."""
    # Compute current total cost from ALL instances to use as baseline.
    # Only spending accrued AFTER this point will be deducted from the new balance.
    from app.models.instance import Instance as _Inst
    now = datetime.now(timezone.utc)
    result = await db.execute(select(_Inst).limit(500))
    instances = list(result.scalars().all())
    total_cost = 0.0
    total_hours = 0.0
    for inst in instances:
        rate = inst.hourly_cost if inst.hourly_cost is not None else DEFAULT_HOURLY_RATE
        if rate > 10:
            rate = rate / 100.0
        started = inst.activated_at or inst.created_at
        if started and started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        ended = inst.deleted_at
        if ended and ended.tzinfo is None:
            ended = ended.replace(tzinfo=timezone.utc)
        if started:
            runtime_hours = (ended or now).timestamp() - started.timestamp()
            runtime_hours = runtime_hours / 3600
        else:
            runtime_hours = 0.0
        total_cost += runtime_hours * rate
        total_hours += runtime_hours

    data = _write_balance(
        req.balance,
        cost_baseline=round(total_cost, 4),
        hours_baseline=round(total_hours, 4),
    )
    logger.info(f"Credit balance set to ${req.balance:.2f} (cost_baseline=${total_cost:.2f}, hours_baseline={total_hours:.2f}h)")
    return data


@router.get("/", response_model=InstanceListResponse)
async def list_instances(skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200), db: AsyncSession = Depends(get_db)):
    instances = await instance_service.list_instances(db, skip=skip, limit=limit)
    count = await instance_service.count(db)
    return InstanceListResponse(count=count, instances=[InstanceResponse.model_validate(i) for i in instances])


@router.get("/costs")
async def instance_costs(db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    """Compute runtime cost for every instance and attempt to fetch Shadeform balance."""
    now = datetime.now(timezone.utc)
    # Include ALL instances (even DELETED) so their costs are counted in total_cost.
    # Without this, deleting an instance would make its cost vanish and the credit
    # balance would revert to the manually-entered value.
    from app.models.instance import Instance
    result = await db.execute(
        select(Instance).order_by(Instance.created_at.desc()).limit(500)
    )
    instances = list(result.scalars().all())

    cost_items = []
    total_cost = 0.0
    total_hours = 0.0

    for inst in instances:
        rate = inst.hourly_cost if inst.hourly_cost is not None else DEFAULT_HOURLY_RATE
        # Shadeform API returns hourly_price in cents (e.g. 60 = $0.60/hr).
        # Normalize: any rate > 10 is almost certainly in cents.
        if rate > 10:
            rate = rate / 100.0
        started = inst.activated_at or inst.created_at
        if started and started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        ended = inst.deleted_at
        if ended and ended.tzinfo is None:
            ended = ended.replace(tzinfo=timezone.utc)

        if started:
            runtime_delta = (ended or now) - started
            runtime_hours = round(runtime_delta.total_seconds() / 3600, 4)
        else:
            runtime_hours = 0.0

        cost = round(runtime_hours * rate, 4)
        total_cost += cost
        total_hours += runtime_hours

        cost_items.append({
            "id": inst.id,
            "name": inst.name,
            "status": inst.status.value if hasattr(inst.status, "value") else str(inst.status),
            "hourly_cost": rate,
            "runtime_hours": round(runtime_hours, 2),
            "cost": round(cost, 2),
            "started_at": started.isoformat() if started else None,
            "ended_at": ended.isoformat() if ended else None,
            "is_active": ended is None and inst.status and str(inst.status) not in ("deleted", "error", "expired"),
        })

    # Manual credit balance
    credit = _read_balance()
    manual_balance = credit.get("balance")
    cost_baseline = credit.get("cost_baseline", 0.0)
    hours_baseline = credit.get("hours_baseline", 0.0)
    spending_since_set = round(max(0, total_cost - cost_baseline), 2)
    hours_since_set = round(max(0, total_hours - hours_baseline), 2)
    remaining_balance = None
    if manual_balance is not None:
        remaining_balance = round(manual_balance - spending_since_set, 2)

    # Try Shadeform API balance as extra info
    shade_balance = None
    shade_hourly_burn = None
    try:
        bd = await shadeform_client.get_balance()
        if bd and bd.get("balance") is not None:
            shade_balance = bd["balance"]
            shade_hourly_burn = bd.get("hourly_burn")
    except Exception:
        pass

    return {
        "total_cost": round(total_cost, 2),
        "spending_since_set": spending_since_set,
        "hours_since_set": hours_since_set,
        "total_hours": round(total_hours, 2),
        "default_hourly_rate": DEFAULT_HOURLY_RATE,
        "balance": manual_balance,
        "remaining_balance": remaining_balance,
        "balance_available": manual_balance is not None,
        "balance_updated_at": credit.get("updated_at"),
        "shade_balance": shade_balance,
        "shade_hourly_burn": shade_hourly_burn,
        "instances": cost_items,
    }


@router.post("/reset-blacklist")
async def reset_blacklist(_key: str = Depends(require_api_key)):
    """Clear TensorDock location blacklist and batch allocation tracking."""
    from app.clients.tensordock import (
        _location_blacklist,
        clear_batch_allocated,
        get_blacklisted_locations,
    )
    before = len(get_blacklisted_locations())
    _location_blacklist.clear()
    clear_batch_allocated()
    return {"cleared_blacklist": before, "status": "ok"}


@router.get("/{instance_id}", response_model=InstanceResponse)
async def get_instance(instance_id: int, db: AsyncSession = Depends(get_db)):
    instance = await instance_service.get_instance(db, instance_id)
    if not instance:
        raise HTTPException(status_code=404, detail="Instance not found")
    return InstanceResponse.model_validate(instance)


@router.get("/{instance_id}/status")
async def check_status(instance_id: int, db: AsyncSession = Depends(get_db)):
    return await instance_service.check_status(db, instance_id)


@router.post("/provision", response_model=InstanceResponse)
@veto_gate("allow_provision")
async def provision(req: ProvisionRequest, db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    """Provision a new RTX4090 GPU instance (immutable validator config)."""
    # Build auto_config dict if auto_benchmark is requested
    auto_config = None
    if req.auto_benchmark:
        # epoch_number is resolved at auto-benchmark start time (not provision time)
        # to ensure the latest epoch is used even if provision happens before sync.
        # Store the user-provided value (or None for "resolve latest at runtime").
        auto_config = {
            "auto_benchmark": True,
            "code_source": req.benchmark_code_source,
            "miner_version_id": req.benchmark_miner_version_id,
            "epoch_number": req.benchmark_epoch_number,  # None = resolve at start time
            "timeout_seconds": req.benchmark_timeout_seconds,
        }

    try:
        instance = await instance_service.provision(
            db,
            name=req.name,
            time_limit_hours=req.time_limit_hours,
            auto_setup=req.auto_setup,
            auto_config=auto_config,
            provider=req.provider,
            gpu_model=req.gpu_model,
        )
    except RuntimeError as e:
        logger.warning(f"Provision failed: {e}")
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        logger.error(f"Provision error: {e}")
        raise HTTPException(status_code=503, detail=f"Provision failed: {e}")

    await log_action(db, action="provision_instance", entity_type="instance", entity_id=str(instance.id), details=req.name)

    # Commit DB before background task — background task opens a NEW session
    # and needs the placeholder to exist in the committed DB.
    await db.commit()

    # TensorDock: placeholder created — fire background provision (+ auto_setup if enabled)
    # (Shadeform instances start as PROVISIONING and get picked up by periodic sync)
    if req.provider == "tensordock":
        import traceback as _tb
        _debug_path = Path(__file__).resolve().parent.parent.parent / "logs" / "provision_debug.log"
        try:
            from app.main import _fire_tensordock_provision
            with open(_debug_path, "a") as _df:
                _df.write(f"[ROUTER] About to fire provision for instance {instance.id}\n")
            fired = _fire_tensordock_provision(instance.id, auto_setup=req.auto_setup)
            with open(_debug_path, "a") as _df:
                _df.write(f"[ROUTER] fire result: {fired}\n")
            logger.info("TensorDock provision fire result for instance %d: %s", instance.id, fired)
        except Exception as _e:
            with open(_debug_path, "a") as _df:
                _df.write(f"[ROUTER] EXCEPTION: {_e}\n{_tb.format_exc()}\n")
            raise

    return InstanceResponse.model_validate(instance)


@router.post("/{instance_id}/setup", status_code=202)
@veto_gate("allow_provision")
async def setup(instance_id: int, db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    """Trigger instance setup as background task. Returns 202 immediately."""
    instance = await instance_service.get_instance(db, instance_id)
    if not instance:
        raise HTTPException(status_code=404, detail="Instance not found")
    if not instance.ip:
        raise HTTPException(status_code=400, detail="Instance has no IP address")

    from app.models.instance import InstanceStatus
    if instance.status in (InstanceStatus.DELETED, InstanceStatus.EXPIRED):
        raise HTTPException(status_code=400, detail=f"Cannot setup instance in {instance.status.value} state")
    if instance.status == InstanceStatus.SETTING_UP:
        raise HTTPException(status_code=409, detail="Setup already in progress")

    # Mark SETTING_UP immediately so frontend sees the transition
    instance.status = InstanceStatus.SETTING_UP
    await db.commit()

    from app.main import _fire_manual_setup
    _fire_manual_setup(instance_id)

    await log_action(db, action="setup_instance", entity_type="instance", entity_id=str(instance_id))
    return {"status": "accepted", "message": "Setup started in background"}


@router.get("/{instance_id}/setup/stream")
async def setup_stream(instance_id: int, db: AsyncSession = Depends(get_db)):
    """SSE stream of setup progress — each step emits events in real-time."""
    return StreamingResponse(
        instance_service.setup_stream(db, instance_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/{instance_id}/setup/logs")
async def setup_logs(instance_id: int, db: AsyncSession = Depends(get_db)):
    """Return persisted setup result for an instance."""
    instance = await instance_service.get_instance(db, instance_id)
    if not instance:
        raise HTTPException(status_code=404, detail="Instance not found")
    if not instance.setup_result:
        return {"status": "not_configured", "message": "Setup has not been run yet"}
    import json
    return json.loads(instance.setup_result)


@router.patch("/{instance_id}/extend", response_model=InstanceResponse)
async def extend_instance(instance_id: int, req: ExtendRequest, db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    """Extend an instance's expiration deadline."""
    try:
        result = await instance_service.extend(db, instance_id, req.extra_hours)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    await log_action(db, action="extend_instance", entity_type="instance",
                     entity_id=str(instance_id), details=f"+{req.extra_hours}h")
    return InstanceResponse.model_validate(result)


@router.post("/adopt", response_model=InstanceResponse)
@veto_gate("allow_provision")
async def adopt(req: AdoptRequest, db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    instance = await instance_service.adopt(db, ip=req.ip, name=req.name, gpu_type=req.gpu_type, provider=req.provider, shade_id=req.shade_id, hourly_cost=req.hourly_cost)
    await log_action(db, action="adopt_instance", entity_type="instance", entity_id=str(instance.id), details=f"{req.ip} ({req.name})")
    return InstanceResponse.model_validate(instance)



@router.post("/sync")
@veto_gate("allow_provision")
async def sync_instances(db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    """Sync local instances with Shadeform API (auto-delete ghosts, update status)."""
    result = await instance_service.sync_with_provider(db)
    await log_action(db, action="sync_instances", entity_type="system", details=str(result))

    # Fire auto-setup pipelines for newly-active instances (same as periodic sync)
    from app.main import _fire_auto_setup
    for inst_id in result.get("auto_setup_triggered", []):
        _fire_auto_setup(inst_id)

    return result


@router.post("/prune")
@veto_gate("allow_delete")
async def prune_test_data(db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    """Delete all instances with provider='manual' or name='test-node'."""
    result = await instance_service.prune_test_data(db)
    await log_action(db, action="prune_test_data", entity_type="system", details=str(result))
    return result


@router.delete("/{instance_id}")
@veto_gate("allow_delete")
async def delete_instance(instance_id: int, db: AsyncSession = Depends(get_db), _key: str = Depends(require_api_key)):
    instance = await instance_service.get_instance(db, instance_id)
    if not instance:
        raise HTTPException(status_code=404, detail="Instance not found")
    await log_action(db, action="delete_instance", entity_type="instance", entity_id=str(instance_id))
    return await instance_service.delete(db, instance_id)
