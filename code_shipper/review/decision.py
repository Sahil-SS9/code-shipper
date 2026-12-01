"""The per-revision decision record (M9).

A published status, and later an agent approval, need one durable answer to a narrow question: *on this
revision, having read what, and at what depth, did the review conclude what?* Re-deriving that from a
comment body or from a cache entry is how the two disagree — and the disagreement is invisible, because
both look authoritative.

So every run that has a store writes one record, atomically, keyed on (repo, pr). It carries the revision,
the question (requested vs achieved level), what was actually read (covered / skipped / truncated), what
happened to every finding (confirmed, dropped, unresolved), the open findings with pre-existing kept apart
from change-introduced, whether the run finished, and whether it ran out of time.

Two honest limits, both stated rather than papered over:

- A dropped finding is recorded with its severity and title, not its full body. The body is untrusted model
  output that was judged not worth acting on; keeping it would make the record a copy of the transcript.
- `timed_out` is read from our own error strings (the adapters' timeout wording). A harness that fails
  without saying it timed out is recorded as an error, not as a timeout — and the errors are carried
  verbatim, so nothing is lost by the guess.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from ..atomic import write_json_atomic
from .fingerprint import fingerprint

# The three outcomes a finding can have. `dropped` means a verdict was given and it was not "confirmed"
# (refuted or unsure); `unresolved` means the verifier said nothing at all, which is also why such a run is
# incomplete.
CONFIRMED = "confirmed"
DROPPED = "dropped"
UNRESOLVED = "unresolved"

# Our own adapters' wording when a child process hit its budget. Kept as data so the guess is auditable.
TIME_RAN_OUT = ("timed out", "timeout", "budget exhausted", "out of time")


def _row(finding: Any, outcome: str, *, posted: bool = False, open_: bool = False) -> dict[str, Any]:
    path = str(getattr(finding, "path", ""))
    title = str(getattr(finding, "title", ""))
    evidence = str(getattr(finding, "evidence", ""))
    return {
        "path": path,
        "line": int(getattr(finding, "line", 0) or 0),
        "severity": str(getattr(finding, "severity", "")),
        "title": title,
        "outcome": outcome,
        # False for a confirmed finding the comment leaves out — a pre-existing note, or one past the
        # inline cap. `confirmed` and `posted` are different facts and the record keeps both.
        "posted": bool(posted),
        # True for a finding that was already open on the PR and was not reported again this run. Without
        # these rows a clean incremental pass records nothing at all, which is how it published `clear`.
        "open": bool(open_),
        # The identity state uses. Two lenses reporting the same bug are one finding, and counting rows
        # without it said `confirmed_important: 2` for a single defect (measured at 78f83bc).
        "fingerprint": getattr(finding, "fingerprint", "") or fingerprint(
            path=path, title=title, evidence=evidence),
    }


def _dedupe(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per finding identity, first row wins.

    Order matters for the reader, not for the count: rows arrive as confirmed, then dropped, then
    unresolved, then still-open, so a finding reported twice keeps its strongest outcome.
    """
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for row in rows:
        key = row["fingerprint"] or f'{row["path"]}:{row["line"]}:{row["title"]}'
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


