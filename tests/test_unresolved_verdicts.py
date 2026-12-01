"""M8 item 4: a verifier that answers nothing has not verified anything.

Measured at 4dfdd4a: three findings were raised, the verifier returned ``{"verdicts": []}``, and the run
reported ``complete=True`` with no errors — so the product called a pass on findings nobody had judged, and
the CLI exited 0 (clean).

The rule now: ``unsure`` and ``refuted`` are decisions and keep their behaviour (finding dropped, run still
complete). Silence is not a decision. A finding with no verdict is recorded as unresolved and the run is
incomplete, which is exit 3 — never exit 2, which means "the review errored", and never exit 0, which means
"clean". It is still never posted on trust: only a "confirmed" verdict puts a finding in the comment.
"""

from __future__ import annotations

import re
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any

from code_shipper.harness.base import AgentResult
from code_shipper.hosts.base import Diff, FilePatch
from code_shipper.review.engine import review as run_review
from code_shipper.review.verify import Finding, Verdict, apply_verdicts, parse_verdicts, unverdicted

DIFF = Diff(files=(FilePatch(path="calc.py", patch="+def f(n):\n+    return range(n - 1)\n"),))


def finding(ident: str) -> Finding:
    return Finding(id=ident, path="calc.py", line=1, severity="important", title=f"defect {ident}",
                   body="off by one", evidence="range(n-1)", lens="correctness")


def payload(path: str = "calc.py") -> dict:
    return {"path": path, "line": 1, "severity": "important", "title": f"defect in {path}",
            "body": "off by one", "evidence": "range(n-1)"}


class Harness:
    """A lens that reports ``findings``; a verifier that answers ``verdict`` for the ids it is given.

    ``answer`` is the number of listed ids to answer, so "one of the two" is expressible. ``verdict=None``
    answers nothing at all, which is the defect this file is about.
    """

    def __init__(self, findings: list[dict], verdict: str | None = None, answer: int | None = None):
        self.findings = findings
        self.verdict = verdict
        self.answer = answer

    def available(self):
        return True, "scripted"

    def run(self, task, env=None):
        if task.kind != "verify":
            return AgentResult(ok=True, output={"findings": list(self.findings)})
        ids = sorted(set(re.findall(r"- id=(\S+)", task.prompt)))
        if self.answer is not None:
            ids = ids[: self.answer]
        if self.verdict is None:
            return AgentResult(ok=True, output={"verdicts": []})
        return AgentResult(ok=True, output={"verdicts": [
            {"id": i, "verdict": self.verdict, "reason": "test double"} for i in ids]})


class RunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="cs-m8-verify-"))
        self.addCleanup(lambda: shutil.rmtree(self.root, True))

    def review(self, harness: Any):
        # `quick` is a single lens, so one payload makes exactly one finding and the counts below are
        # exact. Verification still runs at quick (FR-R2), which is the behaviour under test.
        return run_review(diff=DIFF, harness=harness, level="quick", workdir=str(self.root))


class SilenceIsNotAVerdictTests(RunTests):
    def test_a_verifier_that_answers_nothing_makes_the_run_incomplete(self) -> None:
        outcome = self.review(Harness([payload()], verdict=None))
        self.assertEqual(outcome.raw_findings, 1)
        self.assertEqual(outcome.unresolved, 1, "the unjudged finding must be recorded, not forgotten")
        self.assertFalse(outcome.complete,
                         "a run whose findings were never judged reported itself complete")

    def test_the_exit_code_is_incomplete_not_error_and_not_clean(self) -> None:
        from code_shipper.cli import _review_exit_code

        outcome = self.review(Harness([payload()], verdict=None))
        self.assertEqual(_review_exit_code(outcome), 3,
                         "3 = incomplete; 2 would say the review errored, 0 would say it was clean")

    def test_silence_is_never_confirmation(self) -> None:
        outcome = self.review(Harness([payload()], verdict=None))
        self.assertEqual(outcome.confirmed, 0)
        self.assertEqual(outcome.findings, [], "an unjudged finding must never be posted")

    def test_one_answer_for_two_findings_still_leaves_one_unresolved(self) -> None:
        outcome = self.review(Harness([payload("a.py"), payload("b.py")], verdict="confirmed", answer=1))
        self.assertEqual(outcome.confirmed, 1, "the answered finding is still posted")
        self.assertEqual(outcome.unresolved, 1)
        self.assertFalse(outcome.complete)


class ADecisionIsNotSilenceTests(RunTests):
    def test_unsure_is_a_decision(self) -> None:
        outcome = self.review(Harness([payload()], verdict="unsure"))
        self.assertTrue(outcome.complete, "unsure is an answer: the run finished")
        self.assertEqual(outcome.unresolved, 0)
        self.assertEqual(outcome.confirmed, 0, "unsure must not post the finding")

    def test_refuted_is_a_decision(self) -> None:
        outcome = self.review(Harness([payload()], verdict="refuted"))
        self.assertTrue(outcome.complete)
        self.assertEqual(outcome.unresolved, 0)
        self.assertEqual(outcome.confirmed, 0)


class UnresolvedHelperTests(unittest.TestCase):
    def test_every_finding_with_a_verdict_is_decided(self) -> None:
        found = [finding("a"), finding("b"), finding("c")]
        verdicts = [Verdict("a", "confirmed"), Verdict("b", "refuted"), Verdict("c", "unsure")]
        self.assertEqual(unverdicted(found, verdicts), [])

    def test_a_missing_entry_is_unresolved(self) -> None:
        self.assertEqual([f.id for f in unverdicted([finding("a")], [])], ["a"])

    def test_an_unparsed_verdict_sounds_like_silence(self) -> None:
        """`parse_verdicts` drops a malformed entry, so its finding is undecided rather than judged."""
        verdicts = parse_verdicts({"verdicts": [{"id": "a", "verdict": "maybe"}]})
        self.assertEqual(verdicts, [])
        self.assertEqual([f.id for f in unverdicted([finding("a")], verdicts)], ["a"])

    def test_apply_verdicts_is_unchanged(self) -> None:
        self.assertEqual(apply_verdicts([finding("a")], []), [])


if __name__ == "__main__":
    unittest.main()
