"""M8 item 3: a pass may only clear a finding in a file it actually put in front of a lens.

Measured at 4dfdd4a: an important finding open in ``end.py`` was cleared by a later pass whose diff put
``end.py`` past the ``MAX_DIFF_CHARS`` cut. The lens received the truncation notice and never received
``end.py``, and ``state.advance`` cleared the finding anyway because ``service.py`` handed it every path
in the diff.

That is a live false-success defect, not a missing feature: the product reported "clear" for a file it did
not read. The fix is that the covered set is what the prompt carried — and, so the report cannot say
otherwise, the coverage summary names the files that were cut off instead of counting them reviewed.
"""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from code_shipper.harness.base import AgentResult
from code_shipper.hosts.base import Diff, FilePatch
from code_shipper.review import engine
from code_shipper.review.cache import ReviewCache
from code_shipper.review.service import ReviewRequest, run as run_service
from code_shipper.review.state import ReviewStore

# Over MAX_DIFF_CHARS (60 000) on its own, so everything after it is cut.
WIDE = FilePatch(path="wide.py", patch="+" + "x = 1\n" * 15000)
END = FilePatch(path="end.py", patch="+def g():\n+    return 0\n")
SMALL = FilePatch(path="calc.py", patch="+def f(n):\n+    return range(n - 1)\n")


class ScriptedHarness:
    """Answers a lens with a fixed finding list, and confirms every id the verify prompt lists."""

    def __init__(self, findings: list[dict]) -> None:
        self.findings = findings
        self.calls = 0
        self.prompts: list[tuple[str, str]] = []

    def available(self):
        return True, "scripted"

    def run(self, task, env=None):
        self.calls += 1
        self.prompts.append((task.kind, task.prompt))
        if task.kind == "verify":
            ids = sorted(set(re.findall(r"- id=(\S+)", task.prompt)))
            return AgentResult(ok=True, output={"verdicts": [
                {"id": i, "verdict": "confirmed", "reason": "test double"} for i in ids]})
        return AgentResult(ok=True, output={"findings": list(self.findings)})


def important(path: str, line: int = 1) -> dict:
    return {"path": path, "line": line, "severity": "important", "title": f"defect in {path}",
            "body": "off by one", "evidence": "range(n-1)"}


class TruncatedPassTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="cs-m8-trunc-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, True))

    def review(self, head: str, files: tuple[FilePatch, ...], harness: ScriptedHarness):
        return run_service(
            ReviewRequest(repo="o/r", pr=1, head_sha=head, diff=Diff(files=files), since_diff=None,
                          level="standard", profile="standard", trigger="manual",
                          workdir=str(self.root), compare_status="ahead"),
            harness=harness, store=ReviewStore(self.root), cache=ReviewCache(self.root),
            max_reviews_per_pr=20,
        )

    def open_a_finding_in_end_py(self):
        first = self.review("c1", (END,), ScriptedHarness([important("end.py")]))
        self.assertEqual(len(first.union_important), 1, "the premise: one important finding is open")
        return first

    def test_a_pass_that_never_saw_a_file_cannot_clear_its_finding(self) -> None:
        self.open_a_finding_in_end_py()
        second = self.review("c2", (WIDE, END), ScriptedHarness([]))
        self.assertEqual(len(second.union_important), 1,
                         "a pass whose diff was cut off before this file cleared its finding anyway")

    def test_the_lens_really_did_not_see_it(self) -> None:
        """The claim above is only meaningful if the truncated file was genuinely absent."""
        harness = ScriptedHarness([])
        self.open_a_finding_in_end_py()
        self.review("c2", (WIDE, END), harness)
        lens_prompts = [p for kind, p in harness.prompts if kind != "verify"]
        self.assertTrue(lens_prompts)
        self.assertTrue(any("diff truncated" in p for p in lens_prompts),
                        "the lens should have been told the diff was cut")
        self.assertFalse(any("end.py" in p for p in lens_prompts),
                         "the lens was shown the file, so this test would prove nothing")

    def test_a_pass_that_did_see_the_file_still_clears_its_finding(self) -> None:
        """The control: the narrowing must not freeze every finding open forever."""
        self.open_a_finding_in_end_py()
        self.review("c2", (WIDE, END), ScriptedHarness([]))
        third = self.review("c3", (END,), ScriptedHarness([]))
        self.assertEqual(len(third.union_important), 0,
                         "a pass that read the file and no longer reports it must clear the finding")

    def test_the_engine_reports_which_files_reached_the_lens(self) -> None:
        text, covered = engine.diff_text_with_coverage(Diff(files=(SMALL, WIDE, END)))
        self.assertEqual(covered, ("calc.py",),
                         "only the file that fits before the cut may be reported as covered")
        self.assertIn("truncated", text)
        self.assertNotIn("end.py", text)

    def test_the_coverage_summary_names_the_files_it_did_not_show(self) -> None:
        self.open_a_finding_in_end_py()
        second = self.review("c2", (SMALL, WIDE, END), ScriptedHarness([]))
        self.assertEqual(second.coverage["reviewed"], ["calc.py"])
        self.assertEqual(second.coverage["files_reviewed"], 1)
        self.assertEqual(second.coverage["truncated"], ["wide.py", "end.py"],
                         "a file the lens never saw must be named as such, not counted reviewed")


if __name__ == "__main__":
    unittest.main()
