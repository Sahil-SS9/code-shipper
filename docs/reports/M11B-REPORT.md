# M11b report

Verdict: READY FOR REVIEW

Commit: `3090de70aa39148f4bcccfd8007fd124138bb632` (phase head; seven commits plus this report)

Step 0 (Wave 2): HEAD at start `4a259f9647d117d892beb9ffe07474408db97211`; symbols found (greps quoted);
RED still red at start: **yes**, five cases, each failing on behaviour.

```
$ grep -rn "def merge" code_shipper/approvals/shared.py
110:def merge(central: Policy | None, local: Policy | None, *, repo: str = "") -> Merged:
$ grep -rn "def state_for\|def approvals_status_for" code_shipper/review/approvals_status.py
93:def state_for(check: ApprovalCheck) -> str | None:
111:def approvals_status_for(check: ApprovalCheck, *, observe: bool = False)
$ grep -rn "def approvals" code_shipper/hosts/github.py
367:    def approvals(self, repo: str, number: int) -> list[str]:
$ grep -rn "class Review" code_shipper/hosts/base.py
95:class Review:            # id, author, state, body — no commit_id
$ grep -rn "cs-hermes-home" --include=*.py tests
tests/test_phase5_host.py:32 / tests/test_phase5_plugin.py:263
```

| RED case | At `4a259f9` |
|---|---|
| A. repository opts in, no policy | `error` — a red X on every PR of a repository that has done nothing wrong |
| B. observe-only, rule blocks the PR | `failure` — enforcement from a rule that says it does not enforce |
| B′. observe-only, policy fails to parse | `error` — same |
| C. check with no head, satisfied | `success` — a status about no commit |
| D. two approvals on commit A, head is B | `host.approvals()` returns `['alice','bob']` |
| E. test debris | 194 dirs in `/tmp`, 49 in the scratch TMPDIR, ~4 KB each |

Evidence: `evidence/M11B/step0-red-ABC.txt`, `step0-red-D-stale-approvals.txt`, `step0-greps.txt`.

Invariants (Wave 2): `test_never_merges` + `test_check_role`, unmodified on HEAD:

```
$ git diff --stat 4a259f9 -- tests/test_never_merges.py tests/test_check_role.py
(no output)
$ python3.12 -m unittest tests.test_never_merges tests.test_check_role \
      tests.test_receipt_retention tests.test_agent_approval_confirm
Ran 104 tests in 0.213s
OK
```

## Commits

| Commit | Item | Gate |
|---|---|---|
| `1c849f2` | untrack `docs/build-plan.md` | PASS 8/8, 1745 × 3 |
| `cf0578c` | A — no policy is not a verdict | PASS 8/8, 1752 × 3 |
| `4ae9059` | B — observe never writes (proof) | PASS 8/8, 1757 × 3 |
| `27b3a3a` | C — a headless check cannot pass | PASS 8/8, 1762 × 3 |
| `c216462` | D — an approval counts only for its head | PASS 8/8, 1773 × 3 |
| `47b090f` | E — no more /tmp debris | PASS 8/8, 1778 × 3 |
| `3090de7` | release docs | PASS 8/8, 1787 × 3 |

Every gate ran `scripts/local-ci.sh` alone, one at a time; each is 8/8 with the full suite on 3.11, 3.12 and
3.13. `main` is untouched at `09eb73497c8e8d36c2206b675cb175f32a01e5f7`.

## Item 0 — the plan is not shippable

`docs/build-plan.md` was tracked and carried the build home and the private host. `test_publish_hygiene` only
passes because M8 scrubbed those strings out; the file changes every session, so it keeps earning that risk.
Untracked (`git rm --cached`, file untouched on disk) and ignored, and every reference now names where it lives:
README's docs table, `docs/HANDOFF.md` (three places), `docs/research/parity-matrix.md`. Historical reports that
mention it are left as written.

## Item 1 — no policy is not a verdict (A)

