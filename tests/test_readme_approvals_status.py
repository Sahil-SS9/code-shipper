"""Release docs: the README describes the approvals status the code actually publishes.

M10 and M11 shipped a second status and the README never mentioned it, so the documented product and the shipped
one had drifted. These assertions are the drift alarm: every row of the README table has to match a mapping the
code implements, and the two counting rules have to be stated where a reader will look for them.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from code_shipper.review.approvals_status import (APPROVALS_CONTEXT, ApprovalCheck,
                                                  approvals_status_for, state_for)

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")


def section() -> str:
    start = README.index("### Require your approval rules as their own status")
    end = README.index("Surfaces: a scriptable CLI")
    return README[start:end]


class ReadmeTests(unittest.TestCase):
    def test_it_names_the_context_the_code_uses(self) -> None:
        self.assertIn(f"`{APPROVALS_CONTEXT}`", section())

    def test_every_state_in_the_table_exists_in_the_mapping(self) -> None:
        body = section()
        for state in ("success", "failure", "error"):
            self.assertIn(f"`{state}`", body)
        # and the two "nothing written" rows
        self.assertEqual(body.count("nothing written"), 2,
                         "the table must say both reasons a status is not written")

    def test_the_documented_rows_match_the_code(self) -> None:
        cases = {
            "met": ApprovalCheck(head_sha="a" * 40, required=2, present=2, satisfied=True),
            "needed": ApprovalCheck(head_sha="a" * 40, required=2, present=1),
            "blocked": ApprovalCheck(head_sha="a" * 40, required=1, present=0, blocked=True,
                                     block_reason="a draft"),
            "unevaluable": ApprovalCheck(head_sha="a" * 40, evaluated=False, errors=("bad policy",)),
            "absent": ApprovalCheck(head_sha="a" * 40, policy_absent=True),
            "observe": ApprovalCheck(head_sha="a" * 40, observe_only=True),
        }
        expected = {"met": "success", "needed": "failure", "blocked": "failure",
                    "unevaluable": "error", "absent": None, "observe": None}
        for name, check in cases.items():
            with self.subTest(name):
                self.assertEqual(state_for(check), expected[name],
                                 f"the README's {name} row does not match the code")
                payload = approvals_status_for(check)
                self.assertEqual(payload is None, expected[name] is None)

    def test_it_states_both_counting_rules(self) -> None:
        body = section()
        self.assertIn("latest", body)
        self.assertIn("current head", body)

    def test_it_says_stale_approvals_are_shown_not_hidden(self) -> None:
        self.assertIn("not counted for this head", section())

    def test_it_says_review_status_refuses_typed_counts(self) -> None:
        body = section()
        self.assertIn("preview", body)
        self.assertIn("not evidence", body)

    def test_no_approval_language_creeps_into_the_documented_descriptions(self) -> None:
        """The README quotes descriptions verbatim; those quotes have to survive the forbidden-word rule."""
        from code_shipper.review.approvals_status import DESCRIPTION_LIMIT

        for quoted in re.findall(r"\\| `?Approvals [^|]*\\|", section()):
            text = quoted.strip("| ").strip("`")
            self.assertLessEqual(len(text), DESCRIPTION_LIMIT)
            for word in ("approved", "approve", "merge", "lgtm"):
                self.assertNotIn(word, text.lower(), f"{quoted!r} uses forbidden language")


if __name__ == "__main__":
    unittest.main()
