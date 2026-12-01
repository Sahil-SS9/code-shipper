"""M8 item 5: observe mode writes no check, even when the review did not finish.

Measured at 4dfdd4a: ``conclusion_for("observe", complete=False)`` returned ``action_required``, so observe
mode wrote a check as soon as a run was incomplete. ``conclusion_for`` tested ``complete`` before the
no-check states, and the ordering undid the rule the module's own docstring states: writing a check for a
rule that is not enforced is worse than writing nothing.

The rule survives the reordering: an incomplete review still never passes. It is simply silent in observe
mode, which is what "observe writes no check at all" means.
"""

from __future__ import annotations

import unittest

from code_shipper.broker.roles import Broker, BrokerRefused, CountingTransport
from code_shipper.review.check import CheckRefused, CheckRequest, conclusion_for


def broker() -> tuple[Broker, CountingTransport]:
    transport = CountingTransport()
    instance = Broker(token="fake", repo="o/r", transport=transport,
                      allowed_repos=frozenset({"o/r"}))
    return instance, transport


class ObserveWritesNoCheckTests(unittest.TestCase):
    def test_an_unfinished_observe_review_produces_no_conclusion(self) -> None:
        self.assertIsNone(conclusion_for("observe", complete=False),
                          "observe must write no check, finished or not")

    def test_an_unfinished_observe_review_produces_no_payload(self) -> None:
        request = CheckRequest(repo="o/r", head_sha="abc", state="observe", complete=False)
        self.assertIsNone(request.as_payload())

    def test_the_reporter_sends_nothing_for_an_unfinished_observe_review(self) -> None:
        instance, transport = broker()
        self.assertIsNone(instance.write_check(pr=1, head_sha="abc", observed_head="abc",
                                               state="observe", complete=False))
        self.assertEqual(transport.count, 0, "observe mode must write no check at all")

    def test_the_empty_state_is_silent_when_unfinished_too(self) -> None:
        self.assertIsNone(conclusion_for("empty", complete=False))

    def test_an_unknown_state_is_still_refused(self) -> None:
        with self.assertRaises(CheckRefused) as caught:
            conclusion_for("a-state-that-does-not-exist", complete=False)
        self.assertEqual(caught.exception.code, "unknown_state")


class TheIncompleteRuleSurvivesTests(unittest.TestCase):
    """The reordering must not turn an unfinished review into a pass on any state that writes."""

    def test_an_unfinished_review_still_blocks_as_action_required(self) -> None:
        for state in ("incomplete", "findings", "approvals-satisfied", "reviewing", "error"):
            with self.subTest(state=state):
                self.assertEqual(conclusion_for(state, complete=False), "action_required")

    def test_an_unfinished_review_never_produces_success(self) -> None:
        from code_shipper.review.check import STATE_CONCLUSIONS

        for state in STATE_CONCLUSIONS:
            with self.subTest(state=state):
                self.assertNotIn(conclusion_for(state, complete=False), ("success", "neutral"))


if __name__ == "__main__":
    unittest.main()
