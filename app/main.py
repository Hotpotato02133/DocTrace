"""Streamlit entry point for DocTrace — Multi-Document Research & Citation Assistant.

Wires together cached CPU-only ONNX retrieval singletons (`FastEmbed`, `FlashRank`),
persistent local stores (`ChromaDB`, `BM25Store`, SQLite `DocumentRegistry`),
cloud LLM generation (`GeminiClient`), per-session rate limiting, and the
Light/Dark themed DocTrace UI (`sidebar.py` + `chat_interface.py`).
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

import streamlit as st

# Streamlit adds the script directory (`app/`) rather than the project root to `sys.path`
# when invoked as `streamlit run app/main.py`; ensure the repo root is importable.
_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from app.config import settings
from app.core.logging_config import get_logger, setup_logging

if TYPE_CHECKING:
    from app.core.chat_history import ChatHistoryStore
    from app.core.security import SessionRateLimiter
    from app.generation.llm_client import GeminiClient
    from app.ingestion.pipeline import IngestionPipeline
    from app.retrieval.hybrid_search import HybridSearchEngine
    from app.retrieval.query_rewriter import QueryRewriter

setup_logging()
logger = get_logger("main")

LIGHT_THEME: dict[str, str] = {
    "surface": "#F8FAFC",
    "card": "#FFFFFF",
    "secondary": "#F1F5F9",
    "user_bubble": "#E8EEF8",
    "border": "#E2E8F0",
    "input_border": "#CBD5E1",
    "text": "#0F172A",
    "muted": "#475569",
    "accent": "#6366F1",
    "accent_hover": "#4F46E5",
    "verified": "#10B981",
    "code_bg": "#EEF2FF",
    "code_text": "#3730A3",
    "code_border": "#C7D2FE",
    "btn_bg": "#FFFFFF",
    "btn_hover": "#F1F5F9",
    "placeholder": "#64748B",
    "shadow": "0 4px 20px rgba(15, 23, 42, 0.07)",
    "color_scheme": "light",
}

DARK_THEME: dict[str, str] = {
    "surface": "#0F172A",
    "card": "#1E293B",
    "secondary": "#162032",
    "user_bubble": "#26334D",
    "border": "#334155",
    "input_border": "#334155",
    "text": "#F8FAFC",
    "muted": "#94A3B8",
    "accent": "#6366F1",
    "accent_hover": "#818CF8",
    "verified": "#10B981",
    "code_bg": "#0F172A",
    "code_text": "#C7D2FE",
    "code_border": "#334155",
    "btn_bg": "#273549",
    "btn_hover": "#334155",
    "placeholder": "#94A3B8",
    "shadow": "0 4px 24px rgba(0, 0, 0, 0.35)",
    "color_scheme": "dark",
}


@dataclass(frozen=True)
class AppServices:
    """Process-wide singleton service bundle shared across Streamlit reruns."""

    pipeline: IngestionPipeline
    search_engine: HybridSearchEngine
    query_rewriter: QueryRewriter
    llm_client: GeminiClient
    rate_limiter: SessionRateLimiter
    chat_history_store: ChatHistoryStore


@st.cache_resource(show_spinner="Initializing DocTrace retrieval engines...")
def get_app_services(data_dir_override: str | None = None) -> AppServices:
    """Instantiate and cache shared stores, ONNX models, LLM client, and rate limiter.

    Sharing the same `ChromaVectorStore` and `BM25Store` instances between
    `IngestionPipeline` and `HybridSearchEngine` guarantees newly ingested or deleted
    documents are immediately reflected in search without stale in-memory state.
    """
    import app.config as cfg_mod
    import app.generation.llm_client as llm_mod
    import app.retrieval.embeddings as emb_mod
    import app.retrieval.hybrid_search as hs_mod
    from app.core.chat_history import ChatHistoryStore
    from app.core.security import SessionRateLimiter
    from app.ingestion.chunker import RecursiveCharacterChunker
    from app.ingestion.pipeline import DocumentRegistry, IngestionPipeline
    from app.retrieval.bm25_store import BM25Store
    from app.retrieval.query_rewriter import QueryRewriter
    from app.retrieval.vector_store import ChromaVectorStore

    active_cfg = cfg_mod.settings
    if data_dir_override:
        from pathlib import Path

        active_cfg = active_cfg.model_copy(update={"data_dir": Path(data_dir_override)})
    active_cfg.ensure_data_dirs()

    embedding_service = emb_mod.get_embedding_service()
    reranker = hs_mod.get_reranker_service()
    vector_store = ChromaVectorStore(
        persist_dir=active_cfg.chroma_db_path,
        collection_name=active_cfg.chroma_collection_name,
    )
    bm25_store = BM25Store(index_path=active_cfg.bm25_index_path)
    registry = DocumentRegistry(db_path=active_cfg.doc_registry_db_path)
    chunker = RecursiveCharacterChunker(
        chunk_size=active_cfg.chunk_size,
        chunk_overlap=active_cfg.chunk_overlap,
    )

    pipeline = IngestionPipeline(
        vector_store=vector_store,
        bm25_store=bm25_store,
        embedding_service=embedding_service,
        registry=registry,
        chunker=chunker,
        cfg=active_cfg,
    )
    search_engine = hs_mod.HybridSearchEngine(
        vector_store=vector_store,
        bm25_store=bm25_store,
        embedding_service=embedding_service,
        reranker=reranker,
        cfg=active_cfg,
    )
    llm_client = llm_mod.get_gemini_client()
    query_rewriter = QueryRewriter(llm_client=llm_client)
    rate_limiter = SessionRateLimiter(
        queries_per_minute=active_cfg.rate_limit_queries_per_minute,
        uploads_per_minute=active_cfg.rate_limit_uploads_per_minute,
    )
    chat_history_store = ChatHistoryStore(
        db_path=active_cfg.resolved_data_dir / "chat_history.db",
    )
    logger.info("Initialized cached DocTrace service bundle")
    return AppServices(
        pipeline=pipeline,
        search_engine=search_engine,
        query_rewriter=query_rewriter,
        llm_client=llm_client,
        rate_limiter=rate_limiter,
        chat_history_store=chat_history_store,
    )


def build_theme_css(dark_mode: bool) -> str:
    """Build DocTrace brand palette CSS covering Streamlit widgets in Light and Dark mode."""
    p = DARK_THEME if dark_mode else LIGHT_THEME
    return f"""
        <style>
        .stApp,
        div[data-testid="stAppViewContainer"],
        section[data-testid="stMain"] {{
            background-color: {p["surface"]};
            color: {p["text"]};
            color-scheme: {p["color_scheme"]};
        }}
        div[data-testid="stMainBlockContainer"] {{
            max-width: 860px;
            margin: 0 auto;
            padding-top: 1.25rem;
            padding-bottom: 6.5rem;
        }}
        header[data-testid="stHeader"] {{
            background-color: transparent;
            color: {p["text"]};
        }}
        div[data-testid="stAppToolbar"],
        div[data-testid="stAppToolbar"] button {{
            color: {p["text"]};
        }}
        section[data-testid="stSidebar"],
        section[data-testid="stSidebar"] > div {{
            background-color: {p["card"]};
            border-right: 1px solid {p["border"]};
            color: {p["text"]};
        }}
        section[data-testid="stSidebar"] h1,
        section[data-testid="stSidebar"] h2,
        section[data-testid="stSidebar"] h3,
        section[data-testid="stSidebar"] p,
        section[data-testid="stSidebar"] label,
        section[data-testid="stSidebar"] div[data-testid="stWidgetLabel"] p {{
            color: {p["text"]};
        }}
        .stApp div[data-testid="stCaptionContainer"] p,
        section[data-testid="stSidebar"] div[data-testid="stCaptionContainer"] p {{
            color: {p["muted"]} !important;
        }}
        .stApp hr {{
            border-color: {p["border"]};
        }}
        .stApp code,
        section[data-testid="stSidebar"] code {{
            background-color: {p["code_bg"]} !important;
            color: {p["code_text"]} !important;
            border: 1px solid {p["code_border"]};
            border-radius: 0.35rem;
            padding: 0.1rem 0.38rem;
            font-size: 0.85em;
        }}
        div[data-testid="stCode"] pre {{
            background-color: {p["secondary"]} !important;
            color: {p["text"]} !important;
            border: 1px solid {p["border"]};
        }}
        section[data-testid="stFileUploaderDropzone"] {{
            background-color: {p["secondary"]} !important;
            border: 1px dashed {p["border"]} !important;
            color: {p["text"]} !important;
        }}
        div[data-testid="stFileUploaderDropzoneInstructions"],
        div[data-testid="stFileUploaderDropzoneInstructions"] span {{
            color: {p["text"]} !important;
        }}
        div[data-testid="stFileUploaderDropzoneInstructions"] small {{
            color: {p["muted"]} !important;
        }}
        section[data-testid="stFileUploaderDropzone"] svg {{
            color: {p["muted"]};
            fill: {p["muted"]};
        }}
        section[data-testid="stFileUploaderDropzone"] button,
        button[data-testid="stBaseButton-secondary"],
        button[data-testid="stBaseButton-secondaryFormSubmit"] {{
            background-color: {p["btn_bg"]} !important;
            color: {p["text"]} !important;
            border: 1px solid {p["border"]} !important;
        }}
        section[data-testid="stFileUploaderDropzone"] button:hover,
        button[data-testid="stBaseButton-secondary"]:hover {{
            background-color: {p["btn_hover"]} !important;
            border-color: {p["accent"]} !important;
        }}
        button[data-testid="stBaseButton-primary"],
        .stButton > button[kind="primary"] {{
            background-color: {p["accent"]} !important;
            border-color: {p["accent"]} !important;
            color: #FFFFFF !important;
        }}
        button[data-testid="stBaseButton-primary"]:hover,
        .stButton > button[kind="primary"]:hover {{
            background-color: {p["accent_hover"]} !important;
            border-color: {p["accent_hover"]} !important;
        }}
        section[data-testid="stSidebar"] button[data-testid="stBaseButton-tertiary"] {{
            color: {p["text"]} !important;
            border-radius: 0.65rem !important;
            justify-content: flex-start !important;
            text-align: left !important;
            padding: 0.35rem 0.6rem !important;
            font-weight: 500 !important;
        }}
        section[data-testid="stSidebar"] button[data-testid="stBaseButton-tertiary"]:hover {{
            background-color: {p["secondary"]} !important;
        }}
        .doctrace-sidebar-section {{
            font-size: 0.74rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: {p["muted"]};
            margin: 0.85rem 0 0.35rem 0.2rem;
        }}
        div[data-testid="stFileChip"],
        div[data-testid="stFileChipName"] {{
            background-color: {p["secondary"]};
            color: {p["text"]};
        }}
        div[data-testid="stMultiSelect"] div[data-baseweb="select"] > div {{
            background-color: {p["secondary"]} !important;
            border-color: {p["border"]} !important;
            color: {p["text"]} !important;
        }}
        div[data-testid="stMultiSelect"] input {{
            color: {p["text"]} !important;
        }}
        div[data-baseweb="popover"],
        ul[data-baseweb="menu"] {{
            background-color: {p["card"]} !important;
            color: {p["text"]} !important;
            border: 1px solid {p["border"]} !important;
        }}
        li[data-baseweb="menu-item"] {{
            color: {p["text"]} !important;
        }}
        li[data-baseweb="menu-item"]:hover {{
            background-color: {p["secondary"]} !important;
        }}
        div[data-testid="stChatMessage"],
        .stChatMessage {{
            background-color: transparent !important;
            border: none !important;
            border-radius: 1rem;
            padding: 0.65rem 0.25rem;
            color: {p["text"]} !important;
        }}
        div[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {{
            background-color: {p["user_bubble"]} !important;
            border-radius: 1.35rem !important;
            padding: 0.75rem 1.15rem !important;
            margin-left: auto;
            max-width: 85%;
        }}
        div[data-testid="stChatMessage"] p,
        div[data-testid="stChatMessage"] li {{
            color: {p["text"]};
            line-height: 1.65;
            font-size: 0.98rem;
        }}
        div[data-testid="stBottom"],
        div[data-testid="stBottom"] > div,
        div[data-testid="stBottomBlockContainer"] {{
            background: linear-gradient(180deg, transparent 0%, {p["surface"]} 28%) !important;
            border-top: none !important;
            padding-top: 0.65rem;
        }}
        div[data-testid="stChatInput"] {{
            max-width: 820px;
            margin: 0 auto;
            background-color: transparent !important;
        }}
        div[data-testid="stChatInput"] > div {{
            background-color: {p["card"]} !important;
            border: 1px solid {p["input_border"]} !important;
            border-radius: 1.75rem !important;
            box-shadow: {p["shadow"]};
            padding: 0.2rem 0.45rem;
        }}
        div[data-testid="stChatInput"]:focus-within,
        div[data-testid="stChatInput"] > div:focus-within {{
            border-color: {p["accent"]} !important;
            box-shadow: 0 0 0 2px rgba(99, 102, 241, 0.22) !important;
        }}
        textarea[data-testid="stChatInputTextArea"] {{
            background-color: transparent !important;
            color: {p["text"]} !important;
            caret-color: {p["text"]} !important;
        }}
        textarea[data-testid="stChatInputTextArea"]::placeholder {{
            color: {p["placeholder"]} !important;
            opacity: 1 !important;
        }}
        button[data-testid="stChatInputSubmitButton"] {{
            background-color: {p["accent"]} !important;
            color: #FFFFFF !important;
            border-radius: 9999px !important;
        }}
        button[data-testid="stChatInputSubmitButton"]:disabled {{
            background-color: {p["secondary"]} !important;
            color: {p["muted"]} !important;
            opacity: 0.6 !important;
        }}
        .doctrace-hero {{
            text-align: center;
            padding: 2.5rem 1rem 1.5rem 1rem;
        }}
        .doctrace-hero-title {{
            font-size: 2.35rem;
            font-weight: 700;
            letter-spacing: -0.02em;
            background: linear-gradient(135deg, {p["accent"]} 0%, {p["verified"]} 100%);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            margin-bottom: 0.4rem;
        }}
        .doctrace-hero-subtitle {{
            color: {p["muted"]};
            font-size: 1.05rem;
            max-width: 580px;
            margin: 0 auto 1.25rem auto;
            line-height: 1.5;
        }}
        .doctrace-step-card {{
            background-color: {p["card"]};
            border: 1px solid {p["border"]};
            border-radius: 1rem;
            padding: 1rem 1.1rem;
            height: 100%;
        }}
        .doctrace-step-num {{
            display: inline-block;
            font-size: 0.72rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            color: {p["accent"]};
            margin-bottom: 0.35rem;
        }}
        .doctrace-step-title {{
            font-size: 0.95rem;
            font-weight: 600;
            color: {p["text"]};
            margin-bottom: 0.25rem;
        }}
        .doctrace-step-desc {{
            font-size: 0.84rem;
            color: {p["muted"]};
            line-height: 1.45;
        }}
        div[data-testid="stExpander"] details {{
            background-color: {p["card"]} !important;
            border: 1px solid {p["border"]} !important;
            border-radius: 0.6rem !important;
            color: {p["text"]} !important;
        }}
        div[data-testid="stExpander"] summary,
        div[data-testid="stExpander"] summary p {{
            color: {p["text"]} !important;
        }}
        div[data-testid="stExpander"] summary:hover {{
            color: {p["accent"]} !important;
        }}
        div[data-testid="stTooltipIcon"] svg {{
            color: {p["muted"]};
            stroke: {p["muted"]};
        }}
        .doctrace-badge {{
            display: inline-block;
            padding: 0.18rem 0.65rem;
            border-radius: 9999px;
            font-size: 0.78rem;
            font-weight: 600;
            background-color: rgba(16, 185, 129, 0.14);
            color: {p["verified"]};
            border: 1px solid rgba(16, 185, 129, 0.35);
        }}
        .doctrace-citation-pill {{
            display: inline-block;
            padding: 0.08rem 0.5rem;
            margin: 0 0.12rem;
            border-radius: 9999px;
            font-size: 0.78rem;
            font-weight: 600;
            background-color: rgba(16, 185, 129, 0.14);
            color: {p["verified"]};
            border: 1px solid rgba(16, 185, 129, 0.4);
            vertical-align: baseline;
        }}
        .doctrace-source-card {{
            background-color: {p["secondary"]};
            border: 1px solid {p["border"]};
            border-left: 3px solid {p["verified"]};
            border-radius: 0.5rem;
            padding: 0.7rem 0.9rem;
            margin-bottom: 0.6rem;
        }}
        .doctrace-source-header {{
            margin-bottom: 0.35rem;
            font-size: 0.8rem;
        }}
        .doctrace-score-tag {{
            color: {p["muted"]};
            font-size: 0.75rem;
        }}
        .doctrace-source-snippet {{
            color: {p["text"]};
            font-size: 0.86rem;
            line-height: 1.45;
            white-space: pre-wrap;
        }}
        .doctrace-doc-item {{
            background-color: {p["secondary"]};
            border: 1px solid {p["border"]};
            border-radius: 0.5rem;
            padding: 0.45rem 0.65rem;
            margin-bottom: 0.35rem;
        }}
        .doctrace-doc-title {{
            font-size: 0.85rem;
            font-weight: 600;
            color: {p["text"]};
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }}
        .doctrace-doc-meta {{
            font-size: 0.74rem;
            color: {p["muted"]};
        }}
        .doctrace-card {{
            background-color: {p["card"]};
            border: 1px solid {p["border"]};
            border-radius: 0.75rem;
            padding: 1.25rem 1.5rem;
            margin-top: 0.75rem;
        }}
        .doctrace-muted {{
            color: {p["muted"]};
        }}
        </style>
        """


def _apply_theme_css(dark_mode: bool) -> None:
    """Inject DocTrace brand palette CSS tokens for Light or Dark mode."""
    st.markdown(build_theme_css(dark_mode), unsafe_allow_html=True)


def main() -> None:
    """Render the complete DocTrace Streamlit application."""
    st.set_page_config(
        page_title=f"{settings.app_name} — {settings.app_tagline}",
        page_icon="🔎",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    if "session_id" not in st.session_state:
        st.session_state["session_id"] = str(uuid4())
    if "dark_mode" not in st.session_state:
        st.session_state["dark_mode"] = False
    if "active_conversation_id" not in st.session_state:
        st.session_state["active_conversation_id"] = str(uuid4())

    _apply_theme_css(dark_mode=st.session_state["dark_mode"])

    # Emit a header slot immediately so Streamlit clears the pre-load skeleton right away
    header_slot = st.empty()
    header_slot.markdown(
        f'<div style="display:flex; align-items:center; justify-content:space-between; '
        f'flex-wrap:wrap; gap:0.5rem; margin-bottom:0.25rem;">'
        f'<div><span style="font-size:1.85rem; font-weight:700;">{settings.app_name}</span> '
        f'<span class="doctrace-muted" style="font-size:1rem;">— {settings.app_tagline}</span></div>'
        f'<span class="doctrace-badge">Loading Workspace...</span>'
        f"</div>",
        unsafe_allow_html=True,
    )

    from app.ui.chat_interface import render_chat_interface
    from app.ui.sidebar import render_sidebar

    services = get_app_services(st.session_state.get("data_dir_override"))
    selected_doc_ids = render_sidebar(
        pipeline=services.pipeline,
        rate_limiter=services.rate_limiter,
        session_id=st.session_state["session_id"],
        chat_history_store=services.chat_history_store,
    )

    docs = services.pipeline.list_documents()
    doc_count = len(docs)
    scope_label = (
        f"Searching {len(selected_doc_ids)} selected doc(s)"
        if selected_doc_ids
        else f"Searching all {doc_count} doc(s)"
    )

    header_slot.markdown(
        f'<div style="display:flex; align-items:center; justify-content:space-between; '
        f'flex-wrap:wrap; gap:0.5rem; margin-bottom:0.25rem;">'
        f'<div><span style="font-size:1.85rem; font-weight:700;">{settings.app_name}</span> '
        f'<span class="doctrace-muted" style="font-size:1rem;">— {settings.app_tagline}</span></div>'
        f'<span class="doctrace-badge">{scope_label if doc_count else "Ready for Documents"}</span>'
        f"</div>",
        unsafe_allow_html=True,
    )

    render_chat_interface(
        search_engine=services.search_engine,
        query_rewriter=services.query_rewriter,
        llm_client=services.llm_client,
        rate_limiter=services.rate_limiter,
        session_id=st.session_state["session_id"],
        has_documents=doc_count > 0,
        selected_doc_ids=selected_doc_ids,
        chat_history_store=services.chat_history_store,
        conversation_id=st.session_state["active_conversation_id"],
    )


if __name__ == "__main__":
    main()
