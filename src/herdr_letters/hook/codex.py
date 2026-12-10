"""Codex's SessionStart hook: bind the native thread to its terminal's mailbox.

Codex reads letters through the plugin's MCP tools, and a new letter wakes it through its
native queue.
"""

from typing import TYPE_CHECKING

from herdr_letters.hook import command, raw

if TYPE_CHECKING:
    from collections.abc import Mapping


def answer(environ: Mapping[str, str]) -> str:
    """Bind the thread. The hook prints nothing."""
    found = raw.event()
    own = command.native(found, environ)
    if own is not None and raw.text(found, "hook_event_name") == "SessionStart":
        command.bind(own, "codex")
    return ""
