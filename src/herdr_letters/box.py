"""A mailbox is one versioned document on the recipient's Core. Acknowledgment drops the body.

An acknowledged receipt stays for `RETAIN` seconds after its acknowledgment, then the next
write drops it. The receipt is what makes a resend with the same delivery key give the same
letter, and a sender retries within seconds or minutes of a lost reply. A resend after
`RETAIN` delivers the letter again.
"""

import time
from functools import partial
from typing import TYPE_CHECKING
from uuid import uuid4

import msgspec
from msgspec.structs import replace

from herdr_letters.errors import Moved, Unanswered, Unbound, Vacant
from herdr_letters.seat import Binding
from herdr_letters.wire import TOOL, Conflict

if TYPE_CHECKING:
    from collections.abc import Callable

    from herdr_letters.wire import Wire


DOCUMENT_LIMIT = 1024 * 1024  # doc.set, Herdr Core 0.1.23.
# How long an acknowledged receipt keeps its dedupe. A guess with a wide margin over a retry:
# Lem's board marks a notice as sent right after its send.
RETAIN = 24 * 3600


def now() -> float:
    return time.time()


# The sender of a notice that is no agent's, such as a board's. No Core terminal has this name.
SYSTEM = "system"


def digest(body: bytes) -> str:
    import hashlib

    return hashlib.sha256(body).hexdigest()


class Address(msgspec.Struct, frozen=True):
    core: str
    terminal: str
    native: str

    def shown(self, here: str) -> str:
        if self.core == here:
            return self.terminal
        return f"{self.core}/{self.terminal}"


class Letter(msgspec.Struct, frozen=True):
    id: str
    sender: Address
    recipient: Address
    conversation: str
    parent: str | None
    signature: str
    body: str | None
    cue: str = ""
    lane: str = "agent"
    # When the recipient acknowledged it, in seconds since the epoch; 0 while it waits.
    acked: float = 0.0


class Draft(msgspec.Struct, frozen=True):
    body: str
    delivery: str | None
    lane: str
    parent: Letter | None = None


class Box(msgspec.Struct, frozen=True):
    owner: Address
    binding: Binding
    letters: tuple[Letter, ...] = ()


class Document(msgspec.Struct, frozen=True):
    version: int
    stored: Box | None = msgspec.field(name="value")


class Revision(msgspec.Struct, frozen=True):
    version: int


def document(terminal: str) -> str:
    """The name of the Core document that holds the mailbox of `terminal`."""
    return f"herdr-letters-{terminal}"


class Slot:
    """The mailbox of one terminal. `own` when it is the caller's: a refusal says whose."""

    def __init__(self, wire: Wire, terminal: str, machine: str | None, *, own: bool) -> None:
        self.wire = wire
        self.name = document(terminal)
        self.address = f"{machine}/{terminal}" if machine else terminal
        self.own = own
        self.arguments: dict[str, object] = {"name": self.name}
        if machine:
            self.arguments["on"] = machine

    def read(self) -> Document:
        return self.wire.call("doc.get", self.arguments, Document)

    def box(self) -> Box:
        return self.held(self.read().stored)

    def held(self, box: Box | None) -> Box:
        """The mailbox an agent holds. With none, the caller's own terminal is final for a
        waiter; a recipient's terminal can take letters once its agent starts."""
        if box is not None:
            return box
        started = "the herdr-letters plugin gives one to Claude Code or Codex when its session"
        if self.own:
            raise Unbound(
                TOOL,
                f"no agent in this terminal ({self.address}) has a mailbox; {started} starts here",
            )
        raise Vacant(
            TOOL, f"no agent in terminal {self.address} has a mailbox; {started} starts there"
        )

    def update(self, change: Callable[[Box], Box]) -> Box:
        """`settle` the mailbox an agent holds."""
        return self.settle(lambda before: change(self.held(before)))

    def settle(self, change: Callable[[Box | None], Box]) -> Box:
        """Drop the receipts acknowledged before `RETAIN`, then apply `change`, in one write.

        One time for the whole update, so a retry after a lost reply sees the same result."""
        change = partial(pruned, change, now())
        current = self.read()
        while True:
            try:
                return self.commit(current, change)
            except Conflict:
                current = self.read()

    def commit(self, current: Document, change: Callable[[Box | None], Box]) -> Box:
        after = change(current.stored)
        if after == current.stored:
            return after
        try:
            self.write(after, current.version)
        except Unanswered:
            # The Core may have committed the change before its reply was lost.
            latest = self.read().stored
            if latest is not None and change(latest) == latest:
                return latest
            raise
        return after

    def write(self, after: Box, version: int) -> None:
        if len(msgspec.json.encode(after)) > DOCUMENT_LIMIT:
            raise Unanswered(
                TOOL,
                "Core inbox limit is 1 MiB; acknowledge mail or start a new terminal",
            )
        arguments = {**self.arguments, "version": version, "value": after}
        self.wire.call("doc.set", arguments, Revision)


