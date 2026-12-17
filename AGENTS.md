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
- 2026-12-17: Commit body encoded the co-author trailer with literal `\n` sequences — shell quoting preserved the backslashes — use a heredoc or separate `-m` arguments and verify with `git show -s --format=%B`.
