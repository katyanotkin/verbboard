# Gamification: design brainstorm (handoff, 2026-12-22)

Status: BRAINSTORM, nothing decided, nothing built. Owner: "gamification is a massive enterprise, start with design and brainstorm". The next session continues from here; it should run a brainstorm panel (skill `brainstorm-panel`) with product-manager, ui-ux-engineer, linguist (copy/claims) and senior-architect, then ask the owner for the decisions in section 8.

## 1. Why this, and why not yet

- Evidence (CLAUDE.md, 60 days to early Dec): 1,773 verb views, 14 practice starts, 2 badges. The sign-in gate converts 61%, so the leak is upstream: few visitors reach practice at all.
- Search indexing is the bigger lever (3 pages indexed, 453 "Discovered - not indexed"); read the Search Console count at end of month (~2026-12-31) before committing big UI work.
- #154 "Test yourself" read (taps / `verb_viewed`; under 2% = reference-first, 5%+ = build practice) is NOT recorded on the issue. Get the number from admin Reports first. It decides how much gamification is worth building.
- Gamification amplifies engagement, it does not create traffic.

## 2. Hard constraints (owner decisions already made)

- No day streak, nothing that punishes a missed day (removed 2026-07-29, "not my game").
- Vanilla JS + CSS, Firestore only, free vendors only, stateless/frictionless UX.
- Anonymous-first: everything must work from localStorage; signed-in sync is a bonus.
- Free tier must see progress; "all new features go to Plus" does not apply to the core loop.
- Privacy-light: no public identity, no leaderboard without consent.
- UI languages en/ru/he/es are fully maintained (no partial UI); every string in 4 locales; he is RTL.

## 3. What already exists (do not duplicate)

| Mechanic | Where | Notes |
|---|---|---|
| seen / known (star) | `seen:{lang}`, `known:{lang}` localStorage, synced union-merge | star = "teach me this" |
| SRS ladder | `srs:{lang}`, Leitner boxes 1/3/7/16/35 days, "Recalled it" only control | last-write-wins sync |
| Practice badges | `practice_badges:{lang}` (session sizes 3/6/9), `user_practice` | compact grouped display past a threshold |
| Fill mode | `fill_recent:{lang}`, `fill_correct/answers` counters (signed-in) | |
| Verb of the Day | home chip | no streak |
| Share | `share.js`, static language cards | `share_tapped`, `share_landed` flags |
| Login nudge | `login_nudge.js` score, wrap-up CTA, `/verbs` card | lifetime cap 5 |
| Rate nudge | Android only | |

## 4. Candidate spine (PM proposal, to be challenged)

One per-verb state per language computed from stored data, moving only up: Met (seen) > Known (starred) > Practiced (finished in a session or 1+ correct fill answer) > Solid (SRS box 3+) > Mastered (box 5). Visible currency: "verbs solid in <language>". No XP, points, levels, hearts, coins.

Open challenges to the spine:
- "Solid"/"Mastered" claim knowledge; the evidence is self-reported recall plus fill answers. PM suggests modest wording ("reviewed N times").
- Unstar resets the SRS box (owner rule), so counts can drop; needs a gentle treatment.
- New local sets (`practiced:{lang}`, `milestones:{lang}`) mean a sync decision (union-merge boolean on the existing per-verb progress doc vs local only).
- Plus-only language (tr) and the `badges` list interplay: unchecked.

## 5. Surfaces (draft)

`/verbs`: slim per-language segmented bar plus a state dot per row. `/learn`: one line "Met > Known > Solid" with the next step in plain words. Home: "You know N verbs" once N > 0. Wrap-up modal: "+k verbs moved up", share and sign-in CTAs live here. Milestone cards (10/25/50/100 solid, then every 100) with Share via `share.js`.

## 6. Out of scope (with reason)

Streaks (owner), leaderboard #129 (4 practice users in 60 days; needs identity, consent, a second data store; revisit at 500+ weekly signed-in users), XP/levels/hearts/coins, paid boosts, push notifications, Plus-only gamification.

