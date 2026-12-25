# VerbBoard

Verb-focused language learning app: conjugation tables, TTS audio, guided practice, and AI-assisted content expansion. Which study languages each tier includes is defined in one place, `core/languages/config.py` (`FREE_STUDY_LANGUAGES`, `PLUS_EXTRA_STUDY_LANGUAGES`); the UI is offered in a smaller set (`UI_LANGUAGES`, same file), so some study languages are study-only with no UI translation.

For the languages in `AUTOGEN_LANGUAGES` (`core/verb_autogen.py`), missing verbs are generated on the spot via AI. For the others, unknown searches become demand signals that drive future verb coverage through a human-reviewed pipeline.

---

## Run locally

```bash
make local-run
```

Open in browser:

```text
http://127.0.0.1:8000
```

---

## Product direction

VerbBoard is evolving from a verb reference tool into a guided learning system driven by real usage signals, persistent progress, and iterative AI-assisted content expansion. Targeting Google Play via TWA (Trusted Web Activity) as a ~50KB Android shell.

The product focuses on:
- guided learning flows with audio-first practice sessions
- spaced repetition built into the practice loop, not a separate review mode
- multilingual conjugation-first UX
- PWA shell with offline fallback; Android browsers get a Google Play link on the home page
- real-world usage feedback loops
- fast iteration and operational simplicity

---

## Current behavior

### Home page
- Select language (`en`, `ru`, `he`, `es`, `it` free; `fr` Plus-only, listed but shows a request-access notice without entitlement)
- Verb of the day: one featured verb per language, deep-linked to the learn page — same pick all day, changes daily
- Search verbs: studied language selected by default; select English to cross-search in your studied language (translated via Gemini)
- Voice selection (`female`, `male`)
- "Get it on Google Play" link (Android browsers only) in place of the old install button
- Share with a friend: a button shares a link to the selected language's verb list (not offered for Plus-only languages)

Visual indicators:
- ★ learned verbs
- tinted background = previously visited

