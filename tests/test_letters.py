"""One Core document per addressed agent. Every hook and process uses a private test double."""

import io
import json
import subprocess
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from unittest.mock import Mock
from uuid import uuid4

import pytest
from msgspec.structs import replace

from herdr_letters import box as state
from herdr_letters import channels, cli, service, wire
from herdr_letters import codex_cue as wakes
from herdr_letters import mailbox as mail
from herdr_letters import seat as seats
from herdr_letters.core import Identity, Machine, Machines, Status
from herdr_letters.errors import Unanswered

if TYPE_CHECKING:
    from collections.abc import Mapping

LOCAL = "a" * 32
REMOTE = "b" * 32


@dataclass
class Cores:
    records: dict[tuple[str, str], state.Document] = field(default_factory=dict)
    lost: bool = False
    raced: bool = False
    # The agent process of each native session: a new session is a new process unless a
    # test gives it the pid of another (a /clear in the same process).
    pids: dict[str, int] = field(default_factory=dict)

    def pid(self, native: str) -> int:
        return self.pids.setdefault(native, 100 + len(self.pids))

    def wire(self, environ: Mapping[str, str]) -> FakeWire:
        return FakeWire(self, dict(environ))


@dataclass
class FakeWire:
    cores: Cores
    environ: dict[str, str]

    def call(self, method: str, params: dict[str, Any], shape: type[Any]) -> object:
        here = self.environ["machine"]
        other = REMOTE if here == LOCAL else LOCAL
        if method == "server.status":
            return Status(Identity(here))
        if method == "machine.list":
            return Machines((Machine(other, "peer", False),))
        if method == "terminal.get":
            return seats.Terminal(params["terminal"], "live", 12, seats.Foreground(12))
        key = (other if params.get("on") else here, params["name"])
        before = self.cores.records.get(key, state.Document(0, None))
        if method == "doc.get":
            return before
        assert method == "doc.set"
        if self.cores.raced:
            self.cores.raced = False
            raise wire.Conflict
        assert params["version"] == before.version
        self.cores.records[key] = state.Document(before.version + 1, params["value"])
        if self.cores.lost:
            self.cores.lost = False
            raise Unanswered("fixture", "lost reply after commit")
        return state.Revision(before.version + 1)


def box(here: str, agent: str, native: str | None = None) -> mail.Mailbox:
    environ = {
        "machine": here,
        "HC_TERMINAL_ID": agent,
        "HC_TERMINAL_SOCKET": "/fixture/core",
    }
    if native is not None:
        environ[seats.NATIVE] = native
    return mail.Mailbox(environ)


@pytest.fixture
def cores(monkeypatch: pytest.MonkeyPatch) -> Cores:
    cores = Cores()
    monkeypatch.setattr(service, "Wire", cores.wire)
    monkeypatch.setattr(
        seats,
        "caller",
        lambda term, harness, native: seats.Binding(harness, native, cores.pid(native), 1),
    )
    return cores


def board(here: str) -> mail.Mailbox:
    """A program outside the terminals, such as Lem's board server."""
    return mail.Mailbox({"machine": here})


def registered(here: str, pane: str, harness: seats.Harness = "claude") -> mail.Mailbox:
    agent = box(here, pane)
    agent.service.bind(harness, str(uuid4()))
    return agent


def test_a_reply_after_ack_uses_the_original_sender_even_across_core_aliases(
    cores: Cores,
) -> None:
    lead = registered(LOCAL, "t1")
    review = registered(REMOTE, "t1")
    separate = registered(LOCAL, "t2")
    first = lead.send("peer/t1", "review this", "first")
    other = separate.send("peer/t1", "another review", "first")
    assert [note.id for note in review.read(0)] == [first.id, other.id]
    review.ack((first.id,))
    review.ack((first.id,))
    reply = review.reply(first.id, "reviewed", "answer")
    assert reply.conversation == first.conversation != other.conversation
    assert lead.read(0)[0].body == "reviewed"
    assert separate.read(0) == ()
    assert [note.id for note in review.read(0)] == [other.id]
    board = mail.Mailbox({"machine": LOCAL})
    board.tell("peer/t1", "board request", "notice")
    [notice] = [note for note in review.read(0) if note.body == "board request"]
    assert board.waiting("peer/t1", "board request")
    assert notice.sender == state.Address(LOCAL, state.SYSTEM, "system")
    review.ack((notice.id,))
    assert not board.waiting("peer/t1", "board request")
    detached = mail.Mailbox({"machine": LOCAL, "HC_SOCKET": "/fixture/core"})
    detached.tell("peer/t1", "detached request", "detached-notice")
    assert board.waiting("peer/t1", "detached request")


