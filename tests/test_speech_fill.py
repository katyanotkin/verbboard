"""Unit tests: say-it-aloud matching and the SpeechRecognition wrapper (app/static/speech_fill.js, issue #167).

Run through a Node subprocess like tests/test_fill_grade.py; SpeechRecognition is a fake global.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"
SPEECH_JS = STATIC / "speech_fill.js"
GRADE_JS = STATIC / "fill_grade.js"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

_MATCH_HARNESS = r"""
const cases = JSON.parse(process.argv[4]);
const grade = require(process.argv[2]);
const speech = require(process.argv[3]);
process.stdout.write(JSON.stringify(cases.map(function (c) {
  if (c.kind === 'word') return speech.matchWord(grade, c.lang, c.said, c.answer, c.alts || []);
  return speech.matchSentence(grade, c.lang, c.said, c.sentence, c.answer, c.alts || [], c.position);
})));
"""

_LISTEN_HARNESS = r"""
const scenarios = JSON.parse(process.argv[2]);
function result(transcripts) {
  return { length: transcripts.length, ...Object.fromEntries(transcripts.map((t, i) => [i, { transcript: t, confidence: 0.9 }])) };
}
let instances = [];
let behavior = null;
class FakeRecognition {
  constructor() { this.calls = []; instances.push(this); }
  start() {
    this.calls.push('start');
    const rec = this;
    setTimeout(function () { behavior(rec); }, 0);
  }
  stop() {
    this.calls.push('stop');
    if (this.pending) this.onresult({ results: [result(this.pending)] });
    this.onend();
  }
  abort() {
    this.calls.push('abort');
    this.onerror && this.onerror({ error: 'aborted' });
    this.onend();
  }
}
const behaviors = {
  twoResults: (r) => { r.onresult({ results: [result(['first']), result(['second', 'alt'])] }); r.onend(); },
  silent: (r) => { r.onend(); },
  errorThenEnd: (code) => (r) => { r.onerror({ error: code }); r.onend(); },
  waitForStop: (r) => { r.pending = ['said it']; },
  waitForAbort: (r) => { r.pending = ['said it']; },
  startThrows: null,
};
async function run(s) {
  instances = [];
  delete globalThis.SpeechRecognition;
  delete globalThis.webkitSpeechRecognition;
  if (s.ctor === 'standard') globalThis.SpeechRecognition = FakeRecognition;
  if (s.ctor === 'webkit') globalThis.webkitSpeechRecognition = FakeRecognition;
  const b = s.behavior || '';
  behavior = b.startsWith('error:') ? behaviors.errorThenEnd(b.slice(6)) : behaviors[b];
  const speech = require(process.argv[1]);
  const out = { supported: speech.supported() };
  const promise = speech.listen(s.lang || 'es');
  if (s.then === 'stop') setTimeout(speech.stop, 5);
  if (s.then === 'abort') setTimeout(speech.abort, 5);
  try {
    const res = await promise;
    out.ok = res;
  } catch (e) {
    out.err = e.code;
  }
  const rec = instances[0];
  if (rec) { out.lang = rec.lang; out.max = rec.maxAlternatives; out.interim = rec.interimResults; out.calls = rec.calls; }
  return out;
}
(async function () {
  const outs = [];
  for (const s of scenarios) outs.push(await run(s));
  process.stdout.write(JSON.stringify(outs));
})();
"""


def _matches(cases):
    proc = subprocess.run(
        ["node", "-e", _MATCH_HARNESS, "x", str(GRADE_JS), str(SPEECH_JS), json.dumps(cases)],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def _listens(scenarios):
    proc = subprocess.run(
        ["node", "-e", _LISTEN_HARNESS, str(SPEECH_JS), json.dumps(scenarios)],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def _word(lang, said, answer, alts=None):
    return {"kind": "word", "lang": lang, "said": said, "answer": answer, "alts": alts or []}


def _sentence(lang, said, sentence, answer, alts=None):
    return {"kind": "sentence", "lang": lang, "said": said, "sentence": sentence, "answer": answer, "alts": alts or []}


WORD_CASES = [
    (_word("es", "hablo", "hablo"), "correct"),
    (_word("es", "yo hablo", "hablo"), "correct"),
    (_word("es", "Yo hablo.", "hablo"), "correct"),
    (_word("es", "¡Hablo!", "hablo"), "correct"),
    (_word("es", "Habló", "hablo"), "accent"),
    (_word("it", "parla", "parlo"), "wrong"),
    (_word("es", "", "hablo"), "empty"),
    (_word("es", "  ... ", "hablo"), "empty"),
    # Multi-word answers (compound tenses), with and without a leading pronoun
    (_word("es", "ha hablado", "ha hablado"), "correct"),
    (_word("es", "él ha hablado", "ha hablado"), "correct"),
    (_word("es", "ha hablando", "ha hablado"), "wrong"),
    # Hebrew: niqqud ignored, maqaf is a word separator
    (_word("he", "הולך", "הוֹלֵךְ"), "correct"),
    (_word("he", "אני־הולך", "הוֹלֵךְ"), "correct"),
    (_word("he", "הולכת", "הוֹלֵךְ"), "wrong"),
    # Russian: stress mark and yo
    (_word("ru", "он идёт", "идёт"), "correct"),
    (_word("ru", "иде\u0301т", "идёт"), "correct"),
    (_word("ru", "идет", "идёт"), "correct"),
    (_word("ru", "мои", "мой"), "wrong"),
    # French: pronoun
    (_word("fr", "je parle", "parle"), "correct"),
    (_word("fr", "parle", "parle"), "correct"),
    (_word("fr", "je parlons", "parle"), "wrong"),
    # Alternatives
    (_word("es", "fuese", "fuera", ["fuese"]), "correct"),
]


@pytest.mark.parametrize(("case", "expected"), WORD_CASES)
def test_match_word(case, expected):
    assert _matches([case]) == [expected]


SENTENCE = "El camarero abrió una botella."

SENTENCE_CASES = [
    (_sentence("es", "El camarero abrió una botella", SENTENCE, "abrió"), "correct", 1.0),
    (_sentence("es", "el camarero abrió una botella.", SENTENCE, "abrió"), "correct", 1.0),
    # Only the word: coverage 1/5 is below the sentence threshold
    (_sentence("es", "abrió", SENTENCE, "abrió"), "wrong", 0.2),
    # Wrong tense with high coverage (4 of 5 words) is still wrong
    (_sentence("es", "El camarero abrí una botella", SENTENCE, "abrió"), "wrong", 0.8),
    # Exactly half of the words: passes (>= 0.5)
    (_sentence("es", "yo abro", "Yo abro la puerta", "abro"), "correct", 0.5),
    # Just under half
    (_sentence("es", "abro", "Yo abro la puerta", "abro"), "wrong", 0.25),
    # Accent-only slip with full coverage stays an accent result
    (_sentence("es", "El camarero abrio una botella", SENTENCE, "abrió"), "accent", 1.0),
    # Hyphenated words are split on both sides
    (_sentence("es", "ella abre el abre latas", "Ella abre el abre-latas", "abre"), "correct", 1.0),
    (_sentence("es", "ella abre el abre-latas", "Ella abre el abre-latas", "abre"), "correct", 1.0),
    # A dropped middle word costs one word, not the sentence
    (_sentence("es", "El camarero abrió botella", SENTENCE, "abrió"), "correct", 0.8),
]


@pytest.mark.parametrize(
    ("case", "expected", "coverage"),
    SENTENCE_CASES,
    ids=[f"{i}:{c['said']}" for i, (c, _, _) in enumerate(SENTENCE_CASES)],
)
def test_match_sentence(case, expected, coverage):
    (got,) = _matches([case])
    assert got["result"] == expected
    assert got["coverage"] == pytest.approx(coverage)


def test_match_sentence_empty_transcript():
    (got,) = _matches([_sentence("es", "", SENTENCE, "abrió")])
    assert got == {"result": "empty", "coverage": 0}


def test_match_sentence_without_a_tagged_form_uses_coverage_only():
    sentence = "Non so cosa dire in questa situazione"
    cases = [
        _sentence("it", "non so cosa dire in questa situazione", sentence, ""),
        _sentence("it", "non so cosa dire", sentence, ""),
        _sentence("it", "buongiorno a tutti", sentence, ""),
    ]
    full, half, none = _matches(cases)
    assert full["result"] == "correct"
    assert half["result"] == "correct"  # 4 of 6 words, over the 50% threshold
    assert none["result"] == "wrong"


def _anchored(lang, said, sentence, answer, start, alts=None):
    end = start + len(answer)
    position = {"prefix": sentence[:start], "suffix": sentence[end:]}
    return {
        "kind": "sentence",
        "lang": lang,
        "said": said,
        "sentence": sentence,
        "answer": answer,
        "alts": alts or [],
        "position": position,
    }


ES = "Ayer mi hermano abrió la puerta de la casa."


def test_anchored_slot_accepts_the_form_in_place_and_tolerates_a_pronoun_or_dropped_neighbour():
    start = ES.index("abrió")
    cases = [
        _anchored("es", "ayer mi hermano abrió la puerta de la casa", ES, "abrió", start),
        _anchored("es", "ayer mi hermano él abrió la puerta de la casa", ES, "abrió", start),
        _anchored("es", "ayer hermano abrió la puerta de la casa", ES, "abrió", start),
        _anchored("es", "ayer mi hermano abrió puerta de la casa", ES, "abrió", start),
    ]
    assert [r["result"] for r in _matches(cases)] == ["correct"] * 4


def test_anchored_slot_rejects_the_form_said_in_the_wrong_place():
    start = ES.index("abrió")
    wrong = _anchored("es", "abrió ayer mi hermano la puerta de la casa", ES, "abrió", start)
    (got,) = _matches([wrong])
    assert got["result"] == "wrong"
    assert got["misplaced"] is True
    # Without a position the old, looser rule still passes it.
    loose = dict(wrong)
    del loose["position"]
    assert _matches([loose])[0]["result"] == "correct"


def test_anchored_slot_still_needs_half_the_sentence_and_the_form():
    start = ES.index("abrió")
    low = _anchored("es", "abrió", ES, "abrió", start)
    other = _anchored("es", "ayer mi hermano cerró la puerta de la casa", ES, "abrió", start)
    got_low, got_other = _matches([low, other])
    assert got_low["result"] == "wrong" and not got_low["misplaced"]
    assert got_other["result"] == "wrong" and not got_other["misplaced"]


def test_anchored_slot_handles_a_form_inside_a_token_and_a_form_at_the_edges():
    fr = "J'ai mangé une pomme."
    start = fr.index("ai")
    inside = _anchored("fr", "j'ai mangé une pomme", fr, "ai", start)
    first = "Parlo con mia madre ogni giorno."
    edge = _anchored("it", "parlo con mia madre ogni giorno", first, "Parlo", 0)
    last = "Mia madre ogni giorno parlo."
    tail = _anchored("it", "mia madre ogni giorno parlo", last, "parlo", last.index("parlo"))
    assert [r["result"] for r in _matches([inside, edge, tail])] == ["correct"] * 3


def test_anchored_slot_hebrew_prefix_attached_to_the_form():
    he = "הוא וְהָלַךְ הביתה מהר."
    start = he.index("הָלַךְ")
    case = _anchored("he", "הוא והלך הביתה מהר", he, "הָלַךְ", start)
    (got,) = _matches([case])
    assert got["result"] in ("correct", "accent")


# ---- listen() -------------------------------------------------------------------------------


def test_last_result_event_wins_and_alternatives_are_kept():
    (out,) = _listens([{"ctor": "standard", "behavior": "twoResults"}])
    assert [a["transcript"] for a in out["ok"]["alternatives"]] == ["second", "alt"]
    assert out["ok"]["alternatives"][0]["confidence"] == 0.9
    assert out["interim"] is False and out["max"] == 3 and out["calls"] == ["start"]


def test_webkit_prefixed_constructor_is_used():
    (out,) = _listens([{"ctor": "webkit", "behavior": "twoResults"}])
    assert out["supported"] is True and "ok" in out


def test_silent_end_with_no_result_is_nospeech_not_a_wrong_answer():
    (out,) = _listens([{"ctor": "standard", "behavior": "silent"}])
    assert out["err"] == "nospeech" and "ok" not in out


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        ("not-allowed", "denied"),
        ("service-not-allowed", "denied"),
        ("audio-capture", "denied"),
        ("network", "network"),
        ("language-not-supported", "unsupported"),
        ("aborted", "aborted"),
        ("no-speech", "nospeech"),
        ("something-new", "nospeech"),
    ],
)
def test_error_codes_are_mapped(raw, code):
    (out,) = _listens([{"ctor": "standard", "behavior": f"error:{raw}"}])
    assert out["err"] == code


def test_no_constructor_rejects_unsupported():
    (out,) = _listens([{"ctor": None}])
    assert out["supported"] is False and out["err"] == "unsupported"


@pytest.mark.parametrize(
    ("language", "tag"),
    [
        ("en", "en-US"),
        ("es", "es-ES"),
        ("it", "it-IT"),
        ("ru", "ru-RU"),
        ("he", "he-IL"),
        ("tr", "tr-TR"),
        ("fr", "fr-FR"),
        ("pt", "pt-BR"),
    ],
)
def test_recognition_language_tag(language, tag):
    (out,) = _listens([{"ctor": "standard", "behavior": "twoResults", "lang": language}])
    assert out["lang"] == tag


def test_stop_delivers_what_was_heard_but_abort_does_not():
    stopped, aborted = _listens(
        [
            {"ctor": "standard", "behavior": "waitForStop", "then": "stop"},
            {"ctor": "standard", "behavior": "waitForAbort", "then": "abort"},
        ]
    )
    assert stopped["ok"]["alternatives"][0]["transcript"] == "said it"
    assert stopped["calls"] == ["start", "stop"]
    assert aborted["err"] == "aborted" and "ok" not in aborted
    assert aborted["calls"] == ["start", "abort"]
