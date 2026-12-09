"""MedSupply application entry point: middleware, routers and the built React app.

Endpoints live in `app.api.routes_data` (read-only), `app.api.routes_exports` (CSV) and
`app.api.routes_actions` (state-changing). Data endpoints accept an optional `facility` context: with it, the
API answers as the facility in-charge needs it (only that facility, recommendations phrased as their next
step); without it, for the district supply officer.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from .api import routes_actions, routes_data, routes_exports
from .config import settings
from .security import BodySizeLimitMiddleware, SecurityHeadersMiddleware, docs_csp, safe_static_file
from .state import get_state

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("medsupply")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Warm up in the background so the server answers health checks at once.

    The first visitor does not pay for building the dataset and the first pipeline run; get_state() is locked, so it
    is built exactly once even if a request arrives mid-build.
    """
    threading.Thread(target=get_state, daemon=True).start()
    yield


app = FastAPI(
    title="MedSupply API",
    version="1.3",
    description=routes_data.DISCLAIMER,
    lifespan=lifespan,
    docs_url=None,  # served below with its own, narrower Content-Security-Policy
    redoc_url=None,
)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_body_bytes)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"],
)
app.include_router(routes_data.router)
app.include_router(routes_exports.router)
app.include_router(routes_actions.router)


@app.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception) -> JSONResponse:
    """Never leak stack traces or internals to clients; log them server-side instead."""
    log.exception("Unhandled error: %s", exc)
    return JSONResponse(status_code=500, content={"detail": "Internal error. The incident was logged."})


@app.get("/docs", include_in_schema=False)
def api_docs() -> HTMLResponse:
    """Interactive API documentation (Swagger UI).

    Swagger UI loads from its CDN and starts with one inline script, which the app-wide policy would block. This page
    alone allows exactly that CDN and that script's SHA-256 hash; every other page keeps the strict policy.
    """
    page = get_swagger_ui_html(
        openapi_url=app.openapi_url or "/openapi.json",
        title=f"{app.title} - Swagger UI",
        swagger_ui_parameters={"validatorUrl": None},
    )
    page.headers["Content-Security-Policy"] = docs_csp(bytes(page.body).decode())
    return page


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str) -> FileResponse:
    """Serve the built React app from the same origin (no CORS needed in production)."""
    root = settings.static_dir
    if path.startswith("api/"):
        raise HTTPException(404, "Not found")
    if not root.is_dir():
        raise HTTPException(404, "Frontend not built; run the Vite dev server instead")
    asset = safe_static_file(root, path) if path else None
    return FileResponse(asset or root / "index.html")
