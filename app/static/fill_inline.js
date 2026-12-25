// In-place "Fill in the blank" mode on /learn. Rows with a usable example target carry
// data-fill-start/end/label/alts (core/render.py); this swaps the target word for an input,
// grades with VerbBoardFillGrade, then shows the sentence with the form in place and unlocks
// that row's audio (translations follow their own toggle). The mode lives in the URL only (?mode=fill).
(function () {
  'use strict';

  var page = document.getElementById('learn-page');
  var toggle = document.getElementById('fill-toggle');
  var banner = document.getElementById('fill-banner');
  var Grade = window.VerbBoardFillGrade;
  if (!page || !toggle || !Grade) return;

  var language = page.dataset.language;
  var ui = window.UI || {};
  var RECENT_LIMIT = 100;
  var rows = Array.prototype.slice.call(page.querySelectorAll('tr.fill-row'));
  if (!rows.length) return;

  var totals = { answers: 0, correct: 0 };
  var startedBeaconSent = false;
  var sentTotals = { answers: 0, correct: 0 };
  var cachedToken = '';
  var active = false;
  var SAVE_NUDGE_AFTER_ANSWERS = 3;
  // The sign-in gate (2026-11-04) is off since 2026-12-02 (#154); data-fill-gate='1' restores it.
  var gateRequired = toggle.dataset.fillGate === '1';

  function t(key, vars) {
    var text = ui[key] || '';
    Object.keys(vars || {}).forEach(function (name) {
      text = text.split('{' + name + '}').join(String(vars[name]));
    });
    return text;
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }

  // One persistent polite live region: text set in a later tick so every answer is announced.
  var live = el('div', 'fill-sr-only');
  live.setAttribute('aria-live', 'polite');
  live.setAttribute('aria-atomic', 'true');
  document.body.appendChild(live);

  function announce(message) {
    live.textContent = '';
    setTimeout(function () {
      live.textContent = message;
    }, 50);
  }

  // ---- per-row model -----------------------------------------------------
  function parseRow(row) {
    var source = row.querySelector('.example-src');
    var text = source ? source.textContent : '';
    // Offsets are code points (Python); JS strings are UTF-16.
    var points = Array.from(text);
    var start = parseInt(row.dataset.fillStart, 10);
    var end = parseInt(row.dataset.fillEnd, 10);
    var alts = [];
    try {
      var parsed = JSON.parse(row.dataset.fillAlts || '[]');
      if (Array.isArray(parsed)) alts = parsed;
    } catch (_) {}
    var valid = start >= 0 && end > start && end <= points.length;
    return {
      row: row,
      source: source,
      text: text,
      valid: valid,
      prefix: valid ? points.slice(0, start).join('') : '',
      answer: valid ? points.slice(start, end).join('') : '',
      suffix: valid ? points.slice(end).join('') : '',
      alts: alts,
      label: row.dataset.fillLabel || '',
      lemma: row.dataset.fillLemma || '',
      index: parseInt(row.dataset.fillIndex, 10) || 0,
      audioCell: row.querySelector('td:last-child'),
      state: '',
      typed: '',
      shown: false,
    };
  }

  var models = rows.map(parseRow).filter(function (m) {
    return m.valid && m.source;
  });
  if (!models.length) return;

  function clearExtras(model) {
    var cell = model.source.parentNode;
    Array.prototype.slice.call(cell.querySelectorAll('.fill-controls, .fill-feedback')).forEach(function (n) {
      n.remove();
    });
  }

  function showPlain(model) {
    clearExtras(model);
    model.source.textContent = model.text;
  }

  function insertAfterSource(model, node) {
    model.source.parentNode.insertBefore(node, model.source.nextSibling);
  }

  // Feedback and the label chip are UI-language text, but they sit inside an example row whose
  // direction follows the study language. Without their own dir, English text in a Hebrew row
  // renders "!Correct" and "answer :Answer" (issue #134).
  function uiDirection() {
    return document.documentElement.dir === 'rtl' ? 'rtl' : 'ltr';
  }

  // ---- answered view -----------------------------------------------------
  function showAnswered(model) {
    clearExtras(model);
    var state = model.state === 'wrong' ? 'wrong' : model.state;
    model.source.textContent = '';
    model.source.appendChild(document.createTextNode(model.prefix));
    model.source.appendChild(el('mark', 'fill-answer fill-answer--' + state, model.answer));
    model.source.appendChild(document.createTextNode(model.suffix));

    var feedback = el('span', 'fill-feedback fill-feedback--' + state);
    feedback.tabIndex = -1;
    feedback.dir = uiDirection();
    if (state === 'correct') {
      feedback.textContent = t('fill.correct');
    } else if (state === 'accent') {
      feedback.textContent = t('fill.correct_accent', { answer: model.answer });
    } else {
      if (model.typed) {
        feedback.appendChild(el('s', '', model.typed));
        feedback.appendChild(document.createTextNode(' · '));
      }
      feedback.appendChild(document.createTextNode(t('fill.answer_is', { answer: model.answer })));
    }
    insertAfterSource(model, feedback);
    model.feedback = feedback;
    announce(feedback.textContent);
  }


  // ---- say it aloud (issues #167, #168): speak the verb in Fill, or read the whole sentence in Say mode ----
  var Speech = window.VerbBoardSpeech;
  var SPEECH_ICON =
    '<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true" focusable="false">' +
    '<path fill="currentColor" d="M12 15a3 3 0 0 0 3-3V6a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.9V22h2v-3.1A7 7 0 0 0 19 12h-2z"/></svg>';
  var speechDisabled = false;
  var speechPosted = {};
  var speechDebug = /[?&]speechdebug=1\b/.test(location.search);
  var sayToggle = document.getElementById('say-toggle');
  var sayBanner = document.getElementById('say-banner');
  var sayActive = false;

  // Say sentences covers EVERY example, tagged or not: an untagged one has no verb form to check,
  // only how much of the sentence was heard (answer '').
  var sayModels = Array.prototype.slice.call(page.querySelectorAll('tr[data-example-index]')).map(function (row) {
    var known = models.filter(function (m) { return m.row === row; })[0];
    if (known) return known;
    var source = row.querySelector('.example-src');
    if (!source) return null;
    var text = source.textContent;
    return {
      row: row, source: source, text: text, prefix: text, answer: '', suffix: '', alts: [],
      label: text.slice(0, 40), lemma: '', audioCell: row.querySelector('td:last-child'), untagged: true,
    };
  }).filter(Boolean);

  function leaveSayRows() {
    sayModels.forEach(function (m) {
      m.row.classList.remove('say-row', 'say-done');
      if (m.untagged) showPlain(m);
    });
  }

  function speechAvailable() {
    return (
      toggle.dataset.speech === '1' &&
      !!Speech &&
      Speech.supported() &&
      !inEmbeddedBrowser() &&
      !speechDisabled
    );
  }

  function postOnce(event) {
    if (speechPosted[event]) return;
    speechPosted[event] = true;
    postEvent(event);
  }

  function speechNoteSeen() {
    try { return window.localStorage.getItem('speech_note_seen') === '1'; } catch (_) { return false; }
  }

  function markSpeechNoteSeen() {
    try { window.localStorage.setItem('speech_note_seen', '1'); } catch (_) {}
    Array.prototype.slice.call(page.querySelectorAll('.fill-speech-note')).forEach(function (n) { n.remove(); });
  }

  // Permission denied or the language is not supported here: no row should keep offering the mic.
  function disableSpeech(messageKey) {
    speechDisabled = true;
    Array.prototype.slice.call(page.querySelectorAll('.fill-mic-btn')).forEach(function (btn) {
      btn.disabled = true;
    });
    if (sayToggle) sayToggle.disabled = true;
    Array.prototype.slice.call(page.querySelectorAll('.fill-speech-status')).forEach(function (n) {
      n.textContent = t(messageKey);
    });
  }

  // One mic + status pair, shared by both exercises. onHeard(alternatives, status) grades the
  // utterance; a recognizer miss is shown in `status` and never counts as a wrong answer.
  function buildMic(labelKey, startedEvent, model, onHeard) {
    var status = el('span', 'fill-speech-status');
    status.setAttribute('role', 'status');
    status.setAttribute('aria-live', 'polite');
    status.dir = 'auto';

    var mic = el('button', 'btn-secondary fill-mic-btn');
    mic.type = 'button';
    mic.innerHTML = SPEECH_ICON;
    // Every row has a mic: name it with the row's own verb and label so a screen reader can tell them apart.
    mic.setAttribute('aria-label', [t(labelKey), model.lemma, model.label].filter(Boolean).join(' · '));
    mic.setAttribute('aria-pressed', 'false');

    function done() {
      mic.classList.remove('is-listening');
      mic.setAttribute('aria-pressed', 'false');
    }

    mic.addEventListener('click', function () {
      if (mic.classList.contains('is-listening')) {
        Speech.stop();
        return;
      }
      markSpeechNoteSeen();
      postOnce(startedEvent);
      mic.classList.add('is-listening');
      mic.setAttribute('aria-pressed', 'true');
      status.textContent = t('board.speech_listening');
      Speech.listen(language).then(
        function (res) {
          done();
          onHeard(res.alternatives, status);
        },
        function (err) {
          done();
          var code = (err && err.code) || 'nospeech';
          if (code === 'aborted') status.textContent = '';
          else if (code === 'denied') disableSpeech('board.speech_denied');
          else if (code === 'unsupported') disableSpeech('board.speech_unavailable');
          else if (code === 'network') status.textContent = t('board.speech_offline');
          else status.textContent = t('board.speech_retry');
        }
      );
    });
    return { mic: mic, status: status };
  }

  function heardText(alternatives, hintKey, extra) {
    var text = t('board.speech_heard', { text: alternatives[0].transcript }) + ' ' + t(hintKey);
    if (extra) text += ' ' + extra;
    if (speechDebug) text += ' ' + JSON.stringify(alternatives);
    return text;
  }

  // Fill mode: speak the verb instead of typing it (top transcript only, see speech_fill.js).
  function addSpeechControls(model, input, controls) {
    postOnce('speech_supported');
    var parts = buildMic('board.speech_mic', 'speech_started', model, function (alternatives, status) {
      if (model.state) return;
      var top = alternatives[0].transcript;
      var result = Speech.matchWord(Grade, language, top, model.answer, model.alts);
      if (result === 'correct' || result === 'accent') {
        postOnce('speech_answered');
        input.value = top;
        finish(model, result, top);
        return;
      }
      status.textContent = heardText(alternatives, 'board.speech_not_matched');
    });
    controls.appendChild(parts.mic);
    controls.appendChild(parts.status);
    if (!speechNoteSeen() && !page.querySelector('.fill-speech-note')) controls.appendChild(el('span', 'fill-speech-note', t('board.speech_note')));
  }

  // Say mode: the whole sentence is shown; the learner reads it aloud (its own exercise, no typing).
  function showSay(model) {
    clearExtras(model);
    if (model.audioCell) model.audioCell.inert = false;
    model.source.textContent = '';
    model.source.appendChild(document.createTextNode(model.prefix));
    if (model.answer) {
      model.source.appendChild(el('mark', 'say-target' + (model.sayDone ? ' say-target--done' : ''), model.answer));
    }
    model.source.appendChild(document.createTextNode(model.suffix));
    model.row.classList.add('say-row');
    model.row.classList.toggle('say-done', !!model.sayDone);
    if (!model.answer && model.sayDone) model.source.appendChild(el('span', 'say-check', ' \u2713'));

    var controls = el('div', 'fill-controls say-controls');
    controls.dir = uiDirection();
    var parts = buildMic('board.say_mic', 'say_started', model, function (alternatives, status) {
      var top = alternatives[0].transcript;
      var m = Speech.matchSentence(Grade, language, top, model.text, model.answer, model.alts, {
        prefix: model.prefix,
        suffix: model.suffix,
      });
      if (m.result === 'correct' || m.result === 'accent') {
        model.sayDone = true;
        postOnce('say_matched');
        showSay(model);
        // showSay rebuilt this row (its status now reads "Matched", a live region): keep focus on a mic.
        var next = page.querySelector('tr.say-row:not(.say-done) .fill-mic-btn') || model.row.querySelector('.fill-mic-btn');
        if (next) next.focus({ preventScroll: true });
        return;
      }
      var extra = speechDebug
        ? '(' + Math.round(m.coverage * 100) + '% of the sentence; slot: ' + (m.slot || '-') + ')'
        : '';
      status.textContent = heardText(alternatives, m.misplaced ? 'board.say_wrong_slot' : 'board.say_not_matched', extra);
    });
    controls.appendChild(parts.mic);
    if (model.sayDone) {
      parts.status.textContent = t('board.say_matched');
    }
    controls.appendChild(parts.status);
    if (!speechNoteSeen() && !page.querySelector('.fill-speech-note')) controls.appendChild(el('span', 'fill-speech-note', t('board.speech_note')));
    insertAfterSource(model, controls);
  }

  // ---- unanswered view ---------------------------------------------------
  function showBlank(model) {
    clearExtras(model);
    var input = document.createElement('input');
    input.type = 'text';
    input.className = 'fill-inline-input';
    input.setAttribute('autocapitalize', 'off');
    input.setAttribute('autocomplete', 'off');
    input.setAttribute('autocorrect', 'off');
    input.spellcheck = false;
    input.lang = language;
    input.dir = language === 'he' ? 'rtl' : 'ltr';
    input.setAttribute('aria-label', [model.lemma, model.label].filter(Boolean).join(' · '));
    input.style.inlineSize = Math.max(6, Array.from(model.answer).length + 2) + 'ch';

    var slot = el('span', 'fill-slot');
    slot.appendChild(input);
    model.source.textContent = '';
    model.source.appendChild(document.createTextNode(model.prefix));
    model.source.appendChild(slot);
    model.source.appendChild(document.createTextNode(model.suffix));

    var controls = el('div', 'fill-controls');
    controls.dir = uiDirection();
    if (model.label) controls.appendChild(el('span', 'fill-chip', model.label));
    var check = el('button', 'btn-secondary fill-check-btn', t('board.fill_check'));
    check.type = 'button';
    var showLink = el('button', 'fill-show-link', t('board.fill_show'));
    showLink.type = 'button';
    controls.appendChild(check);
    controls.appendChild(showLink);
    if (speechAvailable()) addSpeechControls(model, input, controls);
    insertAfterSource(model, controls);

    function submit() {
      var typed = input.value;
      var result = Grade.grade(language, typed, model.answer, model.alts);
      if (result === 'empty') {
        input.focus();
        return;
      }
      finish(model, result, typed);
    }
    check.addEventListener('click', submit);
    showLink.addEventListener('click', function () {
      finish(model, 'wrong', '');
    });
    input.addEventListener('keydown', function (event) {
      if (event.key === 'Enter' && !event.isComposing) {
        event.preventDefault();
        submit();
      }
    });
  }

  function render(model) {
    if (sayActive) {
      showSay(model);
      return;
    }
    model.row.classList.remove('say-done');
    // Unanswered rows' audio is locked in fill mode: not just dimmed, also out of the tab order.
    if (model.audioCell) model.audioCell.inert = active && !model.state;
    if (!active) {
      showPlain(model);
    } else if (model.state) {
      showAnswered(model);
    } else {
      showBlank(model);
    }
  }

  // ---- results, storage, beacons -------------------------------------------
  function recordRecent(model, ok) {
    var Storage = window.VerbBoardStorage;
    if (!Storage) return;
    try {
      var verbId = page.dataset.verbId;
      var recent = Storage.readJson('fill_recent:' + language, []);
      if (!Array.isArray(recent)) recent = [];
      // Same id shape as /practice/fill items: "{verb_id}:{1-based example index}".
      recent.push({ id: verbId + ':' + model.index, ok: !!ok, ts: Date.now() });
      Storage.writeJson('fill_recent:' + language, recent.slice(-RECENT_LIMIT));
    } catch (_) {}
  }

  function postEvent(event) {
    try {
      fetch('/api/analytics/practice_event', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ event: event }),
        keepalive: true,
      }).catch(function () {});
    } catch (_) {}
  }

  function trackStarted() {
    if (startedBeaconSent) return;
    startedBeaconSent = true;
    postEvent('fill_started');
  }

  function finish(model, result, typed) {
    if (model.state) return;
    if (Speech) Speech.abort();
    var ok = result === 'correct' || result === 'accent';
    model.state = result;
    model.typed = typed;
    model.row.classList.add('fill-answered');
    totals.answers += 1;
    if (ok) totals.correct += 1;
    recordRecent(model, ok);
    trackStarted();
    if (totals.answers === SAVE_NUDGE_AFTER_ANSWERS) maybeShowSaveNudge();
    if (model.audioCell) model.audioCell.inert = false;
    showAnswered(model);
    var next = page.querySelector('.fill-row:not(.fill-answered) .fill-inline-input');
    if (next) next.focus({ preventScroll: true });
    else if (model.feedback) model.feedback.focus({ preventScroll: true });
  }

  function auth() {
    return window.VerbBoardAuth || null;
  }

  function refreshToken() {
    var a = auth();
    if (!a || !a.ready || !a.getIdToken) return;
    Promise.resolve(a.ready())
      .then(function () {
        if (!a.currentUser()) return null;
        return a.getIdToken();
      })
      .then(function (token) {
        if (token) cachedToken = token;
      })
      .catch(function () {});
  }

  // On pagehide / tab hidden: send the answers not yet reported (counters are additive, so a later
  // send only carries what was typed since). Totals are marked sent only once a POST is issued.
  // Hidden-tab sends are spaced out so toggling tabs cannot burn the server's rate limit.
  var MIN_HIDDEN_POST_GAP_MS = 30000;
  var lastPostAt = 0;
  var inFlight = false;

  function sendSession(reason) {
    var a = auth();
    var answers = totals.answers - sentTotals.answers;
    var correct = totals.correct - sentTotals.correct;
    if (inFlight || answers < 1 || !a || !a.currentUser || !a.currentUser()) return;
    if (reason !== 'pagehide' && Date.now() - lastPostAt < MIN_HIDDEN_POST_GAP_MS) return;
    var body = JSON.stringify({
      language: language,
      answers: answers,
      correct: correct,
      completed: false,
      mode: 'inline',
    });
    function post(token) {
      inFlight = false;
      if (!token) return;
      sentTotals = { answers: sentTotals.answers + answers, correct: sentTotals.correct + correct };
      lastPostAt = Date.now();
      try {
        fetch('/api/progress/fill_session', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
          body: body,
          keepalive: true,
        }).catch(function () {});
      } catch (_) {}
    }
    if (reason !== 'pagehide' && a.getIdToken) {
      inFlight = true;
      Promise.resolve(a.getIdToken())
        .then(function (token) {
          post(token || cachedToken);
        })
        .catch(function () {
          post(cachedToken);
        });
    } else {
      post(cachedToken);
    }
  }

  // ---- mode switch -----------------------------------------------------------
  function syncVoiceForm() {
    var form = page.querySelector('form.voice-control');
    if (!form) return;
    var existing = form.querySelector('input[name="mode"]');
    var wanted = sayActive ? 'say' : active ? 'fill' : '';
    if (wanted && !existing) {
      var hidden = document.createElement('input');
      hidden.type = 'hidden';
      hidden.name = 'mode';
      hidden.value = wanted;
      form.appendChild(hidden);
    } else if (wanted && existing) {
      existing.value = wanted;
    } else if (!wanted && existing) {
      existing.remove();
    }
  }

  function writeModeToUrl() {
    try {
      var url = new URL(window.location.href);
      var current = sayActive ? 'say' : active ? 'fill' : '';
      if (current) url.searchParams.set('mode', current);
      else url.searchParams.delete('mode');
      window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash);
    } catch (_) {}
  }

  // Say sentences is its own exercise: turning it on turns Fill off and the other way round.
  function setSay(next, updateUrl) {
    if (next && !speechAvailable()) return;
    if (next && active) {
      hideGateNotice();
      active = false;
      page.classList.remove('fill-mode');
      toggle.setAttribute('aria-pressed', 'false');
      if (banner) banner.hidden = true;
    }
    sayActive = next;
    page.classList.toggle('say-mode', sayActive);
    if (sayToggle) sayToggle.setAttribute('aria-pressed', sayActive ? 'true' : 'false');
    if (sayBanner) sayBanner.hidden = !sayActive;
    if (sayActive) {
      postOnce('speech_supported');
      if (testCard) testCard.hidden = true;
    }
    if (Speech) Speech.abort();
    if (sayActive) {
      sayModels.forEach(showSay);
    } else {
      leaveSayRows();
      models.forEach(render);
    }
    syncVoiceForm();
    if (updateUrl) writeModeToUrl();
    if (sayActive && updateUrl) {
      var first = page.querySelector('tr.say-row:not(.say-done) .fill-mic-btn');
      if (first) first.focus({ preventScroll: true });
    }
  }

  var testCard = null;

  function setActive(next, updateUrl) {
    if (next && sayActive) {
      sayActive = false;
      page.classList.remove('say-mode');
      if (sayToggle) sayToggle.setAttribute('aria-pressed', 'false');
      if (sayBanner) sayBanner.hidden = true;
      if (Speech) Speech.abort();
      leaveSayRows();
    }
    active = next;
    page.classList.toggle('fill-mode', active);
    toggle.setAttribute('aria-pressed', active ? 'true' : 'false');
    if (banner) banner.hidden = !active;
    if (active && testCard) testCard.hidden = true;
    if (!active && Speech) Speech.abort();
    models.forEach(render);
    syncVoiceForm();
    if (updateUrl) writeModeToUrl();
    if (active) {
      var first = page.querySelector('.fill-row:not(.fill-answered) .fill-inline-input');
      if (first && updateUrl) first.focus({ preventScroll: true });
    }
  }

  // ---- sign-in gate (teaser for anonymous visitors) ----------------------------
  // Same rules as practice_loop.js: product gate only, fails OPEN when Firebase auth is unusable
  // (no config, SDK blocked, not resolved in time) or in embedded in-app browsers.
  var GATE_AUTH_TIMEOUT_MS = 1500;
  var gateNotice = null;
  var gateChecking = false;

  function authAvailable() {
    var cfg = window.FIREBASE_WEB_CONFIG;
    return !!(
      cfg && cfg.apiKey &&
      typeof window.firebase !== 'undefined' &&
      window.VerbBoardAuth &&
      typeof window.VerbBoardAuth.currentUser === 'function' &&
      typeof window.VerbBoardAuth.ready === 'function'
    );
  }

  function inEmbeddedBrowser() {
    return /; wv\)|FBAN|FBAV|FB_IAB|Instagram|LinkedInApp|Snapchat|MicroMessenger|\bLine\//i.test(
      navigator.userAgent || ''
    );
  }

  function isAnonymousForGate() {
    if (!authAvailable() || inEmbeddedBrowser()) return Promise.resolve(false);
    var a = window.VerbBoardAuth;
    if (a.currentUser()) return Promise.resolve(false);
    var settled = false;
    var ready = Promise.resolve(a.ready()).then(function () { settled = true; });
    var timeout = new Promise(function (resolve) { setTimeout(resolve, GATE_AUTH_TIMEOUT_MS); });
    return Promise.race([ready, timeout])
      .then(function () { return settled && !a.currentUser(); })
      .catch(function () { return false; });
  }

  function hideGateNotice() {
    if (gateNotice) gateNotice.hidden = true;
  }

  function showGateNotice(focusButton, textKey) {
    textKey = textKey || 'board.fill_gate';
    if (!gateNotice) {
      gateNotice = el('div', 'fill-gate');
      gateNotice.id = 'fill-gate';
      gateNotice.setAttribute('role', 'status');
      gateNotice.appendChild(el('p', 'fill-gate-text', t(textKey)));
      var signIn = el('button', 'btn-pill-navy fill-gate-btn', t('board.fill_gate_btn'));
      signIn.type = 'button';
      signIn.addEventListener('click', function () {
        var a = auth();
        if (a && a.signIn) {
          Promise.resolve(a.signIn()).catch(function (err) {
            console.warn('VB: fill gate sign-in failed', (err && err.code) || err);
          });
        }
      });
      gateNotice.appendChild(signIn);
      var headingRow = toggle.closest('.examples-heading-row');
      if (headingRow && headingRow.parentNode) {
        headingRow.parentNode.insertBefore(gateNotice, headingRow.nextSibling);
      } else {
        toggle.parentNode.appendChild(gateNotice);
      }
    }
    gateNotice.querySelector('.fill-gate-text').textContent = t(textKey);
    gateNotice.hidden = false;
    announce(t(textKey));
    if (focusButton) gateNotice.querySelector('button').focus({ preventScroll: false });
  }

  // Popup sign-in completes without a reload: enter fill mode the visitor asked for.
  window.addEventListener('vb:progress-hydrated', function () {
    if (gateNotice && !gateNotice.hidden && !active) {
      hideGateNotice();
      setActive(true, true);
    } else if (gateNotice && !gateNotice.hidden && active) {
      hideGateNotice(); // signed in after the "save your progress" prompt
    }
  });

  // Anonymous visitors who answered a few sentences are offered a sign-in to keep their progress.
  // Fails open like the gate (auth unusable or embedded browser: no prompt), shown at most once.
  var saveNudgeShown = false;
  function maybeShowSaveNudge() {
    if (saveNudgeShown) return;
    saveNudgeShown = true;
    isAnonymousForGate().then(function (anonymous) {
      if (anonymous) showGateNotice(false, 'board.fill_save');
    });
  }

  // "Test yourself" card (#154): after the first audio play the page offers a one-tap way into fill mode.
  // Set-once beacons count shown and tapped. Skipped during a practice session (its own bar is up).
  var testCardShown = false;
  function maybeShowTestCard() {
    if (testCardShown || active || sayActive || gateRequired) return; // the card is for the ungated mode
    try {
      if (localStorage.getItem('practice_session:' + language)) return;
    } catch (_) {}
    var headingRow = toggle.closest('.examples-heading-row');
    if (!headingRow || !headingRow.parentNode) return;
    testCardShown = true;
    testCard = el('div', 'fill-test-card');
    testCard.appendChild(el('p', 'fill-test-card-text', t('board.test_card_text')));
    var go = el('button', 'btn-pill-navy fill-test-card-btn', t('board.test_card_btn'));
    go.type = 'button';
    go.addEventListener('click', function () {
      postEvent('test_card_tapped');
      testCard.hidden = true;
      requestFill(true);
      headingRow.scrollIntoView({ block: 'start', behavior: 'smooth' });
    });
    testCard.appendChild(go);
    headingRow.parentNode.insertBefore(testCard, headingRow);
    postEvent('test_card_shown');
  }
  window.addEventListener('vb:learn-audio-played', maybeShowTestCard, { once: true });

  function requestFill(updateUrl) {
    if (!gateRequired) {
      setActive(true, updateUrl);
      return;
    }
    if (gateChecking) return;
    gateChecking = true;
    isAnonymousForGate().then(function (anonymous) {
      gateChecking = false;
      if (anonymous) {
        showGateNotice(updateUrl);
      } else {
        hideGateNotice();
        setActive(true, updateUrl);
      }
    });
  }

  toggle.hidden = false;
  var toggleWrap = document.getElementById('fill-toggle-wrap');
  if (toggleWrap) toggleWrap.hidden = false;
  toggle.addEventListener('click', function () {
    if (active) {
      setActive(false, true);
    } else {
      requestFill(true);
    }
  });

  window.addEventListener('pagehide', function () {
    sendSession('pagehide');
  });
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'hidden') sendSession('hidden');
  });
  refreshToken();
  window.addEventListener('vb:progress-hydrated', refreshToken);
  setInterval(refreshToken, 50 * 60 * 1000);

  // No recognizer in this browser: the Fill banner must not offer to say it.
  if (banner && !speechAvailable() && t('board.fill_banner_type')) banner.textContent = t('board.fill_banner_type');
  if (sayToggle && speechAvailable()) {
    sayToggle.hidden = false;
    sayToggle.addEventListener('click', function () {
      setSay(!sayActive, true);
    });
  }

  var wantedMode = '';
  try {
    wantedMode = new URLSearchParams(window.location.search).get('mode') || '';
  } catch (_) {}
  if (wantedMode === 'fill') requestFill(false);
  else if (wantedMode === 'say') setSay(true, false);
})();