def test_two_writers_and_a_lost_receipt_retry_the_same_message(cores: Cores) -> None:
    lead = registered(LOCAL, "t1")
    reviewer = registered(LOCAL, "t2")
    cores.raced = cores.lost = True
    receipt = lead.send("t2", "task", "first")
    assert lead.send("t2", "task", "first").id == receipt.id
    assert lead.send("t2", "task", "new").id != receipt.id
    with pytest.raises(Unanswered, match="different words"):
        lead.send("t2", "different", "first")
    assert len(reviewer.read(0)) == 2


def test_a_new_native_session_cannot_read_reply_or_confirm_old_mail(
    cores: Cores,
) -> None:
    lead = registered(LOCAL, "t1")
    previous = registered(LOCAL, "t2")
    addr = previous.service.reader()[1].owner
    first = lead.send(addr, "first", "delivery")
    current = registered(LOCAL, "t2")
    assert current.read(0) == ()
    with pytest.raises(Unanswered, match="another native"):
        current.ack((first.id,))
    with pytest.raises(Unanswered, match="previous native session"):
        current.reply(first.id, "answer", "key")
    with pytest.raises(Unanswered, match="changed native"):
        lead.send(addr, "first", "delivery")
    with pytest.raises(Unanswered, match="previous native recipient"):
        lead.send("t2", "first", "delivery")


def test_a_cleared_session_keeps_its_unread_letters(cores: Cores) -> None:
    """/clear starts a new native session in the same process. Its unread letters follow."""
    lead = registered(LOCAL, "t1")
    agent = registered(LOCAL, "t2")
    before = agent.service.reader()[1].owner.native
    unread = lead.send("t2", "before the clear", "unread")
    done = lead.send("t2", "already read", "done")
    agent.ack((done.id,))
    after = str(uuid4())
    cores.pids[after] = cores.pids[before]
    cleared = box(LOCAL, "t2", after)
    cleared.service.bind("claude", after)
    assert [note.id for note in cleared.read(0)] == [unread.id]
    assert lead.send("t2", "before the clear", "unread").id == unread.id
    answer = cleared.reply(unread.id, "answer", "answer")
    assert [note.id for note in lead.read(0)] == [answer.id]
    with pytest.raises(Unanswered, match="stale mailbox"):
        box(LOCAL, "t2", before).read(0)
    lead.send("t2", "for the cleared session", "later")
    assert registered(LOCAL, "t2").read(0) == ()
    with pytest.raises(Unanswered, match="stale mailbox"):
        cleared.read(0)


