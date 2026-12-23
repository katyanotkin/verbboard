"""Behaviour of app/static/verbs_export.js (issue #138) via a Node subprocess with a tiny DOM stub."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

EXPORT_JS = Path(__file__).resolve().parent.parent / "app" / "static" / "verbs_export.js"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

_HARNESS = r"""
const [jsPath, scenarioJson] = process.argv.slice(1);
const sc = JSON.parse(scenarioJson);
const fetchCalls = [];
const downloads = [];
let domReady = null;
const btn = {
  disabled: false, textContent: 'Export', _l: {},
  getAttribute: (n) => (n === 'data-empty-msg' ? 'EMPTY_MSG' : null),
  addEventListener(ev, fn) { this._l[ev] = fn; },
};
const status = { textContent: '' };
globalThis.window = globalThis;
globalThis.VB_LANGUAGE = 'es';
globalThis.VB_UI_LANG = 'en';
globalThis.VerbBoardStorage = { readSet: () => new Set(sc.known) };
globalThis.document = {
  addEventListener: (ev, fn) => { if (ev === 'DOMContentLoaded') domReady = fn; },
  getElementById: (id) => (id === 'vb-export-btn' ? btn : id === 'vb-export-status' ? status : null),
  createElement: () => ({ click() { downloads.push({ name: this.download, href: this.href }); } }),
  body: { appendChild() {}, removeChild() {} },
};
globalThis.Blob = class { constructor(parts) { this.text = parts.join(''); } };
globalThis.URL.createObjectURL = (b) => { globalThis.__csv = b.text; return 'blob:x'; };
globalThis.URL.revokeObjectURL = () => {};
globalThis.fetch = (url, opts) => {
  fetchCalls.push(String(url));
  if (String(url).indexOf('/api/verbs') === 0) {
    return Promise.resolve({
      ok: sc.ok, status: sc.ok ? 200 : 500,
      json: () => Promise.resolve({ verbs: sc.verbs, has_more: false }),
    });
  }
  return Promise.resolve({ ok: true, json: () => Promise.resolve({}) });
};
console.error = () => {};
require(jsPath);
domReady();
btn._l.click();
setTimeout(() => {
  process.stdout.write(JSON.stringify({
    status: status.textContent, downloads, csv: globalThis.__csv || null, fetchCalls,
  }));
}, 50);
"""


def _run(known, verbs=(), ok=True):
    scenario = {"known": known, "verbs": list(verbs), "ok": ok}
    proc = subprocess.run(
        ["node", "-e", _HARNESS, str(EXPORT_JS), json.dumps(scenario)],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def test_no_known_verbs_shows_message_without_download_or_catalog_fetch():
    out = _run([], verbs=[{"id": "es_ir", "lemma": "ir", "translation": "to go"}])
    assert out["status"] == "EMPTY_MSG"
    assert out["downloads"] == []
    assert not any(u.startswith("/api/verbs") for u in out["fetchCalls"])
    assert "/api/analytics/practice_event" in out["fetchCalls"]


def test_known_verbs_only_in_csv_with_language_filename():
    verbs = [
        {"id": "es_ir", "lemma": "ir", "translation": "to go"},
        {"id": "es_ser", "lemma": "ser", "translation": "to be"},
    ]
    out = _run(["es_ir"], verbs=verbs)
    assert [d["name"] for d in out["downloads"]] == ["verbboard_es_known.csv"]
    assert out["csv"] == "ir,to go"
    assert out["status"] == ""


def test_catalog_fetch_failure_does_not_download():
    out = _run(["es_ir"], verbs=[{"id": "es_ir", "lemma": "ir", "translation": "x"}], ok=False)
    assert out["downloads"] == []
    assert out["csv"] is None
