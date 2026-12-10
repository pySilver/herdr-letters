# herdr-letters

herdr-letters sends letters between coding agents that run in Herdr terminals. The letters
stay in Herdr Core.

## The input-box rule

A letter never uses an agent's input box. The tool types nothing into a pane. Letters
arrive while you type, and your draft stays in the input box.

- Claude Code wakes through an `asyncRewake` hook. The hook exits 2 with a cue on
  stderr, and Claude Code starts a turn.
- Codex reads letters through MCP tools. A new letter wakes Codex through its native
  queue (`codex queue`).

## Install

Install the tool from GitHub with uv, then the plugin of each agent you use:

```bash
uv tool install git+https://github.com/pySilver/herdr-letters
```

uv gets Python 3.14 for the tool. The agent's shell needs `herdr-letters` on its `PATH`.
The tool finds `hc`, the Herdr Core command, on `PATH`, then where Herdr's installer
(`~/.local/bin`) and Homebrew put it. `uv tool install` puts `herdr-letters` in its bin folder
(`~/.local/bin`) and warns when that folder is not on `PATH`. The plugin hook does not need
`PATH`, but the agent's Bash and the Codex MCP server run `herdr-letters` by name. Run
`uv tool update-shell` to add the folder to `PATH` in your shell's startup files, then start
the agent from a new shell.

## The Claude Code plugin

In Claude Code, run these two commands:

```text
/plugin marketplace add pySilver/herdr-letters
/plugin install herdr-letters@herdr-letters
```

The plugin adds a hook on `SessionStart` and on `Stop`. The hook does not read `PATH`.
It runs the first app that it finds:

1. `$HERDR_LETTERS_BIN`, when it is an absolute path.
2. `/opt/homebrew/bin/herdr-letters`.
3. `/usr/local/bin/herdr-letters`.
4. `${XDG_BIN_HOME:-$HOME/.local/bin}/herdr-letters`, where `uv tool install` puts it.

Outside a Herdr terminal, the hook does nothing.

## The Codex plugin

Add the repository as a Codex marketplace, then the plugin:

```bash
codex plugin marketplace add pySilver/herdr-letters
codex plugin add herdr-letters@herdr-letters
```

In a Herdr terminal, start Codex with `codex --no-daemon`. By default Codex runs each thread
in a shared background server, and the tool cannot tell which terminal a thread of that
server belongs to. Such a thread gets no letters, and the hook tells it so. The Herdr app's
agent menu already starts Codex this way.

Review the `SessionStart` hook in Codex `/hooks`. Codex runs that hook at the first prompt
of a thread, not at launch, so a Codex with no prompt yet has no mailbox. A thread that
started before you trusted the hook never gets one: start a new thread (`/new`) or restart
Codex, and send it a first prompt. The MCP server `herdr_letters` gives
Codex four tools: `send`, `read`, `ack` and `reply`. For unattended use, select
**Always allow** for each tool one time.

## Commands

An agent sends letters, in its own Herdr terminal: Claude Code with the plugin runs these
commands, and Codex uses its MCP tools (`send`, `read`, `ack` and `reply`). Codex's sandbox
blocks the command line: from Codex's shell, `hc` cannot reach the Core. A person does not
send from a plain shell. To send a letter, ask your agent to send it.

Each command prints one JSON document. Exit 0 is a success. Exit 1 is a refusal with a
`code`, a `why` and a `fix`. Exit 3 is a fault. Exit 2 is a wrong command line.

| Command | What it does |
| --- | --- |
| `herdr-letters send t7 --text "QUESTION"` | Sends a letter to the agent in `t7`. |
| `herdr-letters read` | Shows the unread letters of this terminal's agent. |
| `herdr-letters read --wait --timeout 60` | Waits for a letter, for 60 seconds at most. |
| `herdr-letters ack ID` | Acknowledges a letter after you read it. |
| `herdr-letters reply ID --text "ANSWER"` | Replies to the sender of letter `ID`. |
| `herdr-letters bind claude UUID` | Binds the agent to its session. The hooks do this. |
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

A reply goes back to the sender's Core. For letters both ways, each Core needs the other in
its machine list (`hc machine ls`). Add a missing one with `hc machine add`.

## Where state lives

Herdr Core keeps one document for each terminal (`herdr-letters-t7`). The tool keeps a
private folder for its wake cursors and its fault log:

- `$HERDR_LETTERS_HOME`, when it is an absolute path.
- `~/Library/Application Support/herdr-letters` on macOS.
- `${XDG_STATE_HOME:-~/.local/state}/herdr-letters` on other systems.

Only the owner can read the folder (mode `0700`).

## What it was tested on

These ran live on 2026-12-10:

- macOS 27.2.1 on Apple silicon.
- Herdr Core `hc` 0.1.23.
- Claude Code 2.1.341.
- Codex `codex-cli` 0.175.0 and 0.176.0, started with `--no-daemon`.
- The tool installed with `uv tool install` from GitHub, the Claude Code plugin from GitHub,
  and the Codex plugin from a clone of the repository.
- Two Cores on one Mac, connected with `hc machine add --via`. Claude Code and Codex each
  took letters, and replies went both ways.

Linux and two machines over ssh have no live test yet.

## Known limits

- Each agent must be the top-level program of its Herdr terminal. A nested agent or a
  headless agent (`claude -p`, `codex exec`) cannot bind a mailbox.
- After `/clear` or `/new`, the same agent process keeps its unread letters. A new agent
  process in the same terminal does not get the letters of the previous process: the
  unread ones leave the mailbox.
- After `/new` in Codex, the hook tells the new thread about waiting letters at its
  next turn. Codex does not start a turn for them. A letter whose wake runs while `/new`
  lands is one of them: its `codex queue` goes to the old thread, and the sender's receipt
  still says `queued`.
- A Codex wake on a connected Core runs `herdr-letters cue` there through `hc exec`, with
  the environment of that Core's server. It finds the app in the folders the plugin hook
  searches, then on that server's `PATH`. An app in another folder needs that server's
  `PATH` or its `HERDR_LETTERS_BIN` to name it. The app there finds `hc` as it does here.
- The mailbox of one terminal holds 1 MiB. Unread letters stay until acknowledged. An
  acknowledged letter keeps its receipt for 24 hours, so a retry with its delivery key
  gives the same letter. Then the next write drops it.
- If a Core loses its documents, the next turn binds the session again.
- Only a program outside the terminals, such as Lem's board server, can send as the
  system. Any process of the user can still write the Core document.

## License

MIT. Copyright (c) 2026 pySilver.
