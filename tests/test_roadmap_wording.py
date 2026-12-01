"""M11 gate: the ROADMAP's wording is the specification, so it is exercised as tests.

The contradiction this phase had to remove: "conclusion is `success` only when the approval rules are met" and
"`approvals-blocked` concludes `success`" were both true of *something*, and nothing said which. Read together
they said one status could be green while approvals were outstanding — the defect. The second sentence is now
explicitly about the review status, and there is a separate paragraph for the approvals status.

These are text assertions, deliberately. The failure mode they guard against is documentation that drifts from
behaviour, and a doc claim that nothing checks is a doc claim that drifts.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROADMAP = (ROOT / "ROADMAP.md").read_text(encoding="utf-8")


def section() -> str:
    start = ROADMAP.index("### Approval rules as a required status")
    end = ROADMAP.index("## v3 — planned")
    return ROADMAP[start:end]


class ApprovalSectionTests(unittest.TestCase):
    def test_it_no_longer_claims_to_be_unbuilt(self) -> None:
        self.assertNotIn("planned, not built", section().lower())
        self.assertIn("shipped", section().lower())

    def test_it_says_commit_status_not_check_run(self) -> None:
        body = section()
        self.assertIn("commit status", body)
        self.assertIn("GitHub App", body,
                      "it does not say why a check run is not used, so the next reader will try one")

    def test_the_success_sentence_is_about_the_review_status(self) -> None:
        body = section()
        self.assertIn("**The review status**", body,
                      "the `success` sentence is not scoped to the review status, which is the contradiction")
        # The scoped sentence and the word it is scoped by must be in the same bullet.
        for line_block in body.split("\n- "):
            if "approvals-blocked` concludes `success`" in line_block:
                self.assertIn("review status", line_block.lower())
                break
        else:
            self.fail("the approvals-blocked sentence is gone; if it moved, move this assertion with it")

    def test_the_approvals_status_is_stated_separately_and_cannot_be_green_early(self) -> None:
        body = section()
        self.assertIn("**The approvals status**", body)
        approvals = body.split("**The approvals status**", 1)[1].split("\n- ", 1)[0]
        self.assertIn("only when the approval rules are met", approvals)
        self.assertIn("never green while an approval is outstanding", approvals.lower())
        self.assertIn("failure", approvals)
        self.assertIn("error", approvals)

    def test_incomplete_maps_to_error_and_never_pending(self) -> None:
        body = section()
        self.assertIn("`error` (D-W4)", body)
        self.assertNotIn("action_required", body,
                         "check-run vocabulary survived into a commit-status design")
        self.assertIn("never `pending`", body)

    def test_observe_writes_no_status(self) -> None:
        self.assertIn("Observe mode writes no status", section())

    def test_the_m11b_rules_are_stated(self) -> None:
        body = section()
        self.assertIn("no policy gets no status", body)
        self.assertIn("only for the head it was given on", body)
        self.assertIn("names no head", body)

    def test_observe_is_stated_as_total(self) -> None:
        body = section()
        self.assertIn("Total", body,
                      "observe is not described as unconditional, which is the rule M11b fixed")

    def test_the_release_is_named_v2_and_v3_is_only_planned(self) -> None:
        self.assertNotIn("v1.1", ROADMAP, "the Wave 2 release is v2; a stale v1.1 name survived")
        self.assertIn("## v2 — what ships", ROADMAP)
        v3 = ROADMAP.split("## v3 — planned", 1)[1].split("\n## ", 1)[0]
        self.assertIn("Not built", v3)
        self.assertIn("never merge", v3.lower())
        self.assertIn("opt-in per repository", v3.lower())

    def test_merging_stays_a_non_goal(self) -> None:
        self.assertIn("| Merging | The whole point. A human merges.", ROADMAP)

    def test_it_stays_off_by_default(self) -> None:
        self.assertIn("off by default", section().lower())

    def test_the_context_names_are_the_ones_the_code_uses(self) -> None:
        from code_shipper.review.approvals_status import APPROVALS_CONTEXT
        from code_shipper.review.status import CONTEXT as REVIEW_CONTEXT

        body = section()
        self.assertIn(f"`{REVIEW_CONTEXT}`", body)
        self.assertIn(f"`{APPROVALS_CONTEXT}`", body)

    def test_nothing_still_promises_a_check_run(self) -> None:
        """The section may *mention* check runs only to explain why it does not use one."""
        body = section().lower()
        for promise in ("required github check", "optional github check", "check whose conclusion",
                        "a new check run"):
            self.assertNotIn(promise, body, f"the section still promises {promise!r}")
        # Every mention is inside the explanation of the choice.
        self.assertEqual(body.count("check run"), 2,
                         "a mention of check runs appeared outside the 'rather than a check run' explanation")


if __name__ == "__main__":
    unittest.main()
