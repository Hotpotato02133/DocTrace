"""Document workspace endpoints: list, batch upload, and delete."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, UploadFile

from app.api.dependencies import get_current_user, get_services
from app.api.schemas import (
    BatchUploadResponse,
    DeleteResponse,
    DocumentListResponse,
    UploadOutcomeItem,
)
from app.api.services import BackendServices
from app.core.auth_store import UserRecord
from app.core.exceptions import FileValidationError, IngestionError, RateLimitExceededError
from app.core.logging_config import get_logger

logger = get_logger("api.routes.documents")

router = APIRouter(prefix="/documents", tags=["documents"])


@router.get("", response_model=DocumentListResponse)
def list_documents(services: BackendServices = Depends(get_services)) -> DocumentListResponse:
    cfg = services.cfg
    return DocumentListResponse(
        documents=services.pipeline.list_documents(),
        total_size_bytes=services.pipeline.registry.total_size_bytes(),
        max_workspace_size_bytes=cfg.max_workspace_size_bytes,
        max_file_size_bytes=cfg.max_file_size_bytes,
    )


@router.post("", response_model=BatchUploadResponse)
async def upload_documents(
    files: list[UploadFile] = File(...),
    services: BackendServices = Depends(get_services),
    current_user: UserRecord = Depends(get_current_user),
) -> BatchUploadResponse:
    items: list[UploadOutcomeItem] = []
    for upload in files:
        filename = upload.filename or "untitled"
        try:
            services.rate_limiter.check_and_record(current_user.id, "upload")
            content = await upload.read()
            result = services.pipeline.ingest_bytes(filename, content)
            items.append(UploadOutcomeItem(filename=filename, status=result.status, result=result))
        except (FileValidationError, IngestionError, RateLimitExceededError) as exc:
            logger.warning(
                "Upload rejected",
                extra={"doc_filename": filename, "error_type": type(exc).__name__},
            )
            items.append(
                UploadOutcomeItem(filename=filename, status="error", error_message=exc.user_message)
            )
    return BatchUploadResponse(items=items)


@router.delete("/{doc_id}", response_model=DeleteResponse)
def delete_document(
    doc_id: str, services: BackendServices = Depends(get_services)
) -> DeleteResponse:
    deleted = services.pipeline.delete_document(doc_id)
    return DeleteResponse(deleted=deleted)


@router.delete("", response_model=DeleteResponse)
def clear_workspace(services: BackendServices = Depends(get_services)) -> DeleteResponse:
    services.pipeline.clear_workspace()
    return DeleteResponse(deleted=True)
