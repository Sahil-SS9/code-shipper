"""M11b item D: an approval counts only for the head it was given on.

M11 fixed half of this. The latest-review-per-author rule stopped a reviewer's old approval surviving their own
later change request, but nothing looked at *which commit* a review was made on. So two approvals on commit A
carried forward to head B: the approvals status went green on a tree neither reviewer had read.

Two rules now, both necessary:

1. the latest review per author wins (M8, unchanged), and
2. the approval must be on the pull request's current head (M11b).

The second is the one that stops "approved, then three pushes" from reading as "approved". The host is given the
head and must use it: a host that cannot say which head it is counting for raises, because falling back to "any
approval" is the defect.

Stale approvals are still *shown*. A person approved and the code moved under them; the comment says so, which is
the difference between "why does this say 1 when two people approved" and "because the code moved".
"""

from __future__ import annotations

import io
import json
import unittest

from code_shipper.approvals.comment import render
from code_shipper.approvals.evaluate import Facts, evaluate
from code_shipper.approvals.policy import parse
from code_shipper.hosts.base import Approvals, HostError, Review
from code_shipper.hosts.github import GitHubHost

HEAD_B = "b" * 40
OLD_A = "a" * 40

POLICY = parse("version: 1\napprovals:\n  - count: 2\n    approvers: [alice, bob]\n", source="base")


class Opener:
    def __init__(self, reviews: list[dict]) -> None:
        self.reviews = reviews
        self.urls: list[str] = []

    def open(self, request, timeout=None):  # noqa: ANN001, ANN201
        self.urls.append(request.full_url)
        if "/reviews" not in request.full_url:
            raise AssertionError(f"unexpected read: {request.full_url}")

        class Response(io.BytesIO):
            headers: dict[str, str] = {}

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        return Response(json.dumps(self.reviews).encode())


def review(login: str, state: str, commit: str, rid: int = 1) -> dict:
    return {"id": rid, "user": {"login": login}, "state": state, "body": "", "commit_id": commit}


class CountingTests(unittest.TestCase):
    def host(self, reviews: list[dict]) -> GitHubHost:
        return GitHubHost("tok", opener=Opener(reviews))

    def test_approvals_on_an_earlier_commit_do_not_count(self) -> None:
        approvals = self.host([review("alice", "APPROVED", OLD_A, 1),
                               review("bob", "APPROVED", OLD_A, 2)]).approvals("o/r", 7, HEAD_B)
        self.assertEqual(tuple(approvals.current), ())
        self.assertEqual(sorted(approvals.stale), ["alice", "bob"])

    def test_approvals_on_the_current_head_count(self) -> None:
        approvals = self.host([review("alice", "APPROVED", HEAD_B, 1)]).approvals("o/r", 7, HEAD_B)
        self.assertEqual(tuple(approvals.current), ("alice",))
        self.assertEqual(tuple(approvals.stale), ())

    def test_a_mixed_history_counts_only_the_current_head(self) -> None:
        approvals = self.host([
            review("alice", "APPROVED", OLD_A, 1),      # approved the previous tree
            review("bob", "APPROVED", HEAD_B, 2),       # approved this one
        ]).approvals("o/r", 7, HEAD_B)
        self.assertEqual(tuple(approvals.current), ("bob",))
        self.assertEqual(tuple(approvals.stale), ("alice",))

    def test_the_latest_review_per_author_still_wins(self) -> None:
        """M8's rule survives: approve then request changes is not an approval, on any head."""
        approvals = self.host([
            review("alice", "APPROVED", HEAD_B, 1),
            review("alice", "CHANGES_REQUESTED", HEAD_B, 2),
        ]).approvals("o/r", 7, HEAD_B)
        self.assertEqual(tuple(approvals.current), ())
        self.assertEqual(tuple(approvals.stale), ())

    def test_a_dismissed_review_does_not_count(self) -> None:
        approvals = self.host([review("alice", "DISMISSED", HEAD_B)]).approvals("o/r", 7, HEAD_B)
        self.assertEqual(tuple(approvals.current), ())

    def test_a_host_asked_to_count_without_a_head_refuses(self) -> None:
        """No fallback: counting without knowing the head is the defect itself."""
        for empty in ("", "   "):
            with self.subTest(empty=repr(empty)):
                with self.assertRaises(HostError):
                    self.host([review("alice", "APPROVED", OLD_A)]).approvals("o/r", 7, empty)

    def test_an_empty_head_is_not_reached_through_the_protocol(self) -> None:
        """The dataclass itself has no opinions; the host is where the rule lives."""
        self.assertEqual(len(Approvals()), 0)

    def test_the_verdict_follows_the_counts(self) -> None:
        approvals = self.host([review("alice", "APPROVED", OLD_A, 1),
                               review("bob", "APPROVED", OLD_A, 2)]).approvals("o/r", 7, HEAD_B)
        facts = Facts(changed_files=("a.py",), approvals=tuple(approvals.current),
                      stale_approvals=tuple(approvals.stale))
        verdict = evaluate(POLICY, facts)
        self.assertEqual(verdict.present, 0, "a stale approval satisfied a rule")
        self.assertFalse(verdict.satisfied)


class CommentTests(unittest.TestCase):
    def test_the_comment_shows_the_approval_it_does_not_count(self) -> None:
        facts = Facts(changed_files=("a.py",), approvals=("bob",), stale_approvals=("alice",))
        body = render(evaluate(POLICY, facts), facts=facts, policy=POLICY).body
        self.assertIn("bob", body)
        self.assertIn("earlier commit", body)
        self.assertIn("alice", body)
        self.assertIn("not counted for this head", body)

    def test_no_stale_note_when_there_is_nothing_stale(self) -> None:
        facts = Facts(changed_files=("a.py",), approvals=("alice", "bob"))
        body = render(evaluate(POLICY, facts), facts=facts, policy=POLICY).body
        self.assertNotIn("earlier commit", body)

    def test_the_counts_read_as_current_for_this_head(self) -> None:
        facts = Facts(changed_files=("a.py",), approvals=("alice",))
        body = render(evaluate(POLICY, facts), facts=facts, policy=POLICY).body
        self.assertIn("for this head", body)


if __name__ == "__main__":
    unittest.main()