@pytest.mark.parametrize("variable", ["HC_TERMINAL_ID", "HC_TERMINAL_SOCKET"])
def test_an_agent_in_a_terminal_cannot_send_as_the_system(
    cores: Cores,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    variable: str,
) -> None:
    registered(LOCAL, "t2")
    value = "t1" if variable == "HC_TERMINAL_ID" else "/fixture/core"
    inside = mail.Mailbox({"machine": LOCAL, variable: value})
    with pytest.raises(Unanswered, match="outside the Herdr terminals"):
        inside.send("t2", "forged notice", "forged", system=True)
    for name in ("HC_TERMINAL_ID", "HC_TERMINAL_SOCKET", "HC_SOCKET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("machine", LOCAL)
    monkeypatch.setenv(variable, value)
    assert cli.run(["send", "t2", "--system", "--text", "forged notice"]) == 1
    refusal = json.loads(capsys.readouterr().out)["refusal"]
    assert refusal["code"] == "letters-system"
    assert "board" in refusal["fix"]
    assert registered(LOCAL, "t2").read(0) == ()


class Clock:
    def __init__(self) -> None:
        self.at = 1_000_000.0

    def __call__(self) -> float:
        return self.at


def test_an_acknowledged_receipt_keeps_its_dedupe_for_a_day_then_leaves(
    cores: Cores, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock()
    monkeypatch.setattr(state, "now", clock, raising=False)
    lead = registered(LOCAL, "t1")
    reviewer = registered(LOCAL, "t2")
    first = lead.send("t2", "question", "first")
    reviewer.ack((first.id,))
    clock.at += 23 * 3600
    again = lead.send("t2", "question", "first")
    assert again.id == first.id
    assert not again.pending
    assert reviewer.read(0) == ()
    clock.at += 2 * 3600
    lead.send("t2", "a later letter", "later")
    stored = cores.records[(LOCAL, state.document("t2"))].stored
    assert stored is not None
    assert first.id not in {note.id for note in stored.letters}


def test_acknowledged_receipts_do_not_fill_the_mailbox(
    cores: Cores, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock()
    monkeypatch.setattr(state, "now", clock, raising=False)
    monkeypatch.setattr(state, "DOCUMENT_LIMIT", 3000)
    lead = registered(LOCAL, "t1")
    reviewer = registered(LOCAL, "t2")
    for number in range(20):
        sent = lead.send("t2", f"letter {number}", str(number))
        reviewer.ack((sent.id,))
        clock.at += 25 * 3600
    assert reviewer.read(0) == ()


def test_a_full_core_document_keeps_the_mail_already_there(
    cores: Cores, monkeypatch: pytest.MonkeyPatch
) -> None:
    lead = registered(LOCAL, "t1")
    reviewer = registered(LOCAL, "t2")
    initial = lead.send("t2", "first", "key")
    saved = cores.records.copy()
    monkeypatch.setattr(state, "DOCUMENT_LIMIT", 1500)
    with pytest.raises(Unanswered, match="1 MiB"):
        lead.send("t2", "x" * 1800, "another")
    assert cores.records == saved
    assert reviewer.read(0)[0].id == initial.id


def test_a_failed_codex_wake_retries_the_committed_delivery(
    cores: Cores, monkeypatch: pytest.MonkeyPatch
) -> None:
    lead = board(LOCAL)
    reviewer = registered(LOCAL, "t2", "codex")
    cue = Mock(side_effect=[FileNotFoundError("codex"), None])
    monkeypatch.setattr(wakes, "queue", cue)
    with pytest.raises(Unanswered, match="could not start"):
        lead.tell("t2", "first", "key")
    [note] = reviewer.read(0)
    accepted = lead.send("t2", "first", "key", system=True)
    again = lead.send("t2", "first", "key", system=True)
    assert accepted == again
    assert accepted.pending
    assert accepted.wake == wakes.QUEUED
    assert lead.waiting("t2", "first")
    assert reviewer.read(0) == (replace(note, cue=wakes.QUEUED),)
    reviewer.ack((note.id,))
    assert reviewer.read(0) == ()
    acknowledged = lead.send("t2", "first", "key", system=True)
    assert not acknowledged.pending
    assert acknowledged.wake == "acknowledged"
    assert not lead.waiting("t2", "first")
    assert [one.args[-1].id for one in cue.call_args_list] == [note.id, note.id]


def test_an_ack_during_native_queue_acceptance_is_final(
    cores: Cores, monkeypatch: pytest.MonkeyPatch
) -> None:
    lead = registered(LOCAL, "t1")
    review = registered(LOCAL, "t2", "codex")
    monkeypatch.setattr(wakes, "queue", lambda *args: review.ack((args[-1].id,)))
    receipt = lead.send("t2", "accepted", "key")
    assert receipt.wake == "acknowledged"
    assert not receipt.pending
    assert review.read(0) == ()


def test_an_interrupted_queue_is_never_replayed_without_a_native_receipt(
    cores: Cores, monkeypatch: pytest.MonkeyPatch
) -> None:
    lead = board(LOCAL)
    reviewer = registered(LOCAL, "t2", "codex")
    knock = Mock(side_effect=subprocess.TimeoutExpired("codex", 30))
    monkeypatch.setattr(wakes, "queue", knock)
    with pytest.raises(Unanswered, match="unconfirmed"):
        lead.tell("t2", "first", "key")
    [original] = reviewer.read(0)
    with pytest.raises(Unanswered, match="unconfirmed"):
        lead.tell("t2", "first", "key")
    assert reviewer.read(0) == (original,)
    reviewer.ack((original.id,))
    lead.tell("t2", "first", "key")
    assert not lead.waiting("t2", "first")
    assert knock.call_count == 1


def test_pair_mail_and_skipped_ids_leave_the_ordinary_hook_quiet(cores: Cores) -> None:
    lead = registered(LOCAL, "t1")
    reviewer = registered(LOCAL, "t2", "codex")
    sent = lead.send("t2", "pair", "key", lane="plan-pair")
    assert reviewer.read(0) == ()
    assert reviewer.read(0, lane="plan-pair")[0].id == sent.id
    assert reviewer.read(0, (sent.id,), lane="plan-pair") == ()
    reply = reviewer.reply(sent.id, "answer", "answer")
    assert lead.read(0, lane="plan-pair")[0].id == reply.id


def test_native_queue_selects_only_the_receivers_profile() -> None:
    sender = {
        "HOME": "/board",
        "CODEX_HOME": "/board/codex",
        "XDG_DATA_HOME": "/board/data",
        "PATH": "/bin",
    }
    receiver = {"HOME": "/seat", "CODEX_HOME": "/private/seat", "API_KEY": "fixture"}
    assert wakes.profile(sender, receiver) == {
        "HOME": "/seat",
        "CODEX_HOME": "/private/seat",
        "PATH": "/bin",
    }
    assert wakes.profile(sender, {"HOME": "/seat"}) == {"HOME": "/seat", "PATH": "/bin"}


def test_the_core_rpc_reads_object_results_and_conflict_envelopes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = wire.Wire({})
    run = Mock(
        side_effect=[
            b'{"result":{"version":8}}',
            b'{"error":{"message":"changed","data":{"kind":"conflict"}}}',
        ]
    )
    monkeypatch.setattr(wire, "output", run)
    assert conn.call("doc.set", {}, state.Revision).version == 8
    with pytest.raises(wire.Conflict):
        conn.call("doc.set", {}, state.Revision)
    assert json.loads(run.call_args.kwargs["payload"])["method"] == "doc.set"


def test_the_top_level_program_binds_before_core_has_a_foreground_report() -> None:
    proc = Mock(pid=13)
    proc.cmdline.return_value = ["/opt/bin/claude"]
    term = seats.Terminal("t1", "live", 13)
    assert seats.top_level(proc, term)
    proc.cmdline.return_value = ["/opt/bin/claude", "-p"]
    assert not seats.top_level(proc, term)
    proc.cmdline.return_value = ["/opt/bin/codex", "app-server"]
    assert not seats.top_level(proc, term)
    child = Mock(pid=14)
    child.cmdline.return_value = ["/opt/bin/claude"]
    assert not seats.top_level(child, term)


def test_mail_arriving_before_the_subscription_receipt_is_visible(
    cores: Cores, monkeypatch: pytest.MonkeyPatch
) -> None:
    lead = registered(LOCAL, "t1")
    review = registered(LOCAL, "t2")
    first = lead.send("t2", "early", "key")
    packet = Mock(return_value=b'{"result":{"subscribed":true}}')
    monkeypatch.setattr(channels, "next_line", packet)
    note = channels.subscribed(io.BytesIO(), lambda: review.read(0), float("inf"))
    assert [item.id for item in note] == [first.id]
    assert packet.call_count == 1
    packet.return_value = None
    assert channels.subscribed(io.BytesIO(), lambda: review.read(0, (first.id,)), 0) == ()


def test_an_old_process_or_thread_cannot_take_a_successors_mail(
    cores: Cores, monkeypatch: pytest.MonkeyPatch
) -> None:
    review = registered(LOCAL, "t1", "codex")
    _slot, box = review.service.reader()
    current = replace(box.binding, pid=box.binding.pid + 1)
    monkeypatch.setattr(seats, "caller", lambda *_args: current)
    with pytest.raises(Unanswered, match="another harness process"):
        review.ack(())
    with pytest.raises(Unanswered, match="stale mailbox"):
        seats.verify(seats.Terminal("t1", "live"), box.binding, {"CODEX_THREAD_ID": str(uuid4())})


def test_a_lost_queue_commit_reply_cannot_repeat_the_native_handover(
    cores: Cores, monkeypatch: pytest.MonkeyPatch
) -> None:
    lead = registered(LOCAL, "t1")
    review = registered(LOCAL, "t2", "codex")
    queue = Mock(side_effect=lambda *_args: setattr(cores, "lost", True))
    monkeypatch.setattr(wakes, "queue", queue)
    first = lead.send("t2", "keep this", "delivery")
    assert first.pending
    assert first.wake == "queued"
    assert lead.send("t2", "keep this", "delivery") == first
    [note] = review.read(0)
    assert note.id == first.id
    assert note.body == "keep this"
    assert queue.call_count == 1


def test_a_replacement_process_at_the_same_pid_cannot_take_a_native_cue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proc = Mock(pid=13)
    proc.create_time.return_value = 22.0
    monkeypatch.setattr(wakes.psutil, "Process", lambda _pid: proc)
    with pytest.raises(Unanswered, match="no longer live"):
        wakes.process(
            seats.Terminal("t1", "live", 13),
            seats.Binding("codex", str(uuid4()), 13, 11.0),
        )
    proc.cmdline.assert_not_called()
