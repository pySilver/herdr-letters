"""Send a letter to one agent on its Core and keep the receipt on that Core."""

from functools import partial
from typing import TYPE_CHECKING

import msgspec
from msgspec.structs import replace

from herdr_letters import box as state
from herdr_letters import channels as events
from herdr_letters.core import CORE, output
from herdr_letters.errors import Forbidden, Moved, Stored, Unanswered
from herdr_letters.service import Service, Target
from herdr_letters.wire import TOOL

if TYPE_CHECKING:
    from collections.abc import Mapping

# The script a remote Core runs to wake a Codex thread on its own side, as `/bin/sh -c CUE
# herdr-letters TERMINAL ID`. `hc exec` runs it with the far Core server's environment, whose
# `PATH` rarely has the app, so it searches as `hooks/run` does (keep the two in step):
# `$HERDR_LETTERS_BIN` when absolute, Homebrew on Apple silicon, then on Intel, then uv's tool
# folder. Then `PATH`. The app then finds `hc` itself (`core.searched`).
CUE = (
    'case ${HERDR_LETTERS_BIN:-} in /*) exec "$HERDR_LETTERS_BIN" cue "$@" ;; esac; '
    "for app in /opt/homebrew/bin/herdr-letters /usr/local/bin/herdr-letters "
    '"${XDG_BIN_HOME:-$HOME/.local/bin}/herdr-letters"; do '
    '[ -x "$app" ] && exec "$app" cue "$@"; done; '
    'exec herdr-letters cue "$@"'
)


class Receipt(msgspec.Struct, frozen=True):
    id: str
    sender: str
    recipient: str
    conversation: str
    pending: bool
    wake: str


class Mailbox:
    def __init__(self, environ: Mapping[str, str]) -> None:
        self.service = Service(environ)

    def send(
        self,
        name: str | state.Address,
        line: str,
        key: str | None,
        *,
        system: bool = False,
        lane: str = "agent",
    ) -> Receipt:
        draft = state.Draft(line, key, lane)
        return publish(self.service, name, sender_of(self.service, system=system), draft)

    def tell(self, session: str, line: str, delivery: str | None = None) -> None:
        self.send(session, line, delivery, system=True)

    def waiting(self, session: str, line: str) -> bool:
        """Whether an unread system notice with these words waits for `session`'s agent.

        No, too, when no receipt names the notice: never sent, or acknowledged and dropped
        after `RETAIN`."""
        sender = sender_of(self.service, system=True)
        target = self.service.target(session)
        box = self.service.slot(target).box()
        signature = state.digest(line.encode())
        for note in reversed(box.letters):
            if (
                note.sender == sender
                and note.recipient == box.owner
                and note.signature == signature
            ):
                return note.body is not None
        return False

    def read(
        self, seconds: float, skip: tuple[str, ...] = (), *, lane: str = "agent"
    ) -> tuple[state.Letter, ...]:
        slot, original = self.service.reader()
        current = partial(pending, self.service, original.owner, skip, lane)
        return events.until(self.service.environ, slot.name, current, seconds)

    def ack(self, keys: tuple[str, ...]) -> None:
        slot, box = self.service.reader()
        slot.update(partial(state.acknowledge, box.owner, keys))

    def reply(self, key: str, text: str, delivery: str | None) -> Receipt:
        _, box = self.service.reader()
        parent = state.found(box, key)
        if parent.sender.terminal == state.SYSTEM:
            raise Unanswered(TOOL, "a system notice has no agent reply address")
        draft = state.Draft(text, delivery, parent.lane, parent)
        return publish(self.service, parent.sender.shown(self.service.core), box.owner, draft)


