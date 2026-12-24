"""Issue #130: the speech PoC page exists only when SPEECH_POC_ENABLED is true."""

from __future__ import annotations

from dataclasses import replace

from fastapi.testclient import TestClient

from core.settings import load_settings


def test_poc_is_404_by_default(client: TestClient) -> None:
    assert client.get("/poc/speech").status_code == 404
    assert client.get("/poc/speech.js").status_code == 404


def test_poc_files_not_reachable_through_static(client: TestClient, monkeypatch) -> None:
    on = replace(load_settings(), speech_poc_enabled=True)
    monkeypatch.setattr("app.routes.speech_poc.load_settings", lambda: on)
    assert client.get("/static/speech_poc.html").status_code == 404
    assert client.get("/static/speech_poc.js").status_code == 404


def test_poc_served_noindex_when_enabled(client: TestClient, monkeypatch) -> None:
    on = replace(load_settings(), speech_poc_enabled=True)
    monkeypatch.setattr("app.routes.speech_poc.load_settings", lambda: on)
    resp = client.get("/poc/speech")
    assert resp.status_code == 200
    assert "noindex" in resp.headers["x-robots-tag"]
    assert "/poc/speech.js" in resp.text
    assert client.get("/poc/speech.js").status_code == 200


def test_terms_date_has_hidden_tap_entry(client: TestClient) -> None:
    html = client.get("/terms").text
    assert 'id="terms-date"' in html
    assert "/poc/speech" in html


def test_robots_disallows_poc_in_prod(client: TestClient, monkeypatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "prod")
    assert "Disallow: /poc\n" in client.get("/robots.txt").text
