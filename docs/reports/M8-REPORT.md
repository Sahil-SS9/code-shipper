# M8 report — make the tests honest, then fix the live false-success defects

Verdict: **READY FOR REVIEW**
Commit: `8e1c53f4650c35b84df79f46f418f2fb76199607`
Report path: `docs/reports/M8-REPORT.md`

Step 0 (Wave 2): starting HEAD `4dfdd4a091af63fde92e5dab08359f4a4abf7c24`; symbols located by grep and
quoted in `docs/reports/evidence/M8/step0-premise.txt`; RED still red at the start — yes for all six items,
plus one the plan did not list: **the gate was already red on this branch before any M8 work**, because
`docs/build-plan.md` and `docs/HANDOFF.md` named the build home, which `tests/test_publish_hygiene.py`
refuses.

Invariants (Wave 2): `tests/test_never_merges.py` and `tests/test_check_role.py` are byte-identical to
`4dfdd4a` (`git diff 4dfdd4a --` empty for both) and pass on this head — `Ran 56 tests in 0.019s, OK`
(`evidence/M8/invariants-final.txt`).

## Commits

| # | Commit | What it fixes |
|---|---|---|
| 0 | `94d7704` | The red gate this phase inherited: tracked docs named the build home |
| 1 | `74ef383` | `run_tests.sh` returned success for a red suite; ran an unsupported interpreter |
| 2 | `544bfc6` | Container test refused the substring `.hermes` instead of credential locations |
| 3 | `976e5e4` | A cut-off diff cleared open findings |
| 4 | `63f65b8` | A silent verifier counted as a finished verification |
| 5 | `321449f` | Observe mode wrote a check for an unfinished review |
| 6 | `8e1c53f` | README/docstring statements that contradicted the code |

Suite size moved 1585 → 1617 (32 new tests; the README count is updated in each commit that adds tests,
because the suite enforces it).

## Gate items

### 0. The gate was already red (not in the plan's list) — VERIFIED

`local-ci.sh` at `4dfdd4a` could not pass: three interpreters failed on
`test_no_tracked_text_file_names_the_build_home_or_a_private_host`. Nothing in the plan's six items would
have fixed it, and a phase cannot quote a green gate over a pre-existing red one. Two tracked docs named
the build home; they now say `~/repos/code-shipper-wave-2`. Evidence: `evidence/M8/R1-run-tests.txt`
(the hygiene failure is visible there in the same run that proves item 1).

### 1. `scripts/run_tests.sh` hides failures — VERIFIED, `74ef383`

RED, quoted from the real script rather than a summary of it: a throwaway failing test injected into
`tests/`, the whole suite run for 303 s, and

```
Ran 1586 tests in 303.137s
FAILED (failures=2, skipped=10)
```

with the script exiting **0**. The cause was `... 2>&1 | tail -n 20` on every command, so `set -e` saw
`tail`'s status. Also plain `python3`, which is 3.14.9 here.

GREEN: pipelines removed; each command's own status is returned; the interpreter is validated against
3.11–3.13 and an unsupported one exits 2 with a message naming `CODE_SHIPPER_PYTHON` before any test runs.
Seven executable tests cover both, including one that builds a two-test tree and asserts a real red suite
produces a non-zero status. `Ran 7 tests in 0.163s, OK`; the refusal measured directly as exit 2.
Evidence: `R1-tests-before.txt`, `R1-tests-after.txt`, `R1-run-tests.txt`.

### 2. `test_no_credential_store_or_docker_socket_mount` fails under any `.hermes` path — VERIFIED, `544bfc6`

RED, from a copy at `~/.hermes-m8-red`:

```
AssertionError: '.hermes' unexpectedly found in 'docker --context rootless run ... --mount type=bind,
src=~/.hermes-m8-red/.staging/test-spec-syk4gx24/source,dst=/source,readonly ...'
Ran 23 tests
FAILED (failures=1)
```

