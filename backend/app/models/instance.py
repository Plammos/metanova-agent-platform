"""GPU Instance domain model."""

import enum
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Enum, Float, Integer, String, Text
from sqlalchemy.orm import relationship

from app.database import Base


class InstanceStatus(str, enum.Enum):
    PENDING = "pending"
    PROVISIONING = "provisioning"
    ACTIVE = "active"
    SETTING_UP = "setting_up"
    READY = "ready"
    RUNNING = "running"
    ERROR = "error"
    EXPIRED = "expired"
    DELETED = "deleted"


class Instance(Base):
    __tablename__ = "instances"

    id = Column(Integer, primary_key=True, autoincrement=True)
    shade_id = Column(String, unique=True, index=True)
    name = Column(String)
    ip = Column(String)
    gpu_type = Column(String)
    gpu_count = Column(Integer, default=1)
    status = Column(Enum(InstanceStatus), default=InstanceStatus.PENDING, index=True)
    hourly_cost = Column(Float)
    provider = Column(String, default="shadeform")
    ssh_port = Column(Integer, default=22)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    deleted_at = Column(DateTime)
    activated_at = Column(DateTime)  # when Shadeform reports "active" (billing starts)
    setup_completed_at = Column(DateTime)
    setup_result = Column(Text)
    expires_at = Column(DateTime)
    error_message = Column(String, nullable=True)
    auto_setup = Column(Boolean, default=False, server_default="0", nullable=False)
    auto_config = Column(Text, nullable=True)  # JSON: benchmark params
    auto_setup_progress = Column(Text, nullable=True)  # JSON: pipeline step tracking

    # ORM relationships
    benchmark_runs = relationship("BenchmarkRun", back_populates="instance")
