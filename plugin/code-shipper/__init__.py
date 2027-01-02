"""/ship: review, fix and prepare pull requests from inside Hermes.

    /ship <owner/repo> <pr> [review|board|fix|stop|status|publish]

This module is a wrapper, not a second implementation. Every rule lives in the CLI, which holds the
broker, the secret scan and the publish gate; duplicating any of them here would be a second copy that
silently stops agreeing with the first.

Declaring `plugin` is deliberately cheap: the host's capability probe imports this file, so nothing
else is imported or run until a command arrives.
"""

from __future__ import annotations

from hermes_sdk import CommandContext, Plugin

__version__ = "0.2.0"

DESCRIPTION = (
    "Review a pull request, fix it within a budget, and get it ready to merge. "
    "Comment-only: never approves and never merges."
)

ARGS_HINT = "review|board|fix|stop|status|publish"

plugin = Plugin()


@plugin.command("ship", DESCRIPTION, args_hint=ARGS_HINT)
def ship(ctx: CommandContext, raw_args: str) -> str:
    from .commands import ship as ship_command

    def setting(key: str, default: object) -> object:
        value = ctx.services.settings.get(key, default)
        return default if value is None else value

    config = {
        "binary": setting("binary", "code-shipper"),
        "default_profile": setting("default_profile", "standard"),
        "allow_ship": setting("allow_ship", False),
    }
    return ship_command.handle(raw_args, config)
