"""Miner version management service."""

import json
import logging
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.benchmark import BenchmarkRun
from app.models.epoch import Epoch
from app.models.miner_version import MinerVersion, VersionStatus

logger = logging.getLogger(__name__)

REGISTRY_PATH = Path(settings.data_dir) / "miners" / "registry.json"


class MinerService:
    @staticmethod
    def _topo_sort(versions_data: dict) -> list[str]:
        """Topological sort: parents before children. Stable order within each level."""
        result = []
        remaining = set(versions_data.keys())

        while remaining:
            # Find versions whose parent is already placed (or has no parent)
            ready = sorted(
                n for n in remaining
                if versions_data[n].get("parent") is None
                or versions_data[n]["parent"] not in remaining
            )
            if not ready:
                # Cycle or missing parent — add remaining in sorted order
                result.extend(sorted(remaining))
                break
            result.extend(ready)
            remaining -= set(ready)

        return result

    async def list_versions(self, db: AsyncSession) -> list[MinerVersion]:
        result = await db.execute(
            select(MinerVersion).order_by(MinerVersion.created_at.desc())
        )
        versions = list(result.scalars().all())
        await self._attach_stats(db, versions)
        return versions

    async def get_version(
        self, db: AsyncSession, name: str, *, with_stats: bool = False
    ) -> MinerVersion | None:
        result = await db.execute(
            select(MinerVersion).where(MinerVersion.name == name)
        )
        version = result.scalar_one_or_none()
        if version and with_stats:
            await self._attach_stats(db, [version])
        return version

    @staticmethod
    async def _attach_stats(db: AsyncSession, versions: list[MinerVersion]) -> None:
        """Batch-attach run_count/best_score/last_run_id to versions."""
        ids = [v.id for v in versions]
        if not ids:
            return
        stats_q = await db.execute(
            select(
                BenchmarkRun.miner_version_id,
                func.count().label("run_count"),
                func.max(BenchmarkRun.pool_avg).label("best_score"),
                func.max(BenchmarkRun.id).label("last_run_id"),
            )
            .where(BenchmarkRun.miner_version_id.in_(ids))
            .group_by(BenchmarkRun.miner_version_id)
        )
        stats_map = {row.miner_version_id: row for row in stats_q.all()}
        for v in versions:
            st = stats_map.get(v.id)
            v.run_count = st.run_count if st else 0
            v.best_score = st.best_score if st else None
            v.last_run_id = st.last_run_id if st else None

    async def create_version(self, db: AsyncSession, data: dict) -> MinerVersion:
        version = MinerVersion(**data)
        db.add(version)
        await db.commit()
        await db.refresh(version)
        return version

    async def update_status(
        self, db: AsyncSession, name: str, status: str
    ) -> MinerVersion | None:
        version = await self.get_version(db, name)
        if version:
            version.status = VersionStatus(status)
            await db.commit()
            await db.refresh(version)
        return version

    async def promote_version(self, db: AsyncSession, name: str) -> dict:
        """Promote a version to CHAMPION and retire the previous champion."""
        target = await self.get_version(db, name)
        if not target:
            return {"status": "not_found", "name": name}

        if target.status == VersionStatus.CHAMPION:
            return {"status": "already_champion", "name": name}

        # Find and retire current champion(s)
        result = await db.execute(
            select(MinerVersion).where(MinerVersion.status == VersionStatus.CHAMPION)
        )
        old_champions = list(result.scalars().all())
        retired_names = []
        for old in old_champions:
            old.status = VersionStatus.RETIRED
            retired_names.append(old.name)

        target.status = VersionStatus.CHAMPION
        await db.commit()
        await db.refresh(target)

        return {
            "status": "promoted",
            "name": name,
            "retired": retired_names,
        }

    async def get_performance_matrix(self, db: AsyncSession) -> list[dict]:
        """Build version × epoch score matrix with winner deltas."""
        from sqlalchemy import or_
        runs = await db.execute(
            select(BenchmarkRun)
            .where(or_(BenchmarkRun.pool_avg.isnot(None), BenchmarkRun.score.isnot(None)))
            .order_by(BenchmarkRun.epoch_number, BenchmarkRun.started_at)
        )
        runs = list(runs.scalars().all())

        versions = await self.list_versions(db)
        version_map = {v.id: v.name for v in versions}

        epochs_result = await db.execute(select(Epoch))
        epoch_map = {e.epoch_number: e.best_score for e in epochs_result.scalars().all()}

        rows = []
        for run in runs:
            # Winner-baseline runs have no miner_version_id
            if run.miner_version_id is None:
                version_name = "winner-baseline"
            else:
                version_name = version_map.get(run.miner_version_id, "unknown")

            winner_score = epoch_map.get(run.epoch_number)
            our_score = run.pool_avg if run.pool_avg is not None else run.score
            delta = None
            if our_score is not None and winner_score is not None:
                delta = round(our_score - winner_score, 6)

            rows.append({
                "run_id": run.id,
                "version_name": version_name,
                "epoch_number": run.epoch_number,
                "our_score": our_score,
                "winner_score": winner_score,
                "delta": delta,
                "gpu_utilization": run.gpu_utilization,
                "started_at": (run.started_at.isoformat() + "Z") if run.started_at else None,
                "status": run.status.value if hasattr(run.status, 'value') else run.status,
                "iteration_count": run.iteration_count,
            })
        return rows

    async def get_epoch_ranking(self, db: AsyncSession, epoch_number: int) -> dict:
        """Rank miner versions for a given epoch, marking winner origin."""
        # 1. Aggregate completed runs per miner version in this epoch
        stmt = (
            select(
                MinerVersion.name,
                MinerVersion.origin,
                func.max(BenchmarkRun.pool_avg).label("best_pool_avg"),
                func.max(BenchmarkRun.pool_max).label("best_pool_max"),
                func.count().label("run_count"),
            )
            .join(MinerVersion, BenchmarkRun.miner_version_id == MinerVersion.id)
            .where(
                BenchmarkRun.epoch_number == epoch_number,
                BenchmarkRun.status == "completed",
            )
            .group_by(MinerVersion.name, MinerVersion.origin)
            .order_by(func.max(BenchmarkRun.pool_avg).desc())
        )
        result = await db.execute(stmt)
        rows = result.all()

        # 2. Get epoch winner score
        epoch_result = await db.execute(
            select(Epoch.best_score).where(Epoch.epoch_number == epoch_number)
        )
        winner_score = epoch_result.scalar_one_or_none()

        # 3. Build entries, marking winners by origin
        winner_origin = f"winner_epoch_{epoch_number}"
        entries = []
        for row in rows:
            entries.append({
                "rank": 0,
                "name": row.name,
                "pool_avg": row.best_pool_avg,
                "pool_max": row.best_pool_max,
                "run_count": row.run_count,
                "is_winner": row.origin == winner_origin if row.origin else False,
            })

        # 4. Assign sequential ranks
        for i, e in enumerate(entries):
            e["rank"] = i + 1

        return {
            "epoch_number": epoch_number,
            "winner_score": winner_score,
            "entries": entries,
        }

    async def get_changelog(self, db: AsyncSession) -> list[dict]:
        """Chronological version log with stats."""
        versions_result = await db.execute(
            select(MinerVersion).order_by(MinerVersion.created_at.desc())
        )
        versions = list(versions_result.scalars().all())

        # Batch stats to avoid N+1
        stats_q = await db.execute(
            select(
                BenchmarkRun.miner_version_id,
                func.count().label("run_count"),
                func.max(BenchmarkRun.score).label("best_score"),
            )
            .where(BenchmarkRun.miner_version_id.isnot(None))
            .group_by(BenchmarkRun.miner_version_id)
        )
        stats_map = {row.miner_version_id: row for row in stats_q.all()}

        entries = []
        for v in versions:
            st = stats_map.get(v.id)
            entries.append({
                "version_name": v.name,
                "status": v.status.value if v.status else "candidate",
                "parent_name": v.parent_name,
                "hypothesis": v.hypothesis,
                "mutation": v.mutation,
                "notes": v.notes,
                "created_at": v.created_at,
                "run_count": st.run_count if st else 0,
                "best_score": st.best_score if st else None,
            })
        return entries

    async def import_registry(self, db: AsyncSession) -> dict:
        """Import versions from registry.json into DB (idempotent)."""
        if not REGISTRY_PATH.exists():
            return {"status": "no_registry", "imported": 0}

        with open(REGISTRY_PATH, encoding="utf-8") as f:
            registry = json.load(f)

        versions_data = registry.get("versions", {})

        # Topological sort: parents inserted before children
        sorted_names = self._topo_sort(versions_data)

        imported = 0
        for name in sorted_names:
            data = versions_data[name]
            existing = await self.get_version(db, name)
            if existing:
                continue

            created = None
            if data.get("created_at"):
                from datetime import datetime
                try:
                    created = datetime.fromisoformat(data["created_at"].replace("Z", "+00:00"))
                except (ValueError, TypeError):
                    created = None

            # Only set parent_name if the parent is also a miner_version in the registry;
            # external references (e.g. winner codes) would violate the FK constraint.
            raw_parent = data.get("parent")
            resolved_parent = raw_parent if raw_parent and raw_parent in versions_data else None

            version = MinerVersion(
                name=name,
                status=VersionStatus(data.get("status", "candidate")),
                parent_name=resolved_parent,
                origin=data.get("origin"),
                hypothesis=data.get("hypothesis"),
                mutation=data.get("mutation"),
                notes=data.get("notes"),
                code_hash=data.get("code_hash"),
                path=data.get("path"),
                created_at=created,
            )
            db.add(version)
            await db.flush()
            imported += 1

        await db.commit()
        return {"status": "ok", "imported": imported, "total": len(versions_data)}

    async def count(self, db: AsyncSession) -> int:
        result = await db.execute(select(func.count()).select_from(MinerVersion))
        return result.scalar_one()

    def _resolve_miner_dir(self, version: MinerVersion) -> Path:
        """Resolve the miner directory path, enforced within DATA_DIR."""
        miner_path = version.path or version.name
        full = (Path(settings.data_dir) / "miners" / miner_path).resolve()
        if not str(full).startswith(str(Path(settings.data_dir).resolve())):
            raise ValueError("Path traversal detected")
        return full

    def list_files(self, version: MinerVersion) -> list[dict]:
        """List Python files in the miner version directory."""
        miner_dir = self._resolve_miner_dir(version)
        if not miner_dir.exists():
            return []
        files = []
        for f in sorted(miner_dir.rglob("*.py")):
            rel = f.relative_to(miner_dir)
            if rel.parts[0] == "tests":
                continue
            files.append({
                "name": str(rel),
                "size": f.stat().st_size,
                "lines": len(f.read_text(encoding="utf-8", errors="replace").splitlines()),
            })
        return files

    def get_file_content(self, version: MinerVersion, filename: str) -> str:
        """Read file content with path traversal protection."""
        miner_dir = self._resolve_miner_dir(version)
        target = (miner_dir / filename).resolve()
        if not str(target).startswith(str(miner_dir)):
            raise ValueError("Path traversal detected")
        if not target.exists():
            raise FileNotFoundError(f"File not found: {filename}")
        return target.read_text(encoding="utf-8", errors="replace")

    def diff_versions(self, ver_a: MinerVersion, ver_b: MinerVersion, filename: str) -> str:
        """Generate unified diff between same file in two versions."""
        import difflib
        content_a = self.get_file_content(ver_a, filename)
        content_b = self.get_file_content(ver_b, filename)
        diff = difflib.unified_diff(
            content_a.splitlines(keepends=True),
            content_b.splitlines(keepends=True),
            fromfile=f"{ver_a.name}/{filename}",
            tofile=f"{ver_b.name}/{filename}",
        )
        return "".join(diff)


miner_service = MinerService()
