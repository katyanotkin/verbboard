from __future__ import annotations

import json
import logging
from urllib.parse import quote

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates

from core.admin_auth import get_session_uid
from core.editions import picker_study_plugins, resolve_study_language, study_language_label
from core.entitlements import can_study
from core.i18n import get_strings, resolve_ui_language
from core.languages.config import UI_LANGUAGES, html_lang_for
from core.seo_meta import NOINDEX_STATE_PARAMS, static_page_meta, verb_link_items
from core.settings import load_settings
from core.share_service import (
    OG_IMAGE_HEIGHT,
    OG_IMAGE_WIDTH,
    is_shareable_language,
    share_og_image_url,
    share_verbs_url,
)
from core.sitemap_service import canonical_verbs_url
from core.storage.verb_repository import list_verbs_recent
from core.verb_loader import load_entries_for_language

log = logging.getLogger(__name__)

RECENT_VERBS_LIMIT = 8

templates = Jinja2Templates(directory="app/templates")

router = APIRouter()


@router.get("/verbs", response_class=HTMLResponse)
def verb_browser(
    request: Request,
    language: str | None = Query(None),
    not_available: int | None = Query(None),
    search: str | None = Query(None),
    search_mode: str | None = Query(None),
    generating: int | None = Query(None),
    garbage: int | None = Query(None),
    not_a_verb: int | None = Query(None),
    plus_required: int | None = Query(None),
) -> HTMLResponse:
    settings = load_settings()

    plugins = picker_study_plugins(settings)

    selected_language = resolve_study_language(language, plugins)

    ui_lang = resolve_ui_language(request)
    ui = get_strings(ui_lang)

    html_dir = "rtl" if ui_lang == "he" else "ltr"

    # Entitlement gate: the language picker itself is NOT filtered by
    # entitlement (Plus-only languages stay visible so there's something to
    # upsell -- see core/editions.py's active_study_plugins, deliberately
    # untouched here). But if the *selected* language requires Plus and this
    # request isn't entitled, block loading/rendering its real verb list --
    # same fate as bouncing back from /learn with plus_required=1, just
    # without the extra redirect round trip since we're already on /verbs.
    entitled = can_study(selected_language, get_session_uid(request))

    if entitled:
        # get_strings(selected_language) gives the sort-order label in the
        # studied language's own alphabet (e.g. Hebrew "א ← ת", Russian
        # "А → Я") -- but only en/ru/he/es actually have a locale file.
        # A study language with no UI locale file (e.g. French) has none, so
        # fall back to the UI language's label rather than crashing on a
        # missing file.
        sort_az_label = (
            get_strings(selected_language).get("verbs.sort_az", "A → Z")
            if selected_language in UI_LANGUAGES
            else ui.get("verbs.sort_az", "A → Z")
        )

        all_entries = load_entries_for_language(language=selected_language)
        total_verb_count = len(all_entries)

        if settings.verbs_page_limit > 0:
            entries = sorted(all_entries, key=lambda e: e.rank)[: settings.verbs_page_limit]
        else:
            entries = all_entries

        if len(entries) < total_verb_count:
            # The crawlable "Full verb list" (issue #160) is built from the same capped list, so the verbs past
            # VERBS_PAGE_LIMIT would again be reachable only through the sitemap.
            log.warning(
                "VERBS_PAGE_LIMIT_HIDES_VERBS language=%s shown=%d total=%d",
                selected_language,
                len(entries),
                total_verb_count,
            )

        verbs_js = [_build_verb_item(e) for e in entries]

        recent_docs = list_verbs_recent(language=selected_language, limit=RECENT_VERBS_LIMIT)
        known_ids = {v["id"] for v in verbs_js}
        recent_ids = [d["verb_id"] for d in recent_docs if d.get("verb_id") in known_ids]
    else:
        # ui (not the study language) is the only locale guaranteed to have
        # a verbs.sort_az key for a not-yet-registered Plus language.
        sort_az_label = ui.get("verbs.sort_az", "A → Z")
        total_verb_count = 0
        verbs_js = []
        recent_ids = []

    ui_strings: dict[str, str] = {
        "verbs.count_one": ui["verbs.count_one"],
        "verbs.count_other": ui["verbs.count_other"],
        "verbs.empty_state": ui["verbs.empty_state"],
        "verbs.filter_recent": ui["verbs.filter_recent"],
        "verbs.load_more": ui["verbs.load_more"],
        # Auth button labels -- always included so auth.js can localize the
        # Login/Logout button regardless of whether the practice loop is on.
        "auth.login": ui["auth.login"],
        "auth.logout": ui["auth.logout"],
        # Login-nudge copy -- always included (not gated behind any
        # condition here) since login_nudge_card.js and practice_loop.js's
        # showWrapUp() decide at render time, client-side, whether either
        # surface actually shows; both need the strings present regardless.
        "login_nudge.badge": ui["login_nudge.badge"],
        "login_nudge.progress": ui["login_nudge.progress"],
        # Rate-nudge copy (practice wrap-up modal, Android only, decided client-side).
        "rate_nudge.text": ui["rate_nudge.text"],
        "rate_nudge.cta": ui["rate_nudge.cta"],
        "home.install_hint_dismiss": ui["home.install_hint_dismiss"],
    }

    if "verbs.count_few" in ui:
        ui_strings["verbs.count_few"] = ui["verbs.count_few"]

    ui_strings.update(
        {
            "practice.label": ui["practice.label"],
            "practice.start": ui["practice.start"],
            "practice.start_mixed": ui["practice.start_mixed"],
            "practice.in_progress": ui["practice.in_progress"],
            "practice.continue": ui["practice.continue"],
            "practice.abandon": ui["practice.abandon"],
            "practice.gate_title": ui["practice.gate_title"],
            "practice.gate_body": ui["practice.gate_body"],
            "practice.gate_cta": ui["practice.gate_cta"],
            "practice.gate_note": ui["practice.gate_note"],
            "practice.gate_dismiss": ui["practice.gate_dismiss"],
            "practice.listens_decrease": ui["practice.listens_decrease"],
            "practice.listens_increase": ui["practice.listens_increase"],
            "practice.wrap_up": ui["practice.wrap_up"],
            "practice.learned_prompt": ui["practice.learned_prompt"],
            "practice.done": ui["practice.done"],
            "practice.size_unit": ui["practice.size_unit"],
            "practice.listens_unit": ui["practice.listens_unit"],
            "help.hint_label": ui["help.hint_label"],
            "help.practice": ui["help.practice"],
            "help.session_size": ui["help.session_size"],
            "help.listens": ui["help.listens"],
        }
    )

    raw_search = (search or "").strip()
    notice_text = raw_search if str(not_available) == "1" else None
    search_value = raw_search if str(not_available) == "1" else ""
    generating_verb = notice_text if (notice_text and generating == 1) else None
    garbage_query = notice_text if (notice_text and garbage == 1 and not generating_verb) else None
    not_a_verb_query = notice_text if (notice_text and not_a_verb == 1 and not generating_verb) else None

    verbs_return_to_encoded = quote(f"/verbs?language={selected_language}&ui_language={ui_lang}", safe="")
    response = templates.TemplateResponse(
        request,
        "verbs.html",
        context={
            "request": request,
            **static_page_meta(
                ui,
                "seo.verbs",
                canonical_verbs_url(selected_language),
                # Empty/unknown ?language= silently falls back to a default: noindex it rather than
                # canonicalizing a duplicate of that default's page (issue #119).
                noindex=bool(set(request.query_params) & NOINDEX_STATE_PARAMS)
                or not entitled
                or not language
                or language not in plugins,
            ),
            "ui": ui,
            "og_image": share_og_image_url(selected_language) if entitled else "",
            "og_image_width": OG_IMAGE_WIDTH,
            "og_image_height": OG_IMAGE_HEIGHT,
            "share_url": share_verbs_url(selected_language) if entitled else "",
            "share_text": (
                ui["share.text"].format(language=study_language_label(selected_language, plugins, ui))
                if entitled and is_shareable_language(selected_language)
                else ""
            ),
            "ui_json": json.dumps(ui_strings, ensure_ascii=False),
            "ui_lang": ui_lang,
            "html_dir": html_dir,
            "selected_language": selected_language,
            "sort_az_label": sort_az_label,
            "verbs_json": json.dumps(verbs_js, ensure_ascii=False),
            "verb_links": verb_link_items(selected_language, ui_lang, verbs_js),
            "verb_links_title": ui["verbs.all_list"],
            "verb_links_lang": html_lang_for(selected_language),
            "recent_json": json.dumps(recent_ids, ensure_ascii=False),
            "lang_json": json.dumps(selected_language),
            "notice_text": notice_text,
            "search_value": search_value,
            "generating_verb": generating_verb,
            "garbage_query": garbage_query,
            "not_a_verb_query": not_a_verb_query,
            "search_mode": search_mode or "native",
            "badge_compact_threshold": settings.badge_compact_threshold,
            "practice_requires_sign_in": settings.practice_requires_sign_in,
            "total_verb_count": total_verb_count,
            "verbs_display_batch": settings.verbs_display_batch,
            "firebase_web_config_json": (settings.firebase_web_config_json),
            "verbs_return_to": quote(f"/verbs?language={selected_language}&ui_language={ui_lang}", safe="/"),
            # An entitled user never sees the notice, even with a stale plus_required=1 in the URL
            # (e.g. they were redirected here signed out, then signed in on this page).
            "plus_required": not entitled,
            "plus_required_message": ui["verbs.plus_required"].format(
                language=study_language_label(selected_language, plugins, ui)
            ),
            "plus_request_btn": ui["plus.request_btn"],
            "plus_feedback_href": (
                f"/feedback?page=plus&language={quote(selected_language, safe='')}&ui_language={quote(ui_lang, safe='')}"
                f"&return_to={verbs_return_to_encoded}"
            ),
        },
    )

    return response


