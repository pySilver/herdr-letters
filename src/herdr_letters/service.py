"""Resolve a native address against Core's machine identities, and bind its local reader."""

import re
from functools import partial
from typing import TYPE_CHECKING

import msgspec

from herdr_letters import box as boxes
from herdr_letters import seat as seats
from herdr_letters.core import Machines, Status
from herdr_letters.errors import Moved, Unanswered, Unbound, Unlisted
from herdr_letters.wire import TOOL, Wire

if TYPE_CHECKING:
    from collections.abc import Mapping

PHYSICAL = re.compile(r"t[a-z0-9]+\Z")


class Target(msgspec.Struct, frozen=True):
    core: str
    terminal: str
    machine: str | None = None
    native: str | None = None

    def address(self) -> str:
        return f"{self.machine}/{self.terminal}" if self.machine else self.terminal


class Service:
    def __init__(self, environ: Mapping[str, str]) -> None:
        self.wire = Wire(environ)
        self.environ = self.wire.environ
        self.core = self.wire.call("server.status", {}, Status).core.id

    def target(self, address: str) -> Target:
        """Accept a Core-local terminal, a connected machine's alias, or its permanent id."""
        machine, slash, terminal = address.rpartition("/")
        if not PHYSICAL.fullmatch(terminal):
            raise Unanswered(TOOL, "use the Core terminal id, such as t7 or machine/t7")
        if not slash or machine == self.core:
            return Target(self.core, terminal)
        machines = self.wire.call("machine.list", {}, Machines)
        for one in machines.machines:
            if one.id and machine in {one.name, one.id}:
                return Target(one.id, terminal, one.name)
        raise Unlisted(TOOL, f"no Core in this Core's machine list matches {machine}")

    def own(self) -> Target:
        name = self.environ.get("HC_TERMINAL_ID", "")
        if not PHYSICAL.fullmatch(name) or not self.environ.get("HC_TERMINAL_SOCKET"):
            raise Unbound(TOOL, "this command runs outside a Herdr terminal, so it has no mailbox")
        return Target(self.core, name)

    def slot(self, target: Target, *, own: bool = False) -> boxes.Slot:
        return boxes.Slot(self.wire, target.terminal, target.machine, own=own)

    def live(self, target: Target) -> seats.Terminal:
        node = self.wire.call("terminal.get", {"terminal": target.address()}, seats.Terminal)
        if node.state != "live" or node.address not in {
            target.terminal,
            target.address(),
        }:
            raise Unanswered(TOOL, f"terminal {target.address()} is no longer live")
        return node

    def reader(self) -> tuple[boxes.Slot, boxes.Box]:
        target = self.own()
        slot = self.slot(target, own=True)
        box = slot.box()
        if (box.owner.core, box.owner.terminal) != (target.core, target.terminal):
            raise Moved(TOOL, "the Core no longer owns this inbox")
        seats.verify(self.live(target), box.binding, self.environ)
        return slot, box

    def bind(self, harness: seats.Harness, native: str) -> boxes.Address:
        target = self.own()
        address = boxes.Address(self.core, target.terminal, seats.canonical(native))
        update = partial(bound, self, target, address, harness)
        return self.slot(target, own=True).settle(update).owner


def bound(
    service: Service,
    target: Target,
    address: boxes.Address,
    harness: seats.Harness,
    previous: boxes.Box | None,
) -> boxes.Box:
    binding = seats.caller(service.live(target), harness, address.native)
    if previous is None:
        return boxes.Box(address, binding)
    # The same agent process keeps its unread letters; another process does not take them.
    return boxes.rebound(previous, address, binding)
