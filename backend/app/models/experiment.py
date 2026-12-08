from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from app.database import Base


def _utcnow():
    return datetime.now(timezone.utc)


class Experiment(Base):
    __tablename__ = "experiments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, nullable=False)
    description = Column(Text, nullable=False)
    priority = Column(String, nullable=False)
    confidence_pct = Column(Integer, nullable=False)
    effort_min = Column(Integer)
    is_contrarian = Column(Boolean, default=False)
    mutation_type = Column(String, nullable=False)
    source = Column(String, nullable=False, default="ANALYSIS")

    expected_metrics = Column(Text)
    status = Column(String, nullable=False, default="PROPOSED")
    failure_reason = Column(String)

    origin_run_id = Column(Integer)
    origin_miner = Column(String, nullable=False)

    impl_miner = Column(String)
    impl_run_id = Column(Integer)
    epoch_tested = Column(Integer)
    actual_metrics = Column(Text)

    lesson = Column(Text)
    failure_category = Column(String, nullable=True)
    success_mechanism = Column(String, nullable=True)
    parent_experiment_id = Column(Integer, ForeignKey("experiments.id"))

    parent_experiment = relationship("Experiment", remote_side=[id])

    created_at = Column(DateTime, default=_utcnow)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow)
