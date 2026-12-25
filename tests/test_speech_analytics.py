"""Issue #167: speech_supported / speech_started / speech_answered session flags."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from core.admin_feedback_service import _ENGAGEMENT_FLAGS
from core.analytics import session_tracker

DATE = "2026-12-20"
PATH = f"analytics_sessions/{DATE}_fp1"
EVENTS = ["speech_supported", "speech_started", "speech_answered", "say_started", "say_matched"]


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.mark.parametrize("event", EVENTS)
def test_flag_is_set_once_and_never_creates_a_stub(fake_db, event) -> None:
    session_tracker._record_session_flag("nobody", DATE, event)
    assert f"analytics_sessions/{DATE}_nobody" not in fake_db._docs

    fake_db._docs[PATH] = {"sid": "fp1"}
    session_tracker._record_session_flag("fp1", DATE, event)
    session_tracker._record_session_flag("fp1", DATE, event)
    assert fake_db._docs[PATH] == {"sid": "fp1", event: True}


def test_flags_are_independent(fake_db) -> None:
    fake_db._docs[PATH] = {"sid": "fp1"}
    session_tracker._record_session_flag("fp1", DATE, "speech_started")
    assert fake_db._docs[PATH] == {"sid": "fp1", "speech_started": True}


@pytest.mark.parametrize("event", EVENTS)
def test_endpoint_routes_event_to_the_session_flag_recorder(client: TestClient, event) -> None:
    with patch("app.routes.api_analytics.record_test_card_event", new_callable=AsyncMock) as rec:
        resp = client.post("/api/analytics/practice_event", json={"event": event})
    assert resp.status_code == 200 and resp.json() == {"ok": True}
    rec.assert_awaited_once()
    assert rec.await_args is not None
    assert rec.await_args.args[2] == event


def test_endpoint_still_rejects_unknown_events(client: TestClient) -> None:
    with patch("app.routes.api_analytics.record_test_card_event", new_callable=AsyncMock) as rec:
        resp = client.post("/api/analytics/practice_event", json={"event": "speech_bogus"})
    assert resp.status_code != 200 or resp.json() != {"ok": True}
    rec.assert_not_awaited()


def test_engagement_flags_list_speech_flags() -> None:
    for event in EVENTS:
        assert event in _ENGAGEMENT_FLAGS
