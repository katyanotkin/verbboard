from __future__ import annotations

import json
from html import escape
from urllib.parse import quote

from jinja2 import Environment, FileSystemLoader, select_autoescape

from core.audio_report_service import confirmed_form_keys
from core.audio_service import build_hashed_audio_key
from core.example_jump import examples_by_row_key
from core.fill_practice_service import (
    fill_inline_available,
    speech_practice_available,
    target_alternatives,
    target_label,
    usable_target,
    verb_has_fill_items,
)
from core.i18n import get_strings
from core.languages.config import LANGUAGE as LANG_CONFIG
from core.languages.config import html_lang_for
from core.languages.ru.homographs import HOMOGRAPH_MARKS, mark_text
from core.languages.ru.stress import strip_stress_marks
from core.models import Board
from core.paths import TEMPLATES_DIR
from core.pronouns import PRONOUN_PERSONS, PRONOUNS
from core.safe_return import safe_return_to as _safe_return_to
from core.seo_meta import breadcrumb_jsonld, jsonld_script_json, learn_meta
from core.settings import load_settings
from core.share_service import (
    OG_IMAGE_HEIGHT,
    OG_IMAGE_WIDTH,
    share_learn_url,
    share_og_image_url,
)

NO_AUDIO_ROW_KEYS = {"aspect", "pair", "binyan", "root"}

# Bare dictionary-form (lemma/infinitive) row, one per language plugin. Key name
# varies: "lemma" (it/fr/es/ru), "base" (en), "infinitive" (he). This row never
# has a matching example sentence, so jump-to-example must skip it too (issue #11).
LEMMA_ROW_KEYS = {"lemma", "base", "infinitive"}

_jinja_env = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=select_autoescape(["html"]),
)

# Pencil glyph on the Fill toggle (issue #132): decorative, inherits the text colour.
FILL_TOGGLE_ICON = (
    "<svg class='fill-toggle-icon' viewBox='0 0 24 24' width='16' height='16' aria-hidden='true' focusable='false'>"
    "<path fill='currentColor' d='M3 17.25V21h3.75L17.81 9.94l-3.75-3.75L3 17.25zM20.71 7.04a1 1 0 0 0 0-1.41l-2.34-2.34"
    "a1 1 0 0 0-1.41 0l-1.83 1.83 3.75 3.75 1.83-1.83z'/></svg>"
)

SAY_TOGGLE_ICON = (
    "<svg class='fill-toggle-icon' viewBox='0 0 24 24' width='16' height='16' aria-hidden='true' focusable='false'>"
    "<path fill='currentColor' d='M12 15a3 3 0 0 0 3-3V6a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 "
    "6 6.9V22h2v-3.1A7 7 0 0 0 19 12h-2z'/></svg>"
)
FILL_BANNER_DEFAULT = "Type the missing form in each sentence."
FILL_BANNER_SPEECH_DEFAULT = "Type or say the missing form in each sentence."


_STRESS_MARK = "\u0301"


def _display_offset(raw_text: str, display_text: str, raw_offset: int) -> int:
    """Map a code-point offset in the plain sentence to the displayed one (Russian stress marks are inserted)."""
    if raw_text == display_text:
        return raw_offset
    seen_raw = 0
    for position, char in enumerate(display_text):
        if seen_raw == raw_offset and char != _STRESS_MARK:
            return position
        if char != _STRESS_MARK:
            seen_raw += 1
    return len(display_text)


