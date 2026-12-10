"""A hook's call of the command line: which answers end a waiter, and one parse of its read."""

import subprocess
from types import SimpleNamespace

import pytest

from herdr_letters import cli, mailbox
from herdr_letters.hook import command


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
    calls: list[tuple[float, tuple[str, ...], str]] = []

    class Mailbox:
        service = SimpleNamespace(core="c")

        def __init__(self, _environ: object) -> None:
            pass

        def read(self, seconds: float, skip: tuple[str, ...], *, lane: str) -> tuple[()]:
            calls.append((seconds, skip, lane))
            return ()

    monkeypatch.setattr(mailbox, "Mailbox", Mailbox)
    assert cli.run(["read", "--wait", "--timeout", "5", "--skip-id", "X"]) == 0
    assert calls == [(5.0, ("X",), "agent")]
