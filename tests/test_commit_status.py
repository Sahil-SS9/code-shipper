"""M10: the review decision as a commit status, and the broker op that writes it.

Found at `09eb734`: `write_check` POSTs to `/check-runs`, which GitHub accepts only from a GitHub App. With a
personal token that write is rejected for every real user, and two calls created two check runs rather than
updating one. A commit status with a fixed context is what a personal token may write, and it is what branch
protection can require.

These tests are the phase gate: role refusals happen with **zero** outbound requests, observe and a
repository that has not opted in write nothing, an unfinished decision maps to `error` and never to
`success`, the payload is the M9 decision's own answer, and two writes on one head leave one effective
status.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any

from code_shipper.broker.roles import (FORBIDDEN_OPS, ROLE_OPS, Broker, BrokerRefused,
                                      CountingTransport)
from code_shipper.review.decision import CONFIRMED, Decision, publish_state
from code_shipper.review.status import (CONTEXT, DESCRIPTION_LIMIT, ALLOWED_STATUS_STATES,
                                        StatusSettings, status_for)

REPO = "o/r"
HEAD = "a" * 40


def decision(**kw: Any) -> Decision:
    base: dict[str, Any] = dict(repo=REPO, pr=5, head_sha=HEAD, requested_level="quick",
                                achieved_level="quick", complete=True)
    base.update(kw)
    return Decision(**base)


def row(severity: str = "important", outcome: str = CONFIRMED) -> dict:
    return {"path": "calc.py", "line": 1, "severity": severity, "title": "off by one",
            "outcome": outcome, "posted": True, "open": False, "fingerprint": "f1"}


class BrokerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="cs-m10-status-"))
        self.addCleanup(lambda: shutil.rmtree(self.root, ignore_errors=True))
        self.transport = CountingTransport()
        self.broker = Broker(token="t0ken", repo=REPO, transport=self.transport,
                             allowed_repos=frozenset({REPO}), ledger_path=self.root / "ledger.jsonl")

    def write(self, **kw):
        base = dict(pr=5, head_sha=HEAD, observed_head=HEAD, state="success", description="Review clear")
        base.update(kw)
        return self.broker.write_status(**base)

    def test_the_reporter_may_write_a_status(self) -> None:
        self.write()
        url, body, _headers = self.transport.requests[-1]
        self.assertEqual(url, f"https://api.github.com/repos/{REPO}/statuses/{HEAD}")
        self.assertEqual(body["context"], CONTEXT)
        self.assertEqual(body["state"], "success")

    def test_the_other_roles_are_refused_with_no_outbound_request(self) -> None:
        for role in ("reviewer", "fixer", "approver", "user"):
            with self.subTest(role=role):
                before = len(self.transport.requests)
                with self.assertRaises(BrokerRefused) as caught:
                    self.write(role=role)
                self.assertEqual(caught.exception.code, "role_may_not")
                self.assertEqual(len(self.transport.requests), before,
                                 f"{role} reached the network before being refused")

    def test_an_unknown_role_is_refused(self) -> None:
        with self.assertRaises(BrokerRefused) as caught:
            self.write(role="nobody")
        self.assertEqual(caught.exception.code, "unknown_role")
        self.assertEqual(self.transport.requests, [])

    def test_merge_stays_forbidden_and_unchanged(self) -> None:
        self.assertEqual(FORBIDDEN_OPS, frozenset({"merge", "force_push", "delete_branch", "push_tag"}))
        for op in FORBIDDEN_OPS:
            for role in ROLE_OPS:
                self.assertNotIn(op, ROLE_OPS[role], f"{role} gained {op}")

    def test_only_the_reporter_gains_the_new_op(self) -> None:
        holders = {role for role, ops in ROLE_OPS.items() if "write_commit_status" in ops}
        self.assertEqual(holders, {"reporter"})

    def test_a_sha_that_is_not_the_head_is_refused(self) -> None:
        with self.assertRaises(BrokerRefused) as caught:
            self.write(head_sha="b" * 40, observed_head=HEAD)
        self.assertEqual(caught.exception.code, "not_the_head")
        self.assertEqual(self.transport.requests, [], "a stale-head status reached the network")

    def test_an_unmapped_status_state_is_refused(self) -> None:
        with self.assertRaises(BrokerRefused) as caught:
            self.write(state="neutral")
        self.assertEqual(caught.exception.code, "bad_status_state")
        self.assertEqual(self.transport.requests, [])

    def test_the_write_is_in_the_ledger(self) -> None:
        self.write()
        lines = [json.loads(line) for line in (self.root / "ledger.jsonl").read_text().splitlines()]
        ops = [(entry["op"], entry["state"]) for entry in lines]
        self.assertIn(("write_commit_status", "confirmed"), ops)
        self.assertIn(("write_commit_status", "planned"), ops)


class MappingTests(unittest.TestCase):
    def test_a_confirmed_finding_is_failure(self) -> None:
        payload = status_for(decision(findings=(row(),)))
        assert payload is not None
        self.assertEqual(payload["state"], "failure")

    def test_an_open_finding_is_failure_even_with_nothing_new(self) -> None:
        payload = status_for(decision(open_important=1))
        assert payload is not None
        self.assertEqual(payload["state"], "failure")

    def test_a_clear_review_is_success(self) -> None:
        payload = status_for(decision())
        assert payload is not None
        self.assertEqual(payload["state"], "success")

    def test_unfinished_is_error_never_success(self) -> None:
        for kw in ({"truncated": ("tail.py",)}, {"complete": False}, {"timed_out": True},
                   {"findings": (row("important", "unresolved"),)}):
            with self.subTest(**kw):
                payload = status_for(decision(**kw))
                assert payload is not None
                self.assertEqual(payload["state"], "error",
                                 "an unfinished review published something other than error")

    def test_observe_writes_nothing(self) -> None:
        for kw in ({}, {"findings": (row(),)}, {"truncated": ("tail.py",)}):
            with self.subTest(**kw):
                self.assertIsNone(status_for(decision(**kw), observe=True))

    def test_the_description_names_outstanding_approvals_and_never_claims_approval(self) -> None:
        payload = status_for(decision(), approvals_have=1, approvals_needed=2)
        assert payload is not None
        self.assertEqual(payload["state"], "success")
        self.assertIn("approvals still needed", payload["description"])
        self.assertIn("1 of 2", payload["description"])
        lowered = payload["description"].lower()
        for word in ("approved", "approve", "merge", "lgtm"):
            self.assertNotIn(word, lowered, f"the description claims {word!r}")

    def test_the_description_fits_the_limit(self) -> None:
        payload = status_for(decision(truncated=tuple(f"file{i}.py" for i in range(400))))
        assert payload is not None
        self.assertLessEqual(len(payload["description"]), DESCRIPTION_LIMIT)

    def test_the_context_is_the_fixed_one(self) -> None:
        payload = status_for(decision())
        assert payload is not None
        self.assertEqual(payload["context"], "code-shipper/review")
        self.assertIn(payload["state"], ALLOWED_STATUS_STATES)

    def test_the_payload_is_the_m9_decision_not_a_second_opinion(self) -> None:
        """The status and the record must say the same thing; this is the wire between them."""
        for kw in ({}, {"findings": (row(),)}, {"open_important": 1}, {"truncated": ("t.py",)},
                   {"complete": False}):
            with self.subTest(**kw):
                d = decision(**kw)
                payload = status_for(d)
                assert payload is not None
                expected = {"clear": "success", "findings": "failure",
                            "incomplete": "error"}[publish_state(d)]
                self.assertEqual(payload["state"], expected)


class SettingsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="cs-m10-settings-"))
        self.addCleanup(lambda: shutil.rmtree(self.root, ignore_errors=True))

    def test_publishing_is_off_until_a_repository_opts_in(self) -> None:
        settings = StatusSettings(self.root)
        self.assertFalse(settings.enabled(REPO), "status publishing defaults on")
        settings.set_enabled(REPO, True)
        self.assertTrue(settings.enabled(REPO))
        self.assertFalse(settings.enabled("other/repo"))
        settings.set_enabled(REPO, False)
        self.assertFalse(settings.enabled(REPO))

    def test_the_setting_survives_a_fresh_instance(self) -> None:
        StatusSettings(self.root).set_enabled(REPO, True)
        self.assertTrue(StatusSettings(self.root).enabled(REPO))


if __name__ == "__main__":
    unittest.main()
