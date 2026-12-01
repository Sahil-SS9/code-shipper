# Code-Shipper — Build Plan

Status: the v1 wave (Phases 0–7) is complete (see `docs/reports/`). Current work is **Wave 2, M8–M18**
(section near the end). M8 is next; each phase needs a GO after its report.

Rules for every phase:
- Do ONE phase, then stop and write `docs/reports/M<n>-REPORT.md` (template at the end).
  The next phase waits for the owner's or KENSEI's GO.
- Each gate item is labelled VERIFIED / PARTIAL / NOT DONE with an evidence path.
- Evidence (logs, command output) goes under `docs/reports/evidence/M<n>/`, redacted. No tokens,
  no real user history.
- Long-run acceptance is capped at one hour per phase.
- No push to `main`, no repo creation, catalog submission or live Hermes install/enable
  without the owner's explicit go (see `docs/HANDOFF.md`). Wave 2 pushes `feature/wave-2` only.

## Pre-build gates (before any phase below)

- R0 Document reconciliation — done with this revision: REVISION-2 is folded into the canonical
  docs. Still owed: the validated parity feature matrix and a written policy grammar test set
  (tech spec §4.1 states the grammar; the matrix is not written yet).
- R1 Contained worker plus host inference proof, broker authority and expected-head tests with
  negative controls — this is Phase 0 below. No real secret mounts, no global security change.
- R2 TUI widget and Desktop backend transport feasibility, isolated, with no live plugin install.
- R3 CLI, TUI and Desktop wireframes plus the parity decision packet for owner sign-off. DONE:
  wireframes approved 24/11/2026 (`docs/ux/`), parity matrix `docs/research/parity-matrix.md`.
- R4 New pinned handoff with phases, acceptance tests and release holds. Only then implementation.
  DONE: `docs/HANDOFF.md`, issued 24/11/2026.

## Phase 0 — Falsification spike (authority boundary, containment and one fix loop)

Goal: measure what the authority boundary actually holds, before building. Not "prove the fixer
cannot merge" -- M0 already showed a Contents-write token can merge an unprotected PR. Prove
instead that the broker, the container and the ruleset together stop Code-Shipper's own paths,
and record exactly what they do not stop.

Work:
1. Owner creates (or approves creating) one disposable private test repo and, for `separated`
   mode, one or two bot accounts or fine-grained tokens. The builder never creates GitHub
   accounts or repos itself.
2. Run candidate setups C1–C4 (tech spec §6) with a throwaway script under `spikes/m0/`. C4 runs
   both uncontained and inside the rootless container from `reports/M0-ROOTLESS.md`. Record the
   "approval present + checks green, then fixer merges" case explicitly, whichever way it lands.
3. Build and measure the host inference transport (tech spec §2.4): contained worker calls out
   through a per-run capability; prove it cannot reach GitHub, host files or other host services,
   and that it dies on run end and on cancel. This is a prerequisite, not an assumed feature.
4. Minimal fix loop: a PR with one failing unit test; the contained worker runs one harness
   (Hermes), gets a fix, and the broker pushes with an expected-old-ref lease. CI goes green.

Gate:
- T-SPIKE-01..06 results recorded with the exact token permissions and ruleset settings used.
- Containment acceptance (tech spec §6.1) passes for the chosen backend, with image digest and the
  full mount/env/namespace/network policy in evidence. Contained Hermes + inference broker stays
  UNVERIFIED if it was not run; do not report isolation results as fixing safety.
- One fix loop to green, with the push made by the broker, not by the agent.
- Tech spec §6 updated with the chosen v1 default, or a written "boundary not achievable" with
  the spec change it forces.
Stop for owner review of M0.

## Phase 1 — Core skeleton

Work: package layout (tech spec §1, including `contain/`, `inference/` and `surfaces/` stubs),
config loading/validation, ledger + locks, CodeHost GitHub adapter (reads only), Harness protocol
+ `hermes`, `command` (presets unverified), `openai_compat` adapters, fakes, `code-shipper doctor`
reporting VERIFIED / UNVERIFIED / UNSUPPORTED per backend.