@dataclass(frozen=True)
class Decision:
    """One review's decision, as a value. Immutable so a reader cannot edit the record it just loaded."""

    repo: str
    pr: int
    head_sha: str
    base_sha: str = ""
    requested_level: str = ""
    achieved_level: str = ""
    covered: tuple[str, ...] = ()
    skipped: tuple[str, ...] = ()
    truncated: tuple[str, ...] = ()
    findings: tuple[dict[str, Any], ...] = ()
    open_important: int = 0
    open_pre_existing: int = 0
    complete: bool = True
    errors: tuple[str, ...] = ()
    timed_out: bool = False
    cached: bool = False
    incremental: bool = False
    # What this decision means for publication, in `review/check.py`'s vocabulary, computed at build time.
    # Stored so the record is self-describing and the gate has a caller rather than waiting for M10 to
    # remember to ask it. Observe is applied at publication, not here: it is a per-repository setting, not
    # a property of the review.
    published_state: str = ""
    created_at: float = 0.0

    # -- the questions a publisher asks ------------------------------------

    @property
    def unresolved(self) -> int:
        return sum(1 for row in self.findings if row["outcome"] == UNRESOLVED)

    @property
    def confirmed_important(self) -> int:
        return sum(1 for row in self.findings
                   if row["outcome"] == CONFIRMED and row["severity"] in ("important", "blocking"))

    @property
    def truncated_count(self) -> int:
        return len(self.truncated)

    @property
    def unfinished_because(self) -> str:
        """Why this decision is not a finished one, or "" when it is."""
        if self.truncated:
            return f"{len(self.truncated)} file(s) never reached a lens"
        if self.unresolved:
            return f"{self.unresolved} finding(s) got no verdict"
        if self.timed_out:
            return "the run ran out of time"
        if not self.complete:
            return "the run reported itself incomplete"
        return ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "repo": self.repo,
            "pr": self.pr,
            "base_sha": self.base_sha,
            "head_sha": self.head_sha,
            "requested_level": self.requested_level,
            "achieved_level": self.achieved_level,
            "covered": list(self.covered),
            "skipped": list(self.skipped),
            "truncated": list(self.truncated),
            "findings": [dict(row) for row in self.findings],
            "open_important": self.open_important,
            "open_pre_existing": self.open_pre_existing,
            "complete": self.complete,
            "errors": list(self.errors),
            "timed_out": self.timed_out,
            "cached": self.cached,
            "incremental": self.incremental,
            "published_state": self.published_state,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Decision":
        return cls(
            repo=str(data.get("repo", "")),
            pr=int(data.get("pr", 0) or 0),
            head_sha=str(data.get("head_sha", "")),
            base_sha=str(data.get("base_sha", "")),
            requested_level=str(data.get("requested_level", "")),
            achieved_level=str(data.get("achieved_level", "")),
            covered=tuple(data.get("covered") or ()),
            skipped=tuple(data.get("skipped") or ()),
            truncated=tuple(data.get("truncated") or ()),
            findings=tuple(dict(row) for row in (data.get("findings") or ())),
            open_important=int(data.get("open_important", 0) or 0),
            open_pre_existing=int(data.get("open_pre_existing", 0) or 0),
            complete=bool(data.get("complete", False)),
            errors=tuple(data.get("errors") or ()),
            timed_out=bool(data.get("timed_out", False)),
            cached=bool(data.get("cached", False)),
            incremental=bool(data.get("incremental", False)),
            published_state=str(data.get("published_state", "")),
            created_at=float(data.get("created_at", 0) or 0),
        )


