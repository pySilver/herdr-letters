"""What a step raises when it does not succeed.

`Unanswered` is a tool or a mailbox that gave no usable answer. Two kinds of it are final for
a waiter: `Moved` (the mailbox now belongs to another native session or process) and
`Unbound` (the caller is no agent with a mailbox). A waiter retries every other kind.
`Vacant` is the recipient's side of `Unbound`: a sender can try again once an agent starts.
`Refusal` is what the command line prints with exit 1.
"""


class Unanswered(Exception):
    """A tool behind the mailbox gave no usable answer: its name, and what it said."""

    def __init__(self, tool: str, said: str) -> None:
        super().__init__(f"{tool}: {said}")
        self.tool = tool
        self.said = said


class Moved(Unanswered):
    """The mailbox belongs to another native session or another agent process now."""


class Unbound(Unanswered):
    """The caller is no agent with a mailbox: no agent runs it, or none has a mailbox here."""


class Vacant(Unanswered):
    """No agent in the addressed terminal has a mailbox."""


class Unlisted(Unanswered):
    """The address names a Core that is not in this Core's machine list."""


class Stored(Unanswered):
    """The letter is stored, and its wake failed after that."""


class Forbidden(Unanswered):
    """A step this caller may not take, such as a system notice from inside a terminal."""


class Refusal(Exception):
    """A step that may not run now: a short code, why, and the fix."""

    def __init__(self, code: str, why: str, fix: str) -> None:
        super().__init__(why)
        self.code = code
        self.why = why
        self.fix = fix
