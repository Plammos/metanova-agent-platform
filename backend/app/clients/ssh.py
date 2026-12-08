"""Async SSH client wrapper around paramiko."""

import asyncio
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import paramiko
from paramiko.ssh_exception import PasswordRequiredException

from app.config import settings

logger = logging.getLogger(__name__)

# Dedicated executor for SSH I/O — prevents benchmark monitor loop
# from starving uvicorn's default executor and freezing the event loop.
# 16 threads = 4 concurrent runs × 4 threads each (connect + inspect + logs + upload)
# Previously 4 threads caused starvation when a polling run blocked a new run from starting.
_ssh_executor = ThreadPoolExecutor(max_workers=16, thread_name_prefix="ssh")

# Connection cache: reuse SSH connections per host to avoid reconnect overhead.
# Each host also gets its own exec lock because paramiko SSHClient is NOT
# thread-safe — concurrent exec_command calls on the same client corrupt data.
_connections: dict[str, paramiko.SSHClient] = {}
_conn_lock = threading.Lock()
_exec_locks: dict[str, threading.Lock] = {}


def close_connection(host: str) -> None:
    """Close and remove a cached SSH connection for a specific host."""
    with _conn_lock:
        client = _connections.pop(host, None)
        _exec_locks.pop(host, None)
        if client:
            try:
                client.close()
            except Exception:
                pass
            logger.info("Closed cached SSH connection to %s", host)


def close_all_connections() -> None:
    """Close all cached SSH connections."""
    with _conn_lock:
        for host, client in _connections.items():
            try:
                client.close()
            except Exception:
                pass
        _connections.clear()
        _exec_locks.clear()
        logger.info("Closed all cached SSH connections")


