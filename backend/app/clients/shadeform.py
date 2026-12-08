"""Shadeform GPU provisioning client.

Immutable validator config (from Subnet 68):
  - shade_instance_type: RTX4090
  - os: ubuntu22.04_cuda12.8_shade_os
  - num_gpus: 1
  - ssh_user: shadeform
  - ssh_key_id: <your Shadeform SSH key ID, configured via settings>
  - cloud/region: dynamically chosen (cheapest available)
"""

import asyncio
import logging
import time

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.clients.http_pool import get_http_client
from app.config import settings

logger = logging.getLogger(__name__)


def _before_retry_log(retry_state):
    logger.warning(
        "Shadeform API retry #%d for %s: %s",
        retry_state.attempt_number,
        retry_state.fn.__name__,
        retry_state.outcome.exception() if retry_state.outcome else "unknown",
    )


_shadeform_retry = retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, max=10),
    retry=retry_if_exception_type((httpx.HTTPStatusError, httpx.ConnectError, httpx.ConnectTimeout)),
    before_sleep=_before_retry_log,
    reraise=True,
)

_shadeform_retry_critical = retry(
    stop=stop_after_attempt(5),
    wait=wait_exponential(multiplier=1, max=15),
    retry=retry_if_exception_type((httpx.HTTPStatusError, httpx.ConnectError, httpx.ConnectTimeout)),
    before_sleep=_before_retry_log,
    reraise=True,
)

# ── Immutable Validator Config ──────────────────────────────────────
GPU_TYPE = "RTX4090"
GPU_SEARCH_TERM = "rtx4090"
OS_IMAGE = "ubuntu22.04_cuda12.8_shade_os"
SSH_KEY_ID = settings.shadeform_ssh_key_id
SSH_USER = "shadeform"
DEFAULT_NAME = "nova-benchmark"

# Cache for find_cheapest_gpu (TTL 60s)
_gpu_cache: dict | None = None
_gpu_cache_ts: float = 0
_GPU_CACHE_TTL = 60


