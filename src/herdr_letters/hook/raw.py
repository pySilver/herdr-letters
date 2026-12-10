"""A hook's event: the JSON object the agent writes on the hook's stdin.

The event is read until its first whole JSON object, or for `WAIT` seconds at most, so a pipe
that stays open never holds the hook.
"""

import json
import os
import select
import sys
import time

type Event = dict[str, object]

# How long a hook waits for its event on stdin. A guess: the agent writes the event and closes
# the pipe at once, and a stuck pipe must not hold the hook.
WAIT = 2.0
CHUNK = 65536


def event() -> Event:
    """The hook's event from stdin: its first whole JSON object, or an empty one."""
    deadline = time.monotonic() + WAIT
    descriptor = sys.stdin.fileno()
    received = b""
    while chunk := next_chunk(descriptor, deadline):
        received += chunk
        found = parsed(received)
        if found is not None:
            return found
    return {}


def next_chunk(descriptor: int, deadline: float) -> bytes:
    left = deadline - time.monotonic()
    if left <= 0:
        return b""
    ready, _, _ = select.select([descriptor], [], [], left)
    return os.read(descriptor, CHUNK) if ready else b""


def parsed(received: bytes) -> Event | None:
    """`received` as a JSON object; an empty one for JSON of another kind; None while it is
    no whole JSON yet."""
    try:
        found = json.loads(received)
    except ValueError:
        return None
    return found if isinstance(found, dict) else {}


def text(found: Event, key: str) -> str:
    """The event's `key` when it is a text, else an empty one."""
    named = found.get(key)
    return named if isinstance(named, str) else ""
