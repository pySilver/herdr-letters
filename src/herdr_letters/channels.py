"""A native Core subscription waits for mail without touching the terminal."""

import os
import selectors
import subprocess
import time
from contextlib import ExitStack
from typing import TYPE_CHECKING

import msgspec

from herdr_letters.core import CORE
from herdr_letters.errors import Unanswered
from herdr_letters.wire import TOOL, Reply

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from typing import IO

    from herdr_letters.box import Letter

    type Read = Callable[[], tuple[Letter, ...]]

# The most one read of the subscription takes from the pipe.
CHUNK = 65536


def until(environ: Mapping[str, str], name: str, read: Read, seconds: float) -> tuple[Letter, ...]:
    first = read()
    if first or seconds <= 0:
        return first
    with ExitStack() as stack:
        child = stack.enter_context(
            subprocess.Popen(
                (CORE, "connect"),
                env=environ,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                bufsize=0,
            )
        )
        stack.callback(child.terminate)
        if child.stdin is None or child.stdout is None:
            raise Unanswered(TOOL, "Core event streams are unavailable")
        subscribe(child.stdin, name)
        return subscribed(child.stdout, read, time.monotonic() + seconds)


def subscribe(stream: IO[bytes], name: str) -> None:
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "events.subscribe",
        "params": {"docs": [name]},
    }
    stream.write(b"".join((msgspec.json.encode(request), b"\n")))
    stream.flush()


class Lines:
    """The lines of a raw pipe. A read of a whole line blocks until its newline comes, so
    this reads chunks with a select before each one, and keeps a part line for the next."""

    def __init__(self, stream: IO[bytes]) -> None:
        self.stream = stream
        self.held = b""

    def next(self, deadline: float) -> bytes | None:
        """The next line, or None at the deadline."""
        with selectors.DefaultSelector() as selector:
            selector.register(self.stream, selectors.EVENT_READ)
            while b"\n" not in self.held:
                if not selector.select(max(0, deadline - time.monotonic())):
                    return None
                chunk = os.read(self.stream.fileno(), CHUNK)
                if not chunk:
                    raise Unanswered(TOOL, "Core closed the inbox subscription")
                self.held += chunk
        line, _, self.held = self.held.partition(b"\n")
        return line


def subscribed(stream: IO[bytes], read: Read, deadline: float) -> tuple[Letter, ...]:
    """The subscription receipt comes before the second read, so no change can get lost."""
    lines = Lines(stream)
    receipt = lines.next(deadline)
    if receipt is None:
        return read()
    if bytes(msgspec.json.decode(receipt, type=Reply).body) == b"null":
        raise Unanswered(TOOL, "Core rejected the inbox subscription")
    while True:
        pending = read()
        if pending or time.monotonic() >= deadline:
            return pending
        if lines.next(deadline) is None:
            return read()