### Learn page
- Conjugation table with TTS audio for every form and example sentence
- 🔎 Jump to example: a form that has a tagged example sentence shows a magnifier; tap it to scroll to and highlight that example (tap again to cycle when there are several). Forms without an example show no button; hidden in fill-in mode
- Switch between female and male voices
- Share with a friend: a button under the language line shares a link to this verb (native share sheet on phones, copy link elsewhere); the link preview shows the language's card
- Inline translations when UI language differs from the verb's language
- Focus filter: hide conjugation rows by gender (masculine / feminine) and number (singular / plural) — Hebrew, Russian, Spanish
- Brazilian Portuguese (pt-BR, free) boards show presente, pretérito perfeito, imperfeito, futuro, condicional, subjuntivo presente, imperfeito and futuro, imperativo (você/nós/vocês), gerúndio and particípio; four slots per tense (eu, ele/ela/você, nós, eles/elas/vocês), no tu/vós
- Italian boards also show the condizionale presente, congiuntivo presente and congiuntivo imperfetto, as bare forms like the other tenses
- Spanish boards also show the conditional, present subjunctive and imperfect subjunctive (-ra form), as bare forms like the other tenses
- Hebrew boards show the imperative (masculine and feminine singular, masculine plural) for verbs that have a natural command form
- French boards also show the conditionnel présent and subjonctif présent (the subjunctive title carries "que…"; rows hold the pronoun + verb form)
- Pronoun reference: a collapsible "Pronouns" panel shows I/you/he-she-it/we/you/they in the verb's language, with translations revealed by the same toggle used for example sentences
- Russian stress marks: for a few verbs whose forms the text-to-speech voice stresses wrongly (e.g. платить, мыть, начать, погнать), the correct stress is marked in the forms and example sentences (audio is unchanged) and a one-line note explains it
- Report an audio problem: a small flag next to each play button lets a signed-in learner flag a clip as the wrong form, wrong stress, cut off/noisy, or other (optional 200-character note); reports are counted per clip for the admin Audio reports page (`/admin/audio-reports`: Open / Confirmed / Resolved tabs, language filter; Confirm, Resolve, Unconfirm)
- Known audio issue: when an admin confirms a report, every learner sees a small amber warning icon next to that form's play button (both voices, forms and examples) saying the audio is not accurate and to read the form instead; the report flag is hidden on it until the admin resolves it
- Fill in the blank: for English, Spanish, Italian, French, Portuguese, Russian and Hebrew verbs with tagged example sentences, a toggle above the examples swaps the verb form in each sentence for an input (labelled with tense and person). Check the answer with Check or Enter, or use Show answer (missing accents still count and the exact spelling is shown; in Russian, stress marks and е/ё are forgiven). Then the full sentence appears with the form highlighted and that row's audio unlocks (translations keep their own toggle, independent of this mode). Open it directly with `?mode=fill`; the mode is not remembered between visits. No sign-in is needed: after you play a clip, a "Test yourself on this verb" card offers a one-tap way in, and signed-out visitors are offered a free Google sign-in to save their progress after a few answers; signed-in learners get answer counts (no sentences) saved to their account progress. Languages are set by `FILL_INLINE_LANGUAGES` (default en,es,it,fr,pt,ru,he)
- Say it aloud (stage only for now, off in production): in Fill in the blank an icon mic lets you say the missing verb instead of typing it, and a separate "Say sentences" exercise next to the Fill button has you read each whole example sentence aloud, every example, not only the ones with a blank (turning one on turns the other off; the verb must be said in its place in the sentence, and one `?` hint explains both exercises; in Read aloud the mic sits beside each example's play button, and report flags are on verb forms only, not example sentences). Your browser's speech service does the listening (the audio goes to Chrome's or Safari's vendor, VerbBoard stores nothing). A miss never counts as a wrong answer: you can retry or type. Available for English, Spanish, Italian, Russian, Hebrew and Turkish where the browser supports it; set by `SPEECH_PRACTICE_ENABLED` and `SPEECH_PRACTICE_LANGUAGES`

### Verbs page
- Browse with filters: new / seen / known / recent
- Practice session entry point
- Export known verbs as a CSV (Anki-importable) — always visible; exports the verbs you marked known, and says so when none are marked yet
- Login nudge: a dismissible sign-in prompt appears for anonymous users who browse and star verbs but never start a practice session
- Share with a friend: a button shares a link to this language's verb list (native share sheet on phones, copy link elsewhere); the friend's browser language picks their UI language, and the link preview shows a card for the language. Not offered for Plus-only languages

---

## Search and demand signals

- Search across infinitives, conjugated forms, and partial matches
- Cross-language: type an English word, select English — Gemini translates and finds the matching verb in your studied language
- For the languages in `AUTOGEN_LANGUAGES` (`core/verb_autogen.py`): missing verbs are generated automatically (Gemini via VertexAI; Claude for Russian), no admin review, added directly to the live verb set within ~30 seconds
- For languages outside `AUTOGEN_LANGUAGES`: unknown searches are logged as demand signals for human-reviewed AI generation
- Human-reviewed workflow: admin reviews signals, Claude + Gemini generate candidate, human promotes to live verbs

---

## Guided learning experience

- Practice sessions of 3, 6, or 9 verbs; configurable audio listens per verb (3 / 5 / All)
- Verbs you've seen but haven't marked as learned keep coming back: up to a third of each practice session is reserved for them, longest-waiting first, so a verb you're stuck on can't go many sessions without resurfacing
- Audio listening required before advancing to the next verb, with no bypass
- Practice needs no account: anyone can start a session, and signing in with Google (free) at the end saves the progress and badges across devices (a server setting can restore the sign-in-to-start gate)
- Complete a session to earn a badge
- Fill-the-form practice (`/practice/fill`, reachable by URL only; verb pages use the inline fill mode instead): short sessions of 8 example sentences with the conjugated verb blanked out. You see the tense, the person and the verb's infinitive, then type the form. Audio and translation stay hidden until you answer. Grading is forgiving about case, accents (the exact answer is still shown), Hebrew vowel points, Russian ё and stress marks, Turkish dotless i, French pronoun prefixes and "/" alternatives
- Choose the pool for fill-the-form practice: all verbs, or only verbs you have seen or marked known (the default once you have at least five). Sentences you answered correctly recently come later
- Fill-the-form practice is available for English, Spanish, Italian, French, Portuguese, Russian, Hebrew and Turkish. No sign-in needed; signed-in learners also get their fill-practice counts saved to their account
- Anonymous users earning a badge see a one-tap sign-in prompt in the completion screen, so progress isn't lost if the device changes
- Learning badges and persistent progress tracking
- Cross-device sync for authenticated users
- Spaced repetition on the free tier: marking a verb known (star toggle) enters it into a Leitner box ladder (1 / 3 / 7 / 16 / 35 day intervals). Due verbs are quietly mixed back into a normal practice session -- capped at roughly a third of the session -- and resurface with a simple "Recalled it" self-report -- Next still requires listening to the audio first, and there is no separate down-signal. There is no separate review screen, no notifications, and no streak pressure to drive it.

---

### Login and cross-device sync
- Google sign-in via Firebase Auth; if a sign-in attempt fails (closed or blocked popup, no connection, blocked scripts) a short message in the visitor's language explains what happened and offers Try again
- By default, progress stays on the current device only
- Sign in to sync seen verbs, known verbs, practice badges, and spaced-repetition state across devices
- Words learned and badges earned before signing in are preserved on first login
- On Android browsers, sign-in is a single tap straight to Google; iPhone and the installed app use a short sign-in page

---

## PWA / Mobile

- PWA manifest, service worker, and icons in `app/static/`
- 4-tab icon-only bottom nav on mobile: Back / Verbs / Search / Home
- "New version available" banner (en/ru/es/he) with an Update button when the service worker finds a newer release; never reloads on its own
- Google Play link on Android browsers (`pwa.js` shows `#play-link`; hidden in the app, on iOS and on desktop)
- Voluntary "Rate on Google Play" line on the About and Feedback pages: Android only (browser and the installed app), hidden on iOS, desktop and in-app WebViews, never a popup or prompt; taps are counted on the Reports page
- "Rate on Google Play" row after the second completed practice and again after the fifth Verb of the Day is opened (any language): Android only, at most twice per device (30 days apart), never again after a tap, never incentivized
- Three-branch sign-in: standalone PWA → new tab, mobile browser → `/auth/signin`, desktop → popup
- `/privacy` page for Google Play OAuth consent screen
- Digital Asset Links at `/.well-known/assetlinks.json` (TWA fingerprint required for Play)

---

## State persistence

- Language and UI language travel as URL query params (no cookies — Firebase Hosting CDN strips all except `__session`)
- Voice, seen / known / practice state stored in localStorage per language
- Authenticated users sync state to Firestore (`user_progress`, `user_practice`)

---

## Architecture

- **FastAPI + server-rendered UI** — application layer; Jinja2 templates, vanilla JS + CSS
- **Firestore** — primary verb store, user progress, entitlements, and candidate pipeline
- **GCS** — audio cache (on-demand TTS → persistent storage)
- **Cloud Run** — stateless deployment/runtime layer
- **Firebase Auth** — Google sign-in and identity management
- **Anthropic Claude + GCP Vertex AI Gemini** — AI-assisted conjugation, example generation, translation, and cross-language search

> **GCP requirement:** Cloud Run service account needs `roles/aiplatform.user` to call Vertex AI for cross-language search translation.

See `ARCHITECTURE.md` for the full request lifecycle, data flows, and consistency audit.

---

## Editions

One Docker image, config-only difference between free and Plus -- no code fork, no second deployment stage. Stage runs `EDITION=plus` to exercise both code paths; prod runs `EDITION=free` explicitly.

- `EDITION` -- `free` (default) or `plus`
- `STUDY_LANGUAGES` -- CSV of language codes; defaults to `FREE_STUDY_LANGUAGES` on free and `ALL_STUDY_LANGUAGES` on Plus (both in `core/languages/config.py`)
- `APP_NAME` / `APP_SHORT_NAME` -- default `VerbBoard`
- `ANDROID_PACKAGE_NAME` / `ANDROID_CERT_FINGERPRINTS` -- drive `/.well-known/assetlinks.json`, so a future Plus Android listing can serve its own package + signing fingerprint from the same codebase
- `ON_DEMAND_EXAMPLES_ENABLED` -- defaults to `edition == "plus"`, independently overridable as a cost kill switch

`core/editions.py` filters the language-plugin registry (`core/registry.py`, unchanged, edition-agnostic) down to what the active edition allows via `active_study_plugins()` / `is_study_language()`. With zero env vars set, this is a no-op: free-edition behavior is unchanged.

Seven study languages are free (French since 2026-09-30; Brazilian Portuguese from its 2026-11-09 launch); Turkish is the one Plus-only language (`PLUS_EXTRA_STUDY_LANGUAGES = ("tr",)`), there to exercise the gating below. Study languages outside `FREE_STUDY_LANGUAGES` (i.e. `PLUS_EXTRA_STUDY_LANGUAGES`) are gated Plus-only via `core/entitlements.py`: `can_study(language, uid)` checks `user_entitlements/{uid}` in Firestore and is enforced on `/learn`, `/verbs`, `/audio`, both search endpoints, and `/api/preferences`. Plus-only languages are still LISTED in the home language picker on every edition, labelled e.g. "French (Plus)" (`picker_study_plugins()` in `core/editions.py`); choosing one without the entitlement -- anonymous or signed in, never via the sign-in page -- lands on `/verbs?language=fr&plus_required=1` with a "Plus version only, request access via Feedback" notice linking to `/feedback?page=plus`. A signed-in user can request access from that page (Google account, contact email, optional 300-character note, one request per language); the admin sees a "Plus request" badge with a Grant link in the feedback list, and the request is marked granted when the entitlement is saved. Entitlement grants are manual today -- an admin sets a record via `/admin/entitlements` (`user_entitlements/{uid}.status == "active"`, checked with a 60s TTL cache, fails open on a Firestore read error since this gates content, not sensitive data). No billing integration yet; the record schema reserves fields (`product_id`, `purchase_token`, `expires_at`) for when one exists.

---

## Spaced repetition

Anki-style, Leitner box ladder, built directly into the practice loop -- no separate review screen. A verb enters the ladder the first time it's marked known; recalling it correctly promotes it one box (`LEITNER_INTERVAL_DAYS = (1, 3, 7, 16, 35)` in `core/progress/models.py`), missing it resets it. The only signal is a binary self-report during a normal practice session, not graded recall quality. Due verbs are computed client-side from data already fetched on login -- no background job, no scheduler. Server state lives on the existing per-verb progress document (`srs_box` / `srs_due_at` / `srs_reviewed_at`), no new collection. Sync is last-write-wins by review timestamp, deliberately different from the union-merge-never-delete rule used for seen/known state, because SRS state can legitimately move backward across devices.

---

## Demand-driven generation pipeline

Two tracks depending on language.

**Automatic (`AUTOGEN_LANGUAGES`):** a search miss triggers generation inline (Gemini via VertexAI; Claude for Russian) and the verb is promoted directly to the live set within ~30 seconds, with examples and the verb itself translated into the other UI languages (Hebrew translations use Claude). No admin review.

**HE/RU/IT/FR (human-reviewed):**

1. Unknown search logged as a demand signal
2. Admin reviews and classifies signals
3. Claude + Gemini generate structured verb data: conjugation, examples, morphology, and translations
4. Candidate previewed directly inside the live learning UX
5. Human-reviewed candidate promoted into the live verb set

AI model routing: Haiku (`claude-haiku-4-5-20251001`) for English, Sonnet (`claude-sonnet-4-6`) for every other language.

---

## Operational quality

- Stage → prod deployment promotion flow
- Smoke tests and Playwright E2E validation gates
- Audio cache audit tooling
- Deterministic verb ID validation and collision audits
- Production telemetry and usage analytics; the admin Reports page (`/admin/reports`, date-ranged) shows a usage summary (bots counted separately), engagement (Verb of the Day clicks, practice, sign-in gate), sign-in attempts (taps, accounts created, failed attempts by error code), UI-language picks and top searched verbs
- Feedback form spam filter: a hidden honeypot field and a small blocklist of spam email domains (starting with `formtests.info`); matching submissions are dropped silently
- `/robots.txt` and `/sitemap.xml` for search engines: prod disallows `/admin`, `/audio`, `/api`, `/auth`, `/feedback` and `/__/` and lists the sitemap (home, About and every free-language verb page); stage and local disallow everything
- Search snippets and link previews: every verb page has a descriptive title ("Conjugation of {verb}: all tenses with audio"), a meta description, Open Graph/Twitter tags and one canonical URL per verb (UI-language and navigation variants are folded into it); home, Verbs and About have localized titles and descriptions and one canonical URL each (Verbs per study language; empty or unknown language is noindex). The home title and description lead with "VerbBoard", the home page carries WebSite and SoftwareApplication structured data, and About opens with a one-paragraph definition ("VerbBoard (one word, capital V and B) is a verbs-only language learning app...") so search engines can tell the brand apart from similar-looking names. The Verbs page also ends with a collapsed "Full verb list" of plain links to every verb, so search engines can reach each verb page without running scripts
- Admin Reports page (`/admin/reports`): pick a from/to date range (or "since invite"), see registered-user and Google Play app (TWA) session counts and percentages, a daily trend, and compare against the previous period, plus signed-in retention by weekly cohort (came back after 1, 7 and 30 days); every 3 weeks a Cloud Scheduler job records a "Persona review due" note with the last 21 days of figures, shown as a banner on the admin pages and sent by email through a Cloud Monitoring alert (owner-run setup: `make gcp-setup-persona-review`); the Personas admin page (`/admin/personas`) shows the open review with a Mark done button, the marketing personas with their claim status and evidence, how those claims changed between reviews, and the review history (snapshots are published with `make persona-publish`)

---

## Development

### Linting

```bash
make lint        # ruff check + ruff format --check + mypy, no tests
```

### Pre-commit

```bash
pip install pre-commit
pre-commit install
pre-commit run --all-files   # also runs the full pytest suite
```

### Testing

```bash
make test        # all tests
make test-unit   # unit only (fast)
```

---

## Lexicon

As of 2026-04-30, Lexicon JSON is retained only for:
- local development
- Firestore import/backfill workflows

Runtime stage/prod environments read directly from Firestore.

---

## Planned work

`PRODUCT_BACKLOG.md` and `PRODUCT_ROADMAP.md` are frozen historical records as of 2026-09-01. New work is tracked as GitHub Issues on the repo (labeled `free` / `plus` / `engineering` / `needs-scoping`), not in either file.

---

## License

Copyright (c) 2026 Katya Notkin. All rights reserved. This is proprietary software; the source is visible for reference only. See `LICENSE`.
