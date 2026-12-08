"""Grafana Loki client for NOVA validator logs — public endpoint, no auth."""

import logging
import re
import time

from app.clients.http_pool import get_http_client
from app.config import settings

logger = logging.getLogger(__name__)

GRAFANA_URL = "https://grafana.metanova-labs.ai"


class GrafanaClient:
    """Public Grafana Loki client — ported from legacy MetaNova."""

    def __init__(self, base_url: str = GRAFANA_URL):
        self.base_url = base_url
        self.headers = {
            "Content-Type": "application/json",
            "x-grafana-org-id": settings.grafana_org_id,
        }

    async def query_loki_with_timestamps(self, query: str, hours_back: int = 168, max_lines: int = 5000) -> list[tuple[int, str]]:
        """Execute Loki query and return (timestamp_ns, cleaned_line) tuples."""
        now_ms = int(time.time() * 1000)
        start_ms = now_ms - (hours_back * 3600 * 1000)

        payload = {
            "queries": [{
                "expr": query,
                "refId": "A",
                "datasource": {"type": "loki", "uid": settings.grafana_loki_uid},
                "queryType": "range",
                "maxLines": max_lines,
            }],
            "from": str(start_ms),
            "to": str(now_ms),
        }

        client = get_http_client()
        resp = await client.post(
            f"{self.base_url}/api/ds/query",
            params={"ds_type": "loki"},
            headers=self.headers,
            json=payload,
            timeout=60,
        )
        resp.raise_for_status()
        return self._parse_frames_with_timestamps(resp.json())

    def _parse_frames_with_timestamps(self, data: dict) -> list[tuple[int, str]]:
        """Extract (timestamp_ns, line) tuples from Grafana frame format."""
        frames = data.get("results", {}).get("A", {}).get("frames", [])
        if not frames:
            return []

        frame = frames[0]
        fields = frame.get("schema", {}).get("fields", [])
        values = frame.get("data", {}).get("values", [])

        if not values or not fields:
            return []

        # Find timestamp and line field indices
        ts_idx = -1
        line_idx = -1
        for i, field in enumerate(fields):
            name = field.get("name", "").lower()
            if name in ("time", "timestamp", "ts"):
                ts_idx = i
            elif name in ("line", "value", "body"):
                line_idx = i

        if line_idx == -1:
            for i, field in enumerate(fields):
                if field.get("type") == "string":
                    line_idx = i
                    break

        if line_idx == -1 or line_idx >= len(values):
            line_idx = 1 if len(values) > 1 else 0

        if ts_idx == -1:
            ts_idx = 0 if line_idx != 0 else 1

        lines = values[line_idx] if line_idx < len(values) else []
        timestamps = values[ts_idx] if ts_idx < len(values) else [0] * len(lines)

        clean = re.compile(r'\x1b\[[0-9;]*m')
        return [(ts, clean.sub('', str(line))) for ts, line in zip(timestamps, lines)]

    async def get_allowed_reactions(self, hours_back: int = 336) -> dict[int, str]:
        """Fetch allowed_reaction for all epochs in the log window.

        Strategy:
        1. Same-line matching: finds lines with both reaction AND period_index
        2. Timestamp proximity: groups reaction + epoch lines within 2min window
        """
        query = '{app="nova_blueprint"} |~ "Allowed reaction this epoch|period_index"'
        entries = await self.query_loki_with_timestamps(query, hours_back=hours_back)

        reactions: dict[int, str] = {}
        pending_reactions: list[tuple[int, str]] = []  # (timestamp, rxn)
        pending_epochs: list[tuple[int, int]] = []  # (timestamp, epoch_number)

        for ts, log_line in entries:
            rxn_match = re.search(r'Allowed reaction this epoch:\s*(rxn:\d+)', log_line)
            epoch_match = re.search(r'period_index=(\d+)', log_line)

            # Best case: both on same line
            if rxn_match and epoch_match:
                reactions[int(epoch_match.group(1))] = rxn_match.group(1)
            elif rxn_match:
                pending_reactions.append((ts, rxn_match.group(1)))
            elif epoch_match:
                pending_epochs.append((ts, int(epoch_match.group(1))))

        # Match pending reactions to pending epochs by timestamp proximity
        WINDOW_NS = 2 * 60 * 1_000_000_000  # 2 minutes in nanoseconds
        for rxn_ts, rxn in pending_reactions:
            best_epoch = None
            best_dist = float("inf")
            for ep_ts, ep_num in pending_epochs:
                dist = abs(rxn_ts - ep_ts)
                if dist < WINDOW_NS and dist < best_dist:
                    best_dist = dist
                    best_epoch = ep_num
            if best_epoch and best_epoch not in reactions:
                reactions[best_epoch] = rxn

        logger.info("Found reactions for %d epochs from Grafana (%d same-line, %d proximity)",
                     len(reactions), len(reactions) - len([r for r in pending_reactions if any(e for _, e in pending_epochs)]), len(reactions))
        return reactions

    def _match_reactions_by_date(self, logs: list[str]) -> dict[int, str]:
        """Match reactions to epochs by date proximity (legacy fallback)."""
        reactions: dict[int, str] = {}
        current_date = None
        date_epochs: dict[str, int] = {}

        for log_line in logs:
            date_match = re.search(r'(\d{4}-\d{2}-\d{2})', log_line)
            log_date = date_match.group(1) if date_match else current_date

            epoch_match = re.search(r'Epoch (\d+) winner', log_line)
            if epoch_match and log_date:
                date_epochs[log_date] = int(epoch_match.group(1))

            period_match = re.search(r'period_index=(\d+)', log_line)
            if period_match and log_date:
                date_epochs[log_date] = int(period_match.group(1))

            rxn_match = re.search(r'Allowed reaction this epoch:\s*(rxn:\d+)', log_line)
            if rxn_match and log_date:
                epoch = date_epochs.get(log_date)
                if epoch:
                    reactions[epoch] = rxn_match.group(1)

            if log_date:
                current_date = log_date

        return reactions


grafana_client = GrafanaClient()
