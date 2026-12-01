"""The review decision as a commit status (M10 — D-W1, D-W2, D-W4).

Why a status and not a check run. GitHub accepts `/repos/{repo}/check-runs` only from a GitHub App, and
Code-Shipper authenticates with a personal token, so the check-run write fails for real users — the defect
this phase exists to remove. A commit status with a fixed context is what a personal token may write, and it
is what branch protection can require. `write_check` stays in place, unused, for a future App path.

Why a fixed context. Branch protection matches on the context string. `code-shipper/review` is a constant,
so two writes on one head are the *same* status with a new state, not two statuses: GitHub's combined status
is the latest per context, which is what makes a retry safe and a stale write harmless.

The mapping, and the one that matters:

- a decision with a confirmed or still-open important finding -> `failure`;
- a finished review with nothing to act on -> `success`, and the description names any outstanding approvals
  so green can never be read as "ready to merge";
- an unfinished decision (truncated, unresolved, out of time, self-reported incomplete) -> `error`. That is
  D-W4: an unfinished review is an error, not a pass and not a pending status that might clear itself;
- observe -> nothing at all.

A description is capped at 140 characters, which is GitHub's own limit, and may not use approval language —
the same words `review/check.py` refuses in a check title.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..atomic import write_json_atomic
from .check import FORBIDDEN_WORDS, title_for
from .decision import Decision, publish_state

CONTEXT = "code-shipper/review"
DESCRIPTION_LIMIT = 140

# What GitHub accepts for a commit status.
ALLOWED_STATUS_STATES = frozenset({"error", "failure", "pending", "success"})

# The gate's vocabulary mapped onto the status vocabulary. `incomplete` is `error`, not `pending`: a pending
# status invites a wait, and nothing will ever arrive to resolve an unfinished run — it has to be re-run or
# scoped down. Deliberately a total map of the states `publish_state` can return.
STATUS_BY_STATE: dict[str, str] = {
    "findings": "failure",
    "clear": "success",
    "incomplete": "error",
}


class StatusRefused(Exception):
    """A status that will not be written. ``code`` is stable."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


def description_for(decision: Decision, state: str, *, approvals_have: int = 0,
                    approvals_needed: int = 0) -> str:
    """A short, honest description. Never claims approval; names outstanding approvals when there are any."""
    if state == "incomplete":
        why = decision.unfinished_because or "the run reported itself incomplete"
        text = f"Review did not finish · not a pass ({why})"
    elif state == "findings":
        count = decision.confirmed_important or decision.open_important
        plural = "finding" if count == 1 else "findings"
        text = f"Review complete · {count} important {plural} to fix"
    elif approvals_needed > 0:
        # Reuse the check title's wording so the two surfaces cannot drift apart.
        text = title_for("approvals-blocked", complete=True, approvals_have=approvals_have,
                         approvals_needed=approvals_needed)
    else:
        text = "Review clear · nothing to fix"
    lowered = text.lower()
    for word in FORBIDDEN_WORDS:
        if word in lowered:
            raise StatusRefused("approval_language", f"a status may not say {word!r}: {text!r}")
    if len(text) > DESCRIPTION_LIMIT:
        text = text[: DESCRIPTION_LIMIT - 1] + "…"
    return text


def status_for(decision: Decision, *, observe: bool = False, approvals_have: int = 0,
               approvals_needed: int = 0) -> dict[str, Any] | None:
    """The exact payload for this decision, or None when nothing should be written.

    Pure: same decision in, same payload out. Callers that print the payload and callers that post it use
    this one function, so "prints the exact payload" is true by construction rather than by inspection.
    """
    state = publish_state(decision, observe=observe)
    if state == "observe":
        return None
    if state not in STATUS_BY_STATE:
        # publish_state gained a state without a status meaning. Refuse rather than pick one.
        raise StatusRefused("unknown_state", f"{state!r} has no commit-status mapping")
    return {
        "state": STATUS_BY_STATE[state],
        "context": CONTEXT,
        "description": description_for(decision, state, approvals_have=approvals_have,
                                       approvals_needed=approvals_needed),
    }


class StatusSettings:
    """Which repositories have opted in to publishing the status (off by default).

    Kept under the state directory rather than in the repository: a pull request that could switch its own
    gate on would be able to turn a failing status green. This is also *not* an input to the review, so it
    does not belong in the cache's policy digest — a repository enabling the status must not invalidate a
    review it already paid for.
    """

    def __init__(self, root: str | Path) -> None:
        self.path = Path(root) / "status-publishing.json"

    def _read(self) -> dict[str, bool]:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {str(k): bool(v) for k, v in payload.items()} if isinstance(payload, dict) else {}

    def enabled(self, repo: str) -> bool:
        return self._read().get(repo, False)

    def set_enabled(self, repo: str, enabled: bool) -> None:
        data = self._read()
        data[repo] = bool(enabled)
        write_json_atomic(self.path, data)
