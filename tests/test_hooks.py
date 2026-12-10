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
from typing import TYPE_CHECKING

import pytest

from herdr_letters.hook.codex import CONTEXT
from herdr_letters.hook.wake import CUE

if TYPE_CHECKING:
    from collections.abc import Iterator

ROOT = Path(__file__).parent.parent
LETTER = '{"ok":true,"result":{"messages":[{"id":"sample"}]}}'
EMPTY = '{"ok":true,"result":{"messages":[]}}'
BOUND = '{"ok":true,"result":{"core":"c","terminal":"t7","native":"n"}}'
MOVED = '{"ok":false,"refusal":{"code":"letters-moved","why":"stale","fix":"none"}}'
UNBOUND = '{"ok":false,"refusal":{"code":"letters-unbound","why":"none","fix":"bind"}}'
REFUSED = '{"ok":false,"refusal":{"code":"letters","why":"Core is down","fix":"wait"}}'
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
        # The mailbox moved, and this is still the newest session: one bind, one more wait.
        "native:bind claude native",
        "native:read",
        "native:read --wait --timeout 120 --skip-id sample",
    ]
    nested = {**start("startup"), "agent_id": "child"}
    assert not woke(stand.hooked(line, nested))
    assert len(stand.lines()) == 8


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
    assert stand.lines() == ["native:read", "native:bind claude native"]


# Defect (b): after /clear, a letter an earlier cue named stayed hidden. The stand-in
# refuses a read that skips the letter, so only a fresh read can wake the session.
def test_a_start_after_clear_cues_at_once_for_a_letter_an_earlier_cue_named(
    tmp_path: Path,
) -> None:
    stand = Stand(tmp_path, ORDINARY)
    line = manifest_line("SessionStart")
    assert woke(stand.hooked(line, start("startup")))
    assert woke(stand.hooked(line, start("clear")))
    assert stand.lines()[-3:] == [
        "native:bind claude native",
        "native:read",
        "native:read --wait --timeout 120",
    ]


HELD = f"""case "$1" in
  bind) echo '{BOUND}' ;;
  read) case "$*" in
    *--wait*)
      while [ ! -f release ]; do sleep 0.1; done
      echo '{MOVED}'; exit 1 ;;
    *) echo '{LETTER}' ;;
  esac ;;
esac"""


@pytest.fixture
def waiter(tmp_path: Path) -> Iterator[tuple[Stand, subprocess.Popen[bytes]]]:
    """A Stop waiter that holds its session's place until the test releases it."""
    stand = Stand(tmp_path, HELD)
    child = stand.launched(manifest_line("Stop"), stop())
    deadline = time.monotonic() + 20
    while "native:read --wait" not in " ".join(stand.lines()):
        assert time.monotonic() < deadline, "the waiter never started its wait"
        time.sleep(0.05)
    yield stand, child
    (tmp_path / "release").touch()
    child.communicate(timeout=30)


def test_a_start_cues_while_an_earlier_waiter_holds_the_place(
    waiter: tuple[Stand, subprocess.Popen[bytes]],
) -> None:
    stand, child = waiter
    assert woke(stand.hooked(manifest_line("SessionStart"), start("clear")))
    assert child.poll() is None
    assert not woke(stand.hooked(manifest_line("Stop"), stop()))


# A failed bind at a start was never retried, and a Stop never bound: one short Core
# outage at a start left the session with no letters until its next start.
BIND_FAILS_ONCE = f"""case "$1" in
  bind) if [ -f failed-once ]; then touch bound; echo '{BOUND}'
        else touch failed-once; echo '{REFUSED}'; exit 1; fi ;;
  read) case "$*" in
    *--skip-id*) echo '{MOVED}'; exit 1 ;;
    *) echo '{LETTER}' ;;
  esac ;;
esac"""


def test_a_failed_bind_at_a_start_is_retried(tmp_path: Path) -> None:
    stand = Stand(tmp_path, BIND_FAILS_ONCE)
    assert woke(stand.hooked(manifest_line("SessionStart"), start("clear")))
    assert stand.lines() == [
        "native:bind claude native",
        "native:bind claude native",
        "native:read",
        "native:read --wait --timeout 120",
    ]


UNBOUND_UNTIL_BIND = f"""case "$1" in
  bind) touch bound; echo '{BOUND}' ;;
  read) if [ -f bound ]; then echo '{LETTER}'; else echo '{UNBOUND}'; exit 1; fi ;;
esac"""


def test_a_stop_binds_a_session_whose_start_bind_failed(tmp_path: Path) -> None:
    stand = Stand(tmp_path, UNBOUND_UNTIL_BIND)
    assert woke(stand.hooked(manifest_line("Stop"), stop()))
    assert stand.lines() == [
        "native:read",
        "native:bind claude native",
        "native:read",
        "native:read --wait --timeout 120",
    ]


def test_a_stop_of_an_older_session_does_not_take_the_mailbox_back(
    tmp_path: Path,
) -> None:
    stand = Stand(tmp_path, UNBOUND_UNTIL_BIND)
    newer = start("clear", "newer")
    stand.hooked(manifest_line("SessionStart"), newer)
    (tmp_path / "bound").unlink()
    assert not woke(stand.hooked(manifest_line("Stop"), stop("older")))
    assert "older:bind claude older" not in stand.lines()


def test_the_codex_start_binds_its_thread_and_names_waiting_letters(
    tmp_path: Path,
) -> None:
    stand = Stand(tmp_path, ORDINARY)
    event = {**start("startup", "codex-thread")}
    result = stand.hooked(manifest_line("SessionStart", "codex"), event)
    assert result.returncode == 0
    said = json.loads(result.stdout)["hookSpecificOutput"]
    assert said == {"hookEventName": "SessionStart", "additionalContext": CONTEXT}
    assert stand.lines() == ["codex-thread:bind codex codex-thread", "codex-thread:read"]


def test_the_codex_start_says_nothing_when_no_letter_waits(tmp_path: Path) -> None:
    stand = Stand(tmp_path, f"echo '{EMPTY}'")
    result = stand.hooked(manifest_line("SessionStart", "codex"), start("startup"))
    assert (result.returncode, result.stdout, result.stderr) == (0, b"", b"")


def test_the_state_folder_is_private(tmp_path: Path) -> None:
    stand = Stand(tmp_path, ORDINARY)
    assert woke(stand.hooked(manifest_line("SessionStart"), start("startup")))
    state = tmp_path / "state"
    for folder in (state, state / "wake"):
        assert folder.stat().st_mode & 0o777 == 0o700
    for stamp in (state / "wake").iterdir():
        assert stamp.stat().st_mode & 0o777 == 0o600
    assert os.access(state, os.W_OK)
