# DocTrace Refactor Plan: Python FastAPI Backend + Modern React Frontend

## Goal Description

Refactor **DocTrace** (*"Answers you can verify."*) from a monolithic Streamlit UI (`app/main.py`, `app/ui/sidebar.py`, `app/ui/chat_interface.py`) into a decoupled **Python FastAPI** backend + **React** frontend, while preserving 100% of the existing CPU-only ONNX retrieval, security guardrails, citation verification, and SQLite persistence.

---

## Frontend Stack Recommendation: React (Vite + TypeScript + Tailwind) vs. Next.js

| Criterion | **React + Vite + TypeScript + Tailwind (Recommended)** | **Next.js (App Router)** |
| :--- | :--- | :--- |
| **Fit for DocTrace** | Ideal for interactive, stateful workspace tools (upload, SSE streaming chat, citation drawer) with no public SEO/SSR requirement. | Built for SSR/RSC marketing pages, SEO content, or multi-route SaaS apps; most DocTrace components would still require `"use client"`. |
| **SSE Streaming (`chat_input`)** | Direct browser `fetch` + `ReadableStream` to FastAPI with zero proxy buffering. | Next.js route rewrites/proxies can buffer SSE chunks unless configured carefully. |
| **\$0 Single-Container Hosting** | `npm run build` emits static `dist/` served directly by FastAPI on one port (`7860`) — **one container, zero CORS in prod**. | Requires either static export (losing Next.js server features) or running a separate Node.js server alongside Python. |
| **Dev Experience** | Instant Vite HMR, minimal config, clean separation of concerns. | Heavier build graph and server/client boundary boilerplate. |

> [!TIP]
> **Recommendation:** Use **React + Vite + TypeScript + Tailwind CSS** (with `lucide-react` icons and `react-markdown` + `remark-gfm` for Markdown rendering). The FastAPI backend exposes standard REST + SSE endpoints, so switching to Next.js later—if you ever add SSR, auth, or public pages—requires zero backend rewrites.

---

## User Review Required

> [!IMPORTANT]
> **Deployment & Transition Decisions Needed Before Execution:**
> 1. **Frontend Framework:** Confirm **React + Vite + TypeScript + Tailwind** (recommended) vs. **Next.js App Router**.
> 2. **Streamlit Coexistence vs. Replacement:** Should we **replace** Streamlit (`app/main.py`, `app/ui/`, `.streamlit/`) after verifying parity, or **keep** `app/ui/` temporarily during migration?
> 3. **Hosting Target:** Single-container (FastAPI serving built React static assets) vs. split hosting (e.g., Vercel frontend + separate Python API host). Note that split free-tier Python hosts with 512 MB RAM are tight for `FastEmbed` + `FlashRank` + `ChromaDB`.

---

## Target Architecture

```mermaid
flowchart LR
    UI["React + Vite SPA\n(Gemini-style UI, Light/Dark, Citation Drawer)"]
    API["FastAPI Server (uvicorn)\nREST + SSE Streaming + Static SPA"]
    SEC["Security & Rate Limiter\n(File Validation, Session Cookie, Prompt Guard)"]
    ING["IngestionPipeline\n(PyMuPDF, DOCX, Chunker, SHA-256)"]
    RET["HybridSearchEngine\n(FastEmbed + ChromaDB + BM25 + RRF + FlashRank)"]
    GEN["GeminiClient + verify_citations\n(google-genai + tenacity)"]
    DB["Local Storage\n(chroma_db, bm25_index.json, doc_registry.db, chat_history.db)"]

    UI -- "REST + SSE (/api/*)" --> API
    API --> SEC
    SEC --> ING
    SEC --> RET
    RET --> GEN
    ING --> DB
    RET --> DB
    API --> DB
```

---

## Proposed Changes

### 1. Backend Thread-Safety & Core Hardening

The existing `app/core/`, `app/ingestion/`, `app/retrieval/`, and `app/generation/` modules already have zero Streamlit dependencies. Only minor concurrency and session-ID adjustments are needed for multi-request ASGI serving:

#### [MODIFY] `app/retrieval/bm25_store.py`
- Add a `threading.RLock` around `add_chunks`, `delete_by_doc_id`, `clear`, and `search` so concurrent FastAPI uploads/deletes and queries cannot race on `self._chunks` / `self._bm25`.

#### [MODIFY] `app/config.py`
- Add `cors_origins: list[str]` (defaulting to `["http://localhost:5173", "http://127.0.0.1:5173"]` for Vite dev or `3000` for Next.js) and `serve_frontend_dist: bool = True` for single-container production serving.

---

### 2. Python FastAPI Layer (`app/api/`)

Keep all domain logic in existing modules and expose a clean, typed REST + SSE layer:

#### [NEW] `app/api/services.py`
- Move `AppServices` container out of Streamlit's `@st.cache_resource` into a framework-agnostic singleton initialized during FastAPI `lifespan` (sharing `ChromaVectorStore`, `BM25Store`, `FastEmbedService`, `FlashRankReranker`, `DocumentRegistry`, `ChatHistoryStore`, `GeminiClient`, `QueryRewriter`, and `SessionRateLimiter`).

