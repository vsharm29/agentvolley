# AgentVolley

**Let Claude Code and Antigravity delegate coding tasks to each other, with tests run before anything lands.**

[![test](https://github.com/vsharm29/agentvolley/actions/workflows/test.yml/badge.svg)](https://github.com/vsharm29/agentvolley/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

> **Alpha.** Automated tests use stand-in agents on Windows, macOS and Linux. Testing with real `agy` and `claude` sessions is in progress. Expect rough edges.

You tell one agent: *"Ask Antigravity to build the dashboard page, and verify it."* AgentVolley gives the task to the other agent in the background, runs your tests on the result, and hands back a patch to review. It works in the other direction too.

## Use this if

- you pay for both Claude and Antigravity and want to use both plans
- you are tired of copying prompts and results between two apps
- you do not want an agent marking its own work

## Quick start

You need Python 3.10+, Git, and the [`claude`](https://code.claude.com/docs) and [`agy`](https://antigravity.google/docs/cli/headless/) command-line tools, each signed in once.

```bash
pipx install git+https://github.com/vsharm29/agentvolley    # or: uv tool install git+https://...
volley setup
```

`volley setup` connects every Claude and Antigravity app it finds. Quit and reopen them. Install it once per computer, not in your project: it works with projects in any language. Plain `pip install` outside a virtual environment is fine too.

That is the last command you need: from now on you just ask, in any Git project:

> Use AgentVolley to have Antigravity add a dark mode toggle. Only `src/ui` may change. Check it with `npm ci && npm test`.

## How it works

```mermaid
sequenceDiagram
    participant A as Agent you talk to
    participant V as AgentVolley
    participant B as Other agent
    A->>V: task, allowed paths, checks
    V-->>A: job id, at once
    V->>B: runs in its own git worktree
    A->>V: status?
    V-->>A: current step
    B-->>V: finished, or a question
    V->>V: check scope, run the checks
    V-->>A: patch and check results
    A->>V: accept, or reply with fixes
```

There is no server to keep running. The app starts a small helper, and each job is its own background process that ends with the job.

## What gets checked

| Problem | What AgentVolley does |
|---|---|
| The worker says "done" but the tests fail | Runs the checks itself; the job becomes `checks_failed` |
| A blocked action was skipped without an error | Adds a warning to the result |
| Files changed outside the allowed paths | The job becomes `out_of_scope`, and the checks are not run |
| The worker needs a decision | The job becomes `needs_input`, and your reply continues the same conversation |
| The agents disagree | The worker can dispute a fix with evidence. After three rounds the job becomes `needs_human`, and you hear both sides and decide |
| The other agent is slow | Its health is reported as `working`, `quiet` or `stuck`, judged by its actual output |
| The other agent's plan runs out | The job becomes `limit_reached`, with the reset time. The lead agent finishes the work and tells you |
| A job hangs | Stops it at the time limit |

Accepted work goes into your project folder, **never into a commit**. Nothing there changes before that.

## Working on the same project at once

The agent you talk to works in your project folder. The other one gets its own copy, including your uncommitted changes. Accepting combines the two, without a commit, branch or pull request:

| Both changed | What happens |
|---|---|
| Different files, or different parts of a file | Combined automatically, then the checks should run again |
| The same lines | Nothing is applied. The lead agent gets both versions and combines them |
| The same thing, with different ideas | They discuss it, and after three rounds you decide |

## Second opinions

*"Ask Claude to review what you just did."* A review job shows the other agent your current changes, committed or not. It answers `approve` or `changes` with reasons, and it cannot change your files. The agents can then discuss it until they agree, or until you have to decide.

## Telling the agents when to delegate

You do not have to mention AgentVolley. Every session knows about it after `volley setup`, which also asks once whether the agents may delegate on their own.

For project rules, just talk: *"Never give the order code to Antigravity."* The agent asks whether to remember it, then saves it in the project's `AGENTS.md` for both agents and your whole team. See [an example](examples/AGENTS.md).

## Antigravity's own commands

Say *"use goal"*, *"use boost"* or *"use teamwork"*, and the task runs with that Antigravity command. Boost and teamwork use much more of your plan, so agents are told to pick them only when you ask. Its skills need no command: Antigravity chooses them itself.

## Who can send, who can receive

| | Sends tasks | Receives tasks |
|---|---|---|
| Claude Code | Yes | Yes |
| Claude Desktop | Yes | Through the `claude` command |
| Antigravity CLI | Yes | Yes |
| Antigravity app | Yes | Through the `agy` command |

## Commands

The agents do all of this for you. The commands are for looking under the hood.

| Command | Purpose |
|---|---|
| `volley setup` / `volley doctor --live` | Connect the apps, or test both agents |
| `volley setup --project` | Add delegation rules to the project you are in, for the whole team |
| `volley setup --no-auto` / `--remove` | Stop delegating unasked, or undo everything setup did |
| `volley start <agent> "<goal>" --allow PATH --check CMD` | Give a task to `antigravity` or `claude` |
| `volley review <agent> "<focus>" --since COMMIT` | Get a second opinion on your current changes |
| `volley status [job]` / `volley list` | See progress |
| `volley wait [job]` | Block until the job ends, then print the outcome |
| `volley result [job]` | Files, check results, warnings and patch path |
| `volley reply <job> "<message>"` | Answer a question or ask for fixes. Add `--decide` to settle a disagreement |
| `volley accept <job>` / `volley cancel <job>` | Combine the work with your project folder, or discard it |

Agents get the same actions as MCP tools. See [docs/configuration.md](docs/configuration.md) for settings and file locations, and [docs/troubleshooting.md](docs/troubleshooting.md) if something is stuck.

## Safety

Checks are shell commands that run on your computer with your permissions, against code an AI just wrote. Read [SECURITY.md](SECURITY.md) before using this on anything sensitive.

AgentVolley starts the official, unmodified command-line tools. It never reads or stores their login tokens. You are responsible for following each provider's terms.

## Contributing

Bug reports from real use are the most useful thing right now. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE). This is an independent project, not affiliated with or endorsed by Anthropic or Google. Claude and Antigravity are trademarks of their owners.
