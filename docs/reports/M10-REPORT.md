# M10 report

Verdict: READY FOR REVIEW

Commit: `e1e22f75af7a42446522e0bd9bc0b241e7a8b4b6` (phase head; three code commits plus this report)

Step 0 (Wave 2): HEAD at start `78f83bc0c36dd0dc489e7fa5e168bc4dd9a60641`; symbols found (grep quoted);
RED still red at start: **yes**, all five cases.

```
$ grep -rn "def publish_state" code_shipper/review/decision.py
205:def publish_state(decision: "Decision", *, observe: bool = False) -> str:
$ grep -rn "open_important" code_shipper/review/decision.py
186:        open_important=len(getattr(result.state, "open_important", {}) or {}),
$ grep -rn "write_check\|check-runs" --include=*.py code_shipper
code_shipper/broker/roles.py:437:    def write_check(
code_shipper/broker/roles.py:481:            path=f"/repos/{self.repo}/check-runs",
```

RED at `78f83bc`, all five reproduced before any change (`evidence/M10/F0-*.txt`,
`probe-m9-open-findings-on-e1e22f7.json` shows the after state):

| Case | At `78f83bc` |
|---|---|
| A. cached rerun of the same head | `published_state: "clear"`, `open_important: 1`, `confirmed_important: 0` |
| B. clean incremental pass | `published_state: "clear"`, `open_important: 1` |
| C. one bug from two lenses | `confirmed_important: 2` |
| D. truncated **and** a lens failure | exit `3` |
| E. `publish_state(open_important=1)` | `"clear"` |

Invariants (Wave 2): `test_never_merges` + `test_check_role` unmodified on HEAD:

```
$ git diff --stat 78f83bc -- tests/test_check_role.py tests/test_never_merges.py
(no output)
$ python3.12 -m unittest tests.test_never_merges tests.test_check_role \
      tests.test_receipt_retention tests.test_agent_approval_confirm
Ran 104 tests in 0.207s
OK
```

New role tests live in `tests/test_commit_status.py`, as the brief required rather than editing
`test_check_role.py`.

## Part 1 — the M9 follow-up (own section, as asked)

Three commits, gate green on each:

| Commit | What it fixes |
|---|---|
| `a54eb86` | The gate: an open important finding is not clear, however quiet the run was |
| `30575ed` | The record describes the pull request, and counts each finding once |
| `e1e22f7` | (with M10) — the status built from that record |

**1. `publish_state` now reads the PR, not just the run.** `clear` needs two things: nothing
confirmed-important in this run, and nothing important still open on the PR. `open_important` is state, so a
cached rerun and a clean incremental pass both stay `findings`. Unfinished still outranks it; pre-existing
notes still do not open the gate.

**2. A cache hit's record says what the cached review found.** Chosen route, since the brief asked me to say
which: **the cache entry now carries the decision the review produced**, and a hit rebuilds from it. Open
counts are then re-read from state, because those belong to the pull request rather than to the run that
first found them. An incremental pass that reports nothing keeps explicit `open: true` rows for what is still
open — otherwise the record would describe only this run and go blank, which is how B published `clear`. An
entry written before the fragment existed falls back to the run's own outcome; the gate still refuses `clear`
while anything is open, so that fallback is imprecise rather than unsafe.

**3. Each finding is counted once.** Rows are de-duplicated by the same fingerprint state uses, first row
wins, and every row carries that fingerprint — so the record and state cannot disagree about identity.
`confirmed_important` is now the number of distinct findings.

**4. Truncation no longer hides a real failure.** The truncation message is a value
(`ReviewOutcome.truncation_note`), not text matched in a list: truncation alone exits `3`, truncation with any
other error exits `2`. Both directions are tested, including error ordering.

The reviewer's probe now reports `published_state: "findings"` in both cases (`probe-m9` in the evidence
directory), with the cached rerun still making zero model calls.

Tests whose expectations changed, as the brief asked to have named:
- `tests/test_wiring_fixes.py::test_a_truncated_review_exits_three_even_though_it_carries_an_error` — its
  stand-in outcome now sets `truncation_note`, which the real outcome always sets. The assertion is unchanged
  (`3`); the `2` case is pinned in `tests/test_truncation_exit_codes.py`.
- `tests/test_readme_walkthrough.py::test_the_test_count_is_current` — 1652 → 1657 → 1668 → 1695.

## Part 2 — M10: the decision as a commit status (`e1e22f7`)

Gate items:

- **Broker `reporter` op writing `/repos/{repo}/statuses/{sha}` with a fixed context: VERIFIED** —
  `evidence/M10/G3-status-tests.txt`. Reporter allowed; reviewer, fixer, approver and user refused with
  **zero** outbound requests; `FORBIDDEN_OPS` unchanged (asserted verbatim); only `reporter` holds the new
  op; a SHA that is not the head is refused before any request; an unmapped status state is refused; the
  write appears in the ledger as `planned` then `confirmed`.
