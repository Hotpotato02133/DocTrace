"""Regression tests: per-user document privacy, static file safety, and login throttling."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.main import app, resolve_spa_file
from app.ingestion.pipeline import DocumentRegistry
from tests.test_api import _build_services, _parse_sse, client_factory  # noqa: F401

SECRET = b"Project falcon budget is 42 dollars."


def _signup(client: TestClient, email: str) -> None:
    response = client.post(
        "/api/auth/signup",
        json={"email": email, "password": "correct-password", "display_name": email},
    )
    assert response.status_code == 200, response.text


def _upload(client: TestClient, name: str, content: bytes) -> dict:
    response = client.post("/api/documents", files=[("files", (name, content, "text/plain"))])
    assert response.status_code == 200
    return response.json()["items"][0]


def _doc_names(client: TestClient) -> list[str]:
    return [d["filename"] for d in client.get("/api/documents").json()["documents"]]


class TestPerUserDocumentIsolation:
    @pytest.fixture
    def two_users(self, tmp_path: Path, client_factory):  # noqa: F811
        services, _ = _build_services(
            tmp_path, deltas=["The budget is 42 dollars [Source: secret.txt, p. 1]."]
        )
        alice = client_factory(services, signup=False)
        bob = TestClient(app)
        _signup(alice, "alice@example.com")
        _signup(bob, "bob@example.com")
        yield alice, bob
        bob.close()

    def test_other_user_cannot_list_delete_or_clear(self, two_users) -> None:
        alice, bob = two_users
        doc_id = _upload(alice, "secret.txt", SECRET)["result"]["doc_id"]

        listing = bob.get("/api/documents").json()
        assert listing["documents"] == []
        assert listing["total_size_bytes"] == 0

        assert bob.delete(f"/api/documents/{doc_id}").json()["deleted"] is False
        bob.delete("/api/documents")
        assert _doc_names(alice) == ["secret.txt"]
        assert self._ask(alice)["is_refusal"] is False

    @staticmethod
    def _ask(client: TestClient, doc_ids: list[str] | None = None) -> dict:
        response = client.post(
            "/api/chat/stream",
            json={
                "question": "What is the project falcon budget?",
                "conversation_id": f"conv-{id(client)}",
                "doc_ids": doc_ids,
            },
        )
        event, data = _parse_sse(response.text)[-1]
        assert event == "done", data
        return data

    def test_chat_never_retrieves_another_users_documents(self, two_users) -> None:
        alice, bob = two_users
        doc_id = _upload(alice, "secret.txt", SECRET)["result"]["doc_id"]

        assert [s["filename"] for s in self._ask(alice)["verified_sources"]] == ["secret.txt"]
        for scope in (None, [doc_id]):  # naming the document explicitly must not help
            answer = self._ask(bob, scope)
            assert answer["is_refusal"] is True
            assert answer["verified_sources"] == []

    def test_same_file_is_independent_per_user(self, two_users) -> None:
        alice, bob = two_users
        assert _upload(alice, "secret.txt", SECRET)["status"] == "ingested"
        # "duplicate" here would reveal that someone else already has the file
        second = _upload(bob, "mine.txt", SECRET)
        assert second["status"] == "ingested"
        assert _doc_names(bob) == ["mine.txt"]

        assert bob.delete(f"/api/documents/{second['result']['doc_id']}").json()["deleted"] is True
        assert _doc_names(alice) == ["secret.txt"]
        assert self._ask(alice)["is_refusal"] is False


def test_legacy_registry_is_migrated_without_exposing_documents(tmp_path: Path) -> None:
    db_path = tmp_path / "doc_registry.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        """CREATE TABLE documents (doc_id TEXT PRIMARY KEY, filename TEXT NOT NULL,
        extension TEXT NOT NULL, mime_type TEXT NOT NULL, size_bytes INTEGER NOT NULL,
        page_count INTEGER NOT NULL, chunk_count INTEGER NOT NULL, ingested_at TEXT NOT NULL)"""
    )
    conn.execute(
        "INSERT INTO documents VALUES ('abc', 'old.txt', '.txt', 'text/plain', 5, 1, 1, "
        "'2026-12-11T00:00:00+00:00')"
    )
    conn.commit()
    conn.close()

    for _ in range(2):  # reopening must not migrate again
        registry = DocumentRegistry(db_path=db_path)
        assert registry.count_all() == 1
        assert registry.list_documents(owner_id="some-user") == []
        assert [d.filename for d in registry.list_documents()] == ["old.txt"]


class TestStaticFileRoute:
    def test_only_serves_files_inside_dist(self, tmp_path: Path) -> None:
        dist = tmp_path / "frontend" / "dist"
        dist.mkdir(parents=True)
        index = dist / "index.html"
        index.write_text("index")
        logo = dist / "logo.png"
        logo.write_text("logo")
        secret = tmp_path / ".env"
        secret.write_text("KEY=secret")
        sibling = tmp_path / "frontend" / "dist-private"
        sibling.mkdir()
        (sibling / "x.txt").write_text("private")

        assert resolve_spa_file(dist, "logo.png") == logo.resolve()
        for path in (
            "",
            "some/client/route",
            "../../.env",
            "..\\..\\.env",
            "../dist-private/x.txt",
            str(secret),
            secret.as_posix(),
            "bad\x00path",
        ):
            assert resolve_spa_file(dist, path) == index.resolve(), path


class TestLoginThrottling:
    def test_repeated_logins_for_one_email_are_limited(
        self, tmp_path: Path, client_factory  # noqa: F811
    ) -> None:
        services, _ = _build_services(tmp_path)
        client = client_factory(services)
        payload = {"email": "tester@example.com", "password": "wrong"}

        limit = services.cfg.rate_limit_logins_per_minute
        statuses = [client.post("/api/auth/login", json=payload).status_code for _ in range(limit)]
        assert set(statuses) == {401}
        # Changing the case or padding must not open a fresh bucket
        payload["email"] = " TESTER@example.com"
        assert client.post("/api/auth/login", json=payload).status_code == 429

    def test_one_address_cannot_rotate_through_emails(
        self, tmp_path: Path, client_factory  # noqa: F811
    ) -> None:
        services, _ = _build_services(tmp_path)
        client = client_factory(services, signup=False)
        limit = services.cfg.rate_limit_auth_per_address_per_minute
        for i in range(limit):
            client.post("/api/auth/login", json={"email": f"u{i}@example.com", "password": "x"})
        response = client.post(
            "/api/auth/signup",
            json={"email": "new@example.com", "password": "long-enough", "display_name": "N"},
        )
        assert response.status_code == 429
