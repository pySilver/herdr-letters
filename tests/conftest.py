"""A Herdr Core in memory, the mailbox tests' one double: no test reaches a real Core."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest

from herdr_letters import box as state
from herdr_letters import mailbox as mail
from herdr_letters import seat as seats
from herdr_letters import service, wire
from herdr_letters.core import Identity, Machine, Machines, Status
from herdr_letters.errors import Unanswered

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

LOCAL = "a" * 32
REMOTE = "b" * 32


@dataclass
class Cores:
    records: dict[tuple[str, str], state.Document] = field(default_factory=dict)
    # The next doc.set commits, and its reply is lost.
    lost: bool = False
    # Another writer that runs once, just before the next doc.set.
    writer: Callable[[], object] | None = None
    writes: int = 0
    # The agent process of each native session; a test gives two sessions one pid for /clear.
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
        if method == "doc.set" and self.cores.writer is not None:
            writer, self.cores.writer = self.cores.writer, None
            writer()
        before = self.cores.records.get(key, state.Document(0, None))
        if method == "doc.get":
            return before
        if params["version"] != before.version:
            raise wire.Conflict
        self.cores.records[key] = state.Document(before.version + 1, params["value"])
        self.cores.writes += 1
        if self.cores.lost:
            self.cores.lost = False
            raise Unanswered("fixture", "lost reply after commit")
        return state.Revision(before.version + 1)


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


class Clock:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.at = 1_000_000.0
        monkeypatch.setattr(state, "now", lambda: self.at)


def agent(here: str, terminal: str, native: str | None = None) -> mail.Mailbox:
    environ = {"machine": here, "HC_TERMINAL_ID": terminal, "HC_TERMINAL_SOCKET": "/core"}
    if native is not None:
        environ[seats.NATIVE] = native
    return mail.Mailbox(environ)


def registered(here: str, terminal: str, harness: seats.Harness = "claude") -> mail.Mailbox:
    native = str(uuid4())
    bound = agent(here, terminal, native)
    bound.service.bind(harness, native)
    return bound


def board(here: str) -> mail.Mailbox:
    """A program outside the terminals, such as Lem's board server."""
    return mail.Mailbox({"machine": here})
