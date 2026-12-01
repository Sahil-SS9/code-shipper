# M9 report — Revision-bound review decision

**Verdict: READY FOR REVIEW.**
Branch `feature/wave-2`, pushed. Phase start `4d1a53c` → head `a8361af`. Four commits, each gated alone.

The phase did two things. It closed the M8 follow-up the master review left open — a cut-off review still
called itself clean — and it built M9's own deliverable: a decision that belongs to a revision, a gate
that turns that decision into a state, and a cache that cannot answer a deeper question than it was asked.

## What changed

| Commit | What it does |
|---|---|
| `b276955` | A cut-off diff makes the run **incomplete**, not clean (M8 follow-up) |
| `ce6a564` | A cache hit must answer the question that was asked, not just name the head (item 3) |
| `e19792b` | One decision record per revision, written by the run that made it (item 1) |
| `a8361af` | The gate: unfinished work can never be `clear` (item 2) |

### M8 follow-up — `b276955`

Measured at `4d1a53c`: a pull request too large for one prompt reported `complete=True` and exited 0 — the
README's word for clean — over files no lens had seen. M8 had stopped that pass *clearing findings* and
made the coverage summary name the truncated files, but the run still called itself finished.

Now any truncated file sets `complete=False` and adds an error naming how many files were not shown, so the
reason travels with every surface that prints errors. Truncation also outranks the error code in
`_review_exit_code`, because a cut-off review is retryable work and not a broken tool: it exits **3**, not
2. `truncated_paths` now carries `patch.path`, as `covered_paths` does, so "which files did this run not
look at?" is answerable by comparing two lists instead of reading `old -> new` strings.

**Exit codes in the README stay true.** No documented code changed meaning. Every existing test keeps its
expected exit code. Two things in the tree did have to move, both named here because the brief asked for
it:

- `tests/test_wiring_fixes.py::ReviewExitCodeContractTests` — its duck-typed outcome stand-in was
  narrower than the real `ReviewOutcome` and raised `AttributeError` on the new field. The stub now mirrors
  the real type and gains one test: a truncated run carrying an error exits 3, not 2.
- `tests/test_readme_walkthrough.py::test_the_test_count_is_current` — the count is a claim about the
  suite, so it moves with every commit that adds tests: 1617 → 1624 → 1631 → 1640 → 1652.

**Owner decision it creates:** very large pull requests now come back as *review unfinished*, not clean.
That is the honest answer, and it is visible in the README.

### Item 1 — the decision record (`e19792b`)

`review/decision.py`. `DecisionStore` writes one record per `(repo, pr)` atomically under the state
directory. A record carries:

- the revision and its base, as the host reported them;
- requested vs achieved level;
- every path covered, skipped by the path filter, and truncated;
- one row per finding — `confirmed` / `dropped` / `unresolved` — with whether it was posted;
- open findings, with pre-existing counted apart from change-introduced;
- completion, the errors verbatim, whether the run ran out of time, whether the answer came from cache,
  and whether it was incremental.

`build()` is pure and takes the clock, so the record is a reproducible function of the run. Two supporting
changes were needed to make it **true** rather than plausible, and both are in the same commit:

- the engine keeps `confirmed_findings`, not just a count and a posting plan, because `plan.to_post` is
  what the comment shows while the record must say what the review believed — including pre-existing notes
  and anything past the inline cap;
- `advance()` is handed every confirmed finding for the same reason. A pre-existing note the comment omits
  was vanishing from state entirely, so "open findings, pre-existing apart" could only ever have read zero.

Two limits, stated in the module rather than papered over: a dropped finding is recorded by severity, path
and title but not body (it is untrusted output already judged not worth acting on), and `timed_out` is read
from our own adapters' timeout wording, with the raw errors carried alongside so nothing is lost by the
guess.

### Item 2 — the gate (`a8361af`)

`publish_state(decision, observe=False)`, pure, returning a state `review/check.py` already speaks:

- truncated, unresolved, out of time, or self-reported incomplete → `incomplete` (conclusion
  `action_required`);
- complete with a confirmed important finding → `findings` (`failure`);
- complete with nothing to act on → **`clear`** (`success`);
- observe → `observe` (no check at all), checked first so no future reordering can make an observe run
  publish.

Truncation outranks a confirmed finding: both are true, and `incomplete` is the one that cannot be mistaken
for a settled result. `clear` is a new state in `STATE_CONCLUSIONS` rather than a reuse of
`approvals-satisfied`, which asserts something about human approvals a review knows nothing about. The
mapping test is the plan's named RED: `conclusion_for("clear", complete=True)` was refused as an unknown
state before this commit, and an unlisted state is still refused rather than defaulting green.

The gate has a caller now: the record carries `published_state`. Observe is applied at publication, where
the per-repository setting belongs — M10's job.

### Item 3 — the cache (`ce6a564`)

The key was `(repo, head_sha)`. A head SHA says which tree this is; it says nothing about what was asked
about it. Entries now record `level`, `scope` and a `policy_revision`, and `match()` serves one only when
all three agree:

- **level** — quick, standard, deep;
- **scope** — `full`, or `incremental:<since-sha>`; a full review of H and an incremental review of H read
  different code;
