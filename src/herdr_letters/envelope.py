"""The one JSON document every command prints, in the shape of Lem's envelope.

Standard output is one JSON document: exit 0 done, 1 a refusal, 3 a fault. A wrong call is
Click's own, on standard error with exit 2, and prints no envelope.
"""

import sys

import msgspec

DONE = 0
REFUSED = 1
FAILED = 3


class Refused(msgspec.Struct, frozen=True, kw_only=True):
    """A refusal as printed: exit 1."""

    code: str
    why: str
    fix: str


class Failed(msgspec.Struct, frozen=True, kw_only=True):
    """A fault as printed: exit 3."""

    line: str
    log: str


class Envelope(msgspec.Struct, frozen=True, kw_only=True, omit_defaults=True):
    """`ok`, then the outcome, a refusal or a fault."""

    ok: bool
    outcome: msgspec.Raw | None = msgspec.field(default=None, name="result")
    refusal: Refused | None = None
    fault: Failed | None = None


def done(outcome: object) -> int:
    """Print the envelope of a command that succeeded, around its outcome."""
    if outcome is None:
        printed(Envelope(ok=True))
    else:
        encoded = msgspec.json.encode(outcome)
        printed(Envelope(ok=True, outcome=msgspec.Raw(encoded)))
    return DONE


def refused(code: str, why: str, fix: str) -> int:
    """Print a refusal with its code, why and fix."""
    printed(Envelope(ok=False, refusal=Refused(code=code, why=why, fix=fix)))
    return REFUSED


def failed(line: str, log: str) -> int:
    """Print a fault: one line, and where its traceback is."""
    printed(Envelope(ok=False, fault=Failed(line=line, log=log)))
    return FAILED


def printed(envelope: Envelope) -> None:
    """Write the envelope as one line of JSON on standard output."""
    text = msgspec.json.encode(envelope).decode()
    sys.stdout.write(f"{text}\n")
    sys.stdout.flush()