def _build_verb_item(entry: object, ui_lang: str = "") -> dict[str, object]:
    lemma = getattr(entry, "display_lemma", None) or getattr(entry, "lemma", "")
    if isinstance(lemma, dict):
        lemma = lemma.get("imperfective") or lemma.get("perfective") or ""
    morph = getattr(entry, "morph", None) or {}
    item: dict[str, object] = {
        "id": entry.id,  # type: ignore[attr-defined]
        "lemma": str(lemma),
        "created_at": entry.created_at,  # type: ignore[attr-defined]
    }
    if morph.get("root"):
        item["root"] = str(morph["root"])
    if ui_lang:
        translations = getattr(entry, "lemma_translations", None) or {}
        item["translation"] = translations.get(ui_lang, "")
    return item


@router.get("/api/verbs", response_class=JSONResponse)
def api_verbs(
    request: Request,
    language: str = Query(...),
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    include_translations: bool = Query(False),
) -> JSONResponse:
    if not can_study(language, get_session_uid(request)):
        # The verbs.html client-side pager calls this endpoint directly --
        # gating only the page render would be pointless if this stayed open.
        return JSONResponse({"detail": "Forbidden"}, status_code=403)

    # Opt-in: only the CSV export flow (verbs_export.js) needs the translation
    # field -- keep it off the regular show-more/back-nav pagination payload.
    ui_lang = resolve_ui_language(request) if include_translations else ""
    all_entries = load_entries_for_language(language=language)
    total = len(all_entries)
    sorted_entries = sorted(all_entries, key=lambda e: e.rank)
    page = sorted_entries[offset : offset + limit]
    verbs = [_build_verb_item(e, ui_lang) for e in page]

    return JSONResponse(
        {
            "verbs": verbs,
            "total": total,
            "has_more": offset + limit < total,
        }
    )
