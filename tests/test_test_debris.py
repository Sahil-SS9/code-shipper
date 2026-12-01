"""M11b item E: the test suite must not leave anything in /tmp, and must not race a child to do it.

`tests/test_phase5_host.py` and `tests/test_phase5_plugin.py` each install the plugin into a throwaway
`HERMES_HOME`. `hermes` meets a fresh home by starting a **detached** child to install the catalog's default
plugins (`hermes_cli.default_plugins.spawn_install`). That child outlives the command, so removing the home in
`addCleanup` raced it: the directory was deleted, the child wrote `cache/left-core-default-plugins.failed` into
the path it still held, and the directory came back. One leftover per run — 243 directories after a day of
gates, and nothing noticed because they are empty and harmless.

The fix is the supported one: the throwaway home carries `security.allow_lazy_installs: false`, so
`fetch_policy` says "denied" and `spawn_install` returns before starting a child. The env opt-out is not a
substitute — it blocks the dependency sync the CLI needs and the tests then fail to import.
"""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class ThrowawayHomeTests(unittest.TestCase):
    def helper(self) -> tuple[Path, str]:
        from tests.test_phase5_host import throwaway_home

        return throwaway_home()

    def test_the_home_refuses_fetching_so_no_child_is_spawned(self) -> None:
        home, cleanup = self.helper()
        self.addCleanup(cleanup)
        config = (home / "config.yaml").read_text(encoding="utf-8")
        self.assertIn("allow_lazy_installs: false", config,
                      "the throwaway home allows fetching, so hermes starts a detached installer it outlives")

    def test_the_home_is_removed_and_does_not_come_back(self) -> None:
        home, cleanup = self.helper()
        self.assertTrue(home.is_dir())
        cleanup()
        self.assertFalse(home.exists(), "the throwaway home survived its own cleanup")

    def test_cleanup_is_idempotent(self) -> None:
        _home, cleanup = self.helper()
        cleanup()
        cleanup()   # a second call must not raise: addCleanup and a tearDown can both reach it

    def test_both_fixtures_get_their_home_from_the_helper(self) -> None:
        """Either the helper's definition (host) or its import (plugin) has to be there."""
        for name in ("test_phase5_host.py", "test_phase5_plugin.py"):
            source = (ROOT / "tests" / name).read_text(encoding="utf-8")
            self.assertIn("throwaway_home", source, f"{name} builds its own home")
        helper = (ROOT / "tests" / "test_phase5_host.py").read_text(encoding="utf-8")
        self.assertIn("allow_lazy_installs: false", helper,
                      "the shared home helper lets hermes start a detached installer")

    def test_the_plugin_fixture_no_longer_builds_a_bare_home(self) -> None:
        source = (ROOT / "tests" / "test_phase5_plugin.py").read_text(encoding="utf-8")
        self.assertNotIn('mkdtemp(prefix="cs-hermes-home-")', source,
                         "test_phase5_plugin.py still creates a home the child can outlive")

if __name__ == "__main__":
    unittest.main()
