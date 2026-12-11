"""Persistent SQLite conversation history store for DocTrace.

Ensures every chat session is preserved when starting a New Chat or refreshing
the browser, allowing users to revisit any past conversation in the sidebar.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterator

from pydantic import BaseModel, ConfigDict, Field

from app.config import settings
from app.core.exceptions import AuthenticationError
from app.core.logging_config import get_logger

logger = get_logger("core.chat_history")


class ConversationSummary(BaseModel):
    """Lightweight metadata for a saved conversation shown in the sidebar history."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: str
    title: str
    message_count: int = Field(..., ge=0)
    created_at: datetime
    updated_at: datetime


def derive_conversation_title(first_question: str, *, max_length: int = 44) -> str:
    """Create a concise single-line sidebar title from the first user prompt."""
    collapsed = " ".join(first_question.strip().split())
    if not collapsed:
        return "New conversation"
    if len(collapsed) <= max_length:
        return collapsed
    return f"{collapsed[: max_length - 1].rstrip()}…"


class ChatHistoryStore:
    """SQLite-backed store persisting DocTrace conversations and verified sources."""

    def __init__(self, *, db_path: Path | None = None) -> None:
        self.db_path: Path = db_path or (settings.resolved_data_dir / "chat_history.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    conversation_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            try:
                conn.execute("ALTER TABLE conversations ADD COLUMN user_id TEXT")
            except sqlite3.OperationalError:
                pass  # column already exists (fresh schema above already has it)
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    sources_json TEXT NOT NULL DEFAULT '[]',
                    standalone_query TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (conversation_id)
                        REFERENCES conversations (conversation_id)
                        ON DELETE CASCADE
                )
                """
            )

    def append_turn(
        self,
        conversation_id: str,
        *,
        user_id: str,
        user_content: str,
        assistant_content: str,
        sources: list[dict[str, Any]] | None = None,
        standalone_query: str | None = None,
    ) -> str:
        """Persist a user + assistant message pair, creating the conversation if new."""
        now = datetime.now(tz=UTC).isoformat()
        sources_serialized = json.dumps(sources or [], ensure_ascii=False)
        title = derive_conversation_title(user_content)

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT conversation_id, user_id, title FROM conversations WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()

            if existing is None:
                conn.execute(
                    """
                    INSERT INTO conversations (conversation_id, user_id, title, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (conversation_id, user_id, title, now, now),
                )
            else:
                if existing["user_id"] != user_id:
                    raise AuthenticationError(
                        f"Conversation {conversation_id} does not belong to user {user_id}."
                    )
                title = str(existing["title"])
                conn.execute(
                    "UPDATE conversations SET updated_at = ? WHERE conversation_id = ?",
                    (now, conversation_id),
                )

            conn.execute(
                """
                INSERT INTO messages (
                    conversation_id, role, content, sources_json, standalone_query, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (conversation_id, "user", user_content, "[]", None, now),
            )
            conn.execute(
                """
                INSERT INTO messages (
                    conversation_id, role, content, sources_json, standalone_query, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    conversation_id,
                    "assistant",
                    assistant_content,
                    sources_serialized,
                    standalone_query,
                    now,
                ),
            )

        return title

    def list_conversations(self, user_id: str, *, limit: int = 50) -> list[ConversationSummary]:
        """Return `user_id`'s saved conversations ordered most-recently-updated first."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    c.conversation_id,
                    c.title,
                    c.created_at,
                    c.updated_at,
                    COUNT(m.id) AS message_count
                FROM conversations c
                LEFT JOIN messages m ON m.conversation_id = c.conversation_id
                WHERE c.user_id = ?
                GROUP BY c.conversation_id
                ORDER BY c.updated_at DESC
                LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()

        return [
            ConversationSummary(
                conversation_id=str(row["conversation_id"]),
                title=str(row["title"]),
                message_count=int(row["message_count"]),
                created_at=datetime.fromisoformat(str(row["created_at"])),
                updated_at=datetime.fromisoformat(str(row["updated_at"])),
            )
            for row in rows
        ]

    def get_messages(self, conversation_id: str, user_id: str) -> list[dict[str, Any]]:
        """Load `conversation_id`'s messages in chronological order, if owned by `user_id`."""
        with self._connect() as conn:
            owner = conn.execute(
                "SELECT user_id FROM conversations WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()
            if owner is None or owner["user_id"] != user_id:
                return []

            rows = conn.execute(
                """
                SELECT role, content, sources_json, standalone_query
                FROM messages
                WHERE conversation_id = ?
                ORDER BY id ASC
                """,
                (conversation_id,),
            ).fetchall()

        loaded: list[dict[str, Any]] = []
        for row in rows:
            msg: dict[str, Any] = {
                "role": str(row["role"]),
                "content": str(row["content"]),
            }
            if row["role"] == "assistant":
                msg["sources"] = json.loads(str(row["sources_json"] or "[]"))
                if row["standalone_query"]:
                    msg["standalone_query"] = str(row["standalone_query"])
            loaded.append(msg)
        return loaded

    def delete_conversation(self, conversation_id: str, user_id: str) -> bool:
        """Delete a conversation and its messages if owned by `user_id`; True if removed."""
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM conversations WHERE conversation_id = ? AND user_id = ?",
                (conversation_id, user_id),
            )
        return cursor.rowcount > 0

    def clear_all(self) -> None:
        """Delete all saved conversations."""
        with self._connect() as conn:
            conn.execute("DELETE FROM conversations")
