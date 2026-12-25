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


def _open(browser, base, *, plan=None, stub=True, mode="fill"):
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
    suffix = f"&mode={mode}" if mode else ""
    page.goto(f"{base}/learn?language=es&verb_id=es_abrir&ui_language=en{suffix}")
    page.wait_for_selector("#fill-toggle:not([hidden])")
    page.wait_for_function("window.VerbBoardAuth && typeof window.VerbBoardAuth.ready === 'function'")
    if mode == "say":
        page.wait_for_selector(".say-mic")
    elif mode == "fill":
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
        label = _row(page, 0).locator(".fill-mic-btn").get_attribute("aria-label")
        assert label.startswith("Say the verb \u00b7 abrir")
        assert _row(page, 0).locator(".fill-mic-btn").inner_text().strip() == ""  # icon only
        assert page.locator(".fill-speech-mode").count() == 0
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
        assert page.locator("#say-toggle:disabled").count() == 1
        assert "Microphone is blocked" in _row(page, 2).locator(".fill-speech-status").inner_text()
        # Typing still works.
        _row(page, 1).locator(".fill-inline-input").fill("abrimos")
        page.keyboard.press("Enter")
        assert _row(page, 1).locator(".fill-feedback--correct").is_visible()
    finally:
        ctx.close()


_SENTENCE = "El camarero abrió una botella"


def _wait_status(page, n, text):
    page.wait_for_function(
        "([n, t]) => document.querySelectorAll('tr.fill-row')[n]"
        ".querySelector('.fill-speech-status').textContent.includes(t)",
        arg=[n, text],
    )


def test_say_toggle_visible_with_recognizer_and_wired(browser, live_server_url):
    ctx, page, _ = _open(browser, live_server_url)
    try:
        toggle = page.locator("#say-toggle")
        assert toggle.is_visible()
        assert toggle.get_attribute("aria-pressed") == "false"
        assert page.locator("#say-banner").is_hidden()
        toggle.click()
        assert toggle.get_attribute("aria-pressed") == "true"
        assert page.locator("#say-banner").is_visible()
        assert page.locator(".say-mic").count() == 4  # every example, tagged or not
        assert _row(page, 0).locator("mark.say-target").inner_text() == "abrió"
        assert "Read the sentence aloud" in _row(page, 0).locator(".fill-mic-btn").get_attribute("aria-label")
    finally:
        ctx.close()


def test_say_full_sentence_matches_but_the_verb_alone_does_not(browser, live_server_url):
    ctx, page, beacons = _open(
        browser,
        live_server_url,
        plan=[{"say": "abrió"}, {"say": _SENTENCE}, {"say": "Nosotros abrimos la puerta"}],
        mode="say",
    )
    try:
        _row(page, 0).locator(".fill-mic-btn").click()  # the verb alone: too little of the sentence
        _wait_status(page, 0, "Heard: abrió")
        assert "Not quite. Try again." in _row(page, 0).locator(".fill-speech-status").inner_text()
        assert "say-done" not in (_row(page, 0).get_attribute("class") or "")
        assert _count(beacons, "say_started") == 1
        assert _count(beacons, "say_matched") == 0
        assert page.evaluate("localStorage.getItem('fill_recent:es')") is None  # a miss never counts

        _row(page, 0).locator(".fill-mic-btn").click()  # the whole sentence
        page.wait_for_function("document.querySelector('tr.fill-row').classList.contains('say-done')")
        assert _row(page, 0).locator(".fill-speech-status").inner_text() == "Matched"
        assert _row(page, 0).locator("mark.say-target--done").count() == 1

        _row(page, 1).locator(".fill-mic-btn").click()  # second match: set-once beacon stays at 1
        page.wait_for_function("document.querySelectorAll('tr.fill-row')[1].classList.contains('say-done')")
        page.wait_for_timeout(200)
        assert _count(beacons, "say_started") == 1
        assert _count(beacons, "say_matched") == 1
        assert _count(beacons, "speech_answered") == 0
    finally:
        ctx.close()


def test_say_verb_in_the_wrong_place_gets_the_slot_hint(browser, live_server_url):
    words = _SENTENCE.rstrip(".").split()
    misplaced = "abrió " + " ".join(w for w in words if w.lower() != "abrió")
    ctx, page, beacons = _open(browser, live_server_url, plan=[{"say": misplaced}], mode="say")
    try:
        _row(page, 0).locator(".fill-mic-btn").click()
        _wait_status(page, 0, "Heard:")
        assert "wrong place" in _row(page, 0).locator(".fill-speech-status").inner_text()
        assert "say-done" not in (_row(page, 0).get_attribute("class") or "")
        assert _count(beacons, "say_matched") == 0
    finally:
        ctx.close()


