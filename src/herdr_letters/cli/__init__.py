"""`herdr-letters`: letters between coding agents in Herdr terminals.

Each verb prints one JSON document in the shape of Lem's envelope: exit 0 done, 1 a refusal
with its code, why and fix, 3 a fault, whose traceback goes to the log in the tool's folder.
A wrong call is Click's own, on standard error with exit 2. `mcp` serves MCP on its standard
streams, and `hook wake` and `hook codex` answer an agent's hook; these print no envelope.
"""

import os
import sys
import traceback

import click

from herdr_letters import envelope, home
from herdr_letters.cli import verbs
from herdr_letters.errors import Refusal

LOG = "herdr-letters.log"


def serve_mcp() -> None:
    from herdr_letters.cli.mcp import serve

    serve()
    raise click.exceptions.Exit(0)


def hook_wake() -> None:
    """Exit 2 with the cue on stderr, or 0 with no output. A hook never fails a session."""
    from herdr_letters.hook import wake

    try:
        said = wake.answer(os.environ)
    except Exception:  # noqa: BLE001 - a hook ends quietly on any failure
        os._exit(0)
    if said:
        sys.stderr.write(f"{said}\n")
        sys.stderr.flush()
        os._exit(2)
    os._exit(0)


def hook_codex() -> None:
    """Print the SessionStart output for Codex, or nothing. Always exit 0."""
    from herdr_letters.hook import codex

    try:
        said = codex.answer(os.environ)
    except Exception:  # noqa: BLE001 - a hook ends quietly on any failure
        os._exit(0)
    sys.stdout.write(said)
    sys.stdout.flush()
    os._exit(0)


MCP = click.Command(
    "mcp",
    callback=serve_mcp,
    help="Serve the read, ack, send and reply tools to Codex over MCP on stdio.",
)

HOOK = click.Group(
    "hook",
    commands=[
        click.Command(
            "wake",
            callback=hook_wake,
            help="Claude Code's SessionStart and Stop hook: wake on a new letter.",
        ),
        click.Command(
            "codex",
            callback=hook_codex,
            help="Codex's SessionStart hook: bind the thread and name waiting letters.",
        ),
    ],
    help="The agent hooks of the plugins. An agent runs these, not a person.",
)

ROOT = click.Group(
    "herdr-letters",
    commands=[
        verbs.BIND,
        verbs.SEND,
        verbs.REPLY,
        verbs.READ,
        verbs.ACK,
        verbs.CUE,
        verbs.WAITING,
        MCP,
        HOOK,
    ],
    help="Letters between coding agents in Herdr terminals. No letter types into a pane.",
    context_settings={"help_option_names": ["-h", "--help"]},
)
# The version of the installed package, from its metadata.
click.version_option(package_name="herdr-letters")(ROOT)


def main() -> None:
    """The console script."""
    sys.exit(run(sys.argv[1:]))


def run(argv: list[str]) -> int:
    """Run the call `argv` names, print its envelope, and give its exit code."""
    try:
        return contained(argv)
    except Exception as error:  # noqa: BLE001 - every other failure is a printed fault
        kind = type(error).__name__
        said = " ".join(str(error).split())
        return envelope.failed(f"herdr-letters failed: {kind}: {said}", logged(argv))


def contained(argv: list[str]) -> int:
    try:
        return clicked(argv)
    except Refusal as refusal:
        return envelope.refused(refusal.code, refusal.why, refusal.fix)


def clicked(argv: list[str]) -> int:
    """Parse `argv` and run its command; a wrong call or a help is Click's own."""
    try:
        with ROOT.make_context("herdr-letters", list(argv)) as ctx:
            outcome = ROOT.invoke(ctx)
    except click.exceptions.Exit as ended:
        return ended.exit_code
    except click.ClickException as wrong:
        wrong.show()
        return wrong.exit_code
    return envelope.done(outcome)


def logged(argv: list[str]) -> str:
    """Append the traceback of the fault being handled to the log; its path, or none."""
    try:
        path = f"{home.folder(os.environ)}/{LOG}"
        descriptor = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(descriptor, "a", encoding="utf-8") as stream:
            stream.write(f"herdr-letters {' '.join(argv)}\n{traceback.format_exc()}\n")
    except OSError, ValueError:
        return ""
    return path
