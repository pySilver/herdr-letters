"""Codex wakes through its own queue, one call for each letter, with `codex queue` faked."""

import subprocess
from unittest.mock import Mock

import pytest

from conftest import LOCAL, Cores, board, registered
from herdr_letters import codex_cue
from herdr_letters.errors import Unanswered


@pytest.mark.parametrize(
    ("failure", "said", "retried"),
    [
        (OSError("no codex"), "could not start", True),
        # An error exit queued nothing: a repeated wake costs less than a lost one.
        (subprocess.CalledProcessError(1, "codex"), "refused the queue", True),
        (subprocess.TimeoutExpired("codex", 30), "unconfirmed.*/new", False),
    ],
)
def test_codex_gets_one_queue_call_for_each_letter(
    cores: Cores,
    monkeypatch: pytest.MonkeyPatch,
    failure: Exception,
    said: str,
    retried: bool,
) -> None:
    lead = board(LOCAL)
    review = registered(LOCAL, "t2", "codex")
    queue = Mock(side_effect=[failure, None])
    monkeypatch.setattr(codex_cue, "queue", queue)
    with pytest.raises(Unanswered, match=said):
        lead.tell("t2", "first", "key")
    if retried:
        # The next cue queues; the one after it finds the letter queued.
        for _ in range(2):
            assert lead.send("t2", "first", "key", system=True).wake == codex_cue.QUEUED
    else:
        with pytest.raises(Unanswered, match="unconfirmed"):
            lead.tell("t2", "first", "key")
    [note] = review.read(0)
    review.ack((note.id,))
    assert lead.send("t2", "first", "key", system=True).wake == "acknowledged"
    assert queue.call_count == (2 if retried else 1)