- **Mapping from the M9 decision: VERIFIED** — findings (confirmed *or still open*) → `failure`; clear →
  `success` with a description naming outstanding approvals and no approval language; unfinished → `error`
  (D-W4), never `success` or `pending`; observe → nothing. Description ≤ 140 characters, asserted. One test
  pins that the payload equals `publish_state`'s answer for five decision shapes, so the status is not a
  second opinion.
- **Retries safe, ledger per write, read-back before success: VERIFIED** — two writes on one head leave one
  effective status (fixed context, latest-wins). A write that reads back as a different state, or does not
  read back at all, is reported as **not** written.
- **One production call site, per reviewed head, opt-in per repository, off by default: VERIFIED** —
  `poll` publishes after posting the review, only when `StatusSettings(repo)` says yes; the three answers
  (not opted in / record for another head / written and read back) are each tested through
  `_publish_after_review`.
- **CLI command prints the exact payload, posts only with an explicit flag: VERIFIED** — `review-status`
  (the name `status` was already the board). Prints the payload and the decision it came from; `--post` is
  the only thing that writes; `--enable` / `--disable` manage the opt-in; a record for another head exits 3
  and writes nothing.
- **No branch-protection or ruleset changes: VERIFIED** — none made; no new GitHub writes beyond the status.
- **`write_check` and its tests left in place, unused: VERIFIED** — still defined, still tested, still with
  no call site (it had none at `09eb734` either). Kept for a future GitHub App path.

Deviations from spec (with reason):
1. **Opt-in lives in the state directory, not in the repository.** A pull request that could switch its own
   gate on could turn a failing status green; and since it is not a review input, putting it in the repo
   rules would have forced it into the cache's policy digest, invalidating reviews for a publishing toggle.
   The standing rule is therefore satisfied by *not* adding an input: no prompt-affecting input was added in
   M10.
2. **`review-status`, not `status`.** `status` is the board subcommand.
3. **The read-back uses the host's existing `get_checks`** (which already folds commit statuses in per
   context) rather than adding a `get` to the broker's transport protocol. The broker's job stays write-only;
   the read is the caller's evidence step.
4. **`poll` prints one line per round about the status**, including the "not opted in" case, so a missing
   status is never silent.

Open risks:
- **A required status fails closed only if something keeps writing it.** `poll` publishes from wherever it
  runs; stop polling and the status goes stale or missing, which blocks merges. Documented in the README.
- **No live GitHub write was exercised** (offline only, as instructed). The payload shape is GitHub's
  documented commit-status body, and the broker's op table is tested, but the first real write is unproven.
- **`error` as a status is terminal for the head.** A re-run on the same head rewrites it; a new head gets
  its own. Nothing clears a stale `error` on its own.
- **Approval counts are the caller's**, not read from GitHub by this path (`--approvals-have/--needed`). M11
  owns approval rules; today the description is only as accurate as those two numbers.

Owner questions:
1. **Opt-in location** — state directory (implemented) or a repository file? A repository file is more
   visible to a team and less safe against a pull request that edits it; I chose safety.
2. **Should `poll` publish by default once a repository opts in?** Right now opt-in is required *and* is off
   unless asked. If you want "opt-in implies publishing", it is a one-line change.
3. **Description wording** is mine: `Review complete · 2 important findings to fix`,
   `Review clear · nothing to fix`, `Review did not finish · not a pass (… )`. Name a house style and I will
   match it.

Plain-English summary:
- The gate could call a pull request clean while a serious problem was still open on it. Fixed: "clean" now
  means nothing found *and* nothing still open.
- The saved result for a repeat review was blank, so a second look at the same commit forgot what the first
  found. It now carries the first look's findings forward.
- One bug reported twice by two different passes counted as two. Now counted once.
- A review that was cut short *and* hit a real error reported the mild code (3). It now reports the real one
  (2), so nothing retries a broken tool as if the change were merely large.
- The result can now be published to GitHub as a single pass/fail status a branch rule can require — the old
  route only works for GitHub Apps, so it never worked for a real user.
- Publishing is off until you turn it on, per repository. If nothing is watching, a required status goes
  missing and blocks merging: it fails closed, not open.
- Everything is offline-tested; the first real publish to GitHub is still unproven.

## Leftovers (scratch only, no git worktrees)

- `~/.hermes/cache/scratch/cs-m10/` — gate logs, the two probe outputs, a `git archive` export used for the
  final probes, and a saved copy of the pre-split working files.
- `~/.hermes/cache/scratch/cs-m9/` — the previous phase's logs, untouched.
- No extra git worktrees exist: `git worktree list` shows only the `main` checkout and this one.
