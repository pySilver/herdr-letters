"""The plugins' hooks, run as the agents run them: the manifest's line through `hooks/run`.

A stand-in `herdr-letters` beside a stand-in Python answers the hook's calls, so no test
reaches a Herdr Core. A Claude wake never types into a pane: it exits 2 with the cue.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from herdr_letters.hook.wake import CUE

ROOT = Path(__file__).parent.parent
LETTER = '{"ok":true,"result":{"messages":[{"id":"sample"}]}}'
EMPTY = '{"ok":true,"result":{"messages":[]}}'
BOUND = '{"ok":true,"result":{"core":"c","terminal":"t7","native":"n"}}'
MOVED = '{"ok":false,"refusal":{"code":"letters-moved","why":"stale","fix":"none"}}'
FAILED = '{"ok":false,"fault":{"line":"Core restarted","log":""}}'


def manifest_line(event: str, harness: str = "claude") -> str:
    name = "hooks.json" if harness == "claude" else "codex.json"
    hooks = json.loads((ROOT / "hooks" / name).read_text())["hooks"]
    return hooks[event][0]["hooks"][0]["command"]


class Stand:
    """A folder with the app's entry and a stand-in command line, and the calls it got."""

    def __init__(self, folder: Path, script: str) -> None:
        self.folder = folder
        bin_folder = folder / "bin"
        bin_folder.mkdir(parents=True)
        self.calls = folder / "calls"
        self.entry = bin_folder / "entry"
        code = (
            "import sys; sys.executable = sys.argv.pop(1); "
            "from herdr_letters.cli import main; main()"
        )
        self.entry.write_text(
            f"#!/bin/sh\nexec '{sys.executable}' -I -B -c '{code}' "
            f"'{bin_folder / 'python'}' \"$@\"\n"
        )
        command = bin_folder / "herdr-letters"
        command.write_text(
            "#!/bin/sh\n"
            f'echo "$HERDR_LETTERS_NATIVE:$*" >> "{self.calls}"\n'
            f"cd '{folder}'\n"
            f"{script}\n"
        )
        for one in (self.entry, command):
            one.chmod(0o755)

    def environ(self, **more: str) -> dict[str, str]:
        return {
            "PATH": "/usr/bin:/bin",
            "HOME": str(self.folder),
            "HERDR_LETTERS_HOME": str(self.folder / "state"),
            "HERDR_LETTERS_BIN": str(self.entry),
            "HC_TERMINAL_ID": "t7",
            "HC_TERMINAL_SOCKET": str(self.folder / "core.sock"),
            "CLAUDE_PLUGIN_ROOT": str(ROOT),
            "PLUGIN_ROOT": str(ROOT),
            **more,
        }

    def hooked(
        self, line: str, event: dict[str, object], **more: str
    ) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            ["/bin/sh", "-c", line],
            input=json.dumps(event).encode(),
            env=self.environ(**more),
            capture_output=True,
            timeout=30,
            check=False,
        )

    def launched(self, line: str, event: dict[str, object]) -> subprocess.Popen[bytes]:
        child = subprocess.Popen(
            ["/bin/sh", "-c", line],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=self.environ(),
        )
        assert child.stdin is not None
        child.stdin.write(json.dumps(event).encode())
        child.stdin.close()
        return child

    def lines(self) -> list[str]:
        return self.calls.read_text().splitlines() if self.calls.exists() else []


def start(source: str, native: str = "native") -> dict[str, object]:
    return {"session_id": native, "source": source, "hook_event_name": "SessionStart"}


def stop(native: str = "native") -> dict[str, object]:
    return {"session_id": native, "hook_event_name": "Stop"}


def woke(result: subprocess.CompletedProcess[bytes]) -> bool:
    if result.returncode == 0:
        assert (result.stdout, result.stderr) == (b"", b"")
        return False
    assert (result.returncode, result.stdout) == (2, b"")
    assert result.stderr.decode().strip() == CUE
    return True


# A stand-in: bind succeeds; a plain read shows one letter; a read that skips it is refused
# as moved, which ends the waiter.
ORDINARY = f"""case "$1" in
  bind) echo '{BOUND}' ;;
  read) case "$*" in
    *--skip-id*) echo '{MOVED}'; exit 1 ;;
    *) echo '{LETTER}' ;;
  esac ;;
esac"""


