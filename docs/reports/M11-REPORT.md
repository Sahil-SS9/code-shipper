# M11 report

Verdict: READY FOR REVIEW

Commit: `437ce28b096f51f9a16bf1d63d5c0b218a333b36` (phase head; five commits plus this report)

Step 0 (Wave 2): HEAD at start `a883fececdacfa1e4b1d92beca6e6335256046fc`; symbols found (greps quoted);
RED still red at start: **yes**, three cases, all failing on behaviour.

```
$ grep -rn "nothing was posted" --include=*.py .
./code_shipper/cli.py:546:  print("dry run: nothing was posted and no review state was stored")
$ grep -rn "approvals_have\|approvals_needed" --include=*.py code_shipper
code_shipper/review/status.py:85: def status_for(decision, *, observe=False, approvals_have=0, approvals_needed=0)
code_shipper/review/check.py:148: approvals_have: int = 0        # a caller-supplied number, never an evaluation
$ grep -rn "APPROVALS_CONTEXT" --include=*.py code_shipper
(nothing — there is no second context at a883fec)
$ grep -rn "approvals-blocked" ROADMAP.md
28:- `approvals-blocked` concludes `success` — the *review* is clear — but the title must name what is still
```

| RED case | At `a883fec` |
|---|---|
| A. `review --dry-run` stored state, said it stored nothing | message says "no review state was stored" while `review-state/o__r-7.json` and a decision record exist |
| B. status write refused with 403 | `HTTP 403 … Resource not accessible by personal access token` — no next step |
| M11 defect: review clear, 0 of 2 approvals | the **only** status published is `success`, description `Review clear · approvals still needed (0 of 2)` |

Evidence: `evidence/M11/step0-red-A-and-B.txt`, `step0-red-m11-defect.txt`, `step0-greps.txt`.

Invariants (Wave 2): `test_never_merges` + `test_check_role`, unmodified on HEAD:

```
$ git diff --stat a883fec -- tests/test_never_merges.py tests/test_check_role.py
(no output)
$ python3.12 -m unittest tests.test_never_merges tests.test_check_role \
      tests.test_receipt_retention tests.test_agent_approval_confirm
Ran 104 tests in 0.215s
OK
```

## Part 1 — the two findings from the reviewer's M10 sandbox run

**A. `review --dry-run` — the message was wrong; the storage is right** (`7d6b63b`)

Decided: storage stays, the sentence goes. `--dry-run` on `review` suppresses *posting*, and this command never
posted anyway; the decision record it writes is what `review-status` reads to show a payload before anyone
publishes it, so suppressing storage would remove the only way to preview. The false part was the sentence, in
the one place a user looks to find out what happened.

It now prints the files it wrote, and reads the stores' public paths and checks the disk rather than promising
them — a paused or failed run stores nothing and the line says that instead. Both stores gained a public
`path()`, because a path a message cannot name is a path the message has to describe vaguely, which is how the
old line survived M8. `review --local` still stores nothing and still says so, which is true of that command.

**B. A 403 on a status write now names the permission** (`14dc46e`)

The live failure was `HTTP 403 {"message": "Resource not accessible by personal access token"}`. The tool failed
safely — exit 2, nothing claimed, ledger marked `refused` — and left the operator with nothing to do. A 403 on
this op has one likely cause, so the message names it: *the token needs `Commit statuses: write` on this
repository*, with the repository and head, and says retrying with the same token will fail identically.

Only 403 is rewritten. A 500 keeps its own message, because telling someone to change their token over an outage
sends them the wrong way.

## Part 2 — M11: approval rules as their own status

Gate items:

- **`code-shipper/approvals` through the existing reporter op, second fixed context: VERIFIED** (`2bd9ba8`,
  `6a652a8`) — `APPROVALS_CONTEXT` is a constant, `write_commit_status` is called with it, no new broker op and
  no approver role. A test asserts the two contexts differ, so one cannot overwrite the other.
- **Never green while approvals are outstanding: VERIFIED** — asserted as a **matrix** of ~150 checks, not one
  case: any check with an outstanding approval maps to `failure` or `error`, and `success` is reachable only
  from "rules met, evaluation finished". Writing the matrix found a real defect in my own first draft: a
  `satisfied: True` verdict whose counts disagreed went green. The counts are the fact and the flag is a summary
  of it, so a contradiction now resolves toward not-green (`2bd9ba8`).
- **Default-off proven: VERIFIED** — a repository that has not opted in writes neither status and the line says
  why; `StatusSettings` defaults to off and the same switch turns both statuses on (owner decision, kept).
- **Approvals from the real evaluation, not flags: VERIFIED** (`6a652a8`, `437ce28`) — `_evaluate_approvals` is
  the single evaluation per round; poll uses it for the approvals status, the review status's description, and
  the status comment. `review-status` uses it too, prints the approvals payload, and **refuses `--post` (exit 2)
  when no evaluation exists**, saying the printed counts are a preview. Flags are ignored with a note when an
  evaluation does exist.
