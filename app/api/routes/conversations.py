"""Persisted conversation history endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.dependencies import get_services
from app.api.schemas import ConversationDetailResponse, ConversationListResponse, DeleteResponse
from app.api.services import BackendServices

router = APIRouter(prefix="/conversations", tags=["conversations"])


@router.get("", response_model=ConversationListResponse)
def list_conversations(
    services: BackendServices = Depends(get_services),
) -> ConversationListResponse:
    return ConversationListResponse(conversations=services.chat_history_store.list_conversations())


@router.get("/{conversation_id}", response_model=ConversationDetailResponse)
def get_conversation(
    conversation_id: str, services: BackendServices = Depends(get_services)
) -> ConversationDetailResponse:
    messages = services.chat_history_store.get_messages(conversation_id)
    return ConversationDetailResponse(conversation_id=conversation_id, messages=messages)


@router.delete("/{conversation_id}", response_model=DeleteResponse)
def delete_conversation(
    conversation_id: str, services: BackendServices = Depends(get_services)
) -> DeleteResponse:
    deleted = services.chat_history_store.delete_conversation(conversation_id)
    return DeleteResponse(deleted=deleted)
