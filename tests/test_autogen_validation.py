"""Structural gate for cold autogen of en/es/it/fr/pt (issue #147)."""

from __future__ import annotations

import asyncio
import concurrent.futures
import copy
from unittest.mock import AsyncMock, patch

import pytest

from core.autogen_validation import MIN_USABLE_EXAMPLES, validate_generated_payload
from core.verb_autogen import autogenerate_missing_verb
from tests.autogen_payloads import valid_payload

GATED = ["en", "es", "it", "fr", "pt"]
_LEMMAS = {"en": "speak", "es": "hablar", "it": "parlare", "fr": "parler", "pt": "falar"}


def _check(language: str, payload: dict) -> str | None:
    return validate_generated_payload(language, payload["lemma"], payload["forms"], payload["examples"])


@pytest.mark.parametrize("language", GATED)
def test_complete_payload_passes(language: str) -> None:
    assert _check(language, valid_payload(language, _LEMMAS[language])) is None


def test_ungated_language_is_not_judged() -> None:
    assert validate_generated_payload("ru", "бежать", {}, []) is None


@pytest.mark.parametrize("language", GATED)
def test_missing_required_tense_fails(language: str) -> None:
    payload = valid_payload(language, _LEMMAS[language])
    first_tense = next(iter(payload["forms"]))
    del payload["forms"][first_tense]
    assert "missing" in (_check(language, payload) or "")


def test_incomplete_person_slot_fails() -> None:
    payload = valid_payload("es", "hablar")
    payload["forms"]["present"]["nos"] = ""
    assert "forms.present.nos" in (_check("es", payload) or "")


def test_present_optional_tense_must_be_complete() -> None:
    payload = valid_payload("fr", "parler")
    del payload["forms"]["conditionnel_present"]["vous"]
    assert "conditionnel_present.vous" in (_check("fr", payload) or "")


def test_absent_optional_tense_is_fine() -> None:
    payload = valid_payload("fr", "parler")
    del payload["forms"]["conditionnel_present"]
    del payload["forms"]["subjonctif_present"]
    assert _check("fr", payload) is None


@pytest.mark.parametrize("bad", ["hablo1", "habl\no", "{hablo}", "<b>hablo</b>", "---", "x" * 80])
def test_garbage_in_a_form_fails(bad: str) -> None:
    payload = valid_payload("es", "hablar")
    payload["forms"]["present"]["yo"] = bad
    assert _check("es", payload)


def test_form_that_is_not_text_fails() -> None:
    payload = valid_payload("es", "hablar")
    payload["forms"]["gerund"] = {"oops": "x"}
    assert _check("es", payload)


def test_forms_must_be_an_object() -> None:
    assert validate_generated_payload("es", "hablar", ["x"], []) == "forms is not an object"


@pytest.mark.parametrize("lemma", ["", "Привет", "hablar123", "habla/r", "x" * 60, "12"])
def test_implausible_lemma_fails(lemma: str) -> None:
    payload = valid_payload("es", "hablar")
    payload["lemma"] = lemma
    assert "lemma" in (_check("es", payload) or "")


@pytest.mark.parametrize("lemma", ["se lever", "s'asseoir", "comer-se", "être", "mañanar"])
def test_reflexive_apostrophe_hyphen_and_accents_are_fine(lemma: str) -> None:
    payload = valid_payload("fr", "parler")
    payload["lemma"] = lemma
    assert _check("fr", payload) is None


def test_too_few_examples_fails() -> None:
    payload = valid_payload("it", "parlare")
    payload["examples"] = payload["examples"][: MIN_USABLE_EXAMPLES - 1]
    assert "usable example" in (_check("it", payload) or "")


def test_blank_and_non_dict_examples_do_not_count() -> None:
    payload = valid_payload("it", "parlare")
    payload["examples"] = payload["examples"][:2] + [{"dst": "  "}, "text", {"src": "x"}]
    assert "usable example" in (_check("it", payload) or "")


def test_placeholder_example_fails() -> None:
    payload = valid_payload("it", "parlare")
    payload["examples"][1] = {"dst": "TODO write sentence"}
    assert "placeholder" in (_check("it", payload) or "")


def test_spanish_todo_is_a_normal_word() -> None:
    payload = valid_payload("es", "hablar")
    payload["examples"][0] = {"dst": "Todo el mundo habla todo el día."}
    assert _check("es", payload) is None


