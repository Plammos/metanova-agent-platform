"""Instance lifecycle service — wraps provision/setup/delete scripts.

Setup flow:
  1. Create dirs: workspace, miner_code
  2. Create /data/benchmark_work with permissions
  3. Install Docker + nvidia-container-toolkit (TensorDock only)
  4. Verify Docker
  5. Pull benchmark image: miner-sandbox:latest (override with BENCHMARK_IMAGE)
  6. Verify GPU via nvidia-smi
"""

import asyncio
import json
import logging
import os
import time as _time
from datetime import datetime, timezone

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.shadeform import GPU_TYPE, SSH_KEY_ID, SSH_USER, shadeform_client
from app.clients.ssh import SSHClient, close_connection
from app.clients.tensordock import SSH_KEY_PATH as TENSORDOCK_SSH_KEY
from app.clients.tensordock import SSH_USER as TENSORDOCK_SSH_USER
from app.clients.tensordock import tensordock_client
from app.models.instance import Instance, InstanceStatus

logger = logging.getLogger(__name__)

# ── Immutable Setup Config ──────────────────────────────────────────
BENCHMARK_IMAGE = os.getenv("BENCHMARK_IMAGE", "miner-sandbox:latest")
SETUP_DIRS = ["/home/shadeform/workspace", "/home/shadeform/miner_code"]
TENSORDOCK_SETUP_DIRS = ["/home/user/workspace", "/home/user/miner_code"]
BENCHMARK_WORK_DIR = "/data/benchmark_work"


