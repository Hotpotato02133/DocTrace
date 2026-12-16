"""Tests for demo-only behavior: guest accounts and the shared daily question budget."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from app.core.exceptions import RateLimitExceededError
from app.core.security import SessionRateLimiter
from tests.test_api import _build_services, client_factory  # noqa: F401


def _demo_services(tmp_path: Path, *, demo_mode: bool):
    services, _ = _build_services(tmp_path)
    return replace(services, cfg=services.cfg.model_copy(update={"demo_mode": demo_mode}))


class TestGuestAccounts:
    def test_each_guest_gets_a_private_account(
        self, tmp_path: Path, client_factory  # noqa: F811
    ) -> None:
        client = client_factory(_demo_services(tmp_path, demo_mode=True), signup=False)
        assert client.get("/api/health").json()["demo_mode"] is True

        first = client.post("/api/auth/guest").json()
        assert client.get("/api/auth/me").json()["id"] == first["id"]
        client.post("/api/documents", files=[("files", ("a.txt", b"Guest text.", "text/plain"))])

        client.cookies.clear()
        assert client.post("/api/auth/guest").json()["id"] != first["id"]
        assert client.get("/api/documents").json()["documents"] == []

    def test_guests_are_refused_outside_demo_mode(
        self, tmp_path: Path, client_factory  # noqa: F811
    ) -> None:
        client = client_factory(_demo_services(tmp_path, demo_mode=False), signup=False)
        assert client.post("/api/auth/guest").status_code == 404
        assert client.get("/api/auth/me").status_code == 401


class TestDailyQueryBudget:
    def test_budget_is_shared_and_recovers_after_a_day(self) -> None:
        now = [0.0]
        limiter = SessionRateLimiter(daily_queries=2, clock=lambda: now[0])
        limiter.check_daily_query_budget()
        now[0] = 3600.0  # Far outside the per-minute window; must still count
        limiter.check_daily_query_budget()
        with pytest.raises(RateLimitExceededError) as exc_info:
            limiter.check_daily_query_budget()
        assert "daily" in exc_info.value.user_message

        now[0] = 86_401.0
        limiter.check_daily_query_budget()

    def test_zero_means_unlimited(self) -> None:
        limiter = SessionRateLimiter(daily_queries=0)
        for _ in range(500):
            limiter.check_daily_query_budget()
