"""One letter call can carry text or an existing file, and every call prints one envelope."""

import json
from typing import TYPE_CHECKING

import pytest

from herdr_letters import cli, mailbox
from herdr_letters.errors import Moved, Unanswered, Unbound

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(("operation", "address"), [("send", "t2"), ("reply", "mail-id")])
@pytest.mark.parametrize("form", ["text", "file", "both", "missing"])
def test_the_command_takes_one_body_and_preserves_its_words(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    operation: str,
    address: str,
    form: str,
) -> None:
    body = "first line\nsecond line"
    path = tmp_path / "message.md"
    path.write_text(body)
    calls: list[tuple[str, str, str | None]] = []

    def recorded(target: str, message: str, key: str | None, **_: object) -> object:
        calls.append((target, message, key))
        return mailbox.Receipt("id", "t1", target, "id", pending=True, wake="pending")

    class Mailbox:
        def __init__(self, _environment: object) -> None:
            self.send = self.reply = recorded

    monkeypatch.setattr(mailbox, "Mailbox", Mailbox)
    argv = [operation, address, "--delivery", "again"]
    if form in {"text", "both"}:
        argv.extend(("--text", body))
    if form in {"file", "both"}:
        argv.extend(("--file", str(path)))
    if form in {"text", "file"}:
        assert cli.run(argv) == 0
        assert calls == [(address, body, "again")]
        printed = json.loads(capsys.readouterr().out)
        assert printed["ok"] is True
        assert printed["result"]["recipient"] == address
    else:
        assert cli.run(argv) == 2
        assert "either --text or --file" in capsys.readouterr().err
        assert not calls


@pytest.mark.parametrize(
    ("error", "code", "status"),
    [
        (Unanswered("hc", "Core restarted"), "letters", 1),
        (Moved("herdr-letters", "stale"), "letters-moved", 1),
        (Unbound("herdr-letters", "no binding"), "letters-unbound", 1),
        (RuntimeError("a defect"), None, 3),
    ],
)
def test_a_refusal_names_its_code_and_a_fault_its_log(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    error: Exception,
    code: str | None,
    status: int,
) -> None:
    def failing(_environment: object) -> object:
        raise error

    monkeypatch.setattr(mailbox, "Mailbox", failing)
    monkeypatch.setenv("HERDR_LETTERS_HOME", str(tmp_path / "home"))
    assert cli.run(["read"]) == status
    printed = json.loads(capsys.readouterr().out)
    assert printed["ok"] is False
    if code is None:
        assert "a defect" in printed["fault"]["line"]
        assert "RuntimeError" in (tmp_path / "home" / cli.LOG).read_text()
    else:
        assert printed["refusal"]["code"] == code
        assert set(printed["refusal"]) == {"code", "why", "fix"}