#### [NEW] `app/api/schemas.py`
- Request/response Pydantic models: `ChatRequest`, `DocumentListResponse`, `ConversationDetailResponse`, `ErrorResponse`, `HealthResponse`.

#### [NEW] `app/api/routes.py`
- **Session Identification:** Read/issue an `HttpOnly` `doctrace_session` cookie (or `X-Session-ID` header fallback) for `SessionRateLimiter`.
- **Endpoints:**
  - `GET /api/health` — Liveness & model/API-key readiness status.
  - `GET /api/documents` — List `DocumentRecord` items + workspace byte usage/limits.
  - `POST /api/documents` — Multipart upload (enforces `SessionRateLimiter(..., "upload")` + `IngestionPipeline.ingest_bytes`).
  - `DELETE /api/documents/{doc_id}` & `DELETE /api/documents` — Single-doc purge or workspace clear.
  - `GET /api/conversations`, `GET /api/conversations/{conversation_id}`, `DELETE /api/conversations/{conversation_id}` — Backed by `ChatHistoryStore`.
  - `POST /api/chat/stream` — SSE (`text/event-stream`) endpoint running `QueryRewriter` → `HybridSearchEngine` → `GeminiClient.generate_stream` → `verify_citations` → `ChatHistoryStore.append_turn`:
    ```text
    event: meta     data: {"standalone_query": "..."}
    event: delta    data: {"text": "partial token..."}
    event: done     data: {"answer": "...", "verified_sources": [...], "is_refusal": false, "hallucinated_citation_count": 0}
    event: error    data: {"message": "<DocTraceError.user_message>"}
    ```

#### [NEW] `app/api/main.py`
- FastAPI app with `lifespan`, `CORSMiddleware`, centralized `DocTraceError` exception handler (returning clean JSON `user_message` without stack traces), and optional `StaticFiles` mount for `frontend/dist` when built.

---

### 3. React + Vite + TypeScript Frontend (`frontend/`)

Build a crisp Gemini Chat AI interface with DocTrace branding (`#F8FAFC` / `#0F172A`, Trace Indigo `#6366F1`, Verified Emerald `#10B981`):

- `frontend/package.json`, `vite.config.ts` (proxying `/api` → `http://127.0.0.1:8000` in dev), `tailwind.config.ts`, `tsconfig.json`
- `frontend/src/types/api.ts` — TypeScript interfaces matching FastAPI Pydantic schemas
- `frontend/src/lib/api.ts` — Typed REST client + SSE stream parser (`ReadableStream`)
- `frontend/src/components/Sidebar.tsx`:
  - Compact DocTrace Light/Dark logo + Light/Dark toggle (`localStorage` + `dark` class)
  - **`New chat`** button (resets active thread while preserving SQLite history)
  - Collapsible **`Sources (N)`** drawer with drag-and-drop multi-file upload, per-file status, document scope filter, and delete controls
  - Persistent **`Chats`** history list with active highlight and delete button
- `frontend/src/components/ChatView.tsx`:
  - Gemini-style centered reading column (`max-w-3xl`), gradient greeting hero, and clickable suggestion prompt chips
  - Right-aligned user prompt pills + borderless streaming assistant replies
  - Interactive inline Emerald `[Source: filename, p. X]` citation pills that expand/highlight the corresponding card in the **Verified Sources** drawer
  - Floating pill prompt bar with Enter-to-send (`Shift+Enter` newline)

---

### 4. Dependencies, Docker & Cleanup

#### [MODIFY] `requirements.txt`
- Add `fastapi` (`uvicorn==0.55.0`, `starlette==1.10.0`, `python-multipart==0.0.34`, `httpx==0.29.0` are already in the environment).
- Remove `streamlit` once the React UI is verified (if replacing Streamlit).

#### [MODIFY] `Dockerfile`
- Multi-stage build: Node `20-alpine` stage builds `frontend/dist`, Python `3.11-slim` stage runs `uvicorn app.api.main:app --host 0.0.0.0 --port 7860` with non-root `appuser` and ONNX warmup.

---

## Verification Plan

### Automated Tests
1. **Existing Core/RAG Tests:** Run `.venv\Scripts\python.exe -m pytest` (ensuring all security, ingestion, retrieval, hardening, and `ChatHistoryStore` tests remain green).
2. **New FastAPI Integration Tests (`tests/test_api.py`):** Use FastAPI `TestClient` + `httpx` with isolated `tmp_path` stores and stubbed LLM/embedder to verify:
   - Document upload, SHA-256 deduplication, listing, and deletion
   - SSE chat streaming (`meta`, `delta`, `done` events), citation verification, refusal on empty context, and `SessionRateLimiter` `429` handling
   - Conversation history persistence across `New chat` and restore/delete endpoints
3. **Frontend Build & Checks:** Run `npm run build` (TypeScript typecheck + Vite production bundle) inside `frontend/`.

### Manual Verification
1. Start FastAPI (`uvicorn app.api.main:app --reload --port 8000`) and Vite (`npm run dev` on `http://localhost:5173`).
2. Verify Light/Dark mode toggle, drag-and-drop PDF/TXT upload, live token streaming, clickable Emerald citation pills opening the **Verified Sources** drawer, refusal on unanswerable questions, and **`New chat`** preserving conversation history across page reloads.
