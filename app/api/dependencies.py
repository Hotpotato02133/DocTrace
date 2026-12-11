"""FastAPI dependencies: shared service access and authenticated-user resolution."""

from __future__ import annotations

from fastapi import Depends, Request

from app.api.services import BackendServices
from app.core.auth_store import UserRecord

AUTH_COOKIE_NAME = "doctrace_auth"
AUTH_COOKIE_MAX_AGE = 60 * 60 * 24 * 30  # 30 days


def get_services(request: Request) -> BackendServices:
    """Return the `BackendServices` singleton built during the FastAPI lifespan."""
    return request.app.state.services  # type: ignore[no-any-return]


def resolve_current_user(request: Request, services: BackendServices) -> UserRecord:
    """Resolve the caller's authenticated user from the `doctrace_auth` cookie.

    Raises `AuthenticationError` if the cookie is missing, invalid, or expired.
    Pure/read-only (no response mutation), so it's safe to call from handlers
    that build their own `Response` object (e.g. `StreamingResponse`) rather
    than relying on FastAPI's injected sub-response — see
    `app/api/routes/chat.py`. Only `/api/auth/login` and `/api/auth/signup`
    ever need to set this cookie, and both return ordinary JSON responses, so
    the `Depends(Response)` cookie-merging limitation never applies here.
    """
    raw_token = request.cookies.get(AUTH_COOKIE_NAME)
    return services.auth_store.require_user_by_session(raw_token)


def get_current_user(
    request: Request, services: BackendServices = Depends(get_services)
) -> UserRecord:
    """FastAPI dependency: resolve the authenticated user for ordinary JSON routes."""
    return resolve_current_user(request, services)
