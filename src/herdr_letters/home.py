"""The tool's own local folder: the wake cursors and the fault log.

The letters themselves live in Herdr Core. This folder holds only what one Mac needs:
`$HERDR_LETTERS_HOME` when it is an absolute path, else `~/Library/Application Support/
herdr-letters` on macOS, else `$XDG_STATE_HOME/herdr-letters` (`~/.local/state` when unset).
Each folder is made for the owner alone, and never through a link.
"""

import contextlib
import os
import stat
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

PRIVATE_FOLDER = 0o700
NAME = "herdr-letters"


def root(environ: Mapping[str, str]) -> str:
    """The tool's folder for this environment; ValueError when it cannot be told."""
    named = environ.get("HERDR_LETTERS_HOME", "")
    if named:
        if not named.startswith("/"):
            raise ValueError("HERDR_LETTERS_HOME must be an absolute path")
        return named
    home = environ.get("HOME", "")
    if not home.startswith("/"):
        raise ValueError("HOME must be an absolute path")
    if sys.platform == "darwin":
        return f"{home}/Library/Application Support/{NAME}"
    state = environ.get("XDG_STATE_HOME", "")
    base = state if state.startswith("/") else f"{home}/.local/state"
    return f"{base}/{NAME}"


def folder(environ: Mapping[str, str], *names: str) -> str:
    """The folder `names` below the root, made for the owner alone when it is not there.

    OSError when a part is a link or no folder, so no file lands in another place."""
    path = root(environ)
    private(path, parents=True)
    for name in names:
        path = f"{path}/{name}"
        private(path, parents=False)
    return path


def private(path: str, *, parents: bool) -> None:
    if parents:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    with contextlib.suppress(FileExistsError):
        os.mkdir(path, PRIVATE_FOLDER)
    mode = os.lstat(path).st_mode
    if not stat.S_ISDIR(mode):
        raise NotADirectoryError(f"{path} is a link or no folder")
    if stat.S_IMODE(mode) & 0o077:
        os.chmod(path, PRIVATE_FOLDER)
