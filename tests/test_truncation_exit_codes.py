"""M9 follow-up, item 4: truncation must not hide a real failure.

Truncation outranking the exit code was right when truncation was the only thing wrong, and wrong the moment
anything else broke with it. Measured at 78f83bc: a run whose diff was cut off *and* whose lens failed
exited 3 — "incomplete, retry" — and a retry would have failed identically. A wrapper acting on that code
would loop, or worse, treat a broken tool as a big pull request.

So the truncation message is now identified as a value (`ReviewOutcome.truncation_note`), not by matching
text in a list: truncation alone exits 3; truncation with any other error exits 2.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from code_shipper.cli import _review_exit_code

NOTE = "diff truncated: 2 files were not shown to any lens (MAX_DIFF_CHARS cut)"


def outcome(*, truncated: tuple[str, ...] = (), errors: list[str] | None = None, complete: bool = False):
    return SimpleNamespace(
        complete=complete, findings=[], paused=False, truncated_paths=truncated,
        truncation_note=NOTE, errors=list(errors or []), unresolved_findings=[],
    )


class TruncationExitCodeTests(unittest.TestCase):
    def test_truncation_alone_is_incomplete_not_an_error(self) -> None:
        self.assertEqual(_review_exit_code(outcome(truncated=("a.py", "b.py"), errors=[NOTE])), 3)

    def test_truncation_with_a_lens_failure_is_an_error(self) -> None:
        self.assertEqual(
            _review_exit_code(outcome(truncated=("a.py", "b.py"), errors=[NOTE, "lens correctness failed: broker refused"])),
            2, "a real failure was reported as merely incomplete",
        )

    def test_truncation_with_a_verifier_failure_is_an_error(self) -> None:
        self.assertEqual(
            _review_exit_code(outcome(truncated=("a.py",), errors=["verification failed: no verdicts", NOTE])),
            2,
        )

    def test_the_note_is_recognised_whatever_the_order_of_errors(self) -> None:
        for errors in ([NOTE, "boom"], ["boom", NOTE]):
            with self.subTest(errors=errors):
                self.assertEqual(_review_exit_code(outcome(truncated=("a.py",), errors=errors)), 2)

    def test_an_error_without_truncation_is_still_two(self) -> None:
        self.assertEqual(_review_exit_code(outcome(errors=["boom"])), 2)

    def test_nothing_wrong_is_still_zero(self) -> None:
        self.assertEqual(_review_exit_code(outcome(complete=True)), 0)


if __name__ == "__main__":
    unittest.main()