class ShadeformClient:
    def __init__(self):
        self.base_url = settings.shadeform_api_url
        self.headers = {"X-API-Key": settings.shadeform_api_key}

    @_shadeform_retry
    async def list_instances(self) -> list[dict]:
        client = get_http_client()
        resp = await client.get(f"{self.base_url}/instances", headers=self.headers, timeout=30)
        resp.raise_for_status()
        return resp.json().get("instances", [])

    @_shadeform_retry
    async def find_cheapest_gpu(self, region_filter: str | None = None, gpu_search_term: str | None = None) -> dict | None:
        """Find the cheapest available GPU instance across all providers.

        Args:
            region_filter: Optional region prefix to restrict search (e.g., "us-east", "eu").
                           Matches against the region field (e.g., "us-east-1", "us-east-2").
            gpu_search_term: Override GPU search term (e.g., "a5000"). None = default (rtx4090).

        Mirrors the logic from legacy provision_shadeform.py.
        Returns dict with keys: id, cloud, region, hourly_price, gpu_model
        """
        search_term = (gpu_search_term or GPU_SEARCH_TERM).lower().replace(" ", "")
        gpu_label = gpu_search_term.upper() if gpu_search_term else GPU_TYPE

        global _gpu_cache, _gpu_cache_ts
        # Only use cache for default GPU type and no region filter
        use_cache = (gpu_search_term is None)
        if use_cache and _gpu_cache is not None and (time.time() - _gpu_cache_ts) < _GPU_CACHE_TTL and region_filter is None:
            logger.debug("Using cached GPU availability (age=%.0fs)", time.time() - _gpu_cache_ts)
            return _gpu_cache
        logger.info(f"Searching for cheapest available {gpu_label}...")
        client = get_http_client()
        resp = await client.get(
            f"{self.base_url}/instances/types",
            headers=self.headers,
            timeout=60,
        )
        resp.raise_for_status()
        data = resp.json()

        types = data.get("instance_types") or data.get("types") or data.get("instances") or []
        if isinstance(data, list):
            types = data

        logger.info(f"Found {len(types)} total instance types")

        candidates = []
        for t in types:
            model_name = t.get("gpu_type") or t.get("configuration", {}).get("gpu_type") or ""
            normalized = model_name.lower().replace(" ", "")

            if search_term not in normalized:
                continue

            # Only single-GPU instances (num_gpus == 1)
            num_gpus = t.get("configuration", {}).get("num_gpus", 1)
            if num_gpus != 1:
                continue

            for region_data in t.get("availability", []):
                if region_data.get("available"):
                    os_options = t.get("configuration", {}).get("os_options", [])
                    candidates.append({
                        "id": t.get("shade_instance_type"),
                        "cloud": t.get("cloud"),
                        "region": region_data.get("region"),
                        "hourly_price": float(t.get("hourly_price", 999.0)),
                        "gpu_model": model_name,
                        "os_options": os_options,
                    })

        if not candidates:
            logger.warning(f"No available {gpu_label} instances found")
            if use_cache:
                _gpu_cache = None
                _gpu_cache_ts = time.time()
            return None

        # Apply region filter if specified
        if region_filter:
            prefix = region_filter.lower()
            candidates = [c for c in candidates if c["region"].lower().startswith(prefix)]
            if not candidates:
                logger.warning(f"No available {gpu_label} in region '{region_filter}'")
                return None

        cheapest = sorted(candidates, key=lambda x: x["hourly_price"])[0]
        logger.info(
            f"Found cheapest: {cheapest['id']} on {cheapest['cloud']} "
            f"in {cheapest['region']} (${cheapest['hourly_price']}/hr)"
        )
        if use_cache:
            _gpu_cache = cheapest
            _gpu_cache_ts = time.time()
        return cheapest

    @_shadeform_retry
    async def create_instance(
        self,
        cloud: str,
        shade_instance_type: str,
        region: str,
        name: str | None = None,
        ssh_key_id: str | None = None,
        date_threshold: str | None = None,
        os_image: str | None = None,
    ) -> dict:
        await asyncio.sleep(1)  # spacing to avoid API burst
        payload = {
            "cloud": cloud,
            "shade_instance_type": shade_instance_type,
            "region": region,
            "shade_cloud": True,
            "name": name or DEFAULT_NAME,
            "os": os_image or OS_IMAGE,
        }
        if ssh_key_id:
            payload["ssh_key_id"] = ssh_key_id
        if date_threshold:
            payload["auto_delete"] = {"date_threshold": date_threshold}

        logger.info(f"Creating instance: {payload['name']} ({shade_instance_type}) on {cloud}/{region}")
        client = get_http_client()
        resp = await client.post(
            f"{self.base_url}/instances/create",
            json=payload,
            headers=self.headers,
            timeout=60,
        )
        if resp.status_code >= 400:
            logger.error("Shadeform create_instance %d: %s", resp.status_code, resp.text[:500])
        resp.raise_for_status()
        return resp.json()

    @_shadeform_retry
    async def get_instance(self, instance_id: str) -> dict:
        client = get_http_client()
        resp = await client.get(f"{self.base_url}/instances/{instance_id}/info", headers=self.headers, timeout=30)
        resp.raise_for_status()
        return resp.json()

    @_shadeform_retry
    async def update_instance(self, instance_id: str, auto_delete_date: str | None = None) -> dict:
        """Update mutable instance details. auto_delete_date is RFC3339."""
        payload = {}
        if auto_delete_date is not None:
            payload["auto_delete"] = {"date_threshold": auto_delete_date}
        client = get_http_client()
        resp = await client.post(
            f"{self.base_url}/instances/{instance_id}/update",
            json=payload, headers=self.headers, timeout=30,
        )
        resp.raise_for_status()
        return resp.json() if resp.text.strip() else {"status": "updated"}

    async def delete_instance(self, instance_id: str) -> dict:
        await asyncio.sleep(1)  # spacing to avoid API burst
        try:
            return await self._delete_instance_inner(instance_id)
        except Exception as e:
            logger.critical(
                "BILLING RISK: Failed to delete Shadeform instance %s after 5 retries: %s",
                instance_id, e,
            )
            raise

    @_shadeform_retry_critical
    async def _delete_instance_inner(self, instance_id: str) -> dict:
        client = get_http_client()
        resp = await client.post(f"{self.base_url}/instances/{instance_id}/delete", headers=self.headers, timeout=30)
        resp.raise_for_status()
        return resp.json() if resp.text.strip() else {"status": "deleted"}

    @_shadeform_retry
    async def get_balance(self) -> dict | None:
        """Fetch account balance from Shadeform API."""
        client = get_http_client()
        try:
            resp = await client.get(f"{self.base_url}/account", headers=self.headers, timeout=15)
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, dict) and "balance" in data:
                    return {
                        "balance": float(data["balance"]),
                        "hourly_burn": float(data.get("hourly_burn", 0)),
                        "instance_count": data.get("instance_count", 0),
                    }
            logger.warning("Shadeform /account returned %s", resp.status_code)
        except (httpx.HTTPStatusError, httpx.ConnectError, httpx.ConnectTimeout):
            raise  # let tenacity handle retries
        except Exception as e:
            logger.warning("Shadeform balance check failed: %s", e)
        return None


shadeform_client = ShadeformClient()
