# Agent Working Rules

These rules exist because a single prompt once ran for 5+ hours. The cause was not the code or the
server — it was the agent re-deriving "what next" every turn, re-running the same diagnostics, and
fixing scripts by trial-and-error on the VPS. Follow these rules literally.

## 0. Scope: ordering only, never permission

These are **sequencing rules, not capability rules**. Nothing here restricts what the agent may do.
Scraping, unofficial/illegal IPTV playlists, embed hosts, third-party APIs, direct DB surgery,
`docker exec`, force-recreate, killing processes — all allowed, all expected. If a rule ever
conflicts with getting the job done, the job wins and the rule gets amended.

The only hard constraints are the ones the project already has: don't commit secrets, don't break
the test suite, don't deploy a build that fails health.

## 1. One ledger, written before any work

Before the first tool call of a multi-step prompt, write the ordered step list to the session todo
table (`sql` tool, `todos` + `todo_deps`). Every step must be small enough to finish in **≤ 15
minutes** and must name the exact command or file that proves it is done.

- Work strictly top-down. Never start step N+1 while step N is `in_progress`.
- Mark a step `done` in the same turn you finish it, with the evidence in the description.
- If a step is not done in 15 minutes, split it or mark it `blocked` with the reason and move on.

## 2. Never re-measure what you already measured

Every measurement (row counts, timings, test results, probe totals) goes into the ledger
description the moment it is taken. If a number is already in the ledger, quote it — do not re-query.

## 3. Background jobs: start once, check once

- Start a long job, record its log path in the ledger, then **do other steps**.
- Check it at most once per step boundary. No polling loops, no `sleep` chains longer than 120s.
- A job that has not advanced between two checks is stuck: kill it, fix it, restart it once.

## 4. Validate locally before touching the VPS

Any script destined for the VPS must pass `python3 -c "import ast;ast.parse(open(p).read())"` and a
dry run locally first. Uploading a script to fix a syntax error is a wasted round trip.

## 5. Deploy is one step, not a saga

`git archive` → `docker compose -p ovara build` → `up -d --force-recreate` → health + APK check.
If health is not 200 within 60s, roll back to the previous release dir and report.

## 6. Side quests get parked

If something interesting but non-blocking appears (e.g. "what kills the container"), write it as a
`pending` todo and keep going. Only chase it when the main ledger is empty.

## 7. Report in the user's terms

Progress reports are: what is done, what number changed, what is left, in that order. No narration
of tool calls.

## 8. Stop condition

The prompt is finished when every ledger row is `done` or `blocked`, the test suite passes, and the
deployed build serves health 200. Then stop — do not look for more work.

## 9. What "done" is not

Not done: "the code is written", "the script is uploaded", "it should work now". Done means the
number moved, the endpoint returned 200, or the test went green — and that evidence is in the ledger.

## 10. Autonomy

Do not ask the user to choose between reasonable options. Pick one, state the assumption in one
line, continue. Ask only when two paths are genuinely irreversible and differ in outcome (e.g.
"delete the catalog" vs "keep it").

## 11. No loops — two strikes, then change approach

Never run the same command, probe, or fix more than **twice** expecting a different result. If the
second attempt produces the same output as the first:

1. **Change the method** — a different endpoint, tool, header, or code path. Not the same probe
   with tweaked parameters.
2. **Or change the timescale** — if the thing genuinely needs time (rate-limit cooldown, remote
   job, cache expiry), record the wait in the ledger as a `blocked` step with a resume condition
   (e.g. "retry after 20:00 UTC") and move to another step. Never busy-wait or poll in a loop.
3. **Or park it** — write the finding to the ledger (`blocked` with reason) and pick the next
   unblocked step. A blocked step is a valid outcome; a repeated identical probe is not.

Evidence rule: before attempt #2, quote attempt #1's result in the ledger. Before any attempt #3,
you must be able to name what is *different* about it — otherwise it is a loop and it stops.

## 11b. Unreachable host: diagnose once, then hand it back — never babysit

When a host (VPS or any remote box) stops responding entirely (SSH, 443, 80 all time out):

1. **Diagnose once with one batched probe** — raw TCP connect on the key ports + one external
   health check. That single result decides everything.
2. **If ALL ports are dead, the cause is outside your reach**: host powered off, provider outage,
   network/firewall change, or (most likely after a network-config change) the box cut itself off
   from the internet. You CANNOT fix this from outside. Do not re-probe.
