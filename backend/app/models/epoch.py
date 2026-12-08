"""Epoch domain model — enriched with Blueprint competition data."""

from datetime import datetime, timezone

from sqlalchemy import JSON, Column, DateTime, Float, Integer, String, func

from app.database import Base


class Epoch(Base):
    __tablename__ = "epochs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    epoch_number = Column(Integer, unique=True, nullable=False, index=True)
    competition_id = Column(Integer, index=True)
    block = Column(Integer)
    tempo = Column(Integer)
    allowed_reaction = Column(String)

    # Target proteins (UniProt IDs)
    target_proteins = Column(JSON)
    antitarget_proteins = Column(JSON)

    # Competition config
    antitarget_weight = Column(Float)
    num_molecules = Column(Integer)
    entropy_threshold = Column(Float)
    threshold_to_win = Column(Float)
    min_heavy_atoms = Column(Integer)
    min_rotatable_bonds = Column(Integer)
    max_rotatable_bonds = Column(Integer)
    time_budget = Column(Integer)

    # Leaderboard summary
    best_score = Column(Float)
    best_uid = Column(Integer)
    miner_count = Column(Integer)

    raw_data = Column(JSON)
    challenge_data = Column(JSON)  # Full input.json: {config, challenge}
    competition_created_at = Column(DateTime)
    collected_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), onupdate=func.now(), nullable=True)
    source = Column(String, default="blueprint")
