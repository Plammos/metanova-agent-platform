"""Miner version domain model."""

import enum
from datetime import datetime, timezone

from sqlalchemy import JSON, Column, DateTime, Enum, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from app.database import Base


class VersionStatus(str, enum.Enum):
    BASELINE = "baseline"
    CANDIDATE = "candidate"
    CHAMPION = "champion"
    RETIRED = "retired"
    DEPRECATED = "deprecated"  # legacy registry value — treated as retired
    ACTIVE = "active"           # legacy registry value — treated as candidate


class MinerVersion(Base):
    __tablename__ = "miner_versions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, unique=True, nullable=False, index=True)  # "v1", "v2", etc.
    status = Column(Enum(VersionStatus), default=VersionStatus.CANDIDATE)
    parent_name = Column(String, ForeignKey("miner_versions.name"), nullable=True)
    origin = Column(String)                    # e.g. "winner_epoch_20487"
    hypothesis = Column(String, nullable=True)
    mutation = Column(Text, nullable=True)      # What changed
    notes = Column(Text, nullable=True)
    code_hash = Column(JSON, nullable=True)     # {filename: sha256}
    path = Column(String, nullable=True)        # relative path in data/miners/
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    # ORM relationships
    parent = relationship("MinerVersion", remote_side="MinerVersion.name",
                          foreign_keys=[parent_name], uselist=False)
    benchmark_runs = relationship("BenchmarkRun", back_populates="miner_version")
