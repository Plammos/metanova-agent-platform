"""Epoch collection service — fetches from Blueprint API and enriches with leaderboard data."""

import logging
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.blueprint_api import blueprint_client
from app.models.epoch import Epoch

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "epochs"


class EpochService:
    """Wrapper for router compatibility."""

    async def list_epochs(self, db: AsyncSession, skip: int = 0, limit: int = 50) -> list:
        from sqlalchemy import desc
        stmt = select(Epoch).order_by(desc(Epoch.epoch_number)).offset(skip).limit(limit)
        result = await db.execute(stmt)
        return list(result.scalars().all())

    async def count(self, db: AsyncSession) -> int:
        from sqlalchemy import func
        result = await db.execute(select(func.count()).select_from(Epoch))
        return result.scalar() or 0

    async def get_epoch(self, db: AsyncSession, epoch_number: int):
        stmt = select(Epoch).where(Epoch.epoch_number == epoch_number)
        result = await db.execute(stmt)
        return result.scalar_one_or_none()

    async def collect_epoch(self, db: AsyncSession, epoch_number: int, force: bool = False) -> dict:
        return await collect_epoch(db, epoch_number, force=force)

    async def sync_all(self, db: AsyncSession, force: bool = False) -> dict:
        return await sync_all(db, force)

    async def enrich_with_grafana(self, db: AsyncSession) -> dict:
        return await enrich_with_grafana(db)

    async def get_or_build_input(self, db: AsyncSession, epoch_number: int) -> dict | None:
        return await get_or_build_input(db, epoch_number)

    async def delete_epoch(self, db: AsyncSession, epoch_number: int) -> dict:
        """Delete an epoch and its associated data."""
        epoch = await self.get_epoch(db, epoch_number)
        if not epoch:
            return None
        await db.delete(epoch)
        await db.commit()
        # Clean up data directory
        epoch_dir = DATA_DIR / f"epoch_{epoch_number}"
        if epoch_dir.exists():
            import shutil
            shutil.rmtree(epoch_dir, ignore_errors=True)
        logger.info("Deleted epoch %d", epoch_number)
        return {"epoch_number": epoch_number, "deleted": True}


epoch_service = EpochService()


async def enrich_with_grafana(db: AsyncSession) -> dict:
    """Enrich epochs with allowed_reaction from Grafana Loki logs."""
    from app.clients.grafana import grafana_client

    reactions = await grafana_client.get_allowed_reactions(hours_back=336)
    if not reactions:
        return {"status": "no_reactions_found", "updated": 0}

    updated = 0
    for epoch_number, reaction in reactions.items():
        stmt = select(Epoch).where(Epoch.epoch_number == epoch_number)
        result = await db.execute(stmt)
        epoch = result.scalar_one_or_none()

        if epoch and not epoch.allowed_reaction:
            epoch.allowed_reaction = reaction
            updated += 1

    await db.commit()
    return {
        "status": "enriched",
        "updated": updated,
        "total_reactions": len(reactions),
        "reactions": {str(k): v for k, v in sorted(reactions.items(), reverse=True)},
    }


async def collect_epoch(db: AsyncSession, epoch_number: int, force: bool = False) -> dict:
    """Collect a single epoch's data from Blueprint API + leaderboard + Grafana reaction."""

    # Check if already exists and skip if not forced
    stmt = select(Epoch).where(Epoch.epoch_number == epoch_number)
    result = await db.execute(stmt)
    existing = result.scalar_one_or_none()

    if existing and existing.miner_count and existing.miner_count > 0 and not force:
        return {"status": "skipped", "epoch": epoch_number, "reason": "already collected (use force=True to re-collect)"}

    comp = await blueprint_client.get_competition_by_epoch(epoch_number)
    if not comp:
        return {"status": "not_found", "epoch": epoch_number}

    epoch_data = _parse_competition(comp)

    # Enrich with leaderboard data
    comp_id = comp.get("id")
    if comp_id:
        try:
            lb = await blueprint_client.get_leaderboard(comp_id)
            epoch_data["miner_count"] = len(lb)
        except Exception as e:
            logger.warning("Leaderboard fetch failed for comp %s: %s", comp_id, e)

    # Enrich with allowed_reaction from Grafana Loki
    try:
        from app.clients.grafana import grafana_client
        reactions = await grafana_client.get_allowed_reactions(hours_back=336)
        if epoch_number in reactions:
            epoch_data["allowed_reaction"] = reactions[epoch_number]
            logger.info("Found allowed_reaction for epoch %d: %s", epoch_number, reactions[epoch_number])
    except Exception as e:
        logger.warning("Grafana reaction enrichment failed for epoch %d: %s", epoch_number, e)

    # Upsert
    if existing:
        for k, v in epoch_data.items():
            if v is not None:
                setattr(existing, k, v)
        await db.commit()
        return {"status": "updated", "epoch": epoch_number, "allowed_reaction": epoch_data.get("allowed_reaction")}

    epoch = Epoch(**epoch_data)
    db.add(epoch)
    await db.commit()
    return {"status": "created", "epoch": epoch_number, "allowed_reaction": epoch_data.get("allowed_reaction")}


