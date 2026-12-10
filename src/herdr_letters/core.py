"""Address the selected Herdr Core with `hc`."""

import os
import subprocess
from typing import TYPE_CHECKING

import msgspec

from herdr_letters.errors import Unanswered

if TYPE_CHECKING:
    from collections.abc import Mapping

CORE = "hc"
# A local CLI command should finish within this time. The limit is a guess.
TIMEOUT = 15


def environment(environ: Mapping[str, str]) -> dict[str, str]:
    """Pass the terminal's own socket to commands started inside it, and find `hc` where
    Herdr installs it when `PATH` does not name it."""
    own = environ.get("HC_TERMINAL_SOCKET")
    found = {**environ, "HC_SOCKET": own} if own else dict(environ)
    found["PATH"] = searched(environ)
    return found


def searched(environ: Mapping[str, str]) -> str:
    """`PATH`, then the folders `hc` is installed in: `$HC_INSTALL_DIR` or `~/.local/bin`
    (Herdr's `install.sh` and `hc machine add --install`), then Homebrew's. A far Core server
    that `hc exec` runs the wake under, or an agent a GUI app started, has a short `PATH`."""
    home = environ.get("HOME", "")
    installed = environ.get("HC_INSTALL_DIR", "")
    folders = (
        *(environ.get("PATH") or "").split(os.pathsep),
        installed if installed.startswith("/") else "",
        f"{home}/.local/bin" if home.startswith("/") else "",
        "/opt/homebrew/bin",
        "/usr/local/bin",
    )
    return os.pathsep.join(dict.fromkeys(folder for folder in folders if folder))


def output(environ: Mapping[str, str], tool: str, *argv: str, payload: bytes = b"") -> bytes:
    """The command's output, or its transport error."""
    try:
        ran = subprocess.run(
            (tool, *argv),
            env=environ,
            input=payload,
            capture_output=True,
            timeout=TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Unanswered(tool, str(error)) from error
    if ran.returncode:
        message = (ran.stderr or ran.stdout).decode(errors="replace").strip()
        raise Unanswered(tool, message or f"exit {ran.returncode}")
    return ran.stdout


def decoded[Shape](payload: bytes, shape: type[Shape], tool: str) -> Shape:
    """Reject missing or ill-typed replies instead of reporting an empty world."""
    try:
        return msgspec.json.decode(payload, type=shape)
    except msgspec.DecodeError as error:
        raise Unanswered(tool, str(error)) from error


class Identity(msgspec.Struct, frozen=True):
    id: str


class Status(msgspec.Struct, frozen=True):
    core: Identity


class Machine(msgspec.Struct, frozen=True):
    id: str | None
    name: str
    temporary: bool


class Machines(msgspec.Struct, frozen=True):
    machines: tuple[Machine, ...]
