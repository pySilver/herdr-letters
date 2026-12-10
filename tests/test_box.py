"""The mailbox on a fake Core: the delivery key, the compare-and-set, and who keeps unread mail."""

from uuid import uuid4

import pytest

from conftest import LOCAL, Clock, Cores, agent, registered
from herdr_letters import box as state
from herdr_letters.errors import Unanswered


def test_a_resend_with_a_delivery_key_gives_the_same_letter(
    cores: Cores, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock(monkeypatch)
    lead = registered(LOCAL, "t1")
    review = registered(LOCAL, "t2")
    first = lead.send("t2", "question", "key")
    assert lead.send("t2", "question", "key") == first
    with pytest.raises(Unanswered, match="different words"):
        lead.send("t2", "other words", "key")
    review.ack((first.id,))
    clock.at += state.RETAIN - 3600
    again = lead.send("t2", "question", "key")
    assert (again.id, again.pending) == (first.id, False)
    assert review.read(0) == ()
    # The receipt is gone after RETAIN: the first resend delivers the letter again.
    clock.at += 7200
    late = lead.send("t2", "question", "key")
    assert (late.id, late.pending) == (first.id, True)
    assert [note.body for note in review.read(0)] == ["question"]


def test_two_senders_at_once_lose_no_letter_and_a_lost_reply_writes_once(cores: Cores) -> None:
    lead = registered(LOCAL, "t1")
    other = registered(LOCAL, "t3")
    review = registered(LOCAL, "t2")
    cores.writer = lambda: other.send("t2", "from t3", None)
    lead.send("t2", "from t1", None)
    assert [note.body for note in review.read(0)] == ["from t3", "from t1"]
    cores.lost = True
    writes = cores.writes
    sent = lead.send("t2", "its reply was lost", None)
    assert cores.writes == writes + 1
    assert [note.id for note in review.read(0)][-1:] == [sent.id]
    assert len(review.read(0)) == 3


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
