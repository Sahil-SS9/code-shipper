"""M9 item 2: the gate — one pure function from a decision to a published state, and its tests.

The decision record says what happened. The gate says what that means, in the vocabulary `review/check.py`
already speaks (`STATE_CONCLUSIONS`), so a publisher cannot invent a fifth answer. The rule the phase
exists for: **unfinished work can never produce `clear`** — not a truncated diff, not an unresolved
finding, not a run that ran out of time, not one that reported itself incomplete.
"""

from __future__ import annotations

import unittest

from code_shipper.review.check import CheckRefused, conclusion_for
from code_shipper.review.decision import (CONFIRMED, DROPPED, Decision, publish_state)


def decision(**kw) -> Decision:
    base = dict(repo="o/r", pr=1, head_sha="a" * 40, requested_level="quick", achieved_level="quick",
                complete=True)
    base.update(kw)
    return Decision(**base)


def row(severity: str = "important", outcome: str = CONFIRMED, posted: bool = True) -> dict:
    return {"path": "calc.py", "line": 1, "severity": severity, "title": "defect",
            "outcome": outcome, "posted": posted}


class TheRedTests(unittest.TestCase):
    def test_clear_is_a_state_the_mapping_knows(self) -> None:
        """RED at ce6a564: `clear` was not a state, so a complete review with nothing to fix had no name."""
        self.assertEqual(conclusion_for("clear", complete=True), "success")

    def test_an_unknown_state_is_still_refused(self) -> None:
        """The plan's named RED: adding a state is explicit, never a fall-through to a green default."""
        with self.assertRaises(CheckRefused) as caught:
            conclusion_for("blocked", complete=True)
        self.assertEqual(caught.exception.code, "unknown_state")


class TheGateTests(unittest.TestCase):
    def test_a_complete_review_with_nothing_to_fix_is_clear(self) -> None:
        state = publish_state(decision())
        self.assertEqual(state, "clear")
        self.assertEqual(conclusion_for(state, complete=True), "success")

    def test_a_confirmed_important_finding_is_findings(self) -> None:
        state = publish_state(decision(findings=(row("important"),)))
        self.assertEqual(state, "findings")
        self.assertEqual(conclusion_for(state, complete=True), "failure")

    def test_nits_and_pre_existing_notes_are_not_findings(self) -> None:
        state = publish_state(decision(findings=(row("nit"), row("pre_existing", posted=False))))
        self.assertEqual(state, "clear", "a nit is not a reason to fail a review")
        self.assertEqual(conclusion_for(state, complete=True), "success")

    def test_a_dropped_finding_does_not_make_a_run_unfinished(self) -> None:
        state = publish_state(decision(findings=(row("important", DROPPED, posted=False),)))
        self.assertEqual(state, "clear", "a refuted finding is a decision, not a hole")

    # -- the four ways a run is unfinished ---------------------------------

    def test_a_truncated_run_is_never_clear(self) -> None:
        state = publish_state(decision(truncated=("tail.py",)))
        self.assertEqual(state, "incomplete")
        self.assertNotEqual(conclusion_for(state, complete=True), "success")
        self.assertNotEqual(conclusion_for(state, complete=True), "neutral")

    def test_an_unresolved_finding_is_never_clear(self) -> None:
        state = publish_state(decision(findings=(row("important", "unresolved", posted=False),)))
        self.assertEqual(state, "incomplete")

    def test_a_run_that_ran_out_of_time_is_never_clear(self) -> None:
        self.assertEqual(publish_state(decision(timed_out=True)), "incomplete")

    def test_a_run_that_reported_itself_incomplete_is_never_clear(self) -> None:
        self.assertEqual(publish_state(decision(complete=False)), "incomplete")

    def test_truncation_outranks_a_confirmed_finding(self) -> None:
        """Both are true; "incomplete" is the safer of the two, because it cannot be read as settled."""
        state = publish_state(decision(findings=(row("important"),), truncated=("tail.py",)))
        self.assertEqual(state, "incomplete")

    # -- observe -----------------------------------------------------------

    def test_observe_publishes_nothing_whatever_the_decision(self) -> None:
        for kw in ({}, {"findings": (row("important"),)}, {"truncated": ("tail.py",)},
                   {"complete": False}, {"timed_out": True}):
            with self.subTest(**kw):
                state = publish_state(decision(**kw), observe=True)
                self.assertEqual(state, "observe")
                self.assertIsNone(conclusion_for(state, complete=True))


if __name__ == "__main__":
    unittest.main()
