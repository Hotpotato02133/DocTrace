"""Streamlit entry point for DocTrace (Phase 1 Foundation Bootstrap).

Initializes centralized settings, structured JSON logging, and the DocTrace
light/dark brand surface. Phase 2-4 modules (ingestion, hybrid retrieval,
Gemini streaming generation, and chat/sidebar components) will plug into this
entry point sequentially.
"""

from __future__ import annotations

import streamlit as st

from app.config import settings
from app.core.logging_config import get_logger, setup_logging

setup_logging()
logger = get_logger("main")

LIGHT_THEME = {
    "surface": "#F8FAFC",
    "card": "#FFFFFF",
    "border": "#E2E8F0",
    "text": "#0F172A",
    "muted": "#475569",
    "accent": "#6366F1",
    "verified": "#10B981",
}

DARK_THEME = {
    "surface": "#0F172A",
    "card": "#1E293B",
    "border": "#334155",
    "text": "#F8FAFC",
    "muted": "#94A3B8",
    "accent": "#6366F1",
    "verified": "#10B981",
}


def _apply_theme_css(dark_mode: bool) -> None:
    """Inject DocTrace brand palette tokens for Light or Dark mode."""
    palette = DARK_THEME if dark_mode else LIGHT_THEME
    st.markdown(
        f"""
        <style>
        .stApp {{
            background-color: {palette["surface"]};
            color: {palette["text"]};
        }}
        section[data-testid="stSidebar"] {{
            background-color: {palette["card"]};
            border-right: 1px solid {palette["border"]};
        }}
        .doctrace-badge {{
            display: inline-block;
            padding: 0.15rem 0.6rem;
            border-radius: 9999px;
            font-size: 0.8rem;
            font-weight: 600;
            background-color: rgba(16, 185, 129, 0.14);
            color: {palette["verified"]};
            border: 1px solid rgba(16, 185, 129, 0.35);
        }}
        .doctrace-card {{
            background-color: {palette["card"]};
            border: 1px solid {palette["border"]};
            border-radius: 0.75rem;
            padding: 1.25rem 1.5rem;
            margin-top: 1rem;
        }}
        .doctrace-muted {{
            color: {palette["muted"]};
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def main() -> None:
    """Render the DocTrace Streamlit application."""
    st.set_page_config(
        page_title=f"{settings.app_name} — {settings.app_tagline}",
        page_icon="🔎",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    if "dark_mode" not in st.session_state:
        st.session_state["dark_mode"] = False

    with st.sidebar:
        dark_mode = st.toggle("Dark Mode", key="dark_mode")
        logo_path = settings.logo_dark_path if dark_mode else settings.logo_light_path
        if logo_path.exists():
            st.image(str(logo_path), width="stretch")
        else:
            st.markdown(f"## {settings.app_name}")

        st.caption(settings.app_tagline)
        st.divider()
        st.subheader("Workspace Status")
        st.markdown(
            f"- **LLM Model:** `{settings.gemini_model}`\n"
            f"- **Embeddings:** `{settings.embedding_model}`\n"
            f"- **Reranker:** `{settings.reranker_model}`\n"
            f"- **API Key:** {'Configured' if settings.has_gemini_api_key else 'Not set (see .env)'}"
        )

    _apply_theme_css(dark_mode=st.session_state["dark_mode"])

    st.title(settings.app_name)
    st.markdown(
        f'<span class="doctrace-badge">Phase 1 Foundation Ready</span> &nbsp; '
        f'<span class="doctrace-muted">{settings.app_tagline}</span>',
        unsafe_allow_html=True,
    )
    st.markdown(
        """
        <div class="doctrace-card">
            <h4 style="margin-top:0;">Initial Project Setup Complete</h4>
            <p class="doctrace-muted" style="margin-bottom:0;">
                Centralized configuration, structured JSON logging, exception hierarchy,
                and lightweight CPU-only ONNX dependencies are initialized. Ready for Phase 2
                (secure ingestion &amp; hybrid indexing pipeline).
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    logger.info(
        "DocTrace UI rendered",
        extra={
            "environment": settings.environment,
            "dark_mode": st.session_state["dark_mode"],
        },
    )


if __name__ == "__main__":
    main()
