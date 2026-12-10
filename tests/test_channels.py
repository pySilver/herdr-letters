"""A wait on Core's subscription misses no letter, on a pipe with a scripted read."""

import os
from typing import TYPE_CHECKING, cast

import pytest

from herdr_letters import channels
from herdr_letters.errors import Unanswered

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import IO

    from herdr_letters.box import Letter

RECEIPT = b'{"result":{"subscribed":true}}\n'


class Stream:
    """The read end of a pipe that records each line it gives in `log`."""

    def __init__(self, descriptor: int, log: list[str]) -> None:
        self.file = os.fdopen(descriptor, "rb", buffering=0)
        self.log = log

    def fileno(self) -> int:
        return self.file.fileno()

    def readline(self) -> bytes:
        self.log.append("line")
        return self.file.readline()


def waited(lines: bytes, *reads: tuple[str, ...], close: bool = False, wait: float = 30) -> list:
    log: list[str] = []
    outcomes = list(reads)

    def read() -> tuple[str, ...]:
        log.append("read")
        return outcomes.pop(0)

    out, into = os.pipe()
    os.write(into, lines)
    if close:
        os.close(into)
    stream = Stream(out, log)
    try:
        deadline = channels.time.monotonic() + wait
        got = channels.subscribed(
            cast("IO[bytes]", stream), cast("Callable[[], tuple[Letter, ...]]", read), deadline
        )
        return [got, *log]
    finally:
        stream.file.close()
        if not close:
            os.close(into)


def test_a_letter_that_arrives_during_a_wait_is_not_missed() -> None:
    # A letter that landed before the receipt is read at once after it.
    assert waited(RECEIPT, ("L",)) == [("L",), "line", "read"]
    # One that lands later wakes the wait through the change event.
    event = b'{"method":"doc.changed"}\n'
    assert waited(RECEIPT + event, (), ("L",)) == [("L",), "line", "read", "line", "read"]
    # With no receipt before the deadline, the wait reads once and returns.
    assert waited(b"", (), wait=0) == [(), "read"]
    with pytest.raises(Unanswered, match="closed"):
        waited(b"", close=True)
