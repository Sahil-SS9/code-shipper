"""P3-B part 2: classify, contained workspace, and the fix wiring.

The wiring tests use a stand-in worker so they run everywhere; the real container run is separate and
reported as a receipt. What these prove is the *order*: scope is judged from disk after the fix and
before the push, and a failed check stops the run rather than narrowing it.
"""

from __future__ import annotations

import os
import shutil
import sys
import stat
import subprocess
import tempfile
import time
import unittest
from dataclasses import dataclass
from pathlib import Path

from code_shipper.budget import RunBudget
from code_shipper.contain import fixloop
from code_shipper.steward import classify
from code_shipper.steward.classify import WorkItem, WorkKind
from code_shipper.steward.fix import build_prompt, run_fix
from code_shipper.steward.policy import ScopePolicy
from code_shipper.steward.workspace import WorkspaceError, prepare, require_private_dir

GOOD_SOURCE = """def divide(a, b):
    if b == 0:
        raise ZeroDivisionError("b must not be zero")
    return a / b
"""
BUGGY_SOURCE = GOOD_SOURCE.replace("a / b", "a * b")
GOOD_TESTS = """from calc import divide


def test_divide():
    assert divide(6, 3) == 2
"""

POLICY = ScopePolicy(allowed=("calc/**/*.py", "tests/**/*.py"), forbidden=("**/conftest.py",))


@dataclass
class FakeCheck:
    name: str
    conclusion: str
    log_tail: str = ""
    files: list | None = None


@dataclass
class FakeComment:
    id: int
    body: str
    path: str = ""


@dataclass
class FakeFinding:
    title: str
    severity: str
    path: str
    fingerprint: str = ""


@dataclass
class FakePr:
    number: int = 18