Gate: T-UNIT-LEDGER, T-CONTRACT-02 (recorded), T-CONTRACT-01 for `hermes` and at least one
`command` preset on a real install, T-ADV-07, T-ADV-12; CI matrix (Linux, macOS, Windows) green
on unit tests.

## Phase 2 — Review engine

Work: lenses, verify, rank, posting plan, `code-shipper review <pr> [--level] [--profile]` with
`--dry-run` (prints findings, posts nothing) and a real post via broker `reviewer` role.

### P2-C — honesty pack (owner decisions D10–D15, 24/11/2026)

Work, from `SCOPE-ADDITIONS-2026-11-24.md`:

- C1 path filters with default ignores.
- C2 wrap-up budget reserve: a run forced to exhaust its budget still posts "incomplete" and writes
  the ledger.
- C4 stable fingerprint — path + normalised title + hash of quoted evidence, never the line number.
  **A prerequisite for Phase 3 incremental review (D11).**
- C6 per-finding rationale, collapsed.
- C7 + C8 explicit review state, including the "no findings" case.
- C16 machine-readable verdict block in the review body.
- C20 review cache keyed on (repo, head_sha).

Gate: T-UNIT-* for the fingerprint (shifting code by N lines does not re-post); the wrap-up reserve
test; a review posted with the new body shape; cache hit and miss both exercised.

## Phase 3 — Broker + Steward (on-demand watch)

Work: broker roles/allowlists/exact head/receipts, expected-old-ref lease, uncertain-write
reconciliation; steward classify/contained workspace/fix/scope; comment commands; label; budgets;
`code-shipper watch <pr>` and `stop`. Scope rules come from policy config, not hard-coded paths, and
test-weakening detection is AST-based.

Phase 3 additions from D10–D15: C3 incremental review plus the D11 union rule; C9 coverage summary;
C12 per-PR review cap with a stated pause; C5 profile; C10 CI annotations as untrusted hints.

Gate: T-ADV-02, 03, 04, 06, 08, 09, 10, 11, 14, 15, T-UNIT-BUDGET, T-SCN-01..04 on the test repo,
plus one real contained fix run.

## Phase 4 — Approvals

Work: policy parser + validator (stdlib), facts, evaluator, status + observe comment, agent
approval path under FR-A4 in `separated` mode, re-evaluation on push.

Phase 4 additions from D10–D15: C13 preview/validate config and `approvals.yml` before use; D15d
shared settings plus `code-shipper config effective <repo>` (a repo may tighten, never loosen, a
central security key).

Gate: T-UNIT-POLICY-01..20, T-UNIT-POLICY-PARITY, T-UNIT-EVAL-01..15, T-ADV-01, T-ADV-16, T-ADV-17,
T-SCN-05, plus the D15d loosening refusal with the key named and provenance in `config effective`.

## Phase 4b — Review intelligence (D15a–c)

Work:

- **Merge risk score** (D15a): a 5-level advisory rating with reasons in the review summary.
- **Low-effort / AI-generated PR detection** (D15b): default **off**; when on, one label and one
  explanatory note only.
- **Review memory** (D15c): cue + action + evidence rows; learnt only from write-access feedback
  checked through the host API; off → shadow → on, default shadow; `code-shipper lessons
  list|show|withdraw`; a reversed disposition withdraws the lesson; stored under the state dir,
  harness- and memory-provider neutral.

Gate, one per guardrail: the approvals evaluator **cannot** read the risk score (structural test);
detection defaults off and, when on, makes at most one label and one note and has no close or block
call; feedback from a non-writer creates no lesson; shadow mode changes no output; withdraw removes
the effect on the next review; a reversed disposition withdraws automatically; lessons never touch
the approvals policy or security settings.

## Phase 5 — `/ship` + Hermes plugin + CLI

