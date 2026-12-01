"""M9 item 3: a cache hit must answer the question that was asked.

Measured at 4d1a53c (and still true at 276d955 via probe P1): a quick review of head H confirms an important
finding; a later `deep` request on the same head is answered from that quick entry with zero model calls,
and reports level "quick". The caller asked for the deepest reading available and got the shallowest, at a
head where an important finding was known to exist — the exact case where depth matters.

The key was (repo, head_sha). A head SHA says which tree it is; it does not say what was asked about the
tree, what was read, or which policy was in force. So the entry now records level, scope and a policy
revision, and a hit counts only when all three match.
"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from code_shipper.harness.base import AgentResult
from code_shipper.hosts.base import Diff, FilePatch
from code_shipper.review.cache import ReviewCache
from code_shipper.review.service import ReviewRequest, run as run_service
from code_shipper.review.state import ReviewStore

SMALL = Diff(files=(FilePatch(path="calc.py", patch="+def f(n):\n+    return range(n - 1)\n"),))
OTHER = Diff(files=(FilePatch(path="util.py", patch="+def g(n):\n+    return n + 1\n"),))


class CountingHarness:
    def __init__(self) -> None:
        self.calls = 0

    def available(self):
        return True, "scripted"

    def run(self, task, env=None):
        self.calls += 1
        return AgentResult(ok=True, output={"findings": []})


class CacheDepthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="cs-m9-cache-"))
        self.addCleanup(lambda: shutil.rmtree(self.root, ignore_errors=True))
        self.store = ReviewStore(self.root)
        self.cache = ReviewCache(self.root)

    def review(self, *, level: str, head: str = "aaa" * 13 + "a", diff: Diff = SMALL,
               rules: str = "", profile: str = "standard", since: Diff | None = None,
               compare: str = "ahead"):
        harness = self.harness = CountingHarness()
        return run_service(
            ReviewRequest(
                repo="o/r", pr=1, head_sha=head, diff=diff, since_diff=since, level=level,
                profile=profile, trigger="manual", workdir=str(self.root),
                repo_rules=rules, compare_status=compare,
            ),
            harness=harness, store=self.store, cache=self.cache, max_reviews_per_pr=20,
        )

    def test_a_deep_request_is_not_served_from_a_quick_entry(self) -> None:
        self.assertFalse(self.review(level="quick").cached)
        second = self.review(level="deep")
        self.assertFalse(second.cached,
                         "the deep request was answered from the quick entry")
        self.assertEqual(second.outcome.level, "deep",
                         "the run reported a level it did not achieve")
        self.assertGreater(self.harness.calls, 0, "no model call was made for a deep request")

    def test_the_same_question_twice_is_still_cached(self) -> None:
        self.assertFalse(self.review(level="quick").cached)
        second = self.review(level="quick")
        self.assertTrue(second.cached)
        self.assertEqual(self.harness.calls, 0, "a cache hit must cost nothing")
        self.assertEqual(second.outcome.level, "quick")

    def test_a_changed_repository_rules_policy_is_not_served_from_cache(self) -> None:
        self.assertFalse(self.review(level="quick", rules="").cached)
        second = self.review(level="quick", rules="# House rule: never log a token\n")
        self.assertFalse(second.cached,
                         "the lenses were asked a different question and the answer was reused")

    def test_a_changed_profile_is_not_served_from_cache(self) -> None:
        self.assertFalse(self.review(level="quick", profile="quiet").cached)
        self.assertFalse(self.review(level="quick", profile="assertive").cached)

    def test_an_incremental_pass_is_not_served_from_a_full_entry(self) -> None:
        """A full review of H and an incremental review of H read different code."""
        self.assertFalse(self.review(level="quick", head="a" * 40, diff=SMALL).cached)
        state = self.store.load("o/r", 1)
        state.last_reviewed_head = "b" * 40      # a baseline older than the cached head
        self.store.save(state)
        second = self.review(level="quick", head="a" * 40, diff=OTHER, since=OTHER)
        self.assertFalse(second.cached, "an incremental pass reused a full-review entry")

    def test_policy_revision_is_stable_and_sensitive(self) -> None:
        from code_shipper.review.cache import policy_revision

        base = dict(profile="standard", intent="", repo_rules="", claims="", memory_mode="shadow",
                    paths=("calc.py",))
        self.assertEqual(policy_revision(**base), policy_revision(**base))
        self.assertNotEqual(policy_revision(**base),
                            policy_revision(**{**base, "repo_rules": "rule"}))
        self.assertNotEqual(policy_revision(**base),
                            policy_revision(**{**base, "paths": ("calc.py", "util.py")}))

    def test_an_entry_written_without_its_parameters_cannot_answer_a_depth_question(self) -> None:
        """Old entries, and anything that writes a bare review, carry no level: a miss is the safe answer."""
        self.cache.put("o/r", "c" * 40, {"findings": []})
        self.assertIsNone(self.cache.match("o/r", "c" * 40, level="quick", scope="full",
                                          policy_revision="x"))


if __name__ == "__main__":
    unittest.main()
