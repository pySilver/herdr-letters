"""The verbs of the addressed Herdr Core mailbox: bind, send, reply, read, ack, cue, waiting."""

from functools import partial
from typing import TYPE_CHECKING, Literal

import click
import msgspec
from msgspec.structs import asdict

from herdr_letters.cli.common import call, source, words

if TYPE_CHECKING:
    from herdr_letters.mailbox import Mailbox

type MessageList = dict[str, object]
type IDs = tuple[str, ...]
DEFAULT_WAIT = 120.0
MAX_WAIT = 3600
LANE = "agent"


def body_options() -> list[click.Parameter]:
    return [
        click.Option(
            ["--file", "body_file"],
            type=click.Path(exists=True, dir_okay=False),
            help="Send the words of this file.",
        ),
        click.Option(["--text", "body_text"], help="Send these words."),
        click.Option(["--delivery"], help="A key of your own. Reuse it to retry the same letter."),
    ]


class Bind(msgspec.Struct, frozen=True, kw_only=True):
    harness: Literal["claude", "codex", "worker"]
    native: str


def bind(given: Bind) -> dict[str, object]:
    owner = call(lambda box: box.service.bind(given.harness, given.native))
    return asdict(owner)


BIND = click.Command(
    "bind",
    params=[
        click.Argument(["harness"], type=click.Choice(("claude", "codex", "worker"))),
        click.Argument(["native"]),
    ],
    callback=lambda **given: bind(msgspec.convert(given, Bind)),
    help="Bind the top-level agent of this terminal to its native session.",
)


class Send(msgspec.Struct, frozen=True, kw_only=True):
    receiver: str
    body_file: str | None = None
    body_text: str | None = None
    delivery: str | None = None
    lane: str = LANE
    native: str | None = None
    system: bool = False


def send(given: Send) -> dict[str, object]:
    body = source(given.body_text, given.body_file)

    def act(box: Mailbox) -> dict[str, object]:
        name = given.receiver
        if given.native is not None:
            from herdr_letters.box import Address
            from herdr_letters.seat import canonical

            target = box.service.target(given.receiver)
            name = Address(target.core, target.terminal, canonical(given.native))
        receipt = box.send(name, words(body), given.delivery, system=given.system, lane=given.lane)
        return asdict(receipt)

    return call(act)


SEND = click.Command(
    "send",
    params=[
        click.Argument(["receiver"]),
        *body_options(),
        click.Option(["--lane"], default=LANE, hidden=True),
        click.Option(["--native"], hidden=True),
        click.Option(["--system"], is_flag=True, hidden=True),
    ],
    callback=lambda **given: send(msgspec.convert(given, Send)),
    help="Send a letter to the agent in terminal RECEIVER (t7, or machine/t7).",
)


class Reply(msgspec.Struct, frozen=True, kw_only=True):
    message: str
    body_file: str | None = None
    body_text: str | None = None
    delivery: str | None = None


def reply(given: Reply) -> dict[str, object]:
    body = source(given.body_text, given.body_file)
    receipt = call(lambda box: box.reply(given.message, words(body), given.delivery))
    return asdict(receipt)


REPLY = click.Command(
    "reply",
    params=[click.Argument(["message"]), *body_options()],
    callback=lambda **given: reply(msgspec.convert(given, Reply)),
    help="Reply to the recorded sender of MESSAGE, also after acknowledgment.",
)


class Read(msgspec.Struct, frozen=True, kw_only=True):
    wait: bool = False
    timeout: float = DEFAULT_WAIT
    skip_id: IDs = ()
    lane: str = LANE


def read(given: Read) -> MessageList:
    seconds = given.timeout if given.wait else 0
    return call(partial(messages, seconds, given.skip_id, lane=given.lane))


def messages(seconds: float, skip: IDs, box: Mailbox, *, lane: str = LANE) -> MessageList:
    letters = box.read(seconds, skip, lane=lane)
    here = box.service.core
    return {
        "messages": [
            {
                "id": note.id,
                "sender": note.sender.shown(here),
                "recipient": note.recipient.shown(here),
                "body": note.body,
                "conversation": note.conversation,
                "parent": note.parent,
            }
            for note in letters
        ]
    }


READ = click.Command(
    "read",
    params=[
        click.Option(["--wait"], is_flag=True, help="Wait for a letter."),
        click.Option(
            ["--timeout"],
            type=click.FloatRange(0, MAX_WAIT),
            default=DEFAULT_WAIT,
            help="The longest wait in seconds.",
        ),
        click.Option(["--skip-id"], multiple=True, help="Leave out this letter ID."),
        click.Option(["--lane"], default=LANE, hidden=True),
    ],
    callback=lambda **given: read(msgspec.convert(given, Read)),
    help="Read the letters of this terminal's agent. The letters stay pending.",
)


class Ack(msgspec.Struct, frozen=True, kw_only=True):
    messages: IDs


def ack(given: Ack) -> dict[str, IDs]:
    call(lambda box: box.ack(given.messages))
    return {"acknowledged": given.messages}


ACK = click.Command(
    "ack",
    params=[click.Argument(["messages"], nargs=-1, required=True)],
    callback=lambda **given: ack(msgspec.convert(given, Ack)),
    help="Acknowledge the named letters after receipt.",
)


class Cue(msgspec.Struct, frozen=True, kw_only=True):
    terminal: str
    message: str


def cue(given: Cue) -> str:
    from herdr_letters.codex_cue import cue as wake

    return call(lambda box: wake(box.service, box.service.target(given.terminal), given.message))


CUE = click.Command(
    "cue",
    params=[click.Argument(["terminal"]), click.Argument(["message"])],
    callback=lambda **given: cue(msgspec.convert(given, Cue)),
    help="Wake the native Codex thread of TERMINAL on this Core for MESSAGE.",
    hidden=True,
)


class Waiting(msgspec.Struct, frozen=True, kw_only=True):
    receiver: str
    body_file: str | None = None
    body_text: str | None = None


def waiting(given: Waiting) -> dict[str, bool]:
    body = source(given.body_text, given.body_file)
    found = call(lambda box: box.waiting(given.receiver, words(body)))
    return {"waiting": found}


WAITING = click.Command(
    "waiting",
    params=[
        click.Argument(["receiver"]),
        click.Option(["--file", "body_file"], type=click.Path(exists=True)),
        click.Option(["--text", "body_text"]),
    ],
    callback=lambda **given: waiting(msgspec.convert(given, Waiting)),
    help="Say whether a system notice to RECEIVER still waits unacknowledged.",
    hidden=True,
)
