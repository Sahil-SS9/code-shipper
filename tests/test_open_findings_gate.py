"""M9 follow-up, item 1: an open important finding is never `clear`.

Reproduced at 78f83bc by `probe_m9_open_findings.py`: a cached rerun of the same head, and a clean
incremental pass that touched other files, both published `published_state: "clear"` with
`open_important: 1`. The gate was reading only what *this run* reported, so a run that found nothing new
declared the pull request clean — which is the same false-clean the wave was opened to remove, one level up
from the diff.

`clear` now needs both: nothing confirmed-important in this run, and nothing important still open on the PR.
"""

from __future__ import annotations

import unittest
from typing import Any

from code_shipper.review.check import conclusion_for
from code_shipper.review.decision import Decision, publish_state


def decision(**kw: Any) -> Decision:
    base: dict[str, Any] = dict(repo="o/r", pr=3, head_sha="a" * 40, requested_level="quick",
                               achieved_level="quick", complete=True)
    base.update(kw)
    return Decision(**base)


class OpenFindingsAreNeverClearTests(unittest.TestCase):
    def test_an_open_important_finding_is_findings_even_with_nothing_new_this_run(self) -> None:
        self.assertEqual(
            publish_state(decision(open_important=1)), "findings",
            "an open important finding on the pull request published as clear")
        self.assertEqual(conclusion_for("findings", complete=True), "failure")

    def test_an_open_finding_from_an_open_row_is_enough(self) -> None:
        """The record's own rows say the same thing; the two must not disagree."""
        row = {"path": "calc.py", "line": 1, "severity": "important", "title": "off by one",
               "outcome": "confirmed", "posted": False, "open": True, "fingerprint": "f1"}
        self.assertEqual(publish_state(decision(findings=(row,))), "findings")

    def test_unfinished_still_outranks_an_open_finding(self) -> None:
        """Truncated and open at once: both true, and `incomplete` is the one that can't read as settled."""
        self.assertEqual(
            publish_state(decision(open_important=1, truncated=("tail.py",))), "incomplete")

    def test_pre_existing_notes_do_not_open_the_gate(self) -> None:
        """A pre-existing issue is not this pull request's problem and does not fail its review."""
        self.assertEqual(publish_state(decision(open_pre_existing=2)), "clear")

    def test_no_open_findings_and_nothing_new_is_still_clear(self) -> None:
        self.assertEqual(publish_state(decision()), "clear")
        self.assertEqual(conclusion_for("clear", complete=True), "success")


if __name__ == "__main__":
    unittest.main()
