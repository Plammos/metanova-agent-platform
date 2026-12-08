"""Application configuration via Pydantic Settings."""

import logging
from pathlib import Path

from pydantic_settings import BaseSettings

_config_logger = logging.getLogger(__name__)

# Project root = MetaNova/ (3 levels up from this file: config.py → app/ → backend/ → MetaNova/)
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    app_name: str = "MetaNova System"
    debug: bool = False

    # Database lives at backend/data/metanova.db — matches .env convention
    database_url: str = f"sqlite+aiosqlite:///{Path(__file__).resolve().parent.parent / 'data' / 'metanova.db'}"

    # Blueprint API (public, no auth)
    blueprint_api_url: str = "https://blueprint-api.metanova-labs.ai"

    # Shadeform
    shadeform_api_url: str = "https://api.shadeform.ai/v1"
    shadeform_api_key: str = ""

    # TensorDock
    tensordock_api_url: str = "https://dashboard.tensordock.com"
    tensordock_api_token: str = ""

    # SSH (Shadeform immutable config)
    ssh_key_path: str = str(_PROJECT_ROOT / "data" / "keys" / "shadeform.pem")
    ssh_user: str = "shadeform"
    ssh_port: int = 22

    # Governance Auth
    governance_api_key: str = ""

    # GitHub (for miner repo access)
    github_token: str = ""

    # Shadeform SSH Key ID (immutable validator config)
    shadeform_ssh_key_id: str = ""

    # Grafana Loki
    grafana_loki_uid: str = "P8E80F9AEF21F6940"  # public datasource UID of the validator Grafana
    grafana_org_id: str = "1"

    # Paths — all rooted at data/ so watchfiles never touches them
    data_dir: Path = _PROJECT_ROOT / "data"
    epochs_dir: Path = _PROJECT_ROOT / "data" / "epochs"
    runs_dir: Path = _PROJECT_ROOT / "data" / "runs"

    # Instance sync interval (minutes). 0 = disabled.
    instance_sync_interval_minutes: int = 5

    # CORS
    allowed_origins: list[str] = [
        "http://localhost:5173",
        "http://localhost:3000",
    ]

    model_config = {
        "env_file": str(Path(__file__).resolve().parent.parent / ".env"),
        "env_file_encoding": "utf-8",
        "extra": "ignore",
    }


settings = Settings()

# Startup validation
if not settings.governance_api_key and not settings.debug:
    _config_logger.critical(
        "GOVERNANCE_API_KEY is not set and DEBUG is False. "
        "Protected endpoints will return 503. Set GOVERNANCE_API_KEY or enable DEBUG mode."
    )
