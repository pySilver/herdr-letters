"""The mailbox on a fake Core: the delivery key, the compare-and-set, and who keeps unread mail."""

import json
from uuid import uuid4

import pytest

from conftest import LOCAL, REMOTE, Clock, Cores, agent, board, registered
from herdr_letters import box as state
from herdr_letters import cli
from herdr_letters import mailbox as mail
from herdr_letters.errors import Unanswered


def test_a_resend_with_a_delivery_key_gives_the_same_letter(
    cores: Cores, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock(monkeypatch)
    lead = registered(LOCAL, "t1")
    review = registered(LOCAL, "t2")
    notices = board(LOCAL)
    first = lead.send("t2", "question", "key")
    assert lead.send("t2", "question", "key") == first
    notices.tell("t2", "a notice")
    assert notices.waiting("t2", "a notice")
    with pytest.raises(Unanswered, match="different words"):
        lead.send("t2", "other words", "key")
    review.ack(tuple(note.id for note in review.read(0)))
    assert not notices.waiting("t2", "a notice")
    clock.at += state.RETAIN - 3600
    again = lead.send("t2", "question", "key")
    assert (again.id, again.pending) == (first.id, False)
    assert review.read(0) == ()
    # The receipt is gone after RETAIN: the first resend delivers the letter again.
    clock.at += 7200
    late = lead.send("t2", "question", "key")
    assert (late.id, late.pending) == (first.id, True)
    assert [note.body for note in review.read(0)] == ["question"]
    # A notice whose receipt left the mailbox does not wait: a no, not a refusal.
    assert not notices.waiting("t2", "a notice")


def test_two_senders_at_once_lose_no_letter_and_a_lost_reply_writes_once(cores: Cores) -> None:
    lead = registered(LOCAL, "t1")
    other = registered(LOCAL, "t3")
    review = registered(LOCAL, "t2")
    cores.writer = lambda: other.send("t2", "from t3", None)
    lead.send("t2", "from t1", None)
    assert [note.body for note in review.read(0)] == ["from t3", "from t1"]
    cores.lost = True
    document = (LOCAL, state.document("t2"))
    version = cores.records[document].version
    lead.send("t2", "its reply was lost", None)
    assert cores.records[document].version == version + 1
    assert [note.body for note in review.read(0)] == ["from t3", "from t1", "its reply was lost"]


def test_a_remote_wake_that_does_not_read_names_the_stored_letter(
    cores: Cores, monkeypatch: pytest.MonkeyPatch
) -> None:
    lead = registered(LOCAL, "t1")
    review = registered(REMOTE, "t2", "codex")
    monkeypatch.setattr(mail, "output", lambda *_args: b"a warning\n{}")
    with pytest.raises(Unanswered, match="stored") as refused:
        lead.send("peer/t2", "question", None)
    [note] = review.read(0)
    assert note.id in str(refused.value)


def test_a_clear_keeps_the_unread_letters_and_a_new_process_does_not_take_them(
    cores: Cores, monkeypatch: pytest.MonkeyPatch
) -> None:
    lead = registered(LOCAL, "t1")
    review = registered(LOCAL, "t2")
    unread = lead.send("t2", "x" * 2000, "unread")
    before = review.service.reader()[1].owner.native
    after = str(uuid4())
    cores.pids[after] = cores.pids[before]
    cleared = agent(LOCAL, "t2", after)
    cleared.service.bind("claude", after)
    assert [note.id for note in cleared.read(0)] == [unread.id]
    # A new process neither takes the old session's unread letter nor carries its weight.
    monkeypatch.setattr(state, "DOCUMENT_LIMIT", 3000)
    newer = registered(LOCAL, "t2")
    sent = lead.send("t2", "y" * 500, "new")
    assert [note.id for note in newer.read(0)] == [sent.id]


def test_a_refusal_names_the_terminal_with_no_agent(
    cores: Cores, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    shell = agent(LOCAL, "t1")
    monkeypatch.setattr(mail, "Mailbox", lambda _environ: shell)
    refusals = []
    for _ in range(2):
        assert cli.run(["send", "t2", "--text", "question"]) == 1
        refusals.append(json.loads(capsys.readouterr().out)["refusal"])
        shell.service.bind("claude", str(uuid4()))
    # The sender's own terminal ends a waiter; the recipient's takes letters once its agent starts.
    own, recipient = refusals
    assert (own["code"], recipient["code"]) == ("letters-unbound", "letters")
    assert "this terminal (t1)" in own["why"]
    assert "terminal t2" in recipient["why"]
