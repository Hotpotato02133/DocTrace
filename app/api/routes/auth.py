"""Signup, login, logout, and current-user endpoints."""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.api.dependencies import AUTH_COOKIE_MAX_AGE, AUTH_COOKIE_NAME, get_current_user, get_services
from app.api.schemas import DeleteResponse, LoginRequest, SignupRequest, UserPublic
from app.api.services import BackendServices
from app.core.auth_store import UserRecord
from app.core.exceptions import AuthenticationError
from app.core.security import compute_sha256

router = APIRouter(prefix="/auth", tags=["auth"])


def _is_https(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"


def _limit_by_address(request: Request, services: BackendServices) -> None:
    address = request.client.host if request.client else "unknown"
    services.rate_limiter.check_and_record(address, "auth_address")


def _limit_by_email(email: str, services: BackendServices) -> None:
    # Hashed because the limiter logs its key, and emails don't belong in logs.
    key = compute_sha256(email.strip().lower().encode("utf-8"))
    services.rate_limiter.check_and_record(key, "login")


def _set_auth_cookie(response: Response, request: Request, raw_token: str) -> None:
    response.set_cookie(
        AUTH_COOKIE_NAME,
        raw_token,
        max_age=AUTH_COOKIE_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=_is_https(request),
        path="/",
    )


def _user_public(user: UserRecord) -> UserPublic:
    return UserPublic(
        id=user.id, email=user.email, display_name=user.display_name, created_at=user.created_at
    )


@router.post("/signup", response_model=UserPublic)
def signup(
    payload: SignupRequest,
    request: Request,
    response: Response,
    services: BackendServices = Depends(get_services),
) -> UserPublic:
    _limit_by_address(request, services)
    user = services.auth_store.create_user(payload.email, payload.password, payload.display_name)
    raw_token = services.auth_store.create_session(user.id, ttl_seconds=AUTH_COOKIE_MAX_AGE)
    _set_auth_cookie(response, request, raw_token)
    return _user_public(user)


@router.post("/guest", response_model=UserPublic)
def guest(
    request: Request,
    response: Response,
    services: BackendServices = Depends(get_services),
) -> UserPublic:
    """Create a throwaway account so demo visitors can skip signup (demo mode only)."""
    if not services.cfg.demo_mode:
        raise HTTPException(status_code=404, detail="Not found.")
    _limit_by_address(request, services)
    # `.invalid` can never be a real address, and nobody learns the password.
    user = services.auth_store.create_user(
        f"guest-{secrets.token_hex(8)}@demo.invalid", secrets.token_urlsafe(32), "Guest"
    )
    raw_token = services.auth_store.create_session(user.id, ttl_seconds=AUTH_COOKIE_MAX_AGE)
    _set_auth_cookie(response, request, raw_token)
    return _user_public(user)


@router.post("/login", response_model=UserPublic)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    services: BackendServices = Depends(get_services),
) -> UserPublic:
    _limit_by_address(request, services)
    _limit_by_email(payload.email, services)
    user = services.auth_store.verify_password(payload.email, payload.password)
    if user is None:
        raise AuthenticationError(
            "Invalid email or password.", user_message="Invalid email or password."
        )
    raw_token = services.auth_store.create_session(user.id, ttl_seconds=AUTH_COOKIE_MAX_AGE)
    _set_auth_cookie(response, request, raw_token)
    return _user_public(user)


@router.post("/logout", response_model=DeleteResponse)
def logout(
    request: Request,
    response: Response,
    services: BackendServices = Depends(get_services),
) -> DeleteResponse:
    raw_token = request.cookies.get(AUTH_COOKIE_NAME)
    if raw_token:
        services.auth_store.delete_session(raw_token)
    response.delete_cookie(AUTH_COOKIE_NAME, path="/")
    return DeleteResponse(deleted=True)


@router.get("/me", response_model=UserPublic)
def get_me(current_user: UserRecord = Depends(get_current_user)) -> UserPublic:
    return _user_public(current_user)
