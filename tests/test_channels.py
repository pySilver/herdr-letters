"""A wait on Core's subscription misses no letter, on a pipe with a scripted read."""

import io
import os
from typing import cast

import pytest

from herdr_letters import channels
from herdr_letters.errors import Unanswered

RECEIPT = b'{"result":{"subscribed":true}}\n'


class Lines(channels.Lines):
    """The lines of a pipe, each one it gives recorded in `log`."""

    log: list[str]

    def next(self, deadline: float) -> bytes | None:
        line = super().next(deadline)
        if line is not None:
            self.log.append("line")
        return line


def waited(lines: bytes, *reads: tuple[str, ...], close: bool = False, wait: float = 30) -> list:
    log: list[str] = []
    outcomes = list(reads)
    Lines.log = log

    def read() -> tuple[str, ...]:
        log.append("read")
        return outcomes.pop(0)

    out, into = os.pipe()
    os.write(into, lines)
    if close:
        os.close(into)
    with io.FileIO(out, "rb") as stream, pytest.MonkeyPatch.context() as patch:
        patch.setattr(channels, "Lines", Lines)
        deadline = channels.time.monotonic() + wait
        try:
            got = channels.subscribed(stream, cast("channels.Read", read), deadline)
        finally:
            if not close:
                os.close(into)
    return [got, *log]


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


def test_a_line_that_stalls_halfway_does_not_hold_the_wait_past_its_deadline() -> None:
    start = channels.time.monotonic()
    # Core sends the receipt and half of a change event, then nothing more.
    assert waited(RECEIPT + b'{"method":"doc.', (), (), wait=0.2) == [(), "line", "read", "read"]
    assert channels.time.monotonic() - start < 2
