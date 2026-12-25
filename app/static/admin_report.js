(function () {
  "use strict";

  var config = document.getElementById("admin-report-config");
  if (!config) return;
  var apiUrl = config.dataset.apiUrl;
  var SINCE_KEY = "admin_report_invite_date";
  var DEFAULT_SINCE = "2026-10-01"; // first closed-testing invite

  var fromInput = document.getElementById("report-from");
  var toInput = document.getElementById("report-to");
  var sinceInput = document.getElementById("report-since");
  var compareInput = document.getElementById("report-compare");
  var errorBox = document.getElementById("report-error");
  var body = document.getElementById("report-body");

  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function isoDaysAgo(days) {
    var d = new Date(Date.now() - days * 86400000);
    return d.toISOString().slice(0, 10);
  }

  function readSince() {
    try { return localStorage.getItem(SINCE_KEY) || DEFAULT_SINCE; } catch (_) { return DEFAULT_SINCE; }
  }

  function saveSince(value) {
    try {
      if (value) localStorage.setItem(SINCE_KEY, value);
      else localStorage.removeItem(SINCE_KEY);
    } catch (_) {}
  }

  function deltaHtml(report, key, isPct) {
    if (!report.deltas || !report.deltas[key]) return "";
    var d = report.deltas[key];
    var sign = d.delta > 0 ? "+" : "";
    var cls = d.delta > 0 ? "delta-up" : (d.delta < 0 ? "delta-down" : "delta-flat");
    var unit = isPct ? " pp" : "";
    return '<div class="stat-delta ' + cls + '">' + escapeHtml(sign + d.delta + unit) +
      " vs " + escapeHtml(d.previous + (isPct ? "%" : "")) + "</div>";
  }

  function tile(label, value, sub, delta) {
    return '<div class="stat"><div class="stat-label">' + escapeHtml(label) + "</div>" +
      '<div class="stat-val">' + escapeHtml(value) + "</div>" +
      '<div class="cell-meta">' + escapeHtml(sub) + "</div>" + delta + "</div>";
  }

  function trendSvg(daily) {
    var width = 640, height = 140, pad = 4;
    var max = 1;
    daily.forEach(function (row) { max = Math.max(max, row.sessions); });
    var slot = (width - pad * 2) / Math.max(daily.length, 1);
    var barWidth = Math.max(slot - 2, 1);
    var bars = daily.map(function (row, i) {
      var x = pad + i * slot;
      function bar(count, cls) {
        var h = (count / max) * (height - 20);
        return '<rect class="' + cls + '" x="' + x.toFixed(1) + '" y="' + (height - 16 - h).toFixed(1) +
          '" width="' + barWidth.toFixed(1) + '" height="' + h.toFixed(1) + '"><title>' +
          escapeHtml(row.date + ": " + row.sessions + " sessions, " + row.registered + " registered, " + row.twa + " TWA") +
          "</title></rect>";
      }
      return bar(row.sessions, "trend-bar-all") + bar(row.registered, "trend-bar-registered") + bar(row.twa, "trend-bar-twa");
    }).join("");
    var first = daily.length ? daily[0].date : "";
    var last = daily.length ? daily[daily.length - 1].date : "";
    return '<svg class="trend-svg" viewBox="0 0 ' + width + " " + height + '" role="img" aria-label="Daily sessions">' + bars +
      '<text class="trend-axis" x="' + pad + '" y="' + (height - 3) + '">' + escapeHtml(first) + "</text>" +
      '<text class="trend-axis" text-anchor="end" x="' + (width - pad) + '" y="' + (height - 3) + '">' + escapeHtml(last) + "</text></svg>" +
      '<div class="cell-meta"><span class="legend-all">all sessions</span> <span class="legend-registered">registered</span> <span class="legend-twa">TWA</span> (peak ' + escapeHtml(max) + ")</div>";
  }

  function table(headers, rows) {
    return "<table><thead><tr>" + headers.map(function (h) { return "<th>" + escapeHtml(h) + "</th>"; }).join("") +
      "</tr></thead><tbody>" + rows.map(function (r) {
        return "<tr>" + r.map(function (c) { return "<td>" + escapeHtml(c) + "</td>"; }).join("") + "</tr>";
      }).join("") + "</tbody></table>";
  }

  var ENGAGEMENT_LABELS = {
    verb_viewed: "Viewed a verb",
    home_viewed: "Home viewed (since 2026-09-24)",
    votd_clicked: "Verb of the Day clicked (since 2026-09-24)",
    practice_started: "Practice started",
    practice_completed: "Practice completed",
    practice_gate_shown: "Practice gate shown",
    plus_notice_shown: "Plus notice shown",
    practice_gate_then_signed_in: "Gate shown, then signed in",
    fill_started: "Fill practice started",
    share_tapped: "Share button tapped",
    test_card_shown: "Test yourself card shown (/learn)",
    test_card_tapped: "Test yourself card tapped",
    speech_supported: "Speech check available (/learn fill mode)",
    speech_started: "Speech check: mic tapped",
    speech_answered: "Speech check: answered by voice",
    say_started: "Say sentences: mic tapped",
    say_matched: "Say sentences: sentence matched",
    share_landed: "Opened a shared link",
    export_clicked: "Anki CSV export tapped (/verbs)",
    rate_clicked: "Rate link tapped (Android, any source)",
    rate_clicked_practice: "Rate link tapped after practice",
    rate_clicked_votd: "Rate link tapped after 5th Verb of the Day"
  };

  function engagementLabel(flag) {
    return ENGAGEMENT_LABELS[flag] || flag.replace(/_/g, " ");
  }

  function pctOf(part, whole) {
    return whole ? (Math.round(1000 * part / whole) / 10) + "%" : "-";
  }

  function breakdownRows(counts, total) {
    return Object.keys(counts).sort(function (a, b) { return counts[b] - counts[a]; }).map(function (key) {
      return [key, counts[key], pctOf(counts[key], total)];
    });
  }

  function retentionCell(entry) {
    return entry.pct === null ? "-" : entry.pct + "% (" + entry.returned + "/" + entry.n + ")";
  }

  function retentionRow(label, block) {
    return [label, block.users, retentionCell(block.d1), retentionCell(block.d7), retentionCell(block.d30),
      retentionCell(block.d1_7), retentionCell(block.d8_30)];
  }

  function retentionHtml(retention) {
    if (!retention || !retention.overall) return "";
    var rows = [retentionRow("All", retention.overall)].concat((retention.weekly || []).map(function (week) {
      return retentionRow("Week of " + week.cohort_week, week);
    }));
    return '<div class="card card-body"><h2>Signed-in retention</h2>' +
      '<p class="cell-meta">Share of signed-in users who came back, by the week of their first signed-in session. ' +
      "Day 1/7/30 = a session exactly that many days later; 1-7 and 8-30 = at least one session in that window. " +
      "Format: % (returned/eligible); \"-\" = no cohort old enough yet. Ignores the date range above. " +
      escapeHtml(retention.caveat || "") + "</p>" +
      table(["Cohort", "Users", "Day 1", "Day 7", "Day 30", "Days 1-7", "Days 8-30"], rows) + "</div>";
  }

  function signInHtml(signIn) {
    if (!signIn) return "";
    var byBranch = signIn.by_branch || {};
    var failuresByBranch = signIn.failures_by_branch || {};
    var branchNames = Object.keys(byBranch);
    Object.keys(failuresByBranch).forEach(function (name) {
      if (branchNames.indexOf(name) === -1) branchNames.push(name);
    });
    var branchRows = branchNames.sort().map(function (name) {
      var tapped = byBranch[name] ? byBranch[name].tapped : 0;
      var signedIn = byBranch[name] ? byBranch[name].signed_in : 0;
      return [name, tapped, signedIn, tapped - signedIn, failuresByBranch[name] || 0];
    });
    var codeRows = Object.keys(signIn.failures_by_code || {}).sort(function (a, b) {
      return signIn.failures_by_code[b] - signIn.failures_by_code[a];
    }).map(function (code) { return [code.replace(/_/g, " "), signIn.failures_by_code[code]]; });
    return '<div class="card card-body"><h2>Sign-in attempts</h2>' +
      '<p class="cell-meta">Tapped = first sign-in tap of the session-day. "Not signed in" = no account on that session yet, so ' +
      "it overstates failure when someone signs in later or on another device. Failed attempts are counted by error code since the " +
      "failure beacon shipped (issue #140); the standalone sign-in page is listed as signin_page. " +
      "\"popup closed\" includes visitors who closed the window on purpose, and counts are a lower bound (the beacon is rate limited). " +
      escapeHtml(signIn.failed_sessions) + " sessions had at least one failed attempt.</p>" +
      table(["Entry point", "Tapped", "Signed in", "Not signed in", "Failed attempts"], branchRows) +
      table(["Failure code", "Attempts"], codeRows) + "</div>";
  }

  function allTimeHtml(allTime) {
    var practice = allTime.practice || {};
    var hits = allTime.search_hits || {};
    var practiceRows = [["Practice users (total ever)", practice.practice_users_total]];
    var byLang = practice.practice_by_language || {};
    Object.keys(byLang).sort(function (a, b) { return byLang[b] - byLang[a]; }).forEach(function (lang) {
      practiceRows.push(["Practice users: " + lang, byLang[lang]]);
    });
    var generatedRows = [
      ["Generated verbs", hits.autogen_verbs_total],
      ["Generated, searched again", hits.autogen_verbs_searched_again],
      ["Repeat searches (generated)", hits.autogen_hits_total]
    ];
    var topRows = (hits.top || []).map(function (row) {
      return [row.verb_id + (row.autogen ? " (generated)" : ""), row.hits];
    });
    return retentionHtml(allTime.retention) + '<div class="card card-body"><h2>All time</h2>' +
      '<p class="cell-meta">Whole-collection numbers; they ignore the date range above.</p>' +
      table(["Practice", "Count"], practiceRows) +
      table(["Generated verbs", "Count"], generatedRows) +
      table(["Top searched verbs", "Hits"], topRows) + "</div>";
  }

  function render(report) {
    var reg = report.registered, twa = report.twa, users = report.users, eng = report.engagement;
    var total = report.non_bot_sessions;
    var html = '<div class="card card-body"><div class="cell-meta">' +
      escapeHtml(report.range.date_from + " to " + report.range.date_to + " (" + report.range.days + " days)") +
      " &middot; " + escapeHtml(report.non_bot_sessions) + " non-bot sessions, " + escapeHtml(report.bot_sessions) +
      " bot sessions excluded</div></div>";

    html += '<div class="stats stats-4">' +
      tile("Registered sessions", reg.sessions_with_uid + " (" + reg.pct + "%)",
        reg.distinct_users + " distinct users, " + reg.new_registrations + " new registrations",
        deltaHtml(report, "registered.sessions_with_uid", false)) +
      tile("TWA (Play app) sessions", twa.sessions + " (" + twa.pct + "%)",
        twa.signed_in_users + " signed-in users",
        deltaHtml(report, "twa.sessions", false)) +
      tile("Legacy TWA (approx.)", String(twa.legacy_approximate_sessions),
        "before the twa flag existed", deltaHtml(report, "twa.legacy_approximate_sessions", false)) +
      tile("Non-bot sessions", String(report.non_bot_sessions), "denominator for percentages",
        deltaHtml(report, "non_bot_sessions", false)) +
      "</div>";

    html += '<div class="stats stats-4">' +
      tile("Registered users", String(users.total_registered), "all time, excluding own accounts", "") +
      tile("Active users", String(users.active_in_range), "profile updated in range",
        deltaHtml(report, "users.active_in_range", false)) +
      tile("Verb of the Day click rate", pctOf(eng.votd_clicked, eng.home_viewed),
        eng.votd_clicked + " clicks / " + eng.home_viewed + " home views",
        deltaHtml(report, "engagement.votd_rate", true)) +
      tile("Practice completed", String(eng.practice_completed), eng.practice_started + " started",
        deltaHtml(report, "engagement.practice_completed", false)) +
      "</div>";

    html += '<div class="card card-body"><p class="cell-meta">' + escapeHtml(twa.note) +
      " Tracking since " + escapeHtml(twa.tracking_since) + ".</p></div>";

    html += '<div class="card card-body"><h2>Daily trend</h2>' + trendSvg(report.daily) + "</div>";

    var engagementRows = Object.keys(report.engagement).map(function (flag) {
      return [engagementLabel(flag), report.engagement[flag]];
    });
    var deviceRows = Object.keys(report.by_device).sort().map(function (name) {
      return [name, report.by_device[name]];
    });
    html += '<div class="card card-body"><h2>Engagement (sessions)</h2>' + table(["Signal", "Sessions"], engagementRows) + "</div>";
    html += signInHtml(report.sign_in);
    html += '<div class="card card-body"><h2>Devices</h2>' + table(["Device", "Sessions"], deviceRows) + "</div>";
    html += '<div class="card card-body"><h2>Language studied</h2>' +
      table(["Language", "Sessions", "% of non-bot"], breakdownRows(report.by_language, total)) + "</div>";
    html += '<div class="card card-body"><h2>UI language</h2>' +
      table(["UI language", "Sessions", "% of non-bot"], breakdownRows(report.by_ui_lang, total)) +
      '<p class="cell-meta">Deliberate picks in the home page dropdown (since 2026-09-25): ' +
      escapeHtml(Object.keys(report.ui_lang_selected).map(function (k) { return k + " " + report.ui_lang_selected[k]; }).join(", ") || "none") +
      "</p></div>";
    html += allTimeHtml(report.all_time || {});
    body.innerHTML = html;
  }

  function run() {
    errorBox.hidden = true;
    var params = new URLSearchParams({
      date_from: fromInput.value,
      date_to: toInput.value,
      compare: compareInput.checked ? "true" : "false",
    });
    body.innerHTML = '<p class="text-muted">Loading...</p>';
    fetch(apiUrl + "?" + params.toString(), { headers: { Accept: "application/json" } })
      .then(function (res) {
        return res.json().catch(function () { return {}; }).then(function (data) {
          if (!res.ok) throw new Error(data.detail || ("HTTP " + res.status));
          return data;
        });
      })
      .then(render)
      .catch(function (err) {
        body.innerHTML = "";
        errorBox.textContent = String(err && err.message ? err.message : err);
        errorBox.hidden = false;
      });
  }

  function applyPreset(preset) {
    toInput.value = isoDaysAgo(0);
    if (preset === "since") {
      if (!sinceInput.value) {
        errorBox.textContent = "Set a Since date first.";
        errorBox.hidden = false;
        return;
      }
      fromInput.value = sinceInput.value;
    } else {
      fromInput.value = isoDaysAgo(Number(preset) - 1);
    }
    run();
  }

  fromInput.value = config.dataset.defaultFrom;
  toInput.value = config.dataset.defaultTo;
  sinceInput.value = readSince();
  sinceInput.addEventListener("change", function () { saveSince(sinceInput.value); });
  compareInput.addEventListener("change", run);
  document.getElementById("report-run").addEventListener("click", run);
  Array.prototype.forEach.call(document.querySelectorAll("[data-preset]"), function (btn) {
    btn.addEventListener("click", function () { applyPreset(btn.dataset.preset); });
  });

  run();
})();
