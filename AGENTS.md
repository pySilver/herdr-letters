# herdr-letters

Letters between coding agents in Herdr terminals. `README.md` says what the tool does.

## The rule that never moves

A letter never uses an agent's input box. Nothing here types into a pane: no `hc send`,
no `hc keys`, no `herdr agent prompt`. Claude Code wakes through the `asyncRewake` hook
(exit 2, the cue on stderr); Codex through its native queue and the MCP tools.

## Checks

After `uv sync --locked`, run the four checks before a commit. Each must be clean.

```bash
uv sync --locked
uv run ruff format --check .
uv run ruff check .
uv run pyrefly check
uv run pytest
```

## Tests

- No test reaches the owner's Herdr Core or the owner's state. The mailbox tests fake the
  Core wire; the hook script tests run `hooks/run` with a stand-in `herdr-letters`; a test
  that needs the tool's folder sets `HERDR_LETTERS_HOME` to a temporary folder.
- A live check uses a private Core: run `hc` with `HOME` set to a temporary folder and no
  `HC_*` variables, start the terminals there, and stop that Core with `hc server stop`.
  Your own shell may carry `HC_TERMINAL_SOCKET`: unset it first.

## Before a release

A fake shows neither the draft in the input box nor Codex after `/new`. Before each release,
run this live trial by hand, on a private Core as above, with each plugin installed from the
checkout. Two terminals: the agent in one, the sender in the other.

1. Claude Code: start `claude`, and type a draft in its input box without sending it. From
   the other terminal, run `herdr-letters send t7 --text "Say hello."`, with the agent's
   terminal in place of `t7`. Check that Claude Code wakes and reads the letter, and that
   the draft is whole after its turn.
2. Codex: the same with `codex`: type a draft, send a letter, check that Codex wakes and
   that the draft is whole.
3. Codex after `/new`: send a letter and leave it unread. Run `/new`, then send the new
   thread a prompt. Check that it reads the letter, and that `herdr-letters ack ID` works.

## Layout

- `src/herdr_letters/`: the mailbox (`mailbox.py`, `box.py`, `service.py`, `wire.py`), the
  agent check (`seat.py`, `worker.py`), the Codex wake (`codex_cue.py`), the command line
  (`cli/`) and the hooks (`hook/`).
- `.claude-plugin/` and `hooks/hooks.json`: the Claude Code plugin and its marketplace.
- `.codex-plugin/`, `.agents/plugins/` and `hooks/codex.json`: the Codex plugin.
- `hooks/run`: finds the app without `PATH` and runs `herdr-letters hook NAME`.

## Versions

The version is in `pyproject.toml`, `.claude-plugin/plugin.json`,
`.claude-plugin/marketplace.json` and `.codex-plugin/plugin.json`. Change all four together.
