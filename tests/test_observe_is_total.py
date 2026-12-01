"""M11b item B: a policy in observe mode never writes a status. Not "usually", not "when it passes".

M11's `state_for` only skipped observe when the evaluation had *finished* and was not *blocked*:

    if check.observe_only and check.finished and not check.blocked:
        return None

So an observe-only policy whose rule blocked the pull request — the PR editing the approvals policy itself, for
instance — published `failure`, and an observe-only policy whose policy failed to parse published `error`. Both
are enforcement from a rule that says it is not enforcing. A reviewer seeing red on an observe-only repository
would reasonably conclude the rule was live.

The rule is now total and first: observe returns no payload before any other consideration.
"""

from __future__ import annotations

import itertools
import unittest

from code_shipper.review.approvals_status import ApprovalCheck, approvals_status_for, state_for

HEAD = "a" * 40


def check(**kw):
    base = dict(head_sha=HEAD, required=2, present=0, observe_only=True)
    base.update(kw)
    return ApprovalCheck(**base)


class ObserveWritesNothingTests(unittest.TestCase):
    def test_every_observe_check_writes_nothing(self) -> None:
        checked = 0
        for (required, present, satisfied, blocked, errors, evaluated) in itertools.product(
                (0, 1, 2), (0, 1, 2), (True, False), (True, False),
                ((), ("the policy is invalid",)), (True, False)):
            if present > required:
                continue
            c = check(required=required, present=present, satisfied=satisfied, blocked=blocked,
                      errors=errors, evaluated=evaluated)
            checked += 1
            with self.subTest(c=c):
                self.assertIsNone(state_for(c),
                                  f"an observe-only policy produced a state: {state_for(c)}")
                self.assertIsNone(approvals_status_for(c))
        self.assertGreater(checked, 20, "the matrix did not exercise much")

    def test_the_three_that_used_to_leak(self) -> None:
        """The exact cases M11 got wrong, kept as named regressions."""
        cases = {
            "blocked by its own policy edit": check(blocked=True, block_reason="the PR edits the policy"),
            "policy could not be parsed": check(errors=("the policy is invalid",), evaluated=False),
            "policy invalid but evaluation ran": check(errors=("rule 1 names no approvers",)),
        }
        for name, c in cases.items():
            with self.subTest(name):
                self.assertIsNone(state_for(c), f"{name} still wrote a status")

    def test_observe_mode_never_reaches_the_broker(self) -> None:
        from code_shipper.cli import _publish_approvals

        written: list[dict] = []

        class Recorder:
            def __init__(self, **kw) -> None:
                pass

            def write_status(self, **kw):
                written.append(kw)
                return {"state": kw["state"]}

        class Host:
            def get_checks(self, repo, sha):  # pragma: no cover - must not be called
                raise AssertionError("read back after nothing was written")

        from unittest import mock

        with mock.patch("code_shipper.broker.roles.Broker", side_effect=lambda **kw: Recorder(**kw)):
            line = _publish_approvals(token="t", repo="o/r", pr=1, head=HEAD,
                                      approvals=check(blocked=True, block_reason="x"), host=Host())
        self.assertEqual(written, [], "an observe-only policy wrote a status")
        self.assertIn("observe only", line)


class EnforcementStillWorksTests(unittest.TestCase):
    """The control: turning observe off must still enforce, or the fix removed the feature."""

    def test_the_same_check_without_observe_is_enforced(self) -> None:
        enforced = check(blocked=True, block_reason="the PR edits the policy", observe_only=False)
        self.assertEqual(state_for(enforced), "failure")

    def test_outstanding_approvals_without_observe_are_enforced(self) -> None:
        self.assertEqual(state_for(check(present=1, observe_only=False)), "failure")


if __name__ == "__main__":
    unittest.main()