- **policy revision** — a digest of every input that changes what a lens is asked without changing the
  tree: volume profile, intent, repository rules, bot claims, memory mode, and the reviewed path set.

The lookup moved below the path filter and the ancestry guard, because scope is part of the question and
neither step costs a model call. An entry that recorded none of them — older, or written by a caller with
no opinion — never matches. One entry per head is kept rather than one per (head, level), because `get()`
is what the surfaces use to render a head's findings without a token and must stay unambiguous; a mismatch
costs one more review, which is the price this correctness is allowed to charge.

## Evidence

All of it in `docs/reports/evidence/M9/`, absolute paths reduced to `~`.

**RED first, through the existing path.** The M8 lesson was that a RED which only fails on a missing
import proves nothing, so each item's RED is a wrong *result*:

- truncation (`F1-truncation-before.txt`): `complete=True`, exit 0 for a diff with `end.py` cut off —
  five failing assertions in `Ran 5 tests`;
- cache (`C-cache-before.txt`): a `deep` request answered from a `quick` entry — four failures on
  `assertFalse(second.cached)` and two errors for the API that did not exist yet;
- decision record (`D1-decision-before.txt`): a real run, then `record exists: False`;
- gate (`G-gate-before.txt`): `clear -> refused: unknown_state`.

**Probe before and after** (`probe-on-a8361af.json`, run against the head from a `git archive` export):

| Probe | At `4d1a53c` | At `a8361af` |
|---|---|---|
| P1 cache depth | `cached=true`, `reported_level=quick`, `new_calls=0` | `cached=false`, `reported_level=deep`, `new_calls=6` |
| P2 missing verdict | `complete=true` | `complete=false` (unchanged from M8) |
| P3 truncation | `open_important_after=0`, `second_pass_complete=true` | `open_important_after=1`, `second_pass_complete=false` |
| Extra: observe incomplete | `"action_required"` | `null` (unchanged from M8) |
| P4 write-check update | 2 POSTs | 2 POSTs — **unchanged, M10 scope** |

**Invariants.** `test_never_merges`, `test_check_role`, `test_receipt_retention`,
`test_agent_approval_confirm`: `Ran 104 tests ... OK`, identical to the baseline, and both files are
byte-identical to `4d1a53c` (`git diff --stat` empty).

**Gate, per commit, run alone** (`scripts/local-ci.sh`, serial — concurrent runs collide in
`tests/test_phase5_host`, which installs into a throwaway home):

| Commit | Result | Tests per interpreter |
|---|---|---|
| `b276955` | PASS 8/8, exit 0 | 1624 on 3.11, 3.12, 3.13 |
| `ce6a564` | PASS 8/8, exit 0 | 1631 on 3.11, 3.12, 3.13 (after the count fix below) |
| `e19792b` | PASS 8/8, exit 0 | 1640 on 3.11, 3.12, 3.13 |
| `a8361af` | PASS 8/8, exit 0 | 1652 on 3.11, 3.12, 3.13 |

The `ce6a564` gate was red on its first run — `tests/test_readme_walkthrough` caught the README still
saying 1624 when the suite had 1631 tests. That is the check doing its job; the count was fixed and the
gate re-run, and the passing log is the one kept.

## Deviations and honest limits

- **Two supporting changes beyond the record itself** (engine `confirmed_findings`; `advance()` receiving
  all confirmed findings). Without them the record's pre-existing count would have been a permanently
  zero field — a lie by construction. Both are inside item 1's commit.
- **A dropped finding has no body in the record.** Deliberate; see above.
- **`timed_out` is a guess about our own error strings.** The raw errors are recorded so the guess is
  auditable.
- **`DecisionStore` writes atomically, `ReviewCache` does not.** That asymmetry is intentional and
  documented at the cache: a torn cache entry is a miss and costs one review, while a torn decision is a
  wrong statement about a revision.
- **The gate's `clear` state is not yet a projection state.** `surfaces/projection.py` does not emit it;
  M10 decides what gets published and where.
- **P4 (write-check updates rather than creates) is untouched.** It is M10's, as the plan says.

## Owner decisions this leaves open

1. **Unfinished reviews publish as what?** The gate returns `incomplete`, whose existing conclusion is
   `action_required`. Your earlier decision was "show unfinished reviews as errors" — M10 maps the state
   to a commit status, so `error` belongs there rather than here. Confirm the mapping at M10 and I will
   keep the gate's vocabulary unchanged.
2. **Very large pull requests now exit 3 instead of 0.** Accepted as the honest answer; if you would rather
   they exit 0 with a visible warning, say so and it is a one-line change in the opposite direction — but
   the README would then have to explain why "clean" can mean "not read".
3. **Cache scope beyond level and policy.** The digest covers profile, intent, repository rules, claims,
   memory mode and the reviewed paths. If a future phase adds an input that changes a prompt, that field
   must be added to `policy_revision` or the cache will serve an answer to a question it was not asked.

## Not started

M10 (publish the decision as a commit status). No M10 code, tests or commits exist. The branch is pushed;
`main` is untouched at `09eb734`.
