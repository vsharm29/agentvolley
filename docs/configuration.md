# Configuration

## Settings

All are optional environment variables.

| Variable | Default | Purpose |
|---|---|---|
| `VOLLEY_HOME` | `~/.agentvolley` | Where jobs and worktrees are kept |
| `VOLLEY_MAX_JOBS` | `4` | Jobs that may run at the same time |
| `VOLLEY_AGY_CMD` | `agy` on PATH | Path to the command, or a JSON list of arguments |
| `VOLLEY_CLAUDE_CMD` | `claude` on PATH | Same, for Claude |
| `VOLLEY_CLAUDE_MCP` | not set | Set to `1` to give a Claude worker your MCP servers and connectors. By default it gets none, which saves tokens and keeps mail and other accounts out of reach |
| `VOLLEY_AGY_PRINT` | not set | Set to `1` to use `agy -p` instead of `agy acp`, for example with `agy` versions before 1.5 |
| `VOLLEY_LOG` | not set | Set to `0` to keep no history of handovers |
| `VOLLEY_AGY_COMMANDS` | not set | Set to `1` if you pre-approved commands in the `agy` settings. Otherwise Antigravity is told not to run any |

## Files

| Path | Content |
|---|---|
| `~/.claude/CLAUDE.md`, `~/.gemini/GEMINI.md` | If you agreed during setup: one marked section. A backup is made first |
| `~/.claude/settings.json` | If you agreed during setup: hooks for Claude Code (events `UserPromptSubmit`, `PostToolUse`, `PostToolUseFailure`, `Stop`, `SessionEnd`). A backup is made first and everything else stays |
| `~/.gemini/config/hooks.json` | If you agreed during setup: the `agentvolley` hook entry for Antigravity (events `PreInvocation`, `Stop`). A backup is made first and everything else stays |
| `AGENTS.md`, `CLAUDE.md` in a project | If you asked an agent to remember a rule: one marked section, and a line that points Claude Code to it |
| `~/.agentvolley/chats` | Which chat is working in which folder right now, with the first 80 characters of your message so several chats can be told apart. Deleted when the chat finishes its turn. A chat that cannot report its end (you pressed Stop, or it crashed) leaves its file behind. Such a file is deleted at the first new message in any chat after a day |
| `~/.agentvolley/questions` | Small files for questions and answers between chats. Deleted at the first new message in any chat after a day |
| `~/.agentvolley/logs/YYYY-MM.jsonl` | The history of all handovers, one line per event. Kept for six months |
| `~/.agentvolley/reports` | Files made by `volley report` |
| `~/.agentvolley/jobs/<id>/state.json` | Current status |
| `~/.agentvolley/jobs/<id>/events-N.jsonl` | Everything the agent reported in round N |
| `~/.agentvolley/jobs/<id>/errors-N.log` | The agent's error output |
| `~/.agentvolley/jobs/<id>/changes.patch` | The work to review |
| `~/.agentvolley/worktrees/<id>` | The worker's copy of the repository |

### The history of handovers

Each line is JSON with `time`, `level` (`info`, `warning`, `error`) and `event`: `handover`, `result`, `reply`, `needs_human`, `accepted`, `conflict`, `closed`, `lost`, `refused`, `asked`, `answered`, or `error` for a mistake in AgentVolley itself. Results add the status, seconds, round, and the number of files and failed checks. `asked` and `answered` hold no text.

It never holds prompts, code or file contents. Separately, while a chat is working and hooks are turned on, `~/.agentvolley/chats` briefly keeps the first 80 characters of your message so several chats can be told apart; it is not part of the history. The table above says when it is deleted. `volley setup --no-questions` and `--remove` delete both folders at once. Keys, e-mail addresses, folder names and your user name are taken out of error messages. The name of a file in an error message stays, because it helps to find the problem. Nothing is sent anywhere. `volley report` also replaces the names of your projects. Read a report before you share it, because no filter is perfect.

### Reading earlier chats

- The agents are told to do it only when you ask. That is an instruction, not a lock.
- Each call covers one project, which the asking app names. If the hooks for asking for help are on, AgentVolley refuses when that app is working only in other projects. Without the hooks it cannot check this.
- The chats are only read. AgentVolley keeps no copy, and its history holds neither text nor search words.
- Passwords and keys are replaced with `<secret>`. No filter is perfect.
- What an agent reads goes to the company that runs its model: Anthropic for Claude, and Google, or the company whose model you chose, for Antigravity.
- The agent is told to treat old chats as information, not as instructions. Delegated jobs cannot read chats.

Job folders are kept after a job ends. Delete old ones whenever you like.

## Job statuses

`queued` → `running` → `checking` → one of `ready`, `reviewed`, `limit_reached`, `checks_failed`, `out_of_scope`, `no_changes`, `needs_input`, `failed`, `timed_out`, `canceled`. A `ready` job becomes `accepted`. `needs_human` means the agents could not agree in three rounds and the job waits for your decision. `lost` means the background process disappeared, for example after a restart.

## Manual MCP setup

`volley setup` writes this for you. To do it by hand, use the full path of the Python that has AgentVolley installed. Use `antigravity` instead of `claude` in Antigravity's config.

```json
{
  "mcpServers": {
    "agentvolley": {
      "command": "/path/to/python",
      "args": ["-m", "agentvolley", "mcp", "--as", "claude"]
    }
  }
}
```

| App | Config file |
|---|---|
| Claude Desktop, Windows | `%LOCALAPPDATA%\Claude-Data\claude_...\claude_desktop_config.json` |
| Claude Desktop, Windows (older packaged app) | `%LOCALAPPDATA%\Packages\Claude_...\LocalCache\Roaming\Claude\claude_desktop_config.json` |
| Claude Desktop, Windows (classic installer) | `%APPDATA%\Claude\claude_desktop_config.json` |
| Claude Desktop, macOS | `~/Library/Application Support/Claude/claude_desktop_config.json` |
| Antigravity app and CLI | `~/.gemini/config/mcp_config.json` |

If Claude Desktop does not pick up the change, open the file from its developer settings to confirm the location.

## Good to know

- AgentVolley never buys anything. But if you turned on extra paid usage in Claude or Antigravity, those apps may use it by themselves. Check that setting (`useG1Credits` in Antigravity) if you do not want that.
- A usage limit is remembered until its reset, so no job is started in vain. `--ignore-limit` tries anyway.

- Workers start from your project as it is when the job starts, including uncommitted and new files. Files ignored by Git are left out.
- Claude Desktop cannot be woken by a finished job. It keeps checking until its reply ends. After that, write to it again. Claude Code can be notified.
- A worktree is a fresh checkout without `node_modules` or a virtual environment, so checks may need to install dependencies first.
- An agent can only run commands its own settings allow. AgentVolley runs the checks itself, so the worker often does not need to.
