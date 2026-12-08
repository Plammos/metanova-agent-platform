"""API Key authentication dependency for protected endpoints."""

import logging

from fastapi import Depends, HTTPException, status
from fastapi.security import APIKeyHeader

from app.config import settings

logger = logging.getLogger(__name__)

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


async def require_api_key(api_key: str | None = Depends(api_key_header)) -> str:
    """Validate API key for protected endpoints.

    In debug mode (settings.debug=True), skip validation.
    In production, require a valid governance_api_key.
    """
    if settings.debug:
        logger.warning("DEBUG mode: bypassing API key authentication")
        return api_key or "dev-mode"

    if not settings.governance_api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Server misconfigured: governance_api_key not set",
        )

    if not api_key or api_key != settings.governance_api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key",
            headers={"WWW-Authenticate": "APIKey"},
        )
    return api_key
