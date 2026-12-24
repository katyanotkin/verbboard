"""Say-it-aloud on the inline fill mode (issue #167) with a stubbed window.SpeechRecognition.

Same harness as tests/e2e/test_fill_inline.py: the real /learn route with a small tagged Spanish verb,
Firebase stubbed, and the server-side SPEECH_PRACTICE_ENABLED switch turned on through the environment.
"""

from __future__ import annotations

import json
import os

import pytest

import app.routes.learn as learn_route
import core.render as render_module
from tests.e2e.test_fill_inline import _CONFIG_STUB, _FAKE_USER, _FIREBASE_STUB
from tests.test_fill_practice import _es_verb

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        bool(os.getenv("E2E_BASE_URL")),
        reason="stubs the in-process server (verb lookup / page data); not valid against a deployed URL",
    ),
]

# Each start() consumes the next plan entry (the last one repeats):
#   {"say": "text"}  result then end      {"silent": true}  end with no result
#   {"error": code}  error then end       {"hang": true}    nothing until stop()/abort()
_SPEECH_STUB = """
window.__speechPlan = [];
window.__speech = { starts: 0, stops: 0, aborts: 0, langs: [] };
window.SpeechRecognition = function () {
  var rec = this;
  rec.start = function () {
    window.__speech.starts += 1;
    window.__speech.langs.push(rec.lang);
    var plan = window.__speechPlan.length > 1 ? window.__speechPlan.shift() : (window.__speechPlan[0] || { silent: true });
    rec.__plan = plan;
    if (plan.hang) return;
    setTimeout(function () {
      if (plan.error) rec.onerror({ error: plan.error });
      else if (plan.say !== undefined) {
        rec.onresult({ results: [[{ transcript: plan.say, confidence: 0.9 }]] });
      }
      rec.onend();
    }, 30);
  };
  rec.stop = function () {
    window.__speech.stops += 1;
    if (rec.__plan && rec.__plan.hang && rec.__plan.say !== undefined) {
      rec.onresult({ results: [[{ transcript: rec.__plan.say, confidence: 0.9 }]] });
    }
    rec.onend();
  };
  rec.abort = function () {
    window.__speech.aborts += 1;
    rec.onerror({ error: 'aborted' });
    rec.onend();
  };
};
"""


@pytest.fixture(autouse=True)
def speech_on(monkeypatch):
    async def _noop(*args, **kwargs):
        return None

    monkeypatch.setenv("SPEECH_PRACTICE_ENABLED", "true")
    monkeypatch.setattr(learn_route, "load_entry_by_id", lambda **kwargs: _es_verb())
    monkeypatch.setattr(learn_route, "prewarm_verb_audio_keys", _noop)
    monkeypatch.setattr(learn_route, "confirmed_form_keys", lambda *a, **k: set())
    monkeypatch.setattr(render_module, "confirmed_form_keys", lambda *a, **k: set())


def _open(browser, base, *, plan=None, stub=True):
    ctx = browser.new_context()
    beacons: list[str] = []

    def _analytics(route):
        if "practice_event" in route.request.url:
            beacons.append(route.request.post_data or "")
        route.fulfill(status=204)

    ctx.route("**/api/analytics/**", _analytics)
    ctx.route("**/api/progress/**", lambda r: r.fulfill(status=200, content_type="application/json", body="{}"))
    ctx.route("**/audio/**", lambda r: r.fulfill(status=200, content_type="audio/mpeg", body=b""))
    page = ctx.new_page()
    page.set_default_timeout(30_000)
    page.route("https://www.gstatic.com/firebasejs/**", lambda r: r.abort())
    page.add_init_script(_CONFIG_STUB)
    page.add_init_script(_FIREBASE_STUB.replace("__USER__", _FAKE_USER))
    if not stub:
        # Chromium ships a real webkitSpeechRecognition; remove both so the page sees an unsupported browser.
        page.add_init_script("delete window.SpeechRecognition; delete window.webkitSpeechRecognition;")
    if stub:
        page.add_init_script("delete window.webkitSpeechRecognition;")
        page.add_init_script(_SPEECH_STUB)
        page.add_init_script(f"window.__speechPlan = {json.dumps(plan or [{'silent': True}])};")
    page.goto(f"{base}/learn?language=es&verb_id=es_abrir&ui_language=en&mode=fill")
    page.wait_for_selector("#fill-toggle:not([hidden])")
    page.wait_for_function("window.VerbBoardAuth && typeof window.VerbBoardAuth.ready === 'function'")
    page.wait_for_selector(".fill-inline-input")
    return ctx, page, beacons


