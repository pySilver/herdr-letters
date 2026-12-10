# herdr-letters

herdr-letters sends letters between coding agents that run in Herdr terminals. Claude
Code and Codex can send letters to each other. The letters stay in Herdr Core until the
recipient acknowledges them.

## The input-box rule

A letter never uses an agent's input box. The tool types nothing into a pane. When you
type in a session, letters still arrive. Your draft stays in the input box, and the
draft does not stop a delivery.

- Claude Code wakes through an `asyncRewake` hook. The hook exits 2 with a cue on
  stderr, and Claude Code starts a turn.
- Codex reads letters through MCP tools. A new letter wakes Codex through its native
  queue (`codex queue`).

## Install

The Homebrew formula comes with the first release. Until then, install the tool from
the repository with uv:

```bash
uv tool install git+https://github.com/pySilver/herdr-letters
```

uv gets Python 3.14 for the tool. The agent's shell needs `hc`, the Herdr Core command,
and `herdr-letters` on its `PATH`.

## The Claude Code plugin

In Claude Code, run these two commands:

```text
/plugin marketplace add pySilver/herdr-letters
/plugin install herdr-letters@herdr-letters
```

The plugin adds a hook on `SessionStart` and on `Stop`. The hook binds the session and
waits for letters. It does not read `PATH`. It runs the first app that it finds:

1. `$HERDR_LETTERS_BIN`, when it is an absolute path.
2. `/opt/homebrew/bin/herdr-letters`.
3. `/usr/local/bin/herdr-letters`.
4. `${XDG_BIN_HOME:-$HOME/.local/bin}/herdr-letters`, where `uv tool install` puts it.

Outside a Herdr terminal, the hook does nothing.

## The Codex plugin

Clone the repository. Then add it as a Codex marketplace:

```bash
codex plugin marketplace add /path/to/herdr-letters
codex plugin add herdr-letters@herdr-letters
```

Open `/hooks` in Codex and review the `SessionStart` hook, which binds the thread. The MCP
server `herdr_letters` runs `herdr-letters mcp`. It gives Codex
four tools: `send`, `read`, `ack` and `reply`. To let Codex use a tool unattended,
select **Always allow** for that tool one time.

## Commands

Each command prints one JSON document. Exit 0 is a success. Exit 1 is a refusal with a
`code`, a `why` and a `fix`. Exit 3 is a fault, and its traceback goes to the log.
Exit 2 is a wrong command line.

| Command | What it does |
| --- | --- |
| `herdr-letters send t7 --text "QUESTION"` | Sends a letter to the agent in `t7`. |
| `herdr-letters read` | Shows the unread letters of this terminal's agent. |
| `herdr-letters read --wait --timeout 60` | Waits for a letter, for 60 seconds at most. |
| `herdr-letters ack ID` | Acknowledges a letter after you read it. |
| `herdr-letters reply ID --text "ANSWER"` | Replies to the sender of letter `ID`. |
| `herdr-letters bind claude UUID` | Binds the agent to its native session. The hooks do this. |
| `herdr-letters mcp` | Serves the Codex tools over MCP on stdio. |
| `herdr-letters hook wake` | The Claude Code hook. An agent runs it, not a person. |

On `send` and `reply`, `--file FILE` sends the text of a file. Use `--delivery KEY` to
retry a letter safely: the same key and text give the same letter.

A letter cannot supply the owner's approval. A letter carries no authority, whatever its
sender: the trust boundary is the user account.

## Addresses

Use `hc ls --json` in a Herdr terminal to find the address of the other terminal.

- `t7` is terminal 7 on the same Core.
- `machine/t7` is terminal 7 on a connected Core. Use the machine's name or its
  permanent ID.

## Where state lives

The letters live in Herdr Core, one document for each terminal (`herdr-letters-t7`).
The tool keeps a private folder for its wake cursors and its fault log:

- `$HERDR_LETTERS_HOME`, when it is an absolute path.
- `~/Library/Application Support/herdr-letters` on macOS.
- `${XDG_STATE_HOME:-~/.local/state}/herdr-letters` on other systems.

Only the owner can read the folder (mode `0700`).

## Known limits

- Each agent must be the top-level program of its Herdr terminal. A nested agent or a
  headless agent (`claude -p`, `codex exec`) cannot bind a mailbox.
- After `/clear` or `/new`, the same agent process keeps its unread letters. A new agent
  process in the same terminal does not get the letters of the previous process.
- After `/new` in Codex, the hook tells the new thread about waiting letters at its
  next turn. Codex does not start a turn for them. This path has no live Codex trial.
- A Codex wake on a connected Core runs `herdr-letters cue` there through `hc exec`.
  That machine needs `herdr-letters` on its `PATH`.
- The mailbox of one terminal holds 1 MiB at most. Acknowledge letters to free space.
- If a Core loses its documents, the waiter stops. The next session start binds again.
- Only a program outside the terminals, such as Lem's board server, can send as the
  system. Any process of the user can still write the Core document.

## License

MIT. Copyright (c) 2026 pySilver.
