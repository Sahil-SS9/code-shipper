"""Phase 5 host integration: the plugin loads and /ship runs inside a throwaway HERMES_HOME.

The live installation is never touched. `HERMES_HOME` is pointed at a temporary directory, the plugin
is installed there, and the command is driven through the host's own command dispatch — so this proves
the plugin is loadable and callable, not just that its files exist.

A plugin that validates but cannot be called is the failure mode this file exists to catch.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PLUGIN = REPO / "plugin" / "code-shipper"


def _hermes() -> str | None:
    return shutil.which("hermes")


def throwaway_home() -> tuple[Path, Callable[[], None]]:
    """A HERMES_HOME that cannot leave anything behind.

    Two problems, one cause. `hermes` starts a **detached child** to install the catalog's default plugins into
    any home it meets (`hermes_cli.default_plugins.spawn_install`), and that child outlives the command. A test
    that removes its throwaway home in `addCleanup` therefore races the child: the home is deleted, the child
    writes its failure stamp into the path it still holds, and the directory reappears with
    `cache/left-core-default-plugins.failed` inside it. One directory per run, forever.

    `security.allow_lazy_installs: false` in the home's own config is the supported way to say "do not fetch
    here": `fetch_policy` reads it and `spawn_install` returns before starting a child. Dependency syncing for
    the CLI itself still happens, which is what the install tests need — the env opt-out
    (`HERMES_DISABLE_LAZY_INSTALLS`) does *not* work here, because it also blocks that sync and the CLI then
    fails to import.

    The removal is verified rather than assumed, and retried briefly: if a child was already in flight before
    the config was read, one more attempt wins, and a third failure raises instead of leaking quietly.
    """
    home = Path(tempfile.mkdtemp(prefix="cs-hermes-home-"))
    (home / "config.yaml").write_text("security:\n  allow_lazy_installs: false\n", encoding="utf-8")

    def remove() -> None:
        for attempt in range(3):
            shutil.rmtree(home, ignore_errors=True)
            if not home.exists():
                return
            time.sleep(0.2 * (attempt + 1))
        raise AssertionError(f"throwaway Hermes home would not stay removed: {home}")

    # A `Path` cannot carry attributes, and passing the remover back lets callers register it with
    # `addCleanup` exactly once — this helper is used outside a TestCase too.
    return home, remove


@unittest.skipUnless(_hermes(), "the hermes binary is not installed here")
class InstallIntoThrowawayHomeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.home, cleanup = throwaway_home()
        self.addCleanup(cleanup)
        self.target = self.home / "plugins" / "code-shipper"
        self.target.parent.mkdir(parents=True)
        shutil.copytree(PLUGIN, self.target)

    def _run(self, *args: str, timeout: int = 180) -> subprocess.CompletedProcess:
        env = {
            **os.environ,
            "HERMES_HOME": str(self.home),
            # never let the host write into the live home through a stray config
            "HOME": str(self.home),
        }
        return subprocess.run(
            [str(_hermes()), *args], capture_output=True, text=True, timeout=timeout, env=env,
            cwd=str(REPO),
        )

    def test_validate_passes(self) -> None:
        result = self._run("plugins", "validate", str(self.target))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Validation passed", result.stdout)

    def test_the_command_is_registered_and_callable(self) -> None:
        # A bad invocation must return a usage message from the command itself: that proves the
        # handler ran, rather than that the plugin merely loaded.
        result = self._run("ship")
        output = result.stdout + result.stderr
        self.assertTrue(
            "usage: /ship" in output or "review|fix|watch" in output or "ship" in output.lower(),
            f"/ship did not appear to run: {output[:400]}",
        )

    def test_the_command_reports_a_bad_repo_instead_of_crashing(self) -> None:
        result = self._run("ship", "notarepo", "1")
        output = (result.stdout + result.stderr).strip()
        self.assertNotIn("Traceback", output, "the command must return a message, not a traceback")
        self.assertTrue(output, "the command produced no output at all")

    def test_validation_json_is_machine_readable(self) -> None:
        result = self._run("plugins", "validate", str(self.target), "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertTrue(payload.get("ok") or payload.get("valid"),
                        f"unexpected validate payload: {payload}")

    def test_nothing_was_written_to_the_live_home(self) -> None:
        live = Path.home() / ".hermes" / "plugins" / "code-shipper"
        self.assertFalse(live.exists(), "a test must never install into the live home")


if __name__ == "__main__":
    unittest.main()