async def sync_all(db: AsyncSession, force: bool = False) -> dict:
    """Bulk import all competitions from Blueprint API with leaderboard enrichment."""

    comps = await blueprint_client.get_competitions(limit=100)
    created, updated, skipped = 0, 0, 0

    for comp in comps:
        epoch_number = comp.get("epoch")
        if not epoch_number:
            continue

        # Check if epoch already fully synced (has leaderboard data)
        stmt = select(Epoch).where(Epoch.epoch_number == epoch_number)
        result = await db.execute(stmt)
        existing = result.scalar_one_or_none()

        if existing and existing.miner_count and existing.miner_count > 0 and not force:
            skipped += 1
            continue

        epoch_data = _parse_competition(comp)

        # Enrich with leaderboard data
        comp_id = comp.get("id")
        if comp_id:
            try:
                lb = await blueprint_client.get_leaderboard(comp_id)
                epoch_data["miner_count"] = len(lb)
            except Exception as e:
                logger.warning("Leaderboard fetch for comp %s failed: %s", comp_id, e)

        if existing:
            for k, v in epoch_data.items():
                if v is not None:
                    setattr(existing, k, v)
            updated += 1
        else:
            db.add(Epoch(**epoch_data))
            created += 1

    await db.commit()

    # Auto-enrich with Grafana reactions after syncing
    grafana_result = {}
    try:
        grafana_result = await enrich_with_grafana(db)
        logger.info("Auto-enriched reactions after sync: %s", grafana_result)
    except Exception as e:
        logger.warning("Grafana auto-enrichment failed during sync: %s", e)

    return {
        "status": "synced", "created": created, "updated": updated,
        "skipped": skipped, "total": len(comps),
        "reactions_enriched": grafana_result.get("updated", 0),
    }


async def build_input_json(epoch: Epoch) -> dict:
    """Build the complete miner input.json from epoch data.

    Resolves UniProt protein IDs to amino acid sequences and includes
    the allowed_reaction if available.
    """
    from app.clients import uniprot

    target_ids = epoch.target_proteins or []
    antitarget_ids = epoch.antitarget_proteins or []

    target_seqs = await uniprot.resolve_sequences(target_ids)
    antitarget_seqs = await uniprot.resolve_sequences(antitarget_ids)

    # Filter out None sequences
    target_seqs = [s for s in target_seqs if s]
    antitarget_seqs = [s for s in antitarget_seqs if s]

    challenge: dict = {
        "target_sequences": target_seqs,
        "antitarget_sequences": antitarget_seqs,
    }

    if epoch.allowed_reaction:
        challenge["allowed_reaction"] = epoch.allowed_reaction

    return {
        "config": {
            "antitarget_weight": epoch.antitarget_weight or 0.9,
            "entropy_min_threshold": epoch.entropy_threshold or 0.25,
            "min_heavy_atoms": epoch.min_heavy_atoms or 20,
            "min_rotatable_bonds": epoch.min_rotatable_bonds or 1,
            "max_rotatable_bonds": epoch.max_rotatable_bonds or 10,
            "num_molecules": epoch.num_molecules or 100,
        },
        "challenge": challenge,
    }


async def get_or_build_input(db: AsyncSession, epoch_number: int) -> dict | None:
    """Get existing challenge_data or build it live and cache in DB."""
    stmt = select(Epoch).where(Epoch.epoch_number == epoch_number)
    result = await db.execute(stmt)
    epoch = result.scalar_one_or_none()

    if not epoch:
        return None

    # Return cached data if available, but ensure allowed_reaction is current
    if epoch.challenge_data:
        data = epoch.challenge_data
        challenge = data.get("challenge", {})

        # Don't use cache if target_sequences is empty but epoch has target proteins
        if not challenge.get("target_sequences") and epoch.target_proteins:
            logger.warning(
                "Epoch %d: cached challenge_data has empty target_sequences but DB has target_proteins %s — rebuilding",
                epoch_number, epoch.target_proteins,
            )
            epoch.challenge_data = None
            await db.commit()
        else:
            # Inject latest allowed_reaction from DB if the cache is missing it
            if epoch.allowed_reaction:
                if challenge.get("allowed_reaction") != epoch.allowed_reaction:
                    challenge["allowed_reaction"] = epoch.allowed_reaction
                    data["challenge"] = challenge
                    epoch.challenge_data = data
                    await db.commit()
            return data

    # Build it live
    input_data = await build_input_json(epoch)

    # Only cache if target sequences resolved successfully
    target_seqs = input_data.get("challenge", {}).get("target_sequences", [])
    if target_seqs or not epoch.target_proteins:
        epoch.challenge_data = input_data
        await db.commit()
    else:
        logger.warning(
            "Epoch %d: target sequence resolution failed for %s — NOT caching broken result",
            epoch_number, epoch.target_proteins,
        )

    return input_data


def _parse_competition(comp: dict) -> dict:
    """Map Blueprint API competition fields to Epoch model."""
    created_at = comp.get("createdAt")
    if created_at and isinstance(created_at, str):
        try:
            created_at = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        except ValueError:
            created_at = None

    return {
        "epoch_number": comp.get("epoch"),
        "competition_id": comp.get("id"),
        "target_proteins": comp.get("targetProteins"),
        "antitarget_proteins": comp.get("antitargetProteins"),
        "antitarget_weight": comp.get("antitargetWeight"),
        "num_molecules": comp.get("numMolecules"),
        "entropy_threshold": comp.get("entropyThreshold"),
        "threshold_to_win": comp.get("thresholdToWin"),
        "min_heavy_atoms": comp.get("minHeavyAtoms"),
        "min_rotatable_bonds": comp.get("minRotatableBonds"),
        "max_rotatable_bonds": comp.get("maxRotatableBonds"),
        "time_budget": comp.get("timeBudget"),
        "best_score": comp.get("winnerScore"),
        "best_uid": comp.get("winnerUid"),
        "competition_created_at": created_at,
        "collected_at": datetime.now(timezone.utc),
        "source": "blueprint",
    }
