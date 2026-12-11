"""FastAPI dependencies: shared service access and per-session identification."""

from __future__ import annotations

from uuid import uuid4

from fastapi import Request, Response

from app.api.services import BackendServices

SESSION_COOKIE_NAME = "doctrace_session"
SESSION_COOKIE_MAX_AGE = 60 * 60 * 24  # 24 hours
SESSION_ID_HEADER = "X-Session-ID"


def get_services(request: Request) -> BackendServices:
    """Return the `BackendServices` singleton built during the FastAPI lifespan."""
    return request.app.state.services  # type: ignore[no-any-return]


def resolve_session_id(request: Request) -> tuple[str, bool]:
    """Read or mint the caller's session id for rate-limit keying.

    Reads the `doctrace_session` cookie, falls back to an `X-Session-ID` header
    (for non-browser clients such as the test suite), and otherwise mints a new
    id. Pure/read-only (no response mutation), so it's safe to call from
    handlers that build their own `Response` object (e.g. `StreamingResponse`)
    rather than relying on FastAPI's injected sub-response. Returns
    `(session_id, was_minted)`. Unrelated to `conversation_id`, which is
    client-supplied and owns chat-history identity.
    """
    existing = request.cookies.get(SESSION_COOKIE_NAME) or request.headers.get(SESSION_ID_HEADER)
    if existing:
        return existing, False
    return uuid4().hex, True


def set_session_cookie(response: Response, request: Request, session_id: str) -> None:
    """Attach the session cookie to `response` (call only when the id was minted)."""
    is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(
        SESSION_COOKIE_NAME,
        session_id,
        max_age=SESSION_COOKIE_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=is_https,
        path="/",
    )


def get_session_id(request: Request, response: Response) -> str:
    """Resolve the caller's session id, setting a cookie on `response` when minted.

    Safe for ordinary JSON-returning routes, where FastAPI merges this injected
    sub-response's headers into the response it serializes. Routes that return
    a `Response` object directly (SSE, file downloads, ...) must instead call
    `resolve_session_id`/`set_session_cookie` on their own response — see
    `app/api/routes/chat.py`.
    """
    session_id, minted = resolve_session_id(request)
    if minted:
        set_session_cookie(response, request, session_id)
    return session_id