Work: `code-shipper ship` (plan, explicit publish confirmation, secret scan, branch/commit/push/PR,
review, watch); Hermes plugin: `/ship` (with `watch`, `stop`, `status` sub-args), `hermes
code-shipper` CLI subcommand, CLI and TUI parity; secret scan and redaction. Wireframes must be
owner-approved (R3) before any UI code in this phase.

Gate: T-UNIT-SECRETS-01..10; `/ship` run end to end on the test repo from Hermes CLI and TUI in
an isolated test `HERMES_HOME` (never the live one), transcript in evidence; same flow from the
plain CLI; `hermes plugins validate` clean at the pinned upstream; non-TTY run without a recorded
authorisation fails with a message instead of hanging.

## Phase 5b — Interactive TUI and Desktop surfaces

Work: one shared event and authenticated action service behind all surfaces; keyboard PR inbox and
detail view (diff, findings, checks, policy, activity tabs); Hermes Desktop plugin page and
contextual pane on host routes with a scoped backend, no second Electron process. No merge control
on any surface.

Gate: every real action (review, fix, stop, cancel, retry, inspect) driven from each surface with
screenshots or recordings bound to the candidate build; cancellation, reconnect, stale-head and
denied-permission states demonstrated; views converge after an action or show explicit staleness;
keyboard-only journeys, visible focus and non-colour status labels checked. A screenshot of a page
that calls no backend is NOT integration evidence.

## Phase 6 — Repo watching

Work: `code-shipper repos add/remove/list`, `code-shipper tick`; Hermes script-only cron job
install helper (prints the exact `hermes cron` command for the owner to run; does not install it
into the live Hermes); OS scheduler examples (systemd timer, launchd, Task Scheduler); GitHub
Actions template using `openai_compat` for review + approvals only. Fixing inside Actions stays an
open gap until a contained provider-neutral tool loop exists (tech spec §2.2); the template must
not be presented as parity.

Gate: one hour of watching on the test repo with 3 PRs opened during the window: each reviewed,
one fixed, approvals status on all; no duplicate posts (ledger check); Actions template run once
on the test repo with a test key the owner supplies.

## Phase 7 — Public readiness

Work: README (status per capability, diaktoros credit, provider-terms notes), SECURITY.md,
CONTRIBUTING.md, examples, `T-EVAL-SEEDED` with a held-out half, precision/recall report,
draft catalog YAML (not submitted).

Gate: PRD §5 metrics met or the shortfall stated; secret scan of the whole history clean;
owner decides repo creation, first push and catalog submission (D6). Licence is MIT (D9).

## Wave 2 — M8 to M18 (reviewed 01/12/2026, owner decisions recorded 01/12/2026)

Phases M0–M7 above were the v1 wave. Wave 2 continues the numbering. It was written from the Claude
Security gap analysis (30/11/2026) and corrected by KENSEI's review against commit `09eb734`: review
record `~/handoffs/code-shipper/REVIEW-RESULT-WAVE-2-2026-12-01.md`, probe
`~/handoffs/code-shipper/evidence-wave2-review/probe.py`. Phase numbers were reordered on 01/12/2026
after the owner chose to build agent approval properly (it needs M9–M11 first); the review record
uses the earlier numbering.

Order: M8 → M9 → M10 → M11 → M12 (two sessions) → M13 → M14 → M15 → M16. M17 items run when the
owner approves each; M18 is a sketch only. One phase per session, then the report, then stop for a GO.

### Where and how to work (Wave 2)

- **Worktree:** `/home/kensei/repos/code-shipper-wave-2`, branch `feature/wave-2`. Never commit in
  `/home/kensei/repos/code-shipper` (that checkout stays on `main`).
- **Push:** after each commit that passes the gate, `git push origin feature/wave-2`. Never push
  `main`, never merge, never force-push, never create tags, never open or merge a PR. The owner merges
  `feature/wave-2` into `main` when he approves; until then nothing reaches `main`.
