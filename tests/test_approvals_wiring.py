"""M11 wiring: the round publishes both statuses, from the same evaluation, on the same head.

Poll now evaluates the approvals policy once and uses that answer twice — the review status's description and
the approvals status — because two evaluations in one round are two answers about two instants. These tests
pin the wiring: both statuses written when opted in, the approvals one never green while approvals are
outstanding, a stale evaluation writing nothing, and nothing at all when the repository has not opted in.
"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from code_shipper.cli import _publish_after_review
from code_shipper.hosts.base import CheckResult
from code_shipper.review.approvals_status import APPROVALS_CONTEXT, ApprovalCheck
from code_shipper.review.decision import Decision
from code_shipper.review.status import CONTEXT as REVIEW_CONTEXT

REPO = "o/r"
HEAD = "a" * 40


def decision(**kw: Any) -> Decision:
    base: dict[str, Any] = dict(repo=REPO, pr=5, head_sha=HEAD, requested_level="quick",
                                achieved_level="quick", complete=True)
    base.update(kw)
    return Decision(**base)


class FakeHost:
    """Keeps one status per context, the way a combined status does."""

    def __init__(self) -> None:
        self.statuses: dict[str, str] = {}

    def get_checks(self, repo: str, sha: str) -> list[CheckResult]:
        return [CheckResult(name=name, status="completed", conclusion=state)
                for name, state in self.statuses.items()]


class Recorder:
    written: list[dict[str, Any]] = []

    def __init__(self, host: FakeHost) -> None:
        self.host = host

    def write_status(self, *, pr, head_sha, observed_head, state, description="", context="", role=""):
        self.written.append({"context": context, "state": state, "description": description,
                             "head": head_sha})
        self.host.statuses[context] = state
        return {"state": state}


class RoundTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="cs-m11-wire-"))
        self.addCleanup(lambda: shutil.rmtree(self.root, ignore_errors=True))
        self.host = FakeHost()
        recorder = Recorder(self.host)
        Recorder.written = []
        patcher = mock.patch("code_shipper.broker.roles.Broker",
                            side_effect=lambda **kw: recorder)
        patcher.start()
        self.addCleanup(patcher.stop)

    def publish(self, *, enabled: bool = True, approvals: Any = None, head: str = HEAD) -> str:
        return _publish_after_review(state_root=self.root, token="t", repo=REPO, pr=5, head=head,
                                     host=self.host, enabled=enabled, decision=decision(),
                                     approvals=approvals)

    def test_both_statuses_are_written_when_the_repository_opted_in(self) -> None:
        line = self.publish(approvals=ApprovalCheck(head_sha=HEAD, required=2, present=1))
        self.assertIn("written and read back", line)
        self.assertEqual(self.host.statuses[REVIEW_CONTEXT], "success")
        self.assertEqual(self.host.statuses[APPROVALS_CONTEXT], "failure", line)
        self.assertIn("approvals status: failure", line)

    def test_a_clear_review_with_outstanding_approvals_is_green_and_red(self) -> None:
        """The whole point: one status may be green, the other must not."""
        self.publish(approvals=ApprovalCheck(head_sha=HEAD, required=2, present=0))
        self.assertEqual(self.host.statuses[REVIEW_CONTEXT], "success")
        self.assertEqual(self.host.statuses[APPROVALS_CONTEXT], "failure")

    def test_the_review_description_uses_the_evaluated_counts(self) -> None:
        self.publish(approvals=ApprovalCheck(head_sha=HEAD, required=2, present=1))
        review = next(w for w in Recorder.written if w["context"] == REVIEW_CONTEXT)
        self.assertIn("1 of 2", review["description"],
                      "the review description did not carry the evaluated approval counts")

    def test_a_stale_evaluation_writes_no_approvals_status(self) -> None:
        line = self.publish(approvals=ApprovalCheck(head_sha="b" * 40, required=2, present=0))
        self.assertIn("nothing written", line)
        self.assertNotIn(APPROVALS_CONTEXT, self.host.statuses)
        self.assertIn(REVIEW_CONTEXT, self.host.statuses, "the review status should still be written")

    def test_a_repository_that_has_not_opted_in_writes_neither(self) -> None:
        line = self.publish(enabled=False, approvals=ApprovalCheck(head_sha=HEAD, required=2, present=0))
        self.assertIn("has not opted in", line)
        self.assertEqual(self.host.statuses, {})

    def test_an_unevaluated_check_writes_an_error_status(self) -> None:
        line = self.publish(approvals=ApprovalCheck(head_sha=HEAD, evaluated=False,
                                                    errors=("the policy is invalid",)))
        self.assertEqual(self.host.statuses[APPROVALS_CONTEXT], "error", line)

    def test_a_policy_in_observe_mode_writes_no_approvals_status(self) -> None:
        line = self.publish(approvals=ApprovalCheck(head_sha=HEAD, required=2, present=0, observe_only=True))
        self.assertNotIn(APPROVALS_CONTEXT, self.host.statuses)
        self.assertIn("observe mode", line)

    def test_no_approvals_answer_writes_only_the_review_status(self) -> None:
        line = self.publish(approvals=None)
        self.assertEqual(self.host.statuses, {REVIEW_CONTEXT: "success"})
        self.assertNotIn(APPROVALS_CONTEXT, line)

    def test_both_writes_use_the_fixed_contexts(self) -> None:
        self.publish(approvals=ApprovalCheck(head_sha=HEAD, required=1, present=1, satisfied=True))
        contexts = sorted(w["context"] for w in Recorder.written)
        self.assertEqual(contexts, sorted([REVIEW_CONTEXT, APPROVALS_CONTEXT]))


class DescriptionTests(unittest.TestCase):
    def test_the_approved_case_reads_as_met_not_as_permission(self) -> None:
        from code_shipper.review.approvals_status import approvals_status_for

        payload = approvals_status_for(ApprovalCheck(head_sha=HEAD, required=2, present=2, satisfied=True))
        assert payload is not None
        self.assertEqual(payload["state"], "success")
        self.assertIn("Approvals met", payload["description"])
        for word in ("approved", "approve", "merge", "lgtm"):
            self.assertNotIn(word, payload["description"].lower())


if __name__ == "__main__":
    unittest.main()
