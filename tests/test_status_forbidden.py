"""M11 part 1B: a refused commit-status write must say what to grant.

Found by the reviewer's live sandbox run of M10: a real status POST with the fixer token returned

    HTTP 403 {"message": "Resource not accessible by personal access token"}

The tool failed safely — exit 2, nothing claimed — and then said nothing a person could act on. A 403 on this
op has exactly one likely cause: the token is missing the permission the write needs. So the message names it.

The distinction that matters: 403 is a *refusal*, not an uncertain outcome. The write did not happen, and
retrying with the same token will fail identically. Every other failure keeps its own message.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from code_shipper.broker.roles import Broker, BrokerError, BrokerRefused

REPO = "o/r"
HEAD = "d" * 40


class RecordingTransport:
    """Returns a canned failure the way the real transport does: by raising, not by returning a code."""

    def __init__(self, status: int, body: dict) -> None:
        self.status = status
        self.body = body
        self.calls: list[tuple[str, dict]] = []

    def post(self, url, body, headers):
        self.calls.append((url, body))
        raise BrokerError(f"HTTP {self.status} for {url}: {json.dumps(self.body)}", status=self.status)

    def delete(self, url, headers):
        raise AssertionError("no delete expected")

    def patch(self, url, body, headers):
        raise AssertionError("no patch expected")


class ForbiddenStatusTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="cs-m11-403-"))
        self.addCleanup(lambda: shutil.rmtree(self.root, ignore_errors=True))
        self.ledger = self.root / "ledger.jsonl"

    def broker(self, transport) -> Broker:
        return Broker(token="t0ken", repo=REPO, transport=transport, allowed_repos=frozenset({REPO}),
                      ledger_path=self.ledger)

    def write(self, transport, **kw):
        base = dict(pr=7, head_sha=HEAD, observed_head=HEAD, state="failure",
                    description="Review complete · 1 important finding to fix")
        base.update(kw)
        return self.broker(transport).write_status(**base)

    def test_a_403_names_the_permission_the_token_needs(self) -> None:
        transport = RecordingTransport(403, {"message": "Resource not accessible by personal access token"})
        with self.assertRaises(BrokerError) as caught:
            self.write(transport)
        message = str(caught.exception)
        self.assertIn("Commit statuses: write", message, f"a 403 did not say what to grant: {message!r}")
        self.assertIn("403", message)
        self.assertEqual(len(transport.calls), 1, "the write was not attempted exactly once")

    def test_a_403_names_the_repository_and_the_head(self) -> None:
        transport = RecordingTransport(403, {"message": "Resource not accessible by personal access token"})
        with self.assertRaises(BrokerError) as caught:
            self.write(transport)
        message = str(caught.exception)
        self.assertIn(REPO, message)
        self.assertIn(HEAD[:8], message,
                      "the message does not say which head the status was for, so it cannot be acted on")

    def test_a_403_says_it_is_a_permission_problem_not_an_outage(self) -> None:
        transport = RecordingTransport(403, {"message": "Resource not accessible by personal access token"})
        with self.assertRaises(BrokerError) as caught:
            self.write(transport)
        self.assertFalse(caught.exception.uncertain,
                         "a refusal was reported as an uncertain outcome, which invites a pointless retry")

    def test_the_ledger_still_records_the_refusal(self) -> None:
        transport = RecordingTransport(403, {"message": "Resource not accessible by personal access token"})
        with self.assertRaises(BrokerError):
            self.write(transport)
        entries = [json.loads(line) for line in self.ledger.read_text().splitlines()]
        states = [entry["state"] for entry in entries]
        self.assertIn("refused", states)
        self.assertNotIn("confirmed", states)

    def test_other_failures_keep_their_own_message(self) -> None:
        """500 is not a permission problem, and must not be told to change a token."""
        transport = RecordingTransport(500, {"message": "Server Error"})
        with self.assertRaises(BrokerError) as caught:
            self.write(transport)
        message = str(caught.exception)
        self.assertNotIn("Commit statuses: write", message)
        self.assertIn("500", message)

    def test_a_refused_role_still_never_reaches_the_network(self) -> None:
        transport = RecordingTransport(403, {"message": "Resource not accessible by personal access token"})
        with self.assertRaises(BrokerRefused):
            self.write(transport, role="approver")
        self.assertEqual(transport.calls, [], "a role refusal let a request out")


if __name__ == "__main__":
    unittest.main()
