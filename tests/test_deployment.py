"""Phase 6 tests: verify Dockerfile, .dockerignore, and Hugging Face Spaces metadata."""

from __future__ import annotations

from pathlib import Path

from app.config import PROJECT_ROOT


class TestDeploymentArtifacts:
    """Validate production container and Hugging Face Spaces deployment configuration."""

    def test_dockerfile_follows_security_and_cpu_warmup_requirements(self) -> None:
        dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
        assert "FROM node:20-alpine AS frontend-build" in dockerfile
        assert "FROM python:3.11-slim" in dockerfile
        assert "USER appuser" in dockerfile
        assert "EXPOSE 7860" in dockerfile
        assert "PYTHONPATH=/app" in dockerfile
        assert "ENVIRONMENT=production" in dockerfile
        assert "HF_HUB_DISABLE_XET=1" in dockerfile
        assert "FASTEMBED_CACHE_PATH=/app/.cache/fastembed" in dockerfile
        assert "FLASHRANK_CACHE_DIR=/app/.cache/flashrank" in dockerfile
        assert "BAAI/bge-small-en-v1.5" in dockerfile
        assert "ms-marco-MiniLM-L-12-v2" in dockerfile
        assert "COPY --from=frontend-build" in dockerfile
        assert "uvicorn" in dockerfile
        assert "app.api.main:app" in dockerfile
        assert "/api/health" in dockerfile
        assert "ONNX_THREADS=1" in dockerfile
        assert "${PORT:-7860}" in dockerfile

    def test_render_blueprint_stays_free_and_holds_no_secrets(self) -> None:
        blueprint = (PROJECT_ROOT / "render.yaml").read_text(encoding="utf-8")
        assert "plan: free" in blueprint
        assert "- key: GEMINI_API_KEY\n        sync: false" in blueprint
        assert "AIza" not in blueprint

    def test_dockerignore_excludes_secrets_data_and_local_venvs(self) -> None:
        dockerignore = (PROJECT_ROOT / ".dockerignore").read_text(encoding="utf-8")
        entries = {line.strip() for line in dockerignore.splitlines() if line.strip() and not line.startswith("#")}
        for required in (".env", ".venv/", ".git/", "data/", "tests/"):
            assert required in entries

    def test_readme_contains_huggingface_spaces_docker_frontmatter(self) -> None:
        readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
        assert readme.startswith("---\n")
        frontmatter = readme.split("---\n", maxsplit=2)[1]
        assert "sdk: docker" in frontmatter
        assert "app_port: 7860" in frontmatter
        assert "title: DocTrace" in frontmatter
