"""Integration tests for signup/login/logout and per-user access control.

Reuses the `_build_services`/`client_factory` fixtures from `tests/test_api.py`
(same `dependency_overrides` pattern), but with `signup=False` where a test
wants to control its own account creation.
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from tests.test_api import _build_services, client_factory  # noqa: F401 - fixture re-export


class TestSignupAndLogin:
    def test_signup_creates_session_and_me_reflects_user(
        self, tmp_path: Path, client_factory
    ) -> None:
        services, _ = _build_services(tmp_path)
        client = client_factory(services, signup=False)

        response = client.post(
            "/api/auth/signup",
            json={"email": "alice@example.com", "password": "correct-password", "display_name": "Alice"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["email"] == "alice@example.com"
        assert body["display_name"] == "Alice"
        assert "doctrace_auth" in response.cookies

        me = client.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json()["email"] == "alice@example.com"

    def test_duplicate_email_signup_is_rejected(self, tmp_path: Path, client_factory) -> None:
        services, _ = _build_services(tmp_path)
        client = client_factory(services, signup=False)
        payload = {"email": "bob@example.com", "password": "correct-password", "display_name": "Bob"}

        assert client.post("/api/auth/signup", json=payload).status_code == 200
        dup = client.post("/api/auth/signup", json=payload)
        assert dup.status_code == 409

    def test_login_succeeds_with_correct_password(self, tmp_path: Path, client_factory) -> None:
        services, _ = _build_services(tmp_path)
        client = client_factory(services, signup=False)
        client.post(
            "/api/auth/signup",
            json={"email": "carol@example.com", "password": "correct-password", "display_name": "Carol"},
        )
        client.cookies.clear()

        response = client.post(
            "/api/auth/login",
            json={"email": "carol@example.com", "password": "correct-password"},
        )
        assert response.status_code == 200
        assert response.json()["email"] == "carol@example.com"

    def test_login_rejects_wrong_password(self, tmp_path: Path, client_factory) -> None:
        services, _ = _build_services(tmp_path)
        client = client_factory(services, signup=False)
        client.post(
            "/api/auth/signup",
            json={"email": "dave@example.com", "password": "correct-password", "display_name": "Dave"},
        )
        client.cookies.clear()

        response = client.post(
            "/api/auth/login",
            json={"email": "dave@example.com", "password": "wrong-password"},
        )
        assert response.status_code == 401

    def test_login_rejects_unknown_email(self, tmp_path: Path, client_factory) -> None:
        services, _ = _build_services(tmp_path)
        client = client_factory(services, signup=False)

        response = client.post(
            "/api/auth/login",
            json={"email": "nobody@example.com", "password": "whatever123"},
        )
        assert response.status_code == 401

    def test_logout_ends_the_session(self, tmp_path: Path, client_factory) -> None:
        services, _ = _build_services(tmp_path)
        client = client_factory(services)  # signed up by default

        assert client.get("/api/auth/me").status_code == 200
        logout = client.post("/api/auth/logout")
        assert logout.status_code == 200
        assert logout.json()["deleted"] is True
        assert client.get("/api/auth/me").status_code == 401


class TestProtectedRoutesRequireAuth:
    def test_protected_routes_401_without_a_session(self, tmp_path: Path, client_factory) -> None:
        services, _ = _build_services(tmp_path)
        client = client_factory(services, signup=False)

        assert client.get("/api/documents").status_code == 401
        assert client.get("/api/conversations").status_code == 401
        assert (
            client.post(
                "/api/chat/stream",
                json={"question": "Hello?", "conversation_id": "conv-anon"},
            ).status_code
            == 401
        )

    def test_health_is_public(self, tmp_path: Path, client_factory) -> None:
        services, _ = _build_services(tmp_path)
        client = client_factory(services, signup=False)
        assert client.get("/api/health").status_code == 200


class TestPerUserConversationIsolation:
    @staticmethod
    def _signup(client: TestClient, email: str, display_name: str) -> None:
        response = client.post(
            "/api/auth/signup",
            json={"email": email, "password": "correct-password", "display_name": display_name},
        )
        assert response.status_code == 200

    def test_each_user_sees_only_their_own_conversations(
        self, tmp_path: Path, client_factory
    ) -> None:
        services, _ = _build_services(tmp_path)
        # `client_factory` wires `get_services` into `app.dependency_overrides` and
        # tears it down afterward; a second `TestClient(app)` reuses that same
        # override (it's app-global) to act as an independent second user.
        client_a = client_factory(services, signup=False)
        self._signup(client_a, "usera@example.com", "User A")
        from app.api.main import app

        client_b = TestClient(app)
        self._signup(client_b, "userb@example.com", "User B")

        client_a.post(
            "/api/chat/stream",
            json={"question": "What is in my documents?", "conversation_id": "conv-a"},
        )
        client_b.post(
            "/api/chat/stream",
            json={"question": "What is in my documents?", "conversation_id": "conv-b"},
        )

        convs_a = client_a.get("/api/conversations").json()["conversations"]
        convs_b = client_b.get("/api/conversations").json()["conversations"]
        assert [c["conversation_id"] for c in convs_a] == ["conv-a"]
        assert [c["conversation_id"] for c in convs_b] == ["conv-b"]

        # User B cannot read or delete User A's conversation
        assert client_b.get("/api/conversations/conv-a").json()["messages"] == []
        assert client_b.delete("/api/conversations/conv-a").json()["deleted"] is False
        # ...but User A still can
        assert client_a.delete("/api/conversations/conv-a").json()["deleted"] is True

        client_b.close()
