"""Map Core errors to a refusal at the command-line boundary."""

import os
from pathlib import Path
from typing import TYPE_CHECKING

import click

from herdr_letters.errors import (
    Forbidden,
    Moved,
    Refusal,
    Stored,
    Unanswered,
    Unbound,
    Unlisted,
    Vacant,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from herdr_letters.mailbox import Mailbox

# The refusal codes. A waiter ends on MOVED and UNBOUND and retries on LETTERS. UNBOUND is
# the caller's own terminal; a recipient's terminal with no agent is LETTERS.
LETTERS = "letters"
MOVED = "letters-moved"
UNBOUND = "letters-unbound"
FORBIDDEN = "letters-system"
FIX = "the owner checks the named Core terminal and its active agent"


def call[Outcome](act: Callable[[Mailbox], Outcome]) -> Outcome:
    from herdr_letters.mailbox import Mailbox

    try:
        return act(Mailbox(os.environ))
    except Moved as error:
        raise Refusal(
            MOVED,
            str(error),
            "the session that owns this terminal's mailbox now reads its letters",
        ) from error
    except Forbidden as error:
        raise Refusal(
            FORBIDDEN,
            str(error),
            "send without --system; a program outside the terminals, such as Lem's board "
            "server, sends system notices",
        ) from error
    except Unbound as error:
        raise Refusal(
            UNBOUND,
            str(error),
            "letters go from one agent to another: start Claude Code or Codex with the "
            "herdr-letters plugin in a Herdr terminal, and ask that agent to send or read",
        ) from error
    except Vacant as error:
        raise Refusal(
            LETTERS,
            str(error),
            "start Claude Code or Codex with the herdr-letters plugin in that terminal, then "
            "try again; start Codex there with `codex --no-daemon`, and it gets its mailbox "
            "at its first prompt",
        ) from error
    except Stored as error:
        raise Refusal(
            LETTERS,
            str(error),
            "the recipient can read the letter now; a send without its delivery key gives it a "
            "second copy. A resend with the same `--delivery` key gives the same letter and "
            "tries a failed wake again; it does not repeat a wake that may have reached Codex",
        ) from error
    except Unlisted as error:
        raise Refusal(
            LETTERS,
            str(error),
            "add that Core on this one with `hc machine add` (see `hc machine add --help`), "
            "then try again; for letters both ways, each Core needs the other in "
            "`hc machine ls`",
        ) from error
    except (OSError, UnicodeError, Unanswered) as error:
        raise Refusal(LETTERS, str(error), FIX) from error


def source(text: str | None, filename: str | None) -> str | Path:
    """Select one source before the command contacts Core."""
    if filename is None and text is not None:
        return text
    if text is None and filename is not None:
        return Path(filename)
    raise click.UsageError("Supply either --text or --file.", click.get_current_context())


def words(body: str | Path) -> str:
    """Read a file inside the CLI's error boundary, or return the given text whole."""
    return body.read_text(encoding="utf-8") if isinstance(body, Path) else body
