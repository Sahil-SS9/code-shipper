"""M10 item 4: the production call site, and the read-back that makes "written" mean something.

The status is published from wherever `poll` runs, per reviewed head, only when the repository has opted in.
Off by default: a status a branch-protection rule requires is a gate, and turning a gate on is a decision
about blocking merges, not a sensible default.

Two writes on one head must leave one effective status. GitHub's combined status is the latest *per
context*, so a fixed context is the mechanism: the fake host below stores statuses the same way, which is
what makes the claim testable offline instead of merely asserted.
"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any

from code_shipper.cli import _publish_after_review, _publish_status
from code_shipper.hosts.base import CheckResult
from code_shipper.review.decision import Decision
from code_shipper.review.status import CONTEXT

REPO = "o/r"
HEAD = "a" * 40


def decision(**kw: Any) -> Decision:
    base: dict[str, Any] = dict(repo=REPO, pr=5, head_sha=HEAD, requested_level="quick",
                                achieved_level="quick", complete=True)
    base.update(kw)
    return Decision(**base)


class FakeHost:
    """A host that keeps the latest status per context, the way GitHub's combined status does."""

    def __init__(self, conclusion: str | None = None, *, store: bool = True) -> None:
        self.statuses: dict[str, str] = {}
        self.conclusion = conclusion
        self.reads = 0
        # False models a write that the host accepted but does not yet serve back — the case the read-back
        # exists to catch.
        self.store = store

    def get_checks(self, repo: str, sha: str) -> list[CheckResult]:
        self.reads += 1
        if self.conclusion is not None:
            return [CheckResult(name=CONTEXT, status="completed", conclusion=self.conclusion)]
        return [CheckResult(name=name, status="completed", conclusion=state)
                for name, state in self.statuses.items()]


class _BrokerRecorder:
    """Stands in for the broker so the call site can be tested without a network or a token."""

    def __init__(self, host: FakeHost) -> None:
        self.host = host
        self.payloads: list[dict[str, Any]] = []

    def write_status(self, *, pr, head_sha, observed_head, state, description="", context="", role=""):
        assert head_sha == observed_head
        self.payloads.append({"state": state, "context": context, "description": description})
        if self.host.store:
            self.host.statuses[context] = state   # same context: replaces, never accumulates
        return {"state": state}


class CallSiteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="cs-m10-callsite-"))
        self.addCleanup(lambda: shutil.rmtree(self.root, ignore_errors=True))
        self.host = FakeHost()
        self.recorder = _BrokerRecorder(self.host)

    def patch_broker(self) -> None:
        import code_shipper.broker.roles as roles

        self._real = roles.Broker
        recorder = self.recorder

        class Patched(recorder.__class__):  # type: ignore[misc]
            def __init__(self, *a, **kw):
                super().__init__(recorder.host)

            def write_status(self, **kw):  # noqa: ANN003 - mirrors the broker signature
                return recorder.write_status(**kw)

        roles.Broker = Patched  # type: ignore[misc,assignment]
        self.addCleanup(lambda: setattr(roles, "Broker", self._real))

    def test_a_repository_that_has_not_opted_in_writes_nothing(self) -> None:
        self.patch_broker()
        line = _publish_after_review(state_root=self.root, token="t", repo=REPO, pr=5, head=HEAD,
                                     host=self.host, enabled=False, decision=decision())
        self.assertIn("has not opted in", line)
        self.assertEqual(self.recorder.payloads, [])
        self.assertEqual(self.host.reads, 0)

    def test_a_record_for_another_head_writes_nothing_and_says_why(self) -> None:
        self.patch_broker()
        line = _publish_after_review(state_root=self.root, token="t", repo=REPO, pr=5, head="b" * 40,
                                     host=self.host, enabled=True, decision=decision())
        self.assertIn("record is for", line)
        self.assertIn("bbbbbbbb", line)
        self.assertEqual(self.recorder.payloads, [])

    def test_an_opted_in_head_is_written_and_read_back(self) -> None:
        self.patch_broker()
        line = _publish_after_review(state_root=self.root, token="t", repo=REPO, pr=5, head=HEAD,
                                     host=self.host, enabled=True,
                                     decision=decision(open_important=1))
        self.assertIn("written and read back", line)
        self.assertEqual(self.recorder.payloads[0]["state"], "failure")
        self.assertEqual(self.recorder.payloads[0]["context"], CONTEXT)

    def test_a_missing_decision_record_writes_nothing(self) -> None:
        self.patch_broker()
        line = _publish_after_review(state_root=self.root, token="t", repo=REPO, pr=5, head=HEAD,
                                     host=self.host, enabled=True, decision=None)
        self.assertIn("no decision record", line)
        self.assertEqual(self.recorder.payloads, [])

    def test_two_writes_on_one_head_leave_one_effective_status(self) -> None:
        self.patch_broker()
        bug = {"path": "a.py", "line": 1, "severity": "important", "title": "bug",
               "outcome": "confirmed", "posted": True, "open": False, "fingerprint": "f"}
        for _ in range(2):
            _publish_status(token="t", repo=REPO, pr=5, head=HEAD,
                            decision=decision(findings=(bug,)), host=self.host)
        self.assertEqual(len(self.recorder.payloads), 2, "both writes should have been attempted")
        self.assertEqual(len(self.host.statuses), 1, "a retry created a second status")
        self.assertEqual(self.host.statuses[CONTEXT], "failure")

    def test_a_write_that_reads_back_as_something_else_is_not_a_success(self) -> None:
        self.patch_broker()
        self.host.conclusion = "success"      # the host says success; we wrote failure
        ok = _publish_status(token="t", repo=REPO, pr=5, head=HEAD,
                            decision=decision(open_important=1), host=self.host)
        self.assertFalse(ok, "a status that reads back as another state was reported as written")

    def test_a_write_with_no_status_to_read_back_is_not_a_success(self) -> None:
        self.host.store = False
        self.patch_broker()
        ok = _publish_status(token="t", repo=REPO, pr=5, head=HEAD, decision=decision(), host=self.host)
        self.assertFalse(ok, "a write with nothing to read back was reported as written")

    def test_observe_writes_nothing_at_all(self) -> None:
        self.patch_broker()
        ok = _publish_status(token="t", repo=REPO, pr=5, head=HEAD, decision=decision(), host=self.host,
                             observe=True)
        self.assertTrue(ok)
        self.assertEqual(self.recorder.payloads, [])


if __name__ == "__main__":
    unittest.main()
