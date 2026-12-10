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
  Core wire; the hook tests run `hooks/run` with a stand-in `herdr-letters`, and set
  `HERDR_LETTERS_HOME` to a temporary folder.
- A live check uses a private Core: run `hc` with `HOME` set to a temporary folder and no
  `HC_*` variables, start the terminals there, and stop that Core with `hc server stop`.
  Your own shell may carry `HC_TERMINAL_SOCKET`: unset it first.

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
