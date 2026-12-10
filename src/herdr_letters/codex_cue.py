"""One native Codex cue per delivery.

A failure before the queue, or an error exit of `codex queue`, clears the cue's mark, so the
next cue tries again: a lost wake costs more than a repeated one, as the agent acknowledges
a letter once. A timeout keeps the mark, as the queue may hold the letter already, and the
native queue has no idempotency key; Codex `/new` then names the letter to the new thread.

A `/new` between the claim and `codex queue` sends the queue to the old thread. The new
thread's SessionStart hook moves the letter to it with no mark, before or after the last
mark: the sender still reads `queued`, and the hook names the letter at the next turn.
"""

import subprocess
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

import psutil
from msgspec.structs import replace

from herdr_letters import box as state
from herdr_letters import seat as seats
from herdr_letters.errors import Unanswered
from herdr_letters.wire import TOOL

if TYPE_CHECKING:
    from collections.abc import Mapping

    type Environment = Mapping[str, str]

    from herdr_letters.service import Service, Target

QUEUED = "queued"
BEFORE_QUEUE = (OSError, psutil.Error, Unanswered)
QUEUE_TIMEOUT = 30
PROFILE = frozenset(
    (
        "HOME",
        "CODEX_HOME",
        "XDG_STATE_HOME",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
        "TMPDIR",
    )
)


def mark(key: str, expected: str, next_mark: str, box: state.Box) -> state.Box:
    note = state.found(box, key)
    if note.recipient != box.owner:
        raise Unanswered(TOOL, "the native receiver changed before the cue")
    if note.cue != expected or note.body is None:
        return box
    changed = replace(note, cue=next_mark)
    letters = tuple(changed if one == note else one for one in box.letters)
    return replace(box, letters=letters)


def cue(service: Service, target: Target, key: str) -> str:
    if target.machine:
        raise Unanswered(TOOL, "the wake must run on the recipient's Core")
    slot = service.slot(target)
    token = str(uuid4())
    box = slot.update(partial(mark, key, "", token))
    note = state.found(box, key)
    if note.body is None:
        return "acknowledged"
    if note.cue == QUEUED:
        return QUEUED
    if note.cue != token:
        return "unconfirmed"
    try:
        queue(service, target, box.binding, note)
    except BEFORE_QUEUE as error:
        slot.update(partial(mark, key, token, ""))
        raise Unanswered(
            TOOL, f"Codex could not start the queue command for {key}: {error}"
        ) from error
    except subprocess.CalledProcessError as error:
        slot.update(partial(mark, key, token, ""))
        raise Unanswered(
            TOOL,
            f"Codex refused the queue for {key} (exit {error.returncode}); "
            "the next cue tries again",
        ) from error
    except subprocess.TimeoutExpired as error:
        # The native queue has no idempotency key. A second send could repeat a body.
        if state.found(slot.box(), key).body is None:
            return "acknowledged"
        raise Unanswered(
            TOOL,
            f"the Codex wake for {key} is unconfirmed: `codex queue` gave no answer in "
            f"{QUEUE_TIMEOUT} s; the letter is stored, so do not send it again; `/new` in the "
            "recipient's Codex names it to the new thread",
        ) from error
    saved = slot.update(partial(mark, key, token, QUEUED))
    return "acknowledged" if state.found(saved, key).body is None else QUEUED


def process(term: seats.Terminal, binding: seats.Binding) -> psutil.Process:
    proc = psutil.Process(binding.pid)
    born = proc.create_time()
    if binding.harness != "codex" or born != binding.born:
        raise Unanswered(TOOL, "the native Codex process is no longer live")
    harness = seats.interactive(proc)
    if harness != binding.harness or not seats.top_level(proc, term):
        raise Unanswered(TOOL, "the native Codex agent no longer owns this terminal")
    return proc


def profile(environ: Environment, receiver: Environment) -> dict[str, str]:
    """Route the queue through the recipient's profile; never borrow the sender's home."""
    home = Path(receiver.get("HOME", ""))
    if not home.is_absolute():
        raise Unanswered(TOOL, "the Codex receiver has no absolute home directory")
    configured = {key: word for key, word in environ.items() if key not in PROFILE}
    configured.update({key: receiver[key] for key in PROFILE if key in receiver})
    return configured


def queue(service: Service, target: Target, binding: seats.Binding, note: state.Letter) -> None:
    proc = process(service.live(target), binding)
    executable = Path(proc.exe())
    command = str(executable) if executable.name == "codex" else "codex"
    notice = rendered(note, target.core)
    subprocess.run(
        (command, "queue", "--thread", binding.native, "--message", notice),
        env=profile(service.environ, proc.environ()),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=True,
        timeout=QUEUE_TIMEOUT,
    )


def rendered(note: state.Letter, core: str) -> str:
    sender = note.sender.shown(core)
    header = f"[herdr-letters letter {note.id} from {sender}]"
    words = [header, note.body or ""]
    words.append(f"[Acknowledge message {note.id} after receipt.]")
    if note.sender.terminal != state.SYSTEM:
        words.append(f"[Reply to message {note.id} to answer this sender.]")
    return "\n".join(words)
