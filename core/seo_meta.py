"""Page title / meta description / canonical / Open Graph values (issues #102, #104). Pure logic.

Templates receive these as plain strings and Jinja autoescape handles the HTML escaping.

No hreflang on purpose: the ui_language variants of a page are the same URL with a query param
(resolved from localStorage / Accept-Language), not real localized pages, so alternates would be wrong.
"""

from __future__ import annotations

import json
from urllib.parse import quote

from core.sitemap_service import canonical_learn_url, learn_path, public_base_url

TITLE_MAX = 60
DESCRIPTION_MAX = 155
SITE_NAME = "VerbBoard"

_DEFAULTS = {
    "seo.learn_title": "Conjugation of {lemma}: all tenses with audio | VerbBoard",
    "seo.learn_title_short": "{lemma}: conjugation and audio | VerbBoard",
    "seo.learn_title_min": "{lemma} | VerbBoard",
    "seo.learn_desc": "{lemma} ({translation}): {language} verb conjugation in all tenses, with example sentences and audio.",
    "seo.learn_desc_plain": "{lemma}: {language} verb conjugation in all tenses, with example sentences and audio.",
    "seo.learn_desc_short": "{lemma}: {language} verb conjugation with audio.",
}


def truncate_at_word(text: str, limit: int) -> str:
    """Cut to at most `limit` characters at a word boundary, adding an ellipsis when something was removed."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    if " " in cut and text[limit - 1] != " ":
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,.;:/-") + "…"


def lemma_text(lemma: object) -> str:
    """Plain lemma string; a Russian aspect pair dict becomes 'imperfective / perfective'."""
    if isinstance(lemma, dict):
        return f"{lemma.get('imperfective', '')} / {lemma.get('perfective', '')}"
    return str(lemma)


def _t(ui: dict[str, str], key: str) -> str:
    return ui.get(key) or _DEFAULTS[key]


def learn_title(ui: dict[str, str], lemma: str) -> str:
    for key in ("seo.learn_title", "seo.learn_title_short", "seo.learn_title_min"):
        candidate = _t(ui, key).format(lemma=lemma)
        if len(candidate) <= TITLE_MAX:
            return candidate
    template = _t(ui, "seo.learn_title_min")
    overhead = len(template.format(lemma=""))
    return template.format(lemma=truncate_at_word(lemma, max(TITLE_MAX - overhead, 4)))


def learn_description(ui: dict[str, str], lemma: str, translation: str, language_name: str) -> str:
    keys = (["seo.learn_desc"] if translation else []) + ["seo.learn_desc_plain", "seo.learn_desc_short"]
    for key in keys:
        candidate = _t(ui, key).format(lemma=lemma, translation=translation, language=language_name)
        if len(candidate) <= DESCRIPTION_MAX:
            return candidate
    fallback = _t(ui, "seo.learn_desc_short")
    overhead = len(fallback.format(lemma="", language=language_name))
    return fallback.format(lemma=truncate_at_word(lemma, max(DESCRIPTION_MAX - overhead, 4)), language=language_name)


def learn_meta(
    ui: dict[str, str],
    *,
    language: str,
    verb_id: str,
    lemma: str,
    translation: str,
    language_name: str,
    is_candidate: bool,
) -> dict[str, object]:
    """Template variables for the /learn head. Candidate previews are noindex and carry no canonical/og:url."""
    title = learn_title(ui, lemma)
    description = learn_description(ui, lemma, translation, language_name)
    canonical = "" if is_candidate else canonical_learn_url(language, verb_id)
    return {
        "meta_title": title,
        "meta_description": description,
        "canonical_url": canonical,
        "og_url": canonical,
        "noindex": is_candidate,
    }


def static_page_meta(
    ui: dict[str, str],
    key_prefix: str,
    canonical: str,
    *,
    noindex: bool = False,
    default_title: str = SITE_NAME,
) -> dict[str, object]:
    """Home / verbs / about: title and description from `{key_prefix}_title` / `{key_prefix}_desc` i18n keys.

    `canonical` is the absolute canonical URL ("" for none). A noindex page never gets a canonical or og:url
    (issue #119: do not mix noindex with canonical).
    """
    url = "" if noindex else canonical
    return {
        "meta_title": ui.get(f"{key_prefix}_title") or default_title,
        "meta_description": ui.get(f"{key_prefix}_desc", ""),
        "canonical_url": url,
        "og_url": url,
        "noindex": noindex,
    }


# Search-miss / error signal params: a home or /verbs page rendered for one of these is a transient state.
NOINDEX_STATE_PARAMS = frozenset({"not_available", "generating", "not_a_verb", "garbage", "queued", "plus_required"})


PLAY_LISTING_URL = "https://play.google.com/store/apps/details?id=com.verbboard.app"
_SITE_ALTERNATE_NAMES = ("VerbBoard app", "verbboard.com")


def website_jsonld() -> dict[str, object]:
    """schema.org entity graph for the home page (issue #157): WebSite plus the SoftwareApplication it describes.

    No SearchAction (the site search is not a crawlable URL template), no ratings or user numbers, and `sameAs`
    holds only the Play listing: add a profile URL only once it really exists.
    """
    base = public_base_url()
    return {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "WebSite",
                "@id": f"{base}/#website",
                "name": SITE_NAME,
                "alternateName": list(_SITE_ALTERNATE_NAMES),
                "url": f"{base}/",
            },
            {
                "@type": "SoftwareApplication",
                "@id": f"{base}/#app",
                "name": SITE_NAME,
                "url": f"{base}/",
                "logo": f"{base}/static/icons/icon-512x512.png",
                "applicationCategory": "EducationalApplication",
                "operatingSystem": "Web, Android",
                "sameAs": [PLAY_LISTING_URL],
            },
        ],
    }


def verb_link_items(language: str, ui_language: str, verbs: list[dict[str, object]]) -> list[dict[str, str]]:
    """Plain-HTML links to every verb page for the /verbs "Full verb list" (issue #160).

    The /verbs rows are built in JS, so without this a crawler finds the verb pages only through the sitemap
    (Search Console: hundreds "Discovered - currently not indexed"). Hrefs are relative and keep the page's UI
    language; a crawler arrives with the default `en`, which is exactly the canonical form.
    """
    return [
        {
            "href": learn_path(language, str(verb["id"]), ui_language),
            "label": str(verb.get("lemma") or verb["id"]),
        }
        for verb in verbs
    ]


def breadcrumb_jsonld(*, language: str, verb_id: str, lemma: str, language_name: str) -> dict[str, object]:
    """BreadcrumbList: home -> the language's verbs page -> this verb (absolute URLs, canonical verb URL)."""
    base = public_base_url()
    items = [
        (SITE_NAME, f"{base}/"),
        (language_name, f"{base}/verbs?language={quote(language, safe='')}&ui_language=en"),
        (lemma, canonical_learn_url(language, verb_id)),
    ]
    return {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": position, "name": name, "item": url}
            for position, (name, url) in enumerate(items, start=1)
        ],
    }


_JSONLD_ESCAPES = {"<": "\\u003c", ">": "\\u003e", "&": "\\u0026", "\u2028": "\\u2028", "\u2029": "\\u2029"}


def jsonld_script_json(data: dict[str, object]) -> str:
    """JSON safe to place inside <script type=application/ld+json>: no raw <, >, & or line separators."""
    text = json.dumps(data, ensure_ascii=False)
    for char, escaped in _JSONLD_ESCAPES.items():
        text = text.replace(char, escaped)
    return text
