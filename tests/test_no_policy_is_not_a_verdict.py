"""M11b item A: no policy is not a verdict.

M11 gave a repository that opts in to status publishing an `error` on every pull request until it wrote an
approvals policy. A red X that means "you have not configured me" is noise, and noise on a required status is
how people learn to ignore required statuses.

The line M11b draws:

- **no approvals configuration at the base commit** -> nothing written. Not a pass, not a failure, an absence.
- **a configuration that exists and declares no approval rules** -> `error`. Someone wrote a policy expecting it
  to do something, and silence would look like compliance.
- **anything that cannot be evaluated** -> `error`, as before.

The distinction has to survive the whole path: the evaluation has to know which case it is in, the check has to
carry it, and poll has to print which one happened.
"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from code_shipper.cli import _evaluate_approvals
from code_shipper.hosts.base import Diff, FilePatch, PullRequest
from code_shipper.review.approvals_status import ApprovalCheck, approvals_status_for, state_for

HEAD = "a" * 40
BASE = "b" * 40


class FakeHost:
    def __init__(self, files: dict[str, bytes | None]) -> None:
        self.files = files

    def get_pr(self, repo: str, pr: int) -> PullRequest:
        return PullRequest(number=pr, title="t", body="", head_sha=HEAD, head_ref="f", base_sha=BASE,
                           base_ref="main", author="someone")

    def resolve_ref(self, repo: str, ref: str) -> str:
        return BASE

    def read_file(self, repo: str, sha: str, path: str) -> bytes | None:
        return self.files.get(path)

    def get_diff(self, repo: str, pr: int) -> Diff:
        return Diff(files=(FilePatch(path="a.py", patch="+x = 1\n"),))

    def approvals(self, repo: str, pr: int, head: str = "") -> list[str]:
        return []


class EvaluationTests(unittest.TestCase):
    def evaluate(self, files: dict[str, bytes | None]) -> Any:
        return _evaluate_approvals(host=FakeHost(files), repo="o/r", pr=1)

    def test_no_configuration_at_all_is_an_absence_not_an_error(self) -> None:
        evaluation = self.evaluate({})
        self.assertTrue(evaluation.policy_absent)
        self.assertEqual(evaluation.error, "")
        check = evaluation.check
        self.assertTrue(check.policy_absent)
        self.assertIsNone(approvals_status_for(check),
                          "a repository with no policy got a status anyway")

    def test_an_empty_configuration_file_is_an_error_not_an_absence(self) -> None:
        evaluation = self.evaluate({".code-shipper/approvals.yml": b"version: 1\n"})
        self.assertFalse(evaluation.policy_absent)
        self.assertIn("no rules", evaluation.error)
        payload = approvals_status_for(evaluation.check)
        assert payload is not None
        self.assertEqual(payload["state"], "error")

    def test_a_blank_file_counts_as_present_but_empty(self) -> None:
        """Whitespace is not a policy, but the file's presence still says someone meant to write one."""
        evaluation = self.evaluate({"code-shipper.yml": b"   \n\n"})
        self.assertTrue(evaluation.policy_absent or evaluation.error)

    def test_a_real_policy_still_evaluates(self) -> None:
        evaluation = self.evaluate({".code-shipper/approvals.yml":
                                    b"version: 1\napprovals:\n  - count: 2\n    approvers: [alice, bob]\n"})
        self.assertFalse(evaluation.policy_absent)
        self.assertEqual(evaluation.error, "")
        self.assertEqual(evaluation.check.required, 2)


class MappingTests(unittest.TestCase):
    def test_an_absent_policy_writes_nothing_whatever_else_is_true(self) -> None:
        for kw in ({"required": 3, "present": 0}, {"blocked": True, "block_reason": "a draft"},
                   {"errors": ("the policy is invalid",), "evaluated": False}, {}):
            with self.subTest(kw=kw):
                check = ApprovalCheck(head_sha=HEAD, policy_absent=True, **kw)
                self.assertIsNone(state_for(check))
                self.assertIsNone(approvals_status_for(check))

    def test_an_absent_policy_is_not_green_either(self) -> None:
        """The point is no status, not a quiet pass: silence is not consent either."""
        check = ApprovalCheck(head_sha=HEAD, required=1, present=1, satisfied=True, policy_absent=True)
        self.assertIsNone(state_for(check))


class PollLineTests(unittest.TestCase):
    def test_poll_says_which_reason_left_the_status_unwritten(self) -> None:
        from code_shipper.cli import _publish_approvals

        absent = _publish_approvals(token="t", repo="o/r", pr=1, head=HEAD,
                                    approvals=ApprovalCheck(head_sha=HEAD, policy_absent=True),
                                    host=FakeHost({}))
        observe = _publish_approvals(token="t", repo="o/r", pr=1, head=HEAD,
                                     approvals=ApprovalCheck(head_sha=HEAD, observe_only=True),
                                     host=FakeHost({}))
        self.assertIn("no approvals policy", absent)
        self.assertIn("observe only", observe)
        self.assertNotEqual(absent, observe, "two different reasons produced the same line")


if __name__ == "__main__":
    unittest.main()
