(function () {
  let authReadyResolve;

  const authReadyPromise = new Promise(function (resolve) {
    authReadyResolve = resolve;
  });

  let currentUser = null;
  let signInInProgress = false;

  // sessionStorage key used to detect sign-out across page navigations.
  // Set to the uid on login; removed on sign-out.  sessionStorage persists
  // within a browser tab across navigations but is cleared when the tab closes,
  // so it correctly tracks per-tab auth state.
  var SESSION_UID_KEY = 'vb:uid';

  // The __session cookie's uid claim carries a fixed 12h max-age (see
  // ADMIN_SESSION_MAX_AGE_SECONDS in core/admin_auth.py) that is only
  // refreshed by a POST to /api/analytics/session. That POST used to fire
  // only once per tab (see the vb:session_uid_sent guard below), so a tab
  // left open past 12h without a reload would go stale: Firebase Auth stays
  // signed in client-side but the server starts treating requests as
  // signed-out (fails closed -- denies Plus content, not a security issue).
  // Re-send well under the cookie's max-age so a long-lived tab keeps it alive.
  var SESSION_COOKIE_REFRESH_INTERVAL_MS = 6 * 60 * 60 * 1000;

  function refreshSessionCookie() {
    if (!currentUser) return;
    getIdToken().then(function (token) {
      if (!token) return;
      fetch('/api/analytics/session', {
        method: 'POST',
        headers: { Authorization: 'Bearer ' + token },
      }).catch(function () {});
    });
  }

  function config() {
    return window.FIREBASE_WEB_CONFIG || null;
  }

  function hasFirebaseConfig() {
    const cfg = config();
    return cfg && cfg.apiKey;
  }

  async function getIdToken() {
    if (!currentUser) return "";
    return await currentUser.getIdToken();
  }

  function isStandalone() {
    return window.matchMedia('(display-mode: standalone)').matches
      || window.navigator.standalone === true;
  }

  function isMobile() {
    // Popups become full tabs on mobile and lose window.opener, breaking
    // Firebase's popup auth flow. Use UA only -- maxTouchPoints fires on
    // touchscreen laptops and window.innerWidth on narrow desktop windows,
    // both of which should keep the popup flow.
    return /Mobi|Android|iPhone|iPad|Opera Mini/i.test(navigator.userAgent);
  }

  // signInWithRedirect path for the mobile browser branch (issue #55): one tap
  // instead of the legacy /auth/signin two-tap flow. Per-device override in
  // localStorage `vb_signin_redirect`: ?signin=redirect sets '1' (force on),
  // ?signin=popup sets '0' (force off, the legacy flow), ?signin=default removes
  // it. With no override the platform default applies (see useRedirectSignIn).
  // Only pages that define VB_UI_LANG carry the learner's UI language; elsewhere
  // the sign-in page falls back to Accept-Language.
  function uiLanguageQuery(prefix) {
    return window.VB_UI_LANG ? prefix + 'ui_language=' + encodeURIComponent(window.VB_UI_LANG) : '';
  }
  var REDIRECT_FLAG_KEY = 'vb_signin_redirect';
  var GIS_FLAG_KEY = 'vb_signin_gis';

  function syncRedirectFlagFromUrl() {
    try {
      var mode = new URLSearchParams(window.location.search).get('signin');
      if (mode === 'redirect') {
        localStorage.setItem(REDIRECT_FLAG_KEY, '1');
      } else if (mode === 'popup') {
        localStorage.setItem(REDIRECT_FLAG_KEY, '0');
      } else if (mode === 'default') {
        localStorage.removeItem(REDIRECT_FLAG_KEY);
      }
      // Google Identity Services path for the TWA branch (issue #88), ON by
      // default. ?signin=redirect turns it off on this device (escape hatch),
      // ?signin=gis forces it on, ?signin=default restores the default.
      if (mode === 'gis') {
        localStorage.setItem(GIS_FLAG_KEY, '1');
      } else if (mode === 'redirect') {
        localStorage.setItem(GIS_FLAG_KEY, '0');
      } else if (mode === 'default') {
        localStorage.removeItem(GIS_FLAG_KEY);
      }
    } catch (_) {}
  }

  // Android browsers (not embedded WebViews, which carry "; wv)" in the UA):
  // the redirect flow is verified working on a real Android device.
  function isAndroidBrowser() {
    var ua = navigator.userAgent;
    return /Android/i.test(ua) && !/; wv\)/.test(ua);
  }

  // '1' forces the redirect flow on, '0' forces it off (the escape hatch);
  // unset means the platform default: ON for Android browsers, OFF everywhere
  // else (iOS Safari is not yet verified on a real device).
  function useRedirectSignIn() {
    try {
      var stored = localStorage.getItem(REDIRECT_FLAG_KEY);
      if (stored === '1') return true;
      if (stored === '0') return false;
    } catch (_) {}
    return isAndroidBrowser();
  }

  function useGisSignIn() {
    try {
      return localStorage.getItem(GIS_FLAG_KEY) !== '0';
    } catch (_) {
      return true;
    }
  }

  var GIS_SCRIPT_URL = 'https://accounts.google.com/gsi/client';
  var GIS_PROMPT_TIMEOUT_MS = 12000;
  var GIS_SCRIPT_TIMEOUT_MS = 5000;

  function loadGisScript() {
    if (window.google && window.google.accounts && window.google.accounts.id) {
      return Promise.resolve();
    }
    return new Promise(function (resolve, reject) {
      var el = document.createElement('script');
      var done = false;
      var timer = null;
      function end(err) {
        if (done) return;
        done = true;
        if (timer) clearTimeout(timer);
        if (err) {
          // Drop the failed element so a retry does not append duplicates.
          if (el.parentNode) el.parentNode.removeChild(el);
          reject(err);
        } else {
          resolve();
        }
      }
      el.src = GIS_SCRIPT_URL;
      el.async = true;
      el.onload = function () { end(null); };
      el.onerror = function () { end(new Error('gsi script failed to load')); };
      timer = setTimeout(function () { end(new Error('gsi script load timed out')); },
        window.__vbGisScriptTimeoutMs || GIS_SCRIPT_TIMEOUT_MS);
      document.head.appendChild(el);
    });
  }

  // initialize() runs once per page; its callback delegates to the current
  // attempt's handler so later taps do not re-initialize.
  var gisInitialized = false;
  var gisCredentialHandler = null;

  // Google Identity Services sign-in for the installed Android app (issue #88):
  // the redirect round trip lands in a Custom Tab with its own sessionStorage
  // and ends in "missing initial state". Resolves true once Firebase accepted
  // the Google ID token, or when the user dismissed the prompt (a cancel, no
  // redirect); false (after a console.warn) when the caller should fall back
  // to signInWithRedirect. onAuthStateChanged does all post-sign-in work.
  async function signInViaGis() {
    var clientId = (config() || {}).gisClientId;
    if (!clientId) {
      console.warn('VB: GIS sign-in unavailable (no client id), falling back to redirect');
      return false;
    }
    try {
      await loadGisScript();
    } catch (err) {
      console.warn('VB: GIS sign-in unavailable (' + (err && err.message) + '), falling back to redirect');
      return false;
    }
    return new Promise(function (resolve) {
      var settled = false;
      var timer = null;
      function finish(ok, reason) {
        if (settled) return;
        settled = true;
        if (timer) clearTimeout(timer);
        gisCredentialHandler = null;
        if (!ok) {
          console.warn('VB: GIS sign-in fell back to redirect: ' + reason);
          try { window.google.accounts.id.cancel(); } catch (_) {}
        }
        resolve(ok);
      }
      gisCredentialHandler = function (response) {
        if (settled) return;
        if (timer) { clearTimeout(timer); timer = null; }
        try {
          var idToken = response && response.credential;
          if (!idToken) { finish(false, 'no credential in response'); return; }
          var cred = firebase.auth.GoogleAuthProvider.credential(idToken);
          Promise.resolve(firebase.auth().signInWithCredential(cred)).then(
            function () { finish(true); },
            function (err) { finish(false, 'signInWithCredential failed: ' + ((err && err.code) || err)); }
          );
        } catch (err) {
          finish(false, 'credential handling failed: ' + ((err && err.message) || err));
        }
      };
      try {
        if (!gisInitialized) {
          window.google.accounts.id.initialize({
            client_id: clientId,
            callback: function (response) {
              if (gisCredentialHandler) gisCredentialHandler(response);
            },
            use_fedcm_for_prompt: true,
            auto_select: false,
            cancel_on_tap_outside: true,
          });
          gisInitialized = true;
        }
        timer = setTimeout(function () { finish(false, 'prompt timed out'); },
          window.__vbGisTimeoutMs || GIS_PROMPT_TIMEOUT_MS);
        window.google.accounts.id.prompt(function (notification) {
          if (!notification || settled) return;
          if (notification.isNotDisplayed && notification.isNotDisplayed()) {
            finish(false, 'prompt not displayed: ' + (notification.getNotDisplayedReason && notification.getNotDisplayedReason()));
          } else if (notification.isSkippedMoment && notification.isSkippedMoment()) {
            finish(false, 'prompt skipped: ' + (notification.getSkippedReason && notification.getSkippedReason()));
          } else if (notification.isDismissedMoment && notification.isDismissedMoment()) {
            // credential_returned: the callback handles it. Anything else is
            // the user closing the prompt: a cancel, not a failure.
            var why = notification.getDismissedReason && notification.getDismissedReason();
            if (why !== 'credential_returned') finish(true);
          }
        });
      } catch (err) {
        finish(false, 'prompt threw: ' + ((err && err.message) || err));
      }
    });
  }

  // Fire-and-forget diagnostic ping for issue #28 (is sign-in friction
  // losing people): tags which signIn() branch was taken so conversion can
  // be compared across standalone/mobile/desktop. Must never block or fail
  // the actual sign-in flow.
  function _trackSignInTapped(branch) {
    try {
      fetch('/api/analytics/sign_in_tapped', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ branch: branch }),
      }).catch(function () {});
    } catch (_) {}
  }

  // Which signIn() branch this page takes; shared by the tap and failure beacons.
  function _signInBranch() {
    if (isStandalone() && isAndroidBrowser()) return 'twa';
    if (isStandalone()) return 'standalone';
    return isMobile() ? 'mobile' : 'desktop';
  }

  // Maps a Firebase error to one of the short codes the server accepts (issue #140).
  // null = not a real failure (a duplicate popup request superseded by a newer one).
  function _signInFailureCode(err) {
    var code = (err && err.code) || '';
    if (code === 'auth/cancelled-popup-request') return null;
    if (code === 'auth/popup-closed-by-user') return 'popup_closed';
    if (code === 'auth/popup-blocked') return 'popup_blocked';
    if (code === 'auth/network-request-failed') return 'network';
    if (code === 'auth/unauthorized-domain') return 'unauthorized_domain';
    return 'other';
  }

  // Fire-and-forget count of a failed sign-in attempt: branch and a short code only,
  // never the error message. Must not block or break the flow it reports on.
  function _trackSignInFailed(branch, code) {
    if (!code) return;
    try {
      fetch('/api/analytics/sign_in_failed', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ branch: branch, code: code }),
        keepalive: true,
      }).catch(function () {});
    } catch (_) {}
  }

  // Visible, localized message with a retry (issue #141); safe if the module did not load.
  function _showSignInError(code) {
    if (!code) return;
    try {
      if (window.VerbBoardSignInError) window.VerbBoardSignInError.show(code, signIn);
    } catch (_) {}
  }

  // Once per page load: tell the server this session runs in the installed Play
  // (TWA) app, so the admin report can count Play testers. Android browser UA
  // plus standalone display mode is the same TWA test signIn() uses.
  function _trackAppLaunch() {
    try {
      if (!(isStandalone() && isAndroidBrowser())) return;
      fetch('/api/analytics/app_launch', { method: 'POST', keepalive: true }).catch(function () {});
    } catch (_) {}
  }
  _trackAppLaunch();

  async function signIn() {
    // SDK blocked or failed to load (ad blocker, flaky network): there is nothing to sign in with. Return before
    // signInInProgress is set so a later retry is not locked out, and so callers never see a ReferenceError rejection.
    if (typeof firebase === 'undefined') {
      console.warn('VB: sign-in unavailable, Firebase SDK not loaded');
      _trackSignInFailed(_signInBranch(), 'sdk_unavailable');
      _showSignInError('sdk_unavailable');
      return;
    }
    if (signInInProgress) return;
    signInInProgress = true;
    var branch = _signInBranch();
    try {
      var isTwa = isStandalone() && isAndroidBrowser();
      _trackSignInTapped(branch);
      const provider = new firebase.auth.GoogleAuthProvider();
      // Always show the account chooser, even when the browser has a cached
      // Google session -- prevents silent single-account auto-sign-in.
      provider.setCustomParameters({ prompt: 'select_account' });
      if (isTwa) {
        // TWA (Trusted Web Activity, e.g. the Play Store install): reports
        // display-mode: standalone like a desktop-installed PWA, but it's a
        // Chrome Custom Tab, not the PWA/browser boundary the window.open
        // branch below assumes. window.open('/auth/signin') pops a second
        // Custom-Tab-spawned tab whose opener/storage relationship with
        // accounts.google.com is not preserved the way a normal desktop
        // popup is -- reproduces Google's "missing initial state" OAuth
        // error on real devices. isAndroidBrowser() (Android UA, not a
        // WebView) is what distinguishes this from a genuine desktop-
        // installed PWA or an iOS "Add to Home Screen" standalone, which
        // keep the window.open path below -- unverified whether they hit
        // the same failure, since it's not been reproduced there. Use the
        // same in-place redirect flow already verified for the
        // mobile-browser branch instead, unconditionally (there is no
        // working "legacy" fallback to opt back into here, unlike the
        // mobile-browser branch's useRedirectSignIn() escape hatch).
        // Default on (vb_signin_gis='0' opts out): try Google Identity Services first and fall
        // back to this redirect if the prompt cannot be shown (issue #88).
        if (useGisSignIn() && (await signInViaGis())) return;
        await firebase.auth().signInWithRedirect(provider);
      } else if (isStandalone()) {
        // Standalone PWA: opening a browser tab crosses the PWA/browser
        // boundary and focuses the new tab. Firebase syncs auth state back
        // to the PWA shell via IndexedDB once sign-in completes.
        window.open('/auth/signin' + uiLanguageQuery('?'), '_blank');
      } else if (isMobile() && useRedirectSignIn()) {
        // Opt-in: full-page redirect to Google and back to the current URL.
        // The result is consumed by getRedirectResult() in
        // initializeFirebase(); onAuthStateChanged does the post-sign-in work.
        await firebase.auth().signInWithRedirect(provider);
      } else if (isMobile()) {
        // Mobile browser: window.open(_blank) opens in the background on
        // Chrome Android (no focus switch). Navigate the current page to the
        // sign-in page instead; it redirects back via return_to after success.
        var returnTo = encodeURIComponent(location.pathname + location.search);
        window.location.href = '/auth/signin?return_to=' + returnTo + uiLanguageQuery('&');
      } else {
        // hl: Google's own account chooser follows it, not the page language
        // (auth().languageCode does not reach Google). Desktop popup only: the
        // redirect branches above are the Android flows, which must send exactly
        // what they sent before (see the 'missing initial state' report, #88).
        var uiCode = window.VB_UI_LANG || document.documentElement.lang;
        provider.setCustomParameters(uiCode ? { prompt: 'select_account', hl: uiCode } : { prompt: 'select_account' });
        await firebase.auth().signInWithPopup(provider);
      }
    } catch (err) {
      var failureCode = _signInFailureCode(err);
      _trackSignInFailed(branch, failureCode);
      _showSignInError(failureCode);
      throw err;
    } finally {
      signInInProgress = false;
    }
  }

  async function signOut() {
    // Clear the uid claim from the __session cookie before Firebase signs the
    // user out client-side, so a stale cookie doesn't keep the server treating
    // this browser as the previous user (e.g. for entitlement checks on a
    // plain page-load GET) after sign-out completes. Awaited -- unlike other
    // non-critical fire-and-forget calls in this file -- because the user may
    // navigate away immediately after clicking sign-out.
    try {
      await fetch('/api/analytics/session/clear', { method: 'POST' });
    } catch (_) {}
    if (typeof firebase === 'undefined') return;
    await firebase.auth().signOut();
  }

  // Remove all user-specific progress keys from localStorage across all
  // languages.  Called by auth.js on sign-out so cleanup happens even if the
  // user navigates to a different page before signing out.
  function clearProgressLocalStorage() {
    var toRemove = [];
    for (var i = 0; i < localStorage.length; i++) {
      var k = localStorage.key(i);
      if (k && (
        k.startsWith('known:') ||
        k.startsWith('seen:') ||
        k.startsWith('practice_badges:') ||
        k.startsWith('practice_session:') ||
        k.startsWith('practice_wrapup:') ||
        k.startsWith('audio_plays:')
      )) {
        toRemove.push(k);
      }
    }
    toRemove.forEach(function (k) { localStorage.removeItem(k); });
  }

  function mountAuthButton() {
    // Prefer the dedicated auth slot (verbs page) so the button lands in the
    // right layout position.  Fall back to the generic header targets on pages
    // that don't have an explicit slot.
    const target =
      document.getElementById("auth-slot") ||
      document.querySelector(".page-header") ||
      document.querySelector(".topbar-actions");

    if (!target) return;

    let existing = document.getElementById("auth-btn");

    if (existing) {
      existing.remove();
    }

    // Read localized labels from window.UI (set by each page's server render).
    // Fall back to English strings so the button is always usable even on pages
    // that don't (yet) expose window.UI.
    var _ui = window.UI || {};
    var loginLabel = _ui['auth.login'] || 'Sign in';
    var logoutLabel = _ui['auth.logout'] || 'Sign out';

    const button = document.createElement("button");

    button.id = "auth-btn";
    button.className = "btn-secondary auth-btn";
    button.type = "button";

    const snailIcon = document.createElement("img");
    snailIcon.src = "/static/snail-logo.svg";
    snailIcon.alt = "";
    snailIcon.setAttribute("aria-hidden", "true");
    snailIcon.className = "auth-brand-icon";
    snailIcon.width = 14;
    snailIcon.height = 14;
    button.appendChild(snailIcon);

    if (currentUser) {
      const photoURL = currentUser.photoURL;

      if (photoURL) {
        const img = document.createElement("img");
        img.src = photoURL;
        img.alt = "";
        img.className = "auth-avatar";
        // referrerpolicy required for Google profile image URLs to load
        // correctly when the page origin differs from accounts.google.com.
        img.referrerPolicy = "no-referrer";
        img.onerror = function () { this.remove(); };
        button.appendChild(img);
      }

      button.appendChild(document.createTextNode(logoutLabel));

      button.addEventListener("click", async function () {
        await signOut();
      });
    } else {
      button.appendChild(document.createTextNode(loginLabel));

      button.addEventListener("click", async function () {
        try {
          await signIn();
        } catch (err) {
          if (err.code === 'auth/cancelled-popup-request') return;
          // signIn() has already shown the localized message and offered a retry (issue #141).
          console.error('VB sign-in error:', err);
        }
      });
    }

    target.appendChild(button);
  }

  async function uploadKnownBatchChunk(language, verbIds, token) {
    try {
      const response = await fetch('/api/progress/known/batch', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: 'Bearer ' + token,
        },
        body: JSON.stringify({ language: language, verb_ids: verbIds }),
      });
      return response.ok;
    } catch (_) {
      return false;
    }
  }

  async function uploadKnownBatch(language, verbIds, token) {
    const CHUNK_SIZE = 500;
    for (let start = 0; start < verbIds.length; start += CHUNK_SIZE) {
      const chunk = verbIds.slice(start, start + CHUNK_SIZE);
      let ok = await uploadKnownBatchChunk(language, chunk, token);
      if (!ok) {
        ok = await uploadKnownBatchChunk(language, chunk, token);
      }
      if (!ok) {
        console.warn('VB: failed to upload known-verb batch after retry', chunk.length, 'verbs');
      }
    }
  }

  async function hydrateProgress() {
    if (!currentUser) return;

    const token = await getIdToken();

    if (!token) return;

    // Rate-nudge state follows the account; runs before the language early
    // return below so pages without a language (home) still sync, on the pages
    // that load rate_nudge.js (home, verbs, learn); elsewhere the guard makes
    // it a no-op. Never throws and gives up after a few seconds.
    try {
      if (window.VerbBoardRateNudge) await window.VerbBoardRateNudge.syncWithServer(token);
    } catch (_) {}

    const languageSelect = document.querySelector(
      'select[name="language"]'
    );

    const pageRoot = document.getElementById("learn-page");

    let language = "";

    if (languageSelect) {
      language = languageSelect.value;
    }

    if (!language && pageRoot) {
      language = pageRoot.dataset.language || "";
    }

    if (!language && window.VB_LANGUAGE) {
      language = window.VB_LANGUAGE;
    }

    if (!language) return;

    const response = await fetch(
      `/api/progress?language=${encodeURIComponent(language)}`,
      {
        headers: {
          Authorization: `Bearer ${token}`,
        },
      }
    );

    if (!response.ok) return;

    const payload = await response.json();
    const verbs = payload.verbs || {};

    const seenKey = `seen:${language}`;
    const knownKey = `known:${language}`;

    let seen;
    let known;

    try {
      seen = new Set(
        JSON.parse(localStorage.getItem(seenKey) || "[]")
      );
    } catch (_) {
      seen = new Set();
    }

    try {
      known = new Set(
        JSON.parse(localStorage.getItem(knownKey) || "[]")
      );
    } catch (_) {
      known = new Set();
    }

    // Track which verbs the server considers known so we can upload the diff.
    const serverKnownIds = new Set();

    for (const [verbId, state] of Object.entries(verbs)) {
      if (state.seen) {
        seen.add(verbId);
      }

      if (state.known) {
        known.add(verbId);
        serverKnownIds.add(verbId);
      }
      // No delete: local knowledge is preserved. Pre-login learned verbs
      // are not on the server yet -- union wins here.
    }

    if (window.VerbBoardSRS) {
      // Unlike seen/known above, SRS state mutates in both directions, so
      // it needs a last-write-wins merge, not a union -- see srs.js.
      window.VerbBoardSRS.mergeFromServer(language, verbs);
    }

    localStorage.setItem(
      seenKey,
      JSON.stringify(Array.from(seen))
    );

    localStorage.setItem(
      knownKey,
      JSON.stringify(Array.from(known))
    );

    // Upload any locally-known verbs the server doesn't have yet, as one
    // batched request (with one retry on failure) instead of one fetch per
    // verb -- a returning power user can have hundreds of locally-known
    // verbs on first login, and per-verb fetches with no concurrency cap and
    // a silent catch used to drop failures with no retry and no signal.
    const toUpload = Array.from(known).filter(function (id) {
      return !serverKnownIds.has(id);
    });
    if (toUpload.length > 0) {
      uploadKnownBatch(language, toUpload, token);
    }

    window.dispatchEvent(
      new CustomEvent('vb:progress-hydrated', { detail: { language } })
    );
  }

  async function applyPreferences() {
    if (!currentUser) return;
    const token = await getIdToken();
    if (!token) return;

    const currentUiLang = document.documentElement.lang || '';
    const langSelect = document.querySelector('select[name="language"]');
    const currentLearningLang = langSelect ? langSelect.value : (window.VB_LANGUAGE || '');
    const onHome = window.location.pathname === '/';
    const urlParams = new URLSearchParams(window.location.search);
    const explicitUiLang = urlParams.has('ui_language');
    const explicitLearningLang = urlParams.has('language');

    try {
      const resp = await fetch('/api/preferences', {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!resp.ok) return;

      const prefs = await resp.json();
      const toSave = {};

      // UI language: if the user just explicitly switched (ui_language in URL),
      // their choice is authoritative — save it to the server.
      // Otherwise only save when the server has no preference yet.
      if (currentUiLang && (explicitUiLang || !prefs.ui_language) && prefs.ui_language !== currentUiLang) {
        toSave.ui_language = currentUiLang;
      }

      // Learning language: same pattern — explicit switch is authoritative.
      if (currentLearningLang && (explicitLearningLang || !prefs.learning_language) && prefs.learning_language !== currentLearningLang) {
        toSave.learning_language = currentLearningLang;
      }

      if (Object.keys(toSave).length) {
        await fetch('/api/preferences', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
          body: JSON.stringify(toSave),
        });
      }

      // Apply — redirect to server preferences only when the user did not just
      // explicitly switch (otherwise we'd immediately undo their choice).
      const url = new URL(window.location.href);
      let needsRedirect = false;

      if (!explicitUiLang && prefs.ui_language && currentUiLang && prefs.ui_language !== currentUiLang) {
        url.searchParams.set('ui_language', prefs.ui_language);
        needsRedirect = true;
      }

      if (onHome && !explicitLearningLang && prefs.learning_language && currentLearningLang && prefs.learning_language !== currentLearningLang) {
        url.searchParams.set('language', prefs.learning_language);
        needsRedirect = true;
      }

      if (needsRedirect) {
        window.location.replace(url.toString());
        return;
      }

      // Apply practice session size from server profile.
      const serverSize = prefs.practice_session_size;
      if (serverSize) {
        const lang = currentLearningLang;
        if (lang) localStorage.setItem(`practice_size:${lang}`, String(serverSize));
        const loop = window.VerbBoardPracticeLoopInstance;
        if (loop && loop.setSize) loop.setSize(serverSize);
      }
    } catch (_) {}
  }

  function initializeFirebase() {
    // No config, or the Firebase SDK was blocked/failed to load (ad blocker, flaky network): behave as signed out.
    // Without resolving here, pages that wait on auth (e.g. painting the known star) would never finish.
    if (!hasFirebaseConfig() || typeof firebase === 'undefined') {
      authReadyResolve();
      return;
    }

    firebase.initializeApp(config());

    // Complete a pending signInWithRedirect (no-op when none is pending).
    // Deliberately does nothing with the result: Firebase resolves the
    // redirect before its first onAuthStateChanged callback, so that handler
    // already performs the session POST / hydration / events exactly once.
    // Errors (e.g. auth/account-exists-with-different-credential) are logged
    // only.
    try {
      var redirectResult = firebase.auth().getRedirectResult();
      if (redirectResult && redirectResult.catch) {
        redirectResult.catch(function (err) {
          console.warn('VB: getRedirectResult failed', (err && err.code) || err);
          _trackSignInFailed(_signInBranch(), 'redirect_failed');
          _showSignInError('redirect_failed');
        });
      }
    } catch (err) {
      console.warn('VB: getRedirectResult failed', (err && err.code) || err);
      _trackSignInFailed(_signInBranch(), 'redirect_failed');
      _showSignInError('redirect_failed');
    }

    setInterval(refreshSessionCookie, SESSION_COOKIE_REFRESH_INTERVAL_MS);

    firebase.auth().onAuthStateChanged(async function (user) {
      currentUser = user;

      mountAuthButton();

      if (currentUser) {
        // A retry (or another route) succeeded: clear any failure message still on screen.
        try { if (window.VerbBoardSignInError) window.VerbBoardSignInError.dismiss(); } catch (_) {}
        // Record that this tab has an authenticated session.
        sessionStorage.setItem(SESSION_UID_KEY, currentUser.uid);

        // Attach UID to the analytics session once per browser-session per login.
        if (!sessionStorage.getItem('vb:session_uid_sent')) {
          sessionStorage.setItem('vb:session_uid_sent', '1');
          refreshSessionCookie();
          // Enrich session with the language the user is actually seeing.
          const language = new URLSearchParams(location.search).get('language') || '';
          const uiLang = new URLSearchParams(location.search).get('ui_language') || document.documentElement.lang || '';
          if (language || uiLang) {
            fetch('/api/analytics/enrich', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ language, ui_lang: uiLang }),
            }).catch(function () {});
          }
        }

        await hydrateProgress();
        await applyPreferences();
      } else {
        // Detect sign-out by checking whether we had a uid recorded.
        // This works across page navigations (sessionStorage persists within
        // the tab), unlike a JS variable which resets on each page load.
        var wasAuthenticated = !!sessionStorage.getItem(SESSION_UID_KEY);
        sessionStorage.removeItem(SESSION_UID_KEY);
        sessionStorage.removeItem('vb:session_uid_sent');

        if (wasAuthenticated) {
          // Clear all user-specific progress from localStorage across all
          // languages before notifying pages, so they re-render cleanly
          // even if the user navigated away from the page that had listeners.
          clearProgressLocalStorage();
          window.dispatchEvent(new CustomEvent('vb:auth-signed-out'));
        }
        // If wasAuthenticated is false the user was never logged in during
        // this tab session -- do not clear anonymous localStorage progress.
      }

      authReadyResolve();
    });
  }

  async function deleteAccount() {
    if (!currentUser) return;
    const token = await getIdToken();
    const resp = await fetch('/api/account', {
      method: 'DELETE',
      headers: { 'Authorization': 'Bearer ' + token },
    });
    if (!resp.ok) {
      throw new Error('Account deletion failed: ' + resp.status);
    }
    clearProgressLocalStorage();
    await firebase.auth().signOut();
  }

  // Called directly from the bottom-nav Profile tab so the user's tap is the
  // trusted gesture -- programmatic .click() on the auth button loses isTrusted,
  // which causes window.open() to be blocked by popup blockers in standalone mode.
  async function tapProfile() {
    try {
      if (currentUser) {
        await signOut();
      } else {
        await signIn();
      }
    } catch (err) {
      if (err.code === 'auth/cancelled-popup-request') return;
      console.error('VB tapProfile error:', err);
    }
  }

  window.VerbBoardAuth = {
    ready: function () {
      return authReadyPromise;
    },

    signIn: signIn,
    signOut: signOut,
    tapProfile: tapProfile,
    deleteAccount: deleteAccount,

    getIdToken: getIdToken,

    currentUser: function () {
      return currentUser;
    },
  };

  syncRedirectFlagFromUrl();
  initializeFirebase();
})();
