"""Governance: veto gate decorators for critical operations.

LIMITATION: Gate state is loaded into process memory at import time and persisted
to a JSON file on disk. This works correctly with a single uvicorn worker. With
multiple workers, gate changes in one worker are not visible to others until they
reload. For multi-worker deployments, move gate state to the database.
"""

import functools
import json
import logging
from pathlib import Path
from typing import Any, Callable

from fastapi import HTTPException

logger = logging.getLogger("governance.veto")

_GATES_FILE = Path(__file__).resolve().parent.parent.parent / "data" / "veto_gates.json"

_DEFAULTS = {
    "allow_provision": True,
    "allow_benchmark_run": True,
    "allow_delete": True,
    "allow_collection": True,
    "allow_miner_changes": True,
    "allow_strategy_changes": True,
}


def _load_gates() -> dict:
    """Load persisted gate state, falling back to defaults."""
    if _GATES_FILE.exists():
        try:
            return {**_DEFAULTS, **json.loads(_GATES_FILE.read_text())}
        except Exception:
            pass
    return {**_DEFAULTS}


def _save_gates() -> None:
    """Persist current gate state to JSON file."""
    try:
        _GATES_FILE.parent.mkdir(parents=True, exist_ok=True)
        _GATES_FILE.write_text(json.dumps(GATES, indent=2))
    except Exception as e:
        logger.warning("Failed to persist veto gates: %s", e)


# Configurable gates — loaded from disk or defaults
GATES = _load_gates()


def veto_gate(gate_name: str):
    """Decorator that blocks execution if the named gate is closed."""

    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            if not GATES.get(gate_name, False):
                logger.warning("VETO: %s blocked by gate '%s'", func.__name__, gate_name)
                raise HTTPException(
                    status_code=403,
                    detail=f"Operation blocked by governance gate: {gate_name}",
                )
            return await func(*args, **kwargs)

        return wrapper

    return decorator


def check_gate(gate_name: str) -> None:
    """Raise HTTPException if the named gate is closed. For use in router endpoints."""
    if not GATES.get(gate_name, False):
        logger.warning("VETO: gate '%s' is closed", gate_name)
        raise HTTPException(
            status_code=403,
            detail=f"Operation blocked by governance gate: {gate_name}",
        )


def get_gate_status() -> dict:
    """Return current state of all veto gates."""
    return {**GATES}


def set_gate(gate_name: str, enabled: bool) -> None:
    """Toggle a veto gate on or off and persist to disk."""
    if gate_name not in GATES:
        raise ValueError(f"Unknown gate: {gate_name}")
    GATES[gate_name] = enabled
    _save_gates()
    logger.info("Gate '%s' set to %s (persisted)", gate_name, enabled)