Three cases, not one: **no configuration at the base commit** → nothing written (poll says "no approvals policy
in this repository"); **a configuration that exists and declares no rules** → `error`; **anything unevaluable** →
`error`. `ApprovalCheck.policy_absent` carries the distinction from the evaluation to the mapping, which returns
no payload for it before any other rule applies.

## Item 2 — observe is total (B)

The rule change shipped inside `cf0578c`, because `state_for`'s ordering had to be rewritten once and both items
are that ordering; `4ae9059` is the proof. M11 gated observe behind `finished and not blocked`, which leaked
`failure` (blocked) and `error` (parse failure). Now observe returns nothing first and unconditionally, asserted
over a matrix, with the three leaking cases named as regressions and two controls proving enforcement still works
when observe is off.

## Item 3 — a headless check is never green (C)

`state_for` returns `error` when `head_sha` is empty, before anything else can make it green, and
`_publish_approvals` refuses to write and says "the evaluation names no head". The first version of this fix
published `error` with "Approvals met · 1 of 1" underneath; the description now agrees with the state and a test
asserts both phrases are absent.

## Item 4 — an approval counts only for its head (D)

`Review.commit_id` is parsed from GitHub's payload, and `approvals(repo, number, head)` returns
`Approvals(current, stale)`: the latest review per author **and** on the current head. Latest-review-wins stays
(intact, tested). Counting without a head raises — no fallback, and the two test doubles learned the argument
rather than production growing a tolerance.

Stale approvals are **shown**: `Facts.stale_approvals` reaches the status comment, which says "Also approved on
an earlier commit, not counted for this head: alice". The counts read "for this head" everywhere they appear.

## Item 5 — the test debris is gone (E)

Cause, not symptom: `hermes` starts a **detached child** to install catalog default plugins into any fresh home
(`hermes_cli.default_plugins.spawn_install`), and that child outlives the command. `addCleanup` deleted the home,
the child wrote `cache/left-core-default-plugins.failed` into the path it still held, and the directory came
back — 243 of them, each nearly empty, nothing noticed.

`security.allow_lazy_installs: false` in the throwaway home's own config is the supported refusal: `fetch_policy`
reads it and `spawn_install` returns before starting a child, while the CLI's own dependency sync still runs.
The env opt-out is **not** a substitute — measured: `HERMES_DISABLE_LAZY_INSTALLS=1` also blocks that sync and
the CLI then dies on `ModuleNotFoundError: ruamel`.

Both fixtures go through one `throwaway_home()` helper that writes the config and returns a remover which
verifies removal, retries briefly, and raises rather than leaking quietly. Existing debris removed (194 + 49).
After a full gate run: **0**.

## Item 6 — release docs

README gains the approvals section: the context, a table whose rows are asserted against the mapping the code
implements, both counting rules, the stale approvals it shows, and why `--post` refuses hand-typed counts.
ROADMAP gains the four M11b rules. `tests/test_readme_approvals_status.py` and three new assertions in
`tests/test_roadmap_wording.py` are the drift alarm.

## Deviations

1. **One commit for two items.** Observe's rule change is inside the A commit (`cf0578c`), with its proof in
   `4ae9059`. Both are the same `if` ordering in `state_for` and splitting the hunk would have meant writing the
   wrong order to make it separable. Named here rather than hidden.
2. **`Review.commit_id` and `Approvals` in `hosts/base.py`** — the brief said "the host layer", not which file.
   The dataclass and the protocol both live in `base.py`, matching how every other host type is declared.
3. **Two test doubles changed signature** (`tests/test_approvals_not_a_reviewer_input.py`,
   `tests/test_no_policy_is_not_a_verdict.py`) to take `head`. The alternative was production code falling back
   when a host cannot say which head it counts, which is the defect.
4. **Comment wording changed** in three places ("for this head" in the approved, needed and observe bodies). The
   counts are head-scoped now; leaving the old wording would have been the same lie in a smaller font.
5. **`docs/reports/M11-REPORT.md` is untouched** — it records what M11 shipped, and M11b supersedes parts of it
   in code. The supersession is here, not retro-edited there.

## Open risks

- **Still no live GitHub write.** Everything is offline. The `commit_id` parse is GitHub's documented field but
  has never seen a real payload here; the first live round will prove it.
- **A stale-approval round requires the head to match exactly.** A force-push back to an earlier commit restores
  approvals given on that commit. That is deliberate — the tree is the same tree — but worth knowing.
- **Poll re-reads reviews every round.** One more API call per PR per poll; well inside rate limits at current
  volumes, not measured at scale.
- **`error` remains terminal for the head**, as before: it clears on re-review, not on its own.
- **Observe-only policies therefore write no history.** A repository switching a rule to enforce has no record of
  what the status would have said. Consequence of the rule the brief asked for; recorded so it is not a surprise.

## Owner questions

1. **Stale approvals in the description as well as the comment?** Today the status description carries the counts
   ("1 of 2") and the stale names live in the comment. Putting "1 stale" in the description is one line — say
   the word.
2. **`review-status --post` and the opt-in.** Still the open question from M11: the explicit flag is the only gate
   on that command, while `poll` also requires the repository to have opted in. Two defensible answers.
3. **M12 scope check** — the approver role is still `frozenset()` in the op table; agent approval is the first
   thing M12 changes, and it stays approve-only with no merge path.

Plain-English summary:
- The build plan is no longer shipped with the repo. It was one edit away from failing the hygiene test.
- No approvals policy now means no red X on every pull request. A policy file with no rules in it still errors.
- A policy in observe mode now writes nothing at all — it used to leak a red or an error in two edge cases.
- A check that names no commit can no longer be green, and the words under it match the colour.
- An approval given three pushes ago no longer counts, and the status comment names it so the count makes sense.
- The test suite was leaving a nearly-empty directory in /tmp on every run: 243 of them. Cause found, fixed, all
  removed, and a full run now leaves none.
- The README finally documents the second status; a test now compares its table against the code so they cannot
  drift again.
- Still unproven on real GitHub: no live write was made, as instructed.

## Leftovers

- `~/.hermes/cache/scratch/cs-m11b/` holds the gate logs, the step-0 probes and the export used for the final
  probe; it stays until you accept this report.
- `~/.hermes/cache/scratch/cs-m11/` (M11) is still there for the same reason.
- No extra git worktrees: `git worktree list` shows `main` and this branch only.
- `~/.hermes/cache/scratch/cs-m11b/export-final/` is a `git archive` of `3090de7`, not a checkout.

## M11c addendum — release docs (owner handed the close-out to KENSEI)

Two M11b docs items were missed and are fixed here, docs and one test file only, no code:

- The build plan pointer named a file that does not exist. README, `docs/HANDOFF.md` and the parity matrix now
  say the plan is kept locally by the owner and name no path; the report template moved into `docs/HANDOFF.md`;
  its current-work line says Wave 2 is complete as v2 and v3 is not yet scheduled.
- `ROADMAP.md` names the release v2 (was v1.1), adds a "v3 — planned" section (agent approval, SARIF ingest,
  triage, one-click suggested fixes, live progress, measurements), README no longer describes agent approval as
  available (it is v3), tech-spec §4.2 states the approvals status as built (observe writes nothing), adds "did this PR switch something on?" as a
  Future idea, and the Approving non-goal now says not in v1 or v2, planned opt-in for v3. Merging is unchanged.
  `tests/test_roadmap_wording.py` follows the new headings and gains two assertions (no `v1.1`; v3 is planned
  and never merges; Merging stays a non-goal).

Owner answers to this report's questions: stale approvals stay in the comment only; `review-status --post`
stays flag-gated; M12 is v3 and the approver role stays `frozenset()`.

`grep -rn "handoffs/code-shipper/build-plan\|v1\.1" README.md ROADMAP.md docs/HANDOFF.md docs/research/` → no
output (exit 1). Gate: `scripts/local-ci.sh` RESULT: PASS (8 passed), 1789 tests OK (skipped=10) on each of
3.11/3.12/3.13, no `cs-hermes-home-*` left in /tmp afterwards.

Live proof (the open risk above, now closed): on `Sahil-SS9/code-shipper-sandbox` PR #31, whose base branch
carries a one-approval policy, a quick review then `review-status 31 --post` wrote and read back both statuses
on head `5e5feb4`: `code-shipper/review` success "Review clear · approvals still needed (0 of 1)" and
`code-shipper/approvals` failure "Approvals needed · 0 of 1 (1 more required)". The reviews API's `commit_id`
was also read from real payloads on PRs #1 and #25 and matched each review's commit.