def _row(page, n):
    return page.locator("tr.fill-row").nth(n)


def _count(beacons, event):
    return sum(1 for b in beacons if f'"{event}"' in b)


def test_mic_buttons_present_in_fill_mode_with_recognizer_and_beacon_supported(browser, live_server_url):
    ctx, page, beacons = _open(browser, live_server_url)
    try:
        assert page.locator("#fill-toggle").get_attribute("data-speech") == "1"
        assert page.locator(".fill-mic-btn").count() == 3
        assert _row(page, 0).locator(".fill-mic-btn").is_visible()
        assert _row(page, 0).locator(".fill-mic-btn").get_attribute("aria-pressed") == "false"
        page.wait_for_timeout(200)
        assert _count(beacons, "speech_supported") == 1  # once, not once per row
        assert _count(beacons, "speech_started") == 0
    finally:
        ctx.close()


def test_no_mic_when_the_browser_has_no_recognizer(browser, live_server_url):
    ctx, page, beacons = _open(browser, live_server_url, stub=False)
    try:
        assert page.locator(".fill-inline-input").count() == 3
        assert page.locator(".fill-mic-btn").count() == 0
        assert page.locator(".fill-speech-note").count() == 0
        page.wait_for_timeout(200)
        assert _count(beacons, "speech_supported") == 0
    finally:
        ctx.close()


def test_correct_spoken_word_fills_grades_and_beacons_once(browser, live_server_url):
    ctx, page, beacons = _open(browser, live_server_url, plan=[{"say": "abrió"}, {"say": "abrimos"}])
    try:
        _row(page, 0).locator(".fill-mic-btn").click()
        _row(page, 0).locator(".fill-feedback--correct").wait_for(state="visible")
        assert _row(page, 0).locator("mark.fill-answer--correct").inner_text() == "abrió"
        assert page.evaluate("window.__speech.langs") == ["es-ES"]
        # A second spoken answer on another row must not repeat the once-per-page beacons.
        _row(page, 1).locator(".fill-mic-btn").click()
        _row(page, 1).locator(".fill-feedback--correct").wait_for(state="visible")
        page.wait_for_timeout(200)
        assert _count(beacons, "speech_started") == 1
        assert _count(beacons, "speech_answered") == 1
        recent = json.loads(page.evaluate("localStorage.getItem('fill_recent:es')"))
        assert len(recent) == 2 and recent[0]["ok"] is True
    finally:
        ctx.close()


def test_pronoun_prefix_is_accepted(browser, live_server_url):
    ctx, page, _ = _open(browser, live_server_url, plan=[{"say": "ella abrió"}])
    try:
        _row(page, 0).locator(".fill-mic-btn").click()
        _row(page, 0).locator(".fill-feedback--correct").wait_for(state="visible")
    finally:
        ctx.close()


def test_wrong_transcript_keeps_row_open_and_counts_no_answer(browser, live_server_url):
    ctx, page, beacons = _open(browser, live_server_url, plan=[{"say": "zzz"}])
    try:
        _row(page, 0).locator(".fill-mic-btn").click()
        status = _row(page, 0).locator(".fill-speech-status")
        page.wait_for_function(
            "document.querySelector('tr.fill-row .fill-speech-status').textContent.includes('Heard: zzz')"
        )
        assert "Heard: zzz" in status.inner_text()
        assert _row(page, 0).locator(".fill-inline-input").is_visible()
        assert _row(page, 0).locator(".fill-feedback").count() == 0
        assert "fill-answered" not in (_row(page, 0).get_attribute("class") or "")
        assert page.evaluate("localStorage.getItem('fill_recent:es')") is None
        assert _row(page, 0).locator(".fill-mic-btn").is_enabled()
        page.wait_for_timeout(200)
        assert _count(beacons, "speech_started") == 1  # listening started even though nothing matched
        assert _count(beacons, "speech_answered") == 0
        assert _count(beacons, "fill_started") == 0
    finally:
        ctx.close()


def test_silent_end_shows_try_again_message(browser, live_server_url):
    ctx, page, _ = _open(browser, live_server_url, plan=[{"silent": True}])
    try:
        _row(page, 0).locator(".fill-mic-btn").click()
        page.wait_for_function(
            "document.querySelector('tr.fill-row .fill-speech-status').textContent.includes('Try again')"
        )
        assert "Didn't catch that" in _row(page, 0).locator(".fill-speech-status").inner_text()
        assert _row(page, 0).locator(".fill-feedback").count() == 0
        assert _row(page, 0).locator(".fill-mic-btn").get_attribute("aria-pressed") == "false"
    finally:
        ctx.close()


