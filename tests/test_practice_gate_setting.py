"""Issue #165: the practice Start sign-in gate is off by default; PRACTICE_REQUIRES_SIGN_IN restores it."""

from __future__ import annotations

from dataclasses import replace

from fastapi.testclient import TestClient

from core.settings import load_settings

FLAG = "window.VB_PRACTICE_REQUIRES_SIGN_IN = "


def test_gate_is_off_by_default(client: TestClient) -> None:
    html = client.get("/verbs?language=es&ui_language=en").text
    assert f"{FLAG}false;" in html


def test_setting_true_renders_the_gate_flag(client: TestClient, monkeypatch) -> None:
    gated = replace(load_settings(), practice_requires_sign_in=True)
    monkeypatch.setattr("app.routes.verbs.load_settings", lambda: gated)
    html = client.get("/verbs?language=es&ui_language=en").text
    assert f"{FLAG}true;" in html
