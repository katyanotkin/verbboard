"""
Apply the reviewed Hebrew stored-form fixes of issue #97.

Input: `data_src/he_form_fixes_2026-12.json` (linguist pass, 2026-12-02): `{verb_id: [{form_path, old, new,
reason, certainty}]}`. Paths are dotted (`forms.past.2msg`, `morph.root`, `lemma`, `examples.2.dst`,
`display_forms` with new=null meaning delete the field). Only CERTAIN entries are applied unless
`--include-likely`; UNSURE entries (needs a native) are never applied. Each edit is skipped when the
stored value no longer equals `old` (already fixed or edited since), so a rerun is safe. After a form
or lemma change `search_extract` is rebuilt; a changed example sentence also updates its
`target.answer` to the new form, then the target is re-validated.

Writes are guarded by the snapshot's update time. Dry run by default; stage and prod share
Firestore, so --execute is live. Audio is content-addressed: run `tools/cache_audio.py --language he`
afterwards to cache the changed forms.

    python -m tools.apply_he_form_fixes                       # dry run
    python -m tools.apply_he_form_fixes --execute
    python -m tools.apply_he_form_fixes --include-likely --verb-id he_lbva
"""

from __future__ import annotations

import argparse
import copy
import json
import logging
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv(override=True)

from google.api_core.exceptions import FailedPrecondition  # noqa: E402
from google.cloud import firestore  # noqa: E402

from core.example_targets import validate_target  # noqa: E402
from core.storage.firestore_db import get_db  # noqa: E402
from core.storage.verb_document import build_search_extract_from_entry  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DEFAULT_FIXES = Path(__file__).resolve().parent.parent / "data_src" / "he_form_fixes_2026-12.json"
_NON_VERB_KEYS = {"examples", "lemma_pointing", "_notes"}
_DELETE = object()


def _get(doc: dict[str, Any], path: list[str]) -> Any:
    node: Any = doc
    for part in path:
        if isinstance(node, list):
            node = node[int(part)]
        elif isinstance(node, dict) and part in node:
            node = node[part]
        else:
            return None
    return node


def _set(doc: dict[str, Any], path: list[str], value: Any) -> None:
    node: Any = doc
    for part in path[:-1]:
        node = node[int(part)] if isinstance(node, list) else node[part]
    if value is _DELETE:
        node.pop(path[-1], None)
    elif isinstance(node, list):
        node[int(path[-1])] = value
    else:
        node[path[-1]] = value


def apply_fixes(doc: dict[str, Any], entries: list[dict[str, Any]], include_likely: bool) -> tuple[dict, list[str]]:
    """Return (new_doc, log lines). Pure: does not touch Firestore."""
    new_doc = copy.deepcopy(doc)
    log: list[str] = []
    allowed = {"CERTAIN"} | ({"LIKELY"} if include_likely else set())
    forms_changed = False
    # Example edits last: they read the already-fixed forms for target.answer.
    for entry in sorted(entries, key=lambda e: e["form_path"].startswith("examples.")):
        path_text, certainty = entry["form_path"], entry.get("certainty")
        if certainty not in allowed:
            log.append(f"skip {path_text} ({certainty})")
            continue
        path = path_text.split(".")
        if path_text == "display_forms":
            if "display_forms" in new_doc:
                new_doc.pop("display_forms")
                log.append("delete display_forms")
            continue
        if path[0] == "examples" and path[-1] == "dst":
            example = new_doc["examples"][int(path[1])]
            old_answer = (example.get("target") or {}).get("answer")
            example["dst"] = entry["new"]
            if isinstance(example.get("target"), dict):
                example["target"]["answer"] = _answer_from(new_doc, example["target"], old_answer)
            log.append(f"set {path_text}")
            continue
        current = _get(new_doc, path)
        if current != entry["old"]:
            log.append(f"skip {path_text}: stored {current!r} != old {entry['old']!r}")
            continue
        _set(new_doc, path, entry["new"])
        forms_changed = forms_changed or path[0] in {"forms", "lemma", "morph"}
        log.append(f"set {path_text}: {entry['old']} -> {entry['new']}")
    if forms_changed:
        new_doc["search_extract"] = build_search_extract_from_entry(language="he", entry=new_doc)
    return new_doc, log


def changed_fields(old_doc: dict[str, Any], new_doc: dict[str, Any]) -> dict[str, Any]:
    """Top-level fields to send to update(): changed values, DELETE_FIELD for removed keys."""
    fields: dict[str, Any] = {key: value for key, value in new_doc.items() if old_doc.get(key) != value}
    for key in old_doc:
        if key not in new_doc:
            fields[key] = firestore.DELETE_FIELD
    return fields


def _answer_from(doc: dict[str, Any], target: dict[str, Any], fallback: str | None) -> str | None:
    """New answer for a target = the (already fixed or about to be) stored form of its cell."""
    tense, person = target.get("tense"), target.get("person")
    node = (doc.get("forms") or {}).get(tense)
    if isinstance(node, dict) and person:
        node = node.get(person)
    return node if isinstance(node, str) else fallback


def _example_targets_valid(doc: dict[str, Any]) -> list[int]:
    bad = []
    for index, example in enumerate(doc.get("examples", [])):
        target = example.get("target")
        sentence = example.get("src") or example.get("dst") or ""
        if target and validate_target("he", sentence, doc.get("forms") or {}, target):
            bad.append(index + 1)
    return bad


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fixes", type=Path, default=DEFAULT_FIXES)
    parser.add_argument("--verb-id")
    parser.add_argument("--include-likely", action="store_true")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()

    fixes = json.loads(args.fixes.read_text(encoding="utf-8"))
    db = get_db()
    changed = failed = 0
    for verb_id, entries in fixes.items():
        if verb_id in _NON_VERB_KEYS or (args.verb_id and verb_id != args.verb_id):
            continue
        ref = db.collection("verbs").document(verb_id)
        snapshot = ref.get()
        if not snapshot.exists:
            logger.warning("%s: missing", verb_id)
            continue
        doc = snapshot.to_dict() or {}
        new_doc, log = apply_fixes(doc, entries, args.include_likely)
        for line in log:
            logger.info("%s: %s", verb_id, line)
        if new_doc == doc:
            continue
        bad = _example_targets_valid(new_doc)
        if bad:
            logger.error("%s: example targets %s would not validate; not writing", verb_id, bad)
            failed += 1
            continue
        changed += 1
        if args.execute:
            try:
                ref.update(
                    changed_fields(doc, new_doc),
                    option=db.write_option(last_update_time=snapshot.update_time),
                )
            except FailedPrecondition:
                logger.error("%s: changed since read, skipped", verb_id)
                failed += 1
    logger.info("%s %d doc(s), %d failed", "wrote" if args.execute else "would write", changed, failed)


if __name__ == "__main__":
    main()
