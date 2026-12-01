"""M8 follow-up: a review that could not show every file has not finished, so it is not a clean run.

M8 stopped the cut-off pass clearing findings and made the coverage summary tell the truth, but the run
still reported ``complete=True`` and the CLI still exited 0 — the README's word for "clean". So a pull
request too large for one prompt came back as a pass over code nobody read. That is the same false clean
M8 was opened for, one layer up.

The rule now: any truncated file makes the run incomplete (exit 3), the error names how many files were not
shown, and ``truncated_paths`` carries ``patch.path`` exactly like ``covered_paths`` so the two lists can be
compared rather than merely printed.

Measured at 4d1a53c by this module's first two tests: ``complete`` True and exit code 0.
"""

from __future__ import annotations

import re
import shutil
import tempfile
import unittest
from pathlib import Path

from code_shipper.harness.base import AgentResult
from code_shipper.hosts.base import Diff, FilePatch
from code_shipper.review.cache import ReviewCache
from code_shipper.review.service import ReviewRequest, run as run_service
from code_shipper.review.state import ReviewStore

# Sized from the real limit rather than written out: WIDE leaves only a couple of hundred characters, so
# the file *after* it is the one that is cut. That is the ordinary truncation case — most of the change
# was read, the tail was not — and it stays true if MAX_DIFF_CHARS changes.
from code_shipper.review.engine import MAX_DIFF_CHARS

WIDE = FilePatch(path="wide.py", patch="+" + "x = 1\n" * ((MAX_DIFF_CHARS - 300) // 6))
END = FilePatch(path="end.py", patch="+" + "y = 1\n" * 60)
ALSO_CUT = FilePatch(path="also_cut.py", patch="+z = 2\n")
SMALL = FilePatch(path="calc.py", patch="+def f(n):\n+    return range(n - 1)\n")


class QuietHarness:
    """A lens that finds nothing, which is what makes a cut-off pass look clean."""

    def __init__(self) -> None:
        self.verifications = 0

    def available(self):
        return True, "scripted"

    def run(self, task, env=None):
        if task.kind == "verify":
            self.verifications += 1
            ids = sorted(set(re.findall(r"- id=(\S+)", task.prompt)))
            return AgentResult(ok=True, output={"verdicts": [
                {"id": i, "verdict": "confirmed", "reason": "test double"} for i in ids]})
        return AgentResult(ok=True, output={"findings": []})


class TruncatedRunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="cs-m9-trunc-"))
        self.addCleanup(lambda: shutil.rmtree(self.root, True))

    def review(self, files: tuple[FilePatch, ...], *, head: str = "a" * 40):
        return run_service(
            ReviewRequest(repo="o/r", pr=1, head_sha=head, diff=Diff(files=files), since_diff=None,
                          level="standard", profile="standard", trigger="manual",
                          workdir=str(self.root), compare_status="ahead"),
            harness=QuietHarness(), store=ReviewStore(self.root), cache=ReviewCache(self.root),
            max_reviews_per_pr=20,
        )

    def test_a_pass_that_could_not_show_every_file_is_not_complete(self) -> None:
        result = self.review((WIDE, END))
        self.assertEqual(result.outcome.truncated_paths, ("end.py",),
                         "the cut file must be named by its path, and only the cut file")
        self.assertFalse(result.outcome.complete,
                         "a run that never showed end.py reported itself complete")

    def test_the_exit_code_is_incomplete_not_clean(self) -> None:
        from code_shipper.cli import _review_exit_code

        result = self.review((WIDE, END))
        self.assertEqual(_review_exit_code(result.outcome), 3,
                         "0 would tell a wrapper the review was clean")

    def test_the_error_says_one_file_was_not_shown(self) -> None:
        result = self.review((WIDE, END))
        joined = " | ".join(result.outcome.errors)
        self.assertIn("1 file was not shown", joined, f"errors did not name the count: {joined!r}")

    def test_the_error_counts_every_file_that_was_cut(self) -> None:
        result = self.review((WIDE, END, ALSO_CUT))
        joined = " | ".join(result.outcome.errors)
        self.assertIn("2 files were not shown", joined, f"errors did not name the count: {joined!r}")

    def test_truncated_and_covered_paths_use_the_same_kind_of_name(self) -> None:
        renamed = FilePatch(path="new.py", old_path="old.py", status="renamed",
                            patch="+" + "z = 3\n" * 15000)
        result = self.review((SMALL, renamed))
        self.assertIn("new.py", result.outcome.truncated_paths)
        self.assertNotIn("old.py -> new.py", result.outcome.truncated_paths,
                         "truncated_paths must carry patch.path, as covered_paths does")

    def test_a_pass_that_showed_everything_stays_complete(self) -> None:
        result = self.review((SMALL,))
        self.assertEqual(result.outcome.truncated_paths, ())
        self.assertTrue(result.outcome.complete)
        self.assertEqual(result.outcome.errors, [])
        from code_shipper.cli import _review_exit_code

        self.assertEqual(_review_exit_code(result.outcome), 0)


if __name__ == "__main__":
    unittest.main()
