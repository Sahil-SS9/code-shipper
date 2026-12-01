"""M9 follow-up, items 2 and 3: the record describes the pull request, and counts each finding once.

Two defects, both reproduced at 78f83bc with `probe_m9_open_findings.py`:

- A cache **hit** wrote an empty outcome, so the record lost the findings the cached review had reported.
  The cache entry now carries the decision the review produced; a hit rebuilds from it and re-reads the open
  counts from state, because those belong to the pull request now rather than to the run that found them.
  An incremental pass that reports nothing keeps rows for what is still open, for the same reason.
- Two lenses reporting one bug gave `confirmed_important: 2`. Rows are now de-duplicated by the same
  fingerprint state uses, so a number in the record means what it says.
"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from code_shipper.harness.base import AgentResult
from code_shipper.hosts.base import Diff, FilePatch
from code_shipper.review.cache import ReviewCache
from code_shipper.review.decision import Decision, DecisionStore
from code_shipper.review.service import ReviewRequest, run as run_service
from code_shipper.review.state import ReviewStore

CALC = Diff(files=(FilePatch(path="calc.py", patch="+def f(n):\n+    return range(n - 1)\n"),))
OTHER = Diff(files=(FilePatch(path="util.py", patch="+def g(n):\n+    return n + 1\n"),))
BUG = {"path": "calc.py", "line": 1, "severity": "important", "title": "off by one",
       "body": "range(n-1) skips the last element", "evidence": "range(n-1)"}


class BatchHarness:
    """Returns ``batches[i]`` on the i-th lens call; confirms every verdict it is asked for."""

    def __init__(self, batches: list[list[dict]]) -> None:
        self.batches = list(batches)
        self.calls = 0

    def available(self):
        return True, "scripted"

    def run(self, task, env=None):
        self.calls += 1
        if task.kind == "verify":
            import re

            ids = sorted(set(re.findall(r"- id=(\S+)", task.prompt)))
            return AgentResult(ok=True, output={"verdicts": [
                {"id": i, "verdict": "confirmed", "reason": "scripted"} for i in ids]})
        return AgentResult(ok=True, output={"findings": self.batches.pop(0) if self.batches else []})


class RecordDescribesThePullRequestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="cs-m10-record-"))
        self.addCleanup(lambda: shutil.rmtree(self.root, ignore_errors=True))
        self.store = ReviewStore(self.root)

    def review(self, harness, *, diff: Diff = CALC, head: str = "a" * 40, level: str = "quick",
               since: Diff | None = None):
        return run_service(
            ReviewRequest(repo="o/r", pr=3, head_sha=head, diff=diff, since_diff=since, level=level,
                          profile="standard", trigger="manual", workdir=str(self.root),
                          compare_status="ahead"),
            harness=harness, store=self.store, cache=ReviewCache(self.root), max_reviews_per_pr=20,
        )

    def record(self) -> Decision:
        record = DecisionStore(self.root).load("o/r", 3)
        assert record is not None, "no decision record was written"
        return record

    def test_a_cached_rerun_records_the_findings_it_cached(self) -> None:
        self.review(BatchHarness([[BUG]]))
        second = self.review(BatchHarness([[BUG]]))
        self.assertTrue(second.cached)
        self.assertEqual(second.model_calls, 0)
        record = self.record()
        self.assertTrue(record.cached)
        self.assertEqual(record.published_state, "findings", "a cached rerun published as clear")
        self.assertGreaterEqual(record.confirmed_important, 1, "the cached review's finding was lost")
        self.assertTrue(record.covered, "the record lost the coverage the cached run had")
        self.assertIn("calc.py", record.covered)

    def test_a_cached_rerun_still_reports_the_head_it_is_about(self) -> None:
        self.review(BatchHarness([[BUG]]))
        self.review(BatchHarness([]), head="d" * 40)   # a different head cannot be a hit
        record = self.record()
        self.assertEqual(record.head_sha, "d" * 40)

    def test_an_incremental_clean_pass_records_the_still_open_finding(self) -> None:
        self.review(BatchHarness([[BUG]]), head="a" * 40)
        state = self.store.load("o/r", 3)
        state.last_reviewed_head = "b" * 40
        self.store.save(state)
        self.review(BatchHarness([[]]), diff=OTHER, head="a" * 40, since=OTHER)
        record = self.record()
        self.assertTrue(record.incremental)
        self.assertEqual(record.published_state, "findings", "a clean incremental pass published as clear")
        self.assertEqual(record.open_important, 1)
        open_rows = [row for row in record.findings if row.get("open")]
        self.assertEqual(len(open_rows), 1, "the still-open finding is not in the record")
        self.assertEqual(open_rows[0]["path"], "calc.py")
        self.assertFalse(open_rows[0]["posted"])

    def test_one_bug_reported_by_two_lenses_is_counted_once(self) -> None:
        # The same finding twice in one batch is how the probe produced confirmed_important: 2.
        self.review(BatchHarness([[BUG, dict(BUG)]]))
        record = self.record()
        self.assertEqual(record.confirmed_important, 1,
                         f"one bug counted {record.confirmed_important} times")
        self.assertEqual(len(record.findings), 1)

    def test_each_row_carries_the_identity_state_uses(self) -> None:
        self.review(BatchHarness([[BUG]]))
        state = self.store.load("o/r", 3)
        record = self.record()
        row_prints = {row["fingerprint"] for row in record.findings}
        self.assertTrue(row_prints)
        self.assertEqual(row_prints, set(state.open_all),
                         "the record's identities and the state's disagree, so neither can be trusted")


if __name__ == "__main__":
    unittest.main()
