"""Post-generation sanity gate for cold (search-miss) verb generation: en/es/it/fr/pt (issue #147).

Russian has its own, aspect-aware gate (`core.languages.ru.validation`). The Gemini languages used to
publish whatever parsed, straight to live `verbs`, with no admin review. This gate is the structural
bar that gap needs: the lemma looks like a lemma, every tense the language always renders is present and
complete, no form carries digits, newlines or placeholders, and there are enough usable examples. It does
not judge linguistic correctness (that stays with the linguist audit); it only stops visibly broken output
from going live. A failure becomes a `needs_review` candidate, never a live write.

The expected shapes come from `core.fill_practice_service.FORM_SHAPES`, the same table the board and the
fill practice use, so a new language or tense is picked up without a second list. `_REQUIRED_TENSES` names
the ones a verb must always have; every other tense in the shape is optional but must be complete if present.
"""

from __future__ import annotations

import re
from typing import Any

from core.fill_practice_service import FORM_SHAPES

MIN_USABLE_EXAMPLES = 3
_MAX_FORM_LENGTH = 60
_MAX_LEMMA_LENGTH = 40
_MAX_EXAMPLE_LENGTH = 250

_REQUIRED_TENSES: dict[str, tuple[str, ...]] = {
    "en": ("base", "present_3sg", "gerund", "past", "past_participle"),
    "es": ("present", "preterite", "imperfect", "future", "imperative", "gerund", "participle"),
    "it": ("presente", "passato_prossimo", "imperfetto", "futuro", "imperativo", "gerundio", "participio"),
    "fr": ("present", "passe_compose", "imparfait", "futur", "imperatif", "gerondif", "participe_passe"),
    "pt": ("present", "preterite", "gerund", "participle"),
}

# Latin letters with the diacritics of these languages, plus space (reflexives), apostrophe and hyphen.
_LEMMA_PATTERN = re.compile(r"^[a-zA-ZÀ-ÖØ-öø-ÿŒœ][a-zA-ZÀ-ÖØ-öø-ÿŒœ' \-]*$")
_BAD_FORM_CHARS = re.compile(r"[0-9\n\r\t{}<>\[\]|\\]")
_BAD_EXAMPLE = re.compile(r"[{}<>]|\bTODO\b|\bPLACEHOLDER\b|lorem ipsum")
# The one slot an impersonal verb (llover, piovere, falloir) fills in an optional tense, per the prompts.
_IMPERSONAL_SLOT = {"es": "el", "it": "lui", "fr": "il", "pt": "ele"}
# Slots the board itself treats as optional (the es plugin renders vosotros only when present).
_OPTIONAL_SLOTS = {"es": frozenset({"vosotros"})}
_IMPERATIVE_TENSES = frozenset({"imperative", "imperatif", "imperativo"})


def validate_generated_payload(language: str, lemma: str, forms: Any, examples: list[Any]) -> str | None:
    """Return a failure reason, or None when the payload is safe to publish live."""
    shape = FORM_SHAPES.get(language)
    required = _REQUIRED_TENSES.get(language)
    if shape is None or required is None:
        return None  # not a gated language (ru has its own gate)

    problem = _check_lemma(lemma) or _check_forms(language, shape, required, forms) or _check_examples(examples)
    return problem


def _check_lemma(lemma: str) -> str | None:
    if not lemma or len(lemma) > _MAX_LEMMA_LENGTH:
        return f"lemma has an unusable length: {lemma!r}"
    if not _LEMMA_PATTERN.match(lemma):
        return f"lemma is not a plain word in a Latin script: {lemma!r}"
    return None


def _check_form_text(path: str, value: Any) -> str | None:
    if isinstance(value, list):  # a tense may list variants, e.g. English past ["was", "were"]
        if not value:
            return f"forms.{path} is empty"
        for variant in value:
            problem = _check_form_text(path, variant)
            if problem:
                return problem
        return None
    if not isinstance(value, str) or not value.strip():
        return f"forms.{path} is empty or not text"
    if len(value) > _MAX_FORM_LENGTH:
        return f"forms.{path} is too long"
    if _BAD_FORM_CHARS.search(value):
        return f"forms.{path} contains a digit, newline or placeholder character: {value!r}"
    if not any(ch.isalpha() for ch in value):
        return f"forms.{path} has no letters: {value!r}"
    return None


def _check_forms(language: str, shape: dict[str, Any], required: tuple[str, ...], forms: Any) -> str | None:
    if not isinstance(forms, dict):
        return "forms is not an object"
    for tense in required:
        if tense not in forms:
            return f"required forms.{tense} is missing"
    for tense, persons in shape.items():
        if tense not in forms:
            continue
        value = forms[tense]
        if persons is None:
            problem = _check_form_text(tense, value)
            if problem:
                return problem
            continue
        if not isinstance(value, dict):
            return f"forms.{tense} is not an object"
        problem = _check_person_tense(language, tense, persons, value, optional_tense=tense not in required)
        if problem:
            return problem
    return None


def _check_person_tense(
    language: str, tense: str, persons: tuple[str, ...], value: dict[str, Any], *, optional_tense: bool
) -> str | None:
    skippable = _OPTIONAL_SLOTS.get(language, frozenset())
    filled = [person for person in persons if value.get(person)]
    for person in filled:
        problem = _check_form_text(f"{tense}.{person}", value[person])
        if problem:
            return problem
    if tense in _IMPERATIVE_TENSES:
        return None  # modal/stative verbs (deber, poder, dovere) lack some or all imperative persons on purpose
    if optional_tense and not filled:
        return None  # "a verb with no natural form of a tense returns {} for it"
    if optional_tense and filled == [_IMPERSONAL_SLOT.get(language)]:
        return None  # impersonal verbs fill only the 3sg slot
    for person in persons:
        if person not in filled and person not in skippable:
            return f"forms.{tense}.{person} is empty or not text"
    return None


def _check_examples(examples: list[Any]) -> str | None:
    usable = 0
    for index, example in enumerate(examples, start=1):
        sentence = example.get("dst") if isinstance(example, dict) else None
        if not isinstance(sentence, str) or not sentence.strip():
            continue
        if len(sentence) > _MAX_EXAMPLE_LENGTH or _BAD_EXAMPLE.search(sentence):
            return f"example {index} is overlong or contains a placeholder"
        usable += 1
    if usable < MIN_USABLE_EXAMPLES:
        return f"only {usable} usable example(s), need at least {MIN_USABLE_EXAMPLES}"
    return None
