# syntax=docker/dockerfile:1
# =============================================================================
# DocTrace Production Dockerfile (CPU-Only, Hugging Face Spaces Compatible)
# =============================================================================
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    ENVIRONMENT=production \
    PYTHONPATH=/app \
    HF_HOME=/app/.cache/huggingface \
    HF_HUB_DISABLE_XET=1 \
    FASTEMBED_CACHE_PATH=/app/.cache/fastembed \
    FLASHRANK_CACHE_DIR=/app/.cache/flashrank \
    STREAMLIT_SERVER_PORT=7860 \
    STREAMLIT_SERVER_ADDRESS=0.0.0.0 \
    STREAMLIT_SERVER_HEADLESS=true \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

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

# Copy application source and assets
COPY --chown=appuser:appuser .streamlit/ ./.streamlit/
COPY --chown=appuser:appuser assets/ ./assets/
COPY --chown=appuser:appuser app/ ./app/

USER appuser

# Pre-download lightweight ONNX models during image build to prevent cold-start timeouts
RUN python -c "from fastembed import TextEmbedding; list(TextEmbedding(model_name='BAAI/bge-small-en-v1.5', cache_dir='/app/.cache/fastembed').embed(['warmup']))" && \
    python -c "from flashrank import Ranker; Ranker(model_name='ms-marco-MiniLM-L-12-v2', cache_dir='/app/.cache/flashrank')"

EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:7860/_stcore/health')" || exit 1

CMD ["streamlit", "run", "app/main.py", "--server.port=7860", "--server.address=0.0.0.0"]
