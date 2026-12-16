"""FastAPI application entry point for the DocTrace backend.

Serves the REST + SSE API under `/api`, and — when `cfg.serve_frontend_dist`
is enabled and a built frontend exists — the React single-page app's static
assets, so the whole product runs from one process on one port in production.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.requests import Request

from app.api.dependencies import get_current_user
from app.api.errors import register_exception_handlers
from app.api.routes import auth, chat, conversations, documents, health
from app.api.services import build_backend_services
from app.config import settings
from app.core.logging_config import setup_logging

FRONTEND_DIST_DIR: Path = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"


def resolve_spa_file(dist_dir: Path, requested_path: str) -> Path:
    """Map a URL path to a file inside `dist_dir`, falling back to `index.html`.

    The path is attacker-controlled (`..%2f` sequences and absolute paths both arrive
    here decoded), so anything resolving outside `dist_dir` must never be served.
    """
    root = dist_dir.resolve()
    try:
        candidate = (root / requested_path).resolve()
        if candidate.is_relative_to(root) and candidate.is_file():
            return candidate
    except (OSError, ValueError):  # e.g. embedded NUL byte
        pass
    return root / "index.html"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    setup_logging()
    app.state.services = build_backend_services()
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        description=settings.app_tagline,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)

    app.include_router(health.router, prefix="/api")
    app.include_router(auth.router, prefix="/api")
    app.include_router(
        documents.router, prefix="/api", dependencies=[Depends(get_current_user)]
    )
    app.include_router(
        conversations.router, prefix="/api", dependencies=[Depends(get_current_user)]
    )
    app.include_router(chat.router, prefix="/api", dependencies=[Depends(get_current_user)])

    if settings.serve_frontend_dist and FRONTEND_DIST_DIR.is_dir():
        app.mount(
            "/assets",
            StaticFiles(directory=FRONTEND_DIST_DIR / "assets"),
            name="frontend-assets",
        )

        @app.get("/{full_path:path}")
        async def serve_spa(full_path: str, request: Request) -> FileResponse:
            return FileResponse(resolve_spa_file(FRONTEND_DIST_DIR, full_path))

    return app


app = create_app()
