"""Governance: data provenance tracking for audit trails."""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditLog

logger = logging.getLogger("governance.provenance")


async def log_action(
    db: AsyncSession,
    action: str,
    entity_type: str = "",
    entity_id: str = "",
    details: str = "",
    trace_id: str = "",
    actor: str = "system",
) -> None:
    """Write an immutable audit entry using the provided DB session.

    Uses the same session as the caller so that all writes are part of
    a single SQLite transaction.  Opening a *separate* session caused
    deadlocks on SQLite: the caller's session held an uncommitted INSERT
    (from db.flush()), and the separate audit session would wait 30 s for
    the single-writer lock — which the caller's session would never release
    until after this function returned.  Classic circular wait.

    Trade-off: audit entries now commit/rollback together with the main
    request transaction.  For PostgreSQL or multi-writer backends the old
    separate-session approach is preferable, but SQLite requires this.
    """
    entry = AuditLog(
        trace_id=trace_id,
        actor=actor,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id),
        details=details,
    )
    db.add(entry)
    logger.info("AUDIT: %s %s/%s by %s", action, entity_type, entity_id, actor)