def test_permission_denied_disables_every_mic_button(browser, live_server_url):
    ctx, page, _ = _open(browser, live_server_url, plan=[{"error": "not-allowed"}])
    try:
        _row(page, 0).locator(".fill-mic-btn").click()
        page.wait_for_function("document.querySelectorAll('.fill-mic-btn:disabled').length === 3")
        assert page.locator(".fill-speech-mode:disabled").count() == 3
        assert "Microphone is blocked" in _row(page, 2).locator(".fill-speech-status").inner_text()
        # Typing still works.
        _row(page, 1).locator(".fill-inline-input").fill("abrimos")
        page.keyboard.press("Enter")
        assert _row(page, 1).locator(".fill-feedback--correct").is_visible()
    finally:
        ctx.close()


def test_sentence_mode_grades_a_full_sentence_but_not_the_word_alone(browser, live_server_url):
    ctx, page, _ = _open(browser, live_server_url, plan=[{"say": "abrió"}, {"say": "El camarero abrió una botella"}])
    try:
        _row(page, 0).locator(".fill-speech-mode").click()
        assert page.evaluate("localStorage.getItem('speech_mode')") == "sentence"
        assert _row(page, 0).locator(".fill-speech-mode").inner_text() == "Say the sentence"
        assert _row(page, 1).locator(".fill-speech-mode").inner_text() == "Say the sentence"
        _row(page, 0).locator(".fill-mic-btn").click()  # the word alone: too little of the sentence
        page.wait_for_function(
            "document.querySelector('tr.fill-row .fill-speech-status').textContent.includes('Heard')"
        )
        assert _row(page, 0).locator(".fill-feedback").count() == 0
        _row(page, 0).locator(".fill-mic-btn").click()  # now the whole sentence
        _row(page, 0).locator(".fill-feedback--correct").wait_for(state="visible")
    finally:
        ctx.close()


def test_checking_by_typing_while_listening_aborts_the_recognizer(browser, live_server_url):
    ctx, page, _ = _open(browser, live_server_url, plan=[{"hang": True}])
    try:
        _row(page, 0).locator(".fill-mic-btn").click()
        page.wait_for_function("document.querySelector('.fill-mic-btn.is-listening') !== null")
        assert _row(page, 0).locator(".fill-mic-btn").get_attribute("aria-pressed") == "true"
        _row(page, 0).locator(".fill-inline-input").fill("abrió")
        _row(page, 0).locator(".fill-check-btn").click()
        _row(page, 0).locator(".fill-feedback--correct").wait_for(state="visible")
        page.wait_for_function("window.__speech.aborts === 1")
        page.wait_for_function("document.querySelector('.fill-mic-btn.is-listening') === null")
    finally:
        ctx.close()


def test_second_tap_while_listening_stops_and_delivers(browser, live_server_url):
    ctx, page, _ = _open(browser, live_server_url, plan=[{"hang": True, "say": "abrió"}])
    try:
        _row(page, 0).locator(".fill-mic-btn").click()
        page.wait_for_function("document.querySelector('.fill-mic-btn.is-listening') !== null")
        _row(page, 0).locator(".fill-mic-btn").click()
        _row(page, 0).locator(".fill-feedback--correct").wait_for(state="visible")
        assert page.evaluate("window.__speech.stops") == 1
    finally:
        ctx.close()


def test_toggling_fill_mode_off_aborts_listening(browser, live_server_url):
    ctx, page, _ = _open(browser, live_server_url, plan=[{"hang": True}])
    try:
        _row(page, 0).locator(".fill-mic-btn").click()
        page.wait_for_function("document.querySelector('.fill-mic-btn.is-listening') !== null")
        page.click("#fill-toggle")
        page.wait_for_function("window.__speech.aborts === 1")
        assert page.locator(".fill-mic-btn").count() == 0
    finally:
        ctx.close()


def test_privacy_note_shows_until_first_use_then_never_again(browser, live_server_url):
    ctx, page, _ = _open(browser, live_server_url, plan=[{"silent": True}])
    try:
        assert page.locator(".fill-speech-note").count() == 3
        assert "does not store it" in page.locator(".fill-speech-note").first.inner_text()
        _row(page, 0).locator(".fill-mic-btn").click()
        page.wait_for_function("document.querySelectorAll('.fill-speech-note').length === 0")
        assert page.evaluate("localStorage.getItem('speech_note_seen')") == "1"
        page.reload()
        page.wait_for_selector(".fill-mic-btn")
        assert page.locator(".fill-speech-note").count() == 0
    finally:
        ctx.close()
