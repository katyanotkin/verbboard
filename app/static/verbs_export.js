'use strict';

// Client-side CSV export of a user's known verbs for the current language, in a plain
// "front,back" shape Anki's CSV importer reads directly. No
// server-side export endpoint: fetches the full verb catalog page-by-page
// from the existing /api/verbs endpoint, then filters to the known set
// already in localStorage.
(function () {
  function csvEscape(value) {
    var s = value == null ? '' : String(value);
    // Neutralize spreadsheet formula injection (Excel/Numbers, not Anki) if
    // this CSV is ever opened outside Anki: a value starting with one of
    // these is otherwise interpreted as a formula on open.
    if (/^[=+\-@\t\r]/.test(s)) {
      s = "'" + s;
    }
    if (/[",\r\n]/.test(s)) {
      s = '"' + s.replace(/"/g, '""') + '"';
    }
    return s;
  }

  function fetchAllVerbs(language, uiLang) {
    var all = [];
    var limit = 100;

    function fetchPage(offset) {
      return fetch(
        '/api/verbs?language=' + encodeURIComponent(language) +
          '&ui_language=' + encodeURIComponent(uiLang) +
          '&include_translations=1' +
          '&offset=' + offset +
          '&limit=' + limit,
        { credentials: 'same-origin' }
      )
        .then(function (res) {
          if (!res.ok) throw new Error('verbs fetch failed: ' + res.status);
          return res.json();
        })
        .then(function (data) {
          all = all.concat(data.verbs || []);
          if (data.has_more) return fetchPage(offset + limit);
          return all;
        });
    }

    return fetchPage(0);
  }

  function downloadCsv(filename, csvText) {
    var blob = new Blob([csvText], { type: 'text/csv;charset=utf-8;' });
    var url = URL.createObjectURL(blob);
    var link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  }

  document.addEventListener('DOMContentLoaded', function () {
    var btn = document.getElementById('vb-export-btn');
    if (!btn || !window.VerbBoardStorage) return;

    var lang = window.VB_LANGUAGE;
    var uiLang = window.VB_UI_LANG || 'en';

    function sendBeacon() {
      try {
        fetch('/api/analytics/practice_event', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ event: 'export_clicked' }),
          keepalive: true
        }).catch(function () {});
      } catch (e) { /* analytics must never block the export */ }
    }

    var status = document.getElementById('vb-export-status');

    function showStatus(text) {
      if (status) status.textContent = text || '';
    }

    btn.addEventListener('click', function () {
      if (btn.disabled) return;
      var knownSet = window.VerbBoardStorage.readSet('known:' + lang);
      sendBeacon();
      showStatus('');
      // Nothing starred: say so instead of exporting a catalog the learner
      // did not choose (issue #138). The button stays visible so it is found.
      if (knownSet.size === 0) {
        showStatus(btn.getAttribute('data-empty-msg') || '');
        return;
      }

      btn.disabled = true;
      var originalText = btn.textContent;
      btn.textContent = '…';

      fetchAllVerbs(lang, uiLang)
        .then(function (allVerbs) {
          var lines = allVerbs
            .filter(function (v) { return knownSet.has(v.id); })
            .map(function (v) { return csvEscape(v.lemma) + ',' + csvEscape(v.translation || ''); });
          if (!lines.length) {
            showStatus(btn.getAttribute('data-empty-msg') || '');
            return;
          }
          downloadCsv('verbboard_' + lang + '_known.csv', lines.join('\r\n'));
        })
        .catch(function (err) {
          console.error('Verb export failed:', err);
        })
        .finally(function () {
          btn.disabled = false;
          btn.textContent = originalText;
        });
    });
  });
})();
