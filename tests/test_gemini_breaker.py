"""Gemini (Vertex AI) circuit breaker, issue #90."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from google.genai import errors as genai_errors

import core.gemini_client as gemini_client
import core.provider_health as ph
from core.provider_health import GEMINI, ProviderUnavailable, classify_gemini


def _api_error(cls, code: int, message: str = "boom"):
    return cls(code, {"error": {"code": code, "message": message}})


def test_classify_gemini() -> None:
    assert classify_gemini(_api_error(genai_errors.ClientError, 429)) == "rate_limited"
    assert classify_gemini(_api_error(genai_errors.ClientError, 403)) == "auth_error"
    assert classify_gemini(_api_error(genai_errors.ClientError, 403, "Billing account disabled")) == "out_of_credit"
    assert classify_gemini(_api_error(genai_errors.ClientError, 400, "billing not enabled")) == "out_of_credit"
    assert classify_gemini(_api_error(genai_errors.ServerError, 503)) == "overloaded"


def test_classify_gemini_ignores_ordinary_errors() -> None:
    assert classify_gemini(_api_error(genai_errors.ClientError, 400, "invalid argument")) is None
    assert classify_gemini(_api_error(genai_errors.ClientError, 404)) is None
    assert classify_gemini(ValueError("x")) is None


def _fake_client(side_effect=None, text="ok"):
    client = MagicMock()
    client.models.generate_content = MagicMock(side_effect=side_effect, return_value=MagicMock(text=text))
    return client


def test_generate_trips_breaker_then_skips_network(monkeypatch) -> None:
    client = _fake_client(side_effect=_api_error(genai_errors.ClientError, 429))
    monkeypatch.setattr(gemini_client, "get_gemini_client", lambda project=None, location=None: client)

    with pytest.raises(ProviderUnavailable) as first:
        gemini_client.generate_gemini_text("m", "p")
    assert first.value.reason == "rate_limited"
    assert GEMINI.unavailable_reason() == "rate_limited"
    assert ph.ANTHROPIC.unavailable_reason() is None

    with pytest.raises(ProviderUnavailable):
        gemini_client.generate_gemini_text("m", "p")
    assert client.models.generate_content.call_count == 1


def test_non_outage_error_does_not_trip(monkeypatch) -> None:
    client = _fake_client(side_effect=ValueError("bad json"))
    monkeypatch.setattr(gemini_client, "get_gemini_client", lambda project=None, location=None: client)
    with pytest.raises(ValueError):
        gemini_client.generate_gemini_text("m", "p")
    assert GEMINI.unavailable_reason() is None


def test_search_translation_returns_none_when_open(monkeypatch) -> None:
    from core.translation_service import _translate_search_query_uncached

    client = _fake_client(side_effect=_api_error(genai_errors.ServerError, 503))
    monkeypatch.setattr(gemini_client, "get_gemini_client", lambda project=None, location=None: client)
    assert _translate_search_query_uncached("run", "en", "es") is None
    assert _translate_search_query_uncached("run", "en", "es") is None
    assert client.models.generate_content.call_count == 1


def test_gemini_autogen_skipped_when_open(monkeypatch) -> None:
    from core import verb_autogen

    client = _fake_client(side_effect=_api_error(genai_errors.ClientError, 429))
    monkeypatch.setattr(gemini_client, "get_gemini_client", lambda project=None, location=None: client)
    assert verb_autogen._generate_verb_gemini("es", "correr") is None
    assert verb_autogen._generate_verb_gemini("es", "correr") is None
    assert client.models.generate_content.call_count == 1


def test_status_doc_and_banner(monkeypatch, fake_db) -> None:
    client = _fake_client(side_effect=_api_error(genai_errors.ClientError, 429))
    monkeypatch.setattr(gemini_client, "get_gemini_client", lambda project=None, location=None: client)
    with pytest.raises(ProviderUnavailable):
        gemini_client.generate_gemini_text("m", "p")
    doc = fake_db.collection("provider_status").document("gemini").get().to_dict()
    assert doc["state"] == "open" and doc["reason"] == "rate_limited"
    banner = ph.admin_banner_text()
    assert banner and banner.startswith("Gemini unavailable since")
    assert "Claude unavailable" not in banner


def test_force_switch_is_per_provider(monkeypatch) -> None:
    monkeypatch.setenv("VB_FORCE_PROVIDER_DOWN", "gemini")
    assert GEMINI.unavailable_reason() == "out_of_credit"
    assert ph.ANTHROPIC.unavailable_reason() is None
    monkeypatch.setenv("VB_FORCE_PROVIDER_DOWN", "1")
    assert GEMINI.unavailable_reason() is None
    assert ph.ANTHROPIC.unavailable_reason() == "out_of_credit"
    monkeypatch.setenv("VB_FORCE_PROVIDER_DOWN", "all")
    assert GEMINI.unavailable_reason() is not None and ph.ANTHROPIC.unavailable_reason() is not None


def test_search_verb_queued_for_gemini_language_when_open(client, fake_db, monkeypatch) -> None:
    monkeypatch.setattr("app.routes.home.find_verb_by_search_extract", lambda lang, query: None)
    monkeypatch.setattr("app.routes.home._load_entries", lambda language: [])
    tasks: list[dict] = []

    async def _fake_autogen(**kwargs):
        tasks.append(kwargs)

    monkeypatch.setattr("app.routes.home.autogenerate_missing_verb", _fake_autogen)
    monkeypatch.setattr("app.routes.home.autogen_rate_limited", lambda ip: False)
    monkeypatch.setenv("VB_FORCE_PROVIDER_DOWN", "gemini")

    response = client.get("/search_verb?language=es&q=correr", follow_redirects=False)
    location = response.headers["location"]
    assert "queued=1" in location and "generating=1" not in location
    assert tasks == []
    signals = [d.to_dict() for d in fake_db.collection("demand_signal").stream()]
    assert signals and signals[0]["provider_unavailable"] is True


def test_demand_signal_not_flagged_for_non_autogen_language(client, fake_db, monkeypatch) -> None:
    monkeypatch.setattr("app.routes.home.find_verb_by_search_extract", lambda lang, query: None)
    monkeypatch.setattr("app.routes.home._load_entries", lambda language: [])
    monkeypatch.setenv("VB_FORCE_PROVIDER_DOWN", "gemini")
    client.get("/search_verb?language=he&q=לרוץ", follow_redirects=False)
    signals = [d.to_dict() for d in fake_db.collection("demand_signal").stream()]
    assert signals and not signals[0].get("provider_unavailable")
