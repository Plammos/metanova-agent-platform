"""Knowledge pattern domain model.

SCHEDULED FOR REMOVAL - This model is dormant (0 rows, no service/router/frontend).
Will be dropped in migration 003. Functionality has been replaced by strategy_insights.
"""

from datetime import datetime, timezone

from sqlalchemy import JSON, Column, DateTime, Float, Integer, String

from app.database import Base


class KnowledgePattern(Base):
    __tablename__ = "knowledge_patterns"

    id = Column(Integer, primary_key=True, autoincrement=True)
    category = Column(String, nullable=False, index=True)
    name = Column(String, nullable=False)
    description = Column(String)
    parameters = Column(JSON)
    confidence = Column(Float)
    source_run_id = Column(Integer)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
