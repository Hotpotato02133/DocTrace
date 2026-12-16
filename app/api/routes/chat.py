"""Server-Sent Events chat endpoint.

`run_rag_turn` is a single blocking call (network + disk I/O + CPU inference)
that reports incremental progress via its `on_delta` callback. We run it on a
worker thread via `asyncio.to_thread` and bridge its callback back to the event
loop with `loop.call_soon_threadsafe`, so the event loop is never blocked while
a response streams. `on_delta` receives the *accumulated* answer text so far
(not a single token), so each `delta` event's `text` field should REPLACE the
client's displayed text, not be appended to it.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.api.dependencies import get_services, resolve_current_user
from app.api.schemas import ChatRequest
from app.api.services import BackendServices
from app.core.exceptions import DocTraceError
from app.core.logging_config import get_logger
from app.generation.orchestrator import ChatTurnResult, run_rag_turn

logger = get_logger("api.routes.chat")

router = APIRouter(prefix="/chat", tags=["chat"])


def _sse_event(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@router.post("/stream")
async def chat_stream(
    payload: ChatRequest,
    request: Request,
    services: BackendServices = Depends(get_services),
) -> StreamingResponse:
    # Resolved manually (not via Depends(get_current_user)) because this handler
    # returns a StreamingResponse directly; FastAPI only merges an injected
    # dependency's Response headers into responses it serializes itself, not
    # into one a handler constructs and returns on its own. No cookie needs
    # setting here regardless — only /api/auth/login and /api/auth/signup do.
    user = resolve_current_user(request, services)
    prior_history = services.chat_history_store.get_messages(payload.conversation_id, user.id)

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()

    def on_delta(text: str) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, ("delta", text))

    def run() -> None:
        try:
            turn = run_rag_turn(
                payload.question,
                chat_history=prior_history,
                search_engine=services.search_engine,
                query_rewriter=services.query_rewriter,
                llm_client=services.llm_client,
                rate_limiter=services.rate_limiter,
                session_id=user.id,
                owner_id=user.id,
                doc_ids=payload.doc_ids,
                on_delta=on_delta,
            )
            loop.call_soon_threadsafe(queue.put_nowait, ("done", turn))
        except DocTraceError as exc:
            loop.call_soon_threadsafe(queue.put_nowait, ("error", exc))
        except Exception as exc:  # noqa: BLE001 - surfaced as a safe generic SSE error
            logger.error("Unexpected error during chat stream", exc_info=exc)
            loop.call_soon_threadsafe(queue.put_nowait, ("error", exc))

    async def event_source() -> Any:
        worker = asyncio.create_task(asyncio.to_thread(run))
        try:
            while True:
                kind, value = await queue.get()
                if kind == "delta":
                    yield _sse_event("delta", {"text": value})
                elif kind == "done":
                    turn: ChatTurnResult = value
                    services.chat_history_store.append_turn(
                        payload.conversation_id,
                        user_id=user.id,
                        user_content=payload.question,
                        assistant_content=turn.answer,
                        sources=[s.model_dump(mode="json") for s in turn.verified_sources],
                        standalone_query=turn.standalone_query,
                    )
                    yield _sse_event(
                        "done",
                        {
                            "answer": turn.answer,
                            "verified_sources": [
                                s.model_dump(mode="json") for s in turn.verified_sources
                            ],
                            "standalone_query": turn.standalone_query,
                            "is_refusal": turn.is_refusal,
                            "hallucinated_citation_count": turn.hallucinated_citation_count,
                        },
                    )
                    break
                else:  # "error"
                    exc = value
                    message = (
                        exc.user_message
                        if isinstance(exc, DocTraceError)
                        else "An unexpected error occurred. Please try again."
                    )
                    yield _sse_event("error", {"message": message})
                    break
        finally:
            await worker

    return StreamingResponse(
        event_source(),
        media_type="text/event-stream",
        # Keep hosting proxies from holding the stream back until it's complete.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
