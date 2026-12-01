"""M11b item C: a check that names no head can never be a pass.

`ApprovalCheck()` defaults `head_sha=""`. M11's `state_for` never looked at it, so a check with no head and
`satisfied: True` mapped to `success` — a payload about no commit. It could not actually be written, because
`_publish_approvals` skipped anything whose head was empty, so the system was safe by accident: two rules in two
places, one of them not written down.

Now the mapping refuses to produce a green light for a headless check, the description agrees with the state
("Approvals not evaluated … (the check names no head)", not "Approvals met · 1 of 1" beside an error), and the
write path says which rule stopped it.
"""

from __future__ import annotations

import itertools
import unittest

from code_shipper.review.approvals_status import ApprovalCheck, approvals_status_for, state_for


class HeadlessTests(unittest.TestCase):
    def test_no_headless_check_is_ever_green(self) -> None:
        for (required, present, satisfied, blocked) in itertools.product((0, 1, 2), (0, 1, 2),
                                                                        (True, False), (True, False)):
            if present > required:
                continue
            c = ApprovalCheck(head_sha="", required=required, present=present, satisfied=satisfied,
                             blocked=blocked)
            self.assertNotEqual(state_for(c), "success", f"a headless check went green: {c}")

    def test_a_headless_check_that_would_have_passed_is_an_error(self) -> None:
        c = ApprovalCheck(head_sha="", required=1, present=1, satisfied=True)
        self.assertEqual(state_for(c), "error")
        payload = approvals_status_for(c)
        assert payload is not None
        self.assertEqual(payload["state"], "error")

    def test_the_description_agrees_with_the_error_state(self) -> None:
        payload = approvals_status_for(ApprovalCheck(head_sha="", required=1, present=1, satisfied=True))
        assert payload is not None
        lowered = payload["description"].lower()
        self.assertIn("not a pass", lowered)
        self.assertIn("no head", lowered)
        for contradiction in ("approvals met", "of 1"):
            self.assertNotIn(contradiction, lowered,
                             "an error status carried an approval-sounding description")

    def test_the_write_path_says_which_rule_stopped_it(self) -> None:
        from code_shipper.cli import _publish_approvals

        class Host:
            def get_checks(self, repo, sha):  # pragma: no cover
                raise AssertionError("read back after nothing was written")

        line = _publish_approvals(token="t", repo="o/r", pr=1, head="a" * 40,
                                  approvals=ApprovalCheck(head_sha="", required=1, present=1,
                                                          satisfied=True), host=Host())
        self.assertIn("names no head", line)

    def test_a_real_head_is_unaffected(self) -> None:
        payload = approvals_status_for(ApprovalCheck(head_sha="a" * 40, required=1, present=1,
                                                     satisfied=True))
        assert payload is not None
        self.assertEqual(payload["state"], "success")


if __name__ == "__main__":
    unittest.main()
