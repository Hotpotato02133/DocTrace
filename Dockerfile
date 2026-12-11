# syntax=docker/dockerfile:1
# =============================================================================
# DocTrace Production Dockerfile (CPU-Only, Hugging Face Spaces Compatible)
# Multi-stage: Node builds the React static frontend, Python serves it (and
# the REST + SSE API) from a single FastAPI/uvicorn process on port 7860.
# =============================================================================

FROM node:20-alpine AS frontend-build
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci
COPY frontend/ .
RUN npm run build

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    ENVIRONMENT=production \
    PYTHONPATH=/app \
    HF_HOME=/app/.cache/huggingface \
    HF_HUB_DISABLE_XET=1 \
    FASTEMBED_CACHE_PATH=/app/.cache/fastembed \
    FLASHRANK_CACHE_DIR=/app/.cache/flashrank

# Create non-root user (UID 1000 matches Hugging Face Spaces runtime)
RUN useradd -m -u 1000 appuser

WORKDIR /app

# Install minimal runtime dependencies
COPY requirements.txt .
RUN pip install --upgrade pip && \
    pip install -r requirements.txt

# Prepare cache & data directories owned by non-root user
RUN mkdir -p /app/.cache/fastembed /app/.cache/flashrank /app/.cache/huggingface /app/data && \
    chown -R appuser:appuser /app

# Copy application source, assets, and the built React frontend
COPY --chown=appuser:appuser assets/ ./assets/
COPY --chown=appuser:appuser app/ ./app/
COPY --from=frontend-build --chown=appuser:appuser /frontend/dist/ ./frontend/dist/

USER appuser

# Pre-download lightweight ONNX models during image build to prevent cold-start timeouts
RUN python -c "from fastembed import TextEmbedding; list(TextEmbedding(model_name='BAAI/bge-small-en-v1.5', cache_dir='/app/.cache/fastembed').embed(['warmup']))" && \
    python -c "from flashrank import Ranker; Ranker(model_name='ms-marco-MiniLM-L-12-v2', cache_dir='/app/.cache/flashrank')"

EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:7860/api/health')" || exit 1

CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "7860"]
