"""Issue #167: say-it-aloud check settings, availability helper and what /learn renders."""

from __future__ import annotations

import pytest

from core.fill_practice_service import speech_practice_available
from core.models import Board, VerbEntry
from core.render import render_board_html
from core.settings import load_settings
from tests.test_fill_practice import _es_verb


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("SPEECH_PRACTICE_ENABLED", raising=False)
    monkeypatch.delenv("SPEECH_PRACTICE_LANGUAGES", raising=False)


def _render(verb: VerbEntry, language: str = "es", **kwargs) -> str:
    board = Board(language=language, verb=verb, voice_key="female", voice_label="F", sections=[])
    return render_board_html(board, ui_lang="en", **kwargs)


# ---- settings -------------------------------------------------------------------------------


def test_defaults_off_with_proof_of_concept_languages():
    settings = load_settings()
    assert settings.speech_practice_enabled is False
    assert settings.speech_practice_languages == ("en", "es", "it", "ru", "he", "tr")
    assert "fr" not in settings.speech_practice_languages
    assert "pt" not in settings.speech_practice_languages


@pytest.mark.parametrize("raw", ["1", "true", "TRUE", "yes", "on"])
def test_enabled_parsing_truthy(monkeypatch, raw):
    monkeypatch.setenv("SPEECH_PRACTICE_ENABLED", raw)
    assert load_settings().speech_practice_enabled is True


@pytest.mark.parametrize("raw", ["0", "false", "no", "off", "", "maybe"])
def test_enabled_parsing_falsy(monkeypatch, raw):
    monkeypatch.setenv("SPEECH_PRACTICE_ENABLED", raw)
    assert load_settings().speech_practice_enabled is False


def test_languages_parsing_lowercases_trims_and_drops_unknown(monkeypatch):
    monkeypatch.setenv("SPEECH_PRACTICE_LANGUAGES", " ES , It,xx,,fr")
    assert load_settings().speech_practice_languages == ("es", "it", "fr")


def test_empty_languages_falls_back_to_default(monkeypatch):
    # Note: a whitespace-only value ("  ") yields () and silently disables the feature (same in the sibling parsers).
    monkeypatch.setenv("SPEECH_PRACTICE_LANGUAGES", "")
    assert load_settings().speech_practice_languages == ("en", "es", "it", "ru", "he", "tr")


# ---- speech_practice_available ----------------------------------------------------------------


def test_available_needs_flag_and_allowed_language(monkeypatch):
    assert speech_practice_available("es") is False  # flag off
    monkeypatch.setenv("SPEECH_PRACTICE_ENABLED", "true")
    assert speech_practice_available("es") is True
    assert speech_practice_available("fr") is False
    assert speech_practice_available("pt") is False
    assert speech_practice_available("zz") is False


def test_available_respects_custom_language_list(monkeypatch):
    monkeypatch.setenv("SPEECH_PRACTICE_ENABLED", "true")
    monkeypatch.setenv("SPEECH_PRACTICE_LANGUAGES", "fr")
    assert speech_practice_available("fr") is True
    assert speech_practice_available("es") is False


# ---- rendered /learn HTML ---------------------------------------------------------------------


def test_flag_on_toggle_has_data_speech_and_script_loads_before_fill_inline(monkeypatch):
    monkeypatch.setenv("SPEECH_PRACTICE_ENABLED", "true")
    html = _render(_es_verb())
    toggle_tag = html.split("id='fill-toggle'", 1)[1].split(">", 1)[0]
    assert "data-speech='1'" in toggle_tag
    assert "/static/speech_fill.js" in html
    assert html.index("fill_grade.js") < html.index("speech_fill.js") < html.index("fill_inline.js")
    assert "Say the verb" in html  # the mic label ships in the UI strings JSON
    assert "id='say-toggle'" in html and "id='say-banner'" in html


def test_flag_off_renders_neither(monkeypatch):
    html = _render(_es_verb())
    assert "data-speech" not in html and "speech_fill.js" not in html
    assert "say-toggle" not in html and "say-banner" not in html
    assert "id='fill-toggle'" in html  # fill mode itself is unaffected


def test_language_not_allowed_renders_neither(monkeypatch):
    monkeypatch.setenv("SPEECH_PRACTICE_ENABLED", "true")
    html = _render(_es_verb(), language="fr")
    assert "data-speech" not in html and "speech_fill.js" not in html
    assert "say-toggle" not in html


def test_candidate_preview_gets_neither(monkeypatch):
    monkeypatch.setenv("SPEECH_PRACTICE_ENABLED", "true")
    html = _render(_es_verb(), candidate_verb_id="es_abrir")
    assert "data-speech" not in html and "speech_fill.js" not in html


def test_no_fill_toggle_means_no_speech(monkeypatch):
    monkeypatch.setenv("SPEECH_PRACTICE_ENABLED", "true")
    monkeypatch.setenv("FILL_PRACTICE_ENABLED", "false")
    html = _render(_es_verb())
    assert "data-speech" not in html and "speech_fill.js" not in html


def test_data_speech_coexists_with_the_sign_in_gate_attribute(monkeypatch):
    from dataclasses import replace

    from core import render

    monkeypatch.setenv("SPEECH_PRACTICE_ENABLED", "true")
    gated = replace(load_settings(), fill_requires_sign_in=True)
    monkeypatch.setattr(render, "load_settings", lambda: gated)
    toggle_tag = _render(_es_verb()).split("id='fill-toggle'", 1)[1].split(">", 1)[0]
    assert "data-fill-gate='1'" in toggle_tag and "data-speech='1'" in toggle_tag


def test_speech_strings_exist_in_every_ui_locale():
    from core.i18n import get_strings

    keys = [
        "board.speech_mic",
        "board.speech_listening",
        "board.say_toggle",
        "board.say_banner",
        "board.say_mic",
        "board.say_matched",
        "board.say_not_matched",
        "board.speech_heard",
        "board.speech_retry",
        "board.speech_denied",
        "board.speech_offline",
        "board.speech_note",
        "board.speech_unavailable",
        "board.speech_not_matched",
    ]
    for locale in ("en", "ru", "he", "es"):
        strings = get_strings(locale)
        missing = [k for k in keys if k not in strings]
        assert not missing, (locale, missing)
