"""Runtime configuration, read once from environment variables (12-factor style). No secrets live in code."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _csv(name: str, default: str) -> list[str]:
    """A comma-separated environment variable as a list of non-empty values."""
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


@dataclass(frozen=True)
class Settings:
    """Deployment settings. Every field can be overridden with the environment variable named beside it."""

    # Browsers may call the API only from these origins. In production the React app is served
    # from the same origin, so no cross-origin access is needed at all.
    allowed_origins: list[str] = field(
        default_factory=lambda: _csv("ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    )
    # When set, state-changing endpoints require "Authorization: Bearer <API_TOKEN>".
    api_token: str = os.environ.get("API_TOKEN", "")
    # The demo reset endpoint can be switched off on a public deployment.
    enable_reset: bool = os.environ.get("ENABLE_RESET", "true").lower() == "true"
    # Simple per-client limit for the expensive POST endpoints (simulate, decide, reset).
    rate_limit_per_minute: int = int(os.environ.get("RATE_LIMIT_PER_MINUTE", "30"))
    # Number of reverse proxies in front of the app whose X-Forwarded-For entries are trusted (0 = none).
    # Client-supplied forwarding headers are never trusted beyond this; see security.client_address.
    trusted_proxy_hops: int = int(os.environ.get("TRUSTED_PROXY_HOPS", "0"))
    # Requests with a larger body are rejected before parsing (HTTP 413).
    max_body_bytes: int = int(os.environ.get("MAX_BODY_BYTES", "16384"))
    static_dir: Path = Path(os.environ.get("STATIC_DIR", Path(__file__).resolve().parents[2] / "frontend" / "dist"))


settings = Settings()