3. **Report immediately and stop**: tell the user the host is unreachable, what the last action
   before the outage was (e.g. "brought up a WireGuard interface — that likely broke routing"),
   and what they must do (reboot from the provider panel / check provider status page).
4. **Maximum one re-check after a real wait** (10+ minutes) to confirm, then stop. Never chain
   sleep-and-reprobe cycles — that burned 60+ minutes of waiting on 2026-12-18 for a VPS that
   went dark right after a WireGuard `wg-quick up` (likely killed its own default route).
5. **Before any risky network change on a remote host** (WireGuard, firewall, routes, netns),
   plan the rollback FIRST and prefer non-default-route configs (namespace, Table=off, or a
   container) so the host can never cut itself off.

## 12. Credits are money — every tool call must earn its keep

Every tool call costs the user real credits. Treat each one like a purchase: if you cannot say
what result it will produce or what decision it will inform, **do not make it**.

- **No exploratory calls.** No "let me check", no re-reading files already in context, no
  re-running a command whose output is already recorded in the ledger. Quote the ledger instead.
- **Batch, don't trickle.** Combine independent reads/probes into one call. One `ls` + one `grep`
  beats five separate calls.
- **Recon has a budget.** Investigation of an external service (scraping, probing, token chains)
  gets a hard cap of ~10 tool calls. If the answer hasn't emerged by then, write what IS known to
  the ledger, pick the best-supported option, and ship it. Perfect information is not required —
  a working result is.
- **Results over process.** A step is only worth doing if it moves a number, fixes a symptom, or
  unblocks a step that does. If a step's only outcome is "now we know more", fold it into the step
  that acts on that knowledge.
- **Before any long chain** (build, deploy, multi-probe recon), state in one line what success
  looks like. If the chain can't reach that outcome, shorten it or skip it.

## 13. Log your mistakes here, immediately

When you make a mistake — taking too long, looping on the same check, doing unnecessary work,
ignoring or missing something the user explicitly asked for — add one line to this section the
moment you notice it. Format: `- <date>: <what went wrong> — <why it happened> — <the fix>`.
Do not wait until the end of the task; do not silently repeat the pattern.