def test_say_and_fill_are_mutually_exclusive(browser, live_server_url):
    ctx, page, _ = _open(browser, live_server_url, plan=[{"say": _SENTENCE}])
    try:
        # Answer a Fill row first; its state must survive a round trip through Say.
        _row(page, 0).locator(".fill-inline-input").fill("abrió")
        _row(page, 0).locator(".fill-check-btn").click()
        _row(page, 0).locator(".fill-feedback--correct").wait_for(state="visible")

        page.click("#say-toggle")
        assert page.locator("#fill-toggle").get_attribute("aria-pressed") == "false"
        assert page.locator("#say-toggle").get_attribute("aria-pressed") == "true"
        assert page.locator("#fill-banner").is_hidden() and page.locator("#say-banner").is_visible()
        assert page.locator(".fill-inline-input").count() == 0
        assert "mode=say" in page.url and "mode=fill" not in page.url
        assert page.locator("form.voice-control input[name=mode]").get_attribute("value") == "say"

        page.click("#fill-toggle")
        assert page.locator("#say-toggle").get_attribute("aria-pressed") == "false"
        assert page.locator("#fill-toggle").get_attribute("aria-pressed") == "true"
        assert page.locator("#say-banner").is_hidden() and page.locator("#fill-banner").is_visible()
        assert page.locator(".say-mic").count() == 0
        assert "mode=fill" in page.url and "mode=say" not in page.url
        assert page.locator("form.voice-control input[name=mode]").get_attribute("value") == "fill"
        assert page.locator(".fill-inline-input").count() == 2
        assert _row(page, 0).locator("mark.fill-answer--correct").inner_text() == "abrió"

        page.click("#say-toggle")  # Say on, then off: the mode param goes away
        page.click("#say-toggle")
        assert page.locator("#say-toggle").get_attribute("aria-pressed") == "false"
        assert "mode=" not in page.url
    finally:
        ctx.close()


def test_mode_say_param_opens_say_mode(browser, live_server_url):
    ctx, page, _ = _open(browser, live_server_url, mode="say")
    try:
        assert page.locator("#say-toggle").get_attribute("aria-pressed") == "true"
        assert page.locator("#fill-toggle").get_attribute("aria-pressed") == "false"
        assert page.locator("#say-banner").is_visible()
        assert page.locator(".fill-inline-input").count() == 0
        assert page.locator("form.voice-control input[name=mode]").get_attribute("value") == "say"
    finally:
        ctx.close()


def test_no_say_toggle_when_the_browser_has_no_recognizer(browser, live_server_url):
    ctx, page, _ = _open(browser, live_server_url, stub=False)
    try:
        assert page.locator("#say-toggle").is_hidden()
        page.goto(page.url.replace("mode=fill", "mode=say"))
        page.wait_for_selector("#fill-toggle:not([hidden])")
        page.wait_for_timeout(300)
        assert page.locator(".say-mic").count() == 0
        assert page.locator("#say-banner").is_hidden()
    finally:
        ctx.close()


def test_test_yourself_card_does_not_appear_in_say_mode(browser, live_server_url):
    ctx, page, _ = _open(browser, live_server_url, mode="say")
    try:
        page.evaluate("window.dispatchEvent(new CustomEvent('vb:learn-audio-played'))")
        page.wait_for_timeout(300)
        assert page.locator(".fill-test-card:visible").count() == 0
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


def test_privacy_note_is_one_static_line_in_each_banner(browser, live_server_url):
    ctx, page, _ = _open(browser, live_server_url, plan=[{"silent": True}])
    try:
        assert page.locator(".fill-speech-note").count() == 0  # no per-row note any more
        assert page.locator("#fill-banner .speech-note").is_visible()
        assert "does not store it" in page.locator("#fill-banner .speech-note").inner_text()
        page.click("#say-toggle")
        assert "does not store it" in page.locator("#say-banner .speech-note").inner_text()
        # In Say mode the mic sits in the audio cell, after play and the snail.
        cell = page.locator("tr.say-row").first.locator("td:last-child")
        assert cell.locator(".say-mic").count() == 1
        kinds = cell.evaluate("c => Array.from(c.children).map(n => n.className)")
        assert kinds.index("slow-btn") < kinds.index(next(k for k in kinds if "say-mic" in k))
    finally:
        ctx.close()


def test_say_mic_is_removed_from_the_audio_cell_when_say_turns_off(browser, live_server_url):
    ctx, page, _ = _open(browser, live_server_url, plan=[{"silent": True}], mode="say")
    try:
        assert page.locator(".say-mic").count() == 4
        page.click("#say-toggle")  # off
        page.wait_for_function("document.querySelectorAll('.say-mic').length === 0")
    finally:
        ctx.close()


def test_say_mode_covers_an_example_without_a_tagged_form(browser, live_server_url):
    ctx, page, beacons = _open(
        browser, live_server_url, plan=[{"say": "una"}, {"say": "Una frase sin etiqueta"}], mode="say"
    )
    try:
        untagged = page.locator("tr[data-example-index='1']")
        assert "fill-row" not in (untagged.get_attribute("class") or "")
        assert untagged.locator(".fill-mic-btn").is_visible()
        assert untagged.locator("mark").count() == 0  # no verb form to mark
        untagged.locator(".fill-mic-btn").click()
        page.wait_for_function("document.querySelector('tr.say-row .fill-speech-status').textContent.includes('Heard')")
        assert "say-done" not in untagged.get_attribute("class")
        untagged.locator(".fill-mic-btn").click()
        untagged.locator(".fill-speech-status").get_by_text("Matched").wait_for()
        assert "say-done" in untagged.get_attribute("class")
        # Leaving Say mode restores the plain sentence on that row.
        page.locator("#say-toggle").click()
        assert untagged.locator(".fill-controls").count() == 0
        assert untagged.locator(".example-src").inner_text() == "Una frase sin etiqueta."
    finally:
        ctx.close()
