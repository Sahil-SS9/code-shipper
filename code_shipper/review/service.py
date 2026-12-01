"""The review a caller actually runs: filters, cache, incremental scope, profile, cap, state.

Everything the honesty pack built is wired here, because a component that is tested but never called
is not a feature. The order is deliberate:

1. **Cap and pause** — before any model call, so a capped PR costs nothing.
2. **Cache** — keyed on the head, so the same head twice is one review and zero second calls.
3. **Path filters** — lockfiles and generated output are skipped and *named*, so "no findings" cannot
   quietly mean "nothing was read".
4. **Incremental scope** — only files touched since the last completed review.
5. The lens run, filters already applied.
6. **State advance** — only on a complete review, and the union rule keeps unfixed important findings
   alive across pushes.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Callable

from ..hosts.base import Diff
from .cache import ReviewCache, policy_revision
from .decision import Decision, DecisionStore, build, publish_state
from .engine import ReviewOutcome, review as run_review
from .filters import PathFilter, summarise_skipped
from .incremental import Scoped, restrict
from .state import ReviewState, ReviewStore, advance, pause

# Volume profiles (D10). Orthogonal to depth: a quiet deep review and an assertive quick review are
# both meaningful, and neither changes whether verification runs.
PROFILES: dict[str, dict[str, bool]] = {
    "quiet": {"post_nits": False, "raise_bar": False},
    "standard": {"post_nits": True, "raise_bar": False},
    "assertive": {"post_nits": True, "raise_bar": True},
}


@dataclass
class ReviewRequest:
    repo: str
    pr: int
    head_sha: str
    # The base the change is measured against, as the host reported it. Defaulted because a local review
    # of a working tree has no base SHA; the decision record carries it verbatim, empty or not, rather than
    # inventing one.
    base_sha: str = ""
    diff: Diff = field(default_factory=Diff)
    since_diff: Diff | None = None
    # D5: what the host says about the relationship between last_reviewed_head and this head. Either
    # the compare payload ({"status", "files"}) or just the status string. Absent means "unknown", and
    # unknown ancestry is treated as a fallback to a full review rather than assumed safe.
    compare: dict[str, Any] | None = None
    compare_status: str | None = None
    level: str = "standard"
    profile: str = "standard"
    # As GitHub reported it. Stored with the state so a board can show a real title without needing a
    # token or a network call at render time. Defaulted, and placed with the other defaults, because a
    # field with a default cannot precede one without.
    title: str = ""
    trigger: str = "manual"
    intent: str = ""
    log_tail: str = ""
    workdir: Any = None
    env: dict[str, str] | None = None
    budget: Any = None
    # Phase 4b. All off by default: risk is advisory, detection is opt-in, memory is shadow.
    risk_score: bool = True
    effort_detection: bool = False
    memory_mode: str = "shadow"
    # Where lessons live. Defaulted to None, and review() treats None as "no memory": a caller that has
    # not opted in must be byte-identical to a run before memory was wired.
    lessons_dir: Any = None
    # N3: the repository's review rules, already read at the default branch by the caller.
    repo_rules: str = ""
    rules_sources: list[str] = field(default_factory=list)
    # N6: comments from bots the user named with --trust-bot, as claims to check.
    claims: str = ""
    commit_message: str = ""
    lines_changed: int = 0
    touches_tests: bool | None = None


@dataclass
class ReviewResult:
    outcome: ReviewOutcome
    state: ReviewState
    cached: bool = False
    paused: bool = False
    pause_reason: str = ""
    incremental: bool = False
    scope: Scoped | None = None
    ignored_files: tuple[str, ...] = ()
    ignored_summary: str = ""
    model_calls: int = 0
    profile: str = "standard"
    coverage: dict[str, Any] = field(default_factory=dict)
    union_important: tuple[str, ...] = ()
    guard_note: str = ""
    risk: dict[str, Any] = field(default_factory=dict)
    effort: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        payload = self.outcome.as_dict()
        payload.update(
            {
                "cached": self.cached,
                "paused": self.paused,
                "pause_reason": self.pause_reason,
                "incremental": self.incremental,
                "profile": self.profile,
                "ignored_files": list(self.ignored_files),
                "ignored_summary": self.ignored_summary,
                "model_calls": self.model_calls,
                "coverage": self.coverage,
                "union_important": list(self.union_important),
                "guard_note": self.guard_note,
                "risk": dict(self.risk),
                "effort": dict(self.effort),
            }
        )
        if self.scope is not None:
            payload["scope"] = {
                "included": list(self.scope.included),
                "excluded": list(self.scope.excluded),
                "since": self.scope.since,
                "summary": self.scope.summary(),
            }
        return payload


def _coverage(diff: Diff, ignored: list[str], findings: list[Any], *,
              covered: tuple[str, ...] | None = None,
              truncated: tuple[str, ...] = ()) -> dict[str, Any]:
    """What was looked at, per file, and what it produced (C9).

    A file with no findings is a statement worth making explicitly: it is what separates "reviewed and
    clean" from "never opened". So `covered` is what the lens prompt actually carried, and a file past
    the diff cut is listed as truncated rather than counted as reviewed — otherwise this summary makes
    the same false claim the state used to.
    """
    with_findings = {getattr(f, "path", "") for f in findings}
    all_files = [patch.path for patch in diff.files]
    files = all_files if covered is None else [path for path in all_files if path in set(covered)]
    return {
        "files_reviewed": len(files),
        "files_with_findings": len([f for f in files if f in with_findings]),
        "files_clean": len([f for f in files if f not in with_findings]),
        "files_ignored": len(ignored),
        "files_truncated": len(truncated),
        "reviewed": files,
        "clean": [f for f in files if f not in with_findings],
        "truncated": list(truncated),
    }


def _write_decision(result: ReviewResult, request: ReviewRequest,
                    store: ReviewStore | None,
                    *, cached: dict | None = None, decision: Decision | None = None) -> None:
    """M9: one record per revision, written by the run that made it.

    A caller with no store has nowhere to write one, and a review must never fail because a record could
    not be written — the same rule the state store follows. The failure is named in the outcome rather
    than swallowed, so a run that lost its record says so.

    ``cached`` is the decision fragment stored with the cache entry. Its findings are what the cached
    review concluded; the open counts are re-read from state, because those belong to the pull request now
    rather than to the run that first found them. An entry written before the fragment existed has none, and
    the record falls back to this run's (empty) outcome — the gate still refuses `clear` while anything is
    open, so the fallback is imprecise rather than unsafe.
    """
    if store is None:
        return
    decision = decision if decision is not None else build(result, request)
    if cached:
        carried = Decision.from_dict(cached)
        decision = replace(
            carried,
            # This run's facts, not the cached run's.
            requested_level=request.level,
            head_sha=request.head_sha,
            base_sha=str(getattr(request, "base_sha", "") or ""),
            open_important=decision.open_important,
            open_pre_existing=decision.open_pre_existing,
            cached=True,
            created_at=decision.created_at,
        )
        if decision.complete and not decision.truncated and not decision.timed_out:
            decision = _with_open_rows(decision, result)
        decision = replace(decision, published_state=publish_state(decision))
    try:
        DecisionStore(store.base).save(decision)
    except OSError as exc:  # noqa: BLE001 - a lost record is not a failed review
        result.outcome.errors.append(f"decision record not written: {exc}")


def _with_open_rows(decision: Decision, result: ReviewResult) -> Decision:
    """Add rows for findings still open on the PR that the carried record does not mention.

    The cached fragment is about the review, not the pull request: a finding confirmed on an earlier head
    is absent from it, and the record must still show what is open.
    """
    known = {row.get("fingerprint", "") for row in decision.findings}
    rows = list(decision.findings)
    for key, stored in (getattr(result.state, "open_all", {}) or {}).items():
        identity = str(key or "")
        if not identity or identity in known:
            continue
        rows.append({
            "path": str((stored or {}).get("path", "")),
            "line": int((stored or {}).get("line", 0) or 0),
            "severity": str((stored or {}).get("severity", "")),
            "title": str((stored or {}).get("title", "")),
            "outcome": "confirmed", "posted": False, "open": True, "fingerprint": identity,
        })
    return replace(decision, findings=tuple(rows))


def run(
    request: ReviewRequest,
    *,
    harness: Any,
    store: ReviewStore | None = None,
    cache: ReviewCache | None = None,
    path_filter: PathFilter | None = None,
    max_reviews_per_pr: int = 20,
    clock: Callable[[], float] | None = None,
) -> ReviewResult:
    """One review, with every component wired in the order the docstring gives."""
    path_filter = path_filter or PathFilter()
    state = store.load(request.repo, request.pr) if store is not None else ReviewState(
        repo=request.repo, pr=request.pr
    )
    profile = request.profile if request.profile in PROFILES else "standard"

    if state.paused:
        return ReviewResult(
            outcome=ReviewOutcome(level=request.level, complete=False,
                                  errors=[f"paused: {state.pause_reason}"]),
            state=state,
            paused=True,
            pause_reason=state.pause_reason,
            profile=profile,
        )

    # The cap is checked before any model call: a capped PR must cost nothing.
    if state.reviews >= max_reviews_per_pr:
        reason = (
            f"review cap reached: {state.reviews} of {max_reviews_per_pr} reviews on this PR. "
            "Push a fix or raise the cap to continue."
        )
        state = pause(state, reason)
        if store is not None:
            store.save(state)
        return ReviewResult(
            outcome=ReviewOutcome(level=request.level, complete=False, errors=[reason]),
            state=state,
            paused=True,
            pause_reason=reason,
            profile=profile,
        )

    # Path filters: skip lockfiles and generated output, and name what was skipped.
    reviewed_paths, ignored = path_filter.partition([p.path for p in request.diff.files])
    kept = tuple(p for p in request.diff.files if p.path in set(reviewed_paths))
    diff = Diff(files=kept)

    # The cache is asked *after* the scope is known, because a full review of a head and an incremental
    # review of the same head read different code. Asking before it existed is what let a `deep` request be
    # answered from a `quick` entry (measured at 4d1a53c) — the key was the head SHA, which says which tree
    # this is and nothing about what was asked. Neither the path filter nor the ancestry check costs a model
    # call, so moving the lookup below them costs nothing.
    # Incremental scope: only the files touched since the last completed review.
    #
    # D5 guard first. Incremental review assumes the new head descends from the last reviewed one; a
    # force-push, a rebase or a base change breaks that, and the input still *looks* valid. Both of the
    # cases below used to be trusted: a replaced history was diffed as if it were a continuation, and an
    # empty comparison returned a "complete" result with no lenses run — the most reassuring possible
    # output for a tree nothing had looked at. Now either case falls back to a full review, and the
    # body says so.
    scope: Scoped | None = None
    incremental = False
    guard = None
    if request.since_diff is not None and state.is_incremental(request.head_sha):
        from . import ancestry

        compare_payload = None
        if request.compare is not None:
            compare_payload = request.compare
        elif request.compare_status is not None:
            compare_payload = {"status": request.compare_status,
                               "files": list(request.diff.files)}
        else:
            compare_payload = {"status": "", "files": None}

        guard = ancestry.check(
            last_reviewed_head=state.last_reviewed_head,
            new_head=request.head_sha,
            compare=compare_payload,
        )
        if guard.fell_back:
            # Deliberately no `scope`: a full review of the whole diff, with the reason in the body.
            incremental = False
        else:
            scope = restrict(diff, request.since_diff, since_sha=state.last_reviewed_head,
                             to_sha=request.head_sha)
            if scope.empty:
                # Head moved, nothing scoped to review: treated as a full review, never as "nothing
                # to do". An empty incremental pass is not evidence that the tree is unchanged.
                guard = ancestry.GuardResult(
                    False, ancestry.EMPTY_WITH_MOVED_HEAD,
                    "the incremental scope covered no files",
                )
                scope = None
                incremental = False
            else:
                diff = scope.diff
                incremental = True

    # What was asked, and of what: the level, the scope that was resolved above, and a digest of every
    # prompt-affecting input. A hit needs all three to match, so a deeper request is reviewed rather than
    # answered from a shallower entry.
    scope_key = f"incremental:{state.last_reviewed_head}" if incremental else "full"
    policy = policy_revision(
        profile=profile, intent=request.intent, repo_rules=request.repo_rules,
        claims=request.claims, memory_mode=request.memory_mode,
        paths=tuple(p.path for p in diff.files),
    )
    if cache is not None:
        hit = cache.match(request.repo, request.head_sha, level=request.level, scope=scope_key,
                          policy_revision=policy)
        if hit is not None:
            cached_review = hit.get("review") or {}
            outcome = ReviewOutcome(
                level=cached_review.get("level", request.level),
                lenses_run=list(cached_review.get("lenses_run") or []),
                raw_findings=cached_review.get("raw_findings", 0),
                confirmed=cached_review.get("confirmed", 0),
                dropped_unverified=cached_review.get("dropped_unverified", 0),
                complete=cached_review.get("complete", True),
                errors=list(cached_review.get("errors") or []),
            )
            result = ReviewResult(
                outcome=outcome, state=state, cached=True, profile=profile,
                union_important=tuple(sorted(state.important_fingerprints())),
            )
            # A cached answer is still this revision's decision, and a publisher reads the record, not the
            # cache. It says `cached: true` rather than pretending to be a fresh run, and it keeps the
            # findings the cached review reported — a record built from an empty outcome published `clear`
            # over an open important finding (measured at 78f83bc).
            _write_decision(result, request, store, cached=hit.get("decision") or None)
            return result

    outcome = run_review(
        diff=diff,
        harness=harness,
        level=request.level,
        workdir=request.workdir,
        env=request.env,
        budget=request.budget,
        log_tail=request.log_tail,
        intent=request.intent,
        assertiveness=profile,
        lessons_dir=request.lessons_dir,
        lessons_mode=request.memory_mode,
        repo_rules=request.repo_rules,
        rules_sources=request.rules_sources,
        claims=request.claims,
    )

    # Volume profile: quiet drops nits, assertive is the caller's business at the lens level. Neither
    # touches whether verification ran — that is depth's job, and depth already ran it.
    if not PROFILES[profile]["post_nits"] and outcome.plan is not None:
        outcome.plan = outcome.plan.without_nits()

    state = advance(
        state,
        head_sha=request.head_sha,
        complete=outcome.complete,
        # Every confirmed finding, not only the posted ones: a pre-existing note the comment leaves out is
        # still an open finding about this PR, and the decision record reports it as such.
        findings=outcome.confirmed_findings,
        # Only the paths the lens prompt actually carried. Handing over every path in the diff is how a
        # finding in a file past the MAX_DIFF_CHARS cut was cleared by a pass that never saw it
        # (measured at 4dfdd4a); a cut-off pass has not looked at the files beyond the cut, so it has no
        # standing to declare them resolved.
        covered_paths=list(outcome.covered_paths),
        now=clock() if clock else None,
    )
    if request.title:
        state.title = request.title
    if store is not None:
        store.save(state)

    # Phase 4b. The risk score is advisory: it is computed for the summary and is not passed to any
    # approval decision, and cannot be — the evaluator takes only a policy and facts.
    risk_payload: dict[str, Any] = {}
    if request.risk_score:
        from .risk import score as risk_score

        risk_payload = risk_score(
            changed_files=[patch.path for patch in request.diff.files],
            lines_changed=request.lines_changed,
            # Every confirmed finding, not only the posted ones: a pre-existing note the comment leaves out is
        # still an open finding about this PR, and the decision record reports it as such.
        findings=outcome.confirmed_findings,
            touches_tests=request.touches_tests,
        ).as_dict()

    effort_payload: dict[str, Any] = {}
    if request.effort_detection:
        from .effort import detect

        effort_payload = detect(
            enabled=True,
            patch="\n".join(patch.patch for patch in request.diff.files),
            commit_message=request.commit_message,
            lines_changed=request.lines_changed,
            touches_tests=request.touches_tests,
        ).as_dict()

    result = ReviewResult(
        outcome=outcome,
        state=state,
        incremental=incremental,
        scope=scope,
        ignored_files=tuple(ignored),
        ignored_summary=summarise_skipped(ignored),
        model_calls=len(outcome.lenses_run) + (1 if outcome.raw_findings else 0),
        profile=profile,
        coverage=_coverage(diff, ignored, outcome.findings, covered=outcome.covered_paths,
                           truncated=outcome.truncated_paths),
        union_important=tuple(sorted(state.important_fingerprints())),
        guard_note=guard.body_note() if guard is not None else "",
        risk=risk_payload,
        effort=effort_payload,
    )

    decision = build(result, request)
    if cache is not None and outcome.complete:
        # The decision goes into the entry, so a later hit reports what this review found rather than an
        # empty outcome. Written after the record is built and before it is saved: the entry describes the
        # review, so it must not depend on where the record ends up.
        cache.put(request.repo, request.head_sha, outcome.as_dict(),
                  level=request.level, scope=scope_key, policy_revision=policy,
                  decision=decision.as_dict())
    _write_decision(result, request, store, decision=decision)
    return result