def test_english_past_may_list_variants_and_imperative_may_be_empty() -> None:
    payload = valid_payload("en", "be")
    payload["forms"]["past"] = ["was", "were"]
    assert _check("en", payload) is None
    spanish = valid_payload("es", "deber")
    spanish["forms"]["imperative"] = {"tu": "", "vosotros": "", "usted": "", "ustedes": ""}
    assert _check("es", spanish) is None
    spanish["forms"]["imperative"]["tu"] = "<x>"
    assert _check("es", spanish)


def test_original_payload_is_not_mutated() -> None:
    payload = valid_payload("es", "hablar")
    snapshot = copy.deepcopy(payload)
    _check("es", payload)
    assert payload == snapshot


# --- end to end through autogenerate_missing_verb ---------------------------


def _run(language: str, payload: dict) -> None:
    with (
        patch("core.verb_autogen._generate_verb_payload", new=AsyncMock(return_value=payload)),
        patch("core.verb_autogen._get_max_rank", return_value=0),
        patch("app.routes.admin_candidates._warm_verb_audio", new=AsyncMock()),
        patch("core.verb_autogen._translate_new_verb", new=AsyncMock(return_value=(payload["examples"], {}))),
        concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool,
    ):
        pool.submit(
            asyncio.run,
            autogenerate_missing_verb(language=language, query=payload["lemma"], audio_backend=object()),
        ).result()


@pytest.mark.parametrize("language", ["es", "pt"])
def test_failed_gate_writes_needs_review_and_no_live_verb(fake_db, language: str) -> None:
    payload = valid_payload(language, _LEMMAS[language])
    first_person = next(iter(payload["forms"]["present"]))
    payload["forms"]["present"][first_person] = ""
    _run(language, payload)

    assert not list(fake_db.collection("verbs").stream())
    candidates = [snapshot.to_dict() for snapshot in fake_db.collection("verb_candidates").stream()]
    assert len(candidates) == 1
    assert candidates[0]["status"] == "needs_review"
    assert candidates[0]["source"] == "autogen"
    assert f"forms.present.{first_person}" in candidates[0]["validation_failure"]


def test_passing_gate_still_publishes(fake_db) -> None:
    payload = valid_payload("es", "hablar")
    _run("es", payload)
    assert fake_db.collection("verbs").document("es_hablar").get().exists
    assert not [s for s in fake_db.collection("verb_candidates").stream() if s.to_dict()["status"] == "needs_review"]


# --- impersonal and absent optional tenses (review of #147) -----------------


@pytest.mark.parametrize(
    ("language", "optional_tense", "slot"),
    [("es", "conditional", "el"), ("it", "congiuntivo_presente", "lui"), ("fr", "subjonctif_present", "il")],
)
def test_optional_tense_may_be_empty_or_impersonal(language: str, optional_tense: str, slot: str) -> None:
    payload = valid_payload(language, _LEMMAS[language])
    persons = list(payload["forms"][optional_tense])
    payload["forms"][optional_tense] = {}
    assert _check(language, payload) is None
    payload["forms"][optional_tense] = {person: (f"x{person}" if person == slot else "") for person in persons}
    assert _check(language, payload) is None


def test_optional_tense_with_two_slots_filled_is_still_incomplete() -> None:
    payload = valid_payload("es", "hablar")
    payload["forms"]["conditional"] = {"yo": "hablaria", "el": "hablaria"}
    assert "forms.conditional" in (_check("es", payload) or "")


def test_required_tense_cannot_be_impersonal_only() -> None:
    payload = valid_payload("it", "parlare")
    payload["forms"]["presente"] = {"lui": "parla"}
    assert "forms.presente" in (_check("it", payload) or "")


def test_spanish_vosotros_is_optional_like_the_board() -> None:
    payload = valid_payload("es", "hablar")
    payload["forms"]["present"]["vosotros"] = ""
    assert _check("es", payload) is None
    payload["forms"]["present"]["nos"] = ""
    assert "forms.present.nos" in (_check("es", payload) or "")


def test_absent_imperative_key_fails_for_gated_languages() -> None:
    payload = valid_payload("fr", "parler")
    del payload["forms"]["imperatif"]
    assert "imperatif" in (_check("fr", payload) or "")
