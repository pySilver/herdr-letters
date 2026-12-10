"""Address the selected Herdr Core with `hc`."""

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
    """Pass the terminal's own socket to commands started inside it."""
    own = environ.get("HC_TERMINAL_SOCKET")
    return {**environ, "HC_SOCKET": own} if own else dict(environ)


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
