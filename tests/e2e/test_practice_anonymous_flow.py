"""Full anonymous practice session with the sign-in gate OFF (default, #165).

Start on /verbs -> /learn practice bar -> listen gate -> Next ... -> Finish ->
/verbs with the wrap-up modal and the sign-in CTA. Firebase is stubbed with no
user (so the login nudge can render) and analytics beacons are captured.
"""

from __future__ import annotations

import json

import pytest

from tests.e2e.test_practice_gate import _open

pytestmark = pytest.mark.e2e


def _play_current(page, verb_id: str) -> None:
    """Satisfy the listen gate the same way test_practice_audio_gate does."""
    page.evaluate(
        "([id]) => { const k = 'audio_plays:en';"
        " const p = JSON.parse(localStorage.getItem(k) || '{}'); p[id] = 99;"
        " localStorage.setItem(k, JSON.stringify(p));"
        " window.dispatchEvent(new Event('vb:learn-audio-played')); }",
        [verb_id],
    )


def test_anonymous_completes_full_practice_session_without_gate(browser, live_server_url):
    ctx, page, beacons = _open(browser, live_server_url, gate=False)
    dialogs_seen: list[str] = []
    page.on("dialog", lambda d: dialogs_seen.append(d.message))

    page.click("#practice-start")
    page.wait_for_url("**/learn**")
    page.wait_for_selector(".practice-bar")
    assert page.locator(".practice-gate-card").count() == 0

    session = json.loads(page.evaluate("localStorage.getItem('practice_session:en')"))
    ids = session["ids"]
    assert len(ids) >= 2

    for index, verb_id in enumerate(ids):
        page.wait_for_load_state("networkidle")
        assert verb_id in page.url
        assert page.locator(".practice-gate-card").count() == 0
        _play_current(page, verb_id)
        is_last = index == len(ids) - 1
        label = "Finish" if is_last else "Next"
        button = page.locator(f'.practice-bar .practice-nav-btn[aria-label="{label}"]').first
        button.wait_for(state="visible")
        page.wait_for_function(
            "(l) => document.querySelector('.practice-bar .practice-nav-btn[aria-label=\"' + l + '\"]')"
            ".getAttribute('aria-disabled') !== 'true'",
            arg=label,
        )
        target = "**/verbs**" if is_last else f"**{ids[index + 1]}**"
        with page.expect_navigation(url=target):
            button.click()

    # Back on /verbs with the wrap-up modal and the sign-in CTA.
    page.wait_for_selector(".practice-wrapup-card")
    page.wait_for_selector(".practice-wrapup-card .vb-login-nudge-signin")
    assert page.locator(".practice-gate-card").count() == 0

    badges = json.loads(page.evaluate("localStorage.getItem('practice_badges:en')"))
    assert badges == [session["size"]]
    assert page.evaluate("localStorage.getItem('practice_session:en')") is None

    events = [json.loads(b).get("event") for b in beacons if b]
    assert "started" in events
    assert "completed" in events
    assert "gate_shown" not in events
    assert dialogs_seen == []
    ctx.close()
