"""What a step raises when it does not succeed.

`Unanswered` is a tool or a mailbox that gave no usable answer. Two kinds of it are final for
a waiter: `Moved` (the mailbox now belongs to another native session or process) and
`Unbound` (no agent registered the mailbox). A waiter retries every other kind.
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
    """No live agent registered this mailbox."""


class Forbidden(Unanswered):
    """A step this caller may not take, such as a system notice from inside a terminal."""


class Refusal(Exception):
    """A step that may not run now: a short code, why, and the fix."""

    def __init__(self, code: str, why: str, fix: str) -> None:
        super().__init__(why)
        self.code = code
        self.why = why
        self.fix = fix
