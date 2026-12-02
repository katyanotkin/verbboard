"""A structurally complete generated payload per gated language, for autogen tests (issue #147)."""

from __future__ import annotations

from typing import Any

from core.autogen_validation import MIN_USABLE_EXAMPLES
from core.fill_practice_service import FORM_SHAPES


def valid_payload(language: str, lemma: str) -> dict[str, Any]:
    forms: dict[str, Any] = {}
    for tense, persons in FORM_SHAPES[language].items():
        forms[tense] = f"{lemma}a" if persons is None else {person: f"{lemma}{person}" for person in persons}
    examples = [{"dst": f"Frase numero {index} con {lemma}."} for index in range(1, MIN_USABLE_EXAMPLES + 1)]
    return {"lemma": lemma, "morph": None, "forms": forms, "examples": examples}
