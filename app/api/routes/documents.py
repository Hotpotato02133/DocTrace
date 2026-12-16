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
def list_documents(
    services: BackendServices = Depends(get_services),
    current_user: UserRecord = Depends(get_current_user),
) -> DocumentListResponse:
    cfg = services.cfg
    return DocumentListResponse(
        documents=services.pipeline.list_documents(owner_id=current_user.id),
        total_size_bytes=services.pipeline.registry.total_size_bytes(owner_id=current_user.id),
        max_workspace_size_bytes=cfg.max_workspace_size_bytes,
        max_file_size_bytes=cfg.max_file_size_bytes,
    )


@router.post("", response_model=BatchUploadResponse)
def upload_documents(
    files: list[UploadFile] = File(...),
    services: BackendServices = Depends(get_services),
    current_user: UserRecord = Depends(get_current_user),
) -> BatchUploadResponse:
    # A plain `def` so FastAPI runs it on a worker thread: parsing and embedding are
    # CPU-bound and would otherwise stall every other request.
    items: list[UploadOutcomeItem] = []
    for upload in files:
        filename = upload.filename or "untitled"
        try:
            services.rate_limiter.check_and_record(current_user.id, "upload")
            # One byte past the limit is enough for validation to reject an oversized file.
            content = upload.file.read(services.cfg.max_file_size_bytes + 1)
            result = services.pipeline.ingest_bytes(filename, content, owner_id=current_user.id)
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
    doc_id: str,
    services: BackendServices = Depends(get_services),
    current_user: UserRecord = Depends(get_current_user),
) -> DeleteResponse:
    deleted = services.pipeline.delete_document(doc_id, owner_id=current_user.id)
    return DeleteResponse(deleted=deleted)


@router.delete("", response_model=DeleteResponse)
def clear_workspace(
    services: BackendServices = Depends(get_services),
    current_user: UserRecord = Depends(get_current_user),
) -> DeleteResponse:
    services.pipeline.clear_workspace(owner_id=current_user.id)
    return DeleteResponse(deleted=True)