- **Same head rule: VERIFIED** — an evaluation for another head writes no approvals status and says which head
  it described; the review status is still written, because it is about its own decision record.
- **ROADMAP wording exercised as tests: VERIFIED** — `tests/test_roadmap_wording.py`, 9 assertions: section no
  longer "planned, not built"; commit status rather than check run, and why; the `success` sentence scoped to
  the **review status**; the **approvals status** described separately with its own never-green-early rule;
  incomplete → `error` (D-W4), with `action_required` gone; observe writes nothing; still off by default; the two
  context strings in the document are the ones the code uses; no line still promises a check run.
- **Approvals are not a reviewer input: VERIFIED** — `policy_revision` has no approvals parameter, and an
  end-to-end test proves it: after a colleague's approval and a repository opting in to publishing, a second
  review of the same head is still a **cache hit with zero model calls**.

Deviations from spec (with reason):
1. **Two structural tests were edited** — `tests/test_p5_followups.py::test_the_helper_reads_at_the_base_sha_not_the_branch_name`
   and `tests/test_phase5_regressions.py::test_the_approvals_helper_reads_the_pr_base_not_the_default`. Both
   read the source of `_reevaluate_approvals` to prove the policy is read at the PR's **base commit**, not a
   branch name. That rule moved into `_evaluate_approvals` when I extracted one evaluation per round, so both
   assertions now read that function. Nothing was weakened: still `base_sha`, still no `default_branch` fallback.
2. **`review-status` posts both statuses** with `--post`, not only the review one. The brief did not ask for it;
   leaving it out would let the command print an approvals payload it would never write.
3. **The approvals payload is printed only when an evaluation exists.** With typed counts there is nothing
   honest to print for the approvals status, so the command prints the preview note instead.
4. **The first `gate-6a652a8` run went red** — the second structural test above. Fixed, re-gated as
   `gate-6a652a8.txt` (the red run was killed mid-way and is not kept).

Open risks:
- **No live GitHub write.** Offline only, as instructed: the approvals status body is GitHub's documented shape
  and the op table is tested, but the first real write is unproven. The 403 message added here is the thing that
  will make that first real attempt actionable.
- **A required status fails closed only while something keeps writing it.** Stop polling and both statuses go
  stale or missing, which blocks merges. Same posture as M10, now doubled.
- **Approval counts are read at evaluation time, once per round.** An approval landing mid-round is picked up in
  the next round, not the current one.
- **`observe: true` policies write no status**, so a repository that switches a rule to enforce has no history
  of what it would have said. That is the rule ("observe never blocks"); it is recorded here because it is a real
  operational consequence.
- **`error` is terminal for the head**, as in M10: it clears when the head is re-reviewed, not on its own.

Owner questions (for M12, not for this report's verdict):
1. **Description wording for approvals** is mine: `Approvals met · 2 of 2`, `Approvals needed · 1 of 2 (1 more
   required)`, `Approvals could not be evaluated · not a pass (…)`, `Approvals observed only · …`. Say the word
   and I will match a house style.
2. **Should `review-status --post` publish only when the repository has opted in?** Today the explicit `--post`
   is the only gate on that command, while `poll` also requires the opt-in. Two answers are defensible: the flag
   is the human's decision, or the repository setting is.
3. **M12 scope check** — agent approval adds an APPROVE path, never merge. The approver role is still
   `frozenset()` in the op table; that is the first thing M12 changes.

Plain-English summary:
- The dry-run message lied about what it stored. Fixed: it now prints the files it wrote.
- A 403 on a status write now says the token is missing "Commit statuses: write", instead of a raw GitHub string.
- Approval rules now get their own green/red marker, so a branch rule can require them.
- It is never green while someone still has to approve — that is asserted over ~150 combinations, and the check
  caught a real hole in my own first attempt.
- A review that is clear can be green while the approvals marker is red: two questions, two markers.
- Nothing publishes until you opt a repository in, and the approvals marker cannot be posted from numbers typed
  by hand.
- Approvals do not affect the review cache, proven: a new approval does not re-bill a review.
- Still unproven on real GitHub: no live write was made, as instructed.

## Leftovers

- **Scratch deleted as instructed:** `~/.hermes/cache/scratch/cs-m9/` and `~/.hermes/cache/scratch/cs-m10/` are
  gone (their evidence is committed under `docs/reports/evidence/M9/` and `M10/`). `~/.hermes/cache/scratch/cs-m11/`
  remains until you accept this report; it holds the gate logs, the export used for the probes, and drafts.
- `~/repos/.cs-m8-red/` from M8 is untouched and still present; it is not mine to delete silently.
- No extra git worktrees: `git worktree list` shows `main` and this one only.
- `origin/main` remains `09eb73497c8e8d36c2206b675cb175f32a01e5f7`; nothing was merged, tagged or force-pushed.
