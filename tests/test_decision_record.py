"""M9 item 1: one durable decision per revision, written by the run that made it.

M8 left the review's conclusion spread across a comment body, a state file and a cache entry, none of which
says what was asked, what was read, or what happened to each finding. M9's status publication and M12's
approval both need that answer to be a record rather than a re-derivation.

The record is built by a pure function from the run, written atomically, and round-trips through the state
directory. These tests use the real service path, so they fail if the wiring is missing rather than only if
the dataclass is wrong.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from code_shipper.harness.base import AgentResult
from code_shipper.hosts.base import Diff, FilePatch
from code_shipper.review.cache import ReviewCache
from code_shipper.review.decision import (CONFIRMED, DROPPED, UNRESOLVED, Decision,
                                          DecisionStore, build)
from code_shipper.review.service import ReviewRequest, run as run_service
from code_shipper.review.state import ReviewStore

SMALL = Diff(files=(FilePatch(path="calc.py", patch="+def f(n):\n+    return range(n - 1)\n"),))


def finding(path: str = "calc.py", severity: str = "important") -> dict:
    return {"path": path, "line": 1, "severity": severity, "title": f"defect in {path}",
            "body": "off by one", "evidence": "range(n-1)"}


class ScriptedHarness:
    """A lens reporting ``findings``; a verifier answering ``verdicts`` for the ids it is given."""

    def __init__(self, findings: list[dict], verdicts: list[dict] | None = None) -> None:
        self.findings = findings
        self.verdicts = verdicts
        self.calls = 0

    def available(self):
        return True, "scripted"

    def run(self, task, env=None):
        self.calls += 1
        if task.kind == "verify":
            import re

            listed = sorted(set(re.findall(r"- id=(\S+)", task.prompt)))
            if self.verdicts is None:
                return AgentResult(ok=True, output={"verdicts": []})
            return AgentResult(ok=True, output={"verdicts": [
                {"id": i, "verdict": v, "reason": "test double"} for i, v in zip(listed, self.verdicts)]})
        return AgentResult(ok=True, output={"findings": list(self.findings)})


class DecisionRecordTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="cs-m9-decision-"))
        self.addCleanup(lambda: shutil.rmtree(self.root, ignore_errors=True))
        self.store = ReviewStore(self.root)

    def review(self, *, harness, diff: Diff = SMALL, head: str = "a" * 40, level: str = "quick",
               base: str = "b" * 40):
        return run_service(
            ReviewRequest(repo="o/r", pr=7, head_sha=head, base_sha=base, diff=diff, since_diff=None,
                          level=level, profile="standard", trigger="manual", workdir=str(self.root),
                          compare_status="ahead"),
            harness=harness, store=self.store, cache=ReviewCache(self.root), max_reviews_per_pr=20,
        )

    def record(self) -> Decision | None:
        return DecisionStore(self.root).load("o/r", 7)

    def test_a_run_with_a_store_writes_a_decision(self) -> None:
        result = self.review(harness=ScriptedHarness([finding()], ["confirmed"]))
        record = self.record()
        self.assertIsNotNone(record, "the run did not write a decision record")
        assert record is not None
        self.assertEqual((record.repo, record.pr), ("o/r", 7))
        self.assertEqual(record.head_sha, "a" * 40)
        self.assertEqual(record.base_sha, "b" * 40)
        self.assertEqual(record.requested_level, "quick")
        self.assertEqual(record.achieved_level, result.outcome.level)
        self.assertTrue(record.complete)
        self.assertEqual(record.confirmed_important, 1)

    def test_the_record_says_what_was_read_and_what_was_not(self) -> None:
        from code_shipper.review.engine import MAX_DIFF_CHARS

        wide = FilePatch(path="wide.py", patch="+" + "x = 1\n" * ((MAX_DIFF_CHARS - 300) // 6))
        tail = FilePatch(path="tail.py", patch="+" + "y = 1\n" * 60)
        self.review(harness=ScriptedHarness([]), diff=Diff(files=(wide, tail)))
        record = self.record()
        assert record is not None
        self.assertEqual(record.covered, ("wide.py",))
        self.assertEqual(record.truncated, ("tail.py",))
        self.assertFalse(record.complete)
        self.assertIn("never reached a lens", record.unfinished_because)

    def test_every_finding_gets_an_outcome(self) -> None:
        harness = ScriptedHarness([finding("a.py"), finding("b.py")], ["confirmed"])
        self.review(harness=harness)
        record = self.record()
        assert record is not None
        outcomes = sorted(row["outcome"] for row in record.findings)
        self.assertEqual(outcomes, [CONFIRMED, UNRESOLVED],
                         f"expected one confirmed and one unresolved, got {outcomes}")
        self.assertEqual(record.unresolved, 1)
        self.assertFalse(record.complete)

    def test_a_refuted_finding_is_recorded_as_dropped(self) -> None:
        self.review(harness=ScriptedHarness([finding("a.py")], ["refuted"]))
        record = self.record()
        assert record is not None
        self.assertEqual([row["outcome"] for row in record.findings], [DROPPED])
        self.assertTrue(record.complete, "a decided finding is not an unfinished run")

    def test_open_findings_keep_pre_existing_apart_from_change_introduced(self) -> None:
        self.review(harness=ScriptedHarness([finding("a.py")], ["confirmed"]))
        self.review(harness=ScriptedHarness([finding("b.py", "pre_existing")], ["confirmed"]),
                    head="c" * 40)
        record = self.record()
        assert record is not None
        self.assertEqual(record.open_pre_existing, 1)
        self.assertGreaterEqual(record.open_important, 1)

    def test_the_record_round_trips_through_the_state_directory(self) -> None:
        self.review(harness=ScriptedHarness([finding()], ["confirmed"]))
        store = DecisionStore(self.root)
        first = store.load("o/r", 7)
        assert first is not None
        path = store._path("o/r", 7)
        on_disk = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(Decision.from_dict(on_disk), first)
        self.assertEqual(Decision.from_dict(first.as_dict()), first)
        self.assertEqual(on_disk["head_sha"], "a" * 40)

    def test_a_cached_run_still_writes_a_record_and_says_it_was_cached(self) -> None:
        self.review(harness=ScriptedHarness([]))
        second = self.review(harness=ScriptedHarness([]))
        self.assertTrue(second.cached)
        record = self.record()
        assert record is not None
        self.assertTrue(record.cached, "the record must say the answer came from the cache")

    def test_build_is_pure_and_takes_the_clock(self) -> None:
        result = self.review(harness=ScriptedHarness([]))
        request = ReviewRequest(repo="o/r", pr=7, head_sha="a" * 40, diff=SMALL, level="quick")
        first = build(result, request, now=1000.0)
        second = build(result, request, now=1000.0)
        self.assertEqual(first, second)
        self.assertEqual(first.created_at, 1000.0)

    def test_the_record_names_why_a_run_ran_out_of_time(self) -> None:
        result = self.review(harness=ScriptedHarness([]))
        result.outcome.complete = False
        result.outcome.errors = ["lens correctness failed: hermes timed out after 300s"]
        record = build(result, ReviewRequest(repo="o/r", pr=7, head_sha="a" * 40, diff=SMALL))
        self.assertTrue(record.timed_out)
        self.assertIn("ran out of time", record.unfinished_because)


if __name__ == "__main__":
    unittest.main()