## 7. Phased rollout (each slice shippable alone, metric and threshold)

1. Make progress visible (anonymous, no backend): bar, state line, home count, wrap-up delta. ~1-2 days UI + 4-locale pass. Reference-first win either way.
2. Milestones and the share moment. Add `milestone_shown` set-once flag. Keep if 5%+ of cards lead to a share tap; stop adding share surfaces if under 10 `share_landed` in 30 days. Watch anonymous sign-in rate at the first-milestone save prompt vs the 61% gate.
3. Anonymous practice with sign-in at the end (section 9), only if #154 reads 5%+.
Later, only after slice 3 data: weak forms (#23), say-it-aloud (#130, Plus).

## 8. Decisions needed from the owner

1. Commit to Slice 1 only now, holding 2-3 until the #154 read and the end-of-month search check?
2. Label strength: "solid / reviewed N times" (modest, PM recommendation) vs "mastered".
3. Anonymous practice (section 9): go or hold?
4. Is a one-line state on `/learn` acceptable clutter-wise, or should progress live only on `/verbs` and home?

## 9. Anonymous practice with sign-in at the end

Verdict from a code read on 2026-12-22: a good idea if #154 shows interest, and SMALL to implement, much smaller than the PM draft suggested.

Why it is easy:
- The gate is only client-side: `requestStartPractice()` in `app/static/practice_loop.js` (~line 586) shows `showSignInGate()` when `_isAnonymousForGate()` is true, else `startPractice()`. Removing it is that one branch (ideally behind a setting, e.g. `PRACTICE_REQUIRES_SIGN_IN`, default flipped, same pattern as `FILL_REQUIRES_SIGN_IN`).
- Practice is already localStorage-first: session in `practice_session:{lang}`, badges in `practice_badges:{lang}`, the wrap-up in `practice_wrapup:{lang}`; `_finishPractice()` in `learn_practice.js` only POSTs `/api/progress/practice` when a token exists, so an anonymous finish already completes locally.
- The "sign in at the end" moment already exists: the badge-earned login-nudge CTA in the wrap-up modal (`login_nudge.js`, always fires on badge, lifetime cap 5). On sign-in, `hydrateProgress()` already uploads local known verbs, and the `vb:progress-hydrated` handler already uploads local-only badges.
- The `practice_start_pending` resume machinery and `tests/e2e/test_practice_gate.py` become dead or opt-in (keep behind the setting).

Real work (about half a day plus review, tests, docs):
- Setting plus template/JS wiring; keep the gate code reachable via the setting.
- Tests: update `tests/e2e/test_practice_gate.py` to opt in; add an anonymous start-to-finish e2e (Firebase blocked, like the existing harness) asserting badge + wrap-up CTA.
- Analytics: `practice_started` for anonymous sessions starts appearing again; `practice_gate_shown` stops. Update the Reports labels/docs so the numbers are not misread.
- CLAUDE.md: the "Sign-in gate on Start (owner decision 2026-09-25)" paragraph is reversed, so it must be edited, not just appended.

Risks and tradeoffs:
- It reverses an owner decision made for account value (gate converts 61%, which is why it was kept). Without the gate, fewer sign-ins at the start; the badge CTA must earn them at the end. Measure anonymous finish rate and sign-in rate at the wrap-up; revert by flipping the setting.
- Anonymous progress is device-only until sign-in; the CTA copy must say so honestly.
- Server-side `/api/progress/practice` stays auth-only, so no abuse surface is added.

Suggested test: ship behind the setting for 30 days; keep if practice starts >= 3x the current ~14 per 60 days AND sign-in at the wrap-up is not below ~61%; otherwise restore the gate.

## 10. Next session starts here

1. Read admin Reports for the #154 number (`test_card_tapped` / `verb_viewed`) and Search Console after 2026-12-31.
2. Run the brainstorm panel on sections 4-5 and 8; produce one decision per open question.
3. File ONE issue per slice (skill `one-issue-per-topic`), starting with Slice 1 only if the owner approves.
