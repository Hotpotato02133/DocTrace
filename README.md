---
title: DocTrace
emoji: 🔎
colorFrom: indigo
colorTo: green
sdk: docker
app_port: 7860
pinned: false
---

<p align="center">
  <img src="assets/logo_light.png" alt="DocTrace Logo" width="320" />
</p>

<h3 align="center">Answers you can verify.</h3>

<p align="center">
  A production-grade, $0 cloud-cost Retrieval-Augmented Generation (RAG) research assistant with hybrid local CPU search, ONNX reranking, and verified inline citations.
</p>

<p align="center">
  <a href="https://doctrace-demo.onrender.com"><strong>▶ Try the live demo</strong></a>
  &nbsp;·&nbsp; click <em>Try it as a guest</em>, then <em>Load a sample document</em>
  <br />
  <sub>Free hosting: the first visit after a quiet spell takes about a minute to wake up, and demo data is erased regularly.</sub>
</p>

<p align="center">
  <img src="assets/demo_screenshot.png" alt="DocTrace answering a question with a verified citation and its source passage" width="800" />
</p>

---

## Overview

**DocTrace** lets you upload multiple documents (`.pdf`, `.docx`, `.txt`, `.md`) into an isolated local workspace and ask complex cross-document questions. Every generated claim is strictly grounded in retrieved context and annotated with verified inline citations (`[Source: filename.pdf, p. 4]`) paired with an expandable **Verified Sources** inspector.

### Key Capabilities

- **Zero Hallucination Tolerance:** Strict XML-delimited grounding prompts and citation validation against retrieved chunk metadata.
- **$0 Cloud-First Architecture:** Powered by Google AI Studio (`gemini-3.5-flash-lite`) for cloud inference and lightweight ONNX CPU models (`fastembed` + `flashrank`) locally — no GPU or PyTorch required.
- **Hybrid Search + Reranking:** Combines ChromaDB dense vector search and BM25 sparse keyword search via Reciprocal Rank Fusion (RRF), followed by `ms-marco-MiniLM-L-12-v2` ONNX reranking.
- **Defense-in-Depth Security:** File allowlisting & magic-byte validation, filename sanitization, SHA-256 deduplication, prompt-injection delimiters, private per-user documents and chats, query/upload/login rate limiting, and secret-redacted JSON logging.

---

## Quick Start

### 1. Create a virtual environment and install dependencies

```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
```

Or using [`uv`](https://docs.astral.sh/uv/):

```bash
uv venv
uv pip install -r requirements.txt
```

### 2. Configure environment variables

Copy `.env.example` to `.env` and add your free Google AI Studio API key:

```bash
cp .env.example .env
```

Update `GEMINI_API_KEY` inside `.env` (obtain one at <https://aistudio.google.com/apikey>).

### 3. Run the application

Start the FastAPI backend:

```bash
uvicorn app.api.main:app --reload --port 8001
```

In a separate terminal, build and run the React frontend. For development (hot reload, proxies `/api` to the backend above):

```bash
cd frontend
npm install
npm run dev
```

Then open <http://localhost:5173>. For a single-process production-style run, build the frontend first and let FastAPI serve it:

```bash
cd frontend && npm install && npm run build && cd ..
uvicorn app.api.main:app --port 7860
```

Then open <http://localhost:7860>.

### 4. Run tests

```bash
pytest
```

---

## Project Structure

```text
doctrace/
├── .env.example                 # Environment variable template
├── .gitignore                   # Git exclusions (.env, data/, caches)
├── Dockerfile                   # Multi-stage CPU container
├── render.yaml                  # Free demo hosting (see docs/deploy.md)
├── pyproject.toml               # Project & pytest/ruff metadata
├── requirements.txt             # Pinned lightweight CPU-only dependencies
├── assets/
│   ├── logo_light.png           # DocTrace light mode logo
│   └── logo_dark.png            # DocTrace dark mode logo
├── app/
│   ├── config.py                # Pydantic BaseSettings centralized config
│   ├── core/                    # Security, structured JSON logging, exceptions
│   ├── ingestion/               # Parsers, chunker, SHA-256 ingestion pipeline
│   ├── retrieval/               # FastEmbed, ChromaDB, BM25, RRF + FlashRank
│   ├── generation/              # Gemini client, grounding prompts, citation verifier, RAG orchestrator
│   └── api/                     # FastAPI app, routers, schemas, SSE chat endpoint
├── frontend/                    # React + Vite + TypeScript + Tailwind SPA
└── tests/                       # Unit, API integration tests & automated RAG evaluation
```

---

## Tech Stack ($0 CPU-Optimized)

| Layer | Technology |
| :--- | :--- |
| **Cloud LLM** | Google AI Studio (`gemini-3.5-flash-lite`) via `google-genai` |
| **Embeddings** | `fastembed` (`BAAI/bge-small-en-v1.5`, ONNX CPU) |
| **Reranker** | `flashrank` (`ms-marco-MiniLM-L-12-v2`, ONNX CPU) |
| **Vector Store** | ChromaDB (persistent local disk) |
| **Keyword Search** | `rank-bm25` |
| **Document Parsing** | PyMuPDF (`fitz`) & `python-docx` |
| **Backend API** | FastAPI + `uvicorn` (REST + Server-Sent Events) |
| **Frontend UI** | React + Vite + TypeScript + Tailwind CSS |
| **Hosting** | Render free plan (Docker); see [docs/deploy.md](docs/deploy.md) |
