"""Approval rules as their own status (M11, ROADMAP v1.1, decisions.md K5).

The review status answers "did the review finish, and did it find anything". It cannot answer "may this be
considered approved" — a pull request can be review-clear and still need two reviewers. M10 published the
first answer with a description that named outstanding approvals, which was honest but not *enforceable*: a
branch rule can only require a status, so "approvals missing" has to be its own status to be a gate.

Hence a second fixed context, `code-shipper/approvals`, written through the same `reporter` op M10 added.
No new op and no approver role: this writes a status, it does not approve anything.

The mapping, and the one rule that matters:

- rules met, and the evaluation is finished -> `success`;
- rules not met -> `failure`. **A green approvals status with approvals outstanding is the defect this phase
  exists to prevent**, so it is refused twice over: the mapping has no path from "outstanding" to `success`,
  and a test asserts the shape of the whole map rather than one case;
- an evaluation that could not be made (invalid policy, unreadable base, missing verdict) -> `error`, never
  `success`: silence is not consent;
- `blocked` (the PR cannot be approved as it stands — its own policy file, a draft, and so on) -> `failure`,
  with the reason in the description;
- a policy in observe mode -> nothing written. Observe never blocks, and a status that says "not enforced"
  would be read as enforced.

`pending` is never emitted. A required status that stays `pending` blocks a merge indefinitely while looking
like progress, and nothing in this design arrives later to resolve it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .check import FORBIDDEN_WORDS

# The second fixed context. Branch protection matches on this string, so it is a constant, and two writes on
# one head are the same status with a new state rather than two statuses.
APPROVALS_CONTEXT = "code-shipper/approvals"
DESCRIPTION_LIMIT = 140


class ApprovalsStatusRefused(Exception):
    """A status that will not be written. ``code`` is stable."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class ApprovalCheck:
    """What the approvals evaluation knows, and which head it knows it for.

    Deliberately not the evaluator's own ``Verdict``: this is the input to a status, so it carries the head the
    answer belongs to. A verdict without a head cannot be checked against the pull request's current head,
    which is the rule that keeps a status from describing a tree nobody is merging (M10 item 3).
    """

    head_sha: str = ""
    required: int = 0
    present: int = 0
    satisfied: bool = False
    blocked: bool = False
    block_reason: str = ""
    observe_only: bool = False
    errors: tuple[str, ...] = field(default_factory=tuple)
    # False when no evaluation happened at all (host unreadable, nothing to apply).
    evaluated: bool = True
    # True when the repository has no approvals policy at all — neither `.code-shipper/approvals.yml` nor a
    # `code-shipper.yml` approvals block, at the PR's base commit. A repository that opts in without a policy
    # is not failing; it has nothing to enforce, so it gets no status. An `error` here would put a red X on
    # every pull request forever and teach everyone to ignore the context.
    policy_absent: bool = False

    @property
    def finished(self) -> bool:
        return self.evaluated and not self.errors

    @property
    def outstanding(self) -> int:
        return max(0, self.required - self.present)

    def description(self) -> str:
        if not self.head_sha:
            # The state is `error`; the sentence has to agree with it. "Approvals met · 1 of 1" on an error
            # status is the kind of contradiction people read the words and ignore the colour on.
            return "Approvals not evaluated · not a pass (the check names no head)"
        if not self.evaluated:
            return "Approvals not evaluated · not a pass (no evaluation for this head)"
        if self.errors:
            return f"Approvals could not be evaluated · not a pass ({self.errors[0]})"
        if self.blocked:
            return f"Approvals blocked · {self.block_reason}" if self.block_reason else "Approvals blocked"
        if self.observe_only:
            return (f"Approvals observed only · {self.present} present, {self.required} would be required")
        if self.satisfied:
            return f"Approvals met · {self.present} of {self.required}"
        return (f"Approvals needed · {self.present} of {self.required} "
                f"({self.outstanding} more required)")


# The complete mapping, written as a total function of the check. Nothing here can return `success` unless
# the rules are met and the evaluation finished.
def state_for(check: ApprovalCheck) -> str | None:
    """The commit-status state for this check, or None when nothing should be written."""
    # Observe first and unconditionally. M11's version only skipped observe when the evaluation had finished
    # and was unblocked, so an observe-only policy whose rule blocked the PR (its own policy file edited, say)
    # or whose evaluation errored published `failure` or `error` — enforcement from a rule that says it does
    # not enforce. The rule is total: a policy in observe mode never writes a status.
    if check.observe_only:
        return None
    # No policy at all is not a verdict. It is the absence of one, and the honest output is no status.
    if check.policy_absent:
        return None
    # A check that names no head cannot describe any tree, so it cannot pass one. M11 built a payload from such a
    # check and `_publish_approvals` skipped the write, which was right by accident: the rule now lives here, and
    # `_publish_approvals` says which of the two happened. An empty-head check can be constructed by an older
    # record, a partial evaluation, or a caller that forgot to pass one — none of those are a green light.
    if not check.head_sha:
        return "error"
    if not check.finished:
        return "error"
    if check.blocked:
        return "failure"
    # Both the verdict's own flag and the counts have to agree. A `satisfied: True` alongside
    # `present < required` is a contradiction, and the safe reading of a contradiction is the one that does
    # not go green — the count is the fact, the flag is a summary of it.
    return "success" if check.satisfied and check.present >= check.required else "failure"


def approvals_status_for(check: ApprovalCheck, *, observe: bool = False) -> dict[str, Any] | None:
    """The exact payload for this check, or None when nothing should be written.

    Pure, like the review status's own function, so the payload a command prints is the payload that is
    posted.
    """
    if observe:
        return None
    state = state_for(check)
    if state is None:
        return None
    if state not in {"error", "failure", "success"}:
        raise ApprovalsStatusRefused("unknown_state", f"{state!r} has no commit-status mapping")
    description = check.description()
    lowered = description.lower()
    for word in FORBIDDEN_WORDS:
        if word in lowered:
            raise ApprovalsStatusRefused(
                "approval_language", f"an approvals status may not say {word!r}: {description!r}")
    if len(description) > DESCRIPTION_LIMIT:
        description = description[: DESCRIPTION_LIMIT - 1] + "…"
    return {"state": state, "context": APPROVALS_CONTEXT, "description": description}
