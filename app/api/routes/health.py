"""Liveness and readiness endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.dependencies import get_services
from app.api.schemas import HealthResponse
from app.api.services import BackendServices

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def get_health(services: BackendServices = Depends(get_services)) -> HealthResponse:
    cfg = services.cfg
    return HealthResponse(
        app_name=cfg.app_name,
        gemini_model=cfg.gemini_model,
        has_gemini_api_key=cfg.has_gemini_api_key,
        demo_mode=cfg.demo_mode,
        indexed_documents=services.pipeline.registry.count_all(),
    )