def pruned(change: Callable[[Box | None], Box], at: float, before: Box | None) -> Box:
    """Drop the expired receipts first, so that `change` never sees one: a resend after
    `RETAIN` delivers its letter again."""
    if before is not None:
        kept = tuple(
            note for note in before.letters if note.body is not None or at - note.acked < RETAIN
        )
        if kept != before.letters:
            before = replace(before, letters=kept)
    return change(before)


def matching(box: Box, key: str) -> Letter | None:
    for letter in box.letters:
        if letter.id == key:
            return letter
    return None


def found(box: Box, key: str) -> Letter:
    note = matching(box, key)
    if note is None:
        raise Unanswered(TOOL, f"this mailbox has no message {key}")
    return note


def letter(sender: Address, recipient: Address, draft: Draft) -> Letter:
    if not draft.body.strip():
        raise Unanswered(TOOL, "a message needs a body")
    reply = draft.parent.id if draft.parent else None
    token = draft.delivery or str(uuid4())
    identity = (sender, recipient.core, recipient.terminal, reply, draft.lane, token)
    key = digest(msgspec.json.encode(identity))
    conversation = draft.parent.conversation if draft.parent else key
    return Letter(
        key,
        sender,
        recipient,
        conversation,
        reply,
        digest(draft.body.encode()),
        draft.body,
        lane=draft.lane,
    )


def append(note: Letter, box: Box) -> Box:
    if box.owner != note.recipient:
        raise Unanswered(TOOL, "the recipient changed native sessions")
    previous = matching(box, note.id)
    if previous is None:
        return replace(box, letters=(*box.letters, note))
    if previous.recipient != note.recipient:
        raise Unanswered(TOOL, "this delivery key belongs to a previous native recipient")
    if previous.signature != note.signature:
        raise Unanswered(TOOL, "this delivery key already names different words")
    return box


def acknowledge(owner: Address, keys: tuple[str, ...], box: Box) -> Box:
    if box.owner != owner:
        raise Moved(TOOL, "the active mailbox changed before acknowledgment")
    for key in keys:
        if found(box, key).recipient != owner:
            raise Unanswered(TOOL, "the message belongs to another native session")
    return replace(
        box,
        letters=tuple(
            replace(note, body=None, acked=now())
            if note.id in keys and note.body is not None
            else note
            for note in box.letters
        ),
    )


def rebound(previous: Box, owner: Address, binding: Binding) -> Box:
    """Give the mailbox to `owner`. The same agent process keeps its unread letters.

    `/clear` in Claude Code and `/new` in Codex start a new native session in the same
    process. Its unread letters go to the new session, with no cue on record, so that the
    next wake names them again. A new process, or another harness, does not take them: they
    leave the mailbox, so they neither wait unseen nor count toward its limit. Their
    acknowledged receipts stay until `RETAIN`."""
    same = (previous.binding.harness, previous.binding.pid, previous.binding.born) == (
        binding.harness,
        binding.pid,
        binding.born,
    )
    if previous.owner == owner:
        return replace(previous, binding=binding)
    if not same:
        kept = tuple(note for note in previous.letters if note.body is None)
        return Box(owner, binding, kept)
    letters = tuple(
        replace(note, recipient=owner, cue="")
        if note.body is not None and note.recipient == previous.owner
        else note
        for note in previous.letters
    )
    return Box(owner, binding, letters)