def build(result: Any, request: Any, *, now: float | None = None) -> Decision:
    """One record from one run. Pure: no I/O, no clock unless asked."""
    outcome = result.outcome
    posted = list(outcome.plan.to_post) if outcome.plan is not None else []
    confirmed = list(getattr(outcome, "confirmed_findings", []) or posted)
    dropped = list(getattr(outcome, "dropped_findings", []) or [])
    unresolved = list(outcome.unresolved_findings)

    posted_ids = {getattr(f, "id", "") for f in posted}
    rows = [_row(f, CONFIRMED, posted=getattr(f, "id", "") in posted_ids) for f in confirmed]
    rows += [_row(f, DROPPED) for f in dropped]
    rows += [_row(f, UNRESOLVED) for f in unresolved]

    open_all = getattr(result.state, "open_all", {}) or {}
    # Findings still open from earlier revisions of this PR. A clean incremental pass that touched other
    # files reports none of them, and a record built only from this run's findings then says nothing at all
    # — which is how it published `clear` over an open important defect (measured at 78f83bc).
    known = {row["fingerprint"] for row in rows}
    for key, stored in open_all.items():
        identity = str(key or "")
        if not identity or identity in known:
            continue
        rows.append({
            "path": str((stored or {}).get("path", "")),
            "line": int((stored or {}).get("line", 0) or 0),
            "severity": str((stored or {}).get("severity", "")),
            "title": str((stored or {}).get("title", "")),
            "outcome": CONFIRMED,
            "posted": False,
            "open": True,
            "fingerprint": identity,
        })
    findings = _dedupe(rows)

    errors = list(outcome.errors)
    lowered = " ".join(errors).lower()
    decision = Decision(
        repo=request.repo,
        pr=int(request.pr),
        head_sha=request.head_sha,
        base_sha=str(getattr(request, "base_sha", "") or ""),
        requested_level=request.level,
        achieved_level=outcome.level,
        covered=tuple(outcome.covered_paths),
        skipped=tuple(result.ignored_files),
        truncated=tuple(outcome.truncated_paths),
        findings=tuple(findings),
        open_important=len(getattr(result.state, "open_important", {}) or {}),
        open_pre_existing=sum(
            1 for row in open_all.values() if str(row.get("severity", "")) == "pre_existing"
        ),
        complete=bool(outcome.complete),
        errors=tuple(errors),
        timed_out=any(pattern in lowered for pattern in TIME_RAN_OUT),
        cached=bool(result.cached),
        incremental=bool(result.incremental),
        created_at=time.time() if now is None else now,
    )
    # One place decides what a decision means, and it is `publish_state`. `replace` rather than assigning,
    # because Decision is frozen: a record cannot be edited after it is built.
    return replace(decision, published_state=publish_state(decision))


UNFINISHED = "incomplete"


def publish_state(decision: "Decision", *, observe: bool = False) -> str:
    """What this decision means, in the vocabulary `review/check.py` speaks. Pure; no I/O, no clock.

    M9's gate, and the reason the phase exists: **unfinished work can never be `clear`.** A truncated diff,
    an unresolved finding, a run that ran out of time, a run that called itself incomplete — each of them
    is `incomplete`, whose conclusion is `action_required`, which can never be read as a pass.

    Truncation outranks a confirmed finding: both are true, and `incomplete` is the safer of the two,
    because it cannot be mistaken for a settled result. It is also what M8 established — a cut-off pass is
    not a finished review.

    Observe publishes nothing at all, whatever the decision, and it is checked first so no future ordering
    change can make an observe run write a check.
    """
    if observe:
        return "observe"
    if (decision.truncated or decision.unresolved or decision.timed_out
            or not decision.complete):
        return UNFINISHED
    # `open_important` is state, not this run: an important finding confirmed on an earlier revision of
    # the same PR is still open, and a run that found nothing new has not cleared it. Measured at 78f83bc:
    # a cached rerun and a clean incremental pass both published `clear` with one important finding open.
    if decision.confirmed_important or decision.open_important:
        return "findings"
    return "clear"


class DecisionStore:
    """The current decision per (repo, pr), under the state directory.

    Atomic on write: a torn decision is worse than an old one, because a publisher reads it to decide what
    the world should be told about a revision.
    """

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root) / "review-decisions"

    def path(self, repo: str, pr: int) -> Path:
        """Where this pull request's decision record lives (public for the same reason as ReviewStore.path)."""
        safe = repo.replace("/", "__")
        return self.root / f"{safe}-{int(pr)}.json"

    def _path(self, repo: str, pr: int) -> Path:
        return self.path(repo, pr)

    def save(self, decision: Decision) -> Path:
        path = self._path(decision.repo, decision.pr)
        write_json_atomic(path, decision.as_dict())
        return path

    def load(self, repo: str, pr: int) -> Decision | None:
        import json

        try:
            payload = json.loads(self._path(repo, pr).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return Decision.from_dict(payload) if isinstance(payload, dict) else None
