"""M8: `scripts/run_tests.sh` must report a red suite, and must not run on an interpreter it says it
does not support.

Measured at 4dfdd4a, from a scratch export with one deliberately failing test in the tree:

    $ ./scripts/run_tests.sh
    FAILED (failures=2, skipped=10)
    $ echo $?
    0

The script piped `unittest discover` through `tail -n 20`, so the status it returned was `tail`'s, and the
suite's own exit code was thrown away. Anyone reading it got a green result from a red suite — the exact
class of failure this repo keeps finding in documentation, here inside the verification tool.

It also ran bare `python3`, which is 3.14.9 on the build machine, outside the 3.11–3.13 range the gate
supports. A result from an unsupported interpreter is not evidence, so the script now refuses instead of
producing one.

These tests drive the real script against a throwaway two-test tree, so they exercise the actual pipe and
the actual exit status rather than asserting on the script's source. A source assertion is kept as a
second line of defence: it is what catches a re-introduced `| tail` in review, before anyone trusts a run.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "run_tests.sh"
ALLOWED = ("python3.11", "python3.12", "python3.13")

PASSING = '''
import unittest


class Sample(unittest.TestCase):
    def test_this_passes(self) -> None:
        self.assertTrue(True)
'''

FAILING = PASSING + '''
    def test_this_fails(self) -> None:
        self.fail("deliberate failure: the suite is red")
'''


def allowed_interpreter() -> str:
    for name in ALLOWED:
        found = shutil.which(name)
        if found:
            return found
    raise unittest.SkipTest(f"no 3.11-3.13 interpreter on PATH (looked for {', '.join(ALLOWED)})")


class ScriptFixture(unittest.TestCase):
    """A throwaway tree holding the real script and one test module."""

    def tree(self, test_source: str) -> Path:
        root = Path(tempfile.mkdtemp(prefix="run-tests-"))
        self.addCleanup(shutil.rmtree, root, True)
        (root / "scripts").mkdir()
        shutil.copy2(SCRIPT, root / "scripts" / "run_tests.sh")
        (root / "tests").mkdir()
        (root / "tests" / "__init__.py").write_text("")
        (root / "tests" / "test_sample.py").write_text(test_source)
        return root

    def run_script(self, root: Path, **env_over: str) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **env_over)
        return subprocess.run(
            ["sh", str(root / "scripts" / "run_tests.sh")],
            capture_output=True, text=True, env=env, cwd=str(root),
        )


class TheSuiteExitStatusIsReturnedTests(ScriptFixture):
    def test_a_failing_suite_makes_the_script_fail(self) -> None:
        root = self.tree(FAILING)
        result = self.run_script(root, CODE_SHIPPER_PYTHON=allowed_interpreter())
        self.assertNotEqual(result.returncode, 0,
                            "a red suite must not produce a zero exit status\n"
                            + result.stdout + result.stderr)

    def test_the_failure_is_visible_in_the_output(self) -> None:
        """Losing the exit code and discarding the evidence are the same defect: fix both."""
        root = self.tree(FAILING)
        result = self.run_script(root, CODE_SHIPPER_PYTHON=allowed_interpreter())
        self.assertIn("deliberate failure", result.stdout + result.stderr)

    def test_a_green_suite_still_succeeds(self) -> None:
        """The control: the fix must not be 'always exit non-zero'."""
        root = self.tree(PASSING)
        result = self.run_script(root, CODE_SHIPPER_PYTHON=allowed_interpreter())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # unittest writes its summary to stderr; both streams are the reader's evidence.
        self.assertIn("OK", result.stdout + result.stderr)

    def test_the_script_does_not_pipe_the_suite_through_tail(self) -> None:
        for line in SCRIPT.read_text().splitlines():
            if "unittest" in line and "discover" in line:
                self.assertNotIn("|", line,
                                 f"the suite's status must not be a pipeline's: {line.strip()}")


class TheInterpreterIsCheckedTests(ScriptFixture):
    """A refusal, not a warning: an unsupported interpreter cannot produce gate evidence."""

    def fake_interpreter(self, version: str, log: Path) -> Path:
        path = log.parent / "fake-python"
        path.write_text(
            "#!/bin/sh\n"
            f'printf "%s\\n" "$*" >> {log}\n'
            f'if [ "$1" = "-c" ]; then printf "{version}\\n"; exit 0; fi\n'
            'exit 0\n'
        )
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
        return path

    def test_an_unsupported_interpreter_is_refused(self) -> None:
        root = self.tree(PASSING)
        log = root / "calls.log"
        fake = self.fake_interpreter("3.14", log)
        result = self.run_script(root, CODE_SHIPPER_PYTHON=str(fake))
        self.assertEqual(result.returncode, 2,
                         "an unsupported interpreter is a setup error, not a test result\n"
                         + result.stdout + result.stderr)

    def test_the_refusal_names_the_supported_range_and_the_override(self) -> None:
        root = self.tree(PASSING)
        log = root / "calls.log"
        fake = self.fake_interpreter("3.14", log)
        message = self.run_script(root, CODE_SHIPPER_PYTHON=str(fake)).stderr
        self.assertIn("3.11", message)
        self.assertIn("3.13", message)
        self.assertIn("CODE_SHIPPER_PYTHON", message)

    def test_a_refused_interpreter_never_runs_the_suite(self) -> None:
        """The point of the guard: no number is produced at all, so nothing can be quoted from it."""
        root = self.tree(PASSING)
        log = root / "calls.log"
        fake = self.fake_interpreter("3.14", log)
        self.run_script(root, CODE_SHIPPER_PYTHON=str(fake))
        calls = log.read_text() if log.exists() else ""
        self.assertNotIn("unittest", calls, f"the suite ran anyway: {calls!r}")


if __name__ == "__main__":
    unittest.main()
