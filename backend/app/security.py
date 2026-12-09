"""HTTP hardening: security headers, a small in-memory rate limiter and safe static-file resolution."""

from __future__ import annotations

import base64
import hashlib
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response
from starlette.types import ASGIApp

WINDOW_SECONDS = 60.0
MAX_TRACKED_CLIENTS = 10_000  # bounds the limiter's memory if many distinct addresses call in

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; font-src 'self' data:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
    ),
}


SWAGGER_CDN = "https://cdn.jsdelivr.net"
_INLINE_SCRIPT = re.compile(r"<script>(.*?)</script>", re.DOTALL)


def docs_csp(html: str) -> str:
    """Content-Security-Policy for the API docs page only.

    Allows Swagger UI's CDN and, instead of 'unsafe-inline', the SHA-256 hash of each inline script in `html`.
    """
    hashes = " ".join(
        f"'sha256-{base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()}'"
        for script in _INLINE_SCRIPT.findall(html)
    )
    return (
        f"default-src 'self'; script-src 'self' {SWAGGER_CDN} {hashes}; style-src 'self' {SWAGGER_CDN}; "
        "img-src 'self' data: https://fastapi.tiangolo.com; connect-src 'self'; object-src 'none'; base-uri 'self'; "
        "frame-ancestors 'none'"
    )


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Adds defensive headers to every response."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        """Call the app, then add any security header the route did not set itself."""
        response = await call_next(request)
        for header, value in SECURITY_HEADERS.items():
            response.headers.setdefault(header, value)
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response


class BodySizeLimitMiddleware(BaseHTTPMiddleware):
    """Rejects request bodies larger than `max_bytes` before they are read (HTTP 413)."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        super().__init__(app)
        self.max_bytes = max_bytes

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        """Refuse oversized or malformed Content-Length values; pass everything else through."""
        length = request.headers.get("content-length")
        if length is not None and (not length.isdigit() or int(length) > self.max_bytes):
            return JSONResponse(status_code=413, content={"detail": "Request body too large"})
        return await call_next(request)


def client_address(request: Request, trusted_proxies: int = 0) -> str:
    """The caller's IP address, which cannot be forged with an X-Forwarded-For header.

    Each reverse proxy in front of the app appends the address it received the request from. So behind
    `trusted_proxies` proxies, the entry that many places from the right was written by our own outermost proxy;
    anything further left was sent by the client and is ignored. With no trusted proxies (the default), the
    TCP peer address is used and forwarding headers are ignored entirely.
    """
    peer = request.client.host if request.client else "unknown"
    if trusted_proxies <= 0:
        return peer
    hops = [hop.strip() for hop in request.headers.get("x-forwarded-for", "").split(",") if hop.strip()]
    return hops[-trusted_proxies] if len(hops) >= trusted_proxies else peer


class RateLimiter:
    """Sliding-window limit per client IP. Protects the CPU-heavy endpoints on a small instance."""

    def __init__(self, per_minute: int, trusted_proxies: int = 0, clock: Callable[[], float] = time.monotonic) -> None:
        self.per_minute = per_minute
        self.trusted_proxies = trusted_proxies
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def __call__(self, request: Request) -> None:
        """FastAPI dependency: record this request, or raise HTTP 429 if the client is over its limit."""
        if self.per_minute <= 0:
            return
        key = client_address(request, self.trusted_proxies)
        now = self._clock()
        with self._lock:
            if key not in self._hits and len(self._hits) >= MAX_TRACKED_CLIENTS:
                self._forget_idle(now)
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] > WINDOW_SECONDS:
                hits.popleft()
            if len(hits) >= self.per_minute:
                raise HTTPException(429, "Too many requests; please wait a minute and try again.")
            hits.append(now)

    def _forget_idle(self, now: float) -> None:
        """Drop clients with no request inside the window (caller holds the lock)."""
        self._hits = {client: hits for client, hits in self._hits.items() if hits and now - hits[-1] <= WINDOW_SECONDS}


def safe_static_file(root: Path, requested: str) -> Path | None:
    """Resolve a requested path inside root, preventing path traversal.

    Returns:
        The file's resolved path, or None for anything that escapes root (e.g. ``../../etc/passwd``),
        is not a regular file, or cannot be resolved.
    """
    root = root.resolve()
    try:
        candidate = (root / requested).resolve()
    except (OSError, ValueError):
        return None
    if candidate != root and root not in candidate.parents:
        return None
    return candidate if candidate.is_file() else None
