"""Persistent SQLite user accounts and session tokens for DocTrace authentication."""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Iterator
from uuid import uuid4

import bcrypt
from pydantic import BaseModel, ConfigDict

from app.config import settings
from app.core.exceptions import AuthenticationError, DuplicateUserError
from app.core.logging_config import get_logger

logger = get_logger("core.auth_store")


class UserRecord(BaseModel):
    """A registered DocTrace user (never carries the password hash)."""

    model_config = ConfigDict(extra="forbid")

    id: str
    email: str
    display_name: str
    created_at: datetime


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class AuthStore:
    """SQLite-backed store for user accounts and opaque session tokens."""

    def __init__(self, *, db_path: Path | None = None) -> None:
        self.db_path: Path = db_path or (settings.resolved_data_dir / "auth.db")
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
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    display_name TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS auth_sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                )
                """
            )

    @staticmethod
    def _row_to_user(row: sqlite3.Row) -> UserRecord:
        return UserRecord(
            id=str(row["id"]),
            email=str(row["email"]),
            display_name=str(row["display_name"]),
            created_at=datetime.fromisoformat(str(row["created_at"])),
        )

    def create_user(self, email: str, password: str, display_name: str) -> UserRecord:
        """Register a new user; raises `DuplicateUserError` if the email is taken."""
        normalized_email = email.strip().lower()
        password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        user_id = uuid4().hex
        now = datetime.now(tz=UTC).isoformat()

        try:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO users (id, email, password_hash, display_name, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (user_id, normalized_email, password_hash, display_name.strip(), now),
                )
        except sqlite3.IntegrityError as exc:
            raise DuplicateUserError(f"Email already registered: {normalized_email}") from exc

        return UserRecord(
            id=user_id,
            email=normalized_email,
            display_name=display_name.strip(),
            created_at=datetime.fromisoformat(now),
        )

    def verify_password(self, email: str, password: str) -> UserRecord | None:
        """Return the matching `UserRecord` if `email`/`password` are correct, else `None`."""
        normalized_email = email.strip().lower()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE email = ?",
                (normalized_email,),
            ).fetchone()

        if row is None:
            return None
        if not bcrypt.checkpw(password.encode("utf-8"), str(row["password_hash"]).encode("utf-8")):
            return None
        return self._row_to_user(row)

    def create_session(self, user_id: str, *, ttl_seconds: int) -> str:
        """Mint a new opaque session token for `user_id`; returns the raw token."""
        raw_token = secrets.token_urlsafe(32)
        now = datetime.now(tz=UTC)
        expires_at = now + timedelta(seconds=ttl_seconds)

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO auth_sessions (token_hash, user_id, created_at, expires_at)
                VALUES (?, ?, ?, ?)
                """,
                (_hash_token(raw_token), user_id, now.isoformat(), expires_at.isoformat()),
            )

        return raw_token

    def get_user_by_session(self, raw_token: str) -> UserRecord | None:
        """Resolve a raw session token to its owning user, or `None` if invalid/expired."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT u.*, s.expires_at AS session_expires_at FROM auth_sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token_hash = ?
                """,
                (_hash_token(raw_token),),
            ).fetchone()

        if row is None:
            return None
        expires_at = datetime.fromisoformat(str(row["session_expires_at"]))
        if expires_at < datetime.now(tz=UTC):
            self.delete_session(raw_token)
            return None

        return self._row_to_user(row)

    def delete_session(self, raw_token: str) -> None:
        """Revoke a session token (logout)."""
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM auth_sessions WHERE token_hash = ?",
                (_hash_token(raw_token),),
            )

    def require_user_by_session(self, raw_token: str | None) -> UserRecord:
        """Resolve a session token to a user, raising `AuthenticationError` if invalid."""
        user = self.get_user_by_session(raw_token) if raw_token else None
        if user is None:
            raise AuthenticationError("Missing, invalid, or expired session token.")
        return user