def test_only_new_unread_mail_wakes_the_bound_claude(tmp_path: Path) -> None:
    stand = Stand(tmp_path, ORDINARY)
    line = manifest_line("SessionStart")
    assert woke(stand.hooked(line, start("startup")))
    assert not woke(stand.hooked(manifest_line("Stop"), stop()))
    assert stand.lines() == [
        "native:bind claude native",
        "native:read",
        "native:read --wait --timeout 120",
        "native:read",
        "native:read --wait --timeout 120 --skip-id sample",
    ]
    nested = {**start("startup"), "agent_id": "child"}
    assert not woke(stand.hooked(line, nested))
    assert len(stand.lines()) == 5


def test_outside_herdr_or_with_no_app_the_hook_says_nothing(tmp_path: Path) -> None:
    stand = Stand(tmp_path, ORDINARY)
    line = manifest_line("SessionStart")
    assert not woke(stand.hooked(line, start("startup"), HC_TERMINAL_ID=""))
    assert not woke(stand.hooked(line, start("startup"), HC_TERMINAL_SOCKET=""))
    assert not woke(stand.hooked(line, start("startup"), HERDR_LETTERS_BIN="entry"))
    gone = str(tmp_path / "no-such-app")
    assert not woke(stand.hooked(line, start("startup"), HERDR_LETTERS_BIN=gone))
    assert stand.lines() == []


# Defect (a): one failed read once ended the waiter, and a letter then waited until the
# owner touched the session. A failed call now pauses and retries.
FLAKY = f"""case "$1" in
  bind) echo '{BOUND}' ;;
  read) case "$*" in
    *--wait*)
      if [ -f failed-once ]; then echo '{LETTER}'
      else touch failed-once; echo '{FAILED}'; exit 3; fi ;;
    *) echo '{EMPTY}' ;;
  esac ;;
esac"""


def test_the_waiter_survives_a_failed_read_and_wakes_for_the_letter(
    tmp_path: Path,
) -> None:
    stand = Stand(tmp_path, FLAKY)
    began = time.monotonic()
    assert woke(stand.hooked(manifest_line("Stop"), stop()))
    assert time.monotonic() - began >= 1
    assert stand.lines() == [
        "native:read",
        "native:read --wait --timeout 120",
        "native:read --wait --timeout 120",
    ]


DOWN_THEN_UP = f"""case "$1" in
  read) case "$*" in
    *--wait*) echo '{LETTER}' ;;
    *) if [ -f failed-once ]; then echo '{EMPTY}'
       else touch failed-once; exit 1; fi ;;
  esac ;;
esac"""


def test_the_first_read_is_retried_too(tmp_path: Path) -> None:
    stand = Stand(tmp_path, DOWN_THEN_UP)
    assert woke(stand.hooked(manifest_line("Stop"), stop()))
    assert stand.lines() == [
        "native:read",
        "native:read",
        "native:read --wait --timeout 120",
    ]


def test_a_mailbox_that_moved_ends_the_waiter(tmp_path: Path) -> None:
    stand = Stand(tmp_path, f"echo '{MOVED}'; exit 1")
    assert not woke(stand.hooked(manifest_line("Stop"), stop()))
    assert stand.lines() == ["native:read"]


def test_the_codex_start_binds_its_thread(tmp_path: Path) -> None:
    stand = Stand(tmp_path, ORDINARY)
    event = {**start("startup", "codex-thread")}
    result = stand.hooked(manifest_line("SessionStart", "codex"), event)
    assert (result.returncode, result.stdout, result.stderr) == (0, b"", b"")
    assert stand.lines() == ["codex-thread:bind codex codex-thread"]


def test_the_state_folder_is_private(tmp_path: Path) -> None:
    stand = Stand(tmp_path, ORDINARY)
    assert woke(stand.hooked(manifest_line("SessionStart"), start("startup")))
    state = tmp_path / "state"
    for folder in (state, state / "wake"):
        assert folder.stat().st_mode & 0o777 == 0o700
    for stamp in (state / "wake").iterdir():
        assert stamp.stat().st_mode & 0o777 == 0o600
    assert os.access(state, os.W_OK)
