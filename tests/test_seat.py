"""Only the terminal's own top-level agent binds, on fake process trees."""

from typing import TYPE_CHECKING, cast

import pytest

from herdr_letters import seat as seats

if TYPE_CHECKING:
    import psutil


class Proc:
    def __init__(self, pid: int, *argv: str, parent: Proc | None = None) -> None:
        self.pid = pid
        self.argv = list(argv)
        self.parent = parent

    def cmdline(self) -> list[str]:
        return self.argv

    def parents(self) -> list[Proc]:
        return [self.parent, *self.parent.parents()] if self.parent else []


SHELL = Proc(10, "/bin/zsh")
CLAUDE = Proc(10, "/opt/bin/claude")
NODE = "/usr/lib/node_modules/@anthropic-ai/claude-code/cli.js"


@pytest.mark.parametrize(
    ("proc", "binds"),
    [
        (Proc(10, "/opt/bin/claude"), True),
        (Proc(10, "/opt/bin/claude", "-p"), False),
        (Proc(10, "/opt/bin/claude", "--print", "hi"), False),
        (Proc(10, "/opt/bin/codex", "exec", "hi"), False),
        (Proc(10, "/opt/bin/codex", "app-server"), False),
        # For Codex, -p is --profile, not --print.
        (Proc(10, "/opt/bin/codex", "-p", "work"), True),
        (Proc(11, "/opt/bin/claude", parent=SHELL), True),
        (Proc(11, "node", NODE, parent=SHELL), True),
        (Proc(11, "/opt/bin/codex", parent=CLAUDE), False),
        (Proc(11, "/opt/bin/claude", "-p", parent=CLAUDE), False),
        (Proc(11, "/bin/zsh", parent=SHELL), False),
    ],
)
def test_only_the_terminals_own_top_level_agent_binds(proc: Proc, binds: bool) -> None:
    term = seats.Terminal("t1", "live", 10, seats.Foreground(11))
    process = cast("psutil.Process", proc)
    assert (seats.interactive(process) is not None and seats.top_level(process, term)) == binds


def test_an_agent_out_of_the_foreground_does_not_bind() -> None:
    proc = cast("psutil.Process", Proc(11, "/opt/bin/claude", parent=SHELL))
    assert not seats.top_level(proc, seats.Terminal("t1", "live", 10))
    assert not seats.top_level(proc, seats.Terminal("t1", "live", None, seats.Foreground(11)))
