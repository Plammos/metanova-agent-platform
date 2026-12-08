"""TensorDock GPU provisioning client.

Validated config:
  - gpu_v0name: geforcertx4090-pcie-24gb
  - image: ubuntu2404 (Ubuntu 24.04 LTS base — Docker + NVIDIA driver installed by setup)
  - ssh_user: user
  - dedicated_ip: preferred (Core Compute), fallback to port-forwarded (Distributed)
"""

import logging
import time
from pathlib import Path

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.clients.http_pool import get_http_client
from app.config import settings

logger = logging.getLogger(__name__)


def _before_retry_log(retry_state):
    logger.warning(
        "TensorDock API retry #%d for %s: %s",
        retry_state.attempt_number,
        retry_state.fn.__name__,
        retry_state.outcome.exception() if retry_state.outcome else "unknown",
    )


_tensordock_retry = retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, max=10),
    retry=retry_if_exception_type((httpx.HTTPStatusError, httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout)),
    before_sleep=_before_retry_log,
    reraise=True,
)

# Safe retry for non-idempotent operations (create): do NOT retry on ReadTimeout
# because the server may have processed the request — retrying creates duplicates.
_tensordock_retry_create = retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, max=10),
    retry=retry_if_exception_type((httpx.HTTPStatusError, httpx.ConnectError, httpx.ConnectTimeout)),
    before_sleep=_before_retry_log,
    reraise=True,
)

_tensordock_retry_critical = retry(
    stop=stop_after_attempt(5),
    wait=wait_exponential(multiplier=1, max=15),
    retry=retry_if_exception_type((httpx.HTTPStatusError, httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout)),
    before_sleep=_before_retry_log,
    reraise=True,
)

# ── Immutable Config ──────────────────────────────────────────────
GPU_V0NAME = "geforcertx4090-pcie-24gb"
# TensorDock API v2 valid images: ubuntu2204, ubuntu2404, ubuntu2404_ml_everything,
# ubuntu2404_ml_pytorch, ubuntu2404_ml_tensorflow, windows10
OS_IMAGE = "ubuntu2404"  # Base image — clean, no unattended-upgrades blocking dpkg
SSH_USER = "user"
SSH_KEY_PATH = str(Path(__file__).resolve().parent.parent.parent.parent / "data" / "keys" / "tensordock.pem")
DEFAULT_NAME = "nova-benchmark"

# Cache for find_cheapest_gpu — stores ALL candidates, filtered at read time
_gpu_candidates_cache: list[dict] | None = None
_gpu_cache_ts: float = 0
_GPU_CACHE_TTL = 60

# Tracks locations already allocated in the current batch — prevents race conditions
# when provisioning multiple instances simultaneously (all see same cache)
_batch_allocated: set[str] = set()

# Location blacklist — tracks locations with broken SSH
_location_blacklist: dict[str, float] = {}  # location_id → timestamp
_BLACKLIST_TTL = 7200  # 2 hours


def blacklist_location(location_id: str) -> None:
    """Mark a location as unreliable (SSH failure). Expires after _BLACKLIST_TTL."""
    _location_blacklist[location_id] = time.time()
    logger.warning("Blacklisted TensorDock location %s for %ds", location_id, _BLACKLIST_TTL)


def get_blacklisted_locations() -> set[str]:
    """Return currently blacklisted location IDs. Auto-prunes expired entries."""
    now = time.time()
    expired = [loc for loc, ts in _location_blacklist.items() if now - ts > _BLACKLIST_TTL]
    for loc in expired:
        del _location_blacklist[loc]
    return set(_location_blacklist.keys())


def invalidate_gpu_cache() -> None:
    """Force refresh of GPU location cache on next find_cheapest_gpu call."""
    global _gpu_candidates_cache, _gpu_cache_ts
    _gpu_candidates_cache = None
    _gpu_cache_ts = 0
    logger.info("GPU candidates cache invalidated")


