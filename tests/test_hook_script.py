"""`hooks/run`, run by `/bin/sh` from each manifest's own line, with a stand-in app."""

import json
import subprocess
from pathlib import Path

import pytest

from herdr_letters.mailbox import CUE

ROOT = Path(__file__).parent.parent
CLAUDE, CODEX = "hooks/hooks.json", "hooks/codex.json"
INSTALLED = (Path("/opt/homebrew/bin/herdr-letters"), Path("/usr/local/bin/herdr-letters"))


def line(manifest: str) -> str:
    """The manifest's one hook line; each plugin's manifest names its hook file."""
    codex = json.loads((ROOT / ".codex-plugin" / "plugin.json").read_text())
    assert (ROOT / codex["hooks"]).resolve() == ROOT / CODEX
    hooks = json.loads((ROOT / manifest).read_text())["hooks"]
    [command] = {
        hook["command"] for event in hooks.values() for one in event for hook in one["hooks"]
    }
    return command


def hooked(
    tmp_path: Path, manifest: str, code: int, **more: str
) -> subprocess.CompletedProcess[bytes]:
    # Where `uv tool install` puts the app, with no XDG_BIN_HOME.
    app = tmp_path / ".local" / "bin" / "herdr-letters"
    app.parent.mkdir(parents=True)
    app.write_text(
        f'#!/bin/sh\necho "$* $(cat)" > "{tmp_path}/call"\necho out; echo err >&2; exit {code}\n'
    )
    app.chmod(0o755)
    environ = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(tmp_path),
        "HERDR_LETTERS_BIN": str(app),
        "HC_TERMINAL_ID": "t7",
        "HC_TERMINAL_SOCKET": "/core",
        "CLAUDE_PLUGIN_ROOT": str(ROOT),
        "PLUGIN_ROOT": str(ROOT),
        **more,
    }
    return subprocess.run(
        ["/bin/sh", "-c", line(manifest)],
        input=b"{}",
        env=environ,
        capture_output=True,
        timeout=10,
        check=False,
    )


@pytest.mark.parametrize(
    ("manifest", "code", "more", "printed", "call"),
    [
        (CLAUDE, 2, {}, (2, b"out\n", b"err\n"), "hook wake {}\n"),
        (CODEX, 0, {}, (0, b"out\n", b""), "hook codex {}\n"),
        (CODEX, 1, {}, (0, b"", b""), "hook codex {}\n"),
        (CLAUDE, 2, {"HC_TERMINAL_ID": ""}, (0, b"", b""), None),
        (CLAUDE, 2, {"HERDR_LETTERS_BIN": ".local/bin/herdr-letters"}, (0, b"", b""), None),
        pytest.param(
            CLAUDE,
            2,
            {"HERDR_LETTERS_BIN": ""},
            (2, b"out\n", b"err\n"),
            "hook wake {}\n",
            marks=pytest.mark.skipif(any(one.exists() for one in INSTALLED), reason="installed"),
        ),
    ],
)
def test_the_hook_runs_the_app_and_passes_its_exit(
    tmp_path: Path,
    manifest: str,
    code: int,
    more: dict[str, str],
    printed: tuple[int, bytes, bytes],
    call: str | None,
) -> None:
    ran = hooked(tmp_path, manifest, code, **more)
    assert (ran.returncode, ran.stdout, ran.stderr) == printed
    made = tmp_path / "call"
    assert (made.read_text() if made.exists() else None) == call


@pytest.mark.skipif(any(one.exists() for one in INSTALLED), reason="installed")
def test_the_remote_wake_finds_the_app_as_the_hook_does_then_on_path(tmp_path: Path) -> None:
    def woke(folder: Path, **more: str) -> str:
        app = folder / "herdr-letters"
        app.parent.mkdir(parents=True)
        app.write_text(f'#!/bin/sh\necho "$*" > "{tmp_path}/call"\n')
        app.chmod(0o755)
        environ = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), **more}
        argv = ["/bin/sh", "-c", CUE, "herdr-letters", "t2", "ID"]
        subprocess.run(argv, env=environ, timeout=10, check=True)
        return (tmp_path / "call").read_text()

    # Where `uv tool install` puts it, and with no app there, on the far Core's PATH.
    assert woke(tmp_path / ".local" / "bin") == "cue t2 ID\n"
    (tmp_path / ".local" / "bin" / "herdr-letters").unlink()
    elsewhere = tmp_path / "elsewhere"
    assert woke(elsewhere, PATH=f"{elsewhere}:/usr/bin:/bin") == "cue t2 ID\n"
