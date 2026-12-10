"""Authenticate a Python host that runs `herdr-letters` from its own Core terminal.

A host such as Lem's plan-pair worker is no interactive agent. It binds the mailbox of its
terminal through the command line, so the caller is the parent of this process. The host
runs `PYTHON -I -m MODULE TASK REVIEW`, where REVIEW is the hex of the native UUID it binds.
"""

import os
import pwd
import re
from pathlib import Path
from uuid import UUID

import psutil

from herdr_letters.errors import Moved, Unanswered
from herdr_letters.seat import Binding, Terminal
from herdr_letters.wire import TOOL

MODULE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*\Z")


def host() -> psutil.Process:
    """The process that ran this command."""
    parent = psutil.Process().parent()
    if parent is None:
        raise psutil.NoSuchProcess(os.getppid())
    return parent


def binding(term: Terminal, native: str) -> Binding:
    """Only the running isolated host can bind its own review, never a child or parent."""
    try:
        return current(term, native)
    except (OSError, ValueError, psutil.Error) as error:
        raise Unanswered(TOOL, f"cannot verify the worker host: {error}") from error


def current(term: Terminal, native: str) -> Binding:
    """Check the executable image, the complete invocation and the terminal process."""
    proc = host()
    matched = invocation(proc, UUID(native)) and owned(proc, term)
    if matched and native == str(UUID(native)):
        return Binding("worker", native, proc.pid, proc.create_time())
    raise Unanswered(TOOL, "only this terminal's worker host can bind its mailbox")


def invocation(proc: psutil.Process, review: UUID) -> bool:
    """The host starts with -I -m, its module, task and review as its only arguments."""
    match proc.cmdline():
        case [executable, "-I", "-m", module, task, identity]:
            named = bool(MODULE.match(module)) and identity == review.hex and bool(task)
            return named and Path(executable).samefile(proc.exe())
        case _:
            return False


def owned(proc: psutil.Process, term: Terminal) -> bool:
    """Between the host and the program Core started, only its login shell may intervene."""
    if proc.pid == term.pid:
        return term.foreground is None or term.foreground.pid == proc.pid
    if term.foreground is None or term.pid is None:
        return False
    parent = proc.parent()
    shell = pwd.getpwuid(os.getuid()).pw_shell
    return bool(
        parent
        and parent.pid == term.pid
        and term.foreground.pid in {parent.pid, proc.pid}
        and Path(parent.exe()).samefile(shell)
    )


def verify(term: Terminal, previous: Binding) -> None:
    """Recheck the pid and birth time before each read, including after a terminal restart."""
    if binding(term, previous.native) != previous:
        raise Moved(TOOL, "the terminal's worker host changed")
