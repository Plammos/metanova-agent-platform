"""Blueprint API client for NOVA BLUEPRINT competition data."""

import logging
from typing import Any

from tenacity import retry, stop_after_attempt, wait_exponential

from app.clients.http_pool import get_http_client
from app.config import settings

logger = logging.getLogger(__name__)


class BlueprintClient:
    """Public API client — no auth required."""

    def __init__(self, base_url: str | None = None):
        self.base_url = (base_url or settings.blueprint_api_url).rstrip("/")

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, max=10), reraise=True)
    async def _get(self, path: str, params: dict | None = None, timeout: int = 30) -> Any:
        client = get_http_client()
        resp = await client.get(f"{self.base_url}{path}", params=params, timeout=timeout)
        resp.raise_for_status()
        body = resp.json()
        if isinstance(body, dict) and "data" in body:
            return body["data"]
        return body

    # --- Competitions ---

    async def get_latest_epoch(self) -> int:
        data = await self._get("/api/competitions/latest-epoch")
        return data.get("latest_epoch", 0)

    async def get_competitions(self, limit: int = 100) -> list[dict]:
        data = await self._get("/api/competitions", params={"limit": limit})
        return data if isinstance(data, list) else []

    async def get_competition_by_epoch(self, epoch: int) -> dict | None:
        comps = await self.get_competitions(limit=100)
        for c in comps:
            if c.get("epoch") == epoch:
                return c
        return None

    # --- Leaderboard ---

    async def get_leaderboard(self, competition_id: int) -> list[dict]:
        data = await self._get(f"/api/competitions/{competition_id}/leaderboard")
        return data if isinstance(data, list) else []

    async def get_score_distribution(self, competition_id: int) -> dict:
        return await self._get(
            f"/api/competitions/{competition_id}/score-distribution",
            params={"mode": "full"},
        )

    # --- Winner Code Snapshots ---

    async def get_snapshot_tree(self, epoch: int, uid: int) -> list[dict]:
        """Get flat list of files for a winner's submission.

        The Blueprint API may return nested trees (directories with children)
        or flat file lists depending on the submission.  This method always
        returns a flat list of file entries (type != "directory").
        """
        data = await self._get(f"/api/snapshots/{epoch}/{uid}/tree")
        if isinstance(data, dict):
            tree = data.get("tree", [])
        elif isinstance(data, list):
            tree = data
        else:
            tree = []
        return self._flatten_tree(tree)

    @staticmethod
    def _flatten_tree(nodes: list[dict]) -> list[dict]:
        """Recursively flatten a nested snapshot tree into file-only entries."""
        files: list[dict] = []
        for node in nodes:
            if node.get("type") == "directory":
                children = node.get("children") or []
                files.extend(BlueprintClient._flatten_tree(children))
            else:
                files.append(node)
        return files

    async def get_snapshot_file(self, epoch: int, uid: int, path: str) -> str:
        """Get source code content for a specific file."""
        data = await self._get(f"/api/snapshots/{epoch}/{uid}/file", params={"path": path})
        if isinstance(data, dict) and "content" in data:
            return data["content"]
        if isinstance(data, str):
            return data
        return str(data)


blueprint_client = BlueprintClient()
