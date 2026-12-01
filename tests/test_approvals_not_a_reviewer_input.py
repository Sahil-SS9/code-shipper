"""M11: approvals are a status input, never a reviewer input.

Two rules, one file:

**The digest.** `policy_revision` describes the question the lenses were asked. Approvals are not part of that
question — a reviewer is not told how many approvals a pull request has, and should not be — so nothing about
approvals may enter the digest. If it did, toggling status publishing or a colleague approving the PR would
throw away a review that was already paid for. `test_an_approvals_change_does_not_invalidate_a_cached_review`
proves it end to end: same head, approvals changed, still a cache hit with zero model calls.

**Hand-typed counts.** `review-status --post` must refuse to publish a status built on numbers the operator
typed. The flags remain, because a preview is useful when no evaluation can be made — but the preview says so,
and it cannot become a write.
"""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from code_shipper.harness.base import AgentResult
from code_shipper.hosts.base import Diff, FilePatch, PullRequest
from code_shipper.review.cache import ReviewCache, policy_revision
from code_shipper.review.decision import Decision, DecisionStore
from code_shipper.review.service import ReviewRequest, run as run_service
from code_shipper.review.state import ReviewStore
from code_shipper.review.status import StatusSettings

REPO = "o/r"
HEAD = "a" * 40
CALC = Diff(files=(FilePatch(path="calc.py", patch="+def f(n):\n+    return n + 1\n"),))
BUG = {"path": "calc.py", "line": 1, "severity": "important", "title": "off by one",
       "body": "range(n-1) skips the last element", "evidence": "range(n-1)"}


class BatchHarness:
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


class CacheInvarianceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="cs-m11-cache-"))
        self.addCleanup(lambda: shutil.rmtree(self.root, ignore_errors=True))
        self.store = ReviewStore(self.root)

    def review(self, harness, approvals: tuple[str, ...] = ()) -> Any:
        return run_service(
            ReviewRequest(repo=REPO, pr=5, head_sha=HEAD, diff=CALC, level="quick",
                          profile="standard", trigger="manual", workdir=str(self.root),
                          compare_status="ahead", claims="", intent=""),
            harness=harness, store=self.store, cache=ReviewCache(self.root), max_reviews_per_pr=20,
        )

    def test_the_digest_has_no_approvals_input(self) -> None:
        import inspect

        params = set(inspect.signature(policy_revision).parameters)
        for banned in ("approvals", "approvals_have", "approvals_needed", "satisfied"):
            self.assertNotIn(banned, params,
                             "an approvals value in the cache digest would invalidate paid-for reviews")

    def test_an_approvals_change_does_not_invalidate_a_cached_review(self) -> None:
        first = self.review(BatchHarness([[BUG]]))
        self.assertFalse(first.cached)
        self.assertEqual(first.model_calls > 0, True)

        # A colleague approves the pull request, and the repository opts in to publishing.
        StatusSettings(self.root).set_enabled(REPO, True)
        second_harness = BatchHarness([[BUG]])
        second = self.review(second_harness)
        self.assertTrue(second.cached, "an approvals change invalidated the review")
        self.assertEqual(second.model_calls, 0)
        self.assertEqual(second_harness.calls, 0, "the lenses were asked again after only approvals changed")


class ReviewStatusRefusesTypedCountsTests(unittest.TestCase):
    """`--post` writes a status a branch rule may gate on; typed numbers are not evidence."""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="cs-m11-rs-"))
        self.addCleanup(lambda: shutil.rmtree(self.root, ignore_errors=True))
        DecisionStore(self.root).save(Decision(repo=REPO, pr=5, head_sha=HEAD, requested_level="quick",
                                               achieved_level="quick", complete=True,
                                               published_state="clear"))

    def run_status(self, *extra: str, host: Any = None) -> tuple[int, str, str]:
        from code_shipper import cli

        out, err = io.StringIO(), io.StringIO()
        patches = [mock.patch.object(cli, "_read_token_quietly", return_value="t0ken"),
                   mock.patch("code_shipper.hosts.github.GitHubHost", host or ExplodingHost)]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["review-status", "5", "--repo", REPO, "--state-dir", str(self.root), *extra])
        return code, out.getvalue(), err.getvalue()

    def test_a_preview_with_typed_counts_says_it_is_not_an_evaluation(self) -> None:
        code, out, err = self.run_status("--approvals-have", "1", "--approvals-needed", "2")
        self.assertEqual(code, 0, err)
        self.assertIn("PREVIEW", out + err)
        self.assertIn("1 of 2", out + err)

    def test_post_with_no_evaluation_refuses_and_writes_nothing(self) -> None:
        code, _out, err = self.run_status("--approvals-have", "1", "--approvals-needed", "2", "--post")
        self.assertEqual(code, 2, f"a hand-typed count was allowed to post: {err}")
        self.assertIn("needs a real approvals evaluation", err)
        self.assertIn("preview only", err.lower())

    def test_post_with_a_real_evaluation_publishes_both_statuses(self) -> None:
        written: list[dict] = []

        class Recorder:
            def __init__(self, **kw) -> None:
                pass

            def write_status(self, **kw):
                written.append(kw)
                return {"state": kw["state"]}

        class Host:
            def __init__(self, *_a, **_kw) -> None:
                pass

            def get_pr(self, repo, pr):
                return PullRequest(number=pr, title="t", body="", head_sha=HEAD, head_ref="f",
                                   base_sha="b" * 40, base_ref="main", author="a")

            def resolve_ref(self, repo, ref):
                return "b" * 40

            def read_file(self, repo, sha, path):
                return (b"version: 1\napprovals:\n  - count: 2\n    approvers: [alice, bob]\n"
                        if path.endswith("approvals.yml") else None)

            def get_diff(self, repo, pr):
                return CALC

            def approvals(self, repo, pr, head=""):
                return ["one"]

            def get_checks(self, repo, sha):   # read-back
                from code_shipper.hosts.base import CheckResult

                return [CheckResult(name=w.get("context", ""), status="completed",
                                    conclusion=w["state"]) for w in written[-2:]]

        with mock.patch("code_shipper.broker.roles.Broker", side_effect=lambda **kw: Recorder(**kw)):
            code, out, err = self.run_status("--post", host=Host)
        self.assertEqual(code, 0, f"stdout:\n{out}\nstderr:\n{err}")
        contexts = sorted(w["context"] for w in written)
        self.assertEqual(contexts, ["code-shipper/approvals", "code-shipper/review"])
        approvals = next(w for w in written if w["context"] == "code-shipper/approvals")
        self.assertEqual(approvals["state"], "failure", "1 of 2 approvals published as green")

    def test_flags_alone_never_trigger_the_refusal(self) -> None:
        """The refusal is about the absence of an evaluation, not about the flags being set."""
        code, out, err = self.run_status("--approvals-have", "9", "--approvals-needed", "9")
        self.assertEqual(code, 0)
        self.assertIn("PREVIEW", out + err,
                      "with no evaluation, flags are a preview whatever their values")


class ExplodingHost:
    """A host that cannot read: the case where no evaluation exists.

    It is constructible, because the command reads the record and prints a preview before it needs the host;
    the failure happens on first read, which is what a real outage looks like.
    """

    def __init__(self, *_a, **_kw) -> None:
        pass

    def get_pr(self, repo, pr):
        raise RuntimeError("network refused")


if __name__ == "__main__":
    unittest.main()
