"""Pure edit logic of tools/apply_he_form_fixes.py (issue #97)."""

from __future__ import annotations

from tools.apply_he_form_fixes import apply_fixes


def _doc() -> dict:
    return {
        "lemma": "לחזור",
        "forms": {"future": {"1sg": "אֶחְזוֹר", "2sg": "תַּחֲזוֹר"}},
        "morph": {"root": "ח.ז.ר"},
        "display_forms": {"future": {}},
        "examples": [
            {"dst": "x", "target": None},
            {
                "dst": "אֶחְזוֹר אליך.",
                "target": {"tense": "future", "person": "1sg", "start": 0, "end": 7, "answer": "אֶחְזוֹר"},
            },
        ],
        "search_extract": ["old"],
    }


def _entry(path, old, new, certainty="CERTAIN"):
    return {"form_path": path, "old": old, "new": new, "reason": "", "certainty": certainty}


def test_certain_edit_rebuilds_search_extract_and_answer() -> None:
    entries = [
        _entry("examples.1.dst", None, "אֶחֱזוֹר אליך."),
        _entry("forms.future.1sg", "אֶחְזוֹר", "אֶחֱזוֹר"),
    ]
    new_doc, _ = apply_fixes(_doc(), entries, include_likely=False)
    assert new_doc["forms"]["future"]["1sg"] == "אֶחֱזוֹר"
    assert new_doc["examples"][1]["target"]["answer"] == "אֶחֱזוֹר"
    assert "אֶחֱזוֹר" in new_doc["search_extract"] or any("חזור" in v or "אֶחֱזוֹר" in v for v in new_doc["search_extract"])


def test_stale_old_value_is_skipped() -> None:
    new_doc, log = apply_fixes(_doc(), [_entry("forms.future.1sg", "other", "x")], include_likely=False)
    assert new_doc["forms"]["future"]["1sg"] == "אֶחְזוֹר"
    assert "skip" in log[0]


def test_likely_and_unsure_need_flag_or_never() -> None:
    entries = [_entry("morph.root", "ח.ז.ר", "ח.ז.ר'", "LIKELY"), _entry("forms.future", None, {}, "UNSURE")]
    skipped, _ = apply_fixes(_doc(), entries, include_likely=False)
    assert skipped["morph"]["root"] == "ח.ז.ר"
    included, _ = apply_fixes(_doc(), entries, include_likely=True)
    assert included["morph"]["root"] == "ח.ז.ר'"
    assert included["forms"]["future"]["1sg"] == "אֶחְזוֹר"  # UNSURE never applied


def test_display_forms_deleted() -> None:
    new_doc, _ = apply_fixes(_doc(), [_entry("display_forms", "(map)", None)], include_likely=False)
    assert "display_forms" not in new_doc


def test_changed_fields_sends_only_changes_and_deletes() -> None:
    from google.cloud import firestore

    from tools.apply_he_form_fixes import changed_fields

    old = {"a": 1, "b": {"x": 1}, "gone": 1}
    new = {"a": 1, "b": {"x": 2}}
    assert changed_fields(old, new) == {"b": {"x": 2}, "gone": firestore.DELETE_FIELD}
