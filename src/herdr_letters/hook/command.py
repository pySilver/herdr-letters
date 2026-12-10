"""Call this app's command line for the terminal and native session that raised a hook."""

import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING

from herdr_letters.cli.common import MOVED, UNBOUND
from herdr_letters.hook import raw
from herdr_letters.seat import NATIVE

if TYPE_CHECKING:
    from collections.abc import Mapping

type Environment = dict[str, str]

# A refusal that says the mailbox is no longer this session's. No later call can change it.
FINAL = frozenset((MOVED, UNBOUND))


class Ended(Exception):
    """The mailbox is not this session's any more."""


def terminal(environ: Mapping[str, str]) -> bool:
    """Only a shell inside Herdr Core receives this pair."""
    socket = environ.get("HC_TERMINAL_SOCKET", "")
    return bool(environ.get("HC_TERMINAL_ID")) and socket.startswith("/")


def native(found: raw.Event, environ: Mapping[str, str]) -> Environment | None:
    """Bind the hook's own top-level native session. The CLI verifies the process."""
    session = raw.text(found, "session_id")
    if not session or found.get("agent_id") or not terminal(environ):
        return None
    return {**environ, NATIVE: session}


def own_command() -> str:
    """The app's command: the one beside the Python that runs this hook."""
    return f"{os.path.dirname(sys.executable)}/herdr-letters"


def response(environ: Mapping[str, str], *words: str, timeout: int = 10) -> raw.Event:
    """The command's result; an empty one for a failure that a later call may not meet.

    Ended for a refusal that says the mailbox is no longer this session's."""
    try:
        proc = subprocess.run(
            (own_command(), *words),
            env=environ,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except OSError, subprocess.TimeoutExpired:
        return {}
    try:
        envelope = json.loads(proc.stdout)
    except ValueError:
        return {}
    if not isinstance(envelope, dict):
        return {}
    refusal = envelope.get("refusal")
    if isinstance(refusal, dict) and refusal.get("code") in FINAL:
        raise Ended(refusal.get("why"))
    if proc.returncode == 0 and envelope.get("ok") is True:
        reply = envelope.get("result")
        if isinstance(reply, dict):
            return reply
    return {}


def bind(environ: Mapping[str, str], agent: str) -> bool:
    """The CLI checks the foreground program before it associates the native id. False for
    a failure a later call may not meet; Ended for a final refusal."""
    return bool(response(environ, "bind", agent, environ[NATIVE]))