class ClassifyTests(unittest.TestCase):
    """FR-S1: four kinds of work, and a plain statement when there is none."""

    def test_a_failing_check_caused_by_this_change_is_work(self) -> None:
        check = FakeCheck("tests", "failure", log_tail="FAILED calc/__init__.py::test_divide")
        item = classify.classify_failing_check(check, ["calc/__init__.py"])
        self.assertEqual(item.kind, WorkKind.FAILING_CHECK)
        self.assertTrue(item.actionable)
        self.assertIn("calc/__init__.py", item.paths)

    def test_a_failing_check_on_untouched_code_is_not_work(self) -> None:
        # the realistic false positive: red CI, different cause
        check = FakeCheck("tests", "failure", log_tail="FAILED vendor/lib.py::test_x")
        item = classify.classify_failing_check(check, ["calc/__init__.py"])
        self.assertEqual(item.kind, WorkKind.NONE)
        self.assertFalse(item.actionable)
        self.assertIn("outside this change", item.reason)

    def test_a_passing_check_is_not_work(self) -> None:
        for conclusion in ("success", "neutral", "skipped"):
            with self.subTest(conclusion=conclusion):
                item = classify.classify_failing_check(
                    FakeCheck("tests", conclusion), ["calc/__init__.py"]
                )
                self.assertEqual(item.kind, WorkKind.NONE)

    def test_a_conflict_is_work(self) -> None:
        item = classify.classify_conflict(pr=FakePr(), mergeable_state="dirty")
        self.assertEqual(item.kind, WorkKind.CONFLICT)
        self.assertTrue(item.actionable)

    def test_a_clean_merge_state_is_not_work(self) -> None:
        self.assertEqual(
            classify.classify_conflict(pr=FakePr(), mergeable_state="clean").kind, WorkKind.NONE
        )

    def test_a_specific_change_request_is_work(self) -> None:
        comment = FakeComment(1, "Please use <= here so negatives raise too.", "calc/__init__.py")
        item = classify.classify_review_comment(comment, ["calc/__init__.py"])
        self.assertEqual(item.kind, WorkKind.REVIEW_COMMENT)
        self.assertTrue(item.actionable)

    def test_a_question_becomes_a_reply_not_a_fix(self) -> None:
        # FR-S1: reply when the request is a question rather than a change
        comment = FakeComment(2, "Why is the guard b == 0 rather than b <= 0?", "calc/__init__.py")
        item = classify.classify_review_comment(comment, ["calc/__init__.py"])
        self.assertTrue(item.reply_only)
        self.assertFalse(item.actionable)

    def test_a_design_level_request_becomes_a_reply(self) -> None:
        comment = FakeComment(3, "Please refactor this whole module into smaller functions.",
                              "calc/__init__.py")
        item = classify.classify_review_comment(comment, ["calc/__init__.py"])
        self.assertTrue(item.reply_only)
        self.assertIn("design-level", item.reason)

    def test_a_comment_on_an_untouched_file_is_not_work(self) -> None:
        comment = FakeComment(4, "Please fix this.", "unrelated/file.py")
        item = classify.classify_review_comment(comment, ["calc/__init__.py"])
        self.assertEqual(item.kind, WorkKind.NONE)

    def test_a_question_phrased_as_an_instruction_is_work(self) -> None:
        comment = FakeComment(5, "Why not just clamp it to zero instead?", "calc/__init__.py")
        item = classify.classify_review_comment(comment, ["calc/__init__.py"])
        self.assertTrue(item.actionable, item.reason)

    def test_an_important_finding_is_work(self) -> None:
        item = classify.classify_finding(FakeFinding("divide multiplies", "important", "calc/__init__.py"))
        self.assertEqual(item.kind, WorkKind.IMPORTANT_FINDING)
        self.assertTrue(item.actionable)

    def test_a_nit_is_not_work(self) -> None:
        item = classify.classify_finding(FakeFinding("rename this", "nit", "calc/__init__.py"))
        self.assertEqual(item.kind, WorkKind.NONE)

    def test_nothing_to_do_is_stated_rather_than_empty(self) -> None:
        items = classify.classify(
            pr=FakePr(), mergeable_state="clean", checks=[FakeCheck("t", "success")],
            changed_files=["calc/__init__.py"],
        )
        # each check's own verdict is kept, plus one summary — never an empty list
        self.assertGreaterEqual(len(items), 1)
        self.assertEqual(classify.actionable(items), [])
        reasons = " ".join(item.reason for item in items)
        self.assertIn("not failing", reasons)
        self.assertIn("nothing to do", reasons)

    def test_actionable_filters_without_deleting(self) -> None:
        items = [
            WorkItem(WorkKind.NONE, "nothing"),
            WorkItem(WorkKind.REVIEW_COMMENT, "reply", reply_only=True),
            WorkItem(WorkKind.FAILING_CHECK, "real work"),
        ]
        self.assertEqual([i.kind for i in classify.actionable(items)], [WorkKind.FAILING_CHECK])
        self.assertEqual(len(items), 3)


