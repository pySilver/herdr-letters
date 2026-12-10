"""A hook's call of the command line: which answers end a waiter, and one parse of its read."""

import json
import subprocess
from unittest.mock import Mock

import pytest

from herdr_letters import cli, mailbox
from herdr_letters import seat as seats
from herdr_letters.hook import codex, command, raw
from test_seat import Proc


def refusal(code: str) -> str:
    return f'{{"ok":false,"refusal":{{"code":"{code}","why":"w","fix":"f"}}}}'


@pytest.mark.parametrize(
    ("printed", "status", "outcome"),
    [
        (refusal("letters-moved"), 1, None),
        (refusal("letters-unbound"), 1, None),
        (refusal("letters"), 1, {}),
        ('{"ok":false,"fault":{"line":"Core restarted","log":""}}', 3, {}),
        ("Traceback (most recent call last):", 1, {}),
        ('{"ok":true,"result":{"messages":[]}}', 0, {"messages": []}),
    ],
)
def test_a_hook_stops_on_a_final_refusal_and_tries_again_on_the_others(
    monkeypatch: pytest.MonkeyPatch, printed: str, status: int, outcome: dict | None
) -> None:
    def ran(argv: tuple[str, ...], **_: object) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(argv, status, printed.encode(), b"")

    monkeypatch.setattr(command.subprocess, "run", ran)
    if outcome is None:
        with pytest.raises(command.Ended):
            command.response({}, "read")
    else:
        assert command.response({}, "read") == outcome


def test_the_waiters_read_reaches_the_mailbox_whole(monkeypatch: pytest.MonkeyPatch) -> None:
    box = Mock(**{"read.return_value": (), "service.core": "c"})
    monkeypatch.setattr(mailbox, "Mailbox", lambda _environ: box)
    assert cli.run(["read", "--wait", "--timeout", "5", "--skip-id", "X"]) == 0
    box.read.assert_called_once_with(5.0, ("X",), lane="agent")


def test_a_codex_thread_in_the_shared_daemon_does_not_bind_and_says_why(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = {"session_id": "s", "hook_event_name": "SessionStart"}
    monkeypatch.setattr(raw, "event", lambda: started)
    shared = Proc(10, "/opt/bin/codex", "app-server", "--managed-daemon")
    monkeypatch.setattr(seats.psutil, "Process", lambda: Proc(12, "/bin/sh", parent=shared))
    bind = Mock()
    monkeypatch.setattr(command, "bind", bind)
    said = json.loads(codex.answer({"HC_TERMINAL_ID": "t1", "HC_TERMINAL_SOCKET": "/core"}))
    assert "codex --no-daemon" in said["hookSpecificOutput"]["additionalContext"]
    bind.assert_not_called()
