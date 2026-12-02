"""One wording per sign-in action across the surfaces (issue #150)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

I18N = Path(__file__).resolve().parent.parent / "app" / "i18n"


def _strings(language: str) -> dict:
    return json.loads((I18N / f"{language}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("language", ["en", "ru", "he", "es"])
def test_google_button_wording_is_identical_on_every_surface(language: str) -> None:
    strings = _strings(language)
    assert strings["practice.gate_cta"] == strings["signin.button"] == strings["board.fill_gate_btn"]


def test_english_header_button_says_sign_in() -> None:
    strings = _strings("en")
    assert strings["auth.login"] == "Sign in"
    assert strings["auth.logout"] == "Sign out"


@pytest.mark.parametrize("language", ["en", "ru", "he", "es"])
def test_gate_body_says_browsing_stays_free(language: str) -> None:
    body = _strings(language)["practice.gate_body"]
    english_marker = "free without an account"
    marker = {
        "en": english_marker,
        "ru": "бесплатными без аккаунта",
        "he": "חינמיים גם בלי חשבון",
        "es": "gratuitos sin cuenta",
    }
    assert marker[language] in body