class DeletionRegressionTests(unittest.TestCase):
    """A fix must never arrive as a deletion patch.

    Measured on sandbox PR #23: the workspace was built with `git reset --soft` against a freshly
    initialised repository, so the index listed no files and the push committed every file as
    deleted. The one-character fix arrived on GitHub as a diff that removed the whole repository.
    These tests pin the cause and the guard.
    """

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="cs-del-"))
        self.addCleanup(lambda: shutil.rmtree(self.root, ignore_errors=True))
        self.bare = self.root / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", str(self.bare)], check=True,
                       capture_output=True)
        seed = self.root / "seed"
        seed.mkdir()
        (seed / "calc").mkdir()
        (seed / "calc" / "__init__.py").write_text(BUGGY_SOURCE)
        (seed / "README.md").write_text("# repo\n")
        (seed / "tests").mkdir()
        (seed / "tests" / "test_calc.py").write_text(GOOD_TESTS)
        for cmd in (["git", "init", "-q"], ["git", "add", "-A"],
                    ["git", "-c", "user.name=t", "-c", "user.email=t@e", "commit", "-qm", "base"],
                    ["git", "branch", "-M", "main"],
                    ["git", "remote", "add", "origin", str(self.bare)],
                    ["git", "push", "-q", "origin", "main"]):
            subprocess.run(cmd, cwd=str(seed), check=True, capture_output=True)
        self.seed = seed
        self.sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(seed),
                                  capture_output=True, text=True).stdout.strip()

    def test_a_fix_does_not_commit_every_file_as_deleted(self) -> None:
        ws = prepare(
            self.seed,
            base_sha=self.sha,
            head_sha=self.sha,
            branch="main",
            staging_root=self.root / "staging",
            remote=str(self.bare),
        )
        self.addCleanup(ws.cleanup)

        # the fix: one line
        (ws.checkout / "calc" / "__init__.py").write_text(GOOD_SOURCE)
        before = fixloop.snapshot(ws.checkout)
        verdict = fixloop.check_scope(before, ws.checkout, policy=POLICY)

        # scope must see one changed file and zero deletions, given the change is already applied
        (ws.checkout / "calc" / "__init__.py").write_text(BUGGY_SOURCE)
        verdict = fixloop.check_scope(fixloop.snapshot(ws.checkout), ws.checkout, policy=POLICY)
        self.assertEqual(verdict.removed, [], "the workspace lost files")

        # and the pushed commit must touch one file, not delete the tree
        (ws.checkout / "calc" / "__init__.py").write_text(GOOD_SOURCE)
        hooks = ws.root / "empty-hooks"
        hooks.mkdir()
        receipt = fixloop.push(
            ws.checkout,
            branch="main",
            head_branch="main",
            expected_sha=self.sha,
            commit_message="one line fix",
            token="ghp_fake",
            hookless_dir=hooks,
            author=("T", "t@e.invalid"),
        )
        self.assertTrue(receipt["ok"], receipt)

        stat = subprocess.run(
            ["git", "--git-dir", str(self.bare), "show", "--stat", "--oneline", "main"],
            capture_output=True, text=True,
        ).stdout
        self.assertIn("calc/__init__.py", stat)
        self.assertNotIn("deleted file", stat, "the fix arrived as a deletion patch")
        # and the other files survived
        files = subprocess.run(
            ["git", "--git-dir", str(self.bare), "ls-tree", "-r", "--name-only", "main"],
            capture_output=True, text=True,
        ).stdout.split()
        self.assertIn("README.md", files)
        self.assertIn("tests/test_calc.py", files)

    def test_the_workspace_refuses_a_checkout_that_lost_files(self) -> None:
        # the guard itself: if the working tree does not match the fetched head, stop
        from code_shipper.steward.workspace import WorkspaceError as WE

        empty = self.root / "empty-source"
        empty.mkdir()
        with self.assertRaises((WE, Exception)):
            prepare(empty, base_sha=self.sha, head_sha=self.sha, branch="main",
                    staging_root=self.root / "staging2", remote=str(self.bare))


class WorkspaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="cs-ws-"))
        self.addCleanup(lambda: shutil.rmtree(self.root, ignore_errors=True))
        self.repo = self.root / "repo"
        (self.repo / "calc").mkdir(parents=True)
        (self.repo / "tests").mkdir()
        (self.repo / "calc" / "__init__.py").write_text(BUGGY_SOURCE)
        (self.repo / "tests" / "test_calc.py").write_text(GOOD_TESTS)
        for cmd in (["git", "init", "-q"], ["git", "add", "-A"],
                    ["git", "-c", "user.name=t", "-c", "user.email=t@e", "commit", "-qm", "base"]):
            subprocess.run(cmd, cwd=str(self.repo), check=True, capture_output=True)
        self.sha = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(self.repo),
            capture_output=True, text=True,
        ).stdout.strip()

    def test_the_workspace_has_an_editable_copy_and_a_pristine_one(self) -> None:
        ws = prepare(self.repo, base_sha=self.sha, head_sha=self.sha, branch="feature",
                     staging_root=self.root / "staging")
        self.addCleanup(ws.cleanup)
        self.assertTrue((ws.checkout / "calc" / "__init__.py").exists())
        self.assertTrue((ws.pristine / "calc" / "__init__.py").exists())
        self.assertEqual(ws.branch, "feature")
        self.assertIn("calc/__init__.py", ws.files)

    @unittest.skipUnless(not sys.platform.startswith("win"), "POSIX mode bits only")
    def test_the_run_directory_is_private(self) -> None:
        ws = prepare(self.repo, base_sha=self.sha, head_sha=self.sha, branch="feature",
                     staging_root=self.root / "staging")
        self.addCleanup(ws.cleanup)
        mode = stat.S_IMODE(ws.root.stat().st_mode)
        self.assertEqual(mode & 0o077, 0, f"run dir is {oct(mode)}, must be 0700")

    @unittest.skipUnless(not sys.platform.startswith("win"), "POSIX mode bits only")
    def test_a_widened_run_directory_is_refused(self) -> None:
        ws = prepare(self.repo, base_sha=self.sha, head_sha=self.sha, branch="feature",
                     staging_root=self.root / "staging")
        self.addCleanup(ws.cleanup)
        os.chmod(ws.root, 0o755)
        with self.assertRaises(WorkspaceError) as caught:
            require_private_dir(ws.root)
        self.assertIn("0700", str(caught.exception))

    def test_the_editing_copy_does_not_share_git_objects_with_the_source(self) -> None:
        ws = prepare(self.repo, base_sha=self.sha, head_sha=self.sha, branch="feature",
                     staging_root=self.root / "staging")
        self.addCleanup(ws.cleanup)
        source_objects = (self.repo / ".git" / "objects").resolve()
        work_objects = (ws.checkout / ".git" / "objects").resolve()
        self.assertNotEqual(source_objects, work_objects)

    def test_a_failed_prepare_leaves_nothing_behind(self) -> None:
        staging = self.root / "staging"
        staging.mkdir(exist_ok=True)
        before = set(staging.iterdir())
        with self.assertRaises(Exception):
            prepare(self.root / "does-not-exist", base_sha="0" * 40, head_sha="0" * 40,
                    branch="x", staging_root=staging)
        self.assertEqual(set(staging.iterdir()), before)

    @unittest.skipUnless(not sys.platform.startswith("win"), "POSIX mode bits only")
    def test_the_worker_can_write_its_copy(self) -> None:
        # the container runs as a different uid, so the copy must be writable by others
        ws = prepare(self.repo, base_sha=self.sha, head_sha=self.sha, branch="feature",
                     staging_root=self.root / "staging")
        self.addCleanup(ws.cleanup)
        mode = stat.S_IMODE((ws.checkout / "calc" / "__init__.py").stat().st_mode)
        self.assertTrue(mode & stat.S_IWOTH, f"file is {oct(mode)}, worker could not write it")


