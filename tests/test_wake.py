"""Claude Code's wake hook, called in-process with its command line scripted."""

import fcntl
import io
import os
from typing import TYPE_CHECKING

from herdr_letters.hook import command, raw, wake
from herdr_letters.seat import NATIVE

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

    from herdr_letters.hook.raw import Event


class Script:
    """The hook's calls of the command line: each gets the next reply, and is recorded."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *replies: Event) -> None:
        self.replies = list(replies)
        self.calls: list[str] = []
        monkeypatch.setattr(command, "response", self)
        monkeypatch.setattr(wake, "connected", lambda _parent: True)

    def __call__(self, _environ: object, *words: str, timeout: int = 10) -> Event:
        self.calls.append(" ".join(words))
        return self.replies.pop(0)


def letters(*ids: str) -> Event:
    return {"messages": [{"id": one} for one in ids]}


def test_a_letter_wakes_claude_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with io.FileIO(tmp_path / "stamp", "w+") as stamp:
        start = Script(monkeypatch, letters("A"), letters("A"))
        assert wake.waited({}, stamp, 1, fresh=True) == wake.CUE
        assert start.calls == ["read", "read --wait --timeout 120"]
        # The Stop after the cue waits past A, which the cue named, and wakes for B alone.
        stop = Script(monkeypatch, letters("A"), letters("A", "B"))
        assert wake.waited({}, stamp, 1, fresh=False) == wake.CUE
        assert stop.calls == ["read", "read --wait --timeout 120 --skip-id A"]
        # A is acknowledged; B still waits and was named, so the next Stop skips B alone.
        later = Script(monkeypatch, letters("B"), letters("C"))
        assert wake.waited({}, stamp, 1, fresh=False) == wake.CUE
        assert later.calls == ["read", "read --wait --timeout 120 --skip-id B"]
        stamp.seek(0)
        assert stamp.readall().decode().splitlines() == ["B", "C"]


def test_a_newer_session_keeps_the_mailbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    environ = {
        "HERDR_LETTERS_HOME": str(tmp_path),
        "HC_TERMINAL_ID": "t7",
        "HC_TERMINAL_SOCKET": "/core",
    }
    parent = os.getppid()
    binds: list[str] = []

    def bind(env: dict[str, str], _agent: str) -> bool:
        binds.append(env[NATIVE])
        return True

    monkeypatch.setattr(command, "bind", bind)
    script = Script(monkeypatch, letters("A"))
    wake.record({**environ, NATIVE: "newer"}, parent)
    assert not wake.bound({**environ, NATIVE: "older"}, parent)
    assert binds == []
    # A second waiter on the same session neither waits nor wakes while the first holds it.
    event: Event = {}
    monkeypatch.setattr(raw, "event", lambda: event)
    with wake.open_stamp({**environ, NATIVE: "newer"}) as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        event = {"session_id": "newer", "hook_event_name": "Stop"}
        assert wake.answer(environ) == ""
        event = {"session_id": "newer", "hook_event_name": "SessionStart", "source": "clear"}
        assert wake.answer(environ) == wake.CUE
    assert binds == ["newer"]
    assert script.calls == ["read"]
