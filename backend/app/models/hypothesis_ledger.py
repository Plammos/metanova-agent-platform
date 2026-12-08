from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from app.database import Base


def _utcnow():
    return datetime.now(timezone.utc)


class HypothesisLedger(Base):
    __tablename__ = "hypothesis_ledger"

    id                  = Column(Integer, primary_key=True, autoincrement=True)
    h_id                = Column(String,  unique=True, nullable=False, index=True)
    origin_run_id       = Column(Integer, ForeignKey("benchmark_runs.id"), nullable=False)
    text                = Column(Text,    nullable=False)
    symptom             = Column(Text,    nullable=False)
    root_cause          = Column(Text,    nullable=False)
    mechanism           = Column(Text,    nullable=False)
    counter_hypothesis  = Column(Text,    nullable=True)
    quantified_estimate = Column(Text,    nullable=True)
    status              = Column(String,  nullable=False, default="PENDING")
    predicate           = Column(Text,    nullable=True)   # JSON string
    target_run_id       = Column(Integer, nullable=True)
    resolved_run_id     = Column(Integer, nullable=True)
    evidence            = Column(Text,    nullable=True)   # JSON string
    created_at          = Column(DateTime, default=_utcnow)
    updated_at          = Column(DateTime, default=_utcnow, onupdate=_utcnow)

    origin_run = relationship("BenchmarkRun", back_populates="hypotheses", foreign_keys=[origin_run_id])