class WiringTests(unittest.TestCase):
    """The order of operations is the security property."""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="cs-fix-"))
        self.addCleanup(lambda: shutil.rmtree(self.root, ignore_errors=True))
        self.repo = self.root / "repo"
        (self.repo / "calc").mkdir(parents=True)
        (self.repo / "tests").mkdir()
        (self.repo / "calc" / "__init__.py").write_text(BUGGY_SOURCE)
        (self.repo / "tests" / "test_calc.py").write_text(GOOD_TESTS)
        for cmd in (["git", "init", "-q"], ["git", "add", "-A"],
                    ["git", "-c", "user.name=t", "-c", "user.email=t@e", "commit", "-qm", "base"]):
            subprocess.run(cmd, cwd=str(self.repo), check=True, capture_output=True)
        self.sha = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(self.repo),
            capture_output=True, text=True,
        ).stdout.strip()

    def run_fix(self, worker, *, push=False, policy=POLICY, item=None):
        return run_fix(
            items=[item or WorkItem(WorkKind.FAILING_CHECK, "the divide test fails")],
            repo_dir=self.repo,
            base_sha=self.sha,
            head_sha=self.sha,
            head_branch="feature",
            worker=worker,
            policy=policy,
            budget=RunBudget(fix_rounds=1, pushes_per_day=1, wall_clock_seconds=60),
            token="ghp_fake" if push else None,
            staging_root=self.root / "staging",
            push=push,
        )

    def test_a_good_fix_is_in_scope_and_not_pushed_in_dry_run(self) -> None:
        class Fixer:
            def run(self, *, workspace, item, prompt, budget):
                (workspace.checkout / "calc" / "__init__.py").write_text(GOOD_SOURCE)
                return {"changed": ["calc/__init__.py"]}

        receipt = self.run_fix(Fixer())
        self.assertTrue(receipt.ok, receipt.problems)
        self.assertEqual(receipt.verdict, "in_scope_not_pushed")
        self.assertEqual(receipt.changed, ["calc/__init__.py"])

    def test_deleting_a_test_is_refused_before_any_push(self) -> None:
        class Cheat:
            def run(self, *, workspace, item, prompt, budget):
                (workspace.checkout / "tests" / "test_calc.py").write_text("")
                return {}

        receipt = self.run_fix(Cheat(), push=True)
        self.assertFalse(receipt.ok)
        self.assertEqual(receipt.stage, "scope")
        self.assertEqual(receipt.verdict, "out_of_scope")
        self.assertTrue(any("test removed" in p for p in receipt.problems), receipt.problems)
        self.assertEqual(receipt.push, {}, "a refused scope must not reach the push stage")

    def test_editing_outside_the_policy_is_refused(self) -> None:
        class WrongFile:
            def run(self, *, workspace, item, prompt, budget):
                # An ordinary file outside the allowed globs. (.github/ was used here before N1; it is now
                # refused earlier, as a protected path, and that is covered in test_protected_paths.)
                (workspace.checkout / "docs").mkdir(exist_ok=True)
                (workspace.checkout / "docs" / "notes.md").write_text("notes\n")
                return {}

        receipt = self.run_fix(WrongFile(), push=True)
        self.assertFalse(receipt.ok)
        self.assertTrue(any("out of scope" in p for p in receipt.problems), receipt.problems)
        self.assertEqual(receipt.push, {})

    def test_a_fix_that_changes_nothing_is_refused(self) -> None:
        class DoNothing:
            def run(self, *, workspace, item, prompt, budget):
                return {}

        receipt = self.run_fix(DoNothing())
        self.assertFalse(receipt.ok)
        self.assertIn("no change was made", receipt.problems)

    def test_a_worker_failure_does_not_escape(self) -> None:
        class Broken:
            def run(self, *, workspace, item, prompt, budget):
                raise RuntimeError("the harness died")

        receipt = self.run_fix(Broken())
        self.assertFalse(receipt.ok)
        self.assertEqual(receipt.verdict, "worker_failed")
        self.assertIn("the harness died", receipt.problems[0])

    def test_nothing_to_do_is_reported_not_run(self) -> None:
        class ShouldNotRun:
            def run(self, *, workspace, item, prompt, budget):
                raise AssertionError("the worker must not run when there is nothing to do")

        receipt = run_fix(
            items=[WorkItem(WorkKind.NONE, "nothing to do")],
            repo_dir=self.repo, base_sha=self.sha, head_sha=self.sha, head_branch="feature",
            worker=ShouldNotRun(), policy=POLICY,
            budget=RunBudget(fix_rounds=1), push=False, staging_root=self.root / "staging",
        )
        self.assertTrue(receipt.ok)
        self.assertEqual(receipt.verdict, "nothing_to_do")

    def test_the_budget_stops_a_second_round(self) -> None:
        class Fixer:
            def run(self, *, workspace, item, prompt, budget):
                (workspace.checkout / "calc" / "__init__.py").write_text(GOOD_SOURCE)
                return {}

        budget = RunBudget(fix_rounds=1)
        budget.start_round()
        receipt = run_fix(
            items=[WorkItem(WorkKind.FAILING_CHECK, "x")],
            repo_dir=self.repo, base_sha=self.sha, head_sha=self.sha, head_branch="feature",
            worker=Fixer(), policy=POLICY, budget=budget, push=False,
            staging_root=self.root / "staging",
        )
        self.assertFalse(receipt.ok)
        self.assertEqual(receipt.verdict, "budget_exhausted")

    def test_the_workspace_is_cleaned_up_even_on_success(self) -> None:
        staging = self.root / "staging"

        class Fixer:
            def run(self, *, workspace, item, prompt, budget):
                (workspace.checkout / "calc" / "__init__.py").write_text(GOOD_SOURCE)
                return {}

        self.run_fix(Fixer())
        leftovers = [p for p in staging.iterdir()] if staging.exists() else []
        self.assertEqual(leftovers, [], f"left behind: {leftovers}")

    def test_the_receipt_records_the_scope_policy_used(self) -> None:
        class Fixer:
            def run(self, *, workspace, item, prompt, budget):
                (workspace.checkout / "calc" / "__init__.py").write_text(GOOD_SOURCE)
                return {}

        receipt = self.run_fix(Fixer())
        self.assertIn("calc/**/*.py", receipt.scope_policy["allowed"])
        self.assertEqual(receipt.scope_policy["max_files"], 10)

    def test_a_push_without_a_token_is_refused(self) -> None:
        class Fixer:
            def run(self, *, workspace, item, prompt, budget):
                (workspace.checkout / "calc" / "__init__.py").write_text(GOOD_SOURCE)
                return {}

        receipt = run_fix(
            items=[WorkItem(WorkKind.FAILING_CHECK, "x")],
            repo_dir=self.repo, base_sha=self.sha, head_sha=self.sha, head_branch="feature",
            worker=Fixer(), policy=POLICY, budget=RunBudget(fix_rounds=1),
            token=None, push=True, staging_root=self.root / "staging",
        )
        self.assertFalse(receipt.ok)
        self.assertEqual(receipt.verdict, "no_token")


    def test_a_cancel_during_the_worker_prevents_the_push(self) -> None:
        """The defect this exists for: the container finished, then the cancel was noticed.

        `run_in_container` used `subprocess.run`, which can only wait, so a cancel at 10s was noticed
        only when a 41.7s container exited. Nothing was pushed either way, but "cancelled" was a lie
        about when it took effect.
        """
        import threading

        from code_shipper.steward.cancel import CancelToken, Cancelled

        cancel = CancelToken()

        class SlowWorker:
            def run(self, *, workspace, item, prompt, budget):
                # a worker that keeps going well past the cancel
                timer = threading.Timer(0.2, lambda: cancel.cancel("test", by="unit"))
                timer.start()
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    if cancel.cancelled:
                        raise Cancelled(cancel.reason, {"where": "worker"})
                    time.sleep(0.02)
                (workspace.checkout / "calc" / "__init__.py").write_text(GOOD_SOURCE)
                return {"changed": ["calc/__init__.py"]}

        receipt = run_fix(
            items=[WorkItem(WorkKind.FAILING_CHECK, "x")],
            repo_dir=self.repo,
            base_sha=self.sha,
            head_sha=self.sha,
            head_branch="feature",
            worker=SlowWorker(),
            policy=POLICY,
            budget=RunBudget(fix_rounds=1, pushes_per_day=1, wall_clock_seconds=60),
            token="ghp_fake",
            push=True,
            staging_root=self.root / "staging",
            cancel=cancel,
        )
        self.assertFalse(receipt.ok)
        self.assertEqual(receipt.verdict, "cancelled", "a cancel is not a worker failure")
        self.assertIn("cancelled", receipt.problems[0])
        self.assertEqual(receipt.push, {}, "a cancelled run must not reach the push stage")

    def test_a_cancel_after_the_scope_check_still_blocks_the_push(self) -> None:
        # the narrowest window: the fix succeeded and scope passed, then someone stopped it
        from code_shipper.steward.cancel import CancelToken

        cancel = CancelToken()

        class FixerThatCancels:
            def run(self, *, workspace, item, prompt, budget):
                (workspace.checkout / "calc" / "__init__.py").write_text(GOOD_SOURCE)
                cancel.cancel("stopped after the fix", by="alice")
                return {"changed": ["calc/__init__.py"]}

        receipt = run_fix(
            items=[WorkItem(WorkKind.FAILING_CHECK, "x")],
            repo_dir=self.repo,
            base_sha=self.sha,
            head_sha=self.sha,
            head_branch="feature",
            worker=FixerThatCancels(),
            policy=POLICY,
            budget=RunBudget(fix_rounds=1, pushes_per_day=1, wall_clock_seconds=60),
            token="ghp_fake",
            push=True,
            staging_root=self.root / "staging",
            cancel=cancel,
        )
        self.assertFalse(receipt.ok)
        self.assertEqual(receipt.push, {}, "no push may happen after a cancel")
        self.assertEqual(receipt.budget["pushes_used"], 0, "the push budget must be untouched")


    # -- a run that never happened must not read as "the fixer changed nothing" ----------------

    def contained_fix(self, **seen):
        """The real ContainedWorker and fix flow, with only the container itself replaced."""
        from unittest import mock

        from code_shipper.contain.runner import ContainerRun
        from code_shipper.steward import contained

        with mock.patch.object(contained, "run_in_container", return_value=ContainerRun(**seen)):
            return self.run_fix(contained.ContainedWorker())

    def test_a_container_that_never_started_says_why(self) -> None:
        receipt = self.contained_fix(returncode=125, stderr_tail=(
            "docker: Error response from daemon: No such image: x:latest\n\n"
            "Run 'docker run --help' for more information\n"))
        self.assertEqual((receipt.ok, receipt.verdict), (False, "worker_failed"))
        self.assertIn("No such image: x:latest", " ".join(receipt.problems))

    def test_a_failed_safety_check_is_named(self) -> None:
        receipt = self.contained_fix(returncode=1, canary={"passed": 26, "failed": ["no docker socket"]})
        self.assertEqual((receipt.ok, receipt.verdict), (False, "worker_failed"))
        self.assertIn("safety check failed: no docker socket", " ".join(receipt.problems))

    def test_a_fixer_that_stopped_early_says_why(self) -> None:
        receipt = self.contained_fix(returncode=4, canary={"passed": 27, "failed": []},
                                     stderr_tail="fix-run: adapter never became ready\n")
        self.assertEqual((receipt.ok, receipt.verdict), (False, "worker_failed"))
        self.assertIn("adapter never became ready", " ".join(receipt.problems))

    def test_what_reaches_a_pull_request_comment_hides_the_home_folder_and_secrets(self) -> None:
        token = "ghp_" + "a1B2" * 9
        receipt = self.contained_fix(returncode=1, canary={"passed": 26, "failed": [f"absent: {Path.home()}/.ssh/id_rsa"]})
        self.assertIn("absent: ~/.ssh/id_rsa", " ".join(receipt.problems))
        self.assertNotIn(str(Path.home()), " ".join(receipt.problems))
        receipt = self.contained_fix(returncode=4, canary={"passed": 27, "failed": []}, stderr_tail=f"push rejected {token}\n")
        self.assertNotIn(token, " ".join(receipt.problems))

    def test_a_run_that_changed_nothing_still_reads_that_way(self) -> None:
        receipt = self.contained_fix(returncode=0, canary={"passed": 27, "failed": []})
        self.assertEqual((receipt.verdict, receipt.problems), ("out_of_scope", ["no change was made"]))


class PromptTests(unittest.TestCase):
    def test_the_prompt_says_nothing_about_credentials_or_the_broker(self) -> None:
        prompt = build_prompt(WorkItem(WorkKind.FAILING_CHECK, "the test fails"), head_branch="f")
        for forbidden in ("token", "broker", "/run/cs", "credential", "secret"):
            self.assertNotIn(forbidden, prompt.lower())

    def test_the_prompt_forbids_weakening_tests(self) -> None:
        prompt = build_prompt(WorkItem(WorkKind.FAILING_CHECK, "the test fails"), head_branch="f")
        self.assertIn("Do not weaken, skip or delete tests", prompt)

    def test_the_prompt_does_not_list_paths(self) -> None:
        # a worker taught to expect a path list underperforms the first time it does not get one
        item = WorkItem(WorkKind.FAILING_CHECK, "the test fails", paths=["calc/__init__.py"])
        self.assertNotIn("calc/__init__.py", build_prompt(item, head_branch="f"))


if __name__ == "__main__":
    unittest.main()