- **Identity:** author and committer `Sahil Saghir <218421507+Sahil-SS9@users.noreply.github.com>`
  (already set in the repo config; check with `git log -1 --format='%an <%ae> | %cn <%ce>'`). No
  co-author or agent trailers.
- **Commit size:** reasonably small: one logical change per commit with its tests, usually under
  ~300 changed lines excluding tests. A phase is several commits, not one.

### Wave 2 rules (in addition to `docs/HANDOFF.md`, which stays binding)

- **Step 0, before any code.** Record `git rev-parse HEAD`. Find every file/function this phase names
  by searching for the symbol (quote the grep), not by line number. Re-run the phase's RED case and
  confirm it is still red at HEAD. If the premise no longer holds, report BLOCKED with the evidence
  and stop. Never build around a false premise.
- **RED first** for every behaviour change: quote the failing run, then the passing run.
- **The gate is `scripts/local-ci.sh`** (Python 3.11, 3.12, 3.13), green before every commit, output
  quoted unpiped. Results from Python 3.14 do not count. A red test means the commit does not count.
- **Invariants on every phase head**, quoted in the report: `tests/test_never_merges.py` and
  `tests/test_check_role.py`, unmodified. Editing either needs a reason KENSEI accepts. From M12 on,
  never-merge stays absolute: agent approval adds APPROVE, never merge.
- **Offline proof.** Every phase is provable with test doubles, recording transports and fixtures. A
  live run happens only on an owner-provided disposable repo, tokens as file paths only.
- **Clean-room** (M13–M15 especially): OASIS SARIF 2.1.0, GitHub API docs and our own fixtures only.
  No material from Anthropic's Claude Security plugin (prompts, agents, skills, workflows, code, docs).
- **Trust boundaries.** PR text, SARIF, repo rules files and scanner output are untrusted. The broker
  allowlist, exact-head checks and never-merge stay as they are, except the two changes the owner
  approved: the `reporter` status op (M10) and the `approver` APPROVE path (M12).
- Evidence under `docs/reports/evidence/M<n>/`; report at `docs/reports/M<n>-REPORT.md`.

### Owner decisions (recorded 01/12/2026)

- **D-W1 — publishing:** the review result is published as a GitHub **commit status** on the existing
  personal token, not a check run (GitHub only lets Apps create check runs; decisions.md K5).
- **D-W2 — reporter op:** approved. The `reporter` role gets one new broker op that writes a commit
  status with a fixed context. It is the only new reporter permission.
- **D-W3 — agent approval: build it properly** (M12). Off by default, opt-in per repository, separate
  approver identity, every FR-A4/FR-A5 condition enforced, never merges.
- **D-W4 — unfinished reviews** publish status `error`. Never `success`, never `pending`.

### M8 — Make the tests honest, then fix the live false-success defects

Size S–M · Difficulty medium. Goal: the product must never report "clear", or close a finding, on
evidence it did not see. These are defects in v1.0 today. The test tooling comes first so every later
result can be trusted.

Work (one commit each, RED first):
1. **`scripts/run_tests.sh` hides failures.** It pipes the suite through `tail`, so the script's exit
   code is `tail`'s: measured at `09eb734`, one failing test and exit 0. Fix so the suite's own exit
   code is returned, and refuse (non-zero, with a message) when `python3` is outside 3.11–3.13.
2. **`test_no_credential_store_or_docker_socket_mount` fails on a checkout under any `.hermes` path.**
   It asserts the substring `.hermes` is absent from the whole docker command, so a source path such as
   `~/.hermes/cache/scratch/...` trips it (measured: 1 failure there, 23/23 pass from `~/repos`). Narrow
   it to the real credential locations, as `contain/spec.py` and `local-ci.sh` already were.
3. **A cut-off diff clears open findings.** RED: an important finding open in file B; a later complete
   pass whose diff puts B beyond the `MAX_DIFF_CHARS` cut (the lens sees the truncation notice, never B)
   clears it (open 1 → 0). Fix: `covered_paths` given to `state.advance` are only the files that
   actually reached the lens input; a truncated pass is incomplete for the files it did not show.