def mark_location_allocated(location_id: str) -> None:
    """Mark a location as already used in this provisioning batch.

    Prevents concurrent provisions from picking the same single-GPU location.
    """
    _batch_allocated.add(location_id)
    logger.info("Location %s marked as allocated in batch", location_id)


def clear_batch_allocated() -> None:
    """Clear batch allocation tracking (call after all provisions complete)."""
    _batch_allocated.clear()


class TensorDockClient:
    def __init__(self):
        self.base_url = settings.tensordock_api_url.rstrip("/")
        self.headers = {
            "Authorization": f"Bearer {settings.tensordock_api_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    @_tensordock_retry
    async def list_instances(self) -> list[dict]:
        client = get_http_client()
        resp = await client.get(f"{self.base_url}/api/v2/instances", headers=self.headers, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        # API returns {"data": [...]} where data is a list of instances
        instances = data.get("data", [])
        return instances if isinstance(instances, list) else []

    @_tensordock_retry
    async def find_cheapest_gpu(self, exclude_locations: set[str] | None = None, region_filter: str | None = None, gpu_v0name: str | None = None) -> dict | None:
        """Find cheapest available GPU across all TensorDock locations.

        Args:
            exclude_locations: Set of location IDs to skip (blacklisted).
            region_filter: Optional country/region filter (e.g., "us", "United States").
                           Matches against city or country fields (case-insensitive).
            gpu_v0name: GPU model v0Name to search for. None = default (RTX 4090).

        Caches all candidates (when using default GPU). Filtering by exclude_locations
        happens at read time so retries don't need extra API calls.

        Returns dict with keys: location_id, city, country, hourly_price, gpu_v0name
        """
        target_gpu = gpu_v0name or GPU_V0NAME
        # Only use cache for default GPU type
        use_cache = (target_gpu == GPU_V0NAME)

        global _gpu_candidates_cache, _gpu_cache_ts

        if use_cache and _gpu_candidates_cache is not None and (time.time() - _gpu_cache_ts) < _GPU_CACHE_TTL:
            candidates = list(_gpu_candidates_cache)
        else:
            logger.info("Searching for available %s on TensorDock...", target_gpu)
            client = get_http_client()
            resp = await client.get(f"{self.base_url}/api/v2/locations", headers=self.headers, timeout=60)
            resp.raise_for_status()
            data = resp.json()

            locations = data.get("data", {}).get("locations", [])
            logger.info("Found %d locations on TensorDock", len(locations))

            candidates = []
            for loc in locations:
                for gpu in loc.get("gpus", []):
                    # Match by v0Name — exact match for default, case-insensitive contains for custom
                    v0name = gpu.get("v0Name", "")
                    if gpu_v0name:
                        if gpu_v0name.lower() not in v0name.lower():
                            continue
                    else:
                        if v0name != GPU_V0NAME:
                            continue

                    max_count = gpu.get("max_count", 0)
                    if max_count < 1:
                        continue

                    net = gpu.get("network_features", {})
                    candidates.append({
                        "location_id": loc["id"],
                        "city": loc.get("city", ""),
                        "country": loc.get("country", ""),
                        "tier": loc.get("tier", 0),
                        "hourly_price": float(gpu.get("price_per_hr", 999.0)),
                        "gpu_v0name": v0name,
                        "dedicated_ip_available": net.get("dedicated_ip_available", False),
                        "pricing": gpu.get("pricing", {}),
                    })

            if use_cache:
                _gpu_candidates_cache = candidates
                _gpu_cache_ts = time.time()

            if not candidates:
                logger.warning("No available %s instances on TensorDock", target_gpu)
                return None

        if exclude_locations:
            candidates = [c for c in candidates if c["location_id"] not in exclude_locations]
        # Exclude locations already allocated in this batch (concurrent provisions)
        if _batch_allocated:
            candidates = [c for c in candidates if c["location_id"] not in _batch_allocated]

        # Only use locations with dedicated IP — port-forwarded VMs are unreliable
        candidates = [c for c in candidates if c.get("dedicated_ip_available")]
        if not candidates:
            logger.warning("No %s locations available (excluded %s)", target_gpu, exclude_locations)
            return None

        # Apply region filter if specified
        if region_filter:
            rf = region_filter.lower()
            candidates = [c for c in candidates
                          if rf in c.get("city", "").lower() or rf in c.get("country", "").lower()]
            if not candidates:
                logger.warning("No available %s in region '%s'", target_gpu, region_filter)
                return None

        # Sort by reliability: tier 1 (Core Compute) > tier 2 > tier 0 (Distributed)
        # Within same tier, sort by price
        _tier_priority = {1: 0, 2: 1, 0: 2}
        candidates.sort(key=lambda x: (_tier_priority.get(x.get("tier", 0), 9), x["hourly_price"]))
        cheapest = candidates[0]
        logger.info(
            "Selected: %s %s, %s ($%.3f/hr GPU, dedicated_ip=%s, tier=%d)%s",
            cheapest["gpu_v0name"], cheapest["city"], cheapest["country"],
            cheapest["hourly_price"], cheapest["dedicated_ip_available"],
            cheapest["tier"],
            f" (excluded {len(exclude_locations)} locations)" if exclude_locations else "",
        )
        return cheapest

    @_tensordock_retry
    async def find_cheapest_any_gpu(
        self,
        region_filter: str | None = None,
        exclude_locations: set[str] | None = None,
    ) -> dict | None:
        """Find cheapest available GPU of any type on TensorDock.

        Unlike find_cheapest_gpu (RTX 4090 only), this searches ALL GPU types.
        Useful for tasks that need a VM but don't need a specific GPU model.

        Returns dict with keys: location_id, city, country, hourly_price, gpu_v0name,
                                dedicated_ip_available, pricing
        """
        logger.info("Searching for cheapest GPU (any type) on TensorDock...")
        client = get_http_client()
        resp = await client.get(f"{self.base_url}/api/v2/locations", headers=self.headers, timeout=60)
        resp.raise_for_status()
        data = resp.json()

        locations = data.get("data", {}).get("locations", [])
        logger.info("Found %d locations on TensorDock", len(locations))

        candidates = []
        for loc in locations:
            for gpu in loc.get("gpus", []):
                if gpu.get("max_count", 0) < 1:
                    continue
                net = gpu.get("network_features", {})
                candidates.append({
                    "location_id": loc["id"],
                    "city": loc.get("city", ""),
                    "country": loc.get("country", ""),
                    "tier": loc.get("tier", 0),
                    "hourly_price": float(gpu.get("price_per_hr", 999.0)),
                    "gpu_v0name": gpu["v0Name"],
                    "dedicated_ip_available": net.get("dedicated_ip_available", False),
                    "pricing": gpu.get("pricing", {}),
                })

        if exclude_locations:
            candidates = [c for c in candidates if c["location_id"] not in exclude_locations]

        if region_filter:
            rf = region_filter.lower()
            candidates = [c for c in candidates
                          if rf in c.get("city", "").lower() or rf in c.get("country", "").lower()]

        if not candidates:
            logger.warning("No TensorDock GPUs found%s",
                           f" in region '{region_filter}'" if region_filter else "")
            return None

        # Prefer dedicated IP, then cheapest
        candidates.sort(key=lambda x: (not x["dedicated_ip_available"], x["hourly_price"]))
        cheapest = candidates[0]
        logger.info(
            "Selected: %s %s, %s ($%.3f/hr, dedicated_ip=%s)",
            cheapest["gpu_v0name"], cheapest["city"], cheapest["country"],
            cheapest["hourly_price"], cheapest["dedicated_ip_available"],
        )
        return cheapest

    @_tensordock_retry_create
    async def create_instance(
        self,
        location_id: str,
        name: str | None = None,
        ssh_pub_key: str | None = None,
        image: str = OS_IMAGE,
        dedicated_ip: bool = True,
        vcpu: int = 4,
        ram_gb: int = 16,
        storage_gb: int = 100,
        gpu_name: str | None = GPU_V0NAME,
        gpu_count: int = 1,
    ) -> dict:
        """Create a new instance on TensorDock.

        Args:
            gpu_name: GPU model v0name. Pass None for CPU-only instance.
            gpu_count: Number of GPUs (ignored when gpu_name is None).

        Returns dict with keys: id, ipAddress, status, rateHourly
        """
        resources: dict = {
            "vcpu_count": vcpu,
            "ram_gb": ram_gb,
            "storage_gb": storage_gb,
        }
        if gpu_name:
            resources["gpus"] = {gpu_name: {"count": gpu_count}}

        payload = {
            "data": {
                "type": "virtualmachine",
                "attributes": {
                    "name": name or DEFAULT_NAME,
                    "type": "virtualmachine",
                    "image": image,
                    "resources": resources,
                    "location_id": location_id,
                    "useDedicatedIp": dedicated_ip,
                },
            },
        }

        if ssh_pub_key:
            payload["data"]["attributes"]["ssh_key"] = ssh_pub_key

        # If no dedicated IP, need port forwarding for SSH
        if not dedicated_ip:
            payload["data"]["attributes"]["port_forwards"] = [
                {"internal_port": 22, "external_port": 20022},
            ]

        logger.info("Creating TensorDock instance: %s (location=%s, dedicated_ip=%s, image=%s)", name, location_id, dedicated_ip, image)
        client = get_http_client()
        resp = await client.post(
            f"{self.base_url}/api/v2/instances",
            json=payload,
            headers=self.headers,
            timeout=300,
        )
        if resp.status_code >= 400:
            logger.error("TensorDock create_instance %d: %s", resp.status_code, resp.text[:500])
        resp.raise_for_status()
        result = resp.json()

        # TensorDock may return HTTP 200 with an error body
        if isinstance(result, dict) and "error" in result and "id" not in result:
            raise RuntimeError(f"TensorDock API error: {result['error']}")

        # Flatten response for easier consumption
        instance_data = result.get("data", result)
        return instance_data

    @_tensordock_retry
    async def get_instance(self, instance_id: str) -> dict:
        """Get instance details including IP, ports, status.

        Returns: {id, name, status, ipAddress, portForwards, resources, rateHourly}
        """
        client = get_http_client()
        resp = await client.get(
            f"{self.base_url}/api/v2/instances/{instance_id}",
            headers=self.headers,
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json()

    async def delete_instance(self, instance_id: str) -> dict:
        """Delete instance (stops billing immediately). Critical retry."""
        try:
            return await self._delete_instance_inner(instance_id)
        except Exception as e:
            logger.critical(
                "BILLING RISK: Failed to delete TensorDock instance %s after 5 retries: %s",
                instance_id, e,
            )
            raise

    @_tensordock_retry_critical
    async def _delete_instance_inner(self, instance_id: str) -> dict:
        client = get_http_client()
        resp = await client.delete(
            f"{self.base_url}/api/v2/instances/{instance_id}",
            headers=self.headers,
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json() if resp.text.strip() else {"status": "deleted"}

    @staticmethod
    def extract_ssh_info(instance_data: dict) -> dict:
        """Extract SSH connection info from instance data.

        For dedicated IP: port 22 directly.
        For port forwarding: find the mapped port for internal port 22.
        """
        ip = instance_data.get("ipAddress")
        port_forwards = instance_data.get("portForwards", [])

        ssh_port = 22  # default for dedicated IP
        for pf in port_forwards:
            if pf.get("internal_port") == 22:
                ssh_port = pf.get("external_port", 22)
                break

        return {"ip": ip, "port": ssh_port, "user": SSH_USER}

    @staticmethod
    def get_ssh_public_key() -> str | None:
        """Derive SSH public key from the TensorDock-specific 4096-bit RSA key."""
        try:
            from paramiko import RSAKey
            key = RSAKey.from_private_key_file(SSH_KEY_PATH)
            return f"ssh-rsa {key.get_base64()}"
        except Exception as e:
            logger.warning("Could not derive SSH public key from %s: %s", SSH_KEY_PATH, e)
            return None


tensordock_client = TensorDockClient()
