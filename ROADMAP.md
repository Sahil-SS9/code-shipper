# Roadmap

What is built, what is deliberately not, and what is planned. Written so a reader can tell the difference
between "not yet" and "not ever" — most of the entries below are the second kind.

## v1.0 — what ships

Review, fix, approvals, the three surfaces, the CLI, the Hermes plugin. Advisory only: Code-Shipper never
merges and never approves.

## v1.1 — planned

### Approval rules as a required status

**Status: shipped in v1.1 (M11) as a commit status, off by default.**

The approvals evaluation is posted as a pull request comment, and since M11 it is also published as its own
commit status, `code-shipper/approvals`, so branch protection can require it. It is a commit status rather than
a check run because GitHub accepts check runs only from a GitHub App and Code-Shipper uses a personal token
(decisions.md K5, D-W1). It is off until a repository opts in.

The design rests on one rule that v1.0 got wrong twice before it was right:

> A green status must never read as "ready to merge" when it only means "the review is clear".

Concretely:

- **The review status** (`code-shipper/review`): `approvals-blocked` concludes `success` — the *review* is
  clear — but its description must name what is still outstanding: `Review clear · approvals still needed
  (0 of 2)`. A green tick saying "Review complete" with nothing else invites a merge that the rules forbid.
- **The approvals status** (`code-shipper/approvals`): `success` only when the approval rules are met and the
  evaluation finished. Not met is `failure`, and an evaluation that could not be made is `error` — silence is
  not consent. It is never green while an approval is outstanding, which is the one thing this status exists to
  guarantee, and it is deliberately not the same status as the review's, because a pull request can be
  review-clear and still need two reviewers.
- An **incomplete** review maps to `error` (D-W4), never `success` and never `pending`. A required status that
  stays pending blocks a merge while looking like progress, and nothing arrives later to resolve it.
- **Observe mode writes no status at all.** A status that passes while saying "I did not enforce anything"
  is a status that gets read as enforcement. Total: an observe-only policy whose rule blocks the pull request,
  or whose policy fails to parse, still writes nothing (M11b).
- **A repository with no policy gets no status.** Absence is not a verdict: nothing to enforce is not a failure,
  and a red X that means "you have not configured me" teaches people to ignore the context. A policy file that
  exists and declares no rules is an error, because someone meant it to do something (M11b).
- **An approval counts only for the head it was given on.** Approving commit A does not approve head B; the
  status comment names the approvals it did not count, so the number is explainable (M11b).
- **A check that names no head is never green.** A status has to be about a commit; a headless check maps to
  `error`, and the write path refuses to publish it at all (M11b).
- Off by default. A repository opts in.

Why it is not in v1.0: it is a new way to write to GitHub that no real repository has exercised, and the
failure mode is a merge that should not have happened.

## Future (after v1.1) — noted, not scheduled

### PR reading guide
Idea borrowed from [hermes-tern](https://github.com/alt-glitch/hermes-tern)'s `write_review_guide`. On
request ("walk me through #22"), Code-Shipper writes a guide for the human reviewer: a short summary, then
stops in reading order, each with its files, notes and questions to consider. Code-Shipper's open findings
sit at the stop they belong to. The guide records the head commit it was written for and says plainly when
the branch has moved on. Advisory only: no approve, no merge. Shown in the CLI, the TUI and the desktop page.

### Smaller, related
- The Hermes `/ship` plugin remembers which pull requests the current conversation is looking after.
- Optional: findings in a format Tern's `prs` panel can show, so the two tools sit side by side.

## v1.0 — deliberate non-goals

| Not built | Why |
|---|---|
| Merging | The whole point. A human merges. There is no merge method on the broker at all, not a disabled one. |
| Approving | Code-Shipper reports; it does not approve. No verdict is ever `APPROVED`. |
| A Hermes Desktop panel | The desktop surface is the HTML page `ship-page` writes, or the terminal board. A panel inside the Hermes desktop would be a fourth place holding presentation logic. |
| Webhooks | Polling with our own wall clock. A webhook receiver is a service to run and secure. |
| Server-side storage | State lives in a local directory. A service is a different product. |

## Known gaps

- **False-confirm rate unmeasured.** One false confirm in three genuinely clean pull requests is one
  observation, not a rate. The 20-PR run is the measurement.
- **macOS and Windows containment untested.** The unit matrix runs on both, but a real contained fix run
  has only ever happened on Linux.
- **Concurrency at the broker untested under real API load.**
- **A real hosted-provider authentication run** has not been done; the contained harness has only used a
  local model endpoint.