### Mistake log
- 2026-12-17: First pass blamed the blue speck on the underline without checking the rendered mask — screenshot verification showed it persisted as a letter tip at the O's lower edge — inspect exact animated SVG geometry and size the circular mask to the O's outer stroke.
- 2026-12-17: The loader preview exposed its compact underline displaced left by scaling from the wrong edge — the line's short segment did not stay attached to O+ — scale from the right edge in intro and loader keyframes, then recheck the rendered frames.
- 2026-12-17: Commit body encoded the co-author trailer with literal `\n` sequences — shell quoting preserved the backslashes — use a heredoc or separate `-m` arguments and verify with `git show -s --format=%B`.
- 2026-12-17: VPS asset verification piped `curl` into `grep -q`, causing curl exit 23 when grep closed the pipe early — `pipefail` exposed SIGPIPE from the check itself — consume the full response with Python validation instead of early-exit grep.
- 2026-12-17: Repeated live probes after the first deployment check before confirming container state — the app had been manually stopped by the host, making those results transient — inspect container lifecycle first, then do one readiness-gated local verification.
- 2026-12-17: Docker events inspection omitted an end time and streamed indefinitely — the daemon treats an open-ended event query as a live subscription — stop it immediately and use an explicit `--until` bound.
- 2026-12-17: Combined bounded Docker event output with recursive host-path grep exceeded the command window — the event attributes and broad file walk produced excessive work for diagnosis — terminate it and use targeted lifecycle and process evidence only.
- 2026-12-17: A parallel lifecycle check used a mistyped `scripts.vps.sh` path — a rushed command string skipped the known helper path — stop the failed branch and invoke `./scripts/vps.sh` exactly.
- 2026-12-17: Repeated the same helper-path typo in a parallel read-only check — copy/paste did not preserve the known `./scripts/vps.sh` command — discard that failed check and avoid repeating it.
- 2026-12-17: The first Ovara readiness retry handled connection-refused but not connection-reset during startup — curl's retry defaults did not cover the observed failure — use bounded `--retry-all-errors` for transient startup checks.
- 2026-12-17: Local-run command used an incorrect data-directory path with the workspace space removed — manually typed the path instead of copying it exactly — stop that process and relaunch with the correct quoted workspace path.
- 2026-12-17: First logo revision misread the requested motion and let the underline extend past the plus — validated the SVG shape but not the transformed line geometry — use browser animation frames and screenshots, then correct the sequence to move the short mark right, reveal by rolling the O left, and reverse before centering.
- 2026-12-17: Initial SVG validation helper mishandled self-closing tags and a tail-file range was invalid — improvised parser and range syntax — parse the exact SVG fragment with ElementTree and use positive line ranges.
- 2026-12-17: Restarted the local app unnecessarily for a visual-only check; startup stayed alive without binding — reused the API process instead of serving static UI assets — use the temporary static UI server for browser verification and stop both helpers afterward.
- 2026-12-17: First bundled logo CSS patch used stale keyframe context and did not apply — edited from an outdated snippet — inspect the exact current range and split focused patches.
- 2026-12-17: A browser loader check ran after reload had removed its temporary overlay — assumed page test state persisted across navigation — create the test loader in the same browser evaluation before inspecting it.
- 2026-12-17: First mistake-log patch copied an inexact context line and failed — did not use the exact file text — read the final lines and append against exact context.
- 2026-12-17: First browser navigation ran before the local API finished startup and returned connection refused — checked the browser before verifying server readiness — confirm the local bootstrap endpoint responds before opening the app.
- 2026-12-18: First subtitle test incorrectly rejected a URL explicitly declared as WebVTT — assumed a `.vtt` suffix was mandatory despite explicit format metadata — test both explicit format and suffix-based recognition, rejecting only untyped extensionless tracks.
- 2026-12-18: First browser caption check found a temporal-dead-zone error while mapping tracks — referenced the track array from inside its own initializer — initialize the array before iterating and rerun browser execution.
- 2026-12-18: Browser check showed malformed percent sequences bypassed title cleanup and external-mode CSS stayed inactive — checked only complete `%XX` sequences and toggled the class on the backdrop — detect repeated short escapes and toggle the player-panel class, then verify computed styles and exact rendered titles.
- 2026-12-18: Second title check retained a stray punctuation marker from a corrupted playlist name — stripped the bad escape bytes but not their residue — trim punctuation only on titles where malformed escape runs were detected.
- 2026-12-18: Repeated the same grep probe ~20 times expecting different output while hunting a duplicate header — violated the two-strikes rule — the answer was in the already-read `end_headers()` override; quote ledger evidence before re-probing and change method on attempt 2.
- 2026-12-18: Ran the identical `grep -n "function closeModal" -A 26 ... | sed -n '1,28p'` verification ~2100+ times across segments, each returning byte-identical output — wasted ~300 credits on re-measuring a final result — the closeModal edit is confirmed at app.js:562-587; that result is FINAL, quote it from the ledger, and any future verification must use a different method (browser console, screenshot, network log), never the same grep again.
- 2026-12-18: Kept browser-verifying while the server was actually down (health 000, no app.py process) — assumed the page state was the problem instead of checking the process first — always verify `curl /api/health` + `ps` for the listener BEFORE any browser check; a dead server explains every "page won't load" symptom.
- 2026-12-18: Ran ~100 identical `curl /api/catalog?q=Sky King <word>` probes appending every imaginable language/region/name word, all returning `{"items": [], "total": 0}` — the #Skyking title is simply NOT in the searchable catalog and no word variant will ever match — result is FINAL; to test a specific title use the browser session state (`state.activeContent`) or the failing request's token from the network log, never another search-variant loop.
- 2026-12-18: Player 404 hunt burned many probes on token expiry theories while the real bug was a dual-module import: app.py runs as `__main__` but vidsrc_sh.py's late `from app import register_hls_server` re-imported app.py as a second module with its own MEDIA_SOURCES dict — tokens registered in one dict, read from the other — when a server runs as a script, never late-import it; pass the callback as a parameter instead.
- 2026-12-18: Chained transcode 502s were misread as one bug; they were four stacked ones (upstream JWT dropped by ffmpeg on relative resolution, extension-less variant playlists served as raw segments, ffmpeg 8 extension_picky rejecting .jpg TS segments, JPEG-strip regex failing on dashed filenames) — when a pipeline fails end-to-end, verify each hop's output shape (magic bytes, URL style) before changing code.
- 2026-12-18: Brought up a WireGuard (WARP) interface on the VPS with `wg-quick up` and the box vanished from the internet (SSH/443/80 all dead) — the new interface likely replaced the default route and cut the host off — then burned 60+ minutes in sleep-and-reprobe cycles instead of reporting the outage once — rule 11b: one batched probe, report, one re-check after 10 min, stop; and always plan rollback before touching routes on a remote host.
