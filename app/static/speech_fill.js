// Say-it-aloud check for the inline "Fill in the blank" mode (issue #167, design: docs/design/speech-exercise.md).
// Pure matching (word or whole sentence, graded with VerbBoardFillGrade, Node-tested) plus a thin wrapper over
// the browser's SpeechRecognition. The browser sends the audio to its vendor; we receive only text and store nothing.
(function () {
  'use strict';

  var root = typeof window !== 'undefined' ? window : globalThis;

  // Recognition language tags for every study language; which ones are offered is a server setting.
  var TAGS = {
    en: 'en-US', es: 'es-ES', it: 'it-IT', fr: 'fr-FR', pt: 'pt-BR',
    ru: 'ru-RU', he: 'he-IL', tr: 'tr-TR',
  };
  // Sentence mode passes when at least this share of the sentence's words was heard in order.
  var MIN_SENTENCE_COVERAGE = 0.5;
  var RANK = { wrong: 0, empty: 0, accent: 1, correct: 2 };
  // Quotes and sentence punctuation become spaces; apostrophes stay (English I'm, French j'ai).
  var PUNCTUATION = /[.,!?¿¡;:"“”«»()…—–־-]/g;

  var current = null;

  function recognitionCtor() {
    return root.SpeechRecognition || root.webkitSpeechRecognition || null;
  }

  function supported() {
    return !!recognitionCtor();
  }

  function tokens(grade, language, text) {
    // The Hebrew maqaf (U+05BE) sits inside the niqqud range the grader strips, so split on it first.
    var cleaned = grade.normalize(language, String(text == null ? '' : text).replace(/־/g, ' ')).replace(PUNCTUATION, ' ');
    return cleaned.split(/\s+/).filter(Boolean);
  }

  function better(a, b) {
    return (RANK[b] || 0) > (RANK[a] || 0) ? b : a;
  }

  function answerWordCount(answer, alternatives) {
    var count = 1;
    [answer].concat(alternatives || []).forEach(function (entry) {
      String(entry || '').split('/').forEach(function (part) {
        count = Math.max(count, part.trim().split(/\s+/).filter(Boolean).length);
      });
    });
    return count;
  }

  // The learner may say a pronoun first ("yo hablo"): compare the whole transcript, then its last
  // k words for k up to the answer's own length plus one. Only the top transcript is used (strict).
  function matchWord(grade, language, transcript, answer, alternatives) {
    var words = tokens(grade, language, transcript);
    if (!words.length) return 'empty';
    var best = grade.grade(language, words.join(' '), answer, alternatives);
    var longest = Math.min(words.length, answerWordCount(answer, alternatives) + 1);
    for (var k = 1; k <= longest; k += 1) {
      best = better(best, grade.grade(language, words.slice(-k).join(' '), answer, alternatives));
    }
    return best;
  }

  function sameWord(grade, language, heard, expected) {
    return grade.grade(language, heard, expected, []) !== 'wrong';
  }

  // Longest common subsequence over words, so a repeated or dropped word costs one word, not the sentence.
  function coverageOf(grade, language, heardWords, expectedWords) {
    if (!expectedWords.length) return 0;
    var prev = [];
    var i;
    var j;
    for (j = 0; j <= heardWords.length; j += 1) prev.push(0);
    for (i = 1; i <= expectedWords.length; i += 1) {
      var row = [0];
      for (j = 1; j <= heardWords.length; j += 1) {
        row.push(
          sameWord(grade, language, heardWords[j - 1], expectedWords[i - 1])
            ? prev[j - 1] + 1
            : Math.max(prev[j], row[j - 1])
        );
      }
      prev = row;
    }
    return prev[heardWords.length] / expectedWords.length;
  }

  // Aligned (expected index, heard index) pairs of a word LCS; expected positions in [skipFrom, skipTo)
  // are the verb's own slot and can never match, so only the words around the verb act as anchors.
  function alignAnchors(grade, language, heardWords, expectedWords, skipFrom, skipTo) {
    var n = expectedWords.length;
    var m = heardWords.length;
    var table = [];
    var i;
    var j;
    for (i = 0; i <= n; i += 1) {
      table.push([]);
      for (j = 0; j <= m; j += 1) table[i].push(0);
    }
    function usable(index) { return index < skipFrom || index >= skipTo; }
    for (i = 1; i <= n; i += 1) {
      for (j = 1; j <= m; j += 1) {
        table[i][j] = usable(i - 1) && sameWord(grade, language, heardWords[j - 1], expectedWords[i - 1])
          ? table[i - 1][j - 1] + 1
          : Math.max(table[i - 1][j], table[i][j - 1]);
      }
    }
    var pairs = [];
    i = n;
    j = m;
    while (i > 0 && j > 0) {
      if (usable(i - 1) && sameWord(grade, language, heardWords[j - 1], expectedWords[i - 1]) && table[i][j] === table[i - 1][j - 1] + 1) {
        pairs.push([i - 1, j - 1]);
        i -= 1;
        j -= 1;
      } else if (table[i - 1][j] >= table[i][j - 1]) {
        i -= 1;
      } else {
        j -= 1;
      }
    }
    return pairs;
  }

  // The part of the sentence token the form shares with its neighbours (Hebrew ו/ה/ש prefixes, French j').
  function fragmentBefore(prefix) {
    var found = String(prefix || '').match(/[^\s.,!?¿¡;:"“”«»()…—–־-]+$/);
    return found ? found[0] : '';
  }
  function fragmentAfter(suffix) {
    var found = String(suffix || '').match(/^[^\s.,!?¿¡;:"“”«»()…—–־-]+/);
    return found ? found[0] : '';
  }

  // Anchored slot: the form must be heard where it sits in the sentence, between the heard words that
  // match the sentence words on either side of it (one word of tolerance each way).
  function matchAnchored(grade, language, heardWords, sentence, answer, alternatives, position) {
    var expected = tokens(grade, language, sentence);
    var before = fragmentBefore(position.prefix);
    var after = fragmentAfter(position.suffix);
    var fullAnswer = before + answer + after;
    var fullAlts = (alternatives || []).map(function (alt) { return before + alt + after; });
    var slotFrom = tokens(grade, language, position.prefix).length - (before ? 1 : 0);
    var slotTo = slotFrom + Math.max(1, tokens(grade, language, fullAnswer).length);
    var pairs = alignAnchors(grade, language, heardWords, expected, slotFrom, slotTo);
    var left = -1;
    var right = heardWords.length;
    pairs.forEach(function (pair) {
      if (pair[0] < slotFrom && pair[1] > left) left = pair[1];
      if (pair[0] >= slotTo && pair[1] < right) right = pair[1];
    });
    var windowStart = Math.max(0, left);
    var windowEnd = Math.min(heardWords.length, right + 1);
    var size = answerWordCount(fullAnswer, fullAlts);
    var form = 'wrong';
    var start;
    var len;
    for (start = windowStart; start < windowEnd; start += 1) {
      for (len = 1; len <= size + 1 && start + len <= windowEnd; len += 1) {
        var candidate = heardWords.slice(start, start + len).join(' ');
        form = better(form, grade.grade(language, candidate, fullAnswer, fullAlts));
        if (before || after) form = better(form, grade.grade(language, candidate, answer, alternatives));
      }
    }
    var slotSize = slotTo - slotFrom;
    var coverage = (pairs.length + (form !== 'wrong' ? slotSize : 0)) / expected.length;
    return {
      result: form !== 'wrong' && coverage >= MIN_SENTENCE_COVERAGE ? form : 'wrong',
      coverage: coverage,
      slot: heardWords.slice(windowStart, windowEnd).join(' '),
      window: [windowStart, windowEnd],
    };
  }

  // Whole sentence: the verb form must be heard AND most of the sentence must be said.
  // With position ({prefix, suffix}: the sentence text around the form) the form must also be heard in
  // its own slot; without it, anywhere in the transcript. Returns { result, coverage, misplaced? }.
  function matchSentence(grade, language, transcript, sentence, answer, alternatives, position) {
    var heardWords = tokens(grade, language, transcript);
    if (!heardWords.length) return { result: 'empty', coverage: 0 };
    var form = 'wrong';
    var size = answerWordCount(answer, alternatives);
    for (var start = 0; start < heardWords.length; start += 1) {
      for (var len = 1; len <= size && start + len <= heardWords.length; len += 1) {
        form = better(form, grade.grade(language, heardWords.slice(start, start + len).join(' '), answer, alternatives));
      }
    }
    var coverage = coverageOf(grade, language, heardWords, tokens(grade, language, sentence));
    // A sentence with no tagged verb form (answer ''): only the share of the sentence heard counts.
    if (!answer) return { result: coverage >= MIN_SENTENCE_COVERAGE ? 'correct' : 'wrong', coverage: coverage };
    if (position && typeof position.prefix === 'string' && typeof position.suffix === 'string') {
      var anchored = matchAnchored(grade, language, heardWords, sentence, answer, alternatives, position);
      // The form was said, just not where it belongs (and enough of the sentence was said).
      anchored.misplaced = anchored.result === 'wrong' && form !== 'wrong' && coverage >= MIN_SENTENCE_COVERAGE;
      return anchored;
    }
    return { result: coverage >= MIN_SENTENCE_COVERAGE ? form : 'wrong', coverage: coverage };
  }

  function errorCode(raw) {
    if (raw === 'not-allowed' || raw === 'service-not-allowed' || raw === 'audio-capture') return 'denied';
    if (raw === 'network') return 'network';
    if (raw === 'aborted') return 'aborted';
    if (raw === 'language-not-supported') return 'unsupported';
    return 'nospeech';
  }

  function abort() {
    if (current) {
      try { current.abort(); } catch (_) {}
    }
  }

  // Stop listening but still deliver what was heard (the learner tapped the mic again to finish).
  function stop() {
    if (current) {
      try { current.stop(); } catch (_) {}
    }
  }

  // Resolves { alternatives: [{transcript, confidence}] } from the LAST result event (Chrome can fire
  // several for one utterance); rejects { code } with denied | network | aborted | unsupported | nospeech.
  // A silent drop (speech start then end with no result and no error) is 'nospeech', never a wrong answer.
  function listen(language) {
    return new Promise(function (resolve, reject) {
      var Ctor = recognitionCtor();
      if (!Ctor) { reject({ code: 'unsupported' }); return; }
      abort();
      var rec = new Ctor();
      rec.lang = TAGS[language] || language;
      rec.maxAlternatives = 3;
      rec.interimResults = false;
      rec.continuous = false;
      var last = null;
      var raw = '';
      var settled = false;
      rec.onresult = function (event) {
        var result = event.results[event.results.length - 1];
        var alternatives = [];
        for (var i = 0; i < result.length; i += 1) {
          alternatives.push({ transcript: result[i].transcript, confidence: result[i].confidence });
        }
        last = alternatives;
      };
      rec.onerror = function (event) { raw = event.error || ''; };
      rec.onend = function () {
        if (settled) return;
        settled = true;
        if (current === rec) current = null;
        if (last && last.length) resolve({ alternatives: last });
        else reject({ code: errorCode(raw) });
      };
      current = rec;
      try {
        rec.start();
      } catch (_) {
        settled = true;
        current = null;
        reject({ code: 'nospeech' });
      }
    });
  }

  var api = {
    supported: supported,
    tags: TAGS,
    matchWord: matchWord,
    matchSentence: matchSentence,
    listen: listen,
    abort: abort,
    stop: stop,
  };
  root.VerbBoardSpeech = api;
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  }
})();