def publish(
    service: Service,
    name: str | state.Address,
    sender: state.Address,
    draft: state.Draft,
) -> Receipt:
    target = addressed(service, name)
    service.live(target)
    box, note = posted(service.slot(target), target, sender, draft)
    try:
        wake = confirmed(wake_for(service, target, note, box))
    except Unanswered as error:
        # The letter is stored: a sender with no delivery key must not send it again.
        cause = error.said if error.tool == TOOL else str(error)
        raise Stored(
            TOOL,
            f"letter {note.id} to {target.address()} is stored, so do not send it again; "
            f"its wake failed: {cause}",
        ) from error
    return Receipt(
        note.id,
        sender.shown(service.core),
        target.address(),
        note.conversation,
        note.body is not None and wake != "acknowledged",
        wake,
    )


def confirmed(wake: str) -> str:
    if wake == "unconfirmed":
        raise Unanswered(
            TOOL, "the native handover is unconfirmed; the recipient can read and acknowledge it"
        )
    return wake


def wake_for(service: Service, target: Target, note: state.Letter, box: state.Box) -> str:
    if note.body is None:
        return "acknowledged"
    if box.binding.harness != "codex" or note.lane != "agent":
        return "pending"
    if target.machine:
        # Resolve the process on its own Core.
        args = (
            "exec",
            "--on",
            target.machine,
            "--",
            "/bin/sh",
            "-c",
            CUE,
            "herdr-letters",
            target.terminal,
            note.id,
        )
        reply = output(service.environ, CORE, *args)
        try:
            answer = msgspec.json.decode(reply, type=Cued)
        except msgspec.DecodeError as error:
            raise Unanswered(
                TOOL, f"the remote Core's answer to the Codex wake does not read: {error}"
            ) from error
        if not answer.ok:
            raise Unanswered(TOOL, "the remote Core could not wake the Codex thread")
        return answer.status
    from herdr_letters.codex_cue import cue

    return cue(service, target, note.id)


class Cued(msgspec.Struct, frozen=True):
    ok: bool
    status: str = msgspec.field(name="result", default="")


# A process inside a Herdr terminal has one of these. Lem's board server drops both when it
# detaches.
TERMINAL = ("HC_TERMINAL_ID", "HC_TERMINAL_SOCKET")


def sender_of(service: Service, *, system: bool) -> state.Address:
    """An agent sends as itself. Only a program outside the terminals sends as the system.

    This keeps the forged notice more than one flag away for an agent. It is no full guard:
    any process of the same user can also write the Core document."""
    if not system:
        return service.reader()[1].owner
    if any(service.environ.get(name) for name in TERMINAL):
        raise Forbidden(
            TOOL,
            "the system sender is for programs outside the Herdr terminals; "
            "an agent in a terminal sends as itself",
        )
    return state.Address(service.core, state.SYSTEM, "system")


def pending(
    service: Service, owner: state.Address, skip: tuple[str, ...], lane: str
) -> tuple[state.Letter, ...]:
    _, box = service.reader()
    if box.owner != owner:
        raise Moved(TOOL, "the active mailbox changed during the wait")
    return tuple(
        note
        for note in box.letters
        if note.body is not None
        and note.recipient == owner
        and note.id not in skip
        and note.lane == lane
    )


def posted(
    slot: state.Slot, target: Target, sender: state.Address, draft: state.Draft
) -> tuple[state.Box, state.Letter]:
    owner = slot.box().owner
    if (owner.core, owner.terminal) != (target.core, target.terminal):
        raise Unanswered(TOOL, "the selected terminal has a different mailbox")
    parent = draft.parent
    if target.native is not None and target.native != owner.native:
        raise Unanswered(TOOL, "the recipient changed native sessions")
    if parent is not None and (owner != parent.sender or sender != parent.recipient):
        raise Unanswered(TOOL, "the reply belongs to a previous native session")
    note = state.letter(sender, owner, draft)
    saved = slot.update(partial(state.append, note))
    return saved, state.found(saved, note.id)


def addressed(service: Service, name: str | state.Address) -> Target:
    if isinstance(name, str):
        return service.target(name)
    return replace(service.target(name.shown(service.core)), native=name.native)
