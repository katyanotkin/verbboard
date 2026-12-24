# Speech exercise: design draft (issue #130)

Status: draft for owner review, 2026-12-23. Nothing is built. The owner will test on stage first, so the whole feature ships behind a flag that is ON only on stage.

## 1. What it is

The learner sees an example sentence with the target verb form blanked and a label (tense and person), exactly as in "Fill in the blank", but **says** the missing form instead of typing it. The app compares what the browser heard with the answer and shows correct, close or wrong.

Why this first: it reuses the existing items (`target` offsets, labels, alternatives) and the grader (`app/static/fill_grade.js`). No new vendor (browser Web Speech API), no new data.

Not in v1: whole-sentence reading, pronunciation scoring, listen-and-repeat (see section 8).

## 2. Honest limits (read before deciding)

- A recognizer tells us **what it understood**, not how good the pronunciation was. A pass means "a machine heard the right word". Do not call it pronunciation feedback.
- It is a language model: it prefers likely words. A learner who says a wrong but unlikely form may be heard as the likely one (false pass), and a correct but rare form may be misheard (false fail). Only stage testing shows how often.
- Homophones. French `parle / parles / parlent` sound identical, so the exercise cannot test the ending. Same for some Spanish and Italian pairs. Proposal: v1 languages are **en, es, it, ru**; fr only after the stage test shows it is usable. Hebrew and Turkish stay out (weak recognition, as in #130).
- Support is uneven (section 4). The feature must disappear cleanly where it does not work.

## 3. Where it lives

Inside the existing inline fill mode on `/learn`, not a new page:

- Next to each fill input a mic button, shown only when the browser supports recognition and the language is enabled.
- Tap, speak, the transcript appears in the input (so the learner can fix it by typing), and the normal grading and feedback path runs. One code path for typed and spoken answers.
- `/practice/fill` (the by-URL page) is untouched.

Rejected: a separate "Say it" mode (a second exercise to maintain for the same items), and a mic on conjugation rows (no item, nothing to grade against).

## 4. Browser support (website and Play TWA confirmed by the PoC, see section 11; iOS Safari untested)

| Surface | Expectation |
|---|---|
| Chrome desktop and Android | `webkitSpeechRecognition` works; audio goes to Google; needs network |
| Play TWA | runs in Chrome, should work, but microphone permission inside a TWA is the main unknown; test on a device |
| iOS Safari | exists since iOS 14.5, depends on Siri and Dictation being on, flaky; treat as best effort |
| Firefox | no support, feature hidden |
| In-app browsers and WebViews | hidden (same user-agent check the sign-in gate uses) |

Feature detect: `window.SpeechRecognition || window.webkitSpeechRecognition`. If absent, render nothing and send no events beyond the support beacon.

## 5. Grading

- Language tags: en-US, es-ES, it-IT, ru-RU (fr-FR later), from one table in one place.
- Request `maxAlternatives = 5`; accept if **any** alternative grades correct or accent via `VerbBoardFillGrade.grade`.
- New pure helper `speech_normalize` (new small file, Node-tested): strip punctuation and trailing periods the recognizer adds, collapse spaces, map spelled numerals if any. The transcript may contain more words than the target (the learner says the pronoun): accept a transcript whose last word matches, reusing the French pronoun-prefix idea generalized to the language's pronoun table.
- Leniency: the same accent forgiveness as typing, owner decision already made for fill. Revisit per language after the stage test, with the linguist.

## 6. Privacy and permissions

- The browser sends audio to its vendor (Google on Chrome, Apple on Safari). We receive only text, store nothing, send nothing to our server except counters.
- First tap shows one line before the browser's permission prompt: what happens to the audio. Add a sentence to `privacy.html`.
- Denied permission: show a short "microphone blocked" note under the input and stop offering the button for the page load. Typing always works.

## 7. Analytics and the stage test

Set-once session flags, same pattern as `test_card_*` (`POST /api/analytics/practice_event`, `_ENGAGEMENT_FLAGS`, labels in `admin_report.js`):

- `speech_supported` (feature detected on a fill-capable page, so we learn reach)
- `speech_started` (first mic tap)
- `speech_answered` (first graded spoken answer)

**Stage debug aid:** `?speechdebug=1` shows the raw alternatives and confidence under each spoken answer. That is how the owner tells us, per device and language, where it fails. Stage only; the flag also gates it.

Decision rule for prod: keep a language if on stage most deliberate correct attempts pass on a first try and a deliberately wrong form is mostly rejected. The owner's device notes plus `speechdebug` output are the evidence. Numbers to be agreed after the first tests.

## 8. Rollout: stage first

- New settings in `core/settings.py` (pattern of `FILL_PRACTICE_*`): `SPEECH_PRACTICE_ENABLED` (default **false**), `SPEECH_PRACTICE_LANGUAGES` (default `en,es,it,ru`), and `SPEECH_PRACTICE_PLUS_ONLY` (default false, decided later). Rendered to the page like `VB_PRACTICE_REQUIRES_SIGN_IN`.
- Stage turns it on through `cloudbuild.stage.yaml` and the Makefile stage env vars. Prod env lists are explicit, so prod stays off until someone adds the variable there. Promotion alone does not enable it.
- Stage and prod share Firestore; the feature writes only session flags, so that is harmless.
- Slices:
  - **Slice 0 (stage):** mic on the fill input, grading, debug line, support beacon. Enough for the owner to test on devices.
  - **Slice 1:** analytics flags and Reports labels, privacy line, permission-denied states, tests.
  - **Slice 2 (only if the recognizer proves reliable):** listen-and-repeat (play the clip, learner repeats it). Different exercise, separate design.

## 9. Tests

- Node: `speech_normalize` and alternative selection (as `tests/test_fill_grade.py`).
- Playwright: stub `SpeechRecognition` with a fake class that emits chosen transcripts; assert button hidden when unsupported, spoken pass and fail paths, denied permission, flag off renders nothing.
- Settings render test (as `tests/test_practice_gate_setting.py`).
- Real recognition quality cannot be unit tested: that is the stage test.

## 10. Open decisions for the owner

1. v1 languages: en, es, it, ru, with fr after the stage test. OK?
2. Say the word only (proposed), or also accept the pronoun before it? Proposed: accept both.
3. Plus-only or free in prod? #130 says Plus first. Decide after stage; the flag supports both.
4. Is "recognizer heard it" enough value to show as an exercise, given section 2? The stage test answers this; no need to decide now.
5. Service worker: new JS files in `PRECACHE` mean an `sw.js` cache bump on that commit.

## 11. PoC findings (2026-12-24, issue #166)

Mock board at `/poc/speech`, one word per language, one speaker, owner's Android device. Works on the website and inside the Play app (the app reached the board through the five-tap entry on /terms). The first Mic tap raises the browser's microphone prompt and recognition proceeds; no separate permission step is needed.

| Language | Word | Result |
|---|---|---|
| en | speaks | pass (first result event said "Speak", then "Speaks" twice) |
| es | hablo | pass, 0.92 |
| it | parlo | pass only because `parlo` was a lower alternative; top transcript was `parla` |
| fr | parle | fail, heard `parler` (homophone) |
| pt | falo | fail, heard `falou`; always no match according to the owner |
| ru | говорю | pass, 0.93 |
| he | מדבר | pass, 0.91 |
| tr | konuşuyorum | pass, 0.90 |

Consequences for the design:
- Only the top alternative carries a confidence; the rest show 0. Accepting any alternative is lenient and can pass a different form (it: parla for parlo). Decide strict (top only) or lenient per language; strict is the honest default for person endings.
- Silent drops happen (`speechstart` then `end`, no result, no error). The exercise needs a "didn't catch that, try again" message and must not count it as a wrong answer.
- One utterance can fire several result events with different text. Use only the final one.
- fr is out of v1 (homophones). pt is out until a second look: it failed every time for the owner. Possible causes to check: pt-BR versus pt-PT tag, final -o heard as -ou, the single word chosen.
- Hebrew, Turkish and Russian worked, so the #130 exclusion of he and tr is worth revisiting.
- iOS Safari was not tested.