def render_board_html(
    board: Board,
    return_to: str | None = None,
    candidate_verb_id: str | None = None,
    admin_href: str | None = None,
    ui_strings: dict[str, str] | None = None,
    ui_lang: str = "en",
    firebase_web_config_json: str = "",
    translated_from: str | None = None,
    source_lang: str | None = None,
    jump_to_example_enabled: bool = True,
    fill_practice_allowed: bool = True,
) -> str:
    ui = ui_strings or {}
    html_dir = "rtl" if ui_lang == "he" else "ltr"

    lang_cfg = LANG_CONFIG.get(board.language)
    language_display = lang_cfg.native if lang_cfg else board.language.upper()

    lemma = board.verb.display_lemma or board.verb.lemma
    if isinstance(lemma, dict):
        title = f"{lemma.get('imperfective', '')} / {lemma.get('perfective', '')}"
    else:
        title = str(lemma)

    study_lang_attr = escape(html_lang_for(board.language))
    button_class = "btn"

    # When studying Hebrew with a non-Hebrew UI, label cells need explicit RTL
    # so Hebrew-script pronouns render correctly in a LTR page context.
    label_dir = ' dir="rtl"' if board.language == "he" and ui_lang != "he" else ""

    has_examples = bool(board.verb.examples)
    jump_matches = (
        examples_by_row_key(board.language, board.verb.examples) if jump_to_example_enabled and has_examples else {}
    )
    jump_title = escape(ui.get("board.jump_to_example", "Jump to example"))

    # ── help hints (tap-to-reveal micro explanations) ───────────────────────
    # Reusable pattern: markup contract lives in help_hint.js. Any new spot
    # only needs this same trigger+panel snippet plus one "help.<spot>" key.
    # Raw (unescaped) values feed Jinja `{{ }}` context vars -- Jinja escapes
    # those itself. Escaped copies feed the raw-HTML f-strings below (they
    # bypass Jinja autoescaping via `| safe`), matching the rest of this file.
    help_hint_label_raw = ui.get("help.hint_label", "More info")
    help_known_raw = ui.get("help.known", "Marks this verb as known. Tap again to undo.")
    help_audio_report_raw = ui.get("help.audio_report", "Tap the flag next to any audio to report a problem with it.")
    help_translations_raw = ui.get("help.translations", "Shows a translation under each example sentence.")
    help_hint_label = escape(help_hint_label_raw)
    help_translations_text = escape(help_translations_raw)

    # Audio-problem report trigger (issue #71): one per clip, after the play control.
    report_trigger_label = escape(
        ui.get("audio_report.trigger", "Report a problem with this audio (free sign-in needed)")
    )
    report_button_html = (
        f"<button type='button' class='audio-report-btn' aria-haspopup='dialog' aria-expanded='false' "
        f"aria-pressed='false' aria-label='{report_trigger_label}' title='{report_trigger_label}'>"
        "<svg viewBox='0 0 24 24' width='16' height='16' aria-hidden='true'>"
        "<path d='M6 3v18M6 4h12l-2.5 4.5L18 13H6'/></svg></button>"
    )

    # Known audio issue (admin-confirmed reports): a help-hint instead of the report flag.
    confirmed_keys = confirmed_form_keys(board.language, board.verb.id)
    issue_label = escape(ui.get("audio_issue.label", "Known audio issue"))
    issue_note = escape(
        ui.get("audio_issue.note", "Audio is not accurate for this form. Read it instead of listening.")
    )
    # The note text lives in data-note and is shown by audio_report.js in ONE shared body-level
    # popover (#audio-issue-note): an in-table panel would be clipped by the tables' overflow:hidden.
    issue_button_html = (
        "<span class='audio-issue'>"
        f"<button type='button' class='audio-issue-btn' aria-expanded='false' aria-controls='audio-issue-note' "
        f"aria-label='{issue_label}' data-note='{issue_note}'>"
        "<svg viewBox='0 0 24 24' width='16' height='16' aria-hidden='true'>"
        "<path d='M12 3.5 2.8 20h18.4L12 3.5zM12 10v5M12 17.6v.1'/></svg>"
        f"<span class='vb-sr-only'>{issue_label}</span></button>"
        "</span>"
    )

    def clip_flag_html(form_key: str) -> str:
        return issue_button_html if form_key in confirmed_keys else report_button_html

    def example_flag_html(form_key: str) -> str:
        # Example sentences carry no report flag (owner decision: the form-row flag is enough until
        # demand shows otherwise); a confirmed known issue still shows its notice.
        return issue_button_html if form_key in confirmed_keys else ""

    sections_html = []
    for section_index, section in enumerate(board.sections, start=1):
        rows = []
        for row_index, row in enumerate(section["rows"], start=1):
            key = str(row["key"])
            label = escape(str(row["label"]))
            raw_text = str(row["text"] or "")
            text = escape(raw_text)
            href = str(row.get("href", ""))
            is_conjugated_form = key not in NO_AUDIO_ROW_KEYS and bool(raw_text.strip())

            if href:
                value_html = f"<a href='{escape(href)}'>{text}</a>"
            else:
                value_html = text

            if key not in NO_AUDIO_ROW_KEYS:
                tts_key_text = str(row.get("tts_text") or "").strip() or raw_text
                hashed_key = build_hashed_audio_key(key, tts_key_text)
                audio_src = f"/audio/{board.language}/{board.verb.id}/{board.voice_key}/{hashed_key}.mp3"
                audio_id = (
                    f"audio_{board.language}_{board.verb.id}_{board.voice_key}_"
                    f"section{section_index}_row{row_index}_{hashed_key}"
                )
                audio_html = (
                    f"<audio id='{audio_id}' src='{audio_src}' preload='none'></audio>"
                    f"<button class='{button_class}' data-lang='{board.language}' title='Play' "
                    f"onclick=\"const audio=document.getElementById('{audio_id}'); "
                    f'audio.pause(); audio.currentTime=0; audio.playbackRate=1.0; audio.play()">▶</button>'
                    f"{clip_flag_html(hashed_key)}"
                )
                jump_indexes = jump_matches.get(key) if is_conjugated_form and key not in LEMMA_ROW_KEYS else None
                if jump_indexes:
                    jump_attr = escape(",".join(str(i) for i in jump_indexes), quote=True)
                    audio_html += (
                        f"<button type='button' class='jump-example-btn' title='{jump_title}' "
                        f"aria-label='{jump_title}' data-jump-examples='{jump_attr}' "
                        f'onclick="window.vbJumpToExample && vbJumpToExample(this)">🔎</button>'
                    )
            else:
                audio_html = ""

            value_class = "form-value form-value--aux" if key in ("pair", "aspect") else "form-value"
            form_cell = f"<span class='{value_class}' lang='{study_lang_attr}'>{value_html}</span>{audio_html}"

            gender = str(row.get("gender", ""))
            number_val = str(row.get("number", ""))
            tr_attrs = ""
            if gender:
                tr_attrs += f" data-gender='{escape(gender)}'"
            if number_val:
                tr_attrs += f" data-number='{escape(number_val)}'"
            if is_conjugated_form:
                tr_attrs += f" data-form='{escape(raw_text)}'"

            rows.append(
                f"<tr{tr_attrs}>"
                f"<td class='conj-label'{label_dir}>{label}</td>"
                f"<td class='conj-form'>{form_cell}</td>"
                "</tr>"
            )
        col_label = escape(ui.get("board.col_label", "Label"))
        col_form = escape(ui.get("board.col_form", "Form"))

        section_title_raw = section.get("title", "")
        section_title = ui.get(section_title_raw, section_title_raw) if section_title_raw else ""
        title_html = f"<h2>{escape(str(section_title))}</h2>" if section_title else ""

        show_headers = bool(section_title)

        header_html = f"<tr><th>{col_label}</th><th>{col_form}</th></tr>" if show_headers else ""

        sections_html.append(title_html + "<table class='conj-table'>" + header_html + "".join(rows) + "</table>")

    if len(sections_html) > 1:
        meta_section_html = sections_html[0]
        conj_sections_html = "".join(sections_html[1:])
    else:
        meta_section_html = ""
        conj_sections_html = "".join(sections_html)

    translation_dir = "rtl" if ui_lang == "he" else "ltr"
    lemma_translation_text = ""
    if board.language != ui_lang:
        lemma_translation_text = board.verb.lemma_translations.get(ui_lang, "")
    lemma_translation_html = (
        f"<span class='lemma-translation' dir='{translation_dir}'>{escape(lemma_translation_text)}</span>"
    )
    # Pronoun reference block (issue #32). Independent of board.sections --
    # not verb-specific, so it deliberately does not go through the
    # sections/conj-table/NO_AUDIO_ROW_KEYS machinery (that would incorrectly
    # drag in per-row audio buttons, the gender/persona filter, and
    # jump-to-example targeting, none of which apply to a static pronoun
    # table). Reuses the same translation-reveal convention as
    # .example-translation/.lemma-translation, driven by the existing
    # #toggle-translations button -- no new JS.
    pronoun_rows = []
    if board.language in PRONOUNS:
        study_pronouns = PRONOUNS[board.language]
        ui_pronouns = PRONOUNS.get(ui_lang, {})
        for person in PRONOUN_PERSONS:
            word = study_pronouns.get(person, "")
            translation = ui_pronouns.get(person, "") if board.language != ui_lang else ""
            # Side-by-side columns (word | translation), same as before --
            # leading blank on the word cell only adds breathing room from
            # the cell edge, requested 2026-09-15.
            pronoun_rows.append(
                "<tr>"
                f"<td class='pronoun-word'{label_dir}>&nbsp;{escape(word)}</td>"
                f"<td class='pronoun-translation' dir='{translation_dir}'>{escape(translation)}</td>"
                "</tr>"
            )

    if pronoun_rows:
        pronoun_label = escape(ui.get("board.pronouns", "Pronouns"))
        board_pronouns = (
            "<details class='pronoun-block'>"
            f"<summary>{pronoun_label}</summary>"
            "<table class='pronoun-table'>" + "".join(pronoun_rows) + "</table>"
            "</details>"
        )
    else:
        board_pronouns = ""

    # Pronoun translations no longer gate on this toggle (they reveal on
    # unwrapping the Pronouns block itself, see .pronoun-block[open] in
    # learn.css) -- this button is only about example/lemma translations now.
    has_any_translation = board.language != ui_lang and (
        any(ui_lang in ex.translations for ex in board.verb.examples) or bool(lemma_translation_text)
    )

    # In-place "Fill in the blank" mode: rows with a usable target carry data-fill-* attributes and JS
    # (fill_inline.js) swaps the target word for an input. Not for candidate previews. Russian rows carry
    # offsets into the displayed sentence (stress marks inserted), see _display_offset.
    fill_inline_on = bool(
        fill_practice_allowed
        and not candidate_verb_id
        and fill_inline_available(board.language)
        and verb_has_fill_items(board.verb)
    )
    fill_gate_attribute = "data-fill-gate='1' " if fill_inline_on and load_settings().fill_requires_sign_in else ""
    speech_on = fill_inline_on and speech_practice_available(board.language)
    if speech_on:
        fill_gate_attribute += "data-speech='1' "
    fill_strings = get_strings(ui_lang) if fill_inline_on else {}
    fill_fallback_strings = get_strings("en") if fill_inline_on else {}

    examples_rows = []
    for index, ex in enumerate(board.verb.examples, start=1):
        base_key = f"example_{index}"
        raw_text = ex.dst
        hashed_key = build_hashed_audio_key(base_key, raw_text)
        # Russian stress marks are display-only; the audio key above stays on the plain text.
        display_text = mark_text(board.verb.id, raw_text) if board.language == "ru" else raw_text

        audio_src = f"/audio/{board.language}/{board.verb.id}/{board.voice_key}/{hashed_key}.mp3"
        audio_id = f"audio_{board.language}_{board.verb.id}_{board.voice_key}_{hashed_key}"

        # dir and text-align on the sentence cell handle RTL languages correctly.
        # The audio cell is always the adjacent column -- the table layout keeps
        # them next to each other regardless of page/verb language direction.
        example_direction = "rtl" if board.language == "he" else "ltr"
        example_align = "right" if board.language == "he" else "left"

        translation_text = ""
        if board.language != ui_lang:
            translation_text = ex.translations.get(ui_lang, "")

        translation_span = (
            f"<span class='example-translation' dir='{translation_dir}'>{escape(translation_text)}</span>"
        )

        fill_attrs = ""
        fill_target = usable_target(ex) if fill_inline_on else None
        if fill_target is not None:
            fill_lemma = title
            fill_label = target_label(board.language, fill_target, fill_strings, fill_fallback_strings)
            fill_alts = target_alternatives(fill_target, raw_text[fill_target["start"] : fill_target["end"]])
            fill_attrs = (
                f" class='fill-row' data-fill-index='{index}'"
                f" data-fill-lemma='{escape(fill_lemma, quote=True)}'"
                f" data-fill-start='{_display_offset(raw_text, display_text, int(fill_target['start']))}'"
                f" data-fill-end='{_display_offset(raw_text, display_text, int(fill_target['end']))}'"
                f" data-fill-label='{escape(fill_label, quote=True)}'"
                f" data-fill-alts='{escape(json.dumps(fill_alts, ensure_ascii=False), quote=True)}'"
            )

        if not fill_attrs:
            fill_attrs = f" data-example-index='{index}'"
        else:
            fill_attrs += f" data-example-index='{index}'"
        examples_rows.append(
            f"<tr{fill_attrs}>"
            f"<td dir='{example_direction}' style='text-align:{example_align}'>"
            f"<span class='example-src' lang='{study_lang_attr}'>{escape(display_text)}</span>"
            f"{translation_span}"
            f"</td>"
            f"<td>"
            f"<audio id='{audio_id}' src='{audio_src}' preload='none'></audio>"
            f"<button class='{button_class}' data-lang='{board.language}' title='Play' "
            f"onclick=\"const audio=document.getElementById('{audio_id}'); "
            f'audio.pause(); audio.currentTime=0; audio.playbackRate=1.0; audio.play()">▶</button>'
            f"<button class='slow-btn' title='Slow playback' "
            f"onclick=\"const audio=document.getElementById('{audio_id}'); "
            f'audio.pause(); audio.currentTime=0; audio.playbackRate=0.65; audio.play()">'
            f"<img src='/static/snail.svg' class='slow-icon' />"
            f"</button>"
            f"{example_flag_html(hashed_key)}"
            "</td>"
            "</tr>"
        )

    ui_suffix = f"&ui_language={escape(ui_lang)}" if ui_lang else ""
    # safe_return_to()'s own default fallback is "/" -- call it with fallback=""
    # here so an empty result unambiguously means "no valid return_to", instead
    # of that "/" default masquerading as a real destination below.
    safe_rt_or_empty = _safe_return_to(return_to, fallback="") if return_to else ""
    safe_rt = safe_rt_or_empty or None
    resolved_return_to = safe_rt or f"/?language={escape(board.language)}{ui_suffix}"
    # Bottom-nav Back keeps its own, pre-existing fallback (the verbs list, not
    # home) when return_to is missing/invalid -- same validated value as the
    # topbar Back otherwise, so the two controls agree instead of diverging.
    bnav_back_href = safe_rt or f"/verbs?language={escape(board.language)}{ui_suffix}"

    source_suffix = "&source=candidate" if candidate_verb_id else ""
    learn_href = f"/learn?language={escape(board.language)}&verb_id={escape(board.verb.id)}{source_suffix}{ui_suffix}"
    # Include return_to so the feedback page's Back button returns here, not home.
    full_learn_href = learn_href + f"&return_to={quote(resolved_return_to, safe='')}"

    voice_key = (board.voice_key or "").lower()
    female_active = "active" if voice_key == "female" else ""
    male_active = "active" if voice_key == "male" else ""

    if translated_from and source_lang:
        lang_name = escape(ui.get(f"lang.{source_lang}", source_lang))
        tf_label = escape(ui.get("board.translated_from", "Found via"))
        translated_from_banner = (
            f'<div class="translated-from-banner" id="translated-from-banner">'
            f"<span>{tf_label} {lang_name}: <b>{escape(translated_from)}</b></span>"
            f'<button type="button" class="translated-from-dismiss" '
            f'onclick="this.parentElement.remove()" aria-label="Dismiss">×</button>'
            f"</div>"
        )
    else:
        translated_from_banner = ""

    if candidate_verb_id:
        candidate_banner_assets = (
            '<link rel="stylesheet" href="/static/candidate_banner.css">'
            '<script defer src="/static/candidate_banner.js"></script>'
        )
        vid = escape(candidate_verb_id)
        admin = escape(admin_href or "/admin#candidates")
        candidate_banner = f"""
<div class="candidate-banner" id="candidate-banner" data-admin-href="{admin}">
  <span class="candidate-banner-label">⚠ Candidate preview: <b>{escape(str(board.verb.lemma))}</b></span>
  <div class="candidate-banner-actions">
    <a href="{admin}" class="cand-nav-btn">← Admin</a>
    <button class="cand-btn-promote" onclick="candidateAction('{vid}', 'promote')">▲ Promote</button>
    <button class="cand-btn-fix" onclick="candidateAction('{vid}', 'fix')">⚑ Needs Fix</button>
    <button class="cand-btn-regen" onclick="candidateAction('{vid}', 'regen')">⟳ Regen</button>
  </div>
</div>"""
        voice_source_input = '<input type="hidden" name="source" value="candidate">'
    else:
        candidate_banner_assets = ""
        candidate_banner = ""
        voice_source_input = ""

    if translated_from:
        voice_source_input += f'<input type="hidden" name="translated_from" value="{escape(translated_from)}">'
    if source_lang:
        voice_source_input += f'<input type="hidden" name="source_lang" value="{escape(source_lang)}">'

    if has_any_translation:
        toggle_label_show = escape(ui.get("board.show_translations", "Show translations"))
        toggle_label_hide = escape(ui.get("board.hide_translations", "Hide translations"))
        examples_toggle = (
            f"<span class='examples-toggle-wrap'>"
            f"<button id='toggle-translations' class='btn-secondary toggle-translations-btn' "
            f"data-label-show='{toggle_label_show}' "
            f"data-label-hide='{toggle_label_hide}'>"
            f"{toggle_label_show}</button>"
            f"<span class='help-hint'>"
            f"<button type='button' class='help-hint-trigger' aria-expanded='false' "
            f"aria-label='{help_hint_label}'>?</button>"
            f"<span class='help-hint-panel' role='note' hidden>{help_translations_text}</span>"
            f"</span>"
            f"</span>"
        )
    else:
        examples_toggle = ""

    board_ui_json = json.dumps(
        {
            "board.mark_known": ui.get("board.mark_known", "Mark as learned"),
            "board.known": ui.get("board.known", "Learned"),
            "practice.prev": ui.get("practice.prev", "Prev"),
            "practice.next": ui.get("practice.next", "Next"),
            "practice.of": ui.get("practice.of", "of"),
            "practice.finish": ui.get("practice.finish", "Finish"),
            "practice.abandon": ui.get("practice.abandon", "Abandon"),
            "practice.listen_first": ui.get("practice.listen_first", "Listen to the audio first"),
            "practice.recall_yes": ui.get("practice.recall_yes", "Recalled it"),
            "practice.wrap_up": ui.get("practice.wrap_up", "Practice complete"),
            "practice.learned_prompt": ui.get("practice.learned_prompt", "Which verbs did you learn?"),
            "practice.done": ui.get("practice.done", "Done"),
            "auth.login": ui.get("auth.login", "Login"),
            "auth.logout": ui.get("auth.logout", "Logout"),
            "board.no_example_for_form": ui.get("board.no_example_for_form", "No example yet for this form"),
            "audio_report.thanks": ui.get("audio_report.thanks", "Thanks, report sent."),
            "audio_report.already": ui.get("audio_report.already", "Already reported"),
            "audio_report.error": ui.get("audio_report.error", "Could not send. Try again later."),
            "audio_report.sign_in": ui.get("audio_report.sign_in", "Sign in to report an audio problem."),
            "rate_nudge.text": ui.get("rate_nudge.text", ""),
            "rate_nudge.cta": ui.get("rate_nudge.cta", ""),
            "board.fill_check": ui.get("board.fill_check", "Check"),
            "board.fill_show": ui.get("board.fill_show", "Show answer"),
            "board.fill_gate": ui.get("board.fill_gate", "Signing in with Google is free and required for this mode."),
            "board.fill_gate_btn": ui.get("board.fill_gate_btn", "Sign in with Google"),
            "board.test_card_text": ui.get("board.test_card_text", "Test yourself on this verb"),
            "board.test_card_btn": ui.get("board.test_card_btn", "Fill in a sentence"),
            "board.fill_save": ui.get("board.fill_save", "Sign in with Google to save your progress."),
            "board.speech_mic": ui.get("board.speech_mic", "Say the verb"),
            "board.say_mic": ui.get("board.say_mic", "Read the sentence aloud"),
            "board.say_matched": ui.get("board.say_matched", "Matched"),
            "board.say_not_matched": ui.get("board.say_not_matched", "Not quite. Try again."),
            "board.fill_banner_type": ui.get("board.fill_banner_type", FILL_BANNER_DEFAULT),
            "board.say_wrong_slot": ui.get(
                "board.say_wrong_slot", "Right word, wrong place. Say it where it belongs in the sentence."
            ),
            "board.speech_listening": ui.get("board.speech_listening", "Listening..."),
            "board.speech_heard": ui.get("board.speech_heard", "Heard: {text}"),
            "board.speech_retry": ui.get("board.speech_retry", "Didn't catch that. Try again."),
            "board.speech_denied": ui.get(
                "board.speech_denied", "Microphone is blocked. Allow it in the browser settings, or type the answer."
            ),
            "board.speech_offline": ui.get(
                "board.speech_offline", "Speech recognition needs an internet connection. Type the answer instead."
            ),
            "board.speech_note": ui.get(
                "board.speech_note", "Your browser sends the audio to its speech service. VerbBoard does not store it."
            ),
            "board.speech_unavailable": ui.get(
                "board.speech_unavailable",
                "Speech recognition is not available for this language here. Type the answer.",
            ),
            "board.speech_not_matched": ui.get("board.speech_not_matched", "Not a match yet. Try again or type it."),
            "fill.correct": ui.get("fill.correct", "Correct!"),
            "fill.correct_accent": ui.get("fill.correct_accent", "Correct, note the accent: {answer}"),
            "fill.wrong": ui.get("fill.wrong", "Not quite."),
            "fill.answer_is": ui.get("fill.answer_is", "Answer: {answer}"),
            "fill.empty_input": ui.get("fill.empty_input", "Type an answer first"),
            "audio_issue.label": ui.get("audio_issue.label", "Known audio issue"),
            "audio_issue.note": ui.get(
                "audio_issue.note", "Audio is not accurate for this form. Read it instead of listening."
            ),
        },
        ensure_ascii=False,
    )

    say_toggle_html = ""
    say_banner_html = ""
    speech_note_html = ""
    if speech_on:
        speech_note_html = f"<span class='speech-note' hidden> {escape(ui.get('board.speech_note', 'Your browser sends the audio to its speech service. VerbBoard does not store it.'))}</span>"
        say_toggle_html = (
            f"<button type='button' id='say-toggle' class='btn-secondary fill-toggle-btn' "
            f"aria-pressed='false' hidden>{SAY_TOGGLE_ICON}"
            f"<span>{escape(ui.get('board.say_toggle', 'Say sentences'))}</span></button>"
        )
        say_banner_html = (
            f"<p id='say-banner' class='fill-banner' hidden>"
            f"{escape(ui.get('board.say_banner', 'Say the whole sentence, with the verb in its place.'))}{speech_note_html}</p>"
        )
    if fill_inline_on:
        fill_help = escape(ui.get("help.fill", "Type the missing verb form in each example."))
        fill_banner_text = (
            ui.get("board.fill_banner", FILL_BANNER_SPEECH_DEFAULT)
            if speech_on
            else ui.get("board.fill_banner_type", FILL_BANNER_DEFAULT)
        )
        fill_toggle_html = (
            f"<span class='examples-toggle-wrap' id='fill-toggle-wrap' hidden>"
            f"<span class='mode-seg' role='group'>"
            f"<button type='button' id='fill-toggle' class='btn-secondary fill-toggle-btn' "
            f"{fill_gate_attribute}aria-pressed='false'>{FILL_TOGGLE_ICON}"
            f"<span>{escape(ui.get('board.fill_toggle', 'Fill in the blank'))}</span></button>"
            f"{say_toggle_html}"
            f"</span>"
            f"<span class='help-hint'>"
            f"<button type='button' class='help-hint-trigger' aria-expanded='false' "
            f"aria-label='{help_hint_label}'>?</button>"
            f"<span class='help-hint-panel' role='note' hidden>{fill_help}</span>"
            f"</span>"
            f"</span>"
        )
        fill_banner_html = (
            f"<p id='fill-banner' class='fill-banner' hidden>{escape(fill_banner_text)}{speech_note_html}</p>"
        ) + say_banner_html
    else:
        fill_toggle_html = ""
        fill_banner_html = ""

    seo = learn_meta(
        ui,
        language=board.language,
        verb_id=board.verb.id,
        lemma=title,
        translation=lemma_translation_text,
        language_name=ui.get(f"lang.{board.language}") or language_display,
        is_candidate=bool(candidate_verb_id),
    )

    # Share one verb with a friend (issue #128). Candidate previews are admin-only and never shared.
    share_language_name = ui.get(f"lang.{board.language}") or language_display
    # A chat message gets the plain lemma: no Russian stress marks, and an aspect pair without an empty side.
    if isinstance(lemma, dict):
        share_lemma = " / ".join(part for part in (lemma.get("imperfective"), lemma.get("perfective")) if part)
    else:
        share_lemma = title
    if board.language == "ru":
        share_lemma = strip_stress_marks(share_lemma)
    share_url = "" if candidate_verb_id else share_learn_url(board.language, board.verb.id)
    share_fields = {
        "share_url": share_url,
        "share_text": (
            ui.get("share.text_verb", "{language}: {lemma}").format(language=share_language_name, lemma=share_lemma)
            if share_url
            else ""
        ),
        "share_button": ui.get("share.button", "Share with a friend"),
        "share_copied": ui.get("share.copied", "Link copied"),
        "og_image": "" if candidate_verb_id else share_og_image_url(board.language),
        "og_image_width": OG_IMAGE_WIDTH,
        "og_image_height": OG_IMAGE_HEIGHT,
    }

    jsonld = (
        ""
        if candidate_verb_id
        else jsonld_script_json(
            breadcrumb_jsonld(
                language=board.language,
                verb_id=board.verb.id,
                lemma=title,
                language_name=ui.get(f"lang.{board.language}") or language_display,
            )
        )
    )

    template = _jinja_env.get_template("board.html")
    return template.render(
        **seo,
        **share_fields,
        fill_toggle=fill_toggle_html,
        fill_banner=fill_banner_html,
        speech_script=speech_on,
        translated_from_banner=translated_from_banner,
        html_lang=ui_lang,
        html_dir=html_dir,
        title=title,
        study_lang=study_lang_attr,
        jsonld=jsonld,
        lemma_translation=lemma_translation_html,
        candidate_banner_assets=candidate_banner_assets,
        board_ui_json=board_ui_json,
        firebase_web_config_json=firebase_web_config_json,
        candidate_banner=candidate_banner,
        language=board.language,
        verb_id=board.verb.id,
        language_display=language_display,
        board_language_label=ui.get("board.language_label", "Language:"),
        return_to=resolved_return_to,
        bnav_back_href=bnav_back_href,
        board_back=ui.get("board.back", "Back"),
        voice_source_input=voice_source_input,
        female_active=female_active,
        male_active=male_active,
        board_voice_label=ui.get("board.voice_label", "Audio voice"),
        board_voice_female=ui.get("board.voice_female", "Female"),
        board_voice_male=ui.get("board.voice_male", "Male"),
        board_mark_known=ui.get("board.mark_known", "Mark as learned"),
        board_help_hint_label=help_hint_label_raw,
        board_help_known=help_known_raw,
        board_help_audio_report=help_audio_report_raw,
        ar_title=ui.get("audio_report.title", "What went wrong?"),
        ar_reason_wrong_form=ui.get("audio_report.reason_wrong_form", "Sounds like a different form"),
        ar_reason_stress=ui.get("audio_report.reason_stress", "Wrong stress or vowel"),
        ar_reason_glitch=ui.get("audio_report.reason_glitch", "Cut off or noisy"),
        ar_reason_other=ui.get("audio_report.reason_other", "Something else"),
        ar_add_note=ui.get("audio_report.add_note", "Add a note"),
        ar_note_placeholder=ui.get("audio_report.note_placeholder", "Optional, max 200 characters"),
        ar_send=ui.get("audio_report.send", "Send"),
        board_send_feedback=ui.get("board.send_feedback", "Send feedback"),
        language_urlencode=quote(board.language, safe=""),
        verb_id_urlencode=quote(board.verb.id, safe=""),
        learn_href_urlencode=quote(full_learn_href, safe="/"),
        sections_meta=meta_section_html,
        board_pronouns=board_pronouns,
        board_stress_note=(
            ui.get("board.stress_note", "") if board.language == "ru" and board.verb.id in HOMOGRAPH_MARKS else ""
        ),
        board_examples_heading=ui.get("board.examples_heading", "Examples"),
        board_examples_toggle=examples_toggle,
        board_col_sentence=ui.get("board.col_sentence", "Sentence"),
        board_col_audio=ui.get("board.col_audio", "Audio"),
        examples="".join(examples_rows),
        sections_conj=conj_sections_html,
        show_gender_filter=board.language in {"he", "ru"},
        show_number_filter=board.language in {"he", "ru", "es"},
        board_filter_gender=ui.get("board.filter_gender", "Gender"),
        board_filter_number=ui.get("board.filter_number", "Number"),
        board_persona_all=ui.get("board.persona_all", "All"),
        board_persona_m=ui.get("board.persona_m", "M"),
        board_persona_f=ui.get("board.persona_f", "F"),
        board_number_sg=ui.get("board.number_sg", "Sg"),
        board_number_pl=ui.get("board.number_pl", "Pl"),
    )
