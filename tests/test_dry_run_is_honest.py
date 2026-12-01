"""M11 part 1A: `review --dry-run` must describe what it did.

Found by the reviewer's live sandbox run of M10. `review 7 --dry-run` printed

    dry run: nothing was posted and no review state was stored

and then wrote `review-state/o__r-7.json` **and** a decision record under the state directory. The reviewer's
hint was right: the decision record is what `review-status` reads to preview a payload, so the storage is the
feature and the message was the lie.

`--dry-run` on `review` suppresses posting — which `review` does not do anyway — and never storage. Saying so
is the whole fix: a flag whose name promises nothing happened while files appear on disk teaches people not to
trust the messages.
"""

from __future__ import annotations

import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from code_shipper.harness.base import AgentResult
from code_shipper.hosts.base import Diff, FilePatch, PullRequest

HEAD = "c" * 40


class FakeHost:
    """Just enough of GitHubHost for the remote `review` path. No network."""

    def __init__(self, *_a, **_kw) -> None:
        pass

    def get_pr(self, repo: str, pr: int) -> PullRequest:
        return PullRequest(number=pr, title="a change", body="", head_sha=HEAD, head_ref="feature/x",
                           base_sha="b" * 40, base_ref="main", author="someone", labels=(),
                           draft=False)

    def get_diff(self, repo: str, pr: int) -> Diff:
        return Diff(files=(FilePatch(path="calc.py", patch="+def f(n):\n+    return n + 1\n"),))


class _Harness:
    def available(self):
        return True, "scripted"

    def run(self, task, env=None):
        return AgentResult(ok=True, output={"findings": [], "verdicts": []})


class DryRunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="cs-m11-dry-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def review(self, *extra: str) -> tuple[int, str, str]:
        from code_shipper import cli

        selection = mock.Mock(harness=_Harness())
        selection.banner.return_value = "harness: fake"
        selection.summary_fields.return_value = {"harness": "fake"}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict("os.environ", {"CODE_SHIPPER_GITHUB_TOKEN": "t0ken"}), \
                mock.patch("code_shipper.harness.factory.build_harness", return_value=selection), \
                mock.patch("code_shipper.hosts.github.GitHubHost", FakeHost), \
                mock.patch.object(cli, "_review_rules", return_value=mock.Mock(text="", sources=())), \
                mock.patch.object(cli, "_bot_claims", return_value=""), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["review", "7", "--repo", "o/r", "--state-dir", str(self.tmp),
                             "--workdir", str(self.tmp), *extra])
        return code, out.getvalue(), err.getvalue()

    def test_a_dry_run_stores_state_and_says_so(self) -> None:
        code, out, err = self.review("--dry-run")
        self.assertEqual(code, 0, f"stdout:\n{out}\nstderr:\n{err}")
        state = self.tmp / "review-state" / "o__r-7.json"
        records = list((self.tmp / "review-decisions").glob("*.json"))
        self.assertTrue(state.exists(), f"no state file; dir has {list(self.tmp.rglob('*'))}")
        self.assertTrue(records, "no decision record: review-status would have nothing to read")
        self.assertNotIn("no review state was stored", out.lower(),
                         "the dry run stored state and the message says it did not:\n" + out)
        self.assertIn(str(state), out, "the message does not name the state file it wrote:\n" + out)
        self.assertIn(str(records[0]), out, "the message does not name the record it wrote:\n" + out)

    def test_the_message_says_what_dry_run_suppresses(self) -> None:
        _code, out, _err = self.review("--dry-run")
        lowered = out.lower()
        self.assertIn("nothing was posted", lowered)
        self.assertIn("review-status", lowered,
                      "the message does not say what the record is for:\n" + out)

    def test_a_normal_review_does_not_claim_to_have_posted(self) -> None:
        _code, out, _err = self.review()
        self.assertIn("not posted", out.lower())
        self.assertNotIn("nothing was posted and no review state was stored", out.lower())

    def test_the_remote_command_still_needs_a_token_under_dry_run(self) -> None:
        """M8's rule, restated where it can regress: dry run suppresses posting, not authentication."""
        from code_shipper import cli

        selection = mock.Mock(harness=_Harness())
        selection.banner.return_value = "harness: fake"
        selection.summary_fields.return_value = {"harness": "fake"}
        err = io.StringIO()
        with mock.patch.dict("os.environ", {"CODE_SHIPPER_GITHUB_TOKEN": ""}), \
                mock.patch("code_shipper.harness.factory.build_harness", return_value=selection), \
                mock.patch.object(cli, "_read_token_quietly", return_value=None), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = cli.main(["review", "7", "--repo", "o/r", "--state-dir", str(self.tmp),
                             "--workdir", str(self.tmp), "--dry-run"])
        self.assertEqual(code, 2)
        self.assertIn("even with --dry-run", err.getvalue())


if __name__ == "__main__":
    unittest.main()