class InstanceService:
    async def list_instances(self, db: AsyncSession, skip: int = 0, limit: int = 50) -> list[Instance]:
        result = await db.execute(
            select(Instance)
            .where(Instance.status != InstanceStatus.DELETED)
            .order_by(Instance.created_at.desc())
            .offset(skip).limit(limit)
        )
        return list(result.scalars().all())

    async def get_instance(self, db: AsyncSession, instance_id: int) -> Instance | None:
        result = await db.execute(select(Instance).where(Instance.id == instance_id))
        return result.scalar_one_or_none()

    async def provision(self, db: AsyncSession, name: str | None = None, time_limit_hours: float | None = None, auto_setup: bool = False, auto_config: dict | None = None, provider: str = "shadeform", gpu_model: str | None = None) -> Instance:
        """Provision a new GPU instance.

        Automatically finds the cheapest available GPU across all providers.
        Cloud/region are dynamically selected — OS, SSH key are immutable.

        Args:
            gpu_model: Override GPU model. None = RTX4090 (default per provider).
                       Examples: "A5000", "A6000", "RTX3090".

        TensorDock: creates a placeholder (PROVISIONING) and returns immediately.
        The actual API calls run in a background task via _fire_tensordock_provision().
        """
        # ── Resolve GPU v0name for TensorDock ──
        # Known mappings: model name → TensorDock v0Name search term
        _TD_GPU_MAP = {
            "A5000": "a5000",
            "A6000": "a6000",
            "RTX3090": "geforcertx3090",
            "RTX4090": None,  # default — uses GPU_V0NAME constant
        }

        # ── TensorDock provisioning (async — placeholder + background) ──
        if provider == "tensordock":
            from app.clients.tensordock import _batch_allocated, get_blacklisted_locations, tensordock_client
            exclude = get_blacklisted_locations() | _batch_allocated

            # Resolve GPU search term for TensorDock
            td_gpu_search = None
            if gpu_model:
                td_gpu_search = _TD_GPU_MAP.get(gpu_model.upper(), gpu_model.lower())

            pre_check = await tensordock_client.find_cheapest_gpu(exclude_locations=exclude, gpu_v0name=td_gpu_search)
            gpu_label = gpu_model.upper() if gpu_model else "RTX4090"
            if not pre_check:
                raise RuntimeError(
                    f"No available {gpu_label} locations on TensorDock right now"
                    + (f" ({len(exclude)} locations excluded)" if exclude else "")
                )

            expires_at = None
            if time_limit_hours is not None and time_limit_hours > 0:
                from datetime import timedelta
                expires_at = datetime.now(timezone.utc) + timedelta(hours=time_limit_hours)

            # Store gpu_model in auto_config so background task knows which GPU to use
            if gpu_model:
                if auto_config is None:
                    auto_config = {}
                auto_config["gpu_model"] = gpu_model

            instance = Instance(
                name=name or "",
                gpu_type=gpu_label,
                status=InstanceStatus.PROVISIONING,
                provider="tensordock",
                expires_at=expires_at,
                auto_setup=auto_setup,
                auto_config=json.dumps(auto_config) if auto_config else None,
            )
            db.add(instance)
            await db.flush()

            logger.info(
                "TensorDock placeholder created: instance_id=%d name=%s (background provision pending)",
                instance.id, instance.name,
            )
            return instance

        # ── Shadeform provisioning (default) ─────────────────────────
        shade_search = gpu_model.lower() if gpu_model else None
        target = await shadeform_client.find_cheapest_gpu(gpu_search_term=shade_search)
        gpu_label = gpu_model.upper() if gpu_model else GPU_TYPE
        if not target:
            raise RuntimeError(f"No available {gpu_label} instances on Shadeform right now")

        # Calculate expiration and auto-delete date threshold (ISO 8601 string)
        expires_at = None
        date_threshold_str = None
        if time_limit_hours is not None and time_limit_hours > 0:
            from datetime import timedelta
            expires_at = datetime.now(timezone.utc) + timedelta(hours=time_limit_hours)
            date_threshold_str = expires_at.isoformat()

        # Pick compatible OS image — prefer shade_os variant with highest CUDA
        from app.clients.shadeform import OS_IMAGE as SHADE_OS_IMAGE
        os_image = SHADE_OS_IMAGE  # default
        os_options = target.get("os_options", [])
        if os_options and SHADE_OS_IMAGE not in os_options:
            # Default image not available — pick best shade_os alternative
            shade_os = [o for o in os_options if "shade_os" in o]
            if shade_os:
                os_image = sorted(shade_os, reverse=True)[0]  # highest CUDA version
            elif os_options:
                os_image = os_options[0]
            logger.warning("OS image %s not available for %s, using %s", SHADE_OS_IMAGE, gpu_label, os_image)

        shade_data = await shadeform_client.create_instance(
            cloud=target["cloud"],
            shade_instance_type=target["id"],
            region=target["region"],
            name=name,
            ssh_key_id=SSH_KEY_ID,
            date_threshold=date_threshold_str,
            os_image=os_image,
        )

        instance = Instance(
            shade_id=shade_data.get("id") or None,  # never save empty string (UNIQUE constraint)
            name=name or shade_data.get("name", ""),
            ip=shade_data.get("ip"),
            gpu_type=target.get("gpu_model", gpu_label),
            status=InstanceStatus.PROVISIONING,
            hourly_cost=target["hourly_price"] / 100.0 if target["hourly_price"] > 10 else target["hourly_price"],
            provider=target["cloud"],
            expires_at=expires_at,
            auto_setup=auto_setup,
            auto_config=json.dumps(auto_config) if auto_config else None,
        )
        db.add(instance)
        await db.flush()

        logger.info(
            f"Provisioned {gpu_label} on {target['cloud']}/{target['region']} "
            f"(${target['hourly_price']}/hr) → shade_id={instance.shade_id} (Expires: {expires_at})"
        )
        return instance

    async def complete_tensordock_provision(self, db: AsyncSession, instance_id: int, exclude_locations: set[str] | None = None) -> tuple[Instance, str]:
        """Complete TensorDock provisioning (API calls) for a placeholder instance.

        Called as background task. Finds cheapest GPU, creates instance on TensorDock,
        updates the placeholder with IP/shade_id. Does NOT transition to ACTIVE —
        caller must verify SSH first.

        Returns (instance, location_id) tuple.
        On failure, marks instance as ERROR and raises.
        """
        instance = await self.get_instance(db, instance_id)
        if not instance:
            raise RuntimeError(f"Instance {instance_id} not found")

        # Check if a custom GPU model was requested (stored in auto_config)
        _gpu_model_override = None
        if instance.auto_config:
            try:
                _ac = json.loads(instance.auto_config) if isinstance(instance.auto_config, str) else instance.auto_config
                _gpu_model_override = _ac.get("gpu_model")
            except (json.JSONDecodeError, AttributeError):
                pass

        # Resolve TensorDock GPU search term
        _TD_GPU_MAP = {
            "A5000": "a5000",
            "A6000": "a6000",
            "RTX3090": "geforcertx3090",
            "RTX4090": None,
        }
        td_gpu_search = None
        if _gpu_model_override:
            td_gpu_search = _TD_GPU_MAP.get(_gpu_model_override.upper(), _gpu_model_override.lower())
        gpu_label = _gpu_model_override.upper() if _gpu_model_override else "RTX4090"

        _selected_location = None
        try:
            target = await tensordock_client.find_cheapest_gpu(exclude_locations=exclude_locations, gpu_v0name=td_gpu_search)
            if not target:
                raise RuntimeError(
                    f"No available {gpu_label} locations on TensorDock"
                    + (f" (excluded: {exclude_locations})" if exclude_locations else "")
                )

            _selected_location = target["location_id"]
            ssh_pub_key = tensordock_client.get_ssh_public_key()
            use_dedicated_ip = target.get("dedicated_ip_available", False)

            try:
                instance_data = await tensordock_client.create_instance(
                    location_id=_selected_location,
                    name=instance.name or None,
                    ssh_pub_key=ssh_pub_key,
                    dedicated_ip=use_dedicated_ip,
                    gpu_name=target["gpu_v0name"],
                )
            except httpx.ReadTimeout:
                # Instance may have been created despite timeout — check via list_instances
                logger.warning(
                    "TensorDock create_instance timed out for instance %d at location %s. "
                    "Checking if instance was created anyway...",
                    instance_id, _selected_location,
                )
                await asyncio.sleep(15)
                instance_data = await self._recover_orphan_after_timeout(
                    instance.name or "", _selected_location
                )
                if not instance_data:
                    raise RuntimeError(
                        f"TensorDock create_instance timed out at location "
                        f"{target.get('city', '?')} ({_selected_location}) and no "
                        f"instance was found — may be a transient API issue"
                    )
                logger.info(
                    "Recovered TensorDock instance %s after ReadTimeout",
                    instance_data.get("id"),
                )

            # Get full instance details (IP, ports)
            td_id = instance_data.get("id", "") or ""  # normalise None → ""
            if not td_id.strip():
                # Location appeared available but creation failed — invalidate cache
                # so next attempt gets fresh availability data
                from app.clients.tensordock import invalidate_gpu_cache
                invalidate_gpu_cache()
                raise RuntimeError(
                    f"TensorDock create_instance returned empty id at location "
                    f"{target.get('city', '?')} ({_selected_location}) — location may be full"
                )
            # Poll until VM is running with IP, or timeout (5 min)
            _PROVISION_POLL_INTERVAL = 15
            _PROVISION_TIMEOUT = 300  # 5 minutes
            _elapsed = 0
            details = None
            ssh_info = None
            await asyncio.sleep(5)  # initial wait for API to register the VM
            while _elapsed < _PROVISION_TIMEOUT:
                details = await tensordock_client.get_instance(td_id)
                td_status = details.get("status", "unknown").lower()
                ssh_info = tensordock_client.extract_ssh_info(details)
                _has_ip = bool(ssh_info.get("ip"))

                if td_status == "running" and _has_ip:
                    logger.info("TensorDock VM %s is running with IP %s after %ds", td_id, ssh_info["ip"], _elapsed)
                    break
                if td_status in ("terminated", "stopped", "error", "failed"):
                    # Delete to stop billing and raise
                    try:
                        await tensordock_client.delete_instance(td_id)
                    except Exception:
                        pass
                    from app.clients.tensordock import invalidate_gpu_cache
                    invalidate_gpu_cache()
                    raise RuntimeError(
                        f"TensorDock VM {td_id} entered '{td_status}' at "
                        f"{target.get('city', '?')} — image or location may be incompatible"
                    )

                logger.info(
                    "TensorDock VM %s status=%s ip=%s — waiting (%ds/%ds)",
                    td_id, td_status, ssh_info.get("ip"), _elapsed, _PROVISION_TIMEOUT,
                )
                await asyncio.sleep(_PROVISION_POLL_INTERVAL)
                _elapsed += _PROVISION_POLL_INTERVAL
            else:
                # Timeout — VM stuck in provisioning, delete and raise
                logger.error(
                    "TensorDock VM %s stuck in provisioning after %ds at %s — deleting",
                    td_id, _PROVISION_TIMEOUT, target.get("city", "?"),
                )
                try:
                    await tensordock_client.delete_instance(td_id)
                except Exception as del_err:
                    logger.critical("BILLING RISK: failed to delete stuck VM %s: %s", td_id, del_err)
                from app.clients.tensordock import invalidate_gpu_cache
                invalidate_gpu_cache()
                raise RuntimeError(
                    f"TensorDock VM {td_id} stuck in provisioning after {_PROVISION_TIMEOUT}s at "
                    f"{target.get('city', '?')} ({_selected_location}) — location/image may be unavailable"
                )

            hourly_rate = details.get("rateHourly", target["hourly_price"])

            # Extract real GPU type from instance resources
            gpus = details.get("resources", {}).get("gpus", {})
            if gpus:
                first_gpu = next(iter(gpus.values()), {})
                real_gpu_type = first_gpu.get("v0Name", next(iter(gpus.keys()), "RTX4090"))
            else:
                real_gpu_type = target.get("gpu_v0name", "RTX4090")

            # Update placeholder with real data (stays PROVISIONING — caller sets ACTIVE after SSH probe)
            # shade_id must never be empty string — UNIQUE constraint would conflict with other placeholders
            instance.shade_id = td_id if td_id.strip() else None
            instance.ip = ssh_info.get("ip")
            instance.ssh_port = ssh_info.get("port", 22)
            instance.hourly_cost = hourly_rate
            instance.gpu_type = real_gpu_type
            try:
                await db.commit()
            except Exception:
                await db.rollback()
                raise

            # Mark location as allocated so concurrent provisions pick different ones
            from app.clients.tensordock import mark_location_allocated
            mark_location_allocated(_selected_location)

            logger.info(
                "TensorDock provision completed: instance_id=%d → td_id=%s "
                "ssh=%s:%s ($%.2f/hr, %s) [status stays PROVISIONING until SSH verified]",
                instance.id, td_id, instance.ip, instance.ssh_port,
                hourly_rate, target.get("city", "?"),
            )
            return instance, _selected_location

        except Exception as e:
            # Rollback any pending failed transaction before writing error state
            try:
                await db.rollback()
            except Exception:
                pass
            # Re-fetch instance after rollback (session state is cleared)
            instance = await self.get_instance(db, instance_id)
            if instance:
                instance.status = InstanceStatus.ERROR
                instance.error_message = f"TensorDock provision failed: {str(e)[:300]}"
                instance.auto_setup_progress = json.dumps({"failed_location": _selected_location}) if _selected_location else None
                await db.commit()
            logger.error("TensorDock provision failed for instance %d: %s", instance_id, e)
            raise

    async def _recover_orphan_after_timeout(self, name: str, location_id: str) -> dict | None:
        """After a ReadTimeout on create_instance, check if the instance was actually created.

        Searches TensorDock instances by name. Polls twice (15s + 15s) because VMs
        may not appear immediately in the list API after creation.
        Returns the instance data dict if found, or None if no matching instance exists.
        """
        for attempt in range(1, 3):
            try:
                all_instances = await tensordock_client.list_instances()
                for inst in all_instances:
                    inst_name = inst.get("name", "")
                    inst_status = inst.get("status", "").lower()
                    if inst_name == name and inst_status in ("running", "provisioning", "starting"):
                        td_id = inst.get("id")
                        if td_id:
                            logger.info(
                                "Found orphan TensorDock instance after ReadTimeout (attempt %d): "
                                "id=%s name=%s status=%s",
                                attempt, td_id, inst_name, inst_status,
                            )
                            return {"id": td_id}
            except Exception as e:
                logger.warning("Failed to recover orphan after timeout (attempt %d): %s", attempt, e)
            if attempt < 2:
                await asyncio.sleep(15)  # wait for VM to appear in API
        return None

    async def ssh_probe(self, ip: str, port: int, user: str, max_wait: int = 60, key_path: str | None = None) -> bool:
        """Quick SSH connectivity probe. Returns True if SSH responds within max_wait.

        Uses asyncio.wait_for to enforce per-attempt timeout (paramiko's connect
        timeout is 30s internally, but we cut it short). Each cycle: 10s attempt +
        5s sleep = 15s, so max_wait=60 → 4 attempts ≈ 60s wall-clock.
        """
        _ATTEMPT_TIMEOUT = 10
        _SLEEP_BETWEEN = 5
        cycle = _ATTEMPT_TIMEOUT + _SLEEP_BETWEEN
        attempts = max(1, max_wait // cycle)
        for attempt in range(1, attempts + 1):
            ssh = SSHClient(host=ip, user=user, port=port, key_path=key_path)
            try:
                stdout, _, exit_code = await asyncio.wait_for(
                    ssh.run_command("echo ready"),
                    timeout=_ATTEMPT_TIMEOUT,
                )
                if exit_code == 0:
                    logger.info("SSH probe succeeded for %s:%d (attempt %d/%d)", ip, port, attempt, attempts)
                    return True
            except asyncio.TimeoutError:
                close_connection(ip)
            except Exception:
                pass
            if attempt < attempts:
                await asyncio.sleep(_SLEEP_BETWEEN)
        logger.warning("SSH probe failed for %s:%d after %ds (%d attempts)", ip, port, max_wait, attempts)
        close_connection(ip)
        return False

    async def setup(self, db: AsyncSession, instance_id: int) -> dict:
        """Full setup flow ported from legacy setup_instance.py.

        Steps:
          1. Create workspace dirs (/home/shadeform/workspace, /home/shadeform/miner_code)
          2. Create /data/benchmark_work with 777 permissions
          3. Verify Docker is available
          4. Pull benchmark image (miner-sandbox:latest (override with BENCHMARK_IMAGE))
          5. Verify GPU access via nvidia-smi
        """
        instance = await self.get_instance(db, instance_id)
        if not instance or not instance.ip:
            return {"status": "error", "message": "Instance not found or no IP"}

        instance.status = InstanceStatus.SETTING_UP
        await db.commit()
        is_tensordock = instance.provider == "tensordock"
        ssh_user = TENSORDOCK_SSH_USER if is_tensordock else SSH_USER
        ssh_port = instance.ssh_port or 22
        _key = TENSORDOCK_SSH_KEY if is_tensordock else None
        ssh = SSHClient(host=instance.ip, user=ssh_user, port=ssh_port, key_path=_key)

        checks = []
        errors = []

        setup_dirs = TENSORDOCK_SETUP_DIRS if is_tensordock else SETUP_DIRS
        work_dir = BENCHMARK_WORK_DIR

        # Step 1: Create workspace directories (with retry — SSH may not be ready yet)
        _MAX_SSH_RETRIES = 3
        _dirs_passed = False
        for _attempt in range(1, _MAX_SSH_RETRIES + 1):
            try:
                dirs_cmd = f"mkdir -p {' '.join(setup_dirs)}"
                stdout, stderr, exit_code = await ssh.run_command(dirs_cmd)
                _dirs_passed = exit_code == 0
                if _dirs_passed:
                    checks.append({"name": "create_directories", "passed": True, "detail": ", ".join(setup_dirs)})
                    break
                errors_detail = f"directories: {stderr}"
            except Exception as e:
                errors_detail = f"directories: {e}"
            if not _dirs_passed and _attempt < _MAX_SSH_RETRIES:
                logger.info("Setup SSH attempt %d/%d failed for instance %s, retrying in %ds...",
                            _attempt, _MAX_SSH_RETRIES, instance_id, _attempt * 10)
                await asyncio.sleep(_attempt * 10)  # 10s, 20s backoff
                ssh = SSHClient(host=instance.ip, user=ssh_user, port=ssh_port, key_path=_key)  # fresh connection
        if not _dirs_passed:
            checks.append({"name": "create_directories", "passed": False, "detail": errors_detail})
            errors.append(errors_detail)

        # Step 2: Create work dir with proper permissions
        try:
            work_cmd = (
                f"sudo mkdir -p {work_dir} && "
                f"sudo chmod 777 {work_dir} && "
                f"sudo chown {ssh_user}:{ssh_user} {work_dir}"
            )
            stdout, stderr, exit_code = await ssh.run_command(work_cmd)
            passed = exit_code == 0
            checks.append({"name": "benchmark_work_dir", "passed": passed, "detail": f"{work_dir} (777)"})
            if not passed:
                errors.append(f"benchmark_work: {stderr}")
        except Exception as e:
            checks.append({"name": "benchmark_work_dir", "passed": False, "detail": str(e)})
            errors.append(f"benchmark_work: {e}")

        # Step 2.5: Install Docker + nvidia-container-toolkit (TensorDock only — skip if Docker pre-installed)
        if is_tensordock:
            # Check if Docker is already installed (ml_everything image has it)
            # Use longer timeout (30s) + retries — SSH can be slow right after VM boot
            _docker_exists = False
            for _docker_check_attempt in range(3):
                try:
                    _dout, _, _drc = await ssh.run_command("sudo docker --version", timeout=30)
                    _docker_exists = _drc == 0 and "Docker version" in _dout
                    if _docker_exists:
                        break
                except Exception:
                    if _docker_check_attempt < 2:
                        await asyncio.sleep(5)

            if _docker_exists:
                checks.append({"name": "docker_install", "passed": True, "detail": "Docker already installed (skipped)"})
            else:
                try:
                    install_cmd = (
                        "for i in $(seq 1 30); do "
                        "  sudo fuser /var/lib/dpkg/lock-frontend >/dev/null 2>&1 || break; "
                        "  echo \"Waiting for dpkg lock ($i/30)...\"; sleep 5; "
                        "done && "
                        "curl -fsSL https://get.docker.com -o /tmp/get-docker.sh && "
                        "sudo sh /tmp/get-docker.sh > /tmp/docker-install.log 2>&1 && tail -5 /tmp/docker-install.log && "
                        "curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | "
                        "sudo gpg --batch --yes --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg 2>&1 && "
                        "curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list | "
                        "sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' | "
                        "sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list > /dev/null && "
                        "sudo apt-get update -qq 2>&1 | tail -1 && "
                        "sudo apt-get install -y -qq nvidia-container-toolkit 2>&1 | tail -3 && "
                        "sudo nvidia-ctk runtime configure --runtime=docker 2>&1 | tail -1 && "
                        "(sudo systemctl restart docker 2>/dev/null || sudo service docker restart 2>/dev/null) && "
                        "sleep 2 && sudo docker info >/dev/null 2>&1 && "
                        "echo DOCKER_INSTALL_OK"
                    )
                    stdout, stderr, exit_code = await ssh.run_command(install_cmd, timeout=420)
                    passed = exit_code == 0 and "DOCKER_INSTALL_OK" in stdout
                    checks.append({"name": "docker_install", "passed": passed, "detail": "Docker + nvidia-container-toolkit"})
                    if not passed:
                        errors.append(f"docker_install: {stderr or stdout[-200:]}")
                except Exception as e:
                    checks.append({"name": "docker_install", "passed": False, "detail": str(e)})
                    errors.append(f"docker_install: {e}")

            # Add user to docker group (separate step — must not fail silently in install chain)
            try:
                await ssh.run_command(f"sudo usermod -aG docker {ssh_user}")
                ssh.close_cached()
            except Exception:
                pass  # non-blocking: sudo docker commands will still work

        # Steps 3-4: Docker verification
        if True:
            try:
                docker_cmd = "sudo docker --version" if is_tensordock else "docker --version"
                stdout, stderr, exit_code = await ssh.run_command(docker_cmd)
                passed = exit_code == 0
                checks.append({"name": "docker_available", "passed": passed, "detail": stdout.strip() if passed else stderr})
                if not passed:
                    errors.append(f"docker: {stderr}")
            except Exception as e:
                checks.append({"name": "docker_available", "passed": False, "detail": str(e)})
                errors.append(f"docker: {e}")

            try:
                pull_cmd = f"sudo docker pull {BENCHMARK_IMAGE}" if is_tensordock else f"docker pull {BENCHMARK_IMAGE}"
                stdout, stderr, exit_code = await ssh.run_command(pull_cmd)
                combined = stdout + stderr
                passed = exit_code == 0 or "up to date" in combined.lower() or "pull complete" in combined.lower()
                checks.append({"name": "docker_image_pull", "passed": passed, "detail": BENCHMARK_IMAGE})
                if not passed:
                    errors.append(f"docker_pull: {combined[:200]}")
            except Exception as e:
                checks.append({"name": "docker_image_pull", "passed": False, "detail": str(e)})
                errors.append(f"docker_pull: {e}")

        # Step 4.5: Ensure NVIDIA driver is installed (TensorDock only)
        # TensorDock images ship nvidia-container-toolkit but NOT the driver itself.
        # Install nvidia-driver-570-open if nvidia-smi is missing.
        if is_tensordock:
            try:
                _, _, _smi_rc = await ssh.run_command("nvidia-smi --version", timeout=10)
                if _smi_rc != 0:
                    driver_cmd = (
                        "for i in $(seq 1 30); do "
                        "  sudo fuser /var/lib/dpkg/lock-frontend >/dev/null 2>&1 || break; "
                        "  sleep 5; "
                        "done && "
                        "sudo apt-get install -y -qq nvidia-driver-570-open 2>&1 | tail -3 && "
                        "echo NVIDIA_DRIVER_OK"
                    )
                    stdout, stderr, exit_code = await ssh.run_command(driver_cmd, timeout=300)
                    passed = exit_code == 0 and "NVIDIA_DRIVER_OK" in stdout
                    checks.append({"name": "nvidia_driver", "passed": passed, "detail": "nvidia-driver-570-open installed" if passed else (stderr or stdout)[-200:]})
                    if not passed:
                        errors.append(f"nvidia_driver: {stderr or stdout[-200:]}")
                else:
                    checks.append({"name": "nvidia_driver", "passed": True, "detail": "nvidia-smi already present (skipped)"})
            except Exception as e:
                checks.append({"name": "nvidia_driver", "passed": False, "detail": str(e)})
                errors.append(f"nvidia_driver: {e}")

        # Step 5: Verify GPU access
        try:
            gpu_info = await ssh.check_gpu()
            has_gpus = gpu_info.get("count", 0) > 0
            checks.append({
                "name": "gpu_verified",
                "passed": has_gpus,
                "detail": gpu_info.get("gpus", [{}])[0].get("name", "unknown") if has_gpus else "No GPU detected",
            })
            if not has_gpus:
                errors.append("gpu: no GPU detected")
        except Exception as e:
            checks.append({"name": "gpu_verified", "passed": False, "detail": str(e)})
            errors.append(f"gpu: {e}")

        # Final result
        all_passed = all(c["passed"] for c in checks)
        instance.status = InstanceStatus.READY if all_passed else InstanceStatus.ERROR

        result = {
            "status": "ready" if all_passed else "error",
            "checks": checks,
            "errors": errors if errors else None,
        }

        instance.setup_completed_at = datetime.now(timezone.utc)
        instance.setup_result = json.dumps(result)
        if not all_passed:
            instance.error_message = "; ".join(errors)
        await db.commit()

        if all_passed:
            logger.info(f"Instance {instance_id} setup complete — ready for benchmarks")
        else:
            logger.error(f"Instance {instance_id} setup failed: {errors}")

        return result

    async def setup_stream(self, db: AsyncSession, instance_id: int):
        """Async generator that yields SSE events for each setup step.

        Enhanced protocol:
          - 9 validation steps (dirs, disk, docker, nvidia-runtime, image, GPU, CUDA, Python)
          - Per-step timing (duration_ms)
          - Warning detection (low disk, old Python, CUDA mismatch)
          - stdout/stderr capture per step
          - Log events for long-running steps
        """
        import json
        import re
        import time

        def _event(event_type: str, data: dict) -> str:
            return f"event: {event_type}\ndata: {json.dumps(data)}\n\n"

        instance = await self.get_instance(db, instance_id)
        if not instance or not instance.ip:
            yield _event("error", {"message": "Instance not found or no IP"})
            return

        instance.status = InstanceStatus.SETTING_UP
        await db.commit()
        is_tensordock = instance.provider == "tensordock"
        ssh_user = TENSORDOCK_SSH_USER if is_tensordock else SSH_USER
        ssh_port = instance.ssh_port or 22
        _key = TENSORDOCK_SSH_KEY if is_tensordock else None
        ssh = SSHClient(host=instance.ip, user=ssh_user, port=ssh_port, key_path=_key)

        setup_dirs = TENSORDOCK_SETUP_DIRS if is_tensordock else SETUP_DIRS
        work_dir = BENCHMARK_WORK_DIR
        disk_path = "/data"

        # Build steps list
        steps = [
            {
                "name": "create_directories",
                "label": "Create workspace directories",
                "cmd": f"mkdir -p {' '.join(setup_dirs)}",
            },
            {
                "name": "benchmark_work_dir",
                "label": "Create benchmark work dir",
                "cmd": (
                    f"sudo mkdir -p {work_dir} && "
                    f"sudo chmod 777 {work_dir} && "
                    f"sudo chown {ssh_user}:{ssh_user} {work_dir}"
                ) if is_tensordock else (
                    f"sudo mkdir -p {work_dir} && "
                    f"sudo chmod 775 {work_dir} && "
                    f"sudo chown {ssh_user}:{ssh_user} {work_dir}"
                ),
            },
            {
                "name": "disk_space",
                "label": "Check disk space",
                "cmd": f"df -BG {disk_path} --output=avail | tail -1",
            },
        ]

        # Docker install for TensorDock (skip if already installed, e.g. ml_everything image)
        if is_tensordock:
            steps.append({
                "name": "docker_install",
                "label": "Install Docker + nvidia-container-toolkit",
                "cmd": (
                    "if sudo docker --version > /dev/null 2>&1; then "
                    "echo 'Docker already installed (skipped)' && echo DOCKER_INSTALL_OK; "
                    "else "
                    "for i in $(seq 1 30); do "
                    "  sudo fuser /var/lib/dpkg/lock-frontend >/dev/null 2>&1 || break; "
                    "  echo \"Waiting for dpkg lock ($i/30)...\"; sleep 5; "
                    "done && "
                    "curl -fsSL https://get.docker.com -o /tmp/get-docker.sh && "
                    "sudo sh /tmp/get-docker.sh > /tmp/docker-install.log 2>&1 && tail -5 /tmp/docker-install.log && "
                    "curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | "
                    "sudo gpg --batch --yes --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg 2>&1 && "
                    "curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list | "
                    "sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' | "
                    "sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list > /dev/null && "
                    "sudo apt-get update -qq 2>&1 | tail -1 && "
                    "sudo apt-get install -y -qq nvidia-container-toolkit 2>&1 | tail -3 && "
                    "sudo nvidia-ctk runtime configure --runtime=docker 2>&1 | tail -1 && "
                    "sudo systemctl restart docker 2>&1 && "
                    "echo DOCKER_INSTALL_OK; "
                    "fi && "
                    f"sudo usermod -aG docker {ssh_user}"
                ),
                "timeout": 300,
            })

        # Docker verification steps — used for ALL providers
        # TensorDock: use sudo because docker group isn't active until next SSH session
        dp = "sudo " if is_tensordock else ""
        steps += [
            {
                "name": "docker_available",
                "label": "Verify Docker",
                "cmd": f"{dp}docker --version",
            },
            {
                "name": "docker_nvidia_runtime",
                "label": "Verify Docker GPU runtime",
                "cmd": f"{dp}docker run --rm --gpus all nvidia/cuda:12.8.0-base-ubuntu22.04 nvidia-smi --query-gpu=name --format=csv,noheader",
            },
            {
                "name": "docker_image_pull",
                "label": f"Pull {BENCHMARK_IMAGE}",
                "cmd": f"{dp}docker pull {BENCHMARK_IMAGE}",
            },
        ]

        # Common validation steps for both providers
        steps += [
            {
                "name": "gpu_verified",
                "label": "Verify GPU access",
                "cmd": None,  # special: uses ssh.check_gpu()
            },
            {
                "name": "cuda_version",
                "label": "Check CUDA version",
                "cmd": "nvcc --version 2>/dev/null || nvidia-smi --query-gpu=driver_version --format=csv,noheader",
            },
            {
                "name": "gpu_memory",
                "label": "Check GPU memory usage",
                "cmd": None,  # special: uses ssh.gpu_memory_snapshot()
            },
            {
                "name": "python_version",
                "label": "Check Python version",
                "cmd": "python3 --version",
            },
        ]

        # Emit initial plan
        yield _event("plan", {
            "total_steps": len(steps),
            "steps": [{"name": s["name"], "label": s["label"]} for s in steps],
        })

        checks = []
        errors = []
        all_warnings = []
        setup_start = time.monotonic()

        for i, step in enumerate(steps):
            # Emit "running" event
            yield _event("step", {
                "index": i,
                "name": step["name"],
                "label": step["label"],
                "status": "running",
            })

            passed = False
            detail = ""
            stdout_out = ""
            stderr_out = ""
            step_warnings = []
            step_start = time.monotonic()

            try:
                if step["cmd"] is None and step["name"] == "gpu_verified":
                    gpu_info = await ssh.check_gpu()
                    has_gpus = gpu_info.get("count", 0) > 0
                    passed = has_gpus
                    if has_gpus:
                        gpu = gpu_info.get("gpus", [{}])[0]
                        detail = f"{gpu.get('name', 'unknown')} ({gpu.get('memory', '?')})"
                        stdout_out = f"GPU count: {gpu_info['count']}\n"
                        for g in gpu_info.get("gpus", []):
                            stdout_out += f"  {g.get('name', '?')} | {g.get('memory', '?')} | util: {g.get('utilization', '?')}\n"
                    else:
                        detail = "No GPU detected"
                        stderr_out = "nvidia-smi returned 0 GPUs"
                elif step["cmd"] is None and step["name"] == "gpu_memory":
                    mem_info = await ssh.gpu_memory_snapshot()
                    total_mb = mem_info.get("total_mb", 0)
                    used_mb = mem_info.get("used_mb", 0)
                    free_mb = mem_info.get("free_mb", 0)
                    procs = mem_info.get("processes", [])
                    passed = total_mb > 0
                    detail = f"{free_mb} MB free / {total_mb} MB total ({used_mb} MB used)"
                    stdout_out = detail + "\n"
                    if procs:
                        stdout_out += f"GPU processes: {len(procs)}\n"
                        for p in procs:
                            stdout_out += f"  PID {p['pid']}: {p['name']} ({p['used_mb']} MB)\n"
                    if free_mb < 15000 and total_mb > 0:
                        step_warnings.append(
                            f"Low GPU memory: {free_mb} MB free — miner needs ≥15 GB. "
                            f"{len(procs)} process(es) using GPU."
                        )
                else:
                    # Emit log event for long-running steps
                    if step["name"] in ("docker_install", "docker_image_pull", "docker_nvidia_runtime"):
                        yield _event("log", {"index": i, "line": f"Running: {step['cmd'][:80]}..."})

                    if step["name"] == "docker_install":
                        timeout = 360  # dpkg lock wait (up to 150s) + install (~120s)
                    elif step["name"] in ("docker_image_pull", "docker_nvidia_runtime"):
                        timeout = 600  # ~5GB image, slow networks need up to 10 min
                    else:
                        timeout = 30
                    retries = 0 if step["name"] == "docker_image_pull" else 2
                    stdout_out, stderr_out, exit_code = await ssh.run_command(step["cmd"], timeout=timeout, retries=retries)

                    if step["name"] == "docker_install":
                        passed = exit_code == 0 and "DOCKER_INSTALL_OK" in stdout_out
                        detail = "Docker + nvidia-container-toolkit" if passed else (stderr_out or stdout_out[-200:])
                    elif step["name"] == "docker_image_pull":
                        combined = stdout_out + stderr_out
                        passed = exit_code == 0 or "up to date" in combined.lower() or "pull complete" in combined.lower()
                        detail = BENCHMARK_IMAGE
                    elif step["name"] == "docker_available":
                        passed = exit_code == 0
                        detail = stdout_out.strip() if passed else stderr_out.strip()
                    elif step["name"] == "docker_nvidia_runtime":
                        passed = exit_code == 0
                        detail = stdout_out.strip() if passed else "Docker GPU runtime not available"
                        if not passed:
                            stderr_out = stderr_out or "nvidia container runtime may not be installed"
                    elif step["name"] == "disk_space":
                        passed = exit_code == 0
                        if passed:
                            raw = stdout_out.strip().replace("G", "")
                            try:
                                avail_gb = int(raw)
                                detail = f"{avail_gb} GB available"
                                if avail_gb < 50:
                                    step_warnings.append(f"Low disk space: {avail_gb} GB free (recommended ≥50 GB)")
                            except ValueError:
                                detail = stdout_out.strip()
                        else:
                            detail = stderr_out.strip() or "Could not check disk space"
                    elif step["name"] == "cuda_version":
                        passed = exit_code == 0
                        output = stdout_out.strip()
                        # Try to extract CUDA version from nvcc or driver version
                        cuda_match = re.search(r"release (\d+\.\d+)", output)
                        if cuda_match:
                            cuda_ver = cuda_match.group(1)
                            detail = f"CUDA {cuda_ver}"
                            try:
                                if float(cuda_ver) < 12.0:
                                    step_warnings.append(f"CUDA {cuda_ver} detected — 12.x+ recommended for optimal performance")
                            except ValueError:
                                pass
                        else:
                            detail = output[:80] if output else "CUDA toolkit not found"
                            if exit_code == 0:
                                detail = f"Driver: {output[:40]}"
                    elif step["name"] == "python_version":
                        passed = exit_code == 0
                        output = stdout_out.strip()
                        detail = output
                        py_match = re.search(r"(\d+)\.(\d+)", output)
                        if py_match:
                            major, minor = int(py_match.group(1)), int(py_match.group(2))
                            if major < 3 or (major == 3 and minor < 10):
                                step_warnings.append(f"Python {major}.{minor} detected — 3.10+ recommended")
                    elif step["name"] == "create_directories":
                        passed = exit_code == 0
                        detail = ", ".join(setup_dirs)
                    elif step["name"] == "benchmark_work_dir":
                        passed = exit_code == 0
                        detail = f"{work_dir} (775)"
                    else:
                        passed = exit_code == 0
                        detail = stdout_out.strip()[:100]
            except Exception as e:
                passed = False
                detail = str(e)
                stderr_out = str(e)

            duration_ms = int((time.monotonic() - step_start) * 1000)

            checks.append({"name": step["name"], "passed": passed, "detail": detail})
            if not passed:
                errors.append(f"{step['name']}: {detail}")
            if step_warnings:
                all_warnings.extend(step_warnings)

            # Emit result event with timing, logs, and warnings
            yield _event("step", {
                "index": i,
                "name": step["name"],
                "label": step["label"],
                "status": "passed" if passed else "failed",
                "detail": detail,
                "duration_ms": duration_ms,
                "stdout": stdout_out[:500] if stdout_out else "",
                "stderr": stderr_out[:500] if stderr_out else "",
                "warnings": step_warnings if step_warnings else None,
            })

        # Final status
        total_duration_ms = int((time.monotonic() - setup_start) * 1000)
        all_passed = all(c["passed"] for c in checks)
        instance.status = InstanceStatus.READY if all_passed else InstanceStatus.ERROR

        result = {
            "status": "ready" if all_passed else "error",
            "checks": checks,
            "errors": errors if errors else None,
            "warnings": all_warnings if all_warnings else None,
            "total_duration_ms": total_duration_ms,
        }

        instance.setup_completed_at = datetime.now(timezone.utc)
        instance.setup_result = json.dumps(result)
        await db.commit()

        if all_passed:
            logger.info(f"Instance {instance_id} setup complete — ready for benchmarks ({total_duration_ms}ms)")
        else:
            logger.error(f"Instance {instance_id} setup failed: {errors}")

        yield _event("done", result)

    async def check_status(self, db: AsyncSession, instance_id: int) -> dict:
        """Check instance status, sync with Shadeform API if provisioned.

        Also extracts IP from ssh_ip or ip field (Shadeform API variance).
        Enforces expires_at — transitions expired instances to ERROR.
        """
        instance = await self.get_instance(db, instance_id)
        if not instance:
            return {"status": "not_found"}

        # Enforce expiration before any other check
        # Compare as naive UTC — SQLite stores naive datetimes
        now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
        if (
            instance.expires_at
            and instance.expires_at.replace(tzinfo=None) < now_utc
            and instance.status not in (InstanceStatus.EXPIRED, InstanceStatus.DELETED)
        ):
            instance.status = InstanceStatus.EXPIRED
            instance.error_message = f"Instance expired at {instance.expires_at.isoformat()}"
            if not instance.deleted_at:
                instance.deleted_at = datetime.now(timezone.utc)

            # Auto-delete TensorDock instances on expiration (Shadeform uses
            # date_threshold at creation, but TensorDock has no native TTL).
            if instance.provider == "tensordock" and instance.shade_id:
                try:
                    await tensordock_client.delete_instance(instance.shade_id)
                    instance.status = InstanceStatus.DELETED
                    logger.warning("Instance %s: TensorDock instance %s auto-deleted on expiration", instance.id, instance.shade_id)
                except Exception as del_err:
                    logger.warning("Instance %s: TensorDock instance delete failed on expiration: %s", instance.id, del_err)

            await db.commit()
            logger.warning("Instance %s expired at %s — marked %s", instance.id, instance.expires_at, instance.status.value)
            return {"status": "expired", "expired": True, "error_message": instance.error_message}

        # ── TensorDock status check ────────────────────────────────
        if instance.provider == "tensordock" and instance.shade_id:
            try:
                td_data = await tensordock_client.get_instance(instance.shade_id)
                td_status = td_data.get("status", "unknown").lower()

                ssh_info = tensordock_client.extract_ssh_info(td_data)
                new_ip = ssh_info.get("ip")
                new_port = ssh_info.get("port", 22)

                if td_status == "running" and instance.status in (
                    InstanceStatus.PROVISIONING, InstanceStatus.ERROR,
                ):
                    instance.ip = new_ip or instance.ip
                    instance.ssh_port = new_port
                    if not instance.auto_setup:
                        instance.status = InstanceStatus.ACTIVE
                        if not instance.activated_at:
                            instance.activated_at = datetime.now(timezone.utc)
                elif td_status == "running" and instance.status == InstanceStatus.SETTING_UP:
                    # Don't change status — setup pipeline is actively running.
                    # Only update IP/port in case they changed.
                    instance.ip = new_ip or instance.ip
                    instance.ssh_port = new_port
                elif td_status in ("stopped", "terminated") and instance.status not in (
                    InstanceStatus.DELETED, InstanceStatus.EXPIRED,
                ):
                    # Don't mark DELETED if a background provision retry is in progress —
                    # the old TD instance may be "terminated" while a new one is being created.
                    # The retry loop manages the placeholder lifecycle.
                    _has_active_provision = False
                    try:
                        from app.main import _active_td_provisions
                        _td_task = _active_td_provisions.get(instance.id)
                        _has_active_provision = _td_task is not None and not _td_task.done()
                    except Exception:
                        pass
                    if not _has_active_provision:
                        instance.status = InstanceStatus.DELETED
                        if not instance.deleted_at:
                            instance.deleted_at = datetime.now(timezone.utc)
                elif new_ip and not instance.ip:
                    instance.ip = new_ip
                    instance.ssh_port = new_port

                await db.commit()
                return {
                    "status": instance.status.value,
                    "tensordock_status": td_status,
                    "ip": instance.ip,
                    "ssh_port": instance.ssh_port,
                    "shade_id": instance.shade_id,
                }
            except Exception as e:
                return {"status": instance.status.value, "error": str(e)}

        # ── Shadeform status check ────────────────────────────────
        if instance.shade_id:
            try:
                shade_data = await shadeform_client.get_instance(instance.shade_id)
                shade_status = shade_data.get("status", "unknown")
                shade_details = shade_data.get("status_details", "")

                # Extract IP (Shadeform API returns ssh_ip or ip)
                new_ip = shade_data.get("ssh_ip") or shade_data.get("ip")

                # Known non-terminal statuses that mean "still working"
                _PROVISIONING_STATUSES = {"active", "pending", "creating", "provisioning", "pending_provider"}
                _ERROR_KEYWORDS = {"error", "failed", "failure", "ran into"}

                # Detect provider error hidden in status_details
                shade_details_lower = (shade_details or "").lower()
                provider_error = any(kw in shade_details_lower for kw in _ERROR_KEYWORDS)

                if provider_error and instance.status not in (InstanceStatus.EXPIRED, InstanceStatus.DELETED):
                    # Provider reported an error via status_details — mark as ERROR
                    error_msg = f"Provisioning failed: {shade_status}"
                    if shade_details:
                        error_msg += f" — {shade_details}"
                    instance.status = InstanceStatus.ERROR
                    instance.error_message = error_msg
                    if not instance.deleted_at:
                        instance.deleted_at = datetime.now(timezone.utc)
                    await db.commit()
                    logger.warning(
                        "Instance %s provider error detected: %s (%s)",
                        instance.id, shade_status, shade_details,
                    )
                elif shade_status == "active" and instance.status in (
                    InstanceStatus.PROVISIONING,
                    InstanceStatus.ERROR,
                    InstanceStatus.SETTING_UP,
                ):
                    instance.ip = new_ip or instance.ip
                    # Don't transition when auto_setup — let sync_with_provider handle it
                    # to avoid race where check_status steals transition without triggering pipeline
                    if not instance.auto_setup:
                        instance.status = InstanceStatus.ACTIVE
                        if not instance.activated_at:
                            instance.activated_at = datetime.now(timezone.utc)
                elif (
                    shade_status not in _PROVISIONING_STATUSES
                    and instance.status in (InstanceStatus.PROVISIONING, InstanceStatus.ACTIVE)
                ):
                    # Provider returned an error/terminal status — mark as ERROR
                    error_msg = f"Provisioning failed: {shade_status}"
                    if shade_details:
                        error_msg += f" — {shade_details}"
                    instance.status = InstanceStatus.ERROR
                    instance.error_message = error_msg
                    if not instance.deleted_at:
                        instance.deleted_at = datetime.now(timezone.utc)
                    await db.commit()
                    logger.warning(
                        "Instance %s provisioning failed: %s (%s)",
                        instance.id, shade_status, shade_details,
                    )
                elif new_ip and not instance.ip:
                    instance.ip = new_ip

                return {
                    "status": instance.status.value,
                    "shade_status": shade_status,
                    "shade_details": shade_details,
                    "ip": instance.ip,
                    "shade_id": instance.shade_id,
                }
            except Exception as e:
                return {"status": instance.status.value, "error": str(e)}

        return {"status": instance.status.value}

    async def adopt(self, db: AsyncSession, ip: str, name: str | None = None, gpu_type: str | None = None, provider: str | None = None, shade_id: str | None = None, hourly_cost: float | None = None) -> Instance:
        instance = Instance(
            ip=ip,
            name=name or f"adopted-{ip}",
            gpu_type=gpu_type,
            status=InstanceStatus.ACTIVE,
            provider=provider or "manual",
            shade_id=shade_id,
            hourly_cost=hourly_cost,
        )
        db.add(instance)
        await db.flush()
        return instance

    async def extend(self, db: AsyncSession, instance_id: int, extra_hours: float) -> Instance:
        """Extend an instance's expires_at by extra_hours."""
        from datetime import timedelta

        if extra_hours < 0.5:
            raise ValueError("extra_hours must be >= 0.5")

        instance = await self.get_instance(db, instance_id)
        if not instance:
            raise ValueError(f"Instance {instance_id} not found")

        terminal = {InstanceStatus.DELETED, InstanceStatus.EXPIRED}
        if instance.status in terminal:
            raise ValueError(f"Cannot extend instance in {instance.status.value} state")

        now = datetime.now(timezone.utc)
        if instance.expires_at is None:
            instance.expires_at = now + timedelta(hours=extra_hours)
        else:
            if instance.expires_at.tzinfo is None:
                instance.expires_at = instance.expires_at.replace(tzinfo=timezone.utc)
            instance.expires_at = instance.expires_at + timedelta(hours=extra_hours)

        # Sync with Shadeform auto-delete if applicable
        if instance.shade_id and instance.provider not in ("tensordock", "manual"):
            try:
                await shadeform_client.update_instance(
                    instance.shade_id,
                    auto_delete_date=instance.expires_at.isoformat(),
                )
                logger.info(f"Shadeform auto-delete synced for instance {instance_id}")
            except Exception as e:
                logger.warning(f"Shadeform auto-delete sync failed for {instance_id}: {e} — local extend continues")

        logger.info(f"Instance {instance_id} extended by {extra_hours}h — new expires_at={instance.expires_at}")
        return instance

    async def delete(self, db: AsyncSession, instance_id: int) -> dict:
        instance = await self.get_instance(db, instance_id)
        if not instance:
            return {"status": "not_found"}

        # Cancel any in-flight background provision task
        try:
            from app.main import _active_td_provisions
            td_task = _active_td_provisions.get(instance_id)
            if td_task and not td_task.done():
                td_task.cancel()
                logger.info("Cancelled in-flight TensorDock provision for instance %d", instance_id)
        except Exception:
            pass  # best-effort cancellation

        remote_deleted = None
        remote_error = None

        if instance.shade_id:
            try:
                if instance.provider == "tensordock":
                    await tensordock_client.delete_instance(instance.shade_id)
                else:
                    await shadeform_client.delete_instance(instance.shade_id)
                remote_deleted = True
                logger.info(f"Instance {instance_id} deleted remotely (shade_id={instance.shade_id}, provider={instance.provider})")
            except Exception as e:
                remote_deleted = False
                remote_error = str(e)
                logger.warning(f"{instance.provider or 'shadeform'} delete failed for {instance.shade_id}: {e}")

        instance.status = InstanceStatus.DELETED
        instance.deleted_at = datetime.now(timezone.utc)
        return {
            "status": "deleted",
            "id": instance_id,
            "remote_deleted": remote_deleted,
            "remote_error": remote_error,
        }

    async def count(self, db: AsyncSession) -> int:
        result = await db.execute(select(func.count()).select_from(Instance).where(Instance.status != InstanceStatus.DELETED))
        return result.scalar_one()

    async def get_ready_instances(self, db: AsyncSession) -> list[Instance]:
        result = await db.execute(
            select(Instance)
            .where(Instance.status.in_([InstanceStatus.ACTIVE, InstanceStatus.READY]))
            .order_by(Instance.created_at.desc())
        )
        return list(result.scalars().all())

    async def auto_setup_pipeline(self, db: AsyncSession, instance_id: int) -> dict:
        """Run setup (and optionally benchmark) for an auto_setup instance.

        Called as a background task when sync detects PROVISIONING -> ACTIVE.
        Uses a SINGLE DB session with strategic commits for frontend visibility.
        """
        instance = await self.get_instance(db, instance_id)
        if not instance:
            return {"status": "error", "message": f"Instance {instance_id} not found"}

        if not instance.auto_setup:
            return {"status": "skipped", "message": "auto_setup not enabled"}

        if instance.setup_completed_at is not None:
            return {"status": "skipped", "message": "setup already completed"}

        # Guard: use SETTING_UP status as atomic lock (not auto_setup_progress)
        if instance.status == InstanceStatus.SETTING_UP:
            return {"status": "skipped", "message": "pipeline already running"}

        logger.info("Auto-setup pipeline starting for instance %d (%s)", instance_id, instance.ip)

        # Determine if benchmark step is included
        auto_config = None
        if instance.auto_config:
            auto_config = json.loads(instance.auto_config) if isinstance(instance.auto_config, str) else instance.auto_config
        has_benchmark = bool(auto_config and auto_config.get("auto_benchmark"))

        # Build step list
        steps = [
            {"name": "ssh_wait", "label": "Aguardando SSH", "status": "pending"},
            {"name": "setup", "label": "Configurando instância", "status": "pending"},
        ]
        if has_benchmark:
            steps.append({"name": "start_benchmark", "label": "Iniciando benchmark", "status": "pending"})

        started_at = datetime.now(timezone.utc).isoformat()

        def _make_progress(current_step: str, error: str | None = None) -> dict:
            current_idx = next((i for i, s in enumerate(steps) if s["name"] == current_step), 0)
            return {
                "started_at": started_at,
                "current_step": current_step,
                "current_step_index": current_idx,
                "total_steps": len(steps),
                "steps": steps,
                "error": error,
            }

        def _set_step(name: str, status: str) -> None:
            for s in steps:
                if s["name"] == name:
                    s["status"] = status
                    break

        # ── COMMIT 1: Mark SETTING_UP + initial progress ──
        _set_step("ssh_wait", "running")
        instance.status = InstanceStatus.SETTING_UP
        instance.auto_setup_progress = json.dumps(_make_progress("ssh_wait"))
        await db.commit()

        # ── Step 1: SSH wait with real connection test ──
        if not instance.ip:
            _set_step("ssh_wait", "error")
            instance.status = InstanceStatus.ERROR
            instance.error_message = "No IP address available"
            instance.auto_setup_progress = json.dumps(_make_progress("ssh_wait", error="No IP"))
            instance.setup_completed_at = datetime.now(timezone.utc)
            await db.commit()
            return {"status": "error", "message": "No IP address"}

        is_tensordock = instance.provider == "tensordock"
        ssh_user = TENSORDOCK_SSH_USER if is_tensordock else SSH_USER
        ssh_port = instance.ssh_port or 22
        _key = TENSORDOCK_SSH_KEY if is_tensordock else None
        ssh = SSHClient(host=instance.ip, user=ssh_user, port=ssh_port, key_path=_key)
        ssh_ready = False
        for attempt in range(1, 13):  # up to ~120s (10s * 12)
            try:
                stdout, _, exit_code = await ssh.run_command("echo ready")
                if exit_code == 0:
                    ssh_ready = True
                    break
            except Exception:
                pass
            await asyncio.sleep(10)
            ssh = SSHClient(host=instance.ip, user=ssh_user, port=ssh_port, key_path=_key)

        if not ssh_ready:
            _set_step("ssh_wait", "error")
            instance.status = InstanceStatus.ERROR
            instance.error_message = "SSH not reachable after 120s"
            instance.auto_setup_progress = json.dumps(_make_progress("ssh_wait", error="SSH timeout"))
            instance.setup_completed_at = datetime.now(timezone.utc)
            await db.commit()
            return {"status": "error", "message": "SSH timeout"}

        _set_step("ssh_wait", "done")

        # ── COMMIT 2: SSH done, setup starting ──
        is_tensordock = instance.provider == "tensordock"
        setup_dirs = TENSORDOCK_SETUP_DIRS if is_tensordock else SETUP_DIRS
        work_dir = BENCHMARK_WORK_DIR

        _set_step("setup", "running")

        # Build sub-steps for the "setup" macro step
        sub_step_defs = [
            {"name": "create_directories", "label": "Create workspace dirs"},
            {"name": "benchmark_work_dir", "label": "Create benchmark work dir"},
        ]
        if is_tensordock:
            sub_step_defs.append({"name": "docker_install", "label": "Install Docker + nvidia-toolkit"})
        sub_step_defs.extend([
            {"name": "docker_available", "label": "Verify Docker"},
            {"name": "docker_image_pull", "label": "Pull benchmark image"},
            {"name": "gpu_verified", "label": "Verify GPU access"},
        ])

        sub_steps = [{"name": d["name"], "label": d["label"], "status": "pending"} for d in sub_step_defs]
        # Attach sub_steps to the "setup" step
        for s in steps:
            if s["name"] == "setup":
                s["sub_steps"] = sub_steps
                break

        def _set_sub_step(name: str, status: str, *, detail: str | None = None, duration_ms: int | None = None) -> None:
            for ss in sub_steps:
                if ss["name"] == name:
                    ss["status"] = status
                    if detail is not None:
                        ss["detail"] = detail
                    if duration_ms is not None:
                        ss["duration_ms"] = duration_ms
                    break

        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()

        # ── Step 2: Run setup checks inline (same session, same object) ──
        checks = []
        errors = []

        # Check 1: Create workspace directories
        _set_sub_step("create_directories", "running")
        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()
        _t0 = _time.monotonic()
        try:
            dirs_cmd = f"mkdir -p {' '.join(setup_dirs)}"
            stdout, stderr, exit_code = await ssh.run_command(dirs_cmd)
            passed = exit_code == 0
            checks.append({"name": "create_directories", "passed": passed, "detail": ", ".join(setup_dirs)})
            if not passed:
                errors.append(f"directories: {stderr}")
        except Exception as e:
            checks.append({"name": "create_directories", "passed": False, "detail": str(e)})
            errors.append(f"directories: {e}")
            passed = False
        _set_sub_step("create_directories", "passed" if passed else "failed",
                       detail=checks[-1].get("detail"), duration_ms=int((_time.monotonic() - _t0) * 1000))
        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()

        # Check 2: Create work directory
        _set_sub_step("benchmark_work_dir", "running")
        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()
        _t0 = _time.monotonic()
        try:
            work_cmd = (
                f"sudo mkdir -p {work_dir} && "
                f"sudo chmod 777 {work_dir} && "
                f"sudo chown {ssh_user}:{ssh_user} {work_dir}"
            ) if is_tensordock else (
                f"sudo mkdir -p {work_dir} && "
                f"sudo chmod 775 {work_dir} && "
                f"sudo chown {ssh_user}:{ssh_user} {work_dir}"
            )
            stdout, stderr, exit_code = await ssh.run_command(work_cmd)
            passed = exit_code == 0
            checks.append({"name": "benchmark_work_dir", "passed": passed, "detail": f"{work_dir} (777)" if is_tensordock else f"{work_dir} (775)"})
            if not passed:
                errors.append(f"benchmark_work: {stderr}")
        except Exception as e:
            checks.append({"name": "benchmark_work_dir", "passed": False, "detail": str(e)})
            errors.append(f"benchmark_work: {e}")
            passed = False
        _set_sub_step("benchmark_work_dir", "passed" if passed else "failed",
                       detail=checks[-1].get("detail"), duration_ms=int((_time.monotonic() - _t0) * 1000))
        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()

        # Check 2.5: Install Docker + nvidia-container-toolkit (TensorDock only — skip if pre-installed)
        if is_tensordock:
            _set_sub_step("docker_install", "running")
            instance.auto_setup_progress = json.dumps(_make_progress("setup"))
            await db.commit()
            _t0 = _time.monotonic()

            # Check if Docker is already installed (ml_everything image has it)
            # Use longer timeout (30s) + retries — SSH can be slow right after VM boot
            _docker_exists = False
            for _docker_check_attempt in range(3):
                try:
                    _dout, _, _drc = await ssh.run_command("sudo docker --version", timeout=30)
                    _docker_exists = _drc == 0 and "Docker version" in _dout
                    if _docker_exists:
                        break
                except Exception:
                    if _docker_check_attempt < 2:
                        await asyncio.sleep(5)

            if _docker_exists:
                passed = True
                checks.append({"name": "docker_install", "passed": True, "detail": "Docker already installed (skipped)"})
            else:
                try:
                    # Wait for dpkg lock (unattended-upgrades runs on fresh Ubuntu VMs)
                    # then install Docker + nvidia-container-toolkit
                    install_cmd = (
                        "for i in $(seq 1 30); do "
                        "  sudo fuser /var/lib/dpkg/lock-frontend >/dev/null 2>&1 || break; "
                        "  echo \"Waiting for dpkg lock ($i/30)...\"; sleep 5; "
                        "done && "
                        # Download to file so exit code is preserved (pipe to sh discards it)
                        "curl -fsSL https://get.docker.com -o /tmp/get-docker.sh && "
                        "sudo sh /tmp/get-docker.sh > /tmp/docker-install.log 2>&1 && tail -5 /tmp/docker-install.log && "
                        "curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | "
                        "sudo gpg --batch --yes --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg 2>&1 && "
                        "curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list | "
                        "sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' | "
                        "sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list > /dev/null && "
                        "sudo apt-get update -qq 2>&1 | tail -1 && "
                        "sudo apt-get install -y -qq nvidia-container-toolkit 2>&1 | tail -3 && "
                        "sudo nvidia-ctk runtime configure --runtime=docker 2>&1 | tail -1 && "
                        "(sudo systemctl restart docker 2>/dev/null || sudo service docker restart 2>/dev/null) && "
                        "sleep 2 && sudo docker info >/dev/null 2>&1 && "
                        "echo DOCKER_INSTALL_OK"
                    )
                    # Timeout 420s: up to 200s dpkg wait + ~150s install
                    stdout, stderr, exit_code = await ssh.run_command(install_cmd, timeout=420)
                    passed = exit_code == 0 and "DOCKER_INSTALL_OK" in stdout
                    checks.append({"name": "docker_install", "passed": passed, "detail": "Docker + nvidia-container-toolkit"})
                    if not passed:
                        errors.append(f"docker_install: {stderr or stdout[-200:]}")
                except Exception as e:
                    checks.append({"name": "docker_install", "passed": False, "detail": str(e)})
                    errors.append(f"docker_install: {e}")
                    passed = False
            _set_sub_step("docker_install", "passed" if passed else "failed",
                           detail=checks[-1].get("detail"), duration_ms=int((_time.monotonic() - _t0) * 1000))
            instance.auto_setup_progress = json.dumps(_make_progress("setup"))
            await db.commit()

            # If docker install failed, skip remaining checks — they will all fail
            if not passed:
                _set_step("setup", "error")
                error_msg = "; ".join(errors)
                instance.status = InstanceStatus.ERROR
                instance.setup_completed_at = datetime.now(timezone.utc)
                instance.error_message = error_msg
                instance.setup_result = json.dumps({"status": "error", "checks": checks, "errors": errors})
                instance.auto_setup_progress = json.dumps(_make_progress("setup", error=error_msg))
                await db.commit()
                logger.error("Auto-setup aborted for instance %d: docker install failed: %s", instance_id, errors)
                return {"status": "error", "checks": checks, "errors": errors}

            # Add user to docker group (separate step — must not fail silently in install chain)
            try:
                await ssh.run_command(f"sudo usermod -aG docker {ssh_user}")
                # Close cached SSH connection so next session picks up the docker group
                ssh.close_cached()
            except Exception:
                pass  # non-blocking: sudo docker commands will still work

        # Checks 3-4: Docker verification (all providers)
        _set_sub_step("docker_available", "running")
        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()
        _t0 = _time.monotonic()
        try:
            docker_cmd = "sudo docker --version" if is_tensordock else "docker --version"
            stdout, stderr, exit_code = await ssh.run_command(docker_cmd)
            passed = exit_code == 0
            checks.append({"name": "docker_available", "passed": passed, "detail": stdout.strip() if passed else stderr})
            if not passed:
                errors.append(f"docker: {stderr}")
        except Exception as e:
            checks.append({"name": "docker_available", "passed": False, "detail": str(e)})
            errors.append(f"docker: {e}")
            passed = False
        _set_sub_step("docker_available", "passed" if passed else "failed",
                       detail=checks[-1].get("detail"), duration_ms=int((_time.monotonic() - _t0) * 1000))
        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()

        _set_sub_step("docker_image_pull", "running")
        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()
        _t0 = _time.monotonic()
        try:
            dp = "sudo " if is_tensordock else ""
            # Launch pull in background with nohup — survives SSH disconnection.
            # Avoids paramiko recv_exit_status() hang when SSH drops during a
            # long pull (~5-10 min for the ~8GB compressed image).
            await ssh.run_command(
                f"nohup {dp}docker pull {BENCHMARK_IMAGE} > /tmp/docker_pull.log 2>&1 &",
                timeout=15, retries=0,
            )
            # Poll until image exists or timeout (600s)
            _pull_poll = 15
            _pull_timeout = 600
            passed = False
            while (_time.monotonic() - _t0) < _pull_timeout:
                await asyncio.sleep(_pull_poll)
                try:
                    out, _, _ = await ssh.run_command(
                        f"{dp}docker images -q {BENCHMARK_IMAGE}", timeout=15, retries=1,
                    )
                    if out.strip():
                        passed = True
                        break
                except Exception:
                    continue  # SSH reconnect on next poll
            if not passed:
                try:
                    log_out, _, _ = await ssh.run_command("tail -20 /tmp/docker_pull.log", timeout=10, retries=0)
                except Exception:
                    log_out = "could not read pull log"
                errors.append(f"docker_pull: timeout after {_pull_timeout}s. Log: {log_out[:200]}")
            checks.append({"name": "docker_image_pull", "passed": passed, "detail": BENCHMARK_IMAGE})
        except Exception as e:
            checks.append({"name": "docker_image_pull", "passed": False, "detail": str(e)})
            errors.append(f"docker_pull: {e}")
            passed = False
        _set_sub_step("docker_image_pull", "passed" if passed else "failed",
                       detail=checks[-1].get("detail"), duration_ms=int((_time.monotonic() - _t0) * 1000))
        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()

        # Check 4.5: Ensure NVIDIA driver (TensorDock only)
        if is_tensordock:
            _set_sub_step("nvidia_driver", "running")
            instance.auto_setup_progress = json.dumps(_make_progress("setup"))
            await db.commit()
            _t0 = _time.monotonic()
            try:
                _, _, _smi_rc = await ssh.run_command("nvidia-smi --version", timeout=10)
                if _smi_rc != 0:
                    driver_cmd = (
                        "for i in $(seq 1 30); do "
                        "  sudo fuser /var/lib/dpkg/lock-frontend >/dev/null 2>&1 || break; "
                        "  sleep 5; "
                        "done && "
                        "sudo apt-get install -y -qq nvidia-driver-570-open 2>&1 | tail -3 && "
                        "echo NVIDIA_DRIVER_OK"
                    )
                    stdout, stderr, exit_code = await ssh.run_command(driver_cmd, timeout=300)
                    passed = exit_code == 0 and "NVIDIA_DRIVER_OK" in stdout
                    detail = "nvidia-driver-570-open installed" if passed else (stderr or stdout)[-200:]
                    checks.append({"name": "nvidia_driver", "passed": passed, "detail": detail})
                    if not passed:
                        errors.append(f"nvidia_driver: {detail}")
                else:
                    passed = True
                    checks.append({"name": "nvidia_driver", "passed": True, "detail": "nvidia-smi already present (skipped)"})
            except Exception as e:
                passed = False
                checks.append({"name": "nvidia_driver", "passed": False, "detail": str(e)})
                errors.append(f"nvidia_driver: {e}")
            _set_sub_step("nvidia_driver", "passed" if passed else "failed",
                           detail=checks[-1].get("detail"), duration_ms=int((_time.monotonic() - _t0) * 1000))
            instance.auto_setup_progress = json.dumps(_make_progress("setup"))
            await db.commit()

        # Check 5: Verify GPU access
        _set_sub_step("gpu_verified", "running")
        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()
        _t0 = _time.monotonic()
        try:
            gpu_info = await ssh.check_gpu()
            has_gpus = gpu_info.get("count", 0) > 0
            passed = has_gpus
            checks.append({
                "name": "gpu_verified",
                "passed": has_gpus,
                "detail": gpu_info.get("gpus", [{}])[0].get("name", "unknown") if has_gpus else "No GPU detected",
            })
            if not has_gpus:
                errors.append("gpu: no GPU detected")
        except Exception as e:
            checks.append({"name": "gpu_verified", "passed": False, "detail": str(e)})
            errors.append(f"gpu: {e}")
            passed = False
        _set_sub_step("gpu_verified", "passed" if passed else "failed",
                       detail=checks[-1].get("detail"), duration_ms=int((_time.monotonic() - _t0) * 1000))
        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()

        # ── Setup result ──
        all_passed = all(c["passed"] for c in checks)
        setup_result = {
            "status": "ready" if all_passed else "error",
            "checks": checks,
            "errors": errors if errors else None,
        }

        instance.status = InstanceStatus.READY if all_passed else InstanceStatus.ERROR
        instance.setup_completed_at = datetime.now(timezone.utc)
        instance.setup_result = json.dumps(setup_result)
        if not all_passed:
            instance.error_message = "; ".join(errors)

        if all_passed:
            _set_step("setup", "done")
        else:
            _set_step("setup", "error")
            error_msg = "; ".join(errors)
            instance.auto_setup_progress = json.dumps(_make_progress("setup", error=error_msg))
            await db.commit()
            logger.error("Auto-setup failed for instance %d: %s", instance_id, errors)
            return setup_result

        # ── COMMIT 3: Setup done, status=READY ──
        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()

        if all_passed:
            logger.info("Instance %d setup complete — ready for benchmarks", instance_id)

        # ── Step 3: Auto-benchmark (optional) ──
        if has_benchmark:
            _set_step("start_benchmark", "running")
            instance.auto_setup_progress = json.dumps(_make_progress("start_benchmark"))
            await db.commit()  # COMMIT 4: benchmark starting

            try:
                from app.services.benchmark_service import benchmark_service

                miner_version_id = auto_config.get("miner_version_id")
                if auto_config.get("code_source") == "miner_version" and not miner_version_id:
                    from app.models.miner_version import MinerVersion
                    result = await db.execute(
                        select(MinerVersion).order_by(MinerVersion.created_at.desc()).limit(1)
                    )
                    latest = result.scalar_one_or_none()
                    if latest:
                        miner_version_id = latest.id

                from app.models.epoch import Epoch

                epoch_number = auto_config.get("epoch_number")
                if not epoch_number:
                    # Resolve to latest epoch at start time (not provision time)
                    latest_epoch = await db.execute(
                        select(Epoch.epoch_number).order_by(Epoch.epoch_number.desc()).limit(1)
                    )
                    epoch_number = latest_epoch.scalar_one_or_none()
                    if not epoch_number:
                        raise ValueError("No epochs found in DB — cannot start auto-benchmark without any synced epochs")
                    logger.info("Auto-benchmark: resolved epoch_number to latest=%d", epoch_number)

                # Validate epoch exists in DB — fail early instead of generating bad input
                epoch_exists = await db.execute(
                    select(Epoch.id).where(Epoch.epoch_number == epoch_number).limit(1)
                )
                if not epoch_exists.scalar_one_or_none():
                    raise ValueError(f"epoch {epoch_number} not found in DB — cannot run benchmark with unknown epoch")

                run = await benchmark_service.start_run(
                    db,
                    instance_id=instance_id,
                    epoch_number=epoch_number,
                    code_source=auto_config.get("code_source", "miner_version"),
                    miner_version_id=miner_version_id,
                    timeout_seconds=auto_config.get("timeout_seconds", 900),
                )
                _set_step("start_benchmark", "done")
                logger.info("Auto-benchmark started: run_id=%d for instance %d", run.id, instance_id)
            except Exception as e:
                # 409 = benchmark already running on this instance — treat as success
                is_conflict = hasattr(e, "status_code") and e.status_code == 409
                if is_conflict:
                    _set_step("start_benchmark", "done")
                    logger.info("Auto-benchmark skipped for instance %d (409: already running)", instance_id)
                else:
                    _set_step("start_benchmark", "error")
                    instance.error_message = f"Benchmark failed to start: {str(e)[:300]}"
                    instance.auto_setup_progress = json.dumps(
                        _make_progress("start_benchmark", error=str(e))
                    )
                    await db.commit()
                    logger.error("Auto-benchmark failed for instance %d: %s", instance_id, e)
                    return setup_result

        # ── COMMIT 5: Pipeline complete, clear progress ──
        instance.auto_setup_progress = None
        await db.commit()

        return setup_result

    async def manual_setup_pipeline(self, db: AsyncSession, instance_id: int) -> dict:
        """Run setup for a manually-triggered instance (no SSH wait, no benchmark).

        Same checks as auto_setup_pipeline step 2, with sub-step progress tracking.
        Called as a background task from _fire_manual_setup().
        """
        instance = await self.get_instance(db, instance_id)
        if not instance:
            return {"status": "error", "message": f"Instance {instance_id} not found"}

        if not instance.ip:
            instance.status = InstanceStatus.ERROR
            instance.error_message = "No IP address available"
            instance.setup_completed_at = datetime.now(timezone.utc)
            await db.commit()
            return {"status": "error", "message": "No IP address"}

        logger.info("Manual setup pipeline starting for instance %d (%s)", instance_id, instance.ip)

        is_tensordock = instance.provider == "tensordock"
        ssh_user = TENSORDOCK_SSH_USER if is_tensordock else SSH_USER
        ssh_port = instance.ssh_port or 22
        _key = TENSORDOCK_SSH_KEY if is_tensordock else None
        setup_dirs = TENSORDOCK_SETUP_DIRS if is_tensordock else SETUP_DIRS
        work_dir = BENCHMARK_WORK_DIR

        # Build sub-steps for the single "setup" macro step
        sub_step_defs = [
            {"name": "create_directories", "label": "Create workspace dirs"},
            {"name": "benchmark_work_dir", "label": "Create benchmark work dir"},
        ]
        if is_tensordock:
            sub_step_defs.append({"name": "docker_install", "label": "Install Docker + nvidia-toolkit"})
        sub_step_defs.extend([
            {"name": "docker_available", "label": "Verify Docker"},
            {"name": "docker_image_pull", "label": "Pull benchmark image"},
        ])
        if is_tensordock:
            sub_step_defs.append({"name": "nvidia_driver", "label": "Ensure NVIDIA driver"})
        sub_step_defs.append({"name": "gpu_verified", "label": "Verify GPU access"})

        sub_steps = [{"name": d["name"], "label": d["label"], "status": "pending"} for d in sub_step_defs]

        steps = [
            {"name": "setup", "label": "Configurando instância", "status": "running", "sub_steps": sub_steps},
        ]

        started_at = datetime.now(timezone.utc).isoformat()

        def _make_progress(current_step: str, error: str | None = None) -> dict:
            current_idx = next((i for i, s in enumerate(steps) if s["name"] == current_step), 0)
            return {
                "started_at": started_at,
                "current_step": current_step,
                "current_step_index": current_idx,
                "total_steps": len(steps),
                "steps": steps,
                "error": error,
            }

        def _set_sub_step(name: str, status: str, *, detail: str | None = None, duration_ms: int | None = None) -> None:
            for ss in sub_steps:
                if ss["name"] == name:
                    ss["status"] = status
                    if detail is not None:
                        ss["detail"] = detail
                    if duration_ms is not None:
                        ss["duration_ms"] = duration_ms
                    break

        # COMMIT 1: initial progress
        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()

        # Establish SSH connection (with retry)
        ssh = SSHClient(host=instance.ip, user=ssh_user, port=ssh_port, key_path=_key)
        checks = []
        errors = []

        # Check 1: Create workspace directories
        _set_sub_step("create_directories", "running")
        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()
        _t0 = _time.monotonic()
        _MAX_SSH_RETRIES = 3
        _dirs_passed = False
        for _attempt in range(1, _MAX_SSH_RETRIES + 1):
            try:
                dirs_cmd = f"mkdir -p {' '.join(setup_dirs)}"
                stdout, stderr, exit_code = await ssh.run_command(dirs_cmd)
                _dirs_passed = exit_code == 0
                if _dirs_passed:
                    checks.append({"name": "create_directories", "passed": True, "detail": ", ".join(setup_dirs)})
                    break
                errors_detail = f"directories: {stderr}"
            except Exception as e:
                errors_detail = f"directories: {e}"
            if not _dirs_passed and _attempt < _MAX_SSH_RETRIES:
                logger.info("Manual setup SSH attempt %d/%d failed for instance %s, retrying in %ds...",
                            _attempt, _MAX_SSH_RETRIES, instance_id, _attempt * 10)
                await asyncio.sleep(_attempt * 10)
                ssh = SSHClient(host=instance.ip, user=ssh_user, port=ssh_port, key_path=_key)
        if not _dirs_passed:
            checks.append({"name": "create_directories", "passed": False, "detail": errors_detail})
            errors.append(errors_detail)
        passed = _dirs_passed
        _set_sub_step("create_directories", "passed" if passed else "failed",
                       detail=checks[-1].get("detail"), duration_ms=int((_time.monotonic() - _t0) * 1000))
        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()

        # Check 2: Create work directory
        _set_sub_step("benchmark_work_dir", "running")
        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()
        _t0 = _time.monotonic()
        try:
            work_cmd = (
                f"sudo mkdir -p {work_dir} && "
                f"sudo chmod 777 {work_dir} && "
                f"sudo chown {ssh_user}:{ssh_user} {work_dir}"
            ) if is_tensordock else (
                f"sudo mkdir -p {work_dir} && "
                f"sudo chmod 775 {work_dir} && "
                f"sudo chown {ssh_user}:{ssh_user} {work_dir}"
            )
            stdout, stderr, exit_code = await ssh.run_command(work_cmd)
            passed = exit_code == 0
            checks.append({"name": "benchmark_work_dir", "passed": passed, "detail": f"{work_dir} (777)" if is_tensordock else f"{work_dir} (775)"})
            if not passed:
                errors.append(f"benchmark_work: {stderr}")
        except Exception as e:
            checks.append({"name": "benchmark_work_dir", "passed": False, "detail": str(e)})
            errors.append(f"benchmark_work: {e}")
            passed = False
        _set_sub_step("benchmark_work_dir", "passed" if passed else "failed",
                       detail=checks[-1].get("detail"), duration_ms=int((_time.monotonic() - _t0) * 1000))
        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()

        # Check 2.5: Install Docker + nvidia-container-toolkit (TensorDock only — skip if pre-installed)
        if is_tensordock:
            _set_sub_step("docker_install", "running")
            instance.auto_setup_progress = json.dumps(_make_progress("setup"))
            await db.commit()
            _t0 = _time.monotonic()

            # Check if Docker is already installed (ml_everything image has it)
            # Use longer timeout (30s) + retries — SSH can be slow right after VM boot
            _docker_exists = False
            for _docker_check_attempt in range(3):
                try:
                    _dout, _, _drc = await ssh.run_command("sudo docker --version", timeout=30)
                    _docker_exists = _drc == 0 and "Docker version" in _dout
                    if _docker_exists:
                        break
                except Exception:
                    if _docker_check_attempt < 2:
                        await asyncio.sleep(5)

            if _docker_exists:
                passed = True
                checks.append({"name": "docker_install", "passed": True, "detail": "Docker already installed (skipped)"})
            else:
                try:
                    install_cmd = (
                        "for i in $(seq 1 30); do "
                        "  sudo fuser /var/lib/dpkg/lock-frontend >/dev/null 2>&1 || break; "
                        "  echo \"Waiting for dpkg lock ($i/30)...\"; sleep 5; "
                        "done && "
                        "curl -fsSL https://get.docker.com -o /tmp/get-docker.sh && "
                        "sudo sh /tmp/get-docker.sh > /tmp/docker-install.log 2>&1 && tail -5 /tmp/docker-install.log && "
                        "curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | "
                        "sudo gpg --batch --yes --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg 2>&1 && "
                        "curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list | "
                        "sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' | "
                        "sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list > /dev/null && "
                        "sudo apt-get update -qq 2>&1 | tail -1 && "
                        "sudo apt-get install -y -qq nvidia-container-toolkit 2>&1 | tail -3 && "
                        "sudo nvidia-ctk runtime configure --runtime=docker 2>&1 | tail -1 && "
                        "(sudo systemctl restart docker 2>/dev/null || sudo service docker restart 2>/dev/null) && "
                        "sleep 2 && sudo docker info >/dev/null 2>&1 && "
                        "echo DOCKER_INSTALL_OK"
                    )
                    stdout, stderr, exit_code = await ssh.run_command(install_cmd, timeout=420)
                    passed = exit_code == 0 and "DOCKER_INSTALL_OK" in stdout
                    checks.append({"name": "docker_install", "passed": passed, "detail": "Docker + nvidia-container-toolkit"})
                    if not passed:
                        errors.append(f"docker_install: {stderr or stdout[-200:]}")
                except Exception as e:
                    checks.append({"name": "docker_install", "passed": False, "detail": str(e)})
                    errors.append(f"docker_install: {e}")
                    passed = False
            _set_sub_step("docker_install", "passed" if passed else "failed",
                           detail=checks[-1].get("detail"), duration_ms=int((_time.monotonic() - _t0) * 1000))
            instance.auto_setup_progress = json.dumps(_make_progress("setup"))
            await db.commit()

            # Add user to docker group (separate step — non-blocking)
            try:
                await ssh.run_command(f"sudo usermod -aG docker {ssh_user}")
                ssh.close_cached()
            except Exception:
                pass

        # Checks 3-4: Docker verification (all providers)
        _set_sub_step("docker_available", "running")
        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()
        _t0 = _time.monotonic()
        try:
            docker_cmd = "sudo docker --version" if is_tensordock else "docker --version"
            stdout, stderr, exit_code = await ssh.run_command(docker_cmd)
            passed = exit_code == 0
            checks.append({"name": "docker_available", "passed": passed, "detail": stdout.strip() if passed else stderr})
            if not passed:
                errors.append(f"docker: {stderr}")
        except Exception as e:
            checks.append({"name": "docker_available", "passed": False, "detail": str(e)})
            errors.append(f"docker: {e}")
            passed = False
        _set_sub_step("docker_available", "passed" if passed else "failed",
                       detail=checks[-1].get("detail"), duration_ms=int((_time.monotonic() - _t0) * 1000))
        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()

        _set_sub_step("docker_image_pull", "running")
        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()
        _t0 = _time.monotonic()
        try:
            dp = "sudo " if is_tensordock else ""
            # Launch pull in background with nohup — survives SSH disconnection.
            # Avoids paramiko recv_exit_status() hang when SSH drops during a
            # long pull (~5-10 min for the ~8GB compressed image).
            await ssh.run_command(
                f"nohup {dp}docker pull {BENCHMARK_IMAGE} > /tmp/docker_pull.log 2>&1 &",
                timeout=15, retries=0,
            )
            # Poll until image exists or timeout (600s)
            _pull_poll = 15
            _pull_timeout = 600
            passed = False
            while (_time.monotonic() - _t0) < _pull_timeout:
                await asyncio.sleep(_pull_poll)
                try:
                    out, _, _ = await ssh.run_command(
                        f"{dp}docker images -q {BENCHMARK_IMAGE}", timeout=15, retries=1,
                    )
                    if out.strip():
                        passed = True
                        break
                except Exception:
                    continue  # SSH reconnect on next poll
            if not passed:
                try:
                    log_out, _, _ = await ssh.run_command("tail -20 /tmp/docker_pull.log", timeout=10, retries=0)
                except Exception:
                    log_out = "could not read pull log"
                errors.append(f"docker_pull: timeout after {_pull_timeout}s. Log: {log_out[:200]}")
            checks.append({"name": "docker_image_pull", "passed": passed, "detail": BENCHMARK_IMAGE})
        except Exception as e:
            checks.append({"name": "docker_image_pull", "passed": False, "detail": str(e)})
            errors.append(f"docker_pull: {e}")
            passed = False
        _set_sub_step("docker_image_pull", "passed" if passed else "failed",
                       detail=checks[-1].get("detail"), duration_ms=int((_time.monotonic() - _t0) * 1000))
        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()

        # Check 4.5: Ensure NVIDIA driver (TensorDock only)
        if is_tensordock:
            _set_sub_step("nvidia_driver", "running")
            instance.auto_setup_progress = json.dumps(_make_progress("setup"))
            await db.commit()
            _t0 = _time.monotonic()
            try:
                _, _, _smi_rc = await ssh.run_command("nvidia-smi --version", timeout=10)
                if _smi_rc != 0:
                    driver_cmd = (
                        "for i in $(seq 1 30); do "
                        "  sudo fuser /var/lib/dpkg/lock-frontend >/dev/null 2>&1 || break; "
                        "  sleep 5; "
                        "done && "
                        "sudo apt-get install -y -qq nvidia-driver-570-open 2>&1 | tail -3 && "
                        "echo NVIDIA_DRIVER_OK"
                    )
                    stdout, stderr, exit_code = await ssh.run_command(driver_cmd, timeout=300)
                    passed = exit_code == 0 and "NVIDIA_DRIVER_OK" in stdout
                    detail = "nvidia-driver-570-open installed" if passed else (stderr or stdout)[-200:]
                    checks.append({"name": "nvidia_driver", "passed": passed, "detail": detail})
                    if not passed:
                        errors.append(f"nvidia_driver: {detail}")
                else:
                    passed = True
                    checks.append({"name": "nvidia_driver", "passed": True, "detail": "nvidia-smi already present (skipped)"})
            except Exception as e:
                passed = False
                checks.append({"name": "nvidia_driver", "passed": False, "detail": str(e)})
                errors.append(f"nvidia_driver: {e}")
            _set_sub_step("nvidia_driver", "passed" if passed else "failed",
                           detail=checks[-1].get("detail"), duration_ms=int((_time.monotonic() - _t0) * 1000))
            instance.auto_setup_progress = json.dumps(_make_progress("setup"))
            await db.commit()

        # Check 5: Verify GPU access
        _set_sub_step("gpu_verified", "running")
        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()
        _t0 = _time.monotonic()
        try:
            gpu_info = await ssh.check_gpu()
            has_gpus = gpu_info.get("count", 0) > 0
            passed = has_gpus
            checks.append({
                "name": "gpu_verified",
                "passed": has_gpus,
                "detail": gpu_info.get("gpus", [{}])[0].get("name", "unknown") if has_gpus else "No GPU detected",
            })
            if not has_gpus:
                errors.append("gpu: no GPU detected")
        except Exception as e:
            checks.append({"name": "gpu_verified", "passed": False, "detail": str(e)})
            errors.append(f"gpu: {e}")
            passed = False
        _set_sub_step("gpu_verified", "passed" if passed else "failed",
                       detail=checks[-1].get("detail"), duration_ms=int((_time.monotonic() - _t0) * 1000))
        instance.auto_setup_progress = json.dumps(_make_progress("setup"))
        await db.commit()

        # ── Setup result ──
        all_passed = all(c["passed"] for c in checks)
        setup_result = {
            "status": "ready" if all_passed else "error",
            "checks": checks,
            "errors": errors if errors else None,
        }

        instance.status = InstanceStatus.READY if all_passed else InstanceStatus.ERROR
        instance.setup_completed_at = datetime.now(timezone.utc)
        instance.setup_result = json.dumps(setup_result)
        if not all_passed:
            instance.error_message = "; ".join(errors)

        # Clear progress on completion
        instance.auto_setup_progress = None
        await db.commit()

        if all_passed:
            logger.info("Manual setup complete for instance %d — ready", instance_id)
        else:
            logger.error("Manual setup failed for instance %d: %s", instance_id, errors)

        return setup_result

    async def sync_with_provider(self, db: AsyncSession) -> dict:
        """Sync local instances with Shadeform API state."""
        # 1. Fetch remote instances
        try:
            remote_instances = await shadeform_client.list_instances()
        except Exception as e:
            logger.error(f"Failed to list Shadeform instances: {e}")
            return {"status": "error", "message": str(e)}

        remote_map = {inst["id"]: inst for inst in remote_instances}

        # 2. Fetch local active/provisioning Shadeform instances that have a shade_id
        #    (TensorDock instances are synced separately below — do NOT include them here
        #    or they will be marked DELETED because their instance_id won't match Shadeform's remote_map)
        result = await db.execute(
            select(Instance).where(
                Instance.shade_id.isnot(None),
                Instance.shade_id != "",
                Instance.provider != "tensordock",
                Instance.status.in_([InstanceStatus.ACTIVE, InstanceStatus.PROVISIONING, InstanceStatus.SETTING_UP, InstanceStatus.READY])
            )
        )
        local_instances = result.scalars().all()
        local_shade_ids = {inst.shade_id for inst in local_instances if inst.shade_id}

        updated = 0
        deleted = 0
        imported = 0
        auto_setup_ids = []

        for instance in local_instances:
            if not instance.shade_id:
                continue

            # Enforce expiration before any reconciliation
            # Compare as naive UTC — SQLite stores naive datetimes
            now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
            if (
                instance.expires_at
                and instance.expires_at.replace(tzinfo=None) < now_utc
                and instance.status not in (InstanceStatus.EXPIRED, InstanceStatus.DELETED)
            ):
                instance.status = InstanceStatus.EXPIRED
                instance.error_message = f"Instance expired at {instance.expires_at.isoformat()}"
                if not instance.deleted_at:
                    instance.deleted_at = datetime.now(timezone.utc)

                # Note: TensorDock instances are excluded from this query (provider != "tensordock"),
                # so TensorDock expiration is handled in check_status() instead.

                logger.warning("Instance %s expired during sync — marked %s", instance.id, instance.status.value)
                updated += 1
                continue

            # Case A: Instance deleted remotely
            if instance.shade_id not in remote_map:
                logger.info(f"Instance {instance.id} ({instance.shade_id}) not found remotely. Marking DELETED.")
                instance.status = InstanceStatus.DELETED
                instance.deleted_at = datetime.now(timezone.utc)
                deleted += 1
                continue

            # Case B: Status mismatch
            remote = remote_map[instance.shade_id]
            remote_status = remote.get("status", "unknown").lower()

            _PROVISIONING_STATUSES = {"active", "pending", "creating", "provisioning", "pending_provider"}
            _ERROR_KEYWORDS = {"error", "failed", "failure", "ran into"}

            remote_details = remote.get("status_details", "")
            remote_details_lower = (remote_details or "").lower()
            provider_error = any(kw in remote_details_lower for kw in _ERROR_KEYWORDS)

            new_status = None
            if provider_error and instance.status not in (InstanceStatus.EXPIRED, InstanceStatus.DELETED):
                # Provider reported an error via status_details
                new_status = InstanceStatus.ERROR
                instance.error_message = (
                    f"Provisioning failed: {remote_status}"
                    + (f" — {remote_details}" if remote_details else "")
                )
                logger.warning("Instance %s provider error during sync: %s (%s)", instance.id, remote_status, remote_details)
            elif remote_status == "active" and instance.status == InstanceStatus.PROVISIONING:
                new_status = InstanceStatus.ACTIVE
                if instance.auto_setup:
                    auto_setup_ids.append(instance.id)
            elif (
                remote_status == "active"
                and instance.status == InstanceStatus.ACTIVE
                and instance.auto_setup
                and instance.setup_completed_at is None
            ):
                # Fallback: catch auto_setup that hasn't started yet
                auto_setup_ids.append(instance.id)
                logger.info("Auto-setup fallback triggered for instance %s (already ACTIVE)", instance.id)
            elif (
                remote_status not in _PROVISIONING_STATUSES
                and instance.status in (InstanceStatus.PROVISIONING, InstanceStatus.ACTIVE)
            ):
                new_status = InstanceStatus.ERROR
                instance.error_message = (
                    f"Provisioning failed: {remote_status}"
                    + (f" — {remote_details}" if remote_details else "")
                )
                logger.warning("Instance %s failed during sync: %s", instance.id, remote_status)

            new_ip = remote.get("ip") or remote.get("ssh_ip")
            if new_ip and new_ip != instance.ip:
                instance.ip = new_ip
                if not new_status:
                    updated += 1

            if new_status and new_status != instance.status:
                instance.status = new_status
                if new_status == InstanceStatus.ACTIVE and not instance.activated_at:
                    instance.activated_at = datetime.now(timezone.utc)
                if new_status == InstanceStatus.ERROR and not instance.deleted_at:
                    instance.deleted_at = datetime.now(timezone.utc)
                updated += 1

        # Case C: Remote instances not tracked locally — import them
        for remote_id, remote in remote_map.items():
            if remote_id in local_shade_ids:
                continue

            remote_status = remote.get("status", "unknown").lower()
            if remote_status in ("deleted", "terminated"):
                continue

            status_map = {
                "active": InstanceStatus.ACTIVE,
                "pending": InstanceStatus.PROVISIONING,
                "provisioning": InstanceStatus.PROVISIONING,
            }
            local_status = status_map.get(remote_status, InstanceStatus.ACTIVE)
            new_ip = remote.get("ip") or remote.get("ssh_ip")

            # Check if a DELETED record already exists with this shade_id
            existing = await db.execute(
                select(Instance).where(Instance.shade_id == remote_id)
            )
            existing_instance = existing.scalar_one_or_none()

            if existing_instance:
                # Reactivate the deleted record
                existing_instance.status = local_status
                existing_instance.deleted_at = None
                existing_instance.ip = new_ip or existing_instance.ip
                imported += 1
                logger.info(f"Reactivated deleted instance {existing_instance.id} (shade_id={remote_id})")
            else:
                new_instance = Instance(
                    shade_id=remote_id,
                    name=remote.get("name", "imported"),
                    ip=new_ip,
                    gpu_type=remote.get("shade_instance_type") or remote.get("gpu_type") or GPU_TYPE,
                    gpu_count=remote.get("configuration", {}).get("num_gpus", 1) if isinstance(remote.get("configuration"), dict) else 1,
                    status=local_status,
                    hourly_cost=float(remote.get("hourly_price", 0)) / 100.0 if float(remote.get("hourly_price", 0)) > 10 else float(remote.get("hourly_price", 0)),
                    provider=remote.get("cloud", "shadeform"),
                )
                db.add(new_instance)
                imported += 1
                logger.info(f"Imported remote instance {remote_id} ({remote.get('name')}) as {local_status.value}")

        # ── TensorDock sync ──────────────────────────────────────────
        tensordock_updated = 0
        try:
            result_td = await db.execute(
                select(Instance).where(
                    Instance.provider == "tensordock",
                    Instance.shade_id.isnot(None),
                    Instance.shade_id != "",
                    Instance.status.in_([InstanceStatus.ACTIVE, InstanceStatus.PROVISIONING, InstanceStatus.SETTING_UP, InstanceStatus.READY]),
                )
            )
            td_instances = result_td.scalars().all()

            for td_inst in td_instances:
                try:
                    td_data = await tensordock_client.get_instance(td_inst.shade_id)
                    td_status = td_data.get("status", "unknown").lower()
                    ssh_info = tensordock_client.extract_ssh_info(td_data)

                    if ssh_info.get("ip") and not td_inst.ip:
                        td_inst.ip = ssh_info["ip"]
                        td_inst.ssh_port = ssh_info.get("port", 22)
                        tensordock_updated += 1

                    # Guard: skip instances managed by the retry loop in main.py
                    # to avoid racing with SSH probe + location rotation
                    from app.main import _active_td_provisions
                    _has_active_provision = (
                        td_inst.id in _active_td_provisions
                        and not _active_td_provisions[td_inst.id].done()
                    )

                    if td_status == "running" and td_inst.status == InstanceStatus.PROVISIONING:
                        if _has_active_provision:
                            logger.debug(
                                "Skipping TensorDock sync for instance %d — provision retry loop active",
                                td_inst.id,
                            )
                        else:
                            td_inst.status = InstanceStatus.ACTIVE
                            if not td_inst.activated_at:
                                td_inst.activated_at = datetime.now(timezone.utc)
                            tensordock_updated += 1
                            if td_inst.auto_setup and td_inst.setup_completed_at is None:
                                auto_setup_ids.append(td_inst.id)

                    elif (
                        td_status == "running"
                        and td_inst.status == InstanceStatus.ACTIVE
                        and td_inst.auto_setup
                        and td_inst.setup_completed_at is None
                        and not _has_active_provision
                    ):
                        # Fallback: catch auto_setup that hasn't started yet
                        auto_setup_ids.append(td_inst.id)
                        logger.info("Auto-setup fallback triggered for TensorDock instance %s (already ACTIVE)", td_inst.id)

                    elif td_status in ("stopped", "terminated", "deleted"):
                        if td_inst.status not in (InstanceStatus.DELETED, InstanceStatus.EXPIRED):
                            # Don't mark DELETED if provision retry loop is active —
                            # the old TD instance may be terminated while a new one is being created
                            if not _has_active_provision:
                                td_inst.status = InstanceStatus.DELETED
                                td_inst.deleted_at = datetime.now(timezone.utc)
                                tensordock_updated += 1

                except httpx.HTTPStatusError as e:
                    if e.response.status_code == 404:
                        td_inst.status = InstanceStatus.DELETED
                        td_inst.deleted_at = datetime.now(timezone.utc)
                        tensordock_updated += 1
                    else:
                        logger.warning("TensorDock sync failed for %s: %s", td_inst.shade_id, e)
                except Exception as e:
                    logger.warning("TensorDock sync failed for %s: %s", td_inst.shade_id, e)
        except Exception as e:
            logger.error("Failed to sync TensorDock instances: %s", e)

        updated += tensordock_updated

        # ── TensorDock: import orphan instances (not tracked locally) ──
        td_imported = 0
        try:
            td_remote_instances = await tensordock_client.list_instances()
            # Collect shade_ids already tracked in DB (any status)
            all_td_result = await db.execute(
                select(Instance.shade_id).where(
                    Instance.provider == "tensordock",
                    Instance.shade_id.isnot(None),
                    Instance.shade_id != "",
                )
            )
            local_td_shade_ids = {row[0] for row in all_td_result.fetchall()}

            for remote in td_remote_instances:
                remote_id = remote.get("id", "")
                remote_status = remote.get("status", "unknown").lower()

                if not remote_id or remote_id in local_td_shade_ids:
                    continue
                if remote_status in ("stopped", "terminated", "deleted"):
                    continue

                # Fetch full details for IP/cost
                try:
                    td_details = await tensordock_client.get_instance(remote_id)
                except Exception:
                    td_details = remote

                ssh_info = tensordock_client.extract_ssh_info(td_details)
                hourly_cost = td_details.get("rateHourly", 0)
                try:
                    hourly_cost = float(hourly_cost)
                except (TypeError, ValueError):
                    hourly_cost = 0.0

                # Extract real GPU type from resources
                gpu_type_real = "unknown"
                gpus = td_details.get("resources", {}).get("gpus", {})
                if gpus:
                    first_gpu = next(iter(gpus.values()), {})
                    gpu_type_real = first_gpu.get("v0Name", next(iter(gpus.keys()), "unknown"))

                local_status = InstanceStatus.ACTIVE if remote_status == "running" else InstanceStatus.PROVISIONING

                new_td = Instance(
                    shade_id=remote_id,
                    name=remote.get("name", "imported-td"),
                    ip=ssh_info.get("ip"),
                    ssh_port=ssh_info.get("port", 22),
                    gpu_type=gpu_type_real,
                    gpu_count=1,
                    status=local_status,
                    hourly_cost=hourly_cost,
                    provider="tensordock",
                    activated_at=datetime.now(timezone.utc) if local_status == InstanceStatus.ACTIVE else None,
                )
                db.add(new_td)
                td_imported += 1
                logger.warning(
                    "Imported orphan TensorDock instance %s (%s) as %s — was not tracked in DB",
                    remote_id, remote.get("name"), local_status.value,
                )
        except Exception as e:
            logger.error("Failed to import orphan TensorDock instances: %s", e)

        imported += td_imported

        await db.commit()
        return {"status": "synced", "updated": updated, "deleted": deleted, "imported": imported, "remote_count": len(remote_instances), "auto_setup_triggered": auto_setup_ids}

    async def prune_test_data(self, db: AsyncSession) -> dict:
        """Delete all instances with provider='manual' or name='test-node'."""
        stmt = select(Instance).where(
            (Instance.provider == "manual") | (Instance.name == "test-node")
        ).where(Instance.status != InstanceStatus.DELETED)

        result = await db.execute(stmt)
        instances = result.scalars().all()

        count = 0
        for instance in instances:
            instance.status = InstanceStatus.DELETED
            instance.deleted_at = datetime.now(timezone.utc)
            count += 1

        await db.commit()
        return {"status": "pruned", "deleted": count}



instance_service = InstanceService()
