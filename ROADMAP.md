# Roadmap

What is built, what is deliberately not, and what is planned. Written so a reader can tell the difference
between "not yet" and "not ever" — most of the entries below are the second kind.

## v1.0 — what ships

Review, fix, approvals, the three surfaces, the CLI, the Hermes plugin. Advisory only: Code-Shipper never
merges and never approves.

## v2 — what ships

An honest review record and two GitHub commit statuses a repository can require. Off by default: a repository
opts in. Still advisory: Code-Shipper never merges and never approves.

- **The review never says "fine" when it is not sure.** A review that could not read everything, did not finish,
  or still has an open important finding on the pull request is not reported clear.
- **One decision record per review**: what was read, what was skipped, what was found and what happened to
  each finding. The published result is derived from it.
- **The review status** and **the approvals status**, below.

### Approval rules as a required status

**Status: shipped in v2 as a commit status, off by default.**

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

Why it was not in v1.0: it is a new way to write to GitHub that no real repository has exercised, and the
failure mode is a merge that should not have happened.

## v3 — planned

Not built. Listed so the order and the limits are public before any of it is written.

- **Agent approval.** Code-Shipper may approve a pull request, never merge it. Opt-in per repository, under a
  separate approver identity, only when every condition in the repository's approval policy is met, and withdrawn
  when new commits are pushed.
- **Reading other scanners' reports** in SARIF 2.1.0, so their findings sit beside Code-Shipper's own.
- **Sorting those findings** into real, false alarm, and needs a person.
- **Suggested fixes a person accepts in one click**, checked on the exact code they apply to. Never pushed
  automatically.
- **Live progress while a review runs.**
- **Extra measurements**, such as the false-alarm rate over a larger set of pull requests.

## Future (after v3) — noted, not scheduled

### PR reading guide
Idea borrowed from [hermes-tern](https://github.com/alt-glitch/hermes-tern)'s `write_review_guide`. On
request ("walk me through #22"), Code-Shipper writes a guide for the human reviewer: a short summary, then
stops in reading order, each with its files, notes and questions to consider. Code-Shipper's open findings
sit at the stop they belong to. The guide records the head commit it was written for and says plainly when
the branch has moved on. Advisory only: no approve, no merge. Shown in the CLI, the TUI and the desktop page.

### Smaller, related
- The Hermes `/ship` plugin remembers which pull requests the current conversation is looking after.
- Optional: findings in a format Tern's `prs` panel can show, so the two tools sit side by side.

### Did this pull request switch something on?
An idea only: flag a pull request that turns on a feature, permission or setting that was off before, so a
reviewer sees the change in behaviour rather than just the change in code.

## Deliberate non-goals (v1 and v2)

| Not built | Why |
|---|---|
| Merging | The whole point. A human merges. There is no merge method on the broker at all, not a disabled one. |
| Approving | Not in v1 or v2: Code-Shipper reports; it does not approve, and no verdict is ever `APPROVED`. Planned for v3, opt-in per repository only (see above). |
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
