// Throwaway speech-recognition PoC (issue #130). One word per language.
(function () {
  'use strict';
  var WORDS = [
    { lang: 'en', tag: 'en-US', word: 'speaks' },
    { lang: 'es', tag: 'es-ES', word: 'hablo' },
    { lang: 'it', tag: 'it-IT', word: 'parlo' },
    { lang: 'fr', tag: 'fr-FR', word: 'parle' },
    { lang: 'pt', tag: 'pt-BR', word: 'falo' },
    { lang: 'ru', tag: 'ru-RU', word: 'говорю' },
    { lang: 'he', tag: 'he-IL', word: 'מדבר' },
    { lang: 'tr', tag: 'tr-TR', word: 'konuşuyorum' }
  ];
  var SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  var logEl = document.getElementById('log');
  var report = [];

  function log(msg) {
    var line = new Date().toISOString().slice(11, 19) + ' ' + msg;
    report.push(line);
    logEl.textContent = report.join('\n');
  }

  function norm(s) {
    return String(s || '').normalize('NFC').toLowerCase()
      .replace(/[֑-ׇ]/g, '').replace(/ё/g, 'е')
      .replace(/[.,!?¿¡"'’]/g, '').replace(/\s+/g, ' ').trim();
  }
  function passes(alts, word) {
    var target = norm(word);
    return alts.some(function (a) {
      var t = norm(a.transcript);
      return t === target || t.split(' ').pop() === target;
    });
  }

  var standalone = window.matchMedia && matchMedia('(display-mode: standalone)').matches;
  var env = [
    'url: ' + location.href,
    'ua: ' + navigator.userAgent,
    'referrer: ' + (document.referrer || '(none)'),
    'standalone: ' + standalone,
    'secure context: ' + window.isSecureContext,
    'SpeechRecognition: ' + (window.SpeechRecognition ? 'yes' : 'no') +
      ', webkitSpeechRecognition: ' + (window.webkitSpeechRecognition ? 'yes' : 'no'),
    'getUserMedia: ' + !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia),
    'online: ' + navigator.onLine
  ];
  var envEl = document.getElementById('env');
  function showEnv() { envEl.textContent = env.join('\n'); }
  showEnv();
  if (navigator.permissions && navigator.permissions.query) {
    navigator.permissions.query({ name: 'microphone' }).then(function (p) {
      env.push('permission state: ' + p.state);
      showEnv();
      p.onchange = function () { log('permission changed: ' + p.state); };
    }, function (e) { env.push('permission query failed: ' + e.name); showEnv(); });
  } else {
    env.push('permissions API: unavailable');
    showEnv();
  }

  document.getElementById('gum').addEventListener('click', function () {
    var out = document.getElementById('gumres');
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      out.textContent = 'getUserMedia missing';
      log('gum: missing');
      return;
    }
    navigator.mediaDevices.getUserMedia({ audio: true }).then(function (stream) {
      stream.getTracks().forEach(function (t) { t.stop(); });
      out.textContent = 'granted';
      log('gum: granted');
    }, function (e) {
      out.textContent = 'failed: ' + e.name + ' ' + e.message;
      log('gum: failed ' + e.name);
    });
  });

  document.getElementById('copy').addEventListener('click', function () {
    var text = env.join('\n') + '\n\n' + report.join('\n');
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { log('report copied'); },
        function () { log('copy failed, select the log by hand'); });
    } else { log('clipboard unavailable, select the log by hand'); }
  });

  var board = document.getElementById('board');
  var active = null;

  WORDS.forEach(function (item) {
    var card = document.createElement('div');
    card.className = 'card';
    var row = document.createElement('div');
    row.className = 'row';
    var lang = document.createElement('span');
    lang.className = 'lang';
    lang.textContent = item.lang + ' (' + item.tag + ')';
    var word = document.createElement('span');
    word.className = 'word';
    word.textContent = item.word;
    word.lang = item.lang;
    var btn = document.createElement('button');
    btn.textContent = 'Mic';
    var res = document.createElement('div');
    res.className = 'res';
    row.appendChild(lang); row.appendChild(word); row.appendChild(btn);
    card.appendChild(row); card.appendChild(res);
    board.appendChild(card);

    if (!SR) { btn.disabled = true; res.textContent = 'not supported in this browser'; return; }

    btn.addEventListener('click', function () {
      if (active) { try { active.abort(); } catch (e) { /* ignore */ } }
      var rec = new SR();
      active = rec;
      rec.lang = item.tag;
      rec.maxAlternatives = 5;
      rec.interimResults = false;
      rec.continuous = false;
      var got = false;
      btn.classList.add('rec');
      res.className = 'res';
      res.textContent = 'listening...';
      log(item.lang + ': start');
      rec.onaudiostart = function () { log(item.lang + ': audiostart'); };
      rec.onspeechstart = function () { log(item.lang + ': speechstart'); };
      rec.onresult = function (ev) {
        got = true;
        var alts = [];
        var r = ev.results[ev.results.length - 1];
        for (var i = 0; i < r.length; i++) alts.push({ transcript: r[i].transcript, confidence: r[i].confidence });
        var ok = passes(alts, item.word);
        res.className = 'res ' + (ok ? 'pass' : 'fail');
        res.textContent = (ok ? 'PASS' : 'NO MATCH') + '\n' + alts.map(function (a) {
          return '"' + a.transcript + '" ' + (a.confidence || 0).toFixed(2);
        }).join('\n');
        log(item.lang + ': ' + (ok ? 'pass' : 'nomatch') + ' ' + JSON.stringify(alts));
      };
      rec.onerror = function (ev) {
        res.className = 'res fail';
        res.textContent = 'error: ' + ev.error + (ev.message ? ' (' + ev.message + ')' : '');
        log(item.lang + ': error ' + ev.error + ' ' + (ev.message || ''));
      };
      rec.onend = function () {
        btn.classList.remove('rec');
        if (!got && res.textContent === 'listening...') res.textContent = 'ended with no result';
        log(item.lang + ': end');
        if (active === rec) active = null;
      };
      try { rec.start(); } catch (e) {
        res.textContent = 'start threw: ' + e.name;
        log(item.lang + ': start threw ' + e.name);
        btn.classList.remove('rec');
      }
    });
  });
})();