The whole-argv substring check could not tell the checkout's own path from a credential store. The test now
asks `contain/spec.py`'s `credential_location()` about each bind mount's `src` and `dst`; the raw
`docker.sock`, `/var/run` and `dbus` checks are unchanged. Controls added: a real `.hermes/auth` source is
still refused, and an ordinary run directory under a path containing `.hermes` is accepted (26 tests).
Evidence: `R2-container-under-dot-hermes.txt`, `R2-tests-dot-hermes.txt`.

### 3. A cut-off diff clears open findings — VERIFIED, `976e5e4`

RED (`Ran 5 tests, FAILED (failures=2, errors=1)`):

```
AssertionError: 0 != 1 : a pass whose diff was cut off before this file cleared its finding anyway
Lists differ: ['wide.py', 'end.py'] != ['wide.py']
```

GREEN: `diff_text_with_coverage()` renders the prompt text and reports which files reached it, measuring
each block after `neutralise()` so the escaping (which runs before the frame's own limit) cannot cut a file
the claim already counted. A rename covers both `path` and `old_path`. `service.py` passes only
`covered_paths` to `state.advance()`, and the coverage summary lists truncated files instead of counting
them reviewed. The control is in the tests: a pass that read the file and no longer reports the finding
still clears it. `Ran 5 tests in 0.066s, OK`; siblings `Ran 229 tests, OK`.
Evidence: `R3-tests-before.txt`, `R3-tests-after.txt`, `R3-siblings.txt`.

### 4. A silent verifier counts as finished — VERIFIED, `63f65b8`

RED: the test module failed to import, because `unverdicted` did not exist yet
(`ImportError: cannot import name 'unverdicted'`, `R4-tests-before.txt`). That is an import-level RED, not
an assertion-level one; the behavioural RED is the probe at the start head, which is the same defect
measured through the product:

```
"p2_missing_verdict": {"raw": 3, "confirmed": 0, "complete": true, "errors": []}
```

GREEN: `unverdicted()` returns the findings the verifier said nothing about. They are still never posted —
only `confirmed` reaches the comment — but they are recorded on the outcome as `unresolved_findings`, the
run becomes incomplete, and the CLI exits 3 (distinct from 2, "the review errored", and 0, "clean").
`unsure` and `refuted` are decisions and behave exactly as before: finding dropped, run complete.
`Ran 10 tests in 0.018s, OK`. On this head the probe reports `complete: false` for the same case.
Evidence: `R4-tests-before.txt`, `R4-tests-after.txt`, `probe-on-4dfdd4a.txt`, `probe-on-8e1c53f.txt`.

### 5. Observe mode writes a check when unfinished — VERIFIED, `321449f`

RED (`Ran 7 tests, FAILED (failures=5, errors=2)`):

```
FAIL: test_an_unfinished_observe_review_produces_no_conclusion
  self.assertIsNone(conclusion_for("observe", complete=False), ...)
```

`conclusion_for` tested `complete` before the no-check states, which undid the rule `check.py`'s own
docstring states. GREEN: the state is validated against `STATE_CONCLUSIONS`, then no-check states return
`None`, then an unfinished review is `action_required`. Order note: the mapping is consulted *first*, so an
unmapped state is refused rather than being quietly answered as `action_required` on an incomplete run —
that is how a new state slips in without anyone deciding what it means. Invariant tests untouched and
green (`Ran 145 tests, OK`). Evidence: `R5-tests-before.txt`, `R5-tests-after.txt`.

### 6. README/docstring truths — VERIFIED, `8e1c53f`

Docs only, three false statements, each verified against the code first:

- The walkthrough called `watch` the posting path for a review. `_post_review` is called only from `poll`'s
  `on_new_head`; `watch` fixes and posts only its needs-you comment. The walkthrough now shows `poll`,
  states that its first round is a baseline that posts nothing, and the *Surfaces* paragraph says the same.
- It said to `export GITHUB_TOKEN`. Nothing reads that name — the only variable is
  `CODE_SHIPPER_GITHUB_TOKEN` — so following the walkthrough gave "no GitHub token found" and exit 2.
- `cmd_review`'s docstring said `--dry-run` needs no token. It does: a review reads the pull request either
  way.

`test_readme_walkthrough`'s dry-run-before-posting check now names `poll`, because the command it named was
the wrong one; the property it protects is unchanged, and the walkthrough stayed inside its length cap
(`Ran 13 tests in 0.348s, OK`). Evidence: `R6-readme.txt`.

## Existing tests whose expected exit code changed

**None.** No pre-existing test pinned a status this phase moves: the suite passes on this head, and the two
engine tests that touch the empty-verdict path (`test_a_refuted_finding_is_not_reported`,
`test_a_review_with_no_findings_is_complete`) answer with a real verdict id or raise no findings, so neither
asserted the old behaviour. The change is visible in production instead: a run whose verification pass
leaves any finding unjudged now exits 3 where it exited 0. One test *expectation* did change, and it is
named in its own commit: `test_readme_walkthrough.test_dry_run_comes_before_posting` looked for
`code_shipper.cli watch`, which was the wrong command to protect that property with.

## Probe on this head

Same probe, same machine, Python 3.12, run from a `git archive` with no `.git`, no network, no tokens.
Before at `4dfdd4a`, after at `8e1c53f`:

| Probe | At `4dfdd4a` | At `8e1c53f` |
|---|---|---|
| P2 silent verifier | `complete: true`, exit 0 | **`complete: false`** (exit 3) |
| P3 truncation | open important 1 → **0** | open important 1 → **1** |
| extra: observe unfinished | `action_required` | **`null`** (no check) |
| P1 cache depth | quick answer satisfies a deep request | unchanged — **M9** |
| P4 `write_check` | 2 POSTs, no update | unchanged — **M10** |

The probe was run three times: at the start head, at the code head `8e1c53f`, and once more in the tree
that became this report's commit. The last two are identical, as they should be — only this file and the
evidence directory changed. Raw output: `evidence/M8/probe-on-4dfdd4a.txt`,
`evidence/M8/probe-on-8e1c53f.txt`, `evidence/M8/probe-on-final-tree.txt`.

## Per-commit gate (`scripts/local-ci.sh`, three interpreters)

Every commit was gated with `scripts/local-ci.sh` — syntax on 3.11/3.12/3.13, the whole suite on each of
the three, imports, and the seal — run **one at a time**. Runs that overlapped each other failed in
`tests/test_phase5_host` on a different interpreter each time; the same commits pass alone, which is quoted
below as the real result and named as a risk above.

| Commit | Suite | Result | Tests per interpreter | Evidence |
|---|---|---|---|---|
| `94d7704` | 1585 | **PASS** (8 passed) | 1585 / 1585 / 1585 | `evidence/M8/gate-94d7704.txt` |
| `74ef383` | 1592 | **PASS** (8 passed) | 1592 / 1592 / 1592 | `evidence/M8/gate-74ef383.txt` |
| `544bfc6` | 1595 | **PASS** (8 passed) | 1595 / 1595 / 1595 | `evidence/M8/gate-544bfc6.txt` |
| `976e5e4` | 1600 | **PASS** (8 passed) | 1600 / 1600 / 1600 | `evidence/M8/gate-976e5e4.txt` |
| `63f65b8` | 1610 | **PASS** (8 passed) | 1610 / 1610 / 1610 | `evidence/M8/gate-63f65b8.txt` |
| `321449f` | 1617 | **PASS** (8 passed) | 1617 / 1617 / 1617 | `evidence/M8/gate-321449f.txt` |
| `8e1c53f` (code head) | 1617 | **PASS** (8 passed) | 1617 / 1617 / 1617 | `evidence/M8/gate-8e1c53f.txt` |

All three interpreters report `OK (skipped=10)` in every run. The report commit that follows this one adds
only this file and the evidence directory, so the code under gate is the code in `8e1c53f`.

## Deviations from the plan text

1. **An extra commit for a pre-existing red gate.** The plan's six items would leave the branch red; the
   docs that named the build home had to move first, or no commit after it could quote a green gate.
2. **Truncation does not make the run incomplete in this phase.** The plan's item 3 wording ("incomplete for
   the files it did not show") is satisfied as *coverage* truth — the files are named as truncated, and a
   truncated pass cannot clear their findings. Turning truncated coverage into a non-clear published
   decision is M9's gate function ("incomplete, unresolved or truncated → incomplete"), so the exit code is
   unchanged here. Flagged under open risks.
3. **One extra ordering rule in `conclusion_for`** (validate the state first), described under item 5.
4. **A third docs falsehood fixed** (`export GITHUB_TOKEN`), beyond the two the plan names.
5. **The wave plan was already folded into `docs/build-plan.md`** in `b47b67f` before this session, so the
   "first commit folds the plan" instruction had nothing to do.

## Open risks

- **Truncated diff still exits 0.** Nothing is wrongly cleared and nothing is wrongly reported as reviewed,
  but a run that could not show a file still reports itself complete. M9's gate function must turn that into
  a non-clear decision; until then a reader of the exit code alone would not know.
- **P1 (cache depth) and P4 (two `write_check` POSTs) still reproduce** on this head, by design (M9, M10).
  Quoted above so this phase is not read as having fixed them.
- **`run_tests.sh` now refuses Python 3.14.** On a machine whose only `python3` is 3.14 the script exits 2
  and the operator must set `CODE_SHIPPER_PYTHON` or use `local-ci.sh`. That is deliberate — a 3.14 result
  is not gate evidence here — but it is a new way to be stopped.
- **`test_phase5_host` is contention-sensitive.** It installs the plugin into a throwaway home and drives
  the host CLI; when two `local-ci.sh` runs overlapped, it failed on a rotating interpreter (3.11 in one
  run, 3.12 and 3.13 in another) while the same module passed in a run done alone. Every gate quoted in
  the table was run serially, one at a time. Not a defect in this phase's code, but it makes parallel gating
  untrustworthy and is worth a lane rule.
- **The walkthrough has no "post this review now" command.** A reader is told the review appears on the
  next push. That is the truth about `poll`; adding an on-demand post is a feature, not a docs fix.

## Owner questions

1. Should a docs-only commit run the full suite? The fold commit `b47b67f` was never gated, and it carried
   the red that this phase had to fix first. One line in `HANDOFF.md` would settle it.
2. Do you want truncated coverage to make the run incomplete *now* (a two-line change, exit 3) rather than
   waiting for M9's gate function? I left it to M9 because the plan assigns the mapping there, and doing it
   in both places would put the same decision in two modules.

## Plain-English summary

- The product could report **clear** about code it never read, and could call a review **finished** when the
  checker had answered nothing at all. Both are fixed; both now say "incomplete" instead.
- The test script that was supposed to catch this was itself lying: it printed `FAILED` and returned
  success. It also ran a Python version this project does not support. Fixed, and there are tests that run
  a real red suite to prove it.
- An open bug is no longer closed by a pass that never saw the file, and the summary now names the files it
  could not show instead of counting them reviewed.
- Observe mode no longer writes a check for an unfinished review.
- The README told people to post reviews with the wrong command and the wrong token variable. Fixed.
- Two defects from the review are deliberately left for their own phases: the cache serving a quick answer
  to a deep request (M9) and the duplicate check-run write (M10).
- Nothing was pushed, merged, tagged or installed; `main` is untouched. Six commits on `feature/wave-2`,
  waiting for your GO.