4. **A silent verifier counts as finished.** RED: verifier answers `{"verdicts": []}` → complete=True,
   no errors. Fix: a finding with no verdict is recorded as unresolved and the run is incomplete
   (exit 3). It is still never posted on trust; `unsure` and `refuted` keep their behaviour.
5. **Observe mode writes a check when unfinished.** RED: `conclusion_for("observe", complete=False)`
   returns `action_required`. Fix: decide "no check" before completeness.
6. **README/docstring truths (docs only).** The README calls `watch` the posting path for reviews; it is
   `poll` (`watch` fixes, and posts only needs-you comments). `cmd_review`'s docstring says `--dry-run`
   needs no token; the code requires one. Make the text match the code. No behaviour change.

Gate: six REDs quoted, then green; every existing test whose expected exit code changed is named with
the reason; the review probe rerun on HEAD shows the silent-verifier run incomplete and the open
finding still open after a truncated pass.

### M9 — Revision-bound review decision

Size M · Difficulty medium-high. Goal: one per-revision decision record that a published status, and
later agent approval, can trust. No GitHub write.

Work:
1. **Decision record** per run: repo, PR, base/head, requested vs achieved level, files that reached
   the lens vs skipped/truncated (from M8), per-finding outcome including unresolved (from M8), open
   findings with pre-existing kept apart from change-introduced, completion, and whether budget or
   time ran out. Atomic write in the state directory.
2. **Gate function** (pure): complete with no confirmed important finding → clear; confirmed
   important → findings; incomplete, unresolved or truncated → incomplete; observe → nothing
   published. It must use the states already in `review/check.py` `STATE_CONCLUSIONS`, or add new ones
   there explicitly with tests (RED: `conclusion_for("blocked", ...)` raises `unknown_state`).
3. **Cache must respect depth.** RED: a quick review on head H confirms one important finding; a
   `deep` request on H is answered from cache, 0 model calls, reported level "quick". Fix: a cache hit
   counts only when level, scope and policy revision match; the entry records them. The CLI exit codes
   in the README stay true; the decision is a separate record.

Gate: REDs first; cache hit at equal vs different level; truncated or unresolved can never produce
clear; decision round-trips through the state directory; probe rerun shows the deep request is not
satisfied by the quick entry.

### M10 — Publish the review decision as a commit status (D-W1, D-W2, D-W4)

Size M · Difficulty medium. Found at `09eb734`: `write_check` POSTs to `/check-runs`, which GitHub
allows only for GitHub Apps, and two calls create two check runs instead of updating one.

Work:
1. Broker: one new `reporter` op writing `/repos/{repo}/statuses/{sha}` with the context fixed as a
   constant `code-shipper/review`. Tests: reporter allowed; reviewer, fixer, approver and user refused
   with zero outbound requests; `FORBIDDEN_OPS` unchanged; a SHA that is not the current head refused.
2. Mapping from the M9 decision: findings → `failure`; clear (including approvals still needed) →
   `success`, with a description that never claims approval and names outstanding approvals (reuse
   `title_for` wording); unfinished → `error` (D-W4); observe → nothing written. Description ≤ 140
   characters.
3. Retries are safe: a new status with the same context replaces the old one. Ledger entry per write;
   read the latest status back before reporting success.
4. One production call site in the `poll` posting path, per reviewed head, opt-in per repository,
   off by default. A CLI command prints the exact payload and posts only with an explicit flag. No
   branch-protection or ruleset changes.
5. README: the status is published from wherever `poll` runs; if polling stops, a required status stays
   stale or missing, which blocks merging (fails closed).
6. Leave `write_check` and its tests in place, unused, for a future GitHub App path.

Gate: role refusals; observe and default-off write nothing; unfinished maps to `error`, never success;
payload equals the M9 decision; two writes on one head leave one effective status.

### M11 — Approval rules as their own status (ROADMAP v1.1)

Size S–M · Difficulty medium.

