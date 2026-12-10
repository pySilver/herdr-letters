"""Call this app's command line for the terminal and native session that raised a hook."""

import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING

from herdr_letters.hook import raw
from herdr_letters.seat import NATIVE

if TYPE_CHECKING:
    from collections.abc import Mapping

type Environment = dict[str, str]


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
    """A refusal, a timeout and an invalid reply cannot wake a session."""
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
    if proc.returncode:
        return {}
    try:
        envelope = json.loads(proc.stdout)
    except ValueError:
        return {}
    if isinstance(envelope, dict) and envelope.get("ok") is True:
        reply = envelope.get("result")
        if isinstance(reply, dict):
            return reply
    return {}


def bind(environ: Mapping[str, str], agent: str) -> bool:
    """The CLI checks the foreground program before it associates the native id."""
    return bool(response(environ, "bind", agent, environ[NATIVE]))