class SSHClient:
    def __init__(self, host: str, user: str | None = None, key_path: str | None = None, port: int | None = None):
        self.host = host
        self.user = user or settings.ssh_user
        self.key_path = key_path or settings.ssh_key_path
        self.port = port or settings.ssh_port

    def _load_private_key(self):
        """Load PEM/OpenSSH key explicitly to avoid format auto-detection failures."""
        if not self.key_path:
            return None

        path = Path(self.key_path)
        if not path.exists():
            raise FileNotFoundError(f"SSH key not found: {path}")

        key_loaders = [paramiko.RSAKey, paramiko.Ed25519Key, paramiko.ECDSAKey]
        errors = []

        for key_cls in key_loaders:
            try:
                return key_cls.from_private_key_file(str(path))
            except PasswordRequiredException as exc:
                raise ValueError("Encrypted SSH keys are not supported in this setup") from exc
            except Exception as exc:  # pragma: no cover - only one loader should match
                errors.append(f"{key_cls.__name__}: {exc}")

        detail = "; ".join(errors[-2:]) if errors else "unknown parse error"
        raise ValueError(
            f"Unable to parse SSH private key '{path}'. "
            f"Expected OpenSSH or RSA PEM private key. Details: {detail}"
        )

    def close_cached(self):
        """Close and remove cached connection for this host.

        Call after usermod or other changes that require a fresh login session.
        """
        with _conn_lock:
            cached = _connections.pop(self.host, None)
            if cached:
                try:
                    cached.close()
                except Exception:
                    pass

    def _get_client(self) -> paramiko.SSHClient:
        """Get or reuse a cached SSH connection for this host."""
        with _conn_lock:
            cached = _connections.get(self.host)
            if cached:
                transport = cached.get_transport()
                if transport and transport.is_active():
                    return cached
                # Stale connection — remove it
                try:
                    cached.close()
                except Exception:
                    pass
                del _connections[self.host]

        client = paramiko.SSHClient()
        # AutoAddPolicy is adequate for ephemeral cloud VMs (Shadeform) where each
        # instance has a new host key. For static environments, use RejectPolicy with known_hosts.
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        pkey = self._load_private_key()
        client.connect(
            hostname=self.host,
            username=self.user,
            port=self.port,
            timeout=30,
            pkey=pkey,
            allow_agent=False,
            look_for_keys=False,
            # OpenSSH 9.x disables ssh-rsa (SHA1); force rsa-sha2-256/512 for RSA keys
            disabled_algorithms={"pubkeys": ["ssh-rsa"]},
        )
        # Send SSH keepalive every 60s to prevent cloud firewalls (especially
        # ExcessSupply/Shadeform) from dropping idle TCP connections.  Without
        # this, connections idle for >30 min get RST'd and the next run fails
        # with WinError 10054 (see run #71).
        client.get_transport().set_keepalive(60)

        with _conn_lock:
            _connections[self.host] = client

        return client

    async def run_command(self, cmd: str, retries: int = 2, timeout: int = 300) -> tuple[str, str, int]:
        loop = asyncio.get_running_loop()

        def _exec():
            last_err = None
            for attempt in range(1 + retries):
                try:
                    client = self._get_client()
                    # Serialize exec_command per host — paramiko SSHClient is NOT
                    # thread-safe; concurrent calls corrupt channel data, causing
                    # empty reads or garbled output (observed on RunPod with
                    # multiple monitoring loops sharing one connection).
                    with _conn_lock:
                        if self.host not in _exec_locks:
                            _exec_locks[self.host] = threading.Lock()
                        host_lock = _exec_locks[self.host]
                    with host_lock:
                        _, stdout, stderr = client.exec_command(cmd, timeout=timeout)
                        # recv_exit_status blocks forever if the channel hangs — add explicit timeout
                        stdout.channel.settimeout(timeout)
                        exit_code = stdout.channel.recv_exit_status()
                        out = stdout.read().decode(errors="replace")
                        err = stderr.read().decode(errors="replace")
                    return out, err, exit_code
                except (ConnectionResetError, ConnectionAbortedError, OSError,
                        paramiko.SSHException) as e:
                    last_err = e
                    logger.warning(
                        "SSH command failed (attempt %d/%d) on %s: %s",
                        attempt + 1, 1 + retries, self.host, e,
                    )
                    # Evict stale cached connection so _get_client() reconnects
                    close_connection(self.host)
                    if attempt < retries:
                        time.sleep(2)
            raise last_err  # type: ignore[misc]

        return await loop.run_in_executor(_ssh_executor, _exec)

    async def upload_file(self, local_path: str, remote_path: str) -> None:
        loop = asyncio.get_running_loop()

        def _upload():
            client = self._get_client()
            sftp = client.open_sftp()
            sftp.put(local_path, remote_path)
            sftp.close()

        await loop.run_in_executor(_ssh_executor, _upload)

    async def upload_directory(self, local_dir: str, remote_dir: str) -> None:
        loop = asyncio.get_running_loop()

        def _mkdir_p(sftp, path: str):
            normalized = path.replace("\\", "/")
            parts = [p for p in normalized.split("/") if p]
            if normalized.startswith("/"):
                current = "/"
            else:
                current = ""

            for part in parts:
                if current in ("", "/"):
                    current = f"{current}{part}" if current == "/" else part
                else:
                    current = f"{current}/{part}"
                try:
                    sftp.stat(current)
                except OSError:
                    sftp.mkdir(current)

        def _upload_dir():
            src = Path(local_dir)
            if not src.exists() or not src.is_dir():
                raise FileNotFoundError(f"Local directory not found: {src}")

            client = self._get_client()
            sftp = client.open_sftp()
            _mkdir_p(sftp, remote_dir)

            for item in src.rglob("*"):
                rel = item.relative_to(src).as_posix()
                remote_path = f"{remote_dir.rstrip('/')}/{rel}"
                if item.is_dir():
                    _mkdir_p(sftp, remote_path)
                elif item.is_file():
                    parent = remote_path.rsplit("/", 1)[0]
                    _mkdir_p(sftp, parent)
                    sftp.put(str(item), remote_path)
            sftp.close()

        await loop.run_in_executor(_ssh_executor, _upload_dir)

    async def check_gpu(self) -> dict:
        stdout, _, rc = await self.run_command("nvidia-smi --query-gpu=name,memory.total,utilization.gpu --format=csv,noheader")
        if rc != 0 or not stdout.strip():
            stdout, _, _ = await self.run_command("sudo nvidia-smi --query-gpu=name,memory.total,utilization.gpu --format=csv,noheader")
        lines = stdout.strip().split("\n")
        gpus = []
        for line in lines:
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 3:
                gpus.append({"name": parts[0], "memory": parts[1], "utilization": parts[2]})
        return {"gpus": gpus, "count": len(gpus)}

    async def gpu_memory_snapshot(self) -> dict:
        """Detailed GPU memory info with per-process breakdown."""
        mem_stdout, _, mem_exit = await self.run_command(
            "nvidia-smi --query-gpu=memory.total,memory.used,memory.free --format=csv,noheader,nounits"
        )
        total_mb, used_mb, free_mb = 0, 0, 0
        if mem_exit == 0 and mem_stdout.strip():
            parts = [p.strip() for p in mem_stdout.strip().split(",")]
            if len(parts) >= 3:
                total_mb, used_mb, free_mb = int(parts[0]), int(parts[1]), int(parts[2])

        proc_stdout, _, proc_exit = await self.run_command(
            "nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv,noheader,nounits"
        )
        processes = []
        if proc_exit == 0 and proc_stdout.strip():
            for line in proc_stdout.strip().split("\n"):
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 3:
                    processes.append({
                        "pid": int(parts[0]),
                        "name": parts[1],
                        "used_mb": int(parts[2]),
                    })

        return {
            "total_mb": total_mb,
            "used_mb": used_mb,
            "free_mb": free_mb,
            "processes": processes,
        }

    async def gpu_cleanup(self, skip_docker: bool = False, docker_sudo: bool = False) -> dict:
        """Kill stale Docker containers and GPU processes to free VRAM.

        Args:
            skip_docker: Skip Docker commands (use for RunPod where there is no
                         Docker daemon — docker commands hang waiting for the
                         daemon socket, adding minutes of unnecessary delay).
            docker_sudo: Prefix docker commands with sudo (TensorDock).
        """
        pruned = False
        killed_containers = 0
        dk = "sudo docker" if docker_sudo else "docker"

        if not skip_docker:
            # 1. Remove stopped containers
            prune_out, _, _ = await self.run_command(f"{dk} container prune -f 2>/dev/null || true")
            pruned = "deleted" in prune_out.lower() or "reclaimed" in prune_out.lower()

            # 2. Kill any leftover benchmark containers
            kill_out, _, _ = await self.run_command(
                f"{dk} ps -q --filter label=app=nova_benchmark | xargs -r {dk} rm -f 2>/dev/null || true"
            )
            killed_containers = len(kill_out.strip().split("\n")) if kill_out.strip() else 0

        # 3. Kill GPU compute processes (non-essential)
        pids_out, _, pids_exit = await self.run_command(
            "nvidia-smi --query-compute-apps=pid --format=csv,noheader"
        )
        killed_pids = []
        if pids_exit == 0 and pids_out.strip():
            for pid_line in pids_out.strip().split("\n"):
                pid = pid_line.strip()
                if pid.isdigit():
                    _, _, kill_exit = await self.run_command(f"kill -9 {pid} 2>/dev/null || true")
                    if kill_exit == 0:
                        killed_pids.append(int(pid))

        # 4. Verify post-cleanup state
        snapshot = await self.gpu_memory_snapshot()

        return {
            "pruned_containers": pruned,
            "killed_containers": killed_containers,
            "killed_pids": killed_pids,
            "free_mb_after": snapshot["free_mb"],
            "processes_remaining": snapshot["processes"],
        }