Work:
1. Context `code-shipper/approvals` (decisions.md K5): rules met → `success`; not met → `failure`;
   unfinished → `error` (D-W4); observe → nothing. Off by default. Written through the M10 reporter op
   as a second fixed context constant (not the approver role).
2. RED: a test that a required `code-shipper/approvals` status can never be green while approvals are
   outstanding. (`approvals-blocked → success` is correct only for the review status.)
3. ROADMAP.md: the lines "success only when the rules are met" and "approvals-blocked concludes
   success" contradict; make the second explicitly about the review status.

Gate: ROADMAP wording exercised as tests; approvals status never green with approvals outstanding;
default-off proven.

### M12 — Agent approval, built properly (D-W3) — two sessions

Size L · Difficulty high · highest-risk phase in the wave. Found at `09eb734`: the typed confirmation
(D16b) is already checked inside `refuses_agent_approval` (`approvals/evaluate.py`), but nothing in
production calls it, and nothing sends an APPROVE. `doctor` on the build machine reports containment
not VERIFIED today, and no approver token exists.

Owner prerequisites (needed for M12b's live proof only; offline work does not wait for them):
- a second GitHub account for the approver, distinct from the PR author and the fixer, with a
  fine-grained token (Pull requests: write, Commit statuses: write, Contents: read) saved at
  `~/.config/code-shipper/tokens/approver`;
- the disposable test repo with branch protection or a ruleset on its default branch;
- `code-shipper doctor` reporting the container backend VERIFIED on the machine that runs it.

**M12a — the decision and its refusals (one session, no GitHub write).**
1. Short spec in `docs/specs/agent-approval.md` before code: the FR-A4 and FR-A5 conditions, which
   record proves each, refusal reasons, and the dismissal rule. Commit it first.
2. One pure function decides whether the agent may approve this PR at this head. ALL must hold:
   repository opted in; `allow_agent_approval` true and the D16b confirmation valid for the current
   `approvals.yml` hash; policy in `enforce`; every applicable rule's effective verdict says `approves`;
   the M9 decision at this exact head is complete and clear (no open important finding, nothing
   unresolved or truncated); approver identity differs from the PR author and from the fixer; `doctor`
   reports containment VERIFIED; branch protection or a ruleset exists on the base branch.
3. Every refusal is a stable code with a plain reason, shown in the approvals comment, in
   `code-shipper approvals` output and in `doctor`. RED: today a policy with
   `allow_agent_approval: true` produces no visible outcome on any surface.
4. Tests: one per condition proving that condition alone causes a refusal; the all-true case allows;
   observe mode never allows.

**M12b — the APPROVE path (one session).**
1. Production caller in the `poll` path: after the M9 decision and the approvals evaluation for a head,
   if M12a allows, the broker sends one APPROVE as the `approver` role, bound to the exact head SHA
   (refused if the head moved). Approver token read by the broker only; never in the container, never
   logged.
2. FR-A5: on a new head, base, policy or decision change, the agent's earlier approval is dismissed
   (`dismiss_approval`) and never reused. Idempotent: no second APPROVE for the same head.
3. Ledger entry per approve/dismiss; the approvals comment says the agent approved and why.
4. README: the agent-approval section states exactly what is required and what it does; the
   "nothing ever approves" line changes to "nothing ever merges; the agent approves only when you
   opt in and every condition holds". `docs/decisions.md` records D-W3.
5. Offline proof with a recording transport: approve at head, refuse at moved head, dismiss after a
   push, no merge op reachable (never-merge invariant unmodified).
6. Live proof on the disposable repo once the owner prerequisites exist: one approve, one dismissal
   after a push. If they do not exist yet, report that item NOT DONE; the offline gate still decides
   the phase.

Gate (M12a): every condition's refusal tested and visible on all three surfaces. Gate (M12b): offline
proof above; never-merge and check-role invariants unmodified; live proof or an explicit NOT DONE.

### M13 — SARIF ingest

Size M · Difficulty medium.

Work:
1. Parser/validator for the SARIF 2.1.0 subset GitHub documents; missing `version` refused; each
   tool's run kept separate. Limits for untrusted input: max file size, result count and JSON depth,
   each refused with a named error.
2. Provenance per result: tool name/version, `ruleId`, original location, native `partialFingerprints`,
   message text treated as untrusted. No links followed, nothing fetched or executed.
3. Duplicates grouped by `partialFingerprints` first, `ruleId` + normalised location only when absent;
   originals kept.
4. Suppressed results dropped and counted, never silently erased.
5. The scanner's severity label kept as-is.
6. A scanner result at the same place as a review finding is **linked, never merged** (different
   fingerprint schemes).

Gate: a fixture (two rules at one location, one suppressed, one with little description) ingested twice
with no new duplicates; a link keeps both provenances; size/depth limits refuse.

### M14 — SARIF triage queue

Size M · Difficulty medium-high. Sort each result into validated (with reason), rejected (with a reason
grounded in the pinned tree) or needs a human. Missing source, stale revision or harness failure is
needs-a-human, never rejected. Archive the input untouched; produce a readable report plus an annotated
companion file. Not in scope and owner-gated: changing GitHub alert states, code-scanning uploads, CI
wiring.

Gate: duplicate, confirmed, irrelevant and under-described cases all accounted for; input
byte-identical after the run.

### M15 — Suggested fixes a person can accept

Size M–L · Difficulty high. A confirmed finding gets a proposed edit verified on that exact tree, one
finding at a time, with independent check evidence. A native GitHub suggestion only when the edit fits
the changed lines; multi-file or protected-path edits become a private patch; weak evidence means no
suggestion plus the reason. Never auto-push.
- Capability gate: the direct-API adapter is review-only (`harness/adapters.py`). On a harness that
  cannot fix, or where containment is not VERIFIED, the result is no suggestion plus the reason.
- Suggestions post through the existing reviewer role (`review_comment`); no new broker op. They never
  change the M10 status.

Gate: one suggestion, one private patch, one refusal for weak evidence, and the two capability /
containment refusals, all tested.

### M16 — Live progress

Size M · Difficulty medium. Events (started, scope accepted, working, awaiting decision, confirmed
count, stalled, finished) keyed by the M9 run identity, shown in the existing terminal board and
desktop page. M16 defines and emits them. No invented percentages, no raw prompts streamed, no new
surface. RED: two mid-run renders of a staged review are identical today.

Gate: events render on both surfaces; a stalled run shows stalled; nothing streams prompt text.

### M17 — Measurement debt (owner approves each item)

Size varies · Difficulty low-medium.
1. Broker concurrency under simulated load: offline, free, may run any time between phases.
2. False-confirm rate on a larger clean set: seeded sandbox PRs, cost ceiling agreed first.
3. One real hosted-provider auth run through the broker: key and cost ceiling agreed first.
4. macOS/Windows containment: blocked; needs hardware this machine does not have.

Report numbers with their small-sample bound in plain words. No green suite claimed from a partial run.

### M18 — Exposure check (sketch only, do not build)

Did this PR newly enable a route, permission or feature that was off, and was that intended? Becomes a
phase only if the owner asks. Not whole-repo scanning, not hosted monitoring.

### Not scheduled (no write paths; any time after M16)

PR reading guide; `/ship` remembering watched PRs; findings in Tern's PR panel. Separate specs.

## Report template (`docs/reports/M<n>-REPORT.md`)

```
# M<n> report
Verdict: READY FOR REVIEW | BLOCKED
Commit: <full sha>
Step 0 (Wave 2): HEAD at start <sha>; symbols found (grep quoted); RED still red at start: yes/no
Invariants (Wave 2): test_never_merges + test_check_role unmodified on HEAD: <quoted result>
Gate items:
- <item>: VERIFIED | PARTIAL | NOT DONE — evidence: <path>
Deviations from spec (with reason):
Open risks:
Owner questions:
Plain-English summary (≤ 8 lines):
```
