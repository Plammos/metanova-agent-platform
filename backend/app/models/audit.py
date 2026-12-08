"""AuditLog domain model — immutable audit trail for governance operations."""

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Integer, String, Text

from app.database import Base


class AuditLog(Base):
    """Immutable audit trail for governance-critical operations."""

    __tablename__ = "audit_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    trace_id = Column(String(24), index=True)
    actor = Column(String(64), default="system")
    action = Column(String(64), nullable=False, index=True)
    entity_type = Column(String(32))
    entity_id = Column(String(64))
    details = Column(Text)
