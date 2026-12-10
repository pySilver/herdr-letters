"""Bind only the interactive harness that runs in the addressed Core terminal."""

from pathlib import Path
from typing import TYPE_CHECKING, Literal
from uuid import UUID

import msgspec
import psutil

from herdr_letters.errors import Moved, Unanswered, Unbound
from herdr_letters.wire import TOOL

if TYPE_CHECKING:
    from collections.abc import Mapping

CODEX: Literal["codex"] = "codex"
# The words that make each harness headless. They differ: Codex's `-p` is `--profile`
# (`codex --help`, codex-cli 0.175.0), Claude Code's is `--print`.
HEADLESS: Mapping[str, frozenset[str]] = {
    "claude": frozenset(("-p", "--print")),
    CODEX: frozenset(("exec", "e", "app-server")),
}
NATIVE = "HERDR_LETTERS_NATIVE"

type Harness = Literal["claude", "codex", "worker"]


class Foreground(msgspec.Struct, frozen=True):
    pid: int
    argv: tuple[str, ...] = ()


class Terminal(msgspec.Struct, frozen=True):
    address: str
    state: str
    pid: int | None = None
    foreground: Foreground | None = None


class Binding(msgspec.Struct, frozen=True):
    harness: Harness
    native: str
    pid: int
    born: float


def interactive(proc: psutil.Process) -> Harness | None:
    """Identify a harness, including a nested headless one so it cannot impersonate its parent."""
    args = proc.cmdline()
    if not args:
        return None
    name = Path(args[0]).name
    if name in {CODEX, "claude"}:
        return name
    # npm launchers may retain node as argv[0].
    if name == "node" and len(args) > 1:
        path = Path(args[1])
        if path.name.startswith("codex"):
            return CODEX
        if path.name == "cli.js" and "claude-code" in path.parts:
            return "claude"
    return None


def canonical(native: str) -> str:
    try:
        valid = str(UUID(native))
    except ValueError as exc:
        raise Unanswered(TOOL, "the native session needs a UUID") from exc
    if valid != native:
        raise Unanswered(TOOL, "the native session UUID is not canonical")
    return valid


def caller(term: Terminal, harness: Harness, native: str) -> Binding:
    """The nearest ancestor harness must be the one running in the terminal foreground."""
    if harness == "worker":
        from herdr_letters import worker

        return worker.binding(term, native)
    try:
        return from_ancestors(term, harness, native)
    except psutil.Error as error:
        raise Unanswered(TOOL, f"cannot read the calling process: {error}") from error


def from_ancestors(term: Terminal, harness: Harness, native: str) -> Binding:
    parents = psutil.Process().parents()
    proc = next((one for one in parents if interactive(one)), None)
    if proc is None:
        raise Unbound(TOOL, f"no agent runs this command in this terminal ({term.address})")
    if interactive(proc) == harness and top_level(proc, term):
        return Binding(harness, canonical(native), proc.pid, proc.create_time())
    raise Unanswered(TOOL, "the calling harness is not the top-level agent in this terminal")


def daemon() -> bool:
    """Whether the nearest agent above this process is Codex's shared app-server daemon.

    Codex 0.175 runs each thread in that daemon by default, with the environment of the
    terminal that started it first. Nothing tells which terminal a thread of it belongs to."""
    proc = next((one for one in psutil.Process().parents() if interactive(one)), None)
    return proc is not None and interactive(proc) == CODEX and "app-server" in proc.cmdline()[1:]


def top_level(proc: psutil.Process, term: Terminal) -> bool:
    """Accept the harness started as the terminal program or below its launcher."""
    if term.pid is None:
        return False
    headless = HEADLESS.get(interactive(proc) or "", frozenset())
    if not headless.isdisjoint(proc.cmdline()[1:]):
        return False
    if proc.pid == term.pid:
        return True
    return below_launcher(proc, term)


def below_launcher(proc: psutil.Process, term: Terminal) -> bool:
    # Core may run a shell or the npm launcher above the native harness.
    parents = proc.parents()
    if term.foreground is None or not foreground(proc, term.foreground, parents):
        return False
    for parent in parents:
        if parent.pid == term.pid:
            return interactive(parent) is None
        if interactive(parent):
            return False
    return False


def foreground(proc: psutil.Process, front: Foreground, parents: list[psutil.Process]) -> bool:
    if front.pid == proc.pid:
        return True
    if front.pid in {one.pid for one in parents}:
        return True
    return proc in psutil.Process(front.pid).parents()


def verify(term: Terminal, binding: Binding, environ: Mapping[str, str]) -> None:
    """A detached receiver cannot inherit a different session's authority."""
    if binding.harness == "worker":
        from herdr_letters import worker

        worker.verify(term, binding)
        return
    key = "CODEX_THREAD_ID" if binding.harness == CODEX else "CLAUDE_CODE_SESSION_ID"
    native = environ.get(NATIVE) or environ.get(key)
    if native and native != binding.native:
        raise Moved(TOOL, "this native session has a stale mailbox binding")
    if caller(term, binding.harness, binding.native) != binding:
        raise Moved(TOOL, "the mailbox belongs to another harness process")
