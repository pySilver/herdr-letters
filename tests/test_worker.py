"""Only the foreground worker host that ran this command can read mail in its name."""

import sys
from unittest.mock import Mock
from uuid import UUID

import pytest

from herdr_letters import worker
from herdr_letters.errors import Unanswered
from herdr_letters.seat import Binding, Foreground, Terminal

REVIEW = UUID("a642d75a-d043-4e8d-a448-17eabf613e0a")
TERM = Terminal("t7", "live", 51, Foreground(51))
MODULE = "lem.app.sessions.herdr_pair_worker"
ARGS = [sys.executable, "-I", "-m", MODULE, "gift-note", REVIEW.hex]


def host(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """The process that ran `herdr-letters`: the parent of this one."""
    proc = Mock(pid=51)
    proc.cmdline.return_value = ARGS
    proc.exe.return_value = sys.executable
    proc.create_time.return_value = 31.0
    this = Mock(pid=77)
    this.parent.return_value = proc
    monkeypatch.setattr(worker.psutil, "Process", lambda: this)
    return proc


def test_the_exact_worker_can_resume_its_binding_and_a_reused_pid_cannot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proc = host(monkeypatch)
    bound = worker.binding(TERM, str(REVIEW))
    assert bound == Binding("worker", str(REVIEW), 51, 31.0)
    worker.verify(TERM, bound)
    proc.create_time.return_value = 61.0
    with pytest.raises(Unanswered, match="changed"):
        worker.verify(TERM, bound)


@pytest.mark.parametrize(
    "args",
    [
        [sys.executable, "-I", "-m", "not a module", "gift-note", REVIEW.hex],
        [sys.executable, "-I", "-m", MODULE, "gift-note", "0" * 32],
        [sys.executable, "-m", MODULE, "gift-note", REVIEW.hex],
        [sys.executable, "-I", "-m", MODULE, "", REVIEW.hex],
        ["codex", "exec", "--sandbox", "read-only"],
    ],
)
def test_a_nested_agent_or_a_different_invocation_cannot_bind_the_host(
    args: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    proc = host(monkeypatch)
    proc.cmdline.return_value = args
    with pytest.raises(Unanswered, match="worker host"):
        worker.binding(TERM, str(REVIEW))


def test_a_worker_in_another_term_or_below_the_headless_reviewer_cannot_bind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proc = host(monkeypatch)
    proc.pid = 93
    proc.parent.return_value.pid = 72
    with pytest.raises(Unanswered, match="worker host"):
        worker.binding(TERM, str(REVIEW))


def test_core_can_bind_its_own_worker_before_the_first_foreground_sample(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proc = host(monkeypatch)
    early = Terminal("t7", "live", proc.pid, None)
    assert worker.binding(early, str(REVIEW)).pid == proc.pid
    proc.pid = 93
    with pytest.raises(Unanswered, match="worker host"):
        worker.binding(early, str(REVIEW))
