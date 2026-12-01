"""M11 gate: an approvals status is never green while approvals are outstanding.

`approvals-blocked -> success` is correct for the *review* status — the review is clear, the rules are not —
and it is exactly what would be wrong for the approvals status. So the mapping is asserted as a whole, over a
matrix of checks, rather than case by case: any check with an outstanding approval must map to `failure` or
`error`, and `success` must be reachable only from "rules met, evaluation finished".

Nothing in this module can emit `pending`: a required status that waits forever blocks a merge while looking
like progress.
"""

from __future__ import annotations

import itertools
import unittest

from code_shipper.review.approvals_status import (APPROVALS_CONTEXT, DESCRIPTION_LIMIT,
                                                  ApprovalCheck, ApprovalsStatusRefused,
                                                  approvals_status_for, state_for)
from code_shipper.review.check import FORBIDDEN_WORDS
from code_shipper.review.status import CONTEXT as REVIEW_CONTEXT


def check(**kw) -> ApprovalCheck:
    base = dict(head_sha="a" * 40, required=2, present=0, satisfied=False)
    base.update(kw)
    return ApprovalCheck(**base)


class NeverGreenWithApprovalsOutstandingTests(unittest.TestCase):
    def test_a_matrix_of_checks_never_goes_green_with_an_approval_outstanding(self) -> None:
        checked = 0
        for required, present, satisfied, blocked, errors, evaluated in itertools.product(
                (0, 1, 2, 3), (0, 1, 2, 3), (True, False), (True, False),
                ((), ("the policy is invalid",)), (True, False)):
            if present > required:
                continue
            outstanding = required - present
            c = check(required=required, present=present, satisfied=satisfied, blocked=blocked,
                      errors=errors, evaluated=evaluated)
            state = state_for(c)
            checked += 1
            if outstanding > 0 and not blocked:
                self.assertNotEqual(state, "success",
                                    f"green with {outstanding} approval(s) outstanding: {c}")
        self.assertGreater(checked, 50, "the matrix did not exercise much")

    def test_success_requires_rules_met_and_a_finished_evaluation(self) -> None:
        base = dict(required=2, present=2, satisfied=True)
        payload = approvals_status_for(check(**base))
        assert payload is not None
        self.assertEqual(payload["state"], "success")
        for override in ({"evaluated": False}, {"errors": ("policy unreadable",)}, {"blocked": True},
                         {"satisfied": False, "present": 1}):
            with self.subTest(override=override):
                c = check(**{**base, **override})
                self.assertNotEqual(state_for(c), "success", f"{override} still went green")

    def test_a_contradictory_satisfied_flag_follows_the_counts(self) -> None:
        """`satisfied: True` with fewer approvals present than required must not go green."""
        c = check(required=2, present=1, satisfied=True)
        self.assertEqual(state_for(c), "failure")

    def test_one_outstanding_approval_is_failure(self) -> None:
        payload = approvals_status_for(check(required=2, present=1, satisfied=False))
        assert payload is not None
        self.assertEqual(payload["state"], "failure")
        self.assertIn("1 more", payload["description"])


class UnfinishedIsAnErrorTests(unittest.TestCase):
    def test_no_evaluation_is_an_error_not_a_pass(self) -> None:
        for c in (check(evaluated=False), check(errors=("the policy is invalid",))):
            with self.subTest(c=c):
                payload = approvals_status_for(c)
                assert payload is not None
                self.assertEqual(payload["state"], "error")
                self.assertIn("not a pass", payload["description"])

    def test_an_unfinished_status_is_never_pending(self) -> None:
        states = {state_for(check(evaluated=False)), state_for(check(errors=("x",)))}
        self.assertEqual(states, {"error"})

    def test_nothing_emits_pending(self) -> None:
        for required, present, satisfied in itertools.product((0, 1, 2), (0, 1, 2), (True, False)):
            state = state_for(check(required=required, present=present, satisfied=satisfied))
            self.assertIn(state, {None, "success", "failure", "error"},
                          f"{required}/{present}/{satisfied} produced {state!r}")


class BlockedAndObserveTests(unittest.TestCase):
    def test_a_blocked_pr_is_failure_and_says_why(self) -> None:
        payload = approvals_status_for(check(blocked=True, block_reason="the PR edits its own policy"))
        assert payload is not None
        self.assertEqual(payload["state"], "failure")
        self.assertIn("edits its own policy", payload["description"])

    def test_observe_only_writes_nothing(self) -> None:
        """A rule that says it is not enforcing cannot be a gate, in either direction."""
        c = check(required=2, present=0, observe_only=True)
        self.assertIsNone(state_for(c))
        self.assertIsNone(approvals_status_for(c))
        met = check(required=2, present=2, satisfied=True, observe_only=True)
        self.assertIsNone(approvals_status_for(met))

    def test_observe_mode_writes_nothing_whatever_the_check_says(self) -> None:
        for c in (check(), check(required=2, present=2, satisfied=True), check(evaluated=False)):
            with self.subTest(c=c):
                self.assertIsNone(approvals_status_for(c, observe=True))


class PayloadTests(unittest.TestCase):
    def test_the_context_is_its_own_constant_and_differs_from_the_review(self) -> None:
        payload = approvals_status_for(check(required=1, present=1, satisfied=True))
        assert payload is not None
        self.assertEqual(payload["context"], "code-shipper/approvals")
        self.assertNotEqual(APPROVALS_CONTEXT, REVIEW_CONTEXT,
                            "the two statuses share a context, so one would overwrite the other")

    def test_the_description_fits_githubs_limit(self) -> None:
        long_error = ("x" * 400)
        payload = approvals_status_for(check(errors=(long_error,)))
        assert payload is not None
        self.assertLessEqual(len(payload["description"]), DESCRIPTION_LIMIT)

    def test_the_description_never_uses_approval_or_merge_language(self) -> None:
        payloads = [approvals_status_for(c) for c in (
            check(required=2, present=2, satisfied=True),
            check(required=2, present=0),
            check(evaluated=False),
            check(blocked=True, block_reason="a draft can not be considered"),
        )]
        for payload in payloads:
            assert payload is not None
            lowered = payload["description"].lower()
            for word in FORBIDDEN_WORDS:
                self.assertNotIn(word, lowered, f"{word!r} in {payload['description']!r}")

    def test_the_description_names_both_counts(self) -> None:
        payload = approvals_status_for(check(required=3, present=1))
        assert payload is not None
        self.assertIn("1 of 3", payload["description"])

    def test_a_refused_description_raises_rather_than_posting(self) -> None:
        with self.assertRaises(ApprovalsStatusRefused):
            approvals_status_for(check(blocked=True, block_reason="ready to merge"))


if __name__ == "__main__":
    unittest.main()
